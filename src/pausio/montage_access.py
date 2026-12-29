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
from . import sound_profile
from . import hyperframes_job
from . import composition_assets
from .mcp_assets import decode_media, AssetToolError
from .media_observation import frame_jpeg
from .audio_observation import audio_wav
from .mcp_audio_observation import _levels
from .project_commands import multi_output_clips, multi_output_captions
from .montage_readiness import for_mcp as readiness_for_mcp
from . import montage_batch
from . import montage_compare
from . import montage_experiments
from . import montage_range
from . import montage_contact
from .montage_batch import MAX_BATCH_EDITS, MAX_BATCH_BYTES

# The only deliberately human-only canonical operation is final approval.
MONTAGE_EDIT_TYPES = frozenset({
    "clip.add", "clip.replace", "clip.trim", "clip.move", "clip.remove", "clip.split",
    "clip.audio.gain", "clip.speed.set", "audio.master.configure", "audio.mixer.configure",
    "audio.add", "audio.update", "audio.clip.mix", "audio.remove",
    "image.overlay.add", "image.overlay.update", "image.overlay.remove",
    "video.overlay.add", "video.overlay.update", "video.overlay.remove",
    "graphic.overlay.add", "graphic.overlay.update", "graphic.overlay.remove",
    "caption.sources.set", "caption.sources.generate", "caption.correct", "caption.retime",
    "caption.emphasis.set", "caption.split", "caption.merge", "caption.style", "caption.configure", "caption.clear",
    "style.profile.apply",
    "video.transform.add", "video.transform.update", "video.transform.remove",
    "video.transition.add", "video.transition.update", "video.transition.remove",
    "scene.template.add", "scene.template.update", "scene.template.remove",
    "history.undo", "history.redo",
})
# Read-only dry runs have their own per-minute limiter, separate from the
# 12/min stage/apply attempts and the director's 60-batch grant budget.
VALIDATE_PER_MINUTE = 20

SOUND_OPS = {"pausio_" + op: op for op in sound_profile.OPERATIONS}
PRODUCTION_OPS = {
    "pausio_get_production_style": "get",
    "pausio_capture_production_style": "capture",
    "pausio_save_production_style": "save",
    "pausio_plan_production": "plan",
    "pausio_apply_production_plan": "apply",
    "pausio_check_production_quality": "quality",
    "pausio_analyze_production_feedback": "feedback",
}

MONTAGE_OPERATIONS = frozenset({
    *PRODUCTION_OPS,
    *SOUND_OPS,
    "pausio_get_montage", "pausio_stage_montage_edits", "pausio_apply_montage_edits", "pausio_get_montage_job",
    "pausio_validate_montage_edits",
    "pausio_get_take_frame", "pausio_get_take_audio",
    "pausio_prepare_montage_preview", "pausio_analyze_montage_pauses", "pausio_suggest_montage_visual_fx",
    "pausio_get_montage_frame", "pausio_get_montage_audio", "pausio_import_montage_asset", "pausio_analyze_montage_face",
    "pausio_get_montage_readiness", "pausio_compare_montage_drafts", "pausio_record_montage_experiment",
    "pausio_generate_editorial_trials", "pausio_get_editorial_plan", "pausio_save_editorial_step",
    "pausio_get_editorial_workflow", "pausio_save_editorial_brief", "pausio_save_editorial_analysis", "pausio_apply_editorial_brand",
    "pausio_get_editorial_alternative", "pausio_select_editorial_alternative", "pausio_apply_editorial_selection", "pausio_branch_editorial_choices", "pausio_restore_editorial_analysis",
    "pausio_generate_hyperframes_asset",
    "pausio_list_variants", "pausio_create_variant", "pausio_duplicate_variant",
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
        "style_profile": tape.view.style_profile,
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
        self.validations = deque()
        self.comparisons = deque()
        self.experiment_writes = deque()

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
            if ((body["frames"] or body["audio"]) and not studio._ready(lib,access.session,access.variant,tape,"preview")
                    and not montage_range.listing(lib,access.session,access.variant,tape)):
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

    def contact_sheet(self, access, studio, args):
        """SP-05 bounded keyframe review of the current full preview: same frame
        consent, 12/min quota and Director budget as single frames, one unit per
        returned thumbnail; the whole sheet is refused if it does not fit."""
        studio._keys(args, ("scope", "variant", "revision", "contact_sheet"))
        if args["contact_sheet"] is not True:
            raise LibraryError("contact_sheet deve essere true.")
        with studio.mutation(), studio.library() as lib, lib._write():
            tape = self.bound(access, studio, lib, args)
            self.revision(tape, args)
            if not self.share_state(tape, access)["frames"]:
                raise LibraryError("Consenti la condivisione di questa modalità in Studio.")
            if not studio._ready(lib, access.session, access.variant, tape, "preview"):
                raise LibraryError("Anteprima non disponibile.")
            from .montage_readiness import collect
            issues = collect(studio, lib, access.session, access.variant, tape, text=access.text)["issues"]
            frames = len(montage_contact.plan(tape, issues)["instants"])
            access.limit(self.frame_reads, 13 - frames)  # needs `frames` free slots of 12/min
            for _ in range(frames - 1):
                self.frame_reads.append(self.frame_reads[-1])
            if access.director is not None:
                if not access.director_capacity("frames", frames):
                    raise LibraryError("Limite campioni AI Director raggiunto. Riprova più tardi." if access.full_director else "Budget campioni AI Director esaurito.")
                access.director_record("frames", frames)
            result = montage_contact.sheet(studio, lib, access.session, access.variant, tape, issues=issues)
            if not access.summary().get("active"):
                raise LibraryError("Consenso scaduto.")
            return {**result, "project_revision": tape.revision, "variant": access.variant}

    def observe(self, access, studio, op, args):
        if op == "pausio_get_montage_frame" and isinstance(args, dict) and "contact_sheet" in args:
            return self.contact_sheet(access, studio, args)
        source = op in ("pausio_get_take_frame", "pausio_get_take_audio")
        frame = op in ("pausio_get_montage_frame", "pausio_get_take_frame")
        keys = ("scope", "variant", "revision", "at_ms") if frame else ("scope", "variant", "revision", "start_ms", "duration_ms")
        # Optional rendered source for edited-output samples: the full preview
        # (default) or a current range preview containing the requested time.
        target = args.get("render", "preview") if isinstance(args, dict) and not source else "preview"
        if target not in ("preview", "range","natural","balanced","tight"):
            raise LibraryError("Render non valido: preview o range.")
        if isinstance(args, dict) and "render" in args and not source:
            keys = (*keys, "render")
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
            elif target in ("natural","balanced","tight"):
                from .editorial_trials import media
                if not (access.full_director and access.text and args["scope"] == access.scope
                        and set(access.assets) == {t["asset_id"] for t in lib.list_media(access.session)}):
                    raise LibraryError("Serve AI Director completo per tutti i take.")
                path,total = media(studio,lib,access.session,access.variant,tape,target)
            elif target == "preview":
                if not studio._ready(lib,access.session,access.variant,tape,"preview"):
                    raise LibraryError("Anteprima non disponibile.")
                path=studio._artifact(lib,access.session,access.variant,tape,"preview")
                total=sum(c["end_ms"]-c["start_ms"] for c in tape.view.clips)
            start=args["at_ms"] if frame else args["start_ms"]
            length=0 if frame else args["duration_ms"]
            offset=0
            if not source and target == "range" and type(start) is int and type(length) is int:
                found = montage_range.find(lib, access.session, access.variant, tape, start, start + max(1, length))
                if found is None:
                    raise LibraryError("Nessuna anteprima di intervallo corrente contiene questo tempo.")
                entry, path = found
                offset, total = entry["start_ms"], entry["start_ms"] + entry["duration_ms"]
            if (type(start) is not int or type(length) is not int or not offset<=start<total
                    or (not frame and (not 500<=length<=6000 or start+length>total))):
                raise LibraryError("Intervallo di anteprima non valido.")
            access.limit(self.frame_reads if frame else self.audio_reads,12 if frame else 4)
            if access.director is not None:
                if not access.director_capacity(modality):
                    raise LibraryError("Limite campioni AI Director raggiunto. Riprova più tardi." if access.full_director else "Budget campioni AI Director esaurito.")
                access.director_record(modality)
            base={"timebase":"source" if source else "edited_output","project_revision":tape.revision,"variant":access.variant}
            if not source:
                base["render"] = target
                if target == "range":
                    base["range"] = {"start_ms": entry["start_ms"], "duration_ms": entry["duration_ms"],
                                     "audio_master": entry["audio_master"], "loudness_measured": False}
            if source:
                path = lib.original(access.session, asset)
                base["asset_id"] = asset
            if frame:
                raw=frame_jpeg(path,start-offset,library_input=True)
                if not access.summary().get("active"): raise LibraryError("Consenso scaduto.")
                return {**base,"frames":[{"at_ms":start,"mimeType":"image/jpeg","data_base64":base64.b64encode(raw).decode("ascii")}]}
            raw=audio_wav(path,start-offset,length,library_input=True)
            if not access.summary().get("active"): raise LibraryError("Consenso scaduto.")
            return {**base,"start_ms":start,"requested_duration_ms":length,"levels":_levels(raw),
                    "mimeType":"audio/wav","data_base64":base64.b64encode(raw).decode("ascii")}

    def public(self, session, variant):
        p = self.pending
        if p and p["session"] == session and p["variant"] == variant:
            return {k: p[k] for k in ("id", "session", "variant", "revision", "commands", "before_ms", "after_ms", "validation")}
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
        if getattr(access, "full_director", False):
            access.refresh_composition(lib)
        return tape

    @staticmethod
    def revision(tape, args):
        if type(args.get("revision")) is not int or args["revision"] != tape.revision:
            raise LibraryError("Versione non aggiornata; rileggi il montaggio.")

    def handle(self, access, studio, op, args, *, production_layers=None):
        if op in PRODUCTION_OPS:
            if not (access.full_director and access.edit and access.text
                    and access.scope and args.get("scope") == access.scope
                    and args.get("variant") == access.variant):
                raise LibraryError("Autorizza AI Director per questa variante in Studio.")
            studio._keys(args, ("scope", "variant", "revision", "data"))
            if not isinstance(args["data"], dict) or type(args["revision"]) is not int:
                raise LibraryError("Richiesta di produzione non valida.")
            from .production_service import for_mcp
            return for_mcp(self, access, studio, args, PRODUCTION_OPS[op])
        if op == "pausio_generate_editorial_trials":
            if not access.prepare:
                raise LibraryError("Preparazione non autorizzata.")
            from . import editorial
            studio._keys(args, ("scope","variant","revision","version", *(k for k in ("mode","vad") if k in args)))
            editorial.handle(studio, {k:args[k] for k in ("scope","variant")}, access)
            access.limit(access.starts, 4)
            studio.start_job(dict(kind="editorial-trials",session=access.session,variant=access.variant,
                                  revision=args["revision"],version=args["version"],
                                  **{k:args[k] for k in ("mode","vad") if k in args}), request_scope=access.scope)
            return {"accepted":True,"kind":"editorial-trials","shared_media":False}
        if op in ("pausio_get_editorial_plan", "pausio_save_editorial_step"):
            from . import editorial
            return editorial.handle(studio, args, access, save=op == "pausio_save_editorial_step")
        if op in SOUND_OPS:
            return sound_profile.handle(studio, SOUND_OPS[op], args, access)
        if op == "pausio_get_editorial_workflow":
            from . import editorial_workflow_service as wf_service
            return wf_service.get_state(studio, args, access)
        if op == "pausio_save_editorial_brief":
            from . import editorial_workflow_service as wf_service
            return wf_service.save_brief(studio, args, access)
        if op == "pausio_apply_editorial_brand":
            from . import editorial_workflow_service as wf_service
            return wf_service.apply_brand(studio, args, access)
        if op == "pausio_save_editorial_analysis":
            from . import editorial_workflow_service as wf_service
            return wf_service.save_analysis(studio, args, access)
        if op == "pausio_get_editorial_alternative":
            from . import editorial_workflow_service as wf_service
            return wf_service.get_alternative(studio, args, access)
        if op == "pausio_select_editorial_alternative":
            from . import editorial_workflow_service as wf_service
            return wf_service.select_alternative(studio, args, access)
        if op == "pausio_apply_editorial_selection":
            from . import editorial_workflow_service as wf_service
            return wf_service.apply_selection(studio, args, access)
        if op == "pausio_branch_editorial_choices":
            from . import editorial_workflow_service as wf_service
            return wf_service.branch_video_choices(studio, args, access)
        if op == "pausio_restore_editorial_analysis":
            from . import editorial_workflow_service as wf_service
            return wf_service.restore_analysis(studio, args, access)
        if op == "pausio_get_montage":
            studio._keys(args, ("scope", "variant"))
            with studio.library() as lib:
                tape = self.bound(access, studio, lib, args)
                return {**describe(tape, text=access.text, composition=access.composition), "variant": access.variant,
                        "composition_assets": [{k:v for k,v in row.items() if k != "label"} for row in composition_assets.catalog(lib, access.session) if row["sha256"] in access.composition],
                        "pending_proposal": bool(self.pending),
                        "preview_ready": studio._ready(lib,access.session,access.variant,tape,"preview"),
                        "preview_ranges": montage_range.listing(lib,access.session,access.variant,tape),
                        "sharing": self.share_state(tape, access),
                        "director": access.director,
                        "preview_audio": studio._audio_report(lib,access.session,access.variant,tape,"preview"),
                        "allowed_commands": sorted(MONTAGE_EDIT_TYPES), "asset_upload": access.asset_upload,
                        "draft_history": montage_compare.history_points(tape),
                        "hyperframes": hyperframes_job.discovery()}
        if op == "pausio_import_montage_asset":
            studio._keys(args, ("scope", "variant", "revision", "role", "filename", "origin", "data_base64"))
            if not access.asset_upload:
                raise LibraryError("Avvia AI Director in Studio: l'importazione AI è inclusa. In modalità Solo proposte è necessario il consenso asset.")
            role = args["role"]
            if not isinstance(role, str) or role not in {"music", "riser", "sfx", "voiceover", "image", "video"}:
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
        if op == "pausio_compare_montage_drafts":
            return montage_compare.for_mcp(self, access, studio, args)
        if op == "pausio_record_montage_experiment":
            return montage_experiments.for_mcp(self, access, studio, args)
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
            if studio.job_scope != access.scope or job["kind"] not in ("vad-benchmark", "pause-analysis", "face-reframe", "preview", "review", "range", "hyperframes", "editorial-trials", "brand-previews"):
                return {"job": None}
            result = {k: job[k] for k in ("kind", "status", "done", "total")}
            if job["kind"] == "brand-previews" and job["status"] == "error":
                result["error"] = job.get("error")
            if job["kind"] == "range":
                if job.get("window"):
                    result["window"] = job["window"]
                rendered = job.get("range")
                # A finished range is reported only while it is still current.
                if rendered and rendered["revision"] == tape.revision:
                    with studio.library() as lib:
                        current = montage_range.listing(lib, access.session, access.variant, tape)
                    if any((r["start_ms"], r["duration_ms"]) == (rendered["start_ms"], rendered["duration_ms"]) for r in current):
                        result["range"] = rendered
                if job["status"] == "error":
                    result["error"] = job.get("error")
            if job["kind"] == "hyperframes":
                generated = job.get("hyperframes")
                if (generated and generated["revision"] == tape.revision
                        and generated["variant"] == access.variant
                        and generated["asset"]["sha256"] in access.composition):
                    result["hyperframes"] = {k:v for k,v in generated.items() if k != "session"}
                if job["status"] == "error":
                    result["error"] = job.get("error")
            report = job.get("benchmark")
            if job.get("missing_vad"):
                result["missing_vad"] = True
            if report and report["revision"] == tape.revision and report["variant"] == access.variant:
                takes_out = report["takes"]
                if not access.text:
                    takes_out = []
                    for item in report["takes"]:
                        ev = item.get("evidence")
                        if isinstance(ev, dict):
                            sanitized_cands = [
                                {k: v for k, v in c.items() if k not in ("left_word", "right_word")}
                                for c in ev.get("candidates", ())
                            ]
                            ev = {**ev, "candidates": sanitized_cands}
                            takes_out.append({**item, "evidence": ev})
                        else:
                            takes_out.append(item)
                result["benchmark"] = {"revision":tape.revision,"takes":takes_out}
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
        if op == "pausio_validate_montage_edits":
            return self.validate(access, studio, args)
        if op in ("pausio_stage_montage_edits", "pausio_apply_montage_edits"):
            direct = op == "pausio_apply_montage_edits"
            if direct and access.director is None:
                raise LibraryError("Autorizza AI Director in Studio per applicare direttamente le modifiche.")
            if direct and not access.director_capacity("batches"):
                raise LibraryError("Limite modifiche AI Director raggiunto. Riprova più tardi." if access.full_director else "Budget modifiche AI Director esaurito.")
            studio._keys(args, ("scope", "variant", "revision", "commands"))
            commands = args["commands"]
            montage_batch.check_batch_shape(commands)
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
                candidate = montage_batch.build_candidate(access, studio, lib, base, commands,
                                                          allowed=MONTAGE_EDIT_TYPES, check_tape=self.check_tape)
                if not access.summary().get("active"):
                    raise LibraryError("Consenso scaduto.")
                changes = {}
                if production_layers is not None:
                    from .production_service import guard
                    changes["changed_layers"] = guard(base, candidate, production_layers)
                if direct:
                    studio._check_sources(lib, access.session, candidate)
                    studio._save(lib, access.session, access.variant, candidate)
                    access.director_record("batches")
                    self.sharing = None
                    return {**changes, "applied": True, "revision": candidate.revision, "commands": len(commands),
                            "duration_ms": describe(candidate)["duration_ms"]}
                self.pending = {
                    "id": uuid.uuid4().hex, "session": access.session, "variant": access.variant,
                    "revision": base.revision, "base": fingerprint(base), "candidate": candidate,
                    "commands": commands, "before_ms": describe(base)["duration_ms"],
                    "after_ms": describe(candidate)["duration_ms"],
                    # Same report as pausio_validate_montage_edits, shown in Studio review.
                    "validation": {"ok": True, "errors": [], **montage_batch.report(
                        access, lib, base, candidate, duration=lambda t: describe(t)["duration_ms"])},
                }
                return {"proposal_id": self.pending["id"], "revision": base.revision,
                        "commands": len(commands), "duration_ms": self.pending["after_ms"], "applied": False}
        if not access.prepare:
            raise LibraryError("Preparazione non autorizzata.")
        if op == "pausio_generate_hyperframes_asset":
            studio._keys(args, ("scope", "variant", "revision", "start_ms", "recipe"))
            if not access.asset_upload:
                raise LibraryError("Autorizza l'importazione asset in Studio.")
            access.limit(access.uploads, 4)
            request = {"kind": "hyperframes", "start_ms": args["start_ms"], "recipe": args["recipe"]}
        elif op == "pausio_analyze_montage_face":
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
            if isinstance(args, dict) and args.get("kind") == "range":
                studio._keys(args, ("scope", "variant", "revision", "kind", "start_ms", "duration_ms"))
                request = {"kind": "range", "start_ms": args["start_ms"], "duration_ms": args["duration_ms"]}
            else:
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
        job = studio.start_job({**request, "session": access.session, "variant": access.variant,
                                "revision": tape.revision}, request_scope=access.scope)
        result = {"accepted": True, "kind": request["kind"], "shared_media": False}
        if request["kind"] == "range":
            # Effective (quantized, clamped) window; a cached range needs no render.
            result.update(window=job.get("window") or {k: job["range"][k] for k in ("start_ms", "duration_ms")},
                          status=job["status"], **({"range": job["range"]} if job.get("range") else {}))
        return result

    def validate(self, access, studio, args):
        """Dry run of stage/apply: same checks and builder, nothing persisted or staged.

        SP-04: ``recipe`` instead of ``commands`` expands a scene recipe into
        existing commands (only composition assets in the grant are visible).
        """
        keys, commands = montage_batch.request_commands(args, ("scope", "variant", "revision"))
        studio._keys(args, keys)
        if commands is not None:
            montage_batch.check_batch_shape(commands)
        access.limit(self.validations, VALIDATE_PER_MINUTE)
        with studio.library() as lib:
            base = self.bound(access, studio, lib, args)
            self.revision(base, args)
            recipe = None
            if commands is None:
                from . import composition_assets
                granted = [a for a in composition_assets.catalog(lib, access.session) if a["sha256"] in access.composition]
                recipe = montage_batch.plan_recipe(args["recipe"], base, granted)
                commands = recipe["commands"]
            if commands:
                candidate, errors, collection = montage_batch.validate_batch(
                    access, studio, lib, base, commands, allowed=MONTAGE_EDIT_TYPES, check_tape=self.check_tape)
            else:
                candidate, errors, collection = None, [], "none"
            blockers = []
            if access.director is not None:
                if base.view.approved:
                    blockers.append("approved_variant")
                if not access.director_capacity("batches"):
                    blockers.append("director_budget_exhausted")
            if self.pending and self.pending["base"] == fingerprint(base):
                blockers.append("pending_proposal")
            result = {"ok": not errors, "persisted": False, "variant": access.variant, "revision": base.revision,
                      "commands": len(commands), "errors": errors, "error_collection": collection,
                      "before_duration_ms": describe(base)["duration_ms"], "write_blockers": blockers,
                      "mode": "apply" if access.director is not None else "stage"}
            if candidate is not None:
                result.update(montage_batch.report(access, lib, base, candidate,
                                                   duration=lambda t: describe(t)["duration_ms"]))
            else:
                result.update({k: None for k in montage_batch.REPORT_KEYS})
            if recipe is not None:
                montage_batch.merge_recipe(result, recipe)
        if not access.summary().get("active"):
            raise LibraryError("Consenso scaduto.")
        return result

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
