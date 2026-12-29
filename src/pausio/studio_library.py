"""Local Studio session workspace: shared registry, canonical ProjectTape v11.

All durable edits are SQLite transactions; one active preparation/render per
Studio, SQLite serializes costly writers across other local Studio/CLI processes.
"""
from __future__ import annotations

from collections import OrderedDict, deque
from contextlib import contextmanager, nullcontext
import hashlib
from dataclasses import asdict
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import tempfile
import uuid

from pausio import library_jobs as batches
from pausio import composition_assets as assets
from pausio.library_sharing import PackSharing
from pausio.brand_outro import tail_ms
from pausio.domain import Interval
from pausio.captions import CAPTION_STYLES, propose_captions
from pausio.planner import CUT_PRESETS, policy_from_cut_settings, propose_segments
from pausio.word_alignment import speech_protection
from pausio.scene_templates import catalog as scene_template_catalog
from pausio.visual_fx_auto import propose_montage_visual_fx
from pausio.evidence_pack import EvidencePack, PACK_TTL_S, build_pack, validate_windows
from pausio.library_media import PROXY_PROFILES, ffmpeg_identity
from pausio.media import MediaError, detect_silences, probe, render
from pausio import montage_range
from pausio import montage_variants
from pausio import style_profiles
from pausio import timeline_remap
from pausio import montage_signal_qc as signal_qc
from pausio import hyperframes_job
from pausio import scene_recipes
from pausio.local_asr import LocalASRError, validate_asr_settings
from pausio.project_commands import MAX_MULTI_CLIPS
from pausio.media_library import (MediaLibrary, LibraryError, DEFAULT_MAX_BYTES,
                                  MAX_BATCH, _digest, _id, _private_directory)
from pausio.project_commands import (ProjectTape, ProjectFormatError, MULTI_SOURCE_MEDIA,
                                     multi_output_clips, multi_output_captions, multi_output_graphics, default_audio_mix, MULTI_TYPES)


from .session_access import SessionAccess


# Measured audio reports kept per variant and kind after their render is replaced (D4).
MEASURE_KINDS = ("preview", "review")
MEASURE_KEEP = 64
MAX_PREVIEW_QUEUE = 8
MAX_PREVIEW_RECENT = 24

class SessionStudio:
    def __init__(self, directory: Path | None = None):
        self.directory = directory
        self.lock = threading.RLock()
        from .sound_library import SoundSync
        self.sound_sync = SoundSync()
        self.quality_lock = threading.Lock()
        self.verify_lock = threading.Lock()
        self.verified = OrderedDict()
        self._waveforms: OrderedDict[tuple[str, str], dict] = OrderedDict()
        self.job = {"status": "idle", "kind": None, "done": 0, "total": 0, "error": None}
        self.worker: threading.Thread | None = None
        self.preview_queue: deque[dict] = deque()
        self.preview_active: dict | None = None
        self.preview_recent: OrderedDict[str, dict] = OrderedDict()
        self.preview_worker: threading.Thread | None = None
        self.pack: EvidencePack | None = None
        self.pack_timer: threading.Timer | None = None
        self.sharing = PackSharing()
        self.access = SessionAccess()
        self.job_scope = None
        self.closed = False
        from .sound_library import DRIVE_ENV
        if Path(os.environ.get(DRIVE_ENV, "")).is_absolute():
            self.sound_sync.start(self, None)
        self.stop_batch = threading.Event()

    def library(self):
        return MediaLibrary(self.directory)

    @contextmanager
    def mutation(self):
        with self.lock:
            if self.closed:
                raise LibraryError("Studio chiuso.")
            if self.job["status"] == "running":
                raise LibraryError("Operazione in corso; attendi il completamento.")
            yield

    @staticmethod
    def _keys(body, keys):
        if not isinstance(body, dict) or set(body) != set(keys):
            raise LibraryError("Parametri non validi.")

    @staticmethod
    def _tape(lib, session, variant):
        lib._require_session(session)
        row = lib.db.execute("SELECT document FROM assemblies WHERE session_id=? AND variant=?",
                             (session, _id(variant))).fetchone()
        if row is None:
            raise LibraryError("Variante non trovata.")
        tape = ProjectTape.from_dict(json.loads(row["document"]))
        if not tape.is_multi_source:
            raise LibraryError("Progetto non multi-sorgente.")
        return tape

    @staticmethod
    def _save(lib, session, variant, tape):
        lib.db.execute("UPDATE assemblies SET document=? WHERE session_id=? AND variant=?",
                       (json.dumps(tape.as_dict(), ensure_ascii=False), session, variant))

    @staticmethod
    def _source(lib, session, asset):
        row = lib._asset(session, asset)
        meta = json.loads(row["metadata"])
        return {"sha256": asset, "filename": row["label"],
                "duration_ms": meta["duration_ms"], "has_audio": meta["has_audio"]}

    @staticmethod
    def _check_sources(lib, session, tape, *, verify=False, history=False):
        sources = [c["source"] for c in tape.view.clips]
        if history:
            sources += [c["payload"]["source"] for c in tape.commands if c["type"] == "clip.add"]
            sources += [clip["source"] for c in tape.commands if c["type"] == "clip.replace" for clip in c["payload"]["clips"]]
        resolved = {}
        for source in sources:
            asset = source["sha256"]
            actual = SessionStudio._source(lib, session, asset)
            if any(actual[k] != source[k] for k in ("duration_ms", "has_audio")):
                raise LibraryError("Metadati del take non corrispondenti al progetto.")
            if verify and asset not in resolved:
                resolved[asset] = lib.original(session, asset)
        composition = [(row, "audio") for row in tape.view.audio_clips] + [(row, "image") for row in tape.view.image_overlays] + [(row, "video") for row in tape.view.video_overlays]
        if history:
            historical_audio = {}
            for cmd in tape.commands:
                if cmd["type"] == "audio.add":
                    row = cmd["payload"]["clip"]
                    historical_audio[row["id"]] = dict(row)
                    composition.append((row, "audio"))
                elif cmd["type"] == "audio.update":
                    row = historical_audio[cmd["payload"]["clip_id"]]
                    row = {**row, **{k:v for k,v in cmd["payload"].items() if k != "clip_id"}}
                    historical_audio[row["id"]] = row
                    composition.append((row, "audio"))
                elif cmd["type"] in ("image.overlay.add", "image.overlay.update"):
                    composition.append((cmd["payload"]["image"], "image"))
                elif cmd["type"] in ("video.overlay.add", "video.overlay.update"):
                    composition.append((cmd["payload"]["video"], "video"))
        for clip, kind in composition:
            row = assets.get(lib, session, clip["asset_sha256"])
            if (row["filename"] != clip["filename"] or (row["role"] not in ({"music","riser","sfx","voiceover"} if kind == "audio" else {kind})) or
                    (kind != "image" and clip["duration_ms"] + clip.get("source_start_ms", 0) > row["duration_ms"])):
                raise LibraryError("Identità, formato o durata asset non corrispondenti.")
            if verify:
                resolved[row["sha256"]] = assets.path(lib, session, row)
        return resolved

    @staticmethod
    def _artifact(lib, session, variant, tape, kind):
        if kind not in {"preview", "review", "export"}:
            raise LibraryError("Tipo di render non valido.")
        directory = _private_directory(_private_directory(_private_directory(lib.root / "assemblies") / _id(session)) / _id(variant))
        digest = hashlib.sha256(json.dumps(tape.as_dict(), sort_keys=True).encode()).hexdigest()
        return directory / f"{kind}-{digest}.mp4"

    def state(self, session=None, variant=None):
        with self.library() as lib:
            with self.lock:
                access = self.access.summary()
                if access.get("full_director"):
                    self.access.refresh_composition(lib)
                    access = self.access.summary()
                pending_proposal = self.access.montage.public(session, variant)
            result = {"director_ui_version": 3, "mcp_access": access, "agent_proposal": pending_proposal, "sessions": lib.list_sessions(), "takes": [], "variants": [], "project": None,
                      "max_asset_bytes": lib.max_asset_bytes, "job": dict(self.job),
                      "preview_queue": self._preview_queue_summary(session, variant),
                      "evidence_pack": self.pack_summary(session)}
            if session:
                result["batch"] = batches.summary(lib, session)
                result["takes"] = lib.list_media(session)
                result["composition_assets"] = assets.catalog(lib, session)
                result["variants"] = [r["variant"] for r in lib.db.execute(
                    "SELECT variant FROM assemblies WHERE session_id=? ORDER BY variant", (session,))]
                if variant:
                    tape = self._tape(lib, session, variant)
                    clips = multi_output_clips(tape)
                    monitor_view = asdict(tape.view)
                    for key in ("audio_clips", "approved"):
                        monitor_view.pop(key, None)
                    monitor_key = hashlib.sha256(json.dumps(monitor_view, sort_keys=True).encode()).hexdigest()
                    result["project"] = {"monitor_key": monitor_key, "revision": tape.revision, "clips": clips, "approved": tape.view.approved,
                                         "can_undo": tape.can_undo, "can_redo": tape.can_redo,
                                         "duration_ms": clips[-1]["output_end_ms"] if clips else 0,
                                         "audio_master": tape.view.multi_audio, "audio_mix": tape.view.audio_mix,
                                         "audio_clips": list(tape.view.audio_clips), "image_overlays": list(tape.view.image_overlays), "video_overlays": list(tape.view.video_overlays),
                                         "graphic_overlays": list(tape.view.graphic_overlays),
                                         "source_captions": list(tape.view.source_captions),
                                         "caption_style": tape.view.caption_style,
                                         "caption_config": tape.view.caption_config,
                                         "style_profile": tape.view.style_profile,
                                         "style_caption_matches": style_profiles.caption_matches(
                                             tape.view.style_profile, tape.view.caption_config),
                                         "style_catalog": style_profiles.catalog(),
                                         "caption_count": len(multi_output_captions(tape)),
                                         "video_fx": list(tape.view.video_fx),
                                         "video_transitions": list(tape.view.video_transitions),
                                         "scene_templates": list(tape.view.scene_templates),
                                         "scene_catalog": scene_template_catalog(),
                                         "recipe_catalog": scene_recipes.catalog(),
                                         "hyperframes": hyperframes_job.discovery(),
                                         "sharing": self.access.montage.share_state(tape, self.access) if access.get("edit") and
                                                    access.get("session")==session and (access.get("full_director") or access.get("variant")==variant) else {"frames":False,"audio":False},
                                         "preview_audio": self._audio_report(lib, session, variant, tape, "preview"),
                                         "export_audio": self._audio_report(lib, session, variant, tape, "export"),
                                         "review_ready": self._ready(lib, session, variant, tape, "review"),
                                         "preview_ready": self._ready(lib, session, variant, tape, "preview"),
                                         "preview_ranges": montage_range.listing(lib, session, variant, tape),
                                         "export_ready": self._ready(lib, session, variant, tape, "export")}
            return result

    @staticmethod
    def _report_path(output, actual=None):
        # A report belongs to one concrete encoded file, not just the command
        # revision. Rename on the same filesystem preserves the file signature.
        st = (actual or output).stat()
        stamp = hashlib.sha256(f"{st.st_dev}:{st.st_ino}:{st.st_size}:{st.st_mtime_ns}".encode()).hexdigest()
        return output.with_name(f"{output.stem}-audio-{stamp}.json")

    def _audio_report(self, lib, session, variant, tape, kind):
        if kind == "export" and not tape.view.approved:
            return None
        output = self._artifact(lib, session, variant, tape, kind)
        try:
            if output.is_symlink() or not output.is_file():
                return None
            path = self._report_path(output)
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024:
                return None
            return self._valid_report(json.loads(path.read_text(encoding="utf-8")), tape)
        except (OSError, ValueError, TypeError, OverflowError):
            return None

    def _valid_report(self, report, tape):
        """The audio report if it is well formed and belongs to this tape's audio settings and clips."""
        try:
            fields = {"schema_version", "settings", "clips", "baseline", "pre_master", "effective_target_lufs",
                      "method", "warnings", "output", "target_status", "ffmpeg"}
            if (not isinstance(report, dict) or set(report) != fields
                    or type(report["schema_version"]) is not int or report["schema_version"] != 1
                    or report["settings"] != tape.view.multi_audio
                    or report["method"] not in ("original", "manual-gain-limiter", "two-pass-loudnorm",
                                                 "low-signal-limiter", "no-audio")
                    or report["target_status"] not in ("met", "outside-target", "unmeasurable",
                                                        "not-requested", "no-audio")
                    or not isinstance(report["ffmpeg"], str) or len(report["ffmpeg"]) > 256
                    or not isinstance(report["warnings"], list) or len(report["warnings"]) > 8
                    or any(not isinstance(w, str) or len(w) > 250 for w in report["warnings"])
                    or not isinstance(report["clips"], list) or len(report["clips"]) > MAX_MULTI_CLIPS):
                return None
            def finite(value):
                return value is None or (type(value) in (int, float) and math.isfinite(value) and -200 <= value <= 200)
            for summary in (report["output"], report["baseline"], report["pre_master"]):
                if summary is not None and (not isinstance(summary, dict) or set(summary) != {
                        "integrated_lufs", "true_peak_dbtp", "loudness_range_lu"} or
                        not all(finite(v) for v in summary.values())):
                    return None
            if not finite(report["effective_target_lufs"]):
                return None
            expected = [c["clip_id"] for c in tape.view.clips] if any(c["source"]["has_audio"] for c in tape.view.clips) or tape.view.audio_clips else []
            ids = []
            for row in report["clips"]:
                if (not isinstance(row, dict) or set(row) != {"clip_id", "measured_lufs", "auto_gain_db", "manual_gain_db",
                       "applied_gain_db", "status"} or not isinstance(row["clip_id"], str)
                       or row["status"] not in ("disabled", "too-short", "low-signal", "bounded", "measured", "no-audio")
                       or not all(finite(row[k]) for k in ("measured_lufs", "auto_gain_db", "manual_gain_db", "applied_gain_db"))):
                    return None
                ids.append(row["clip_id"])
            if ids != expected or (report["output"] is None) != (not expected):
                return None
            return report
        except (OSError, ValueError, TypeError, OverflowError):
            return None

    @staticmethod
    def _measure_path(output):
        # One small record per content-addressed render; the video may be gone.
        return output.parent / "measurements" / f"{output.stem}.json"

    def _measured_report(self, lib, session, variant, tape, kind):
        """Validated audio report of this exact tape document from the bounded
        measurement ledger. It survives the replacement of the render it came
        from; nothing is ever re-measured or guessed."""
        if kind not in MEASURE_KINDS:
            return None
        path = self._measure_path(self._artifact(lib, session, variant, tape, kind))
        try:
            if path.parent.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size > 72 * 1024:
                return None
            entry = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(entry, dict) or set(entry) != {"schema_version", "kind", "report"}
                    or entry["schema_version"] != 1 or entry["kind"] != kind):
                return None
            return self._valid_report(entry["report"], tape)
        except (OSError, ValueError, TypeError, OverflowError):
            return None

    def _record_measure(self, output, kind, report):
        """Keep the measured report of a published render; best effort, bounded."""
        if kind not in MEASURE_KINDS:
            return
        path = self._measure_path(output)
        try:
            folder = _private_directory(path.parent)
            raw = json.dumps({"schema_version": 1, "kind": kind, "report": report},
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
            staged = folder / f".{uuid.uuid4().hex}.tmp"
            with staged.open("xb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            staged.replace(path)
            pattern = re.compile(kind + r"-[0-9a-f]{64}\.json")
            rows = sorted((q for q in folder.glob(kind + "-*.json")
                           if pattern.fullmatch(q.name) and not q.is_symlink() and q.is_file()),
                          key=lambda q: q.stat().st_mtime_ns, reverse=True)
            for old in rows[MEASURE_KEEP:]:
                old.unlink(missing_ok=True)
        except (OSError, ValueError, LibraryError):
            pass  # the render itself is published; history comparison just stays unknown

    def _ready(self, lib, session, variant, tape, kind):
        path = self._artifact(lib, session, variant, tape, kind)
        ready = (kind != "export" or tape.view.approved) and not path.is_symlink() and path.is_file() and path.stat().st_size > 0
        # Old, unprocessed v11 renders remain playable. Mastered renders must
        # have their measured report; a crash between publications fails closed.
        processed = tape.view.multi_audio["enabled"] or any(c.get("gain_db", 0) for c in tape.view.clips) or bool(tape.view.audio_clips) or tape.view.audio_mix != default_audio_mix()
        return bool(ready and (not processed or self._audio_report(lib, session, variant, tape, kind) is not None))

    def import_stream(self, session, filename, stream, size, *, role=None):
        # Do not hold the state lock during an upload; polling remains responsive.
        with self.lock:
            if self.job["status"] == "running":
                raise LibraryError("Operazione in corso.")
            self.job_scope = None
            self.job = {"status": "running", "kind": "import", "done": 0, "total": 1, "error": None}
        try:
            with self.library() as lib:
                result = lib.import_stream(session, filename, stream, size) if role is None else assets.ingest(lib, session, filename, stream, size, role)
            self.job = {"status": "done", "kind": "import", "done": 1, "total": 1, "error": None}
            return result
        except BaseException:
            self.job = {"status": "error", "kind": "import", "done": 0, "total": 1,
                        "error": "Importazione non riuscita; riprova il file."}
            raise

    def mutate(self, action, body):
        with self.mutation(), self.library() as lib:
            if action == "create":
                self._keys(body, ("session", "title"))
                lib.create_session(body["session"], body["title"])
            elif action == "variant":
                self._keys(body, ("session", "variant"))
                with lib._write():
                    montage_variants.create(lib, body["session"], body["variant"])
            elif action == "duplicate-variant":
                # Same service as pausio_duplicate_variant; the copy is unapproved.
                keys = ("session", "source", "variant", "history", "editorial_notebook", "brand")
                self._keys(body, keys + (("revision",) if "revision" in body else ()))
                with lib._write():
                    if "revision" in body:
                        original = self._tape(lib, body["session"], body["source"])
                        if type(body["revision"]) is not int or body["revision"] != original.revision:
                            raise LibraryError("Versione non aggiornata. Ricarica prima di copiare.")
                    montage_variants.duplicate(self, lib, body["session"], body["source"], body["variant"],
                                               history=body["history"], editorial_notebook=body["editorial_notebook"],
                                               brand=body["brand"])
            elif action in {"command", "command-batch", "import-project"}:
                self._keys(body, ("session", "variant", "revision", "type", "payload") if action == "command" else
                           ("session", "variant", "revision", "commands") if action == "command-batch" else
                           ("session", "variant", "revision", "document"))
                session, variant = body["session"], body["variant"]
                with lib._write():
                    tape = self._tape(lib, session, variant)
                    if type(body["revision"]) is not int or body["revision"] != tape.revision:
                        raise LibraryError("Versione non aggiornata; ricarica il montaggio.")
                    if action == "import-project":
                        imported = ProjectTape.from_dict(body["document"])
                        if not imported.is_multi_source:
                            raise LibraryError("Importa un progetto multi-sorgente v11.")
                        self._check_sources(lib, session, imported, verify=True, history=True)
                        # Preserve complete history and bump concurrency revision;
                        # an imported approval cannot trigger an export by itself.
                        tape = ProjectTape(imported.media, imported.commands, history_cursor=imported.history_cursor,
                                           revision=max(tape.revision + 1, imported.revision))
                    elif action == "command-batch":
                        # Same montage_batch builder as the Studio dry run and MCP.
                        from pausio import studio_command_editor
                        tape = studio_command_editor.build(self, lib, session, tape, body["commands"])
                    else:
                        tape = self.edit_tape(lib, session, tape, body["type"], body["payload"])
                    self._save(lib, session, variant, tape)
                # Final approval, including an imported approved tape, ends the
                # director's working grant. No remote final approval is possible.
                grant = self.access.summary()
                if (tape.view.approved and grant.get("director") is not None
                        and not grant.get("full_director")
                        and grant.get("session") == session and grant.get("variant") == variant):
                    self.access.revoke()
            elif action == "clear-proxies":
                self._keys(body, ("confirm",))
                return lib.clear_proxies(confirm=body["confirm"])
            else:
                raise LibraryError("Operazione sconosciuta.")
        return self.state(body.get("session"), body.get("variant"))

    def suggest_visual_fx(self, body):
        self._keys(body, ("session","variant","revision","preset"))
        with self.library() as lib:
            tape = self._tape(lib, body["session"], body["variant"])
            if type(body["revision"]) is not int or body["revision"] != tape.revision:
                raise LibraryError("Versione non aggiornata; ricarica il montaggio.")
            return propose_montage_visual_fx(tape, body["preset"])

    def edit_tape(self, lib, session, tape, kind, payload):
        """One UI/agent candidate builder; caller owns transaction and revision check."""
        if kind in ("history.undo", "history.redo"):
            self._keys(payload, ())
            tape = tape.undo() if kind == "history.undo" else tape.redo()
        elif kind == "caption.sources.generate":
            tape = tape.append("caption.sources.set", self._caption_payload(lib, session, tape, payload))
        elif isinstance(kind, str) and kind in MULTI_TYPES:
            def resolve_clip(row):
                keys = ("asset_id", "start_ms", "end_ms")
                self._keys(row, (*keys, "clip_id") if isinstance(row, dict) and "clip_id" in row else keys)
                return {"clip_id": row.get("clip_id", uuid.uuid4().hex),
                        "source": self._source(lib, session, row["asset_id"]),
                        "start_ms": row["start_ms"], "end_ms": row["end_ms"]}
            if kind == "clip.add":
                payload = resolve_clip(payload)
            elif kind == "clip.replace":
                self._keys(payload, ("clips",))
                if not isinstance(payload["clips"], list) or not 1 <= len(payload["clips"]) <= MAX_MULTI_CLIPS:
                    raise LibraryError("Proposta: da 1 a 24 clip.")
                payload = {"clips": [resolve_clip(c) for c in payload["clips"]]}
            elif kind == "style.profile.apply":
                # Clients send {profile_id, version, overrides}; the canonical
                # event also stores the resolved tokens (replay-stable).
                try:
                    payload = style_profiles.request_payload(payload)
                except style_profiles.StyleProfileError as exc:
                    raise LibraryError(str(exc)) from exc
            tape = tape.append(kind, payload)
        else:
            raise LibraryError("Comando multi-sorgente non valido.")
        self._check_sources(lib, session, tape)
        return tape

    def _caption_payload(self, lib, session, tape, body):
        """Generate draft edit cues, not raw ASR; cache choices are explicit."""
        if isinstance(body, dict) and "style" not in body:
            body = {**body, "style": "compact_vivo"}
        self._keys(body, ("style", "transcripts"))
        if body["style"] not in CAPTION_STYLES or not isinstance(body["transcripts"], dict):
            raise LibraryError("Parametri sottotitoli non validi.")
        active = {c["source"]["sha256"]: c["source"] for c in tape.view.clips if c["source"]["has_audio"]}
        if not active or set(body["transcripts"]) != set(active):
            raise LibraryError("Trascrivi prima tutti i take audio del montaggio.")
        entries = []
        for sha, source in active.items():
            transcript = lib.transcript(session, sha, body["transcripts"][sha])
            # Export only caption cues relevant to this variant, not the
            # complete raw transcript of unused takes or intervals.
            intervals = [(c["start_ms"], c["end_ms"]) for c in tape.view.clips if c["source"]["sha256"] == sha]
            relevant = {**transcript, "segments": [
                seg for seg in transcript["segments"]
                if any(seg["start_ms"] < b and seg["end_ms"] > a for a, b in intervals)]}
            cues = [{"id": uuid.uuid4().hex, **cue}
                    for cue in propose_captions(relevant, source_duration_ms=source["duration_ms"])
                    if any(cue["start_ms"] < b and cue["end_ms"] > a for a, b in intervals)]
            if cues:
                entries.append({"sha256": sha, "cues": cues})
        if not entries:
            raise LibraryError("Nessuna frase trascritta negli intervalli mantenuti.")
        return {"sources": entries, "style": body["style"]}

    def project(self, session, variant):
        with self.library() as lib:
            return self._tape(lib, session, variant).as_dict()

    @staticmethod
    def _assets(lib, session, assets):
        if (not isinstance(assets, list) or not 1 <= len(assets) <= MAX_BATCH or
                any(not isinstance(a, str) for a in assets) or len(set(assets)) != len(assets)):
            raise LibraryError("Seleziona da 1 a 32 take distinti.")
        for asset in assets:
            lib._asset(session, asset)

    def observation(self, session, asset, kind, cache_key):
        with self.library() as lib:
            if kind == "audio-qc":
                return lib.audio_qc(session, asset, cache_key)
            if kind == "transcript":
                return lib.transcript(session, asset, cache_key)
            raise LibraryError("Tipo di osservazione sconosciuto.")

    @staticmethod
    def _cached_transcript(lib, session, asset, *, take=None):
        """Use the first available cache in canonical key order (same as evidence)."""
        if take is None:
            take = next(t for t in lib.list_media(session) if t["asset_id"] == asset)
        record = next((r for r in take["derived"] if r["kind"] == "transcript" and r["present"]), None)
        return (record["cache_key"], lib.transcript(session, asset, record["cache_key"])) if record else (None, None)

    def evidence(self, body, *, _lib=None):
        self._keys(body, ("session", "assets", "include_transcripts"))
        session = body["session"]
        if type(body["include_transcripts"]) is not bool:
            raise LibraryError("Consenso trascrizioni non valido.")
        with (self.library() if _lib is None else nullcontext(_lib)) as lib:
            self._assets(lib, session, body["assets"])
            takes = []
            total = 0
            for take in lib.list_media(session):
                asset = take["asset_id"]
                if asset not in body["assets"]:
                    continue
                evidence = {"asset_id": asset, "label": take["label"], "duration_ms": take["metadata"]["duration_ms"],
                            "has_audio": take["metadata"]["has_audio"], "audio_qc": None, "transcript": None}
                for kind in ("audio-qc", "transcript"):
                    if kind == "transcript" and not body["include_transcripts"]:
                        continue
                    if kind == "transcript":
                        key, obs = self._cached_transcript(lib, session, asset, take=take)
                        if obs is not None:
                            # Preserve genuine source word clocks under existing text
                            # consent. No paths, model internals or media bytes.
                            summary = speech_protection(evidence["duration_ms"], obs).summary
                            evidence[kind] = {"cache_key": key, "data": {
                                "model": obs["model"], "language": obs["language"],
                                "segments": obs["segments"],
                                "word_timestamps_available": obs["word_timestamps_available"],
                                "alignment": summary}}
                        continue
                    record = next((r for r in take["derived"] if r["kind"] == kind and r["present"]), None)
                    if record:
                        obs = lib.audio_qc(session, asset, record["cache_key"])
                        evidence["audio_qc"] = {"cache_key": record["cache_key"], "data": obs}
                total += len(json.dumps(evidence, ensure_ascii=False).encode())
                if total > 3 * 1024 * 1024:
                    raise LibraryError("Dossier troppo grande; seleziona meno take o escludi le trascrizioni.")
                takes.append(evidence)
            variants = [{"variant": r["variant"], "expected_revision": self._tape(lib, session, r["variant"]).revision}
                        for r in lib.db.execute("SELECT variant FROM assemblies WHERE session_id=? ORDER BY variant LIMIT 100", (session,))]
            return {"format": "pausio.take-evidence", "schema_version": 1, "session": session,
                    "transcripts_included": body["include_transcripts"], "takes": takes, "variants": variants,
                    "instructions": "Quiet intervals measure signal level, not speech pauses. ASR timestamps are approximate. "
                    "Return a separate JSON proposal per variant: format=pausio.montage-proposal, schema_version=1, "
                    "session, variant, expected_revision, clips=[{asset_id,start_ms,end_ms}]. "
                    "Use original source milliseconds; 1–24 clips, minimum 100 ms each, max total 600000 ms. "
                    "Do not invent timestamps. Human review and separate export approval required."}

    def share_pack(self, body):
        with self.lock:
            if self.pack_summary(body.get("session")) is None or self.pack.token != body.get("token"):
                raise LibraryError("Pacchetto scaduto.")
            return self.sharing.grant(body)

    def _drop_pack(self):
        self.sharing.revoke()
        if self.pack_timer is not None:
            self.pack_timer.cancel()
            self.pack_timer = None
        self.pack = None

    def close(self):
        # Server shutdown revokes packaged private media even if a daemon
        # observation job is still finishing in this process.
        with self.lock:
            self.stop_batch.set()
            self.closed = True
            self.preview_queue.clear()
            self.access.revoke()
            self._drop_pack()

    def _preview_queue_summary(self, session=None, variant=None):
        if not session or not variant:
            return {"active": None, "queued": [], "recent": []}
        fields = ("token", "phase", "analysis_id", "alternative_id", "revision", "status", "error", "label")
        with self.lock:
            active = None
            if (
                self.preview_active
                and self.preview_active["session"] == session
                and self.preview_active["variant"] == variant
            ):
                active = {k: self.preview_active.get(k) for k in fields}
            queued = []
            pos = 0
            for item in self.preview_queue:
                if item["session"] == session and item["variant"] == variant:
                    pos += 1
                    queued.append({
                        "token": item["token"],
                        "phase": item["phase"],
                        "analysis_id": item["analysis_id"],
                        "alternative_id": item["alternative_id"],
                        "revision": item["revision"],
                        "label": item.get("label"),
                        "status": "queued",
                        "position": pos,
                        "error": None,
                    })
            recent = [
                {k: rec.get(k) for k in fields}
                for rec in self.preview_recent.values()
                if rec["session"] == session and rec["variant"] == variant
            ]
            return {"active": active, "queued": queued, "recent": recent}

    def _cancel_workflow_preview(self, body):
        allowed = {"kind", "session", "variant", "token"}
        if not isinstance(body, dict) or not set(body).issubset(allowed) or not {"kind", "session", "variant"}.issubset(body):
            raise LibraryError("Parametri cancellazione coda non validi.")
        session, variant = body["session"], body["variant"]
        token = body.get("token")
        if not isinstance(session, str) or not isinstance(variant, str):
            raise LibraryError("Sessione o variante non valida.")
        if token is not None and not isinstance(token, str):
            raise LibraryError("Token anteprima non valido.")
        removed = 0
        with self.lock:
            kept = deque()
            for item in self.preview_queue:
                match = (
                    item["session"] == session
                    and item["variant"] == variant
                    and (token is None or item["token"] == token)
                )
                if match:
                    removed += 1
                else:
                    kept.append(item)
            self.preview_queue = kept
        return {
            "status": "ok",
            "kind": "workflow-preview-cancel",
            "removed": removed,
            "session": session,
            "variant": variant,
        }

    def _find_alternative_label(self, state, phase, analysis_id, alternative_id):
        phase_data = (state.get("phases") or {}).get(phase) or {}
        candidates = []
        if phase_data.get("analysis"):
            candidates.append(phase_data["analysis"])
        for grouped in (phase_data.get("by_source") or {}).values():
            if grouped:
                candidates.append(grouped)
        for analysis in candidates:
            if analysis.get("analysis_id") != analysis_id:
                continue
            for alt in analysis.get("alternatives") or []:
                if alt.get("alternative_id") == alternative_id:
                    title = str(alt.get("title") or "").strip()
                    rank = alt.get("rank")
                    if title and rank is not None:
                        return f"#{rank} · {title}"
                    return title or alternative_id
        return alternative_id

    def _enqueue_workflow_preview(self, body):
        from . import editorial_workflow_service as wf_svc
        self._keys(body, ("kind", "session", "variant", "revision", "phase", "analysis_id", "alternative_id"))
        session, variant = body["session"], body["variant"]
        with self.lock:
            if self.closed:
                raise LibraryError("Studio chiuso.")
        with self.library() as lib:
            tape = self._tape(lib, session, variant)
            if type(body["revision"]) is not int or tape.revision != body["revision"]:
                raise LibraryError("Versione non aggiornata.")
            takes = lib.list_media(session)
            state = wf_svc._compute_state(self, lib, session, variant, tape, takes)
            candidate, token = wf_svc.build_candidate_tape(
                self,
                lib,
                session,
                variant,
                tape,
                state,
                body["phase"],
                body["analysis_id"],
                body["alternative_id"],
            )
            if not candidate.view.clips:
                raise LibraryError("Nessuna clip nella configurazione selezionata.")
            duration_ms = timeline_remap.total_output_ms(candidate.view.clips) + tail_ms(candidate)
            if duration_ms > 180_000:
                raise LibraryError("Anteprima configurazione limitata a 3 minuti.")
            label = self._find_alternative_label(
                state,
                body["phase"],
                body["analysis_id"],
                body["alternative_id"],
            )
            out = wf_svc.preview_path(self, lib, session, variant, tape, token)
            if out.is_file() and not out.is_symlink():
                return {
                    "status": "done",
                    "kind": "workflow-preview",
                    "done": 1,
                    "total": 1,
                    "reused": True,
                    "error": None,
                    "session": session,
                    "variant": variant,
                    "token": token,
                }
        item = {
            "session": session,
            "variant": variant,
            "revision": body["revision"],
            "phase": body["phase"],
            "analysis_id": body["analysis_id"],
            "alternative_id": body["alternative_id"],
            "token": token,
            "label": label,
        }
        with self.lock:
            if self.closed:
                raise LibraryError("Studio chiuso.")
            if (
                self.preview_active
                and self.preview_active["session"] == session
                and self.preview_active["variant"] == variant
                and self.preview_active["token"] == token
            ):
                return {
                    "status": "running",
                    "kind": "workflow-preview",
                    "token": token,
                    "position": 0,
                    "session": session,
                    "variant": variant,
                }
            for idx, existing in enumerate(self.preview_queue, 1):
                if (
                    existing["session"] == session
                    and existing["variant"] == variant
                    and existing["token"] == token
                ):
                    return {
                        "status": "queued",
                        "kind": "workflow-preview",
                        "token": token,
                        "position": idx,
                        "session": session,
                        "variant": variant,
                    }
            if len(self.preview_queue) >= MAX_PREVIEW_QUEUE:
                raise LibraryError("Coda anteprime piena (massimo 8 in attesa). Attendi il completamento.")
            self.preview_recent.pop(token, None)
            self.preview_queue.append(item)
            running_now = self.preview_active is None and len(self.preview_queue) == 1
            position = 0 if running_now else len(self.preview_queue)
            if self.preview_worker is None or not self.preview_worker.is_alive():
                self.preview_worker = threading.Thread(target=self._run_preview_queue, daemon=True)
                self.preview_worker.start()
            return {
                "status": "running" if running_now else "queued",
                "kind": "workflow-preview",
                "token": token,
                "position": position,
                "session": session,
                "variant": variant,
            }

    def _run_preview_queue(self):
        from . import editorial_workflow_service as wf_svc
        while True:
            with self.lock:
                if self.closed or not self.preview_queue:
                    self.preview_active = None
                    return
                item = self.preview_queue.popleft()
                self.preview_active = {**item, "status": "running", "error": None}
            status, error = "error", "Anteprima non riuscita; riprova."
            try:
                session, variant = item["session"], item["variant"]
                with self.library() as lib:
                    tape = self._tape(lib, session, variant)
                    if tape.revision != item["revision"]:
                        raise LibraryError("Il montaggio è cambiato; aggiorna lo stato e riprova.")
                    takes = lib.list_media(session)
                    state = wf_svc._compute_state(self, lib, session, variant, tape, takes)
                    candidate, token = wf_svc.build_candidate_tape(
                        self,
                        lib,
                        session,
                        variant,
                        tape,
                        state,
                        item["phase"],
                        item["analysis_id"],
                        item["alternative_id"],
                    )
                    if token != item["token"]:
                        raise LibraryError("Configurazione anteprima cambiata. Ricalcola la proposta.")
                    paths = self._check_sources(lib, session, candidate, verify=True)
                    clips = candidate.view.clips
                    duration = timeline_remap.total_output_ms(clips) + tail_ms(candidate)
                    out = wf_svc.preview_path(self, lib, session, variant, tape, token)
                    lib._space(64 * 1024**2)
                    segments, inputs, options = self._render_inputs(candidate, paths)
                size = (360, 640)
                if not out.is_file() or out.is_symlink():
                    with tempfile.TemporaryDirectory(prefix=".wfprev-", dir=out.parent) as tmp:
                        staged = Path(tmp) / "preview.mp4"
                        render(inputs[0][0], staged, segments, size=size, **options)
                        if staged.stat().st_size > 64 * 1024**2:
                            raise LibraryError("Anteprima oltre 64 MiB.")
                        info = probe(staged)
                        if (
                            abs(info.duration_ms - duration) > max(150, len(clips) * 50)
                            or (info.width, info.height) != size
                            or info.has_audio != (any(a for _, a in inputs) or bool(candidate.view.audio_clips) or bool(tail_ms(candidate)))
                        ):
                            raise LibraryError("Verifica anteprima fallita.")
                        staged.chmod(0o600)
                        staged.replace(out)
                previews = [
                    p
                    for p in out.parent.glob("wf-preview-*.mp4")
                    if re.fullmatch(r"wf-preview-[0-9a-f]{64}\.mp4", p.name)
                    and p.is_file()
                    and not p.is_symlink()
                ]
                previews.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                for old in previews[16:]:
                    old.unlink(missing_ok=True)
                status, error = "done", None
            except Exception as exc:
                status = "error"
                error = (
                    str(exc)[:180]
                    if isinstance(exc, (LibraryError, ProjectFormatError))
                    else "Anteprima non riuscita; originali e montaggio restano salvati."
                )
            with self.lock:
                self.preview_recent[item["token"]] = {**item, "status": status, "error": error}
                self.preview_recent.move_to_end(item["token"])
                while len(self.preview_recent) > MAX_PREVIEW_RECENT:
                    self.preview_recent.popitem(last=False)
                self.preview_active = None

    def _publish_pack(self, pack):
        with self.lock:
            if self.closed:
                return
            self._drop_pack()
            self.pack = pack

            # Avoid retaining the package in the timer closure after discard.
            token = pack.token
            def expire_token():
                with self.lock:
                    if self.pack is not None and self.pack.token == token:
                        self._drop_pack()
            self.pack_timer = threading.Timer(PACK_TTL_S, expire_token)
            self.pack_timer.daemon = True
            self.pack_timer.start()

    def pack_summary(self, session):
        with self.lock:
            if self.pack is not None and time.monotonic() >= self.pack.expires_at:
                self._drop_pack()
            p = self.pack
            if p is None or session != p.session:
                return None
            return {"token": p.token, "permissions":list(self.sharing.permissions), "bytes": len(p.archive), "samples": len(p.manifest["samples"]),
                    "files": len(p.files)-1, "expires_in_s": max(0, int(p.expires_at-time.monotonic()))}

    def pack_file(self, session, token, file):
        with self.lock:
            p = self.pack
            if (self.pack_summary(session) is None or p.token != token):
                raise LibraryError("Pacchetto scaduto o non disponibile; rigenera gli estratti.")
            if file == "pausio-evidence.zip":
                return "application/zip", p.archive
            if file not in p.files:
                raise LibraryError("File di osservazione non disponibile.")
            return p.files[file]

    def discard_pack(self, body):
        self._keys(body, ("session", "token"))
        with self.mutation():
            if self.pack_summary(body["session"]) is None or self.pack.token != body["token"]:
                raise LibraryError("Pacchetto non disponibile.")
            self._drop_pack()
        return {"discarded": True}

    def proposal(self, body, *, apply=False):
        self._keys(body, ("format", "schema_version", "session", "variant", "expected_revision", "clips"))
        if body["format"] != "pausio.montage-proposal" or type(body["schema_version"]) is not int or body["schema_version"] != 1:
            raise LibraryError("Formato proposta non valido.")
        session, variant = body["session"], body["variant"]
        with self.mutation(), self.library() as lib, lib._write():
            tape = self._tape(lib, session, variant)
            if type(body["expected_revision"]) is not int or body["expected_revision"] != tape.revision:
                raise LibraryError("Versione non aggiornata; riesporta il dossier.")
            proposed = self.edit_tape(lib, session, tape, "clip.replace", {"clips": body["clips"]})
            self._check_sources(lib, session, proposed, verify=apply)
            if apply:
                self._save(lib, session, variant, proposed)
            return {"session": session, "variant": variant, "expected_revision": tape.revision,
                    "clips": multi_output_clips(proposed), "applied": apply}

    def batch_action(self, action, body):
        self._keys(body, ("session", "id"))
        session, ident = body["session"], body["id"]
        if not isinstance(ident, str) or not re.fullmatch("[a-f0-9]{32}", ident):
            raise LibraryError("Identificativo coda non valido.")
        with self.lock, self.library() as lib:
            if action == "cancel-batch":
                if (self.job.get("id") != ident or self.job.get("session") != session
                        or self.job["status"] != "running"):
                    raise LibraryError("Coda non attiva in questo Studio.")
                self.stop_batch.set()
                return {"stopping": True}
            record = batches.read(lib, session)
            if not record or record["id"] != ident:
                raise LibraryError("Versione della coda superata.")
            if action == "resume-batch":
                return self.start_job(record["request"], resume_id=ident)
            if action == "discard-batch":
                with batches.lease(lib, session), lib._write():
                    if batches.read(lib, session) != record:
                        raise LibraryError("Versione della coda superata.")
                    lib.db.execute("DELETE FROM take_batches WHERE session_id=?", (session,))
                return {"discarded": True}
            raise LibraryError("Azione non valida.")

    def batch_status(self):
        with self.lock:
            return {k: self.job[k] for k in ("kind","status","done","total","failed","reused")
                    if k in self.job} if self.job.get("id") else {"status":"idle"}

    def start_job(self, body, *, resume_id=None, request_scope=None, brand_items=None):
        if isinstance(body, dict) and body.get("kind") == "workflow-preview":
            return self._enqueue_workflow_preview(body)
        if isinstance(body, dict) and body.get("kind") == "workflow-preview-cancel":
            return self._cancel_workflow_preview(body)
        with self.mutation(), self.library() as lib:
            if not isinstance(body, dict):
                raise LibraryError("Job non valido.")
            kind = body.get("kind")
            if kind == "proxy":
                self._keys(body, ("kind", "session", "assets", "profile"))
                assets = body["assets"]
                if (not isinstance(assets, list) or not 1 <= len(assets) <= MAX_BATCH or
                        not isinstance(body["profile"], str) or body["profile"] not in PROXY_PROFILES or
                        any(not isinstance(a,str) for a in assets) or len(set(assets)) != len(assets)):
                    raise LibraryError("Seleziona fino a 32 take e un profilo proxy valido.")
                for asset in assets:
                    lib._asset(body["session"], asset)
                total = len(assets)
            elif kind in {"audio-qc", "transcript"}:
                self._keys(body, ("kind", "session", "assets", "model", "language") if kind == "transcript" else
                           ("kind", "session", "assets"))
                self._assets(lib, body["session"], body["assets"])
                if kind == "transcript":
                    validate_asr_settings({"model": body["model"], "language": body["language"], "allow_model_download": False})
                total = len(body["assets"])
            elif kind == "evidence-pack":
                self._keys(body, ("kind", "session", "windows", "modalities", "include_transcripts"))
                validate_windows(lib, body["session"], body["windows"], body["modalities"], body["include_transcripts"])
                total = len(body["windows"])
                self._drop_pack()
                body = {**body, "token": uuid.uuid4().hex}
            elif kind == "hyperframes":
                body = hyperframes_job.prepare(self, lib, body)
                total = 1
            elif kind == "face-reframe":
                self._keys(body, ("kind", "session", "variant", "revision", "clip_id", "start_ms", "end_ms", "zoom_pct"))
                tape = self._tape(lib, body["session"], body["variant"])
                clip = next((c for c in tape.view.clips if c["clip_id"] == body["clip_id"]), None)
                a,b,z = body["start_ms"],body["end_ms"],body["zoom_pct"]
                if (type(body["revision"]) is not int or body["revision"] != tape.revision or not clip or
                    any(type(v) is not int for v in (a,b,z)) or not clip["start_ms"] <= a < b <= clip["end_ms"] or
                    not 500 <= b-a <= 60000 or not 105 <= z <= 130):
                    raise LibraryError("Intervallo reframing non valido (500 ms–60 s; zoom 105–130%).")
                total = 1
            elif kind == "vad-benchmark":
                self._keys(body, ("kind","session","variant","revision","assets"))
                tape = self._tape(lib,body["session"],body["variant"])
                assets = body["assets"]
                if (type(body["revision"]) is not int or body["revision"] != tape.revision
                        or not isinstance(assets,list) or not 1 <= len(assets) <= 32
                        or not all(isinstance(a,str) for a in assets) or len(set(assets)) != len(assets)):
                    raise LibraryError("Selezione VAD non valida.")
                sources = [self._source(lib,body["session"],a) for a in assets]
                if not all(s["has_audio"] for s in sources) or sum(s["duration_ms"] for s in sources)>600000:
                    raise LibraryError("Confronta take con audio fino a 10 minuti complessivi.")
                total = len(assets)
            elif kind == "pause-analysis":
                from pausio.speech_trials import MODES
                if "engine" in body or "level" in body:
                    engine = body.get("engine")
                    level = body.get("level")
                    if (body.get("preset") != "compare" or not isinstance(engine,str)
                            or type(level) is not int or level not in MODES.get(engine,())):
                        raise LibraryError("Controlla motore e sensibilità VAD.")
                body = {"engine":"webrtc","level":1,**body}
                body = {"preset": "natural", **body}
                self._keys(body, ("kind", "session", "variant", "revision", "clip_id", "preset", "engine", "level"))
                if not isinstance(body["preset"], str) or body["preset"] not in (*CUT_PRESETS, "compare"):
                    raise LibraryError("Preset pause non valido.")
                tape = self._tape(lib, body["session"], body["variant"])
                clip = next((c for c in tape.view.clips if c["clip_id"] == body["clip_id"]), None)
                if type(body["revision"]) is not int or body["revision"] != tape.revision:
                    raise LibraryError("Versione non aggiornata.")
                if clip is None or not clip["source"]["has_audio"] or clip["source"]["duration_ms"] > 1_800_000:
                    raise LibraryError("Seleziona una clip audio di un take fino a 30 minuti.")
                total = 1
            elif kind == "range":
                self._keys(body, ("kind", "session", "variant", "revision", "start_ms", "duration_ms"))
                tape = self._tape(lib, body["session"], body["variant"])
                if type(body["revision"]) is not int or tape.revision != body["revision"]:
                    raise LibraryError("Versione non aggiornata.")
                window, ready = montage_range.request(lib, body["session"], body["variant"], tape,
                                                      body["start_ms"], body["duration_ms"])
                body = {**body, "start_ms": window[0], "duration_ms": window[1]}
                if ready is not None:
                    # Same fingerprint already published: no new render.
                    self.job_scope = request_scope
                    self.job = {"status": "done", "kind": "range", "done": 1, "total": 1, "error": None,
                                "session": body["session"], "range": ready}
                    return dict(self.job)
                total = 1
            elif kind == "editorial-trials":
                from .editorial_trials import baseline
                baseline(self, lib, body)
                total = 3
            elif kind == "brand-previews" and brand_items:
                body = {**body, "items": brand_items}
                total = len(brand_items)
            elif kind in {"preview", "review", "export"}:
                self._keys(body, ("kind", "session", "variant", "revision"))
                tape = self._tape(lib, body["session"], body["variant"])
                if type(body["revision"]) is not int or tape.revision != body["revision"]:
                    raise LibraryError("Versione non aggiornata.")
                if not tape.view.clips or (kind == "export" and not tape.view.approved):
                    raise LibraryError("Aggiungi clip e conferma il montaggio prima di esportare.")
                total = 1
            else:
                raise LibraryError("Job non valido.")
            self.job_scope = request_scope
            self.job = {"status": "running", "kind": kind, "done": 0, "total": total, "error": None, "results": [], "failed": 0, "session": body["session"]}
            if kind in ("preview", "export"):
                self.job.update(variant=body["variant"], revision=body["revision"])
            if kind == "range":
                self.job["window"] = {"start_ms": body["start_ms"], "duration_ms": body["duration_ms"]}
            if kind in ("proxy", "audio-qc", "transcript"):
                guard = batches.lease(lib, body["session"])
                try:
                    guard.__enter__()
                    record = batches.begin(lib, body, resume_id)
                    self.job.update(id=record["id"], reused=0)
                    self.stop_batch.clear()
                    self.worker = threading.Thread(target=self._run_batch, args=(record, guard), daemon=True)
                    self.worker.start()
                except BaseException:
                    guard.__exit__(None, None, None)
                    self.job_scope = None
                    self.job = {"status":"idle","kind":None,"total":0,"done":0,"error":None}
                    raise
            else:
                self.worker = threading.Thread(target=self._run_job, args=(dict(body),), daemon=True)
                self.worker.start()
        return dict(self.job)

    def _run_batch(self, record, guard):
        body = record["request"]
        kind, session = body["kind"], body["session"]
        status, error = "error", "Coda interrotta. Verifica lo spazio e riprova."
        try:
            with self.library() as lib:
                for asset in body["assets"]:
                    if self.stop_batch.is_set():
                        break
                    try:
                        if kind == "proxy":
                            result = lib.prepare_proxy(session, asset, body["profile"])
                        elif kind == "audio-qc":
                            result = lib.prepare_audio_qc(session, asset)
                        else:
                            result = lib.prepare_transcript(session, asset, model=body["model"], language=body["language"])
                        item = {"asset_id":asset, "cache_key":result["cache_key"], "status":"done"}
                        record["reused"] += int(result["reused"])
                    except Exception as exc:
                        message = ("ASR MLX locale non disponibile: verifica Apple Silicon, dipendenze e pesi già scaricati."
                                   if isinstance(exc, LocalASRError) else str(exc)[:180] if isinstance(exc, LibraryError)
                                   else "Elaborazione del take non riuscita.")
                        item = {"asset_id":asset, "status":"error", "error":message}
                        record["failed"] += 1
                    record["done"] += 1
                    batches.save(lib, record)
                    self.job = {**self.job, "done":record["done"], "failed":record["failed"],
                                "reused":record["reused"], "results":self.job["results"]+[item]}
                outcome = "partial" if record["failed"] else "done"
                if record["done"] < len(body["assets"]):
                    outcome = "interrupted" if self.closed else "cancelled"
                record["status"] = outcome
                batches.save(lib, record)
                status, error = ("done" if outcome == "partial" else outcome), None
        except Exception:
            status = "error"
        finally:
            with self.lock:
                guard.__exit__(None, None, None)
                self.job = {**self.job, "status":status, "error":error}

    def _run_job(self, body):
        kind, session = body["kind"], body["session"]
        try:
            with self.library() as lib:
                if kind == "evidence-pack":
                    with lib._write():
                        validate_windows(lib, session, body["windows"], body["modalities"], body["include_transcripts"])
                        assets = list(dict.fromkeys(w["asset_id"] for w in body["windows"]))
                        dossier = self.evidence({"session": session, "assets": assets,
                                                "include_transcripts": body["include_transcripts"]}, _lib=lib)

                        def progress(asset, partial, index):
                            self.job = {**self.job, "done": index,
                                        "failed": self.job["failed"] + int(partial)}

                        pack = build_pack(lib, session, body["token"], body["windows"],
                                          body["modalities"], dossier, progress)
                    self._publish_pack(pack)
                elif kind == "hyperframes":
                    result = hyperframes_job.run(self, lib, body, self.job_scope)
                    self.job = {**self.job, "done": 1, "hyperframes": result}
                elif kind == "face-reframe":
                    from .face_reframe import propose_face_anchor, FaceAnalysisUnavailable
                    variant = body["variant"]
                    tape = self._tape(lib, session, variant)
                    if tape.revision != body["revision"]:
                        raise LibraryError("Il montaggio è cambiato; ripeti l'analisi.")
                    clip = next(c for c in tape.view.clips if c["clip_id"] == body["clip_id"])
                    a,b,z = body["start_ms"],body["end_ms"],body["zoom_pct"]
                    try:
                        result = propose_face_anchor(lib.original(session,clip["source"]["sha256"]),start_ms=a,end_ms=b,zoom_pct=z,library_input=True)
                    except FaceAnalysisUnavailable:
                        raise LibraryError("Reframing non disponibile: installa OpenCV locale opzionale o verifica la sorgente.") from None
                    proposal = {"session":session,"variant":variant,"revision":tape.revision,
                                "status":result["status"],"reason":result.get("reason")}
                    if result["status"] == "ready":
                        effect = {"id":uuid.uuid4().hex,"segment_id":clip["clip_id"],"start_ms":a,"end_ms":b,
                                  "kind":"punch","start_scale_pct":z,"end_scale_pct":z,
                                  "anchor_x_pct":result["anchor_x_pct"],"anchor_y_pct":result["anchor_y_pct"]}
                        try:
                            tape.append("video.transform.add", {"effect":effect})
                        except ProjectFormatError:
                            proposal.update(status="skip",reason="conflicting_motion")
                        else:
                            proposal["command"]={"type":"video.transform.add","payload":{"effect":effect}}
                    self.job = {**self.job,"done":1,"face_proposal":proposal}
                elif kind == "vad-benchmark":
                    from pausio.speech_trials import evidence_report
                    rows = []
                    for asset in body["assets"]:
                        source = self._source(lib,session,asset)
                        _, transcript = self._cached_transcript(lib, session, asset)
                        protection = speech_protection(source["duration_ms"], transcript)
                        report = evidence_report(
                            lib.original(session,asset), source["duration_ms"],
                            transcript=transcript, protection=protection)
                        rows.append(dict(asset_id=asset, alignment=protection.summary,
                                         results=report["benchmark"], evidence=report["evidence"]))
                        self.job = {**self.job,"done":len(rows)}
                    self.job = {**self.job,"benchmark":dict(session=session,variant=body["variant"],
                                                             revision=body["revision"],takes=rows)}
                elif kind == "pause-analysis":
                    variant = body["variant"]
                    tape = self._tape(lib, session, variant)
                    if tape.revision != body["revision"]:
                        raise LibraryError("Il montaggio è cambiato; ripeti l'analisi.")
                    clip = next(c for c in tape.view.clips if c["clip_id"] == body["clip_id"])
                    sha = clip["source"]["sha256"]
                    preset = body["preset"]
                    from pausio.speech_trials import clip_protection
                    _, transcript = self._cached_transcript(lib, session, sha)
                    protection = clip_protection(tape, clip, transcript)
                    alignment = {**protection.summary,
                                 "start_inside_protected_span": any(x < clip["start_ms"] < y for x,y in protection.intervals),
                                 "end_inside_protected_span": any(x < clip["end_ms"] < y for x,y in protection.intervals)}
                    if preset == "compare":
                        from pausio.speech_trials import compare, voice_gaps, analyze_silero
                        a, b = clip["start_ms"], clip["end_ms"]
                        review = None
                        try:
                            if body["engine"] == "silero":
                                gaps, review = analyze_silero(lib.original(session, sha),a,b,body["level"],
                                                              protection,clip["source"]["duration_ms"])
                            else:
                                gaps = voice_gaps(lib.original(session, sha), a, b, body["engine"], body["level"])
                        except ImportError as exc:
                            raise LibraryError("Installa le dipendenze del motore VAD selezionato.") from exc
                        trials = compare(tape, clip, gaps, protection)
                        self.job = {**self.job, "done": 1, "pause_proposal": {
                            "session": session, "variant": variant, "revision": tape.revision,
                            "clip_id": clip["clip_id"], "source_start_ms": a, "source_end_ms": b,
                            "engine": body["engine"]+"-vad", "level":body["level"], "gap_count":len(gaps),
                            "alignment": alignment, "trials": trials, **trials[0],
                            **({"reconciliation":review} if review is not None else {})}}
                    else:
                        settings = {"preset": preset, **CUT_PRESETS[preset]}
                        policy = policy_from_cut_settings(settings)
                        a, b = clip["start_ms"], clip["end_ms"]
                        if preset == "natural":
                            record = lib.prepare_audio_qc(session, sha)
                            qc = lib.audio_qc(session, sha, record["cache_key"])
                            gaps = [Interval(r["start_ms"], r["end_ms"]) for r in qc["quiet_intervals"]]
                        else:
                            gaps = detect_silences(lib.original(session, sha), clip["source"]["duration_ms"],
                                                    noise_db=settings["noise_db"], restricted_input=True,
                                                    min_detection_ms=min(550, policy.min_silence_ms))
                        silences = [Interval(max(a, g.start_ms)-a, min(b, g.end_ms)-a)
                                    for g in gaps if max(a, g.start_ms) < min(b, g.end_ms)]
                        # Word-level ASR and edited cue protection is shared
                        # across VAD and energy-based proposals.
                        safe, protected_count = protection.safe_gaps(silences, a, b)
                        if protection.intervals:
                            from pausio.speech_trials import trial_policy
                            policy = trial_policy(preset)
                        kept = propose_segments(b-a, safe, policy)
                        parts = [{"clip_id": uuid.uuid4().hex, "start_ms": a+s.start_ms, "end_ms": a+s.end_ms}
                                 for s in kept]
                        removed = b-a-sum(s.duration_ms for s in kept)
                        # Validate complete candidate without committing anything.
                        blocked = False
                        if removed:
                            try:
                                tape.append("clip.split", {"clip_id": clip["clip_id"], "parts": parts})
                            except ProjectFormatError:
                                blocked = True
                        self.job = {**self.job, "done": 1, "pause_proposal": {
                            "session": session, "variant": variant, "revision": tape.revision,
                            "clip_id": clip["clip_id"], "parts": parts, "removed_ms": removed,
                            "preset": preset, "blocked": blocked, "protected_count": protected_count,
                            "alignment": alignment,
                            "source_start_ms": a, "source_end_ms": b,
                        }}
                elif kind == "editorial-trials":
                    from .editorial_trials import run
                    with lib._write():
                        run(self, lib, body)
                elif kind == "brand-previews":
                    from . import editorial_workflow_service as wf_svc
                    variant = body["variant"]
                    items = body.get("items") or [(body["analysis_id"], body["alternative_id"])]
                    for index, (analysis_id, alternative_id) in enumerate(items, 1):
                        if self.closed:
                            raise LibraryError("Studio chiuso.")
                        with lib._write():
                            tape = self._tape(lib, session, variant)
                            if tape.revision != body["revision"]:
                                raise LibraryError("Il montaggio è cambiato; aggiorna lo stato e riprova.")
                            takes = lib.list_media(session)
                            state = wf_svc._compute_state(self, lib, session, variant, tape, takes)
                            if state["workflow_version"] != body["workflow_version"]:
                                raise LibraryError("Workflow cambiato. Ripeti la generazione.")
                            candidate, token = wf_svc.build_candidate_tape(
                                self,
                                lib,
                                session,
                                variant,
                                tape,
                                state,
                                body.get("phase", "video"),
                                analysis_id,
                                alternative_id,
                            )
                            paths = self._check_sources(lib, session, candidate, verify=True)
                            clips = candidate.view.clips
                            duration = timeline_remap.total_output_ms(clips) + tail_ms(candidate)
                            out = wf_svc.preview_path(self, lib, session, variant, tape, token)
                            lib._space(64 * 1024**2)
                            size = (360, 640)
                            with tempfile.TemporaryDirectory(prefix=".wfprev-", dir=out.parent) as tmp:
                                staged = Path(tmp) / "preview.mp4"
                                segments, inputs, options = self._render_inputs(candidate, paths)
                                render(inputs[0][0], staged, segments, size=size, **options)
                                if staged.stat().st_size > 64 * 1024**2:
                                    raise LibraryError("Anteprima oltre 64 MiB.")
                                info = probe(staged)
                                if (
                                    abs(info.duration_ms - duration) > max(150, len(clips) * 50)
                                    or (info.width, info.height) != size
                                    or info.has_audio != (any(a for _, a in inputs) or bool(candidate.view.audio_clips) or bool(tail_ms(candidate)))
                                ):
                                    raise LibraryError("Verifica anteprima fallita.")
                                staged.chmod(0o600)
                                staged.replace(out)
                            previews = [
                                p
                                for p in out.parent.glob("wf-preview-*.mp4")
                                if re.fullmatch(r"wf-preview-[0-9a-f]{64}\.mp4", p.name)
                                and p.is_file()
                                and not p.is_symlink()
                            ]
                            previews.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                            for old in previews[16:]:
                                old.unlink(missing_ok=True)
                            self.job = {**self.job, "done": index, "token": token}
                elif kind == "range":
                    result = montage_range.run(self, lib, body)
                    self.job = {**self.job, "done": 1, "range": result}
                else:
                    variant = body["variant"]
                    # Holds the library writer lease; another Studio/CLI may read,
                    # but may not mutate the source set or project during encoding.
                    with lib._write():
                        tape = self._tape(lib, session, variant)
                        if tape.revision != body["revision"] or (kind == "export" and not tape.view.approved):
                            raise LibraryError("Il montaggio è cambiato; ripeti il render.")
                        paths = self._check_sources(lib, session, tape, verify=True)
                        clips = tape.view.clips
                        segments = tuple(Interval(c["start_ms"], c["end_ms"]) for c in clips)
                        inputs = tuple((paths[c["source"]["sha256"]], c["source"]["has_audio"]) for c in clips)
                        output = self._artifact(lib, session, variant, tape, kind)
                        if output.is_symlink():
                            raise LibraryError("Destinazione non sicura.")
                        duration = timeline_remap.total_output_ms(clips) + tail_ms(tape)
                        lib._space(duration * 1600 + 8*1024**2)
                        size = {"preview":(540,960), "review":(360,640), "export":(1080,1920)}[kind]
                        with tempfile.TemporaryDirectory(prefix=".render-", dir=output.parent) as tmp:
                            staged = Path(tmp) / "result.mp4"
                            report = {}
                            segments, inputs, options = self._render_inputs(tape, paths)
                            render(inputs[0][0], staged, segments, size=size, audio_report=report, **options)
                            if kind == "review" and staged.stat().st_size > 64*1024**2:
                                raise LibraryError("Copia di revisione oltre 64 MiB.")
                            info = probe(staged)
                            if (abs(info.duration_ms-duration) > max(150, len(clips)*50) or
                                    (info.width,info.height) != size or info.has_audio != (any(a for _, a in inputs) or bool(tape.view.audio_clips) or bool(tail_ms(tape)))):
                                raise LibraryError("Render non coerente con durata, risoluzione o audio della timeline.")
                            # SP-05: one decode pass for black/frozen/silent intervals of
                            # exactly this file; best effort (readiness then says unknown).
                            signal = None
                            if kind in signal_qc.SIGNAL_KINDS:
                                try:
                                    signal = signal_qc.measure(staged, info.duration_ms, info.has_audio)
                                except (MediaError, LibraryError, OSError):
                                    signal = None
                            # Verify originals once more before publishing; failure leaves the prior final unchanged.
                            self._check_sources(lib, session, tape, verify=True)
                            staged.chmod(0o600)
                            report["ffmpeg"] = ffmpeg_identity()
                            for row, clip in zip(report["clips"], clips):
                                row["clip_id"] = clip["clip_id"]
                            raw = json.dumps(report, ensure_ascii=False, allow_nan=False).encode("utf-8")
                            if len(raw) > 64 * 1024:
                                raise LibraryError("Report audio oltre il limite.")
                            report_path = self._report_path(output, staged)
                            if report_path.is_symlink():
                                raise LibraryError("Destinazione report non sicura.")
                            staged_report = Path(tmp) / "audio.json"
                            with staged_report.open("xb") as f:
                                os.fchmod(f.fileno(), 0o600)
                                f.write(raw)
                                f.flush()
                                os.fsync(f.fileno())
                            staged_report.replace(report_path)
                            if kind in signal_qc.SIGNAL_KINDS:
                                signal_qc.discard(output)  # never pair an old record with a new file
                            staged.replace(output)
                            if signal is not None:
                                signal_qc.record(output, kind, signal, info.duration_ms)
                        # Only dispose old derived renders for this exact variant/kind.
                        for old in output.parent.glob(kind+"-*.mp4"):
                            if old != output and re.fullmatch(kind+r"-[0-9a-f]{64}\.mp4", old.name) and not old.is_symlink():
                                old.unlink(missing_ok=True)
                        for old in output.parent.glob(kind+"-*-audio-*.json"):
                            if old != report_path and re.fullmatch(kind+r"-[0-9a-f]{64}-audio-[0-9a-f]{64}\.json", old.name) and not old.is_symlink():
                                old.unlink(missing_ok=True)
                        self._record_measure(output, kind, report)
                    self.job = {**self.job, "done": 1}
            self.job = {**self.job, "status": "done"}
        except ImportError:
            self.job = {**self.job,"status":"error","error":"Installa Pausio con extra silero.","missing_vad":True}
        except Exception as exc:
            self.job = {**self.job, "status": "error", "error": str(exc)[:180] if isinstance(exc, (LibraryError, ProjectFormatError))
                        else "Elaborazione non riuscita; originali e montaggio restano salvati."}

    @staticmethod
    def _render_inputs(tape, paths):
        """The one argument set for every multi-take render: full preview,
        review, export and range previews compile the same graph from it."""
        clips = tape.view.clips
        segments = tuple(Interval(c["start_ms"], c["end_ms"]) for c in clips)
        inputs = tuple((paths[c["source"]["sha256"]], c["source"]["has_audio"]) for c in clips)
        indices = {c["clip_id"]: i for i, c in enumerate(clips)}
        motion = [{"segment_index": indices[fx["segment_id"]],
                   **{k: v for k, v in fx.items() if k not in {"id", "segment_id"}}}
                  for fx in tape.view.video_fx]
        transitions = [{"boundary_index": indices[tr["left_segment_id"]],
                        "kind": tr["kind"], "duration_ms": tr["duration_ms"]}
                       for tr in tape.view.video_transitions]
        return segments, inputs, dict(
            has_audio=any(a for _, a in inputs), clip_sources=inputs, multi_audio=tape.view.multi_audio,
            clip_gains=tuple(c.get("gain_db", 0) for c in clips),
            clip_speeds=tuple(c.get("speed_pct", 100) for c in clips),
            clip_mutes=tuple(bool(c.get("muted", False)) for c in clips),
            captions=multi_output_captions(tape), caption_style=tape.view.caption_style,
            caption_config=tape.view.caption_config, video_fx=motion,
            video_transitions=transitions, scene_templates=list(tape.view.scene_templates),
            audio_mix=tape.view.audio_mix,
            audio_fx=[(paths[c["asset_sha256"]], c) for c in tape.view.audio_clips],
            image_overlays=[(paths[c["asset_sha256"]], c) for c in tape.view.image_overlays],
            video_overlays=[(paths[c["asset_sha256"]], c) for c in tape.view.video_overlays],
            graphic_overlays=multi_output_graphics(tape),
            brand_outro=(tape.view.style_profile or {}).get("outro"),
            ivory_brand=(tape.view.style_profile or {}).get("profile_id") == "ibrida_avorio" and
                        (tape.view.style_profile or {}).get("version") == 1,
            graphic_style=style_profiles.graphic_style(tape.view.style_profile))

    def workflow_preview_frame(self, session, variant, revision, token, ms):
        import subprocess
        from .media import require_binary
        from . import editorial_workflow_service as wf_svc

        if not isinstance(ms, str) or not re.fullmatch(r"\d{1,6}", ms):
            raise LibraryError("Timestamp frame non valido.")
        pos_ms = int(ms)
        if not 0 <= pos_ms <= 180_000:
            raise LibraryError("Timestamp frame fuori intervallo.")
        with self.library() as lib:
            tape = self._tape(lib, session, variant)
            if revision != str(tape.revision) or not token:
                raise LibraryError("Anteprima configurazione superata.")
            path = wf_svc.preview_path(self, lib, session, variant, tape, token)
            if not path.is_file() or path.is_symlink():
                raise LibraryError("Anteprima configurazione non disponibile.")
        proc = subprocess.run(
            [
                require_binary("ffmpeg"),
                "-hide_banner",
                "-nostdin",
                "-v",
                "error",
                "-ss",
                f"{pos_ms / 1000:.3f}",
                "-i",
                str(path),
                "-frames:v",
                "1",
                "-vf",
                "scale=144:256:force_original_aspect_ratio=decrease",
                "-q:v",
                "4",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-",
            ],
            capture_output=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout or len(proc.stdout) > 512 * 1024:
            raise LibraryError("Impossibile estrarre il frame di anteprima.")
        return proc.stdout

    def waveform(self, session: str, asset: str) -> dict:
        """Return cached real FFmpeg envelope peaks (0..1000) for a session take."""
        key = (_id(session), _digest(asset))
        with self.lock:
            cached = self._waveforms.get(key)
            if cached is not None:
                self._waveforms.move_to_end(key)
                return cached
        with self.library() as lib:
            row = lib._asset(key[0], key[1])
            meta = json.loads(row["metadata"])
            duration_ms = int(meta.get("duration_ms") or 0)
            has_audio = bool(meta.get("has_audio", False))
            path = lib._original_path(row)
            if path.is_symlink() or not path.is_file():
                raise LibraryError("Media non disponibile.")
            self._verify_cached(lib, path, row["size_bytes"], key[1])
        from .media import waveform_envelope
        peaks = waveform_envelope(path, duration_ms, has_audio=has_audio, bins=600)
        result = {
            "asset_id": key[1],
            "duration_ms": duration_ms,
            "has_audio": has_audio,
            "peaks": peaks,
        }
        with self.lock:
            self._waveforms[key] = result
            self._waveforms.move_to_end(key)
            while len(self._waveforms) > 64:
                self._waveforms.popitem(last=False)
        return result

    def media_path(self, session, asset=None, proxy=None, variant=None, kind=None, revision=None,
                   start_ms=None, duration_ms=None, token=None):
        with self.library() as lib:
            if kind in ("natural","balanced","tight"):
                from .editorial_trials import media
                tape = self._tape(lib,session,variant)
                if revision != str(tape.revision) or not token:
                    raise LibraryError("Prova superata.")
                return media(self,lib,session,variant,tape,kind,token)[0]
            if kind == "workflow-preview":
                from . import editorial_workflow_service as wf_svc
                tape = self._tape(lib, session, variant)
                if revision != str(tape.revision) or not token:
                    raise LibraryError("Anteprima configurazione superata.")
                path = wf_svc.preview_path(self, lib, session, variant, tape, token)
                if not path.is_file() or path.is_symlink():
                    raise LibraryError("Anteprima configurazione non disponibile.")
                return path
            if kind == "range":
                tape = self._tape(lib, session, variant)
                if revision != str(tape.revision):
                    raise LibraryError("Intervallo superato da una modifica.")
                return montage_range.media(lib, session, variant, tape, start_ms, duration_ms)
            if kind is not None:
                tape = self._tape(lib, session, variant)
                if revision != str(tape.revision) or not self._ready(lib, session, variant, tape, kind):
                    raise LibraryError("Render non disponibile o superato da una modifica.")
                return self._artifact(lib, session, variant, tape, kind)
            row = lib._asset(session, asset)
            if proxy:
                _digest(proxy)
                item = lib.db.execute("SELECT * FROM derived WHERE asset_id=? AND kind='proxy' AND cache_key=?",
                                      (asset, proxy)).fetchone()
                if item is None:
                    raise LibraryError("Proxy non disponibile.")
                path, size, digest = lib._derived_path(asset, "proxy", proxy), item["size_bytes"], item["sha256"]
            else:
                path, size, digest = lib._original_path(row), row["size_bytes"], asset
            if path.is_symlink() or not path.is_file():
                raise LibraryError("Media non disponibile.")
            return self._verify_cached(lib, path, size, digest, blocking=False)

    def _verify_cached(self, lib, path, size, digest, *, blocking=True):
        """SHA-256 verify once per unchanged file signature (bounded cache)."""
        if not self.verify_lock.acquire(blocking=blocking):
            raise LibraryError("Verifica media in corso; riprova.")
        try:
            st = path.stat()
            signature = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, digest)
            if self.verified.get(path) != signature:
                lib._verify(path, size, digest)
                self.verified[path] = signature
                while len(self.verified) > 64:
                    self.verified.popitem(last=False)
            return path
        finally:
            self.verify_lock.release()

