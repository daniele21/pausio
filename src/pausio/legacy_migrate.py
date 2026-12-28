"""One-shot converter of v10 single-source Studio workspaces into v11 projects.

Owned by track M; run only by ``pausio migrate-legacy`` (never automatically).
A v10 workspace (``studio_persistence``: ``active-session.json`` + the private
``media-<sha256>`` copy, the PIP images ``pip-*`` and audio effects ``fx-*``)
becomes a new library project with:

* one take: the v10 video copied through the library importer, whose SHA-256
  must equal the one bound in the v10 project (the source file is only read);
* a migrated, kept v3 path (``origin="migrated"``): story «Girato completo»
  (the whole take) → cut «Tagli v10» (the KEEP segments) → look (captions,
  graphics, motion, transitions, scenes, PIP images) → sound (audio effects
  and mixer). Images and audio effects go through the validated composition
  importer and are hash-checked.

Every converted v10 effect is validated on the one v11 reducer; an effect
without a v11 equivalent, or that the v11 reducer rejects, is listed in the
report and left out (never approximated). The v10 workspace is opened with
its own lock (so it cannot run while that Studio is open) and parsed
read-only: checkpoints and media are never repaired, rewritten or deleted
(only the standard ``.session.lock`` file is used). A marker keyed on the
v10 project makes a second run a no-op.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import stat
import unicodedata
from pathlib import Path
from typing import Any

from . import composition_assets
from . import production_migrate as pmig
from . import production_tree_store as store
from .media_library import LibraryError, _label
from .production_contract import LIMITS, ProductionError
from .project_commands import ProjectFormatError, ProjectTape, default_audio_mix
from .studio_persistence import (BACKUP_FILE, STATE_FILE, RecoveryError, StudioSessionStore,
                                 default_studio_directory)

MARKER_TABLE = "legacy_migrations_v10"
TOOL_VERSION = 1
VIDEO_SUFFIXES = (".mp4", ".mov", ".m4v", ".mkv", ".webm")
DIRECTION = {"id": "editor-v10", "label": "Grafica dall'editor v10"}
MAX_DISCOVERED = 64


class _DryRun(Exception):
    pass


def discover(lib: Any, extra: list[Path] | None = None) -> list[Path]:
    """v10 workspaces to convert: explicit folders, else the default Studio
    autosave folder and the per-take workspaces of ``library open``."""
    if extra:
        return [Path(p).expanduser() for p in extra]
    found: list[Path] = []
    default = default_studio_directory()
    if _is_workspace(default):
        found.append(default)
    root = lib.workspaces
    if root.is_dir() and not root.is_symlink():
        for state in sorted(root.glob(f"*/*/*/{STATE_FILE}"))[:MAX_DISCOVERED]:
            if _is_workspace(state.parent):
                found.append(state.parent)
    return found


def _is_workspace(directory: Path) -> bool:
    try:
        if directory.is_symlink() or not directory.is_dir():
            return False
        return any((directory / name).is_file() and not (directory / name).is_symlink()
                   for name in (STATE_FILE, BACKUP_FILE))
    except OSError:
        return False


def _slug(text: str) -> str:
    raw = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", raw).strip("-")[:40].strip("-")


def _read(directory: Path) -> tuple[Path, ProjectTape, dict | None, StudioSessionStore]:
    """Parse the v10 checkpoint read-only (active, else previous) under the workspace lock."""
    store_ = StudioSessionStore(directory)
    try:
        errors = []
        for candidate in (store_.active, store_.previous):
            if not candidate.exists() and not candidate.is_symlink():
                continue
            try:
                # _parse verifies the media SHA-256 and never repairs files.
                video, tape, transcript = store_._parse(candidate)   # noqa: SLF001 - read-only legacy parser
                return video, tape, transcript, store_
            except RecoveryError as exc:
                errors.append(f"{candidate.name}: {exc}")
        raise RecoveryError("Nessun salvataggio v10 leggibile. " + "; ".join(errors))
    except BaseException:
        store_.close()
        raise


def _ensure_marker(db: Any) -> None:
    db.execute(f"""CREATE TABLE IF NOT EXISTS {MARKER_TABLE} (
        source_key TEXT PRIMARY KEY,
        session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        tool_version INTEGER NOT NULL,
        migrated_at INTEGER NOT NULL,
        report_json TEXT NOT NULL
    )""")


def _marker(db: Any, key: str) -> dict | None:
    if not pmig._table_exists(db, MARKER_TABLE):
        return None
    row = db.execute(f"SELECT session, migrated_at FROM {MARKER_TABLE} WHERE source_key=?", (key,)).fetchone()
    return {"session": row[0], "migrated_at": int(row[1])} if row else None


def _source_key(tape: ProjectTape) -> str:
    return hashlib.sha256(json.dumps(tape.as_dict(), sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- analysis

def plan(view: Any, tape: ProjectTape, transcript: dict | None) -> dict:
    """What converts and what does not (pure: no files, no library)."""
    segments = list(view.segments)
    unsupported: list[str] = []
    notes: list[str] = []
    if not segments:
        unsupported.append("Nessun segmento KEEP: il montaggio v10 non è stato preparato (solo il girato completo).")
    elif len(segments) > LIMITS["clips_per_node"]:
        unsupported.append(f"{len(segments)} segmenti KEEP: il v3 ammette al massimo {LIMITS['clips_per_node']} "
                           "clip per taglio, quindi tagli, grafica e suoni v10 non sono migrabili.")
    if view.analysis_settings is not None:
        notes.append("Parametri di analisi pause v10 conservati solo come descrizione del taglio.")
    if view.suggested is not None:
        notes.append("Proposta automatica originale v10 («ripristina suggerimento») non migrata.")
    if view.approved:
        notes.append("Era confermato nel v10: nel v3 la conferma va ridata in Esporta.")
    if transcript is not None:
        notes.append("Trascrizione v10 non importata: preparala di nuovo in Girato (i sottotitoli sono migrati).")
    if any(view.graphic_overlays) or any(view.scene_templates):
        notes.append("Il v10 non aveva profili di stile: grafiche e scene usano «Clean Tech» nel v3. "
                     "Controlla l'anteprima.")
    return {"segments": len(segments), "captions": len(view.captions), "graphics": len(view.graphic_overlays),
            "video_fx": len(view.video_fx), "transitions": len(view.video_transitions),
            "scenes": len(view.scene_templates), "images": len(view.image_overlays),
            "audio": len(view.audio_clips), "unsupported": unsupported, "notes": notes,
            "media": {"filename": tape.media["filename"], "sha256": tape.media["sha256"],
                      "duration_ms": tape.media["duration_ms"], "has_audio": tape.media["has_audio"]}}


# ----------------------------------------------------------------- imports

def _open_regular(path: Path):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    handle = os.fdopen(os.open(path, flags), "rb")
    info = os.fstat(handle.fileno())
    if not stat.S_ISREG(info.st_mode):
        handle.close()
        raise LibraryError("File v10 non regolare.")
    return handle, info


def _video_label(filename: str, suffix: str) -> str:
    stem = Path(filename).stem.strip() or "video-v10"
    label = "".join(ch for ch in stem if ord(ch) >= 32 and ch not in "/\\")[:150] + suffix
    return _label(label)


def _import_take(lib: Any, session: str, video: Path, media: dict) -> dict:
    handle, info = _open_regular(video)
    with handle:
        before = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)

        def unchanged() -> None:
            now = os.fstat(handle.fileno())
            if handle.read(1) or (now.st_dev, now.st_ino, now.st_size, now.st_mtime_ns) != before:
                raise LibraryError("Il video v10 è cambiato durante l'importazione.")
        result = lib.import_stream(session, _video_label(media["filename"], video.suffix.lower()), handle,
                                   info.st_size, after_read=unchanged)
    if result["asset_id"] != media["sha256"]:
        raise LibraryError("SHA-256 del video importato diverso da quello del progetto v10.")
    return result


def _import_asset(lib: Any, session: str, path: Path, label: str, role: str, digest: str) -> dict:
    handle, info = _open_regular(path)
    with handle:
        row = composition_assets.ingest(lib, session, label, handle, info.st_size, role, provenance="user_supplied")
    if row["sha256"] != digest:
        raise LibraryError("SHA-256 dell'asset diverso da quello del progetto v10.")
    return row


# --------------------------------------------------------------- conversion

def _remap(row: dict, ids: dict[str, str], *keys: str) -> dict:
    out = copy.deepcopy(dict(row))
    for key in keys:
        out[key] = ids[out[key]]
    return out


def _look_candidates(view: Any, sha: str, ids: dict[str, str], images: dict[str, dict]) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    if view.captions:
        out.append(("sottotitoli", {"type": "caption.sources.set", "payload": {
            "sources": [{"sha256": sha, "cues": [copy.deepcopy(dict(c)) for c in view.captions]}],
            "style": view.caption_style}}))
        if view.caption_config is not None:
            out.append(("stile sottotitoli", {"type": "caption.configure",
                                              "payload": {"config": copy.deepcopy(view.caption_config)}}))
    out += [(f"grafica «{str(g.get('text', ''))[:40]}»",
             {"type": "graphic.overlay.add", "payload": {"graphic": _remap(g, ids, "segment_id")}})
            for g in view.graphic_overlays]
    out += [(f"effetto video {fx['kind']}",
             {"type": "video.transform.add", "payload": {"effect": _remap(fx, ids, "segment_id")}})
            for fx in view.video_fx]
    out += [("transizione", {"type": "video.transition.add",
                             "payload": {"transition": _remap(t, ids, "left_segment_id", "right_segment_id")}})
            for t in view.video_transitions]
    out += [(f"scena {s['template']}", {"type": "scene.template.add", "payload": {"scene": copy.deepcopy(dict(s))}})
            for s in view.scene_templates]
    for image in view.image_overlays:
        row = images.get(image["asset_sha256"])
        if row is None:
            out.append((f"immagine «{image['filename']}»", None))
            continue
        out.append((f"immagine «{image['filename']}»", {"type": "image.overlay.add", "payload": {
            "image": {**copy.deepcopy(dict(image)), "filename": row["filename"]}}}))
    return out


def _sound_candidates(view: Any, audio: dict[str, dict]) -> list[tuple[str, dict | None]]:
    out: list[tuple[str, dict | None]] = []
    if view.audio_mix and view.audio_mix != default_audio_mix():
        out.append(("mixer", {"type": "audio.mixer.configure", "payload": copy.deepcopy(dict(view.audio_mix))}))
    for clip in view.audio_clips:
        row = audio.get(clip["asset_sha256"])
        name = f"effetto audio «{clip['filename']}»"
        if row is None:
            out.append((name, None))
            continue
        out.append((name, {"type": "audio.add", "payload": {"clip": {**copy.deepcopy(dict(clip)),
                                                                      "filename": row["filename"]}}}))
    return out


def _accepted(ctx: Any, stage: str, path: list[dict], base: dict, candidates: list, report: dict,
              field: str) -> list[dict]:
    """Keep each candidate command only if the stage still validates and composes with it."""
    kept: list[dict] = []
    for label, command in candidates:
        if command is None:
            report["unsupported"].append(f"{label}: file non trovato o modificato nella cartella v10.")
            continue
        if len(kept) >= LIMITS["commands_per_node"]:
            report["unsupported"].append(f"{label}: oltre il limite di {LIMITS['commands_per_node']} comandi.")
            continue
        node, errors = ctx.build(stage, {**base, field: kept + [command]}, path, status="kept")
        if node is None:
            report["unsupported"].append(f"{label}: {pmig._errors_text(errors)}")
            continue
        kept.append(command)
    return kept


def _unique_session(lib: Any, base: str) -> str:
    taken = {row["id"] for row in lib.list_sessions()}
    for candidate in [base] + [f"{base}-{n}" for n in range(2, 100)]:
        if candidate not in taken:
            return candidate
    raise LibraryError("Impossibile scegliere un nome di progetto libero.")


def migrate_workspace(lib: Any, directory: Path, *, dry_run: bool = False, studio: Any = None) -> dict:
    """Convert one v10 workspace; returns its report (never raises for a bad workspace)."""
    report: dict[str, Any] = {"workspace": str(directory), "status": "pending", "dry_run": dry_run,
                              "session": None, "project_title": None, "plan": None,
                              "unsupported": [], "notes": [], "created": {}, "leaf_node_id": None}
    directory = Path(directory).expanduser()
    if not _is_workspace(directory):
        report.update(status="failed", error="Cartella senza un progetto v10 (active-session.json).")
        return report
    try:
        video, tape, transcript, ws_store = _read(directory)
    except RecoveryError as exc:
        message = str(exc)
        if "già aperto" in message:
            message = "Workspace in uso da Pausio Studio: chiudilo e riprova."
        report.update(status="failed", error=message[:400])
        return report
    try:
        if tape.is_multi_source:
            report.update(status="failed", error="Il progetto non è un v10 a sorgente singola.")
            return report
        view = tape.view
        report["plan"] = plan(view, tape, transcript)
        report["unsupported"] = list(report["plan"]["unsupported"])
        report["notes"] = list(report["plan"]["notes"])
        key = _source_key(tape)
        marker = _marker(lib.db, key)
        if marker is not None:
            report.update(status="already_migrated", session=marker["session"])
            return report
        stem = Path(tape.media["filename"]).stem
        title = pmig._line(f"{stem} (v10)", 120, "Progetto v10")
        session = _unique_session(lib, f"v10-{_slug(stem) or 'progetto'}")
        report.update(session=session, project_title=title)
        if dry_run:
            report["status"] = "dry_run"
            return report
        lib.create_session(session, title)
        take = _import_take(lib, session, video, tape.media)
        meta = next(t for t in lib.list_media(session) if t["asset_id"] == take["asset_id"])["metadata"]
        if (meta["duration_ms"], meta["has_audio"]) != (tape.media["duration_ms"], tape.media["has_audio"]):
            report["notes"].append(f"Durata/audio misurati dalla libreria ({meta['duration_ms']} ms) diversi dal "
                                   f"progetto v10 ({tape.media['duration_ms']} ms): i tagli usano quelli misurati.")
        images: dict[str, dict] = {}
        for image in view.image_overlays:
            suffix = Path(image["filename"]).suffix.lower()
            path = directory / f"pip-{image['asset_sha256']}{suffix}"
            try:
                images[image["asset_sha256"]] = _import_asset(lib, session, path, image["filename"], "image",
                                                               image["asset_sha256"])
            except (LibraryError, OSError, ValueError) as exc:
                report["unsupported"].append(f"immagine «{image['filename']}»: {str(exc)[:160]}")
        audio: dict[str, dict] = {}
        for clip in view.audio_clips:
            path = directory / f"fx-{clip['asset_sha256']}"
            try:
                audio[clip["asset_sha256"]] = _import_asset(lib, session, path, clip["filename"], "sfx",
                                                            clip["asset_sha256"])
            except (LibraryError, OSError, ValueError) as exc:
                report["unsupported"].append(f"effetto audio «{clip['filename']}»: {str(exc)[:160]}")
        _write_tree(lib, session, view, take, report, studio, key, images=images, audio=audio)
        report["status"] = "migrated"
        return report
    except (LibraryError, ProductionError, ProjectFormatError, OSError, ValueError) as exc:
        report.update(status="failed", error=str(exc)[:400])
        return report
    finally:
        ws_store.close()


def _write_tree(lib: Any, session: str, view: Any, take: dict, report: dict, studio: Any, key: str, *,
                images: dict[str, dict], audio: dict[str, dict]) -> None:
    sub = pmig._Report(session, False)
    sha = take["asset_id"]
    meta = next(t for t in lib.list_media(session) if t["asset_id"] == sha)["metadata"]
    with lib._write():
        store.ensure_tables(lib.db)
        _ensure_marker(lib.db)
        ctx = pmig._Session(lib, session, sub, studio)
        ctx.seq = store.bump(lib.db, session, now=ctx.now)
        ctx.brief_fp = None
        base = {"summary": "Importato dall'editor v10.", "tradeoffs": "",
                "rationale": "Conversione del progetto v10: stesso girato, stessi tagli ed effetti equivalenti."}
        stem = Path(take["label"]).stem
        story, errors = ctx.build("story", {**base, "title": "Girato completo", "clips": [
            {"asset_id": sha, "start_ms": 0, "end_ms": int(meta["duration_ms"]), "reason": "Girato completo v10"}]},
            [], status="kept")
        if story is None:
            raise LibraryError("Storia non valida: " + pmig._errors_text(errors))
        ctx.store_node(story, source={"source": "v10", "variant": stem[:60]})
        path = [ctx.load(story["node_id"])]
        segments = list(view.segments)
        cut = None
        if segments and len(segments) <= LIMITS["clips_per_node"]:
            raw = {**base, "title": "Tagli v10", "clips": [
                {"asset_id": sha, "start_ms": s["start_ms"], "end_ms": s["end_ms"], "reason": "Segmento KEEP v10"}
                for s in segments]}
            if view.analysis_settings is not None:
                raw["engine"] = {"vad": "ffmpeg-silencedetect"}
                if isinstance(view.analysis_settings.get("padding_ms"), int) \
                        and 0 <= view.analysis_settings["padding_ms"] <= 5000:
                    raw["engine"]["padding_ms"] = view.analysis_settings["padding_ms"]
            cut, errors = ctx.build("cut", raw, path, status="kept")
            if cut is None:
                report["unsupported"].append("tagli v10: " + pmig._errors_text(errors))
        if cut is not None:
            ctx.store_node(cut, source={"source": "v10", "variant": stem[:60]})
            path.append(ctx.load(cut["node_id"]))
            composed = ctx.compose(path)
            ids = {s["id"]: c["clip_id"] for s, c in zip(segments, composed.clips)}
            look_base = {**base, "title": "Grafica v10", "direction": dict(DIRECTION),
                         "style_profile": pmig.FALLBACK_STYLE}
            commands = _accepted(ctx, "look", path, look_base, _look_candidates(view, sha, ids, images),
                                 report, "commands")
            look, errors = ctx.build("look", {**look_base, "commands": commands}, path, status="kept")
            if look is None:
                raise LibraryError("Grafica non valida: " + pmig._errors_text(errors))
            ctx.store_node(look, source={"source": "v10", "variant": stem[:60]})
            path.append(ctx.load(look["node_id"]))
            sound_base = {**base, "title": "Suoni v10"}
            sounds = _accepted(ctx, "sound", path, {**sound_base, "settings": {"music": None, "intensity": "balanced"}},
                               _sound_candidates(view, audio), report, "commands")
            settings = {"music": None, "intensity": "balanced" if sounds else "off"}
            if not sounds:
                sound_base["title"] = "Senza suoni aggiunti"
            sound, errors = ctx.build("sound", {**sound_base, "settings": settings, "commands": sounds}, path,
                                      status="kept")
            if sound is None:
                raise LibraryError("Suono non valido: " + pmig._errors_text(errors))
            ctx.store_node(sound, source={"source": "v10", "variant": stem[:60]})
            report["leaf_node_id"] = sound["node_id"]
        report["created"] = dict(sub.data["created"])
        store.append_event(lib.db, session, ctx.seq, "migrate", "studio",
                           data={"tool": "legacy-v10", "created": report["created"]}, now=ctx.now)
        lib.db.execute(f"INSERT INTO {MARKER_TABLE}(source_key, session, tool_version, migrated_at, report_json) "
                       "VALUES(?, ?, ?, ?, ?)",
                       (key, session, TOOL_VERSION, ctx.now,
                        store.encode({"created": report["created"], "unsupported": report["unsupported"][:50]},
                                     64 * 1024, "Il resoconto")))


def migrate_legacy(lib: Any, directories: list[Path] | None = None, *, dry_run: bool = False,
                   studio: Any = None) -> dict:
    """Convert every given (or discovered) v10 workspace."""
    items = [migrate_workspace(lib, d, dry_run=dry_run, studio=studio) for d in discover(lib, directories)]
    statuses: dict[str, int] = {}
    for item in items:
        statuses[item["status"]] = statuses.get(item["status"], 0) + 1
    return {"dry_run": dry_run, "workspaces": items, "statuses": statuses}


_STATUS_IT = {"migrated": "convertito", "already_migrated": "già convertito (nessuna modifica)",
              "dry_run": "prova (nessuna modifica)", "failed": "non convertito"}


def format_report(report: dict) -> str:
    lines: list[str] = []
    if not report["workspaces"]:
        lines.append("Nessun progetto v10 trovato. Indica la cartella con --workspace.")
    for item in report["workspaces"]:
        lines.append(f"Progetto v10 in {item['workspace']}: {_STATUS_IT.get(item['status'], item['status'])}")
        if item.get("error"):
            lines.append(f"  Errore: {item['error']}")
        if item.get("session"):
            verb = "Sarà creato" if item["status"] == "dry_run" else "Progetto"
            lines.append(f"  {verb}: «{item.get('project_title') or item['session']}» ({item['session']})")
        plan_ = item.get("plan")
        if plan_:
            lines.append(f"  Video: {plan_['media']['filename']} · {plan_['segments']} segmenti · "
                         f"{plan_['captions']} sottotitoli · {plan_['graphics']} grafiche · {plan_['scenes']} scene · "
                         f"{plan_['video_fx']} effetti · {plan_['images']} immagini · {plan_['audio']} suoni")
        created = item.get("created") or {}
        if any(created.values()):
            lines.append("  Proposte create: " + ", ".join(f"{created[k]} {name}" for k, name in pmig._STAGE_IT.items()
                                                           if created.get(k)))
        if item["status"] == "migrated" and not item.get("leaf_node_id"):
            lines.append("  Il percorso si ferma prima dell'export: chiedi al Director le proposte mancanti.")
        for entry in item.get("unsupported") or []:
            lines.append(f"  Non migrato: {entry}")
        for note in item.get("notes") or []:
            lines.append(f"  Nota: {note}")
    return "\n".join(lines) + "\n"


def run_cli(args: Any) -> int:
    """``pausio migrate-legacy``: explicit conversion with a printed report."""
    from .media_library import MediaLibrary
    with MediaLibrary(args.library_dir) as lib:
        report = migrate_legacy(lib, args.workspace, dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else format_report(report), end="" if not args.json else "\n")
    return 2 if report["statuses"].get("failed") else 0
