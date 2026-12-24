"""Shared agent montage batch builder and read-only validation report.

``build_candidate`` is the single code path used by stage, apply and
validate: per-command authorization, the canonical SessionStudio.edit_tape
reducer and post-command scope checks. ``report`` only derives facts from the
base and candidate tapes (plus file presence); it never persists, stages,
renders or consumes undo history or director budgets.
"""
from __future__ import annotations

import json
from pathlib import Path

from .media_library import LibraryError
from .project_commands import ProjectFormatError, multi_output_captions, multi_output_clips
from . import speech_integrity

MAX_BATCH_EDITS = 24
MAX_BATCH_BYTES = 192 * 1024
MAX_REPORTED_ITEMS = 64
_COMPOSITION_ADDS = {"audio.add", "image.overlay.add", "image.overlay.update", "video.overlay.add", "video.overlay.update"}
_COMPOSITION_REFS = {"audio.update", "audio.clip.mix", "audio.remove", "image.overlay.update",
                     "image.overlay.remove", "video.overlay.update", "video.overlay.remove"}


# Actor-specific wording only; the checks themselves are identical. The human
# Studio batch ("command-batch" / "command-dry-run") passes actor="human".
_MESSAGES = {
    "agent": {"not_allowed": "Comando agente non consentito.",
              "approval": "L'agente non può ripristinare una conferma finale."},
    "human": {"not_allowed": "Comando non disponibile nei lotti di Studio.",
              "approval": "Un lotto non può ripristinare la conferma finale: usa Conferma montaggio."},
}


class BatchCommandError(LibraryError):
    """A command-level rejection; str() is the same message stage/apply raise."""

    def __init__(self, index, code, message, kind=None):
        super().__init__(message)
        self.index, self.code, self.kind = index, code, kind

    def as_dict(self):
        return {"index": self.index, "type": self.kind, "code": self.code, "message": str(self)}


def check_batch_shape(commands):
    if (not isinstance(commands, list) or not 1 <= len(commands) <= MAX_BATCH_EDITS
            or len(json.dumps(commands).encode()) > MAX_BATCH_BYTES):
        raise LibraryError("Proponi da 1 a 24 comandi (massimo 192 KiB).")


def authorize_command(access, studio, index, command, allowed, actor="agent"):
    """State-independent checks (shape, allowlist, consent, take/asset IDs)."""
    def fail(code, message, kind=None):
        raise BatchCommandError(index, code, message, kind)
    try:
        studio._keys(command, ("type", "payload"))
    except LibraryError as exc:
        fail("invalid_command", str(exc))
    kind, payload = command["type"], command["payload"]
    if not isinstance(kind, str) or kind not in allowed or not isinstance(payload, dict):
        fail("command_not_allowed", _MESSAGES[actor]["not_allowed"], kind if isinstance(kind, str) else None)
    if kind.startswith("caption.") and not access.text:
        fail("text_consent_required", "Consenti l'accesso al testo per modificare i sottotitoli.", kind)
    try:
        if kind == "clip.add":
            access.check(payload.get("asset_id"))
        if kind == "clip.replace":
            rows = payload.get("clips")
            if not isinstance(rows, list) or len(rows) > 24:
                fail("invalid_payload", "Lista clip non valida.", kind)
            for row in rows:
                if not isinstance(row, dict):
                    fail("invalid_payload", "Clip non valida.", kind)
                access.check(row.get("asset_id"))
    except BatchCommandError:
        raise
    except LibraryError as exc:
        fail("asset_not_authorized", str(exc), kind)
    if kind.startswith(("graphic.", "scene.template.")) and not access.text:
        fail("text_consent_required", "Consenti l'accesso al testo per modificare le grafiche.", kind)
    if kind in _COMPOSITION_ADDS:
        row = payload.get("clip" if kind == "audio.add" else "video" if kind.startswith("video.") else "image")
        if not isinstance(row, dict) or row.get("asset_sha256") not in access.composition:
            fail("composition_asset_not_authorized", "Asset di composizione non autorizzato.", kind)
    return kind, payload


def _composition_rows(tape):
    return {(row["asset_sha256"], json.dumps(row, sort_keys=True))
            for row in (*tape.view.audio_clips, *tape.view.image_overlays, *tape.view.video_overlays)}


def _text_layers(tape):
    """Layers holding creator text (graphic cards, scenes, compositions, captions)."""
    return (tape.view.graphic_overlays, tape.view.scene_templates, tape.view.source_captions,
            tape.view.graphic_compositions)


def build_candidate(access, studio, lib, base, commands, *, allowed, check_tape, actor="agent"):
    """Apply commands in order to an in-memory candidate; raise at first failing index."""
    candidate = base
    for index, command in enumerate(commands):
        kind, payload = authorize_command(access, studio, index, command, allowed, actor)

        def fail(code, message):
            raise BatchCommandError(index, code, message, kind)
        if kind in _COMPOSITION_REFS:
            field = "image" if kind.startswith("image.") else "video" if kind.startswith("video.") else "clip"
            ident = (payload.get(field, {}).get("id") if field != "clip" and kind.endswith(".update") else payload.get(field+"_id"))
            rows = {"image": candidate.view.image_overlays, "video": candidate.view.video_overlays, "clip": candidate.view.audio_clips}[field]
            if not any(row["id"] == ident and row["asset_sha256"] in access.composition for row in rows):
                fail("composition_asset_not_authorized", "Asset di composizione non autorizzato.")
        if kind == "audio.mixer.configure" and any(row["asset_sha256"] not in access.composition for row in candidate.view.audio_clips):
            fail("composition_asset_not_authorized", "Consenti gli asset audio del montaggio prima di modificare il mixer.")
        before_assets = _composition_rows(candidate)
        before_text = _text_layers(candidate)
        try:
            candidate = studio.edit_tape(lib, access.session, candidate, kind, payload)
        except (LibraryError, ProjectFormatError) as exc:
            fail(getattr(exc, "batch_code", "invalid_payload"), str(exc))
        except (TypeError, KeyError, AttributeError, ValueError):
            fail("invalid_payload", "Payload del comando non valido.")
        if kind.startswith("history."):
            if before_text != _text_layers(candidate) and not access.text:
                fail("history_not_authorized", "Cronologia con grafiche testuali non autorizzate.")
            if any(row[0] not in access.composition for row in before_assets ^ _composition_rows(candidate)):
                fail("history_not_authorized", "Cronologia con asset di composizione non autorizzati.")
        try:
            check_tape(access, candidate)
        except LibraryError as exc:
            fail("asset_not_authorized", str(exc))
        if candidate.view.approved:
            fail("approval_forbidden", _MESSAGES[actor]["approval"])
    return candidate


def validate_batch(access, studio, lib, base, commands, *, allowed, check_tape, actor="agent"):
    """Return (candidate or None, errors, collection mode) without side effects."""
    static = []
    for index, command in enumerate(commands):
        try:
            authorize_command(access, studio, index, command, allowed, actor)
        except BatchCommandError as exc:
            static.append(exc.as_dict())
    if static:
        return None, static, "all_state_independent_checks"
    try:
        return build_candidate(access, studio, lib, base, commands, allowed=allowed, check_tape=check_tape,
                               actor=actor), [], "none"
    except BatchCommandError as exc:
        return None, [exc.as_dict()], "stopped_at_first_failing_index"


# ----------------------------------------------------------------- report

def _clip_key(row):
    return json.dumps({k: v for k, v in row.items() if k not in ("output_start_ms", "output_end_ms")}, sort_keys=True)


def changed_ranges(base, candidate):
    """Output-time ranges that differ, from canonical clip order and layer rows."""
    before, after = multi_output_clips(base), multi_output_clips(candidate)
    old, new = [_clip_key(r) for r in before], [_clip_key(r) for r in after]
    timeline = None
    if old != new:
        prefix = 0
        while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
            prefix += 1
        suffix = 0
        while suffix < min(len(old), len(new)) - prefix and old[-1-suffix] == new[-1-suffix]:
            suffix += 1

        def span(rows):
            total = rows[-1]["output_end_ms"] if rows else 0
            start = rows[prefix]["output_start_ms"] if prefix < len(rows) else total
            end = rows[len(rows)-suffix-1]["output_end_ms"] if len(rows)-suffix > prefix else start
            return {"start_ms": start, "end_ms": end}
        timeline = {"before": span(before), "after": span(after)}
    layers = []
    for name in ("audio_clips", "image_overlays", "video_overlays", "scene_templates",
                 "graphic_overlays", "video_fx", "video_transitions", "graphic_compositions"):
        old = {row["id"]: row for row in getattr(base.view, name)}
        new = {row["id"]: row for row in getattr(candidate.view, name)}
        for ident in sorted(old.keys() | new.keys()):
            if old.get(ident) == new.get(ident):
                continue
            row = new.get(ident, old.get(ident))
            item = {"layer": name, "id": ident,
                    "change": "added" if ident not in old else "removed" if ident not in new else "updated"}
            if isinstance(row.get("start_ms"), int) and isinstance(row.get("duration_ms"), int) and name != "graphic_overlays":
                item.update(timebase="output", start_ms=row["start_ms"], end_ms=row["start_ms"] + row["duration_ms"])
            else:
                item["timebase"] = "source_anchored"  # projected by renderer; range not derived here
            layers.append(item)
    settings = sorted(name for name in ("multi_audio", "audio_mix", "caption_style", "caption_config", "source_captions",
                                        "style_profile")
                      if getattr(base.view, name) != getattr(candidate.view, name))
    return {"timeline": timeline, "layers": layers[:MAX_REPORTED_ITEMS], "layers_truncated": len(layers) > MAX_REPORTED_ITEMS,
            "settings": settings}


def word_intersections(base, candidate, *, text):
    """New clip boundaries falling strictly inside real aligned caption words."""
    if not text:
        return {"status": "unknown", "reason": "text_consent_required"}
    cues = {entry["sha256"]: entry["cues"] for entry in candidate.view.source_captions}
    words = {sha: [w for cue in rows for w in cue.get("words") or ()] for sha, rows in cues.items()}
    old = {(c["source"]["sha256"], b) for c in base.view.clips for b in (c["start_ms"], c["end_ms"])}
    hits, unaligned, checked = [], 0, 0
    for clip in multi_output_clips(candidate):
        sha = clip["source"]["sha256"]
        for edge, boundary, at in (("start", clip["start_ms"], clip["output_start_ms"]),
                                   ("end", clip["end_ms"], clip["output_end_ms"])):
            if (sha, boundary) in old or boundary in (0, clip["source"]["duration_ms"]):
                continue
            checked += 1
            # Coverage is decided at the cut, not per source: a cue whose words were
            # invalidated (retime, or a correction adding/merging words) leaves its
            # span unchecked. Cues never hold partial words (captions.correct_caption).
            if not words.get(sha) or any(c["start_ms"] < boundary < c["end_ms"] and not c.get("words")
                                         for c in cues[sha]):
                unaligned += 1
                continue
            for w in words[sha]:
                if w["start_ms"] < boundary < w["end_ms"]:
                    hits.append({"clip_id": clip["clip_id"], "asset_id": sha, "edge": edge,
                                 "source_ms": boundary, "output_ms": at, "word": w["text"],
                                 "word_start_ms": w["start_ms"], "word_end_ms": w["end_ms"]})
    return {"status": "checked" if not unaligned else "partial", "source": "caption_word_timing",
            "new_boundaries": checked, "boundaries_without_word_timing": unaligned,
            "intersections": hits[:MAX_REPORTED_ITEMS]}


def missing_assets(lib, session, tape, access):
    """Referenced authorized files absent or resized on disk (no full re-hash)."""
    missing = []
    for sha in sorted({c["source"]["sha256"] for c in tape.view.clips}):
        row = lib._asset(session, sha)
        path = lib._original_path(row)
        if path.is_symlink() or not path.is_file() or path.stat().st_size != row["size_bytes"]:
            missing.append({"kind": "take", "asset_id": sha})
    from . import composition_assets
    folder = Path(lib.root) / "composition" / session
    for sha in sorted({r["asset_sha256"] for r in (*tape.view.audio_clips, *tape.view.image_overlays, *tape.view.video_overlays)}):
        if sha not in access.composition:
            continue
        row = composition_assets.get(lib, session, sha)
        path = folder / row["filename"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size != row["size_bytes"]:
            missing.append({"kind": "composition", "asset_id": sha})
    return {"status": "checked", "check": "presence_and_size", "hash_verified": False, "assets": missing}


def caption_collisions(tape):
    """Output-time caption cue overlaps and co-occurrence with scene templates."""
    from .scene_templates import TEMPLATES
    cues = multi_output_captions(tape)
    overlaps = [{"cue_id": a["id"], "next_cue_id": b["id"], "start_ms": b["start_ms"], "end_ms": min(a["end_ms"], b["end_ms"])}
                for a, b in zip(cues, cues[1:]) if b["start_ms"] < a["end_ms"]]
    scenes = []
    for scene in tape.view.scene_templates:
        start, end = scene["start_ms"], scene["start_ms"] + scene["duration_ms"]
        hit = [c["id"] for c in cues if c["start_ms"] < end and c["end_ms"] > start]
        if hit:
            scenes.append({"scene_id": scene["id"], "layout": TEMPLATES.get(scene["template"], {}).get("layout", "fullscreen"),
                           "start_ms": start, "end_ms": end, "cue_ids": hit[:MAX_REPORTED_ITEMS]})
    return {"status": "checked", "timebase": "output", "cue_count": len(cues),
            "cue_overlaps": overlaps[:MAX_REPORTED_ITEMS], "scene_template_overlaps": scenes[:MAX_REPORTED_ITEMS],
            "geometry": "unknown"}


def style_changes(base, candidate, *, duration_ms):
    """SP-03 preview: text-free token diff of a style profile change (None = unchanged)."""
    from .style_profiles import changes
    if base.view.style_profile == candidate.view.style_profile:
        return None
    cues = multi_output_captions(candidate)
    return changes(base.view, candidate.view, duration_ms=duration_ms, cue_count=len(cues),
                   timed_cues=sum(1 for c in cues if c.get("words")),
                   emphasis_counts=[len(c.get("emphasis") or ()) for c in cues])


def plan_recipe(raw, base, assets):
    """SP-04: expand a scene recipe request into existing typed commands (read-only)."""
    from .scene_recipes import RecipeError, context, expand
    try:
        return expand(raw, context(base, assets=assets))
    except RecipeError as exc:
        raise LibraryError(str(exc)) from exc


def request_commands(body, keys):
    """``commands`` or (SP-04) a ``recipe`` request: exactly one of them."""
    if isinstance(body, dict) and "recipe" in body and "commands" not in body:
        return (*keys, "recipe"), None
    return (*keys, "commands"), body.get("commands") if isinstance(body, dict) else None


def merge_recipe(result, recipe):
    """Attach the expansion; recipe errors join ``errors`` so ``ok`` stays one verdict."""
    from .scene_recipes import validation_errors
    errors = validation_errors(recipe) + list(result["errors"])
    result.update(ok=not errors, errors=errors, recipe=recipe)
    return result


def compositions(base, candidate):
    """W2-D: text-free layout report (element rects, fit, reveal timing, contrast)
    of every composition the candidate adds or changes, or whose geometry a
    style change alters; null when none is affected."""
    from .composition_layout import report as layout_report
    old = {row["id"]: row for row in base.view.graphic_compositions}
    restyled = base.view.style_profile != candidate.view.style_profile
    rows = [row for row in candidate.view.graphic_compositions if restyled or old.get(row["id"]) != row]
    removed = sorted(set(old) - {row["id"] for row in candidate.view.graphic_compositions})
    if not rows and not removed:
        return None
    reports = [layout_report(row, candidate.view.style_profile) for row in rows]
    return {"canvas": "1080x1920", "timebase": "output", "items": reports, "removed": removed,
            "errors": sum(1 for r in reports for i in r["issues"] if i["severity"] == "error"),
            "warnings": sum(1 for r in reports for i in r["issues"] if i["severity"] == "warning")}


REPORT_KEYS = ("projected_duration_ms", "changed_ranges", "word_intersections", "missing_assets",
               "caption_collisions", "speech_integrity", "style_changes", "recipe", "compositions")


def report(access, lib, base, candidate, *, duration):
    """Facts about a successfully built candidate; never mutates anything."""
    projected = duration(candidate)
    return {"projected_duration_ms": projected,
            "changed_ranges": changed_ranges(base, candidate),
            "word_intersections": word_intersections(base, candidate, text=access.text),
            "missing_assets": missing_assets(lib, access.session, candidate, access),
            "caption_collisions": caption_collisions(candidate),
            # SP-01: per-edge clipped/tight/ok/unknown, duplicates and word-timing coverage.
            "speech_integrity": speech_integrity.collect(lib, access.session, candidate, text=access.text, base=base),
            "style_changes": style_changes(base, candidate, duration_ms=projected),
            # W2-D: element rects/timing/fit of added/changed compositions.
            "compositions": compositions(base, candidate),
            # SP-04: set by merge_recipe when the request was a recipe; null for plain commands.
            "recipe": None}
