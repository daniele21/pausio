"""Scoped multi-take draft proposals and explicitly granted director edits.

Called under the SessionStudio RLock, with the same candidate builder as UI.
Only one volatile proposal survives per grant. SQLite makes approval atomic.
"""
from __future__ import annotations

import base64
from collections import deque
import hashlib
import io
import json
import uuid

from .media_library import LibraryError
from .media import MediaError
from . import composition_assets
from .mcp_assets import decode_media, AssetToolError
from .media_observation import frame_jpeg
from .audio_observation import audio_wav
from .mcp_audio_observation import _levels
from .project_commands import multi_output_clips, multi_output_captions
from .montage_readiness import for_mcp as readiness_for_mcp

# The only deliberately human-only canonical operation is final approval.
MONTAGE_EDIT_TYPES = frozenset({
    "clip.add", "clip.replace", "clip.trim", "clip.move", "clip.remove", "clip.split",
    "clip.audio.gain", "audio.master.configure", "audio.mixer.configure",
    "audio.add", "audio.update", "audio.clip.mix", "audio.remove",
    "image.overlay.add", "image.overlay.update", "image.overlay.remove",
    "video.overlay.add", "video.overlay.update", "video.overlay.remove",
    "graphic.overlay.add", "graphic.overlay.update", "graphic.overlay.remove",
    "caption.sources.set", "caption.sources.generate", "caption.correct", "caption.retime",
    "caption.style", "caption.configure", "caption.clear",
    "video.transform.add", "video.transform.update", "video.transform.remove",
    "video.transition.add", "video.transition.update", "video.transition.remove",
    "scene.template.add", "scene.template.update", "scene.template.remove",
    "history.undo", "history.redo",
})
MAX_BATCH_EDITS = 24
MAX_BATCH_BYTES = 192 * 1024
MONTAGE_OPERATIONS = frozenset({
    "pausio_get_montage", "pausio_stage_montage_edits", "pausio_apply_montage_edits", "pausio_get_montage_job",
    "pausio_get_take_frame", "pausio_get_take_audio",
    "pausio_prepare_montage_preview", "pausio_analyze_montage_pauses", "pausio_suggest_montage_visual_fx",
    "pausio_get_montage_frame", "pausio_get_montage_audio", "pausio_import_montage_asset", "pausio_analyze_montage_face",
    "pausio_get_montage_readiness",
})


def fingerprint(tape):
    return hashlib.sha256(json.dumps(tape.as_dict(), sort_keys=True).encode()).hexdigest()


def describe(tape, *, text=False, composition=frozenset()):
    clips = multi_output_clips(tape)
    for clip in clips:
        clip["source"].pop("filename", None)
    return {
        "revision": tape.revision, "clips": clips,
        "duration_ms": clips[-1]["output_end_ms"] if clips else 0,
        "approved": tape.view.approved, "can_undo": tape.can_undo, "can_redo": tape.can_redo,
        "audio_master": tape.view.multi_audio, "audio_mix": tape.view.audio_mix,
        "audio_clips": [row for row in tape.view.audio_clips if row["asset_sha256"] in composition],
        "image_overlays": [row for row in tape.view.image_overlays if row["asset_sha256"] in composition],
        "video_overlays": [row for row in tape.view.video_overlays if row["asset_sha256"] in composition],
        "graphic_overlays": [row if text else {k:v for k,v in row.items() if k != "text"} for row in tape.view.graphic_overlays], "caption_style": tape.view.caption_style,
        "caption_config": tape.view.caption_config,
        "caption_count": len(multi_output_captions(tape)),
        "source_captions": list(tape.view.source_captions) if text else [
            {"sha256": row["sha256"], "cues": [
                {k: c[k] for k in ("id", "start_ms", "end_ms")} for c in row["cues"]]}
            for row in tape.view.source_captions],
        "video_fx": list(tape.view.video_fx), "video_transitions": list(tape.view.video_transitions),
        "scene_templates": list(tape.view.scene_templates) if text else [
            {k:v for k,v in row.items() if k != "content"} for row in tape.view.scene_templates],
    }


class MontageAccess:
    def __init__(self):
        self.pending = None
        self.sharing = None
        self.frame_reads = deque()
        self.audio_reads = deque()
        self.readiness_reads = deque()

    def clear(self):
        self.pending = None
        self.sharing = None

    def share(self, access, studio, body):
        studio._keys(body, ("session", "variant", "revision", "frames", "audio"))
        if access.director is not None:
            raise LibraryError("Modifica il consenso iniziale AI Director in Studio.")
        if any(type(body[k]) is not bool for k in ("frames","audio")) or body["session"] != access.session:
            raise LibraryError("Consenso non valido.")
        with studio.library() as lib:
            tape = self.bound(access, studio, lib, body)
            self.revision(tape, body)
            if (body["frames"] or body["audio"]) and not studio._ready(lib,access.session,access.variant,tape,"preview"):
                raise LibraryError("Genera prima l'anteprima del montaggio.")
            self.sharing={"revision":tape.revision,"fingerprint":fingerprint(tape),
                          "frames":body["frames"],"audio":body["audio"]}
        return {"frames":body["frames"],"audio":body["audio"],"revision":tape.revision}

    def share_state(self, tape, access=None):
        if access is not None and access.director is not None:
            return dict(access.director) if not tape.view.approved else {"frames":False,"audio":False}
        grant=self.sharing
        if not grant or grant["fingerprint"]!=fingerprint(tape):
            return {"frames":False,"audio":False}
        return {k:grant[k] for k in ("frames","audio")}

    def observe(self, access, studio, op, args):
        source = op in ("pausio_get_take_frame", "pausio_get_take_audio")
        frame = op in ("pausio_get_montage_frame", "pausio_get_take_frame")
        keys = ("scope", "variant", "revision", "at_ms") if frame else ("scope", "variant", "revision", "start_ms", "duration_ms")
        studio._keys(args, (*keys, "asset_id") if source else keys)
        with studio.mutation(),studio.library() as lib,lib._write():
            tape=self.bound(access,studio,lib,args)
            self.revision(tape,args)
            modality = "frames" if frame else "audio"
            if source and access.director is None:
                raise LibraryError("Campioni sorgente diretti riservati ad AI Director.")
            if not self.share_state(tape, access)[modality]:
                raise LibraryError("Consenti la condivisione di questa modalità in Studio.")
            if source:
                asset = args["asset_id"]
                access.check(asset)
                meta = studio._source(lib, access.session, asset)
                total = meta["duration_ms"]
                if not frame and not meta["has_audio"]:
                    raise LibraryError("Take senza traccia audio.")
            else:
                if not studio._ready(lib,access.session,access.variant,tape,"preview"):
                    raise LibraryError("Anteprima non disponibile.")
                path=studio._artifact(lib,access.session,access.variant,tape,"preview")
                total=sum(c["end_ms"]-c["start_ms"] for c in tape.view.clips)
            start=args["at_ms"] if frame else args["start_ms"]
            length=0 if frame else args["duration_ms"]
            if (type(start) is not int or type(length) is not int or not 0<=start<total
                    or (not frame and (not 500<=length<=6000 or start+length>total))):
                raise LibraryError("Intervallo di anteprima non valido.")
            access.limit(self.frame_reads if frame else self.audio_reads,12 if frame else 4)
            if access.director is not None:
                if access.director_reads[modality] >= (120 if frame else 40):
                    raise LibraryError("Budget campioni AI Director esaurito.")
                access.director_reads[modality] += 1
            base={"timebase":"source" if source else "edited_output","project_revision":tape.revision,"variant":access.variant}
            if source:
                path = lib.original(access.session, asset)
                base["asset_id"] = asset
            if frame:
                raw=frame_jpeg(path,start,library_input=True)
                if not access.summary().get("active"): raise LibraryError("Consenso scaduto.")
                return {**base,"frames":[{"at_ms":start,"mimeType":"image/jpeg","data_base64":base64.b64encode(raw).decode("ascii")}]}
            raw=audio_wav(path,start,length,library_input=True)
            if not access.summary().get("active"): raise LibraryError("Consenso scaduto.")
            return {**base,"start_ms":start,"requested_duration_ms":length,"levels":_levels(raw),
                    "mimeType":"audio/wav","data_base64":base64.b64encode(raw).decode("ascii")}

    def public(self, session, variant):
        p = self.pending
        if p and p["session"] == session and p["variant"] == variant:
            return {k: p[k] for k in ("id", "session", "variant", "revision", "commands", "before_ms", "after_ms")}
        return None

    @staticmethod
    def check_tape(access, tape):
        for clip in tape.view.clips:
            access.check(clip["source"]["sha256"])
        for entry in tape.view.source_captions:
            access.check(entry["sha256"])

    @staticmethod
    def bound(access, studio, lib, args):
        if not access.edit or args.get("variant") != access.variant:
            raise LibraryError("Autorizza il montaggio di questa variante in Studio.")
        tape = studio._tape(lib, access.session, access.variant)
        MontageAccess.check_tape(access, tape)
        return tape

    @staticmethod
    def revision(tape, args):
        if type(args.get("revision")) is not int or args["revision"] != tape.revision:
            raise LibraryError("Versione non aggiornata; rileggi il montaggio.")

    def handle(self, access, studio, op, args):
        if op == "pausio_get_montage":
            studio._keys(args, ("scope", "variant"))
            with studio.library() as lib:
                tape = self.bound(access, studio, lib, args)
                return {**describe(tape, text=access.text, composition=access.composition), "variant": access.variant,
                        "composition_assets": [{k:v for k,v in row.items() if k != "label"} for row in composition_assets.catalog(lib, access.session) if row["sha256"] in access.composition],
                        "pending_proposal": bool(self.pending),
                        "preview_ready": studio._ready(lib,access.session,access.variant,tape,"preview"),
                        "sharing": self.share_state(tape, access),
                        "director": access.director,
                        "preview_audio": studio._audio_report(lib,access.session,access.variant,tape,"preview"),
                        "allowed_commands": sorted(MONTAGE_EDIT_TYPES), "asset_upload": access.asset_upload}
        if op == "pausio_import_montage_asset":
            studio._keys(args, ("scope", "variant", "revision", "role", "filename", "origin", "data_base64"))
            if not access.asset_upload:
                raise LibraryError("Consenti separatamente l'importazione AI di nuovi asset in Studio.")
            role = args["role"]
            if not isinstance(role, str) or role not in {"music", "riser", "sfx", "image", "video"}:
                raise LibraryError("Ruolo asset non valido.")
            access.limit(access.uploads, 4)
            try:
                raw, name = decode_media(args, role if role in {"image","video"} else "audio")
            except AssetToolError as exc:
                raise LibraryError(str(exc)) from exc
            # Catalog import is not a timeline edit. Only consented, local
            # bytes can enter the catalog; placement still requires review.
            with studio.mutation(), studio.library() as lib:
                tape = self.bound(access, studio, lib, args)
                self.revision(tape, args)
                sha = hashlib.sha256(raw).hexdigest()
                # Do not implicitly authorize a pre-existing, ungranted file.
                existing = {r["sha256"] for r in composition_assets.catalog(lib, access.session)}
                if sha in existing and sha not in access.composition:
                    raise LibraryError("Rinnova il consenso per gli asset già presenti.")
                try:
                    row = composition_assets.ingest(lib, access.session, name, io.BytesIO(raw), len(raw), role, provenance=args["origin"])
                except MediaError:
                    raise LibraryError("Formato, durata o codec dell'asset non valido.") from None
                if not access.summary().get("active"):
                    raise LibraryError("Consenso scaduto; asset locale non condiviso.")
                access.composition = access.composition | {row["sha256"]}
                return {"asset": {k:v for k,v in row.items() if k not in {"label", "session_id", "suffix"}},
                        "revision": tape.revision, "placed": False}
        if op == "pausio_get_montage_readiness":
            return readiness_for_mcp(self, access, studio, args)
        if op in ("pausio_get_montage_frame","pausio_get_montage_audio", "pausio_get_take_frame", "pausio_get_take_audio"):
            return self.observe(access,studio,op,args)
        if op == "pausio_suggest_montage_visual_fx":
            studio._keys(args, ("scope", "variant", "revision", "preset"))
            with studio.library() as lib:
                tape = self.bound(access, studio, lib, args)
                self.revision(tape, args)
            return studio.suggest_visual_fx({"session":access.session,"variant":access.variant,
                                            "revision":args["revision"],"preset":args["preset"]})
        if op == "pausio_get_montage_job":
            studio._keys(args, ("scope", "variant"))
            with studio.library() as lib:
                tape = self.bound(access, studio, lib, args)
            job = studio.job
            if studio.job_scope != access.scope or job["kind"] not in ("vad-benchmark", "pause-analysis", "face-reframe", "preview", "review"):
                return {"job": None}
            result = {k: job[k] for k in ("kind", "status", "done", "total")}
            report = job.get("benchmark")
            if job.get("missing_vad"):
                result["missing_vad"] = True
            if report and report["revision"] == tape.revision and report["variant"] == access.variant:
                result["benchmark"] = {"revision":tape.revision,"takes":report["takes"]}
            proposal = job.get("pause_proposal")
            if proposal and proposal["revision"] == tape.revision and proposal["variant"] == access.variant:
                result["pause_proposal"] = {k: proposal[k] for k in (
                    "revision", "clip_id", "parts", "removed_ms", "source_start_ms", "source_end_ms", "preset", "blocked", "protected_count", "alignment")}
                if "reconciliation" in proposal:
                    result["pause_proposal"]["reconciliation"] = proposal["reconciliation"]
                if "trials" in proposal:
                    result["pause_proposal"].update(engine=proposal["engine"], level=proposal["level"], gap_count=proposal["gap_count"], trials=proposal["trials"])
            face = job.get("face_proposal")
            if face and face["revision"] == tape.revision and face["variant"] == access.variant:
                result["face_proposal"] = {k:v for k,v in face.items() if k not in {"session","variant"}}
            return {"job": result}
        if op in ("pausio_stage_montage_edits", "pausio_apply_montage_edits"):
            direct = op == "pausio_apply_montage_edits"
            if direct and access.director is None:
                raise LibraryError("Autorizza AI Director in Studio per applicare direttamente le modifiche.")
            if direct and access.director_batches >= 60:
                raise LibraryError("Budget modifiche AI Director esaurito.")
            studio._keys(args, ("scope", "variant", "revision", "commands"))
            commands = args["commands"]
            if (not isinstance(commands, list) or not 1 <= len(commands) <= MAX_BATCH_EDITS
                    or len(json.dumps(commands).encode()) > MAX_BATCH_BYTES):
                raise LibraryError("Proponi da 1 a 24 comandi (massimo 192 KiB).")
            access.limit(access.stages, 12)
            with studio.mutation(), studio.library() as lib, lib._write():
                base = self.bound(access, studio, lib, args)
                self.revision(base, args)
                if direct and base.view.approved:
                    raise LibraryError("Il montaggio confermato non può essere modificato da AI Director.")
                if self.pending:
                    if self.pending["base"] == fingerprint(base):
                        raise LibraryError("Accetta o scarta la proposta precedente in Studio.")
                    self.pending = None
                candidate = base
                for command in commands:
                    studio._keys(command, ("type", "payload"))
                    kind, payload = command["type"], command["payload"]
                    if not isinstance(kind, str) or kind not in MONTAGE_EDIT_TYPES or not isinstance(payload, dict):
                        raise LibraryError("Comando agente non consentito.")
                    if kind.startswith("caption.") and not access.text:
                        raise LibraryError("Consenti l'accesso al testo per modificare i sottotitoli.")
                    if kind == "clip.add":
                        access.check(payload.get("asset_id"))
                    if kind == "clip.replace":
                        rows = payload.get("clips")
                        if not isinstance(rows, list) or len(rows) > 24:
                            raise LibraryError("Lista clip non valida.")
                        for row in rows:
                            if not isinstance(row, dict):
                                raise LibraryError("Clip non valida.")
                            access.check(row.get("asset_id"))
                    if kind.startswith(("graphic.", "scene.template.")) and not access.text:
                        raise LibraryError("Consenti l'accesso al testo per modificare le grafiche.")
                    if kind in {"audio.add", "image.overlay.add", "image.overlay.update", "video.overlay.add", "video.overlay.update"}:
                        row = payload.get("clip" if kind == "audio.add" else "video" if kind.startswith("video.") else "image")
                        if not isinstance(row, dict) or row.get("asset_sha256") not in access.composition:
                            raise LibraryError("Asset di composizione non autorizzato.")
                    if kind in {"audio.update", "audio.clip.mix", "audio.remove", "image.overlay.update", "image.overlay.remove", "video.overlay.update", "video.overlay.remove"}:
                        field = "image" if kind.startswith("image.") else "video" if kind.startswith("video.") else "clip"
                        ident = (payload.get(field, {}).get("id") if field != "clip" and kind.endswith(".update") else payload.get(field+"_id"))
                        rows = {"image":candidate.view.image_overlays,"video":candidate.view.video_overlays,"clip":candidate.view.audio_clips}[field]
                        if not any(row["id"] == ident and row["asset_sha256"] in access.composition for row in rows):
                            raise LibraryError("Asset di composizione non autorizzato.")
                    if kind == "audio.mixer.configure" and any(row["asset_sha256"] not in access.composition for row in candidate.view.audio_clips):
                        raise LibraryError("Consenti gli asset audio del montaggio prima di modificare il mixer.")
                    before_assets = {(row["asset_sha256"], json.dumps(row, sort_keys=True)) for row in (*candidate.view.audio_clips, *candidate.view.image_overlays, *candidate.view.video_overlays)}
                    before_text = (candidate.view.graphic_overlays, candidate.view.scene_templates, candidate.view.source_captions)
                    candidate = studio.edit_tape(lib, access.session, candidate, kind, payload)
                    if kind.startswith("history."):
                        after_assets = {(row["asset_sha256"], json.dumps(row, sort_keys=True)) for row in (*candidate.view.audio_clips, *candidate.view.image_overlays, *candidate.view.video_overlays)}
                        if before_text != (candidate.view.graphic_overlays, candidate.view.scene_templates, candidate.view.source_captions) and not access.text:
                            raise LibraryError("Cronologia con grafiche testuali non autorizzate.")
                        if any(row[0] not in access.composition for row in before_assets ^ after_assets):
                            raise LibraryError("Cronologia con asset di composizione non autorizzati.")
                    self.check_tape(access, candidate)
                    if candidate.view.approved:
                        raise LibraryError("L'agente non può ripristinare una conferma finale.")
                if not access.summary().get("active"):
                    raise LibraryError("Consenso scaduto.")
                if direct:
                    studio._check_sources(lib, access.session, candidate)
                    studio._save(lib, access.session, access.variant, candidate)
                    access.director_batches += 1
                    self.sharing = None
                    return {"applied": True, "revision": candidate.revision, "commands": len(commands),
                            "duration_ms": describe(candidate)["duration_ms"]}
                self.pending = {
                    "id": uuid.uuid4().hex, "session": access.session, "variant": access.variant,
                    "revision": base.revision, "base": fingerprint(base), "candidate": candidate,
                    "commands": commands, "before_ms": describe(base)["duration_ms"],
                    "after_ms": describe(candidate)["duration_ms"],
                }
                return {"proposal_id": self.pending["id"], "revision": base.revision,
                        "commands": len(commands), "duration_ms": self.pending["after_ms"], "applied": False}
        if not access.prepare:
            raise LibraryError("Preparazione non autorizzata.")
        if op == "pausio_analyze_montage_face":
            studio._keys(args, ("scope","variant","revision","clip_id","start_ms","end_ms","zoom_pct"))
            request = {"kind":"face-reframe", **{k:args[k] for k in ("clip_id","start_ms","end_ms","zoom_pct")}}
        elif op == "pausio_analyze_montage_pauses":
            if "assets" in args:
                studio._keys(args, ("scope","variant","revision","assets"))
                if not isinstance(args["assets"],list) or not 1 <= len(args["assets"]) <= 32:
                    raise LibraryError("Selezione VAD non valida.")
                for asset in args["assets"]:
                    access.check(asset)
                request = {"kind":"vad-benchmark","assets":args["assets"]}
            else:
                args = {"preset": "natural", **args}
                options = {k:args[k] for k in ("engine","level") if k in args}
                if options and type(options.get("level")) is not int:
                    raise LibraryError("Livello VAD non valido.")
                studio._keys(args, ("scope", "variant", "revision", "clip_id", "preset", *options))
                request = {"kind":"pause-analysis","clip_id":args["clip_id"],"preset":args["preset"],**options}
        elif op == "pausio_prepare_montage_preview":
            studio._keys(args, ("scope", "variant", "revision", "kind"))
            if args["kind"] not in ("preview", "review"):
                raise LibraryError("Sono consentite solo anteprime, non export.")
            request = {"kind": args["kind"]}
        else:
            raise LibraryError("Operazione montaggio sconosciuta.")
        with studio.library() as lib:
            tape = self.bound(access, studio, lib, args)
            self.revision(tape, args)
        access.limit(access.starts, 4)
        studio.start_job({**request, "session": access.session, "variant": access.variant,
                          "revision": tape.revision}, request_scope=access.scope)
        return {"accepted": True, "kind": request["kind"], "shared_media": False}

    def review(self, access, studio, body, *, apply):
        studio._keys(body, ("session", "variant", "proposal_id"))
        access.summary()  # expires/revokes pending proposal too
        p = self.pending
        if not p or any(body[k] != p[k] for k in ("session", "variant")) or body["proposal_id"] != p["id"]:
            raise LibraryError("Proposta scaduta o non trovata.")
        if not apply:
            self.pending = None
            return {"applied": False}
        with studio.mutation(), studio.library() as lib, lib._write():
            base = self.bound(access, studio, lib, {"variant": p["variant"]})
            if fingerprint(base) != p["base"]:
                self.pending = None
                raise LibraryError("Il montaggio è cambiato; richiedi una nuova proposta.")
            candidate = p["candidate"]
            self.check_tape(access, candidate)
            studio._check_sources(lib, p["session"], candidate)
            studio._save(lib, p["session"], p["variant"], candidate)
            self.pending = None
            self.sharing = None
            return {"applied": True, "revision": candidate.revision}
