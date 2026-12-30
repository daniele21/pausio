"""Pausio Studio: local-only HTTP workspace for reviewing real edits.

No frontend build, cloud dependency, or shell commands.
Imported videos and local ASR transcripts can be persisted to a private Studio
workspace for crash recovery; never expose this HTTP listener beyond loopback.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import sys
import re
import shutil
import signal
import sqlite3
import tempfile
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

from pausio import __version__
from pausio.local_asr import transcribe_video_local, validate_asr_settings
from pausio.domain import EditPlan, Interval
from pausio.captions import (
    CAPTION_STYLES, CAPTION_PRESETS, CAPTION_FONTS, propose_captions, remap_captions
)
from pausio.media import MediaError, MediaInfo, detect_silences, probe, probe_audio, probe_image, render, waveform_envelope, extract_preview_range
from pausio.media_observation import ObservationError, frame_jpeg
from pausio.audio_observation import audio_wav
from pausio.graphic_overlays import remap_graphics
from pausio.scene_templates import catalog as scene_template_catalog
from pausio.style_packs import PACKS, catalog as style_pack_catalog, propose_three_variants
from pausio.variant_projects import STYLE_IDS, VariantWorkspace
from pausio.image_overlays import MAX_IMAGE_BYTES, IMAGE_EXTENSIONS
from pausio.planner import CUT_PRESETS, validate_cut_settings, policy_from_cut_settings, propose_segments
from pausio.project_commands import ProjectTape, ProjectFormatError, UI_COMMANDS, default_audio_mix
from pausio.visual_fx_auto import propose_visual_fx
from pausio.editorial_planner import propose_editorial_plan
from pausio.face_reframe import propose_face_anchor, FaceAnalysisUnavailable
from pausio.studio_library import SessionStudio
from pausio import montage_readiness
from pausio import montage_compare
from pausio import montage_experiments
from pausio.media_library import LibraryError, DEFAULT_MAX_BYTES
from pausio.studio_persistence import StudioSessionStore, RecoveryError, default_studio_directory

MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_AUDIO_BYTES = 60 * 1024 * 1024
# Local transport budgets. A hosted MCP gateway must enforce independent edge
# authentication, quotas and DDoS controls; Studio remains loopback-only.
MAX_ACTIVE_CONNECTIONS = 24
SOCKET_IDLE_TIMEOUT_S = 15
STUDIO_LISTEN_BACKLOG = 32
LIBRARY_UPLOAD_DEADLINE_S = 3600
AUDIO_EXTENSIONS = frozenset({'.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg'})
ALLOWED_VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".m4v", ".mkv", ".webm"})
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
    "/library": ("library.html", "text/html; charset=utf-8"),
    "/library.css": ("library.css", "text/css; charset=utf-8"),
    "/library_monitor.js": ("library_monitor.js", "text/javascript; charset=utf-8"),
    "/library.js": ("library.js", "text/javascript; charset=utf-8"),
    "/library_scene_ui.js": ("library_scene_ui.js", "text/javascript; charset=utf-8"),
    "/library_edit_ui.js": ("library_edit_ui.js", "text/javascript; charset=utf-8"),
    "/library_evidence_ui.js": ("library_evidence_ui.js", "text/javascript; charset=utf-8"),
    "/library_composition_ui.js": ("library_composition_ui.js", "text/javascript; charset=utf-8"),
    "/library_validation_ui.js": ("library_validation_ui.js", "text/javascript; charset=utf-8"),
    "/library_readiness_ui.js": ("library_readiness_ui.js", "text/javascript; charset=utf-8"),
    "/library_readiness_ui.css": ("library_readiness_ui.css", "text/css; charset=utf-8"),
    "/library_range_ui.js": ("library_range_ui.js", "text/javascript; charset=utf-8"),
    "/library_range_ui.css": ("library_range_ui.css", "text/css; charset=utf-8"),
    "/library_compare_ui.js": ("library_compare_ui.js", "text/javascript; charset=utf-8"),
    "/library_compare_ui.css": ("library_compare_ui.css", "text/css; charset=utf-8"),
    "/library_production_ui.js": ("library_production_ui.js", "text/javascript; charset=utf-8"),
    "/library_style_ui.js": ("library_style_ui.js", "text/javascript; charset=utf-8"),
    "/library_recipe_ui.js": ("library_recipe_ui.js", "text/javascript; charset=utf-8"),
    "/library_style_ui.css": ("library_style_ui.css", "text/css; charset=utf-8"),
    "/library_contact_ui.js": ("library_contact_ui.js", "text/javascript; charset=utf-8"),
    "/library_contact_ui.css": ("library_contact_ui.css", "text/css; charset=utf-8"),
    "/library_recipe_ui.css": ("library_recipe_ui.css", "text/css; charset=utf-8"),
    "/library_audio_ui.js": ("library_audio_ui.js", "text/javascript; charset=utf-8"),
    "/library_command_editor_ui.js": ("library_command_editor_ui.js", "text/javascript; charset=utf-8"),
    "/library_command_editor_ui.css": ("library_command_editor_ui.css", "text/css; charset=utf-8"),
    "/library_caption_group_ui.js": ("library_caption_group_ui.js", "text/javascript; charset=utf-8"),
    "/library_caption_group_ui.css": ("library_caption_group_ui.css", "text/css; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/image_overlay_ui.css": ("image_overlay_ui.css", "text/css; charset=utf-8"),
    "/audio_monitor_ui.js": ("audio_monitor_ui.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/visual_fx_ui.js": ("visual_fx_ui.js", "text/javascript; charset=utf-8"),
    "/face_reframe_ui.js": ("face_reframe_ui.js", "text/javascript; charset=utf-8"),
    "/visual_transition_ui.js": ("visual_transition_ui.js", "text/javascript; charset=utf-8"),
    "/graphic_overlay_ui.js": ("graphic_overlay_ui.js", "text/javascript; charset=utf-8"),
    "/scene_template_ui.js": ("scene_template_ui.js", "text/javascript; charset=utf-8"),
    "/visual_observation_ui.js": ("visual_observation_ui.js", "text/javascript; charset=utf-8"),
    "/scene_template_ui.css": ("scene_template_ui.css", "text/css; charset=utf-8"),
    "/editorial_ui.js": ("editorial_ui.js", "text/javascript; charset=utf-8"),
    "/style_pack_ui.js": ("style_pack_ui.js", "text/javascript; charset=utf-8"),
    "/style_pack_ui.css": ("style_pack_ui.css", "text/css; charset=utf-8"),
    "/image_overlay_ui.js": ("image_overlay_ui.js", "text/javascript; charset=utf-8"),
    "/capture": ("capture.html", "text/html; charset=utf-8"),
    "/capture.html": ("capture.html", "text/html; charset=utf-8"),
    "/capture.css": ("capture.css", "text/css; charset=utf-8"),
    "/capture.js": ("capture.js", "text/javascript; charset=utf-8"),
}
STATIC_DIR = Path(__file__).resolve().parent / "studio_static"


class StudioError(ValueError):
    """A user-recoverable Studio action error."""


class VisualConsentRequired(StudioError):
    """The user must enable frame sharing in the running Studio UI."""


class StudioWorkspace:
    """Single-user, ephemeral project with mutually exclusive mutating jobs."""

    def __init__(self, *, data_dir: Path | None = None) -> None:
        self.store = StudioSessionStore(data_dir) if data_dir is not None else None
        self._tmp = None if self.store else tempfile.TemporaryDirectory(prefix="pausio-studio-")
        self.directory = self.store.directory if self.store else Path(self._tmp.name)
        self.lock = threading.RLock()
        self.importing = False
        self.approved = False
        self.tape: ProjectTape | None = None
        self.variants: VariantWorkspace | None = None
        self.media_sha256: str | None = None
        self.media_id: str | None = None
        self.source: Path | None = None
        self.filename: str | None = None
        self.info: MediaInfo | None = None
        self.plan: EditPlan | None = None
        self.suggested_plan: EditPlan | None = None
        self.transcript: dict | None = None
        self.export_ready = False
        self.preview_ready = False
        self.preview_range_ready = False
        self.preview_range_window: dict | None = None
        # Volatile opt-in: not in the portable project or recovery checkpoint.
        # Never silently re-enable when Studio/preview/source changes.
        self.visual_sharing_enabled = False
        self.audio_sharing_enabled = False
        self._audio_observation_times: list[float] = []
        self._audio_observation_slot = threading.BoundedSemaphore(1)
        self._observation_times: list[float] = []
        self._observation_slot = threading.BoundedSemaphore(1)
        self.waveform: list[int] | None = None
        self.waveform_status = "idle"
        self.waveform_error: str | None = None
        self.recovered = False
        self.recovery_warning: str | None = None
        self.job: dict = {"status": "idle", "kind": None, "error": None}

        if self.store:
            try:
                recovered = self.store.recover()
                if recovered:
                    source, tape, transcript, from_backup = recovered
                    info = probe(source)
                    tape.require_media(
                        sha256=tape.media["sha256"],
                        duration_ms=info.duration_ms, has_audio=info.has_audio,
                    )
                    self.source = source
                    self.filename = tape.media["filename"]
                    self.media_sha256 = tape.media["sha256"]
                    self.media_id = uuid.uuid4().hex
                    self.info = info
                    self._install_tape(tape, persist=False)
                    self.variants = self.store.recovered_variants
                    self.transcript = transcript
                    self.recovered = True
                    if from_backup:
                        self.recovery_warning = (
                            "Recuperata una copia precedente: l'ultimo salvataggio era incompleto."
                        )
                    self.store.cleanup_orphans(self.source)
                    self._start_waveform()
            except (RecoveryError, OSError, ValueError) as exc:
                # Never erase damaged recovery files automatically.
                self.recovery_warning = str(exc)[:350]

    def close(self) -> None:
        # Persistent media is deleted only by explicit "Elimina dati locali",
        # not implicitly when the user closes the browser/server.
        if self._tmp is not None:
            self._tmp.cleanup()
        if self.store:
            self.store.close()

    def _ensure_unlocked(self) -> None:
        if self.importing or self.job["status"] == "running":
            raise StudioError("Un'operazione è già in corso. Riprova al termine.")

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "version": __version__,
                "file": self.filename,
                "media_id": self.media_id,
                "approved": self.approved,
                "autosaved": self.store is not None,
                "recovered": self.recovered,
                "recovery_warning": self.recovery_warning,
                "project_revision": self.tape.revision if self.tape else 0,
                "editor_segments": [dict(s) for s in self.tape.view.segments] if self.tape else [],
                "command_count": len(self.tape.commands) if self.tape else 0,
                "history_cursor": self.tape.history_cursor if self.tape else 0,
                "can_undo": self.tape.can_undo if self.tape else False,
                "can_redo": self.tape.can_redo if self.tape else False,
                "last_command": self.tape.active_command["type"] if self.tape and self.tape.active_command else None,
                "media": self.info.as_dict() if self.info else None,
                "plan": self.plan.as_dict() if self.plan else None,
                "suggested_plan": self.suggested_plan.as_dict() if self.suggested_plan else None,
                "cut_presets": CUT_PRESETS,
                "analysis_settings": self.tape.view.analysis_settings if self.tape else None,
                "detected_silences": self.tape.view.detected_silences if self.tape else None,
                "transcript": self.transcript,
                "captions": [dict(c) for c in self.tape.view.captions] if self.tape else [],
                "audio_clips": [{**dict(c), "available": (self._audio_path(c["asset_sha256"]).is_file() and not self._audio_path(c["asset_sha256"]).is_symlink())} for c in self.tape.view.audio_clips] if self.tape else [],
                "audio_mix": dict(self.tape.view.audio_mix) if self.tape else default_audio_mix(),
                "video_fx": [dict(fx) for fx in self.tape.view.video_fx] if self.tape else [],
                "video_transitions": [dict(t) for t in self.tape.view.video_transitions] if self.tape else [],
                "graphic_overlays": [dict(g) for g in self.tape.view.graphic_overlays] if self.tape else [],
                "scene_templates": [dict(g) for g in self.tape.view.scene_templates] if self.tape else [],
                "scene_template_catalog": scene_template_catalog(),
                "active_variant": self.variants.active if self.variants else None,
                "variant_workspaces": self.variants.summary() if self.variants else [],
                "style_pack_catalog": style_pack_catalog(),
                "image_overlays": [
                    {**dict(item), "available": self._image_path(
                        item["asset_sha256"], item["filename"]).is_file() and
                        not self._image_path(item["asset_sha256"], item["filename"]).is_symlink()}
                    for item in self.tape.view.image_overlays
                ] if self.tape else [],
                "caption_style": self.tape.view.caption_style if self.tape else "social",
                "caption_config": self.tape.view.caption_config if self.tape else CAPTION_PRESETS["social"],
                "caption_presets": CAPTION_PRESETS,
                "caption_fonts": list(CAPTION_FONTS),
                "output_captions": remap_captions(
                    self.tape.view.captions, self.plan.segments
                ) if self.tape and self.plan and self.tape.view.captions else [],
                "export_ready": self.export_ready,
                "preview_ready": self.preview_ready,
                "visual_sharing_enabled": self.visual_sharing_enabled,
                "audio_sharing_enabled": self.audio_sharing_enabled,
                "preview_range_ready": self.preview_range_ready,
                "preview_range_window": dict(self.preview_range_window) if self.preview_range_ready and self.preview_range_window else None,
                "waveform_status": self.waveform_status,
                "waveform_error": self.waveform_error,
                "importing": self.importing,
                "job": dict(self.job),
            }

    def _audio_path(self, digest: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise StudioError("Invalid audio digest.")
        return self.directory / ("fx-" + digest)

    def _image_path(self, digest: str, filename: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise StudioError("Digest immagine non valido.")
        suffix = Path(filename).suffix.lower()
        if suffix not in IMAGE_EXTENSIONS:
            raise StudioError("Formato immagine non supportato.")
        return self.directory / ("pip-" + digest + suffix)

    def begin_image_import(self, name: str, revision: int) -> tuple[Path, str]:
        label = name.strip()
        suffix = Path(label).suffix.lower()
        if (not label or len(label) > 160 or "/" in label or "\\" in label or
            any(ord(ch)<32 or ord(ch)==127 for ch in label) or
            suffix not in IMAGE_EXTENSIONS):
            raise StudioError("Immagine PIP: usa PNG, JPG oppure WebP.")
        with self.lock:
            self._ensure_unlocked()
            if (self.tape is None or self.plan is None or
                type(revision) is not int or revision != self.tape.revision):
                raise StudioError("Prepara un montaggio e aggiorna la versione del progetto.")
            self.importing = True
        return self.directory / f"incoming-pip-{uuid.uuid4().hex}{suffix}", label

    def finish_image_import(
        self, candidate: Path, label: str, digest: str,
        revision: int, anchor_ms: int
    ) -> None:
        with self.lock:
            try:
                if (self.tape is None or self.plan is None or
                    revision != self.tape.revision):
                    raise StudioError("Progetto cambiato durante l'import immagine.")
                total = sum(s.end_ms-s.start_ms for s in self.plan.segments)
                if type(anchor_ms) is not int or not 0 <= anchor_ms < total:
                    raise StudioError("Cursore fuori dal montaggio.")
                previous = next(
                    (row for row in self.tape.view.image_overlays
                     if row["asset_sha256"] == digest), None
                )
                # A reimport of the identical image may have a different
                # upload filename. Restore the exact portable asset reference.
                target = self._image_path(
                    digest, previous["filename"] if previous else label
                )
                if target.is_symlink() or (target.exists() and not target.is_file()):
                    raise StudioError("Asset immagine non sicuro.")
                os.replace(candidate, target)
                if os.name == "posix":
                    target.chmod(0o600)
                if previous is None:
                    duration = min(3200, total)
                    if duration < 400:
                        raise StudioError("Il montaggio deve durare almeno 400 ms.")
                    start = max(0, min(anchor_ms, total-duration))
                    image = {
                        "id": uuid.uuid4().hex, "asset_sha256": digest,
                        "filename": label,
                        "start_ms": start, "duration_ms": duration,
                        "x_pct": 50, "y_pct": 20, "width_pct": 55
                    }
                    self._install_tape(self.tape.append("image.overlay.add", {"image": image}))
            finally:
                self.importing = False

    def begin_audio_import(self, name: str, revision: int) -> tuple[Path, str]:
        label = Path(name).name.strip()
        suffix = Path(label).suffix.lower()
        if not label or len(label) > 160 or "\\" in label or suffix not in AUDIO_EXTENSIONS:
            raise StudioError("Audio non supportato: usa MP3, WAV, M4A, AAC, FLAC o OGG.")
        with self.lock:
            self._ensure_unlocked()
            if self.tape is None or type(revision) is not int or revision != self.tape.revision:
                raise StudioError("Versione del progetto non aggiornata. Ricarica e riprova.")
            self.importing = True
        return self.directory / f"incoming-fx-{uuid.uuid4().hex}{suffix}", label[:160]

    def finish_audio_import(
        self, candidate: Path, label: str, duration_ms: int, digest: str,
        revision: int, anchor_ms: int
    ) -> None:
        with self.lock:
            try:
                if self.tape is None or self.source is None or revision != self.tape.revision:
                    raise StudioError("Progetto modificato durante il caricamento audio.")
                if type(anchor_ms) is not int or not 0 <= anchor_ms < self.tape.media["duration_ms"]:
                    raise StudioError("Posizione audio fuori dal video.")
                target = self._audio_path(digest)
                if target.exists():
                    if target.is_symlink() or not target.is_file():
                        raise StudioError("File audio locale non valido.")
                    os.replace(candidate, target)
                else:
                    os.replace(candidate, target)
                if os.name == "posix":
                    target.chmod(0o600)
                # Re-link missing assets after importing a portable project.
                if not any(c["asset_sha256"] == digest for c in self.tape.view.audio_clips):
                    clip = {
                        "id": uuid.uuid4().hex, "asset_sha256": digest,
                        "filename": label, "start_ms": max(0, anchor_ms - duration_ms),
                        "duration_ms": duration_ms, "gain_db": -12,
                    }
                    self._install_tape(self.tape.append("audio.add", {"clip": clip}))
            finally:
                self.importing = False

    def begin_import(self, name: str) -> tuple[Path, str]:
        label = Path(name).name.strip()
        suffix = Path(label).suffix.lower()
        if not label or "\\" in label or suffix not in ALLOWED_VIDEO_EXTENSIONS:
            raise StudioError("Formato non supportato. Usa MP4, MOV, M4V, MKV o WebM.")
        with self.lock:
            self._ensure_unlocked()
            self.importing = True
        return self.directory / f"incoming-{uuid.uuid4().hex}{suffix}", label[:160]

    def abort_import(self, candidate: Path) -> None:
        with self.lock:
            candidate.unlink(missing_ok=True)
            self.importing = False

    def finish_import(
        self, candidate: Path, label: str, info: MediaInfo | None, sha256: str | None = None
    ) -> None:
        with self.lock:
            try:
                if info is None:
                    candidate.unlink(missing_ok=True)
                    return
                if sha256 is None:
                    with candidate.open("rb") as file:
                        sha256 = hashlib.file_digest(file, "sha256").hexdigest()
                tape = ProjectTape({
                    "filename": label, "sha256": sha256,
                    "duration_ms": info.duration_ms, "has_audio": info.has_audio,
                })
                new_source = candidate
                if self.store is not None:
                    # Commit point is the atomic JSON checkpoint, NOT in-memory state.
                    # Leave the old session intact until the new checkpoint succeeds.
                    new_source = self.store.media_path(sha256, candidate.suffix)
                    os.replace(candidate, new_source)
                    if os.name == "posix":
                        new_source.chmod(0o600)
                    self.store.save(tape, new_source)

                old_source = self.source
                self.source = new_source
                self.filename = label
                self.media_id = uuid.uuid4().hex
                self.visual_sharing_enabled = False
                self.audio_sharing_enabled = False
                self._audio_observation_times.clear()
                self._observation_times.clear()
                self.media_sha256 = sha256
                self.info = info
                self.tape = tape
                self.variants = None
                self.plan = None
                self.suggested_plan = None
                self.approved = False
                self.transcript = None
                self.export_ready = False
                self.preview_ready = False
                self.preview_range_ready = False
                self.preview_range_window = None
                self.waveform = None
                self.waveform_status = "idle"
                self.waveform_error = None
                self.recovered = False
                self.recovery_warning = None
                self.job = {"status": "idle", "kind": None, "error": None}
                self._start_waveform()
                if self.store:
                    self.store.cleanup_orphans(new_source)
                elif old_source and old_source != new_source:
                    old_source.unlink(missing_ok=True)
                (self.directory / "export.mp4").unlink(missing_ok=True)
                (self.directory / "preview.mp4").unlink(missing_ok=True)
                (self.directory / "preview-range.mp4").unlink(missing_ok=True)
            finally:
                self.importing = False

    def _install_tape(
        self, tape: ProjectTape, *, persist: bool = True,
        variant_bundle: VariantWorkspace | None = None,
    ) -> None:
        """Only expose tape and sibling variants after one successful autosave."""
        assert self.source is not None
        new_variants = (
            variant_bundle if variant_bundle is not None
            else self.variants.with_active_tape(tape) if self.variants else None
        )
        if new_variants is not None and (
            new_variants.tapes[new_variants.active].as_dict() != tape.as_dict()
        ):
            raise StudioError("La variante attiva non corrisponde al montaggio.")
        new_plan = tape.edit_plan(str(self.source))
        proposal = tape.view.suggested
        suggested_plan = (
            EditPlan(
                source=str(self.source), source_duration_ms=tape.media["duration_ms"],
                has_audio=tape.media["has_audio"],
                segments=tuple(Interval(s["start_ms"], s["end_ms"]) for s in proposal),
            )
            if proposal is not None else None
        )
        if persist and self.store:
            self.store.save(
                tape, self.source, transcript=self.transcript,
                variant_bundle=new_variants,
            )
        self.tape = tape
        self.variants = new_variants
        self.plan = new_plan
        self.suggested_plan = suggested_plan
        self.approved = tape.view.approved
        self.export_ready = False
        self.preview_ready = False
        self.preview_range_ready = False
        self.preview_range_window = None
        (self.directory / "preview-range.mp4").unlink(missing_ok=True)
        (self.directory / "export.mp4").unlink(missing_ok=True)
        (self.directory / "preview.mp4").unlink(missing_ok=True)

    def clear_session(self) -> None:
        """Forget explicitly, including managed cached media and recovery backups."""
        with self.lock:
            self._ensure_unlocked()
            if self.store:
                self.store.drop()
            elif self.source:
                self.source.unlink(missing_ok=True)
            (self.directory / "export.mp4").unlink(missing_ok=True)
            (self.directory / "preview.mp4").unlink(missing_ok=True)
            (self.directory / "preview-range.mp4").unlink(missing_ok=True)
            for image in self.directory.glob("pip-*"):
                if image.is_file() or image.is_symlink():
                    image.unlink(missing_ok=True)
            self.visual_sharing_enabled = False
            self.audio_sharing_enabled = False
            self._audio_observation_times.clear()
            self._observation_times.clear()
            self.source = None
            self.filename = None
            self.info = None
            self.media_sha256 = None
            self.media_id = None
            self.tape = None
            self.variants = None
            self.plan = None
            self.suggested_plan = None
            self.approved = False
            self.transcript = None
            self.export_ready = False
            self.preview_ready = False
            self.preview_range_ready = False
            self.preview_range_window = None
            self.waveform = None
            self.waveform_status = "idle"
            self.waveform_error = None
            self.recovered = False
            self.recovery_warning = None
            self.job = {"status": "idle", "kind": None, "error": None}

    def _start_waveform(self) -> None:
        """Start non-blocking waveform extraction for the current source.

        The media_id token prevents an old background worker from overwriting
        the waveform of a newly imported/cleared video.
        """
        if self.source is None or self.info is None:
            return
        source, info, token = self.source, self.info, self.media_id
        if not info.has_audio:
            self.waveform = []
            self.waveform_status = "ready"
            return
        self.waveform = None
        self.waveform_error = None
        self.waveform_status = "running"

        def worker() -> None:
            try:
                values = waveform_envelope(source, info.duration_ms, has_audio=info.has_audio)
            except Exception as exc:
                with self.lock:
                    if self.media_id == token:
                        self.waveform_status = "failed"
                        self.waveform_error = str(exc)[:250]
            else:
                with self.lock:
                    if self.media_id == token:
                        self.waveform = values
                        self.waveform_status = "ready"

        threading.Thread(target=worker, name="pausio-waveform", daemon=True).start()

    def set_visual_consent(self, enabled: bool) -> None:
        """Only invoked by a deliberate local Studio checkbox action."""
        if type(enabled) is not bool:
            raise StudioError("Consenso visuale non valido.")
        with self.lock:
            if self.source is None or self.media_id is None:
                raise StudioError("Importa un video per gestire la condivisione.")
            self.visual_sharing_enabled = enabled
            if not enabled:
                self._observation_times.clear()

    def set_audio_consent(self, enabled: bool) -> None:
        """The local Studio UI must explicitly opt in to sharing speech/audio."""
        if type(enabled) is not bool:
            raise StudioError("Consenso audio non valido.")
        with self.lock:
            if self.source is None or self.media_id is None:
                raise StudioError("Importa un video per gestire la condivisione.")
            self.audio_sharing_enabled = enabled
            if not enabled:
                self._audio_observation_times.clear()

    def observe_audio(self, *, scope: str, start_ms: int, duration_ms: int,
                      revision: int, media_id: str) -> bytes:
        """Extract a bounded real audio sample, with independent opt-in."""
        if (scope not in ("source","preview","range") or
            type(start_ms) is not int or type(duration_ms) is not int or
            type(revision) is not int or type(media_id) is not str or
            not 500 <= duration_ms <= 6000):
            raise StudioError("Richiesta audio non valida.")
        if not self._audio_observation_slot.acquire(blocking=False):
            raise StudioError("Un'altra osservazione audio è in corso.")
        try:
            with self.lock:
                if not self.audio_sharing_enabled:
                    raise VisualConsentRequired(
                        "Attiva «Condividi brevi audio con ChatGPT» in Video FX.")
                self._ensure_unlocked()
                if (self.tape is None or self.source is None or
                    self.media_id != media_id or self.tape.revision != revision):
                    raise StudioError("Media o revisione superati: aggiorna il progetto.")
                if scope == "source":
                    path=self.source
                    total=self.info.duration_ms if self.info else 0
                    relative=start_ms
                else:
                    if self.plan is None:
                        raise StudioError("Prepara prima il montaggio.")
                    total=sum(x.end_ms-x.start_ms for x in self.plan.segments)
                    if scope == "preview":
                        if not self.preview_ready:
                            raise StudioError("Genera una preview FFmpeg aggiornata.")
                        path=self.directory/"preview.mp4"
                        relative=start_ms
                    else:
                        window=self.preview_range_window
                        if not self.preview_range_ready or window is None:
                            raise StudioError("Genera una clip FFmpeg aggiornata.")
                        begin=window["start_ms"]
                        if not begin <= start_ms or start_ms+duration_ms > begin+window["duration_ms"]:
                            raise StudioError("Audio fuori dall'intervallo della clip.")
                        path=self.directory/"preview-range.mp4"
                        relative=start_ms-begin
                if (not 0 <= start_ms or start_ms+duration_ms > total or
                    path.is_symlink() or not path.is_file()):
                    raise StudioError("Audio fuori dal video o media non disponibile.")
                now=time.monotonic()
                self._audio_observation_times=[
                    t for t in self._audio_observation_times if now-t < 60]
                if len(self._audio_observation_times)>=4:
                    raise StudioError("Limite di 4 estratti audio al minuto raggiunto.")
                self._audio_observation_times.append(now)
            data=audio_wav(path,relative,duration_ms)
            with self.lock:
                if (not self.audio_sharing_enabled or self.media_id != media_id
                    or self.tape is None or self.tape.revision != revision
                    or (scope=="preview" and not self.preview_ready)
                    or (scope=="range" and (not self.preview_range_ready
                        or self.preview_range_window != window))):
                    raise StudioError("Consenso o progetto modificato durante l'estrazione.")
            return data
        finally:
            self._audio_observation_slot.release()

    def observe_frame(self, *, scope: str, at_ms: int, revision: int,
                      media_id: str) -> bytes:
        """Bounded FFmpeg extraction, bound to the current media and revision."""
        if (scope not in ("source", "preview", "range") or
            type(at_ms) is not int or type(revision) is not int or
            type(media_id) is not str):
            raise StudioError("Richiesta frame non valida.")
        if not self._observation_slot.acquire(blocking=False):
            raise StudioError("Un'altra osservazione è in corso.")
        try:
            with self.lock:
                if not self.visual_sharing_enabled:
                    raise VisualConsentRequired(
                        "Attiva «Condividi fotogrammi con ChatGPT» in Video FX.")
                self._ensure_unlocked()
                if (self.tape is None or self.source is None or
                    self.media_id != media_id or self.tape.revision != revision):
                    raise StudioError("Media o revisione superati: aggiorna il progetto.")
                if scope == "source":
                    path = self.source
                    total = self.info.duration_ms if self.info else 0
                    relative = at_ms
                else:
                    if self.plan is None:
                        raise StudioError("Prepara prima il montaggio.")
                    total = sum(x.end_ms-x.start_ms for x in self.plan.segments)
                    if scope == "preview":
                        if not self.preview_ready:
                            raise StudioError("Genera prima una preview FFmpeg aggiornata.")
                        path = self.directory / "preview.mp4"
                        relative = at_ms
                    else:
                        window = self.preview_range_window
                        if not self.preview_range_ready or window is None:
                            raise StudioError("Genera prima una clip FFmpeg aggiornata.")
                        begin = window["start_ms"]
                        if not begin <= at_ms < begin + window["duration_ms"]:
                            raise StudioError("Frame fuori dall'intervallo della clip.")
                        path = self.directory / "preview-range.mp4"
                        relative = at_ms - begin
                if not 0 <= at_ms < total or path.is_symlink() or not path.is_file():
                    raise StudioError("Frame fuori dal video o media non disponibile.")
                now = time.monotonic()
                self._observation_times = [
                    t for t in self._observation_times if now-t < 60]
                if len(self._observation_times) >= 12:
                    raise StudioError("Limite di 12 fotogrammi al minuto raggiunto.")
                self._observation_times.append(now)
            data = frame_jpeg(path, relative)
            with self.lock:
                if (not self.visual_sharing_enabled or self.media_id != media_id
                    or self.tape is None or self.tape.revision != revision
                    or (scope == "preview" and not self.preview_ready)
                    or (scope == "range" and not self.preview_range_ready)):
                    raise StudioError("Consenso o progetto modificato durante l'estrazione.")
            return data
        finally:
            self._observation_slot.release()

    def get_waveform(self) -> dict:
        with self.lock:
            if self.waveform_status != "ready" or self.info is None:
                raise StudioError(self.waveform_error or "Waveform non ancora disponibile.")
            return {
                "media_id": self.media_id,
                "duration_ms": self.info.duration_ms,
                "values": list(self.waveform or []),
            }

    def get_audio_waveform(self, digest: str) -> dict:
        """Return real FFmpeg envelope for a user-imported FX, never a fake waveform."""
        with self.lock:
            clip = next(
                (row for row in (self.tape.view.audio_clips if self.tape else ())
                 if row["asset_sha256"] == digest), None
            )
            if clip is None:
                raise StudioError("Effetto audio non presente nel progetto.")
            path = self._audio_path(digest)
            if path.is_symlink() or not path.is_file():
                raise StudioError("Effetto audio mancante: reimporta il file.")
            with path.open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                    raise StudioError("Effetto audio modificato: reimporta il file.")
            duration_ms = clip["duration_ms"]
        peaks = waveform_envelope(path, duration_ms, has_audio=True, bins=900)
        return {"asset_sha256": digest, "duration_ms": duration_ms, "values": peaks}

    def generate_captions(self, raw: dict) -> None:
        """Turn the *current* in-memory ASR draft into a portable edit event."""
        with self.lock:
            self._ensure_unlocked()
            if self.tape is None or self.info is None or self.transcript is None:
                raise StudioError("Trascrivi prima il parlato per creare sottotitoli.")
            if not isinstance(raw, dict) or set(raw) != {"revision", "style"}:
                raise StudioError("Generazione sottotitoli: parametri non validi.")
            if type(raw["revision"]) is not int or raw["revision"] != self.tape.revision:
                raise StudioError("Versione progetto non aggiornata. Ricarica e riprova.")
            if raw["style"] not in CAPTION_STYLES:
                raise StudioError("Stile sottotitoli non valido.")
            try:
                proposals = propose_captions(
                    self.transcript, source_duration_ms=self.info.duration_ms
                )
                if not proposals:
                    raise ValueError("La trascrizione non contiene parole da sottotitolare.")
                cues = [{"id": uuid.uuid4().hex, **row} for row in proposals]
                next_tape = self.tape.append(
                    "caption.set", {"style": raw["style"], "cues": cues}
                )
            except (ValueError, ProjectFormatError) as exc:
                raise StudioError(str(exc)) from exc
            self._install_tape(next_tape)

    def suggest_visual_fx(self, raw: dict) -> dict:
        """Read-only, revision-bound candidate proposal (not an editing event)."""
        with self.lock:
            self._ensure_unlocked()
            if self.tape is None or self.info is None or self.media_sha256 is None:
                raise StudioError("Importa un video prima di suggerire effetti.")
            if (not isinstance(raw, dict) or set(raw) not in (
                    {"revision", "preset"}, {"revision", "preset", "options"})):
                raise StudioError("Preset FX richiede revision e preset.")
            revision = raw["revision"]
            if type(revision) is not int or revision != self.tape.revision:
                raise StudioError("Versione del progetto non aggiornata. Ricarica e riprova.")
            if type(raw["preset"]) is not str:
                raise StudioError("Preset FX non valido.")
            try:
                return propose_visual_fx(
                    segments=[dict(s) for s in self.tape.view.segments],
                    transcript=self.transcript,
                    existing=[dict(fx) for fx in self.tape.view.video_fx],
                    preset=raw["preset"],
                    media_sha256=self.media_sha256,
                    base_revision=revision,
                    overrides=raw.get("options"),
                    waveform=(list(self.waveform) if self.waveform_status=="ready"
                              and self.waveform else None),
                    source_duration_ms=self.info.duration_ms,
                )
            except ValueError as exc:
                raise StudioError(str(exc)) from exc

    def suggest_editorial_plan(self, raw: dict) -> dict:
        """Read-only, source-cited plan; no background AI or automatic edits."""
        with self.lock:
            self._ensure_unlocked()
            if self.tape is None or self.info is None or self.media_sha256 is None:
                raise StudioError("Importa e analizza un video per proporre la regia.")
            if not isinstance(raw, dict) or set(raw) != {"revision", "preset"}:
                raise StudioError("La regia richiede revision e preset.")
            revision = raw["revision"]
            if type(revision) is not int or revision != self.tape.revision:
                raise StudioError("Versione progetto non aggiornata. Ricalcola la regia.")
            try:
                return propose_editorial_plan(
                    segments=[dict(s) for s in self.tape.view.segments],
                    captions=[dict(cue) for cue in self.tape.view.captions],
                    existing_graphics=[dict(g) for g in self.tape.view.graphic_overlays],
                    existing_fx=[dict(fx) for fx in self.tape.view.video_fx],
                    transcript=self.transcript,
                    preset=raw["preset"],media_sha256=self.media_sha256,
                    base_revision=revision,
                    source_duration_ms=self.info.duration_ms,
                )
            except ValueError as exc:
                raise StudioError(str(exc)) from exc

    def suggest_style_variants(self, raw: dict) -> dict:
        """Propose three review-only storyboards on the current edited timeline."""
        with self.lock:
            self._ensure_unlocked()
            if (self.tape is None or self.plan is None or
                    self.info is None or self.media_sha256 is None):
                raise StudioError("Importa e prepara un montaggio prima di creare le varianti.")
            if not isinstance(raw, dict) or set(raw) != {"revision", "beats"}:
                raise StudioError("Le varianti richiedono revision e beats.")
            revision = raw["revision"]
            if type(revision) is not int or revision != self.tape.revision:
                raise StudioError("La revisione del progetto è cambiata.")
            output_ms = sum(s.end_ms - s.start_ms for s in self.plan.segments)
            try:
                variants = propose_three_variants(raw["beats"], output_ms)
            except ValueError as exc:
                raise StudioError(str(exc)) from exc
            return {
                "base_revision": revision,
                "media_sha256": self.media_sha256,
                "variants": variants,
                "review_required": True,
            }

    def fork_style_variants(self, raw: dict) -> None:
        """Create three separately undoable copies and save them atomically."""
        with self.lock:
            self._ensure_unlocked()
            if self.variants is not None:
                raise StudioError("Le tre versioni esistono già. Selezionane una.")
            if self.tape is None or self.plan is None or self.source is None:
                raise StudioError("Prepara prima la timeline e importa un video.")
            if (not isinstance(raw, dict) or set(raw) != {"revision"} or
                    type(raw["revision"]) is not int or
                    raw["revision"] != self.tape.revision):
                raise StudioError("Revisione non valida per creare le tre versioni.")
            try:
                bundle = VariantWorkspace.fork(self.tape)
                # Explicit "create three variants" action applies caption style
                # independently to each copy; existing caption content/timing
                # and every other track are preserved.
                if self.tape.view.captions:
                    new_tapes = {}
                    for key in STYLE_IDS:
                        tape = bundle.tapes[key]
                        wanted = PACKS[key].caption_preset
                        if tape.view.caption_style != wanted:
                            tape = tape.append("caption.style", {"style": wanted})
                        new_tapes[key] = tape
                    bundle = VariantWorkspace(bundle.active, new_tapes)
                self._install_tape(
                    bundle.tapes[bundle.active], variant_bundle=bundle
                )
                self.media_id = uuid.uuid4().hex  # Invalidate stale plans for pre-fork view.
            except (ValueError, ProjectFormatError) as exc:
                raise StudioError(str(exc)) from exc

    def switch_style_variant(self, raw: dict) -> None:
        """Switch local editor's single active preview/export to another tape."""
        with self.lock:
            self._ensure_unlocked()
            if self.variants is None or self.tape is None:
                raise StudioError("Crea prima le tre versioni.")
            if (not isinstance(raw, dict) or set(raw) != {"revision", "style_id"} or
                    type(raw["revision"]) is not int or
                    raw["revision"] != self.tape.revision or
                    type(raw["style_id"]) is not str or
                    raw["style_id"] not in STYLE_IDS):
                raise StudioError("Variante o revisione non valida.")
            if self.variants.active == raw["style_id"]:
                return
            try:
                bundle = self.variants.switch(raw["style_id"])
                self._install_tape(
                    bundle.tapes[bundle.active], variant_bundle=bundle
                )
                self.media_id = uuid.uuid4().hex  # New per-variant observation token.
            except ValueError as exc:
                raise StudioError(str(exc)) from exc

    def suggest_style_variants_auto(self, raw: dict) -> dict:
        """Three reviewable technical edit plans from actual caption/cut evidence.

        This reuses the existing conservative editorial planner, NOT semantic AI.
        The source, project tape and preview are never mutated.
        """
        with self.lock:
            self._ensure_unlocked()
            if (self.tape is None or self.plan is None or self.info is None or
                    self.media_sha256 is None):
                raise StudioError("Prepara un montaggio per confrontare i tre stili.")
            if not isinstance(raw, dict) or set(raw) != {"revision"}:
                raise StudioError("La richiesta richiede solo la revisione.")
            revision = raw["revision"]
            if type(revision) is not int or revision != self.tape.revision:
                raise StudioError("Proposte scadute: aggiorna la revisione del progetto.")
            segments = [dict(x) for x in self.tape.view.segments]
            captions = [dict(x) for x in self.tape.view.captions]
            graphics = [dict(x) for x in self.tape.view.graphic_overlays]
            fx = [dict(x) for x in self.tape.view.video_fx]
            variants = {}
            try:
                for style_id, pack in PACKS.items():
                    suggestion = propose_editorial_plan(
                        segments=segments, captions=captions,
                        existing_graphics=graphics, existing_fx=fx,
                        transcript=self.transcript, preset=pack.editorial_preset,
                        media_sha256=self.media_sha256,
                        base_revision=revision,
                        source_duration_ms=self.info.duration_ms,
                    )
                    variants[style_id] = {
                        "style_id": style_id,
                        "style_version": 1,
                        "caption_preset_suggestion": pack.caption_preset,
                        "camera_preset_suggestion": pack.camera_preset,
                        "editorial_preset_suggestion": pack.editorial_preset,
                        "candidates": suggestion["candidates"],
                        "missing_signals": suggestion["missing_signals"],
                    }
            except ValueError as exc:
                raise StudioError(str(exc)) from exc
            return {
                "base_revision": revision,
                "media_sha256": self.media_sha256,
                "variants": variants,
                "review_required": True,
                "explanation": "Proposte tecniche da sottotitoli e tagli; non analisi semantica AI.",
            }

    def suggest_face_anchor(self, raw: dict) -> dict:
        """Opt-in read-only local sample; only a human/agent edit changes framing."""
        with self.lock:
            self._ensure_unlocked()
            if (not isinstance(raw, dict) or set(raw) != {"revision","effect_id"} or
                    type(raw["revision"]) is not int or
                    type(raw["effect_id"]) is not str):
                raise StudioError("Face reframe requires revision and effect_id")
            if self.tape is None or self.source is None or self.media_sha256 is None:
                raise StudioError("Import a video before face analysis")
            if raw["revision"] != self.tape.revision:
                raise StudioError("Versione del progetto non aggiornata")
            effect=next((fx for fx in self.tape.view.video_fx
                         if fx["id"]==raw["effect_id"]),None)
            if effect is None:
                raise StudioError("Video FX not found")
            source,sha,revision=self.source,self.media_sha256,self.tape.revision
            zoom=effect["end_scale_pct"]
            start,end=effect["start_ms"],effect["end_ms"]
        try:
            outcome=propose_face_anchor(source,start_ms=start,end_ms=end,
                                        zoom_pct=zoom)
        except (FaceAnalysisUnavailable,ValueError) as exc:
            raise StudioError(str(exc)) from exc
        with self.lock:
            if (self.tape is None or self.tape.revision != revision or
                    self.media_sha256 != sha or self.source != source):
                raise StudioError("The project changed during face analysis")
        return {**outcome,"effect_id":effect["id"],
                "base_revision":revision,"media_sha256":sha}

    def command(self, raw: dict) -> None:
        """Execute a version-checked typed command requested by the Studio UI."""
        with self.lock:
            self._ensure_unlocked()
            if self.tape is None:
                raise StudioError("Importa un video prima di modificarlo.")
            if not isinstance(raw, dict) or set(raw) != {"revision", "type", "payload"}:
                raise StudioError("Il comando richiede revision, type e payload.")
            rev = raw["revision"]
            if not isinstance(rev, int) or isinstance(rev, bool) or rev != self.tape.revision:
                raise StudioError("Versione del progetto non aggiornata. Ricarica e riprova.")
            kind = raw["type"]
            if not isinstance(kind, str) or kind not in (UI_COMMANDS | {"history.undo", "history.redo"}):
                raise StudioError("Comando UI non supportato.")
            payload = raw["payload"]
            if not isinstance(payload, dict):
                raise StudioError("Parametri del comando non validi.")
            if kind in {"history.undo", "history.redo"}:
                if payload:
                    raise StudioError("Undo/Redo non accetta parametri.")
                try:
                    next_tape = self.tape.undo() if kind == "history.undo" else self.tape.redo()
                except ProjectFormatError as exc:
                    raise StudioError(str(exc)) from exc
                self._install_tape(next_tape)
                return
            if kind == "segment.insert":
                if set(payload) != {"start_ms", "end_ms"}:
                    raise StudioError("Aggiungi intervallo richiede start_ms ed end_ms.")
                payload = {"segment": {
                    "id": uuid.uuid4().hex,
                    "start_ms": payload["start_ms"],
                    "end_ms": payload["end_ms"],
                }}
            try:
                next_tape = self.tape.append(kind, payload)
            except ProjectFormatError as exc:
                raise StudioError(str(exc)) from exc
            self._install_tape(next_tape)

    def save_plan(self, raw_segments: object) -> None:
        """Compatibility endpoint: still records an explicit timeline.replace event."""
        with self.lock:
            self._ensure_unlocked()
            if self.source is None or self.info is None or self.tape is None:
                raise StudioError("Importa un video prima di modificare il montaggio.")
            if not isinstance(raw_segments, list) or not 1 <= len(raw_segments) <= 200:
                raise StudioError("Inserisci da 1 a 200 intervalli da mantenere.")
            try:
                intervals = tuple(Interval(**row) for row in raw_segments)
                EditPlan(
                    source=str(self.source), source_duration_ms=self.info.duration_ms,
                    segments=intervals, has_audio=self.info.has_audio,
                )
            except (TypeError, ValueError) as exc:
                raise StudioError(f"Intervalli non validi: {exc}") from exc
            old_segments = self.tape.view.segments
            rows = [{
                "id": old_segments[i]["id"] if i < len(old_segments) else uuid.uuid4().hex,
                "start_ms": interval.start_ms, "end_ms": interval.end_ms,
            } for i, interval in enumerate(intervals)]
            try:
                next_tape = self.tape.append("timeline.replace", {"segments": rows})
            except ProjectFormatError as exc:
                raise StudioError(str(exc)) from exc
            self._install_tape(next_tape)

    def approve_plan(self) -> None:
        with self.lock:
            self._ensure_unlocked()
            if self.tape is None:
                raise StudioError("Analizza un video prima di confermare il montaggio.")
            try:
                self._install_tape(self.tape.append("timeline.approve", {}))
            except ProjectFormatError as exc:
                raise StudioError(str(exc)) from exc

    def export_style_variants(self) -> dict:
        """Export all three command tapes, never source media or ASR text."""
        with self.lock:
            if self.variants is None or self.tape is None:
                raise StudioError("Crea prima le tre versioni.")
            return self.variants.as_dict()

    def import_style_variants(self, raw: dict) -> None:
        """Explicitly restore a verified three-version bundle on the imported video."""
        with self.lock:
            self._ensure_unlocked()
            if (self.tape is None or self.info is None or self.source is None or
                    self.media_sha256 is None or self.filename is None):
                raise StudioError("Importa prima il video originale.")
            if self.variants is not None:
                raise StudioError("Le tre versioni esistono già: non sovrascriverle.")
            if (not isinstance(raw, dict) or set(raw) != {"revision", "bundle"} or
                    type(raw["revision"]) is not int or
                    raw["revision"] != self.tape.revision):
                raise StudioError("Revisione del progetto non aggiornata.")
            try:
                imported = VariantWorkspace.from_dict(raw["bundle"])
                restored = {}
                for key in STYLE_IDS:
                    tape = imported.tapes[key]
                    tape.require_media(
                        sha256=self.media_sha256,
                        duration_ms=self.info.duration_ms,
                        has_audio=self.info.has_audio,
                    )
                    # A renamed local copy of the SAME video is legitimate.
                    # Normalize only its display filename, not hash or commands.
                    if tape.media["filename"] != self.filename:
                        document = tape.as_dict()
                        document["media"]["filename"] = self.filename
                        tape = ProjectTape.from_dict(document)
                    restored[key] = tape
                bundle = VariantWorkspace(imported.active, restored)
                self._install_tape(
                    bundle.tapes[bundle.active], variant_bundle=bundle
                )
                self.media_id = uuid.uuid4().hex
            except (ValueError, ProjectFormatError) as exc:
                raise StudioError("Import varianti non valido: " + str(exc)) from exc

    def export_project(self) -> dict:
        with self.lock:
            if self.tape is None:
                raise StudioError("Importa un video prima di esportare il progetto.")
            return self.tape.as_dict()

    def import_project(self, raw: dict) -> None:
        with self.lock:
            self._ensure_unlocked()
            if self.tape is None or self.info is None or self.media_sha256 is None:
                raise StudioError("Importa prima il video originale da collegare al progetto.")
            try:
                incoming = ProjectTape.from_dict(raw)
                incoming.require_media(
                    sha256=self.media_sha256,
                    duration_ms=self.info.duration_ms, has_audio=self.info.has_audio,
                )
            except ProjectFormatError as exc:
                raise StudioError(str(exc)) from exc
            self._install_tape(incoming)

    def start_job(
        self, kind: str, *, settings: object | None = None, asr: object | None = None,
        range_start_ms: object | None = None, range_duration_ms: object | None = None
    ) -> None:
        if kind not in {"analyze", "render", "transcribe", "preview", "preview_range"}:
            raise StudioError("Operazione sconosciuta.")
        if kind != "analyze" and settings is not None:
            raise StudioError("Le impostazioni di taglio sono valide solo per Analizza.")
        if kind != "transcribe" and asr is not None:
            raise StudioError("Le impostazioni ASR sono valide solo per Trascrivi.")
        if kind != "preview_range" and (
            range_start_ms is not None or range_duration_ms is not None
        ):
            raise StudioError("Intervallo valido solo per la preview rapida.")
        try:
            cut_settings = validate_cut_settings(settings) if kind == "analyze" else None
            asr_options = validate_asr_settings(asr) if kind == "transcribe" else None
        except ValueError as exc:
            raise StudioError(str(exc)) from exc
        with self.lock:
            self._ensure_unlocked()
            if self.source is None or self.info is None:
                raise StudioError("Importa prima un video.")
            if kind == "render" and (self.plan is None or not self.approved):
                raise StudioError("Conferma il montaggio prima dell'esportazione.")
            if kind == "preview" and self.plan is None:
                raise StudioError("Analizza o prepara un montaggio prima dell'anteprima.")
            selection = None
            if kind == "preview_range":
                if self.plan is None:
                    raise StudioError("Prepara prima un montaggio per la preview rapida.")
                total = sum(seg.end_ms-seg.start_ms for seg in self.plan.segments)
                if (type(range_start_ms) is not int or type(range_duration_ms) is not int
                    or range_start_ms < 0 or range_start_ms >= total
                    or not 250 <= range_duration_ms <= 10_000
                    or range_start_ms + range_duration_ms > total):
                    raise StudioError("Intervallo output non valido: scegli 0,25–10 secondi.")
                selection = {"start_ms": range_start_ms, "duration_ms": range_duration_ms}
                cache_path = self.directory / "preview-range.mp4"
                if (self.preview_range_ready and self.preview_range_window == selection
                    and cache_path.is_file() and not cache_path.is_symlink()):
                    self.job = {"status": "completed", "kind": "preview_range", "error": None}
                    return
                self.preview_range_ready = False
                self.preview_range_window = None
            active_fx = []
            if kind in {"render", "preview", "preview_range"} and self.tape is not None and (kind != "preview_range" or not self.preview_ready):
                for clip in self.tape.view.audio_clips:
                    path = self._audio_path(clip["asset_sha256"])
                    if path.is_symlink() or not path.is_file():
                        raise StudioError("Effetto audio mancante: reimporta il file originale.")
                    with path.open("rb") as handle:
                        if hashlib.file_digest(handle, "sha256").hexdigest() != clip["asset_sha256"]:
                            raise StudioError("Effetto audio modificato: reimporta il file.")
                    active_fx.append((path, dict(clip)))
            source = self.source
            info = self.info
            plan = self.plan
            if kind == "render":
                self.export_ready = False
            if kind == "preview":
                self.preview_ready = False
                self.preview_range_ready = False
                self.preview_range_window = None
                (self.directory / "preview-range.mp4").unlink(missing_ok=True)
            if kind == "preview_range":
                (self.directory / "preview-range.mp4").unlink(missing_ok=True)
            self.job = {"status": "running", "kind": kind, "error": None}

        def worker() -> None:
            try:
                if kind == "analyze":
                    assert cut_settings is not None
                    policy = policy_from_cut_settings(cut_settings)
                    silences = (
                        detect_silences(
                            source, info.duration_ms,
                            noise_db=int(cut_settings["noise_db"]),
                            min_detection_ms=min(550, policy.min_silence_ms),
                        ) if info.has_audio else []
                    )
                    proposal = EditPlan(
                        source=str(source), source_duration_ms=info.duration_ms,
                        has_audio=info.has_audio,
                        segments=propose_segments(info.duration_ms, silences, policy),
                    )
                    with self.lock:
                        assert self.tape is not None
                        next_tape = self.tape.append("analysis.propose", {
                            "segments": [
                                {"id": uuid.uuid4().hex,
                                 "start_ms": segment.start_ms, "end_ms": segment.end_ms}
                                for segment in proposal.segments
                            ],
                            "engine": "ffmpeg.silencedetect",
                            "policy": "ai-natural",
                            "noise_db": cut_settings["noise_db"],
                            "settings": cut_settings,
                            "detected_silences": len(silences),
                        })
                        self._install_tape(next_tape)
                elif kind == "transcribe":
                    assert asr_options is not None
                    result = transcribe_video_local(source, **asr_options)
                    with self.lock:
                        # Publish only after the private checkpoint is durable:
                        # a disk-write error must not claim ASR was saved.
                        if self.store:
                            assert self.tape is not None and self.source is not None
                            self.store.save(self.tape, self.source, transcript=result,
                                            variant_bundle=self.variants)
                        self.transcript = result
                elif kind == "preview_range" and self.preview_ready:
                    assert selection is not None
                    extract_preview_range(
                        self.directory / "preview.mp4",
                        self.directory / "preview-range.mp4",
                        start_ms=selection["start_ms"],
                        duration_ms=selection["duration_ms"],
                    )
                    with self.lock:
                        self.preview_range_window = dict(selection)
                        self.preview_range_ready = True
                elif kind in {"render", "preview", "preview_range"}:
                    assert plan is not None
                    with self.lock:
                        assert self.tape is not None
                        current_captions = self.tape.view.captions
                        current_style = self.tape.view.caption_style
                        current_config = self.tape.view.caption_config
                        current_audio_mix = dict(self.tape.view.audio_mix)
                        indexed = {seg["id"]: i for i,seg in enumerate(self.tape.view.segments)}
                        current_visual_fx = [
                            {"segment_index": indexed[fx["segment_id"]],
                             **{key:value for key,value in fx.items()
                                if key not in {"id","segment_id"}}}
                            for fx in self.tape.view.video_fx
                        ]
                        current_transitions = [
                            {"boundary_index":indexed[t["left_segment_id"]],
                             "kind":t["kind"],"duration_ms":t["duration_ms"]}
                            for t in self.tape.view.video_transitions
                        ]
                    active_images = []
                    for item in self.tape.view.image_overlays:
                        path = self._image_path(item["asset_sha256"], item["filename"])
                        if path.is_symlink() or not path.is_file():
                            raise StudioError("Immagine PIP mancante: reimporta l'originale.")
                        active_images.append((path, dict(item)))
                    mapped = remap_captions(current_captions, plan.segments)
                    graphics = remap_graphics(self.tape.view.graphic_overlays, plan.segments)
                    render(
                        source, self.directory / (
                            "preview-range.mp4" if kind == "preview_range" else
                            "preview.mp4" if kind == "preview" else "export.mp4"
                        ),
                        plan.segments, has_audio=plan.has_audio, overwrite=True,
                        size=(540, 960) if kind != "render" else (1080, 1920),
                        captions=mapped, caption_style=current_style,
                        caption_config=current_config,
                        graphic_overlays=graphics,
                        scene_templates=[dict(x) for x in self.tape.view.scene_templates],
                        image_overlays=active_images,
                        audio_fx=active_fx, audio_mix=current_audio_mix,
                        video_fx=current_visual_fx,
                        video_transitions=current_transitions,
                        output_window=(selection["start_ms"], selection["duration_ms"])
                        if kind == "preview_range" and selection else None,
                    )
                    with self.lock:
                        if kind == "preview_range":
                            self.preview_range_window = dict(selection)
                            self.preview_range_ready = True
                        elif kind == "preview":
                            self.preview_ready = True
                        else:
                            self.export_ready = True
                with self.lock:
                    self.job = {"status": "completed", "kind": kind, "error": None}
            except Exception as exc:
                with self.lock:
                    self.job = {"status": "failed", "kind": kind, "error": str(exc)[:350]}

        threading.Thread(target=worker, name=f"pausio-{kind}", daemon=True).start()


class StudioServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = STUDIO_LISTEN_BACKLOG

    def __init__(self, address: tuple[str, int], workspace: StudioWorkspace, library_directory: Path | None = None):
        self.workspace = workspace
        self.library_studio = SessionStudio(library_directory)
        self._client_slots = threading.BoundedSemaphore(MAX_ACTIVE_CONNECTIONS)
        super().__init__(address, StudioHandler)

    def server_close(self):
        self.library_studio.close()
        super().server_close()

    def get_request(self):
        # A stalled request must not hold a worker forever. Normal media
        # uploads are streamed; the timeout applies to each socket operation.
        sock, peer = super().get_request()
        sock.settimeout(SOCKET_IDLE_TIMEOUT_S)
        return sock, peer

    def process_request(self, request, client_address):
        # ThreadingHTTPServer is otherwise unbounded. Reject excess local
        # connections before allocating another request-handler thread.
        if not self._client_slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._client_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._client_slots.release()


class StudioHandler(BaseHTTPRequestHandler):
    server: StudioServer
    protocol_version = "HTTP/1.1"

    def handle_one_request(self) -> None:
        """Close idle/aborted browser connections without a server traceback.

        Browsers may cancel or reset an HTTP/1.1 keep-alive socket while Studio
        is waiting for its next request or writing a response. These are
        transport-level disconnects, not application errors; all other
        exceptions still propagate for diagnosis.
        """
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError):
            self.close_connection = True

    def log_message(self, format: str, *args: object) -> None:
        # Do not print full video paths, transcript text or other private content.
        # `path` is absent when a socket times out before the request line is parsed.
        if getattr(self, "path", "").startswith("/api/"):
            return
        super().log_message(format, *args)

    def _headers(self, code: int, size: int, mime: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; connect-src 'self'; script-src 'self'; "
            "style-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )

    def _send_bytes(self, code: int, data: bytes, mime: str) -> None:
        self._headers(code, len(data), mime)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code: int, value: object) -> None:
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self._send_bytes(code, data, "application/json; charset=utf-8")

    def _failed(self, code: int, message: str) -> None:
        self._json(code, {"error": message})

    def _check_local_host(self) -> bool:
        # Host-based validation prevents a malicious Internet domain from
        # DNS-rebinding into local Studio and reading /api/state or /api/media.
        # Neither Origin nor a custom client header protects GET requests.
        port = self.server.server_port
        supplied = self.headers.get("Host", "")
        if supplied not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            self.close_connection = True
            if self.command == "HEAD":
                # HTTP HEAD responses cannot have a message body.
                self._headers(403, 0, "application/json; charset=utf-8")
                self.end_headers()
            else:
                self._failed(403, "Host non autorizzato.")
            return False
        return True

    def _check_post_security(self) -> None:
        if self.headers.get("X-Pausio-Client") != "studio":
            raise StudioError("Richiesta non autorizzata.")
        origin = self.headers.get("Origin")
        # The allowed Host has already been checked. Match that exact origin;
        # localhost and 127.0.0.1 must not silently become cross-origin.
        valid = "http://" + self.headers["Host"]
        if origin is not None and origin != valid:
            raise StudioError("Origine non autorizzata.")
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip()
        if content_type not in {"application/json", "application/octet-stream"}:
            raise StudioError("Formato della richiesta non supportato.")

    def _content_length(self, maximum: int) -> int:
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError as exc:
            raise StudioError("Content-Length richiesto.") from exc
        if not 0 < size <= maximum:
            raise StudioError("File o richiesta vuota oppure troppo grande.")
        return size

    def _read_json(self) -> dict:
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise StudioError("È richiesto JSON.")
        raw = self.rfile.read(self._content_length(MAX_JSON_BYTES))
        try:
            result = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StudioError("JSON non valido.") from exc
        if not isinstance(result, dict):
            raise StudioError("È richiesto un oggetto JSON.")
        return result

    def do_POST(self) -> None:
        if not self._check_local_host():
            return
        try:
            self._check_post_security()
            path = urlsplit(self.path).path
            if path.startswith("/api/library/"):
                self._library_post(path.removeprefix("/api/library/"))
                return
            if path == "/api/import":
                self._import()
                return
            if path == "/api/audio/import":
                self._import_audio()
                return
            if path == "/api/image/import":
                self._import_image()
                return
            if path == "/api/observation/consent":
                # Consent is a human Studio action: unlike generic Studio
                # writes, this endpoint requires a real same-origin request.
                if self.headers.get("Origin") != "http://" + self.headers["Host"]:
                    raise StudioError("Condivisione consentita solo dalla UI locale.")
                body = self._read_json()
                if set(body) != {"enabled"} or type(body["enabled"]) is not bool:
                    raise StudioError("Parametro consenso non valido.")
                self.server.workspace.set_visual_consent(body["enabled"])
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/observation/audio-consent":
                if self.headers.get("Origin") != "http://" + self.headers["Host"]:
                    raise StudioError("Condivisione consentita solo dalla UI locale.")
                body = self._read_json()
                if set(body) != {"enabled"} or type(body["enabled"]) is not bool:
                    raise StudioError("Parametro consenso non valido.")
                self.server.workspace.set_audio_consent(body["enabled"])
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/plan":
                self.server.workspace.save_plan(self._read_json().get("segments"))
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/command":
                self.server.workspace.command(self._read_json())
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/visual-fx/face-anchor":
                proposal = self.server.workspace.suggest_face_anchor(self._read_json())
                self._json(200, proposal)
                return
            if path == "/api/visual-fx/suggest":
                proposal = self.server.workspace.suggest_visual_fx(self._read_json())
                self._json(200, proposal)
                return
            if path == "/api/editorial/suggest":
                proposal = self.server.workspace.suggest_editorial_plan(self._read_json())
                self._json(200, proposal)
                return
            if path == "/api/editorial/variants":
                proposal = self.server.workspace.suggest_style_variants(self._read_json())
                self._json(200, proposal)
                return
            if path == "/api/editorial/variants/auto":
                proposal = self.server.workspace.suggest_style_variants_auto(self._read_json())
                self._json(200, proposal)
                return
            if path == "/api/variants/create":
                self.server.workspace.fork_style_variants(self._read_json())
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/variants/switch":
                self.server.workspace.switch_style_variant(self._read_json())
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/variants/import":
                self.server.workspace.import_style_variants(self._read_json())
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/captions/generate":
                self.server.workspace.generate_captions(self._read_json())
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/project/import":
                self.server.workspace.import_project(self._read_json())
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/session/clear":
                self.server.workspace.clear_session()
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/approve":
                self.server.workspace.approve_plan()
                self._json(200, self.server.workspace.snapshot())
                return
            if path == "/api/jobs":
                request = self._read_json()
                if set(request) - {"kind", "settings", "asr", "range_start_ms", "range_duration_ms"}:
                    raise StudioError("Parametri job sconosciuti.")
                self.server.workspace.start_job(
                    request.get("kind", ""), settings=request.get("settings"),
                    asr=request.get("asr"),
                    range_start_ms=request.get("range_start_ms"),
                    range_duration_ms=request.get("range_duration_ms")
                )
                self._json(202, self.server.workspace.snapshot())
                return
            self._failed(404, "Endpoint non trovato.")
        except (StudioError, MediaError) as exc:
            self._failed(409 if "in corso" in str(exc) or "Versione" in str(exc) else 400, str(exc))
        except Exception:
            self._failed(500, "Errore interno. Controlla il terminale di Pausio.")

    def _library_post(self, action: str) -> None:
        service = self.server.library_studio
        try:
            if action in ("upload", "composition-upload"):
                if self.headers.get("Content-Type") != "application/octet-stream":
                    raise LibraryError("Upload video non valido.")
                if action == "composition-upload" and self.headers.get("Origin") != "http://" + self.headers["Host"]:
                    raise LibraryError("Importa gli asset direttamente da Studio.")
                size = self._content_length(DEFAULT_MAX_BYTES if action == "upload" else 32 * 1024**2)
                deadline = time.monotonic() + LIBRARY_UPLOAD_DEADLINE_S
                # read1 returns after at most one underlying socket read; a
                # slow streaming client cannot reset the wall-time budget.
                def read_chunk(amount):
                    if time.monotonic() >= deadline:
                        raise LibraryError("Tempo massimo di importazione superato.")
                    return self.rfile.read1(amount)
                from types import SimpleNamespace
                result = service.import_stream(self.headers.get("X-Pausio-Session", ""),
                                               unquote(self.headers.get("X-Filename", "")), SimpleNamespace(read=read_chunk), size,
                                               role=self.headers.get("X-Pausio-Role", "") if action == "composition-upload" else None)
            elif action == "job":
                self._json(202, service.start_job(self._read_json()))
                return
            elif action in ("resume-batch", "cancel-batch", "discard-batch"):
                result = service.batch_action(action, self._read_json())
            elif action in ("grant-session", "revoke-session", "session-tools", "apply-agent-proposal", "discard-agent-proposal", "share-montage-preview"):
                body = self._read_json()
                with service.lock:
                    if action == "session-tools":
                        result = service.access.handle(service, body)
                    elif self.headers.get("Origin") != "http://" + self.headers["Host"]:
                        raise LibraryError("Consenso richiesto direttamente da Studio.")
                    elif action == "grant-session":
                        result = service.access.grant(service, body)
                    elif action == "share-montage-preview":
                        if not service.access.summary().get("edit"):
                            raise LibraryError("Autorizza prima il montaggio.")
                        result = service.access.montage.share(service.access, service, body)
                    elif action in ("apply-agent-proposal", "discard-agent-proposal"):
                        result = service.access.montage.review(service.access, service, body,
                                                               apply=action == "apply-agent-proposal")
                    else:
                        service._keys(body, ())
                        result = service.access.revoke()
                if action == "session-tools":
                    from .sound_quality_service import QualityRequest
                    if isinstance(result, QualityRequest):
                        result = result.run(service, service.access)
            elif action == "share-pack":
                if self.headers.get("Origin") != "http://" + self.headers["Host"]:
                    raise LibraryError("Consenso richiesto direttamente da Studio.")
                result = service.share_pack(self._read_json())
            elif action == "read-pack":
                body = self._read_json()
                with service.lock:
                    result = service.sharing.observe(service.pack, body)
            elif action == "batch-status":
                service._keys(self._read_json(), ())
                result = service.batch_status()
            elif action == "evidence":
                result = service.evidence(self._read_json())
            elif action == "discard-evidence-pack":
                result = service.discard_pack(self._read_json())
            elif action in {"proposal-validate", "proposal-apply"}:
                result = service.proposal(self._read_json(), apply=action == "proposal-apply")
            elif action == "suggest-visual-fx":
                result = service.suggest_visual_fx(self._read_json())
            elif action == "production":
                from pausio import production_service
                result = production_service.for_studio(service, self._read_json())
            elif action == "montage-readiness":
                result = montage_readiness.for_studio(service, self._read_json())
            elif action == "montage-compare":
                result = montage_compare.for_studio(service, self._read_json())
            elif action in ("editorial-plan", "editorial-step"):
                from pausio import editorial
                result = editorial.handle(service, self._read_json(), save=action == "editorial-step")
            elif action == "workflow-state":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.get_state(service, self._read_json())
            elif action == "workflow-brief":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.save_brief(service, self._read_json())
            elif action in {"check-sound-quality", "plan-sound-direction", "get-sound-library", "sync-sound-library", "save-sound-profile",
                            "audition-brand-sound"}:
                from . import sound_profile
                result = sound_profile.handle(service, action.replace("-", "_"), self._read_json())
                if isinstance(result, bytes):
                    self._send_bytes(200, result, "audio/wav")
                    return
            elif action == "sound-monitor":
                from .sound_monitor import monitor
                if self.headers.get("X-Pausio-Client") != "studio":
                    raise LibraryError("Client Studio richiesto.")
                data, mime = monitor(service, self._read_json())
                self._send_bytes(200, data, mime)
                return
            elif action == "workflow-brand":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.apply_brand(service, self._read_json())
            elif action == "workflow-analysis":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.save_analysis(service, self._read_json())
            elif action == "workflow-alternative":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.get_alternative(service, self._read_json())
            elif action == "workflow-select":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.select_alternative(service, self._read_json())
            elif action == "workflow-apply":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.apply_selection(service, self._read_json())
            elif action == "workflow-branch-choices":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.branch_video_choices(service, self._read_json())
            elif action == "workflow-restore":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.restore_analysis(service, self._read_json())
            elif action == "brand-profiles":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.list_brand_profiles(service, self._read_json())
            elif action == "brand-profile-save":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.save_brand_profile(service, self._read_json())
            elif action == "brand-profile-delete":
                from pausio import editorial_workflow_service as wf_service
                result = wf_service.delete_brand_profile(service, self._read_json())
            elif action == "montage-experiment":
                result = montage_experiments.for_studio(service, self._read_json())
            elif action == "montage-experiments":
                result = montage_experiments.list_for_studio(service, self._read_json())
            elif action == "montage-contact-sheet":
                from pausio import montage_contact
                result = montage_contact.for_studio(service, self._read_json())
            elif action in ("command-dry-run", "command-descriptors"):
                from pausio import studio_command_editor as editor
                result = (editor.dry_run if action == "command-dry-run" else editor.descriptors)(service, self._read_json())
            elif action in {"create", "variant", "duplicate-variant", "command", "command-batch", "import-project", "clear-proxies"}:
                result = service.mutate(action, self._read_json())
            else:
                self._failed(404, "Endpoint libreria non trovato.")
                return
            self._json(200, result)
        except (LibraryError, ProjectFormatError, StudioError) as exc:
            self._failed(409 if "in corso" in str(exc) or "Versione" in str(exc) or "busy" in str(exc) else 400, str(exc))
        except (MediaError, OSError, sqlite3.Error, TypeError, ValueError):
            self._failed(400, "Operazione libreria non riuscita; riprova o verifica il file.")

    def _library_get(self, action: str, headers_only: bool = False) -> None:
        # Browser video requests cannot attach a custom header. Same-origin
        # resource policy and Fetch Metadata prevent cross-site embedding/reads.
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none") or self.headers.get("Origin") not in (None, "http://"+self.headers["Host"]):
            if headers_only:
                self._headers(403, 0, "text/plain")
                self.end_headers()
            else:
                self._failed(403, "Origine non autorizzata.")
            return
        try:
            raw = urlsplit(self.path).query
            if len(raw) > 400:
                raise LibraryError("Query non valida.")
            query = parse_qs(raw, strict_parsing=True)
            if any(len(v) != 1 for v in query.values()):
                raise LibraryError("Query non valida.")
            args = {k: v[0] for k, v in query.items()}
            service = self.server.library_studio
            if action == "state" and not headers_only and set(args) in (set(), {"session"}, {"session", "variant"}):
                self._json(200, service.state(**args))
            elif action == "observation" and not headers_only and set(args) == {"session", "asset", "kind", "cache_key"}:
                if self.headers.get("X-Pausio-Client") != "studio":
                    self._failed(403, "Client Studio richiesto.")
                    return
                self._json(200, service.observation(**args))
            elif action == "waveform" and not headers_only and set(args) == {"session", "asset"}:
                if self.headers.get("X-Pausio-Client") != "studio":
                    self._failed(403, "Client Studio richiesto.")
                    return
                self._json(200, service.waveform(args["session"], args["asset"]))
            elif action == "evidence-pack" and not headers_only and set(args) == {"session", "token", "file"}:
                if self.headers.get("X-Pausio-Client") != "studio":
                    self._failed(403, "Client Studio richiesto.")
                    return
                mime, data = service.pack_file(**args)
                self._headers(200, len(data), mime)
                # Filename is an exact allowlisted package member or archive.
                self.send_header("Content-Disposition", f'attachment; filename="{args["file"]}"')
                self.end_headers()
                self.wfile.write(data)
            elif action == "project" and not headers_only and set(args) == {"session", "variant"}:
                data = json.dumps(service.project(**args), ensure_ascii=False, indent=2).encode()
                self._headers(200, len(data), "application/json; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="pausio-multi.pausio.json"')
                self.end_headers()
                self.wfile.write(data)
            elif action == "media" and not headers_only and set(args) == {"session", "variant", "kind", "revision", "token", "ms"} and args["kind"] == "workflow-preview-frame":
                data = service.workflow_preview_frame(
                    args["session"], args["variant"], args["revision"], args["token"], args["ms"]
                )
                self._headers(200, len(data), "image/jpeg")
                self.end_headers()
                self.wfile.write(data)
            elif action == "media" and (set(args) in ({"session", "asset"}, {"session", "asset", "proxy"}, {"session", "variant", "kind", "revision"})
                                        or (set(args) == {"session","variant","kind","revision","token"} and args["kind"] in ("natural","balanced","tight","workflow-preview"))
                                        or (set(args) == {"session", "variant", "kind", "revision", "start_ms", "duration_ms"} and args["kind"] == "range")):
                path = service.media_path(**args)
                self._stream_media(path, path.stat().st_size, headers_only, exported=args.get("kind") == "export")
            else:
                self._failed(404, "Risorsa libreria non trovata.")
        except (LibraryError, ProjectFormatError, OSError, sqlite3.Error, TypeError, ValueError):
            if headers_only:
                self._headers(404, 0, "text/plain")
                self.end_headers()
            else:
                self._failed(400, "Risorsa non disponibile; verifica la sessione o rigenera il proxy.")

    def _import_image(self) -> None:
        if self.headers.get("Content-Type") != "application/octet-stream":
            raise StudioError("Caricamento immagine non valido.")
        size = self._content_length(MAX_IMAGE_BYTES)
        filename = unquote(self.headers.get("X-Filename", ""))
        try:
            revision = int(self.headers.get("X-Pausio-Revision", ""))
            anchor_ms = int(self.headers.get("X-Pausio-Start-Ms", ""))
        except ValueError as exc:
            raise StudioError("Cursore o versione progetto non validi.") from exc
        destination, label = self.server.workspace.begin_image_import(filename, revision)
        completed = False
        digest = hashlib.sha256()
        try:
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as target:
                remaining = size
                while remaining:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise StudioError("Caricamento immagine interrotto.")
                    target.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
                target.flush()
                os.fsync(target.fileno())
            probe_image(destination)
            self.server.workspace.finish_image_import(
                destination, label, digest.hexdigest(), revision, anchor_ms
            )
            completed = True
            self._json(200, self.server.workspace.snapshot())
        finally:
            if not completed:
                self.server.workspace.abort_import(destination)

    def _import_audio(self) -> None:
        if self.headers.get("Content-Type") != "application/octet-stream":
            raise StudioError("Caricamento audio non valido.")
        size = self._content_length(MAX_AUDIO_BYTES)
        filename = unquote(self.headers.get("X-Filename", ""))
        try:
            revision = int(self.headers.get("X-Pausio-Revision", ""))
            anchor_ms = int(self.headers.get("X-Pausio-Start-Ms", "0"))
        except ValueError as exc:
            raise StudioError("Posizione o versione del progetto non valida.") from exc
        destination, label = self.server.workspace.begin_audio_import(filename, revision)
        completed = False
        digest = hashlib.sha256()
        try:
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as target:
                remaining = size
                while remaining:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise StudioError("Caricamento audio interrotto.")
                    target.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
                target.flush()
                os.fsync(target.fileno())
            duration_ms = probe_audio(destination)
            self.server.workspace.finish_audio_import(
                destination, label, duration_ms, digest.hexdigest(), revision, anchor_ms
            )
            completed = True
            self._json(200, self.server.workspace.snapshot())
        finally:
            if not completed:
                self.server.workspace.abort_import(destination)

    def _import(self) -> None:
        if self.headers.get("Content-Type") != "application/octet-stream":
            raise StudioError("Caricamento video non valido.")
        size = self._content_length(MAX_UPLOAD_BYTES)
        filename = unquote(self.headers.get("X-Filename", ""))
        destination, label = self.server.workspace.begin_import(filename)
        metadata: MediaInfo | None = None
        digest = hashlib.sha256()
        completed = False
        try:
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as target:
                remaining = size
                while remaining:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise StudioError("Caricamento interrotto. Riprova.")
                    target.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
                target.flush()
                os.fsync(target.fileno())
            metadata = probe(destination)
            self.server.workspace.finish_import(destination, label, metadata, digest.hexdigest())
            completed = True
            self._json(200, self.server.workspace.snapshot())
        finally:
            if not completed:
                self.server.workspace.abort_import(destination)

    def do_GET(self) -> None:
        if not self._check_local_host():
            return
        path = urlsplit(self.path).path
        if path in ASSETS:
            file_name, mime = ASSETS[path]
            try:
                self._send_bytes(200, (STATIC_DIR / file_name).read_bytes(), mime)
            except OSError:
                self._failed(500, "Asset UI non disponibile.")
            return
        if path in ("/workflow", "/workflow/") or path.startswith("/workflow/assets/"):
            workflow_dir = (STATIC_DIR / "workflow").resolve()
            if path in ("/workflow", "/workflow/"):
                target = workflow_dir / "index.html"
                mime = "text/html; charset=utf-8"
            else:
                asset_name = path.removeprefix("/workflow/assets/")
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", asset_name):
                    self._failed(404, "Asset workflow non trovato.")
                    return
                ext = Path(asset_name).suffix.lower()
                mimes = {
                    ".js": "text/javascript; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".svg": "image/svg+xml",
                    ".png": "image/png",
                    ".json": "application/json; charset=utf-8",
                }
                mime = mimes.get(ext, "")
                if not mime:
                    self._failed(404, "Tipo asset non consentito.")
                    return
                target = (workflow_dir / "assets" / asset_name).resolve()
                if not str(target).startswith(str(workflow_dir / "assets") + os.sep):
                    self._failed(403, "Percorso asset non consentito.")
                    return
            if target.is_symlink() or not target.is_file():
                self._failed(404, "Workflow non compilato. Esegui la build di studio_web.")
                return
            try:
                self._send_bytes(200, target.read_bytes(), mime)
            except OSError:
                self._failed(500, "Asset workflow non disponibile.")
            return
        if path.startswith("/api/library/"):
            self._library_get(path.removeprefix("/api/library/"))
            return
        if path == "/api/state":
            self._json(200, self.server.workspace.snapshot())
            return
        if path == "/api/observation/audio":
            if self.headers.get("X-Pausio-Client") != "studio":
                self._failed(403, "Endpoint audio non autorizzato.")
                return
            try:
                raw=parse_qs(urlsplit(self.path).query,strict_parsing=True)
                if (set(raw)!={"scope","start_ms","duration_ms","revision","media_id"}
                    or any(len(v)!=1 for v in raw.values())
                    or len(urlsplit(self.path).query)>240):
                    raise ValueError("Invalid audio query")
                data=self.server.workspace.observe_audio(
                    scope=raw["scope"][0],start_ms=int(raw["start_ms"][0]),
                    duration_ms=int(raw["duration_ms"][0]),
                    revision=int(raw["revision"][0]),media_id=raw["media_id"][0])
                self._send_bytes(200,data,"audio/wav")
            except VisualConsentRequired as exc:
                self._failed(403,str(exc))
            except (ValueError,ObservationError,MediaError) as exc:
                self._failed(409,str(exc)[:200] if isinstance(exc,StudioError)
                             else "Audio non disponibile.")
            return
        if path == "/api/observation/frame":
            if self.headers.get("X-Pausio-Client") != "studio":
                self._failed(403, "Endpoint di osservazione non autorizzato.")
                return
            try:
                raw = parse_qs(urlsplit(self.path).query, strict_parsing=True)
                if (set(raw) != {"scope", "at_ms", "revision", "media_id"} or
                    any(len(v) != 1 for v in raw.values()) or
                    len(urlsplit(self.path).query) > 210):
                    raise ValueError("Invalid query")
                frame = self.server.workspace.observe_frame(
                    scope=raw["scope"][0],
                    at_ms=int(raw["at_ms"][0]),
                    revision=int(raw["revision"][0]),
                    media_id=raw["media_id"][0])
                self._send_bytes(200, frame, "image/jpeg")
            except VisualConsentRequired as exc:
                self._failed(403, str(exc))
            except (ValueError, ObservationError, MediaError) as exc:
                # Do not expose private filenames or FFmpeg stderr.
                self._failed(409, str(exc)[:200] if isinstance(exc, StudioError)
                             else "Frame non disponibile.")
            return
        if path == "/api/waveform":
            try:
                self._json(200, self.server.workspace.get_waveform())
            except StudioError as exc:
                self._failed(409, str(exc))
            return
        if path == "/api/variants/export":
            try:
                content = json.dumps(
                    self.server.workspace.export_style_variants(),
                    ensure_ascii=False, indent=2
                ).encode("utf-8")
            except StudioError as exc:
                self._failed(400, str(exc))
                return
            self._headers(200, len(content), "application/json; charset=utf-8")
            self.send_header(
                "Content-Disposition", 'attachment; filename="pausio-three-variants.json"'
            )
            self.end_headers()
            self.wfile.write(content)
            return
        if path == "/api/project/export":
            try:
                content = json.dumps(
                    self.server.workspace.export_project(), ensure_ascii=False, indent=2
                ).encode("utf-8")
            except StudioError as exc:
                self._failed(400, str(exc))
                return
            self._headers(200, len(content), "application/json; charset=utf-8")
            self.send_header(
                "Content-Disposition", 'attachment; filename="pausio-project.pausio.json"'
            )
            self.end_headers()
            self.wfile.write(content)
            return
        if path.startswith("/api/audio/waveform/"):
            try:
                self._json(200, self.server.workspace.get_audio_waveform(
                    path.removeprefix("/api/audio/waveform/")))
            except (StudioError, MediaError) as exc:
                self._failed(400, str(exc))
            return
        if path.startswith("/api/audio/"):
            self._media(False, False, audio_sha=path.removeprefix("/api/audio/"))
            return
        if path == "/api/media":
            self._media(False, False)
            return
        if path == "/api/export":
            self._media(True, False)
            return
        if path == "/api/preview/range":
            self._media(False, False, preview_range=True)
            return
        if path == "/api/preview":
            self._media(False, False, preview=True)
            return
        self._failed(404, "Risorsa non trovata.")

    def do_HEAD(self) -> None:
        if not self._check_local_host():
            return
        path = urlsplit(self.path).path
        if path in ("/favicon.ico", "/favicon.svg", "/apple-touch-icon.png"):
            file_name, mime = ASSETS[path]
            try:
                size = (STATIC_DIR / file_name).stat().st_size
            except OSError:
                self._failed(500, "Asset UI non disponibile.")
                return
            self._headers(200, size, mime)
            self.end_headers()
            return
        if path == "/api/library/media":
            self._library_get("media", headers_only=True)
        elif path.startswith("/api/audio/"):
            self._media(False, True, audio_sha=path.removeprefix("/api/audio/"))
        elif path in {"/api/media", "/api/export", "/api/preview", "/api/preview/range"}:
            self._media(path == "/api/export", True,
                        preview=path == "/api/preview",
                        preview_range=path == "/api/preview/range")
        else:
            self._failed(404, "Risorsa non trovata.")

    def _media(
        self, exported: bool, headers_only: bool, *,
        preview: bool = False, preview_range: bool = False,
        audio_sha: str | None = None
    ) -> None:
        audio_mime = None
        with self.server.workspace.lock:
            if audio_sha is not None:
                clip = next(
                    (c for c in (self.server.workspace.tape.view.audio_clips
                     if self.server.workspace.tape else ())
                     if c["asset_sha256"] == audio_sha), None
                )
                if clip is None:
                    self._failed(404, "Audio non disponibile.")
                    return
                path = self.server.workspace._audio_path(audio_sha)
                audio_mime = {
                    ".mp3": "audio/mpeg", ".wav": "audio/wav",
                    ".m4a": "audio/mp4", ".aac": "audio/aac",
                    ".flac": "audio/flac", ".ogg": "audio/ogg",
                }.get(Path(clip["filename"]).suffix.lower(), "application/octet-stream")
            else:
                path = (
                    self.server.workspace.directory / "preview-range.mp4" if preview_range
                    else self.server.workspace.directory / "preview.mp4" if preview
                    else self.server.workspace.directory / "export.mp4" if exported
                    else self.server.workspace.source
                )
            if audio_sha is None and ((exported and not self.server.workspace.export_ready) or (
                preview and not self.server.workspace.preview_ready
            ) or (preview_range and not self.server.workspace.preview_range_ready)):
                path = None
            if path is None or path.is_symlink() or not path.is_file():
                self._failed(404, "Video non disponibile.")
                return
            total = path.stat().st_size
        self._stream_media(path, total, headers_only, exported=exported, audio_mime=audio_mime,
                           preview=preview, preview_range=preview_range)

    def _stream_media(self, path: Path, total: int, headers_only: bool, *, exported=False,
                      audio_mime=None, preview=False, preview_range=False) -> None:
        if total <= 0:
            self._failed(404, "Video vuoto.")
            return
        begin, end = 0, total - 1
        requested = self.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested.strip())
            if not match or not any(match.groups()):
                self._range_error(total)
                return
            raw_start, raw_end = match.groups()
            if raw_start:
                begin = int(raw_start)
                end = int(raw_end) if raw_end else total - 1
            else:
                length = int(raw_end)
                if length <= 0:
                    self._range_error(total)
                    return
                begin = max(0, total - length)
            if begin >= total or end < begin:
                self._range_error(total)
                return
            end = min(end, total - 1)
        size = end - begin + 1
        mime = audio_mime or ("video/mp4" if preview or preview_range or exported or path.suffix.lower() in {".mp4", ".m4v", ".mov"} else "video/webm")
        self._headers(206 if requested else 200, size, mime)
        self.send_header("Accept-Ranges", "bytes")
        if requested:
            self.send_header("Content-Range", f"bytes {begin}-{end}/{total}")
        if exported:
            self.send_header("Content-Disposition", 'attachment; filename="pausio-final.mp4"')
        self.end_headers()
        if not headers_only:
            try:
                with path.open("rb") as source:
                    source.seek(begin)
                    remaining = size
                    while remaining:
                        chunk = source.read(min(1024 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _range_error(self, total: int) -> None:
        self._headers(416, 0, "text/plain")
        self.send_header("Content-Range", f"bytes */{total}")
        self.end_headers()


def create_server(*, port: int = 8765, workspace: StudioWorkspace | None = None,
                  library_directory: Path | None = None) -> StudioServer:
    """Bind directly to the first free loopback TCP port at or above `port`.

    Bind itself is the availability check: a separate probe followed by bind
    would have a race. Port 0 deliberately retains its ephemeral-port meaning
    for tests. Only EADDRINUSE permits retry; permission and other socket errors
    must be surfaced rather than hidden.
    """
    if not 0 <= port <= 65535:
        raise ValueError("port must be 0..65535")
    active_workspace = workspace if workspace is not None else StudioWorkspace()
    candidates = (0,) if port == 0 else range(port, 65536)
    for candidate in candidates:
        try:
            if library_directory is None:
                return StudioServer(("127.0.0.1", candidate), active_workspace)
            return StudioServer(("127.0.0.1", candidate), active_workspace, library_directory=library_directory)
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
    raise OSError(
        errno.EADDRINUSE, f"Nessuna porta disponibile tra {port} e 65535."
    )


def _serve_until_stop(server: StudioServer, stop_requested) -> None:
    # Signals must not raise asynchronously inside Thread.start(): the request
    # worker may already own the semaphore slot, causing a double release.
    # A bounded accept loop lets the current dispatch finish before stopping.
    server.timeout = 0.2
    while not stop_requested():
        server.handle_request()


def run_studio(
    *, port: int = 8765, open_browser: bool = True, data_dir: Path | None = None,
    workspace: StudioWorkspace | None = None, library_directory: Path | None = None,
    dev: bool = False,
) -> None:
    if workspace is not None and data_dir is not None:
        raise ValueError("Provide either an existing workspace or a data directory.")
    vite_cmd: list[str] | None = None
    studio_web_dir: Path | None = None
    if dev:
        npm = shutil.which("npm")
        studio_web_dir = Path(__file__).resolve().parents[2] / "studio_web"
        if not npm or not (studio_web_dir / "node_modules").is_dir():
            raise RuntimeError(
                "Modalità --dev richiede npm e studio_web/node_modules (esegui `cd studio_web && npm install`)."
            )
        vite_cmd = [npm, "run", "dev"]
    workspace = workspace if workspace is not None else StudioWorkspace(data_dir=data_dir or default_studio_directory())
    try:
        server = create_server(port=port, workspace=workspace, library_directory=library_directory)
    except BaseException:
        workspace.close()
        raise
    url = f"http://127.0.0.1:{server.server_port}"
    dev_url = "http://127.0.0.1:5173/workflow/"
    if port != 0 and server.server_port != port:
        print(
            f"Porta {port} già occupata: avvio sulla prima porta libera "
            f"({server.server_port})."
        )
    print(
        f"Pausio Studio • {url}\n"
        + (f"Workflow dev (HMR) • {dev_url}\n" if dev else "")
        + f"Sessione salvata localmente in: {workspace.directory}\n"
        "Per eliminare i media locali usa «Elimina dati locali»."
    )
    from pausio.service_discovery import publish

    descriptor = None
    stopping = False
    previous_handlers = {}
    vite_proc = None

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    try:
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[sig] = signal.signal(sig, request_stop)
        descriptor = publish(workspace.directory, server.server_port)
        if vite_cmd is not None and studio_web_dir is not None:
            import subprocess
            vite_env = {**os.environ, "PAUSIO_STUDIO_PORT": str(server.server_port)}
            vite_proc = subprocess.Popen(vite_cmd, cwd=studio_web_dir, env=vite_env)
        if open_browser and not stopping:
            webbrowser.open(dev_url if dev else url)
        if previous_handlers:
            _serve_until_stop(server, lambda: stopping)
        else:
            # Embedded use in a non-main thread cannot install signal handlers.
            server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        if vite_proc is not None and vite_proc.poll() is None:
            vite_proc.terminate()
            try:
                vite_proc.wait(timeout=3)
            except Exception:
                vite_proc.kill()
        try:
            try:
                if descriptor is not None:
                    descriptor.unlink(missing_ok=True)
            finally:
                try:
                    server.server_close()
                finally:
                    server.workspace.close()
        finally:
            for sig, handler in previous_handlers.items():
                signal.signal(sig, handler)

