"""Read-only, revision-bound publication readiness for a v11 montage (D3).

One application service for Studio and MCP. It never mutates the project,
never renders, never approves and never returns caption/transcript/graphic
text. Cheap checks use only the canonical ProjectTape and library metadata
(no hashing of originals, no decoding); speech integrity reads the small
cached, source-hash-bound transcript/audio-qc files (``speech_integrity``),
transcripts only under the text grant. Expensive measures (integrated loudness,
true peak, SP-05 black/frozen frames and long silences) are reused from
measured sidecars of an existing preview/review render of the *exact* current
tape; otherwise they stay ``unknown``. Layout collisions are computed from
typed geometry (montage_layout). Listening is never measured and is always
``unknown``.
"""
from __future__ import annotations

import json
import re

from . import composition_assets
from . import montage_layout
from . import montage_signal_qc as signal_qc
from .media_library import LibraryError
from .captions import EMPHASIS_READABLE_MAX, WORD_FOCUS_MAX_CONSECUTIVE, cue_render_mode, emphasis_density
from . import caption_grouping
from .caption_grouping import DEFAULT_LIMITS, line_layout
from .project_commands import multi_output_captions, multi_output_clips
from . import speech_integrity

READINESS_VERSION = 1

# Plan trial targets (docs/SOCIAL_PRODUCTION_PLAN.md, Phase 1 "Voice"). When
# the project enables mastering, its configured target/ceiling win instead.
DEFAULT_TARGET_LUFS = -14.0
DEFAULT_TRUE_PEAK_CEILING_DBTP = -1.0
LOUDNESS_TOLERANCE_LU = 1.0  # same tolerance as audio_master.measure_render

# Timeline heuristics. Named so a reviewer can tune them; each is reported
# alongside the measured value, never as a hidden verdict.
SHORT_CLIP_WARNING_MS = 600
# Dwell, reading speed and line limits default to caption_grouping.DEFAULT_LIMITS
# and can be overridden per read with the optional ``caption_limits`` argument.
CAPTION_MIN_DURATION_MS = DEFAULT_LIMITS["min_duration_ms"]
CAPTION_MIN_GAP_MS = 120
# Same grouping limit Pausio itself uses when proposing cues (captions.py).
CAPTION_MAX_CHARS = 46
CAPTION_MAX_CHARS_PER_SECOND = float(DEFAULT_LIMITS["max_chars_per_second"])
CAPTION_MAX_LINES = DEFAULT_LIMITS["max_lines"]
# Plan "Captions" trial: 60–72 px at 1080x1920 (ASS PlayRes coordinates).
CAPTION_TRIAL_FONT_PX = (60, 72)

MAX_ISSUES = 120
READINESS_RATE_PER_MINUTE = 12

SEVERITIES = ("error", "warning", "unknown", "info")
_RENDER_KINDS = ("preview", "review")

ISSUE_CODES = frozenset({
    "timeline_empty", "source_missing", "source_file_missing", "source_metadata_mismatch",
    "composition_asset_mismatch", "clip_very_short", "audio_absent", "voice_muted",
    "caption_cut_at_join", "caption_too_short", "caption_too_long", "caption_reading_speed_high",
    "caption_flicker_gap", "caption_font_outside_trial", "captions_absent", "caption_source_orphaned",
    "caption_emphasis_dense", "caption_too_many_lines", "caption_word_too_wide", "caption_width_unknown",
    # W2-A per-cue caption modes.
    "caption_word_focus_untimed", "caption_word_focus_overuse",
    "render_absent", "render_stale", "loudness_unmeasured", "loudness_off_target",
    "true_peak_over_ceiling", "black_frames_not_measured", "listening_not_performed",
    "final_approval_pending",
    # SP-01 speech integrity (speech_integrity.py): numeric evidence only.
    "speech_word_clipped", "speech_edge_tight", "speech_edge_unverified", "speech_evidence_not_authorized",
    "speech_timing_coverage_partial", "duplicate_source_span", "repeated_join",
    # SP-05: measured signal QC of the current full render and layout preflight.
    "black_frames", "frozen_frames", "audio_silence_long",
    "layout_overlap", "layout_occluded", "layout_safe_area", "layout_geometry_unknown",
})

_SUGGESTIONS = {
    "black_frames": "Measured black picture in the current preview. At a cut or at the start/end it is a render/edit "
                    "artifact: trim the clip or move the cut; inside a clip check the source footage.",
    "frozen_frames": "Measured frozen picture (identical frames) in the current preview. At a cut or at the end it "
                     "is usually a timing artifact: trim the clip; inside a clip check the source or B-roll.",
    "audio_silence_long": "Long measured silence in the current preview. Confirm the pause is intended or tighten it.",
    "layout_overlap": "Two elements are visible at the same time and their estimated rectangles intersect. "
                      "Move or retime one of them, then check the frame in the preview.",
    "layout_occluded": "An element is drawn underneath another one at the same time (render order) and may be hidden. "
                       "Move or retime it, then check the frame in the preview.",
    "layout_safe_area": "Element enters an assumed 9:16 platform UI zone (Pausio profile, verify on a phone). "
                        "Move it toward the centre.",
    "layout_geometry_unknown": "Pausio cannot model this element's geometry; inspect the frame in the preview.",
}


def _issue(code, severity, *, start=None, end=None, measured=None, evidence="timeline",
           suggestion="", command=None, target=None, tool=None):
    assert code in ISSUE_CODES and severity in SEVERITIES
    row = {"code": code, "severity": severity,
           "output_range": None if start is None else {"start_ms": start, "end_ms": end},
           "measured": measured, "evidence": evidence, "suggestion": suggestion,
           "candidate_command": None if command is None else {"type": command, "target": target or {}}}
    if tool:
        row["suggested_tool"] = tool
    return row


# -------------------------------------------------------------------- gather

def source_status(lib, session, tape):
    """Cheap library checks per source/composition asset (no hashing)."""
    clips, composition = {}, {}
    for clip in tape.view.clips:
        source = clip["source"]
        sha = source["sha256"]
        if sha in clips:
            continue
        try:
            row = lib._asset(session, sha)
        except LibraryError:
            clips[sha] = "missing"
            continue
        meta = json.loads(row["metadata"])
        if meta.get("duration_ms") != source["duration_ms"] or meta.get("has_audio") != source["has_audio"]:
            clips[sha] = "metadata_mismatch"
            continue
        try:
            path = lib._original_path(row)
            present = not path.is_symlink() and path.is_file() and path.stat().st_size == row["size_bytes"]
        except (LibraryError, OSError):
            present = False
        clips[sha] = "ok" if present else "file_missing"
    rows = ([(r, "audio") for r in tape.view.audio_clips] + [(r, "image") for r in tape.view.image_overlays]
            + [(r, "video") for r in tape.view.video_overlays])
    for row, kind in rows:
        try:
            asset = composition_assets.get(lib, session, row["asset_sha256"])
        except LibraryError:
            composition[row["id"]] = "missing"
            continue
        roles = {"music", "riser", "sfx"} if kind == "audio" else {kind}
        if (asset["filename"] != row["filename"] or asset["role"] not in roles or
                (kind != "image" and row["duration_ms"] + row.get("source_start_ms", 0) > asset["duration_ms"])):
            composition[row["id"]] = "metadata_mismatch"
            continue
        try:
            path = lib.root / "composition" / session / asset["filename"]
            present = not path.is_symlink() and path.is_file() and path.stat().st_size == asset["size_bytes"]
        except OSError:
            present = False
        composition[row["id"]] = "ok" if present else "file_missing"
    dims = {}
    try:
        for asset in composition_assets.catalog(lib, session):
            if asset.get("role") in ("image", "video"):
                dims[asset["sha256"]] = (asset.get("width"), asset.get("height"))
    except (LibraryError, KeyError, TypeError):
        dims = {}
    return {"clips": clips, "composition": composition, "dims": dims}


def render_status(studio, lib, session, variant, tape):
    """Exact-tape render reuse; never starts a job or reads stale measures."""
    for kind in _RENDER_KINDS:
        if studio._ready(lib, session, variant, tape, kind):
            return {"kind": kind, "status": "current", "revision": tape.revision,
                    "report": studio._audio_report(lib, session, variant, tape, kind),
                    # Only the sidecar of THIS exact file and digest; never a stale one.
                    "signal": signal_qc.load(studio._artifact(lib, session, variant, tape, kind), kind)}
    stale = None
    for kind in _RENDER_KINDS:
        # The exact-tape file may exist without a valid measured report; that
        # is not "stale" and is never reused (it falls through to absent).
        current = studio._artifact(lib, session, variant, tape, kind)
        pattern = re.compile(kind + r"-[0-9a-f]{64}\.mp4")
        for path in current.parent.glob(kind + "-*.mp4"):
            if path != current and pattern.fullmatch(path.name) and not path.is_symlink() and path.is_file():
                stale = kind
                break
        if stale:
            break
    # Artifacts are content-addressed by tape digest, not revision: a stale
    # file's revision is not recoverable and is reported as null.
    return {"kind": stale, "status": "stale" if stale else "absent", "revision": None, "report": None, "signal": None}


def _job(studio, session, variant):
    job = studio.job
    if job.get("kind") in _RENDER_KINDS and job.get("session") == session:
        return {k: job.get(k) for k in ("kind", "status")}
    return None


# -------------------------------------------------------------------- assess

def assess(tape, *, sources, render, job=None, speech=None, limits=None):
    """Pure assessment of one tape plus gathered evidence. Returns no text.

    ``speech`` is an optional ``speech_integrity.analyze`` report; when given
    it adds per-edge speech issues and is returned as ``speech_integrity``."""
    limits = caption_grouping.validate_limits(None) if limits is None else limits
    clips = multi_output_clips(tape)
    duration = clips[-1]["output_end_ms"] if clips else 0
    issues = []
    add = issues.append

    if not clips:
        add(_issue("timeline_empty", "error", suggestion="Add at least one clip from an authorized take.",
                   command="clip.add"))

    for clip in clips:
        a, b, ident = clip["output_start_ms"], clip["output_end_ms"], clip["clip_id"]
        state = sources["clips"].get(clip["source"]["sha256"], "ok")
        if state == "missing":
            add(_issue("source_missing", "error", start=a, end=b, evidence="library_metadata",
                       suggestion="The take is no longer in this session. Replace or remove the clip.",
                       command="clip.remove", target={"clip_id": ident}))
        elif state == "file_missing":
            add(_issue("source_file_missing", "error", start=a, end=b, evidence="library_metadata",
                       suggestion="The stored original is missing or its size changed. Re-import the take in Studio.",
                       command="clip.remove", target={"clip_id": ident}))
        elif state == "metadata_mismatch":
            add(_issue("source_metadata_mismatch", "error", start=a, end=b, evidence="library_metadata",
                       suggestion="Project duration/audio metadata differ from the library take. Replace the clip.",
                       command="clip.replace", target={"clip_id": ident}))
        length = b - a
        if length < SHORT_CLIP_WARNING_MS:
            add(_issue("clip_very_short", "warning", start=a, end=b,
                       measured={"duration_ms": length, "threshold_ms": SHORT_CLIP_WARNING_MS},
                       suggestion="Very short clip at a join may read as a glitch. Extend, merge or remove it.",
                       command="clip.trim", target={"clip_id": ident}))

    composition = ([("audio.remove", "clip_id", r) for r in tape.view.audio_clips]
                   + [("image.overlay.remove", "image_id", r) for r in tape.view.image_overlays]
                   + [("video.overlay.remove", "video_id", r) for r in tape.view.video_overlays])
    for command, field, row in composition:
        state = sources["composition"].get(row["id"], "ok")
        if state != "ok":
            add(_issue("composition_asset_mismatch", "error", start=row["start_ms"],
                       end=row["start_ms"] + row["duration_ms"], measured={"status": state},
                       evidence="library_metadata",
                       suggestion="Composition asset missing or different from the project. Re-import or remove it.",
                       command=command, target={field: row["id"]}))

    if clips:
        has_voice = any(c["source"]["has_audio"] for c in clips)
        if not has_voice and not tape.view.audio_clips:
            add(_issue("audio_absent", "warning", start=0, end=duration,
                       suggestion="No clip or audio track carries sound. Confirm a silent video is intended."))
        elif has_voice and (tape.view.audio_mix or {}).get("voice_muted"):
            add(_issue("voice_muted", "warning", start=0, end=duration,
                       suggestion="The voice bus is muted in the mixer.", command="audio.mixer.configure"))
        _captions(tape, clips, duration, has_voice, add, limits)
        caption_modes = _caption_modes(tape, add)
        if speech is not None:
            _speech(speech, clips, duration, add)

    _render(tape, render, job, duration, bool(clips), add)

    signal_summary, layout_summary = None, None
    if not clips:
        caption_modes = None
    if clips:
        signal = render.get("signal") if render["status"] == "current" else None
        if signal is not None:
            rows, signal_summary = signal_qc.classify(tape, signal, render["kind"])
            for row in rows:
                add(_issue(suggestion=_SUGGESTIONS[row["code"]], **row))
        else:
            current = render["status"] == "current"
            add(_issue("black_frames_not_measured", "unknown", start=0, end=duration,
                       evidence="report_unavailable" if current else "not_available",
                       tool="pausio_prepare_montage_preview",
                       suggestion=("Black/frozen frames are measured on a current full preview only. "
                                   + ("This render has no signal measurement: render the preview again."
                                      if current else "Run pausio_prepare_montage_preview for this revision."))))
        layout_rows, layout_summary = montage_layout.preflight(tape, sources.get("dims"))
        for row in layout_rows:
            add(_issue(suggestion=_SUGGESTIONS[row["code"]], **row))
        add(_issue("listening_not_performed", "unknown", start=0, end=duration, evidence="not_measured",
                   suggestion="Pausio cannot judge intelligibility or artifacts. A human (or authorized agent "
                              "with audio consent) must listen to the current preview."))
    if not tape.view.approved:
        add(_issue("final_approval_pending", "info", evidence="timeline",
                   suggestion="Final approval and export stay human-only in Studio."))

    order = {s: i for i, s in enumerate(SEVERITIES)}
    issues.sort(key=lambda r: (order[r["severity"]], (r["output_range"] or {}).get("start_ms", -1), r["code"]))
    counts = {s: sum(r["severity"] == s for r in issues) for s in SEVERITIES}
    truncated = max(0, len(issues) - MAX_ISSUES)
    measurements = _measurements(tape, render)
    reason = "no_current_render" if render["status"] != "current" else "not_measured"
    unknown = {"status": "unknown", "reason": reason}
    measurements["black_frames"] = signal_summary["black_frames"] if signal_summary else dict(unknown)
    measurements["frozen_frames"] = signal_summary["frozen_frames"] if signal_summary else dict(unknown)
    measurements["silence"] = signal_summary["silence"] if signal_summary else dict(unknown)
    measurements["signal_thresholds"] = dict(signal_qc.THRESHOLDS)
    measurements["layout"] = layout_summary
    measurements["caption_modes"] = caption_modes
    return {
        "schema_version": READINESS_VERSION, "revision": tape.revision, "timebase": "edited_output",
        "duration_ms": duration, "approved": tape.view.approved,
        "render": {"kind": render["kind"], "status": render["status"], "revision": render["revision"],
                   "stale": render["status"] == "stale", "job": job},
        "targets": measurements.pop("targets"), "measurements": measurements,
        "summary": {**counts, "status": "blocked" if counts["error"] else "needs_review",
                    "publication_ready_claimed": False},
        "issues": issues[:MAX_ISSUES], "issues_omitted": truncated,
        **({} if speech is None else {"speech_integrity": speech}),
        "caption_grouping": (caption_grouping.propose(tape.view, {c["source"]["sha256"] for c in clips},
                                                      tape.view.caption_config, limits)
                             if clips and tape.view.source_captions else None),
        "text_included": False, "auto_applied": False, "read_only": True,
    }


def _captions(tape, clips, duration, has_voice, add, limits):
    cues = multi_output_captions(tape)
    active = {c["source"]["sha256"] for c in clips}
    for entry in tape.view.source_captions:
        if entry["sha256"] not in active:
            add(_issue("caption_source_orphaned", "info", measured={"cues": len(entry["cues"])},
                       suggestion="Captions remain for a take no longer in the timeline; they do not render. "
                                  "Regenerate captions to drop them.", command="caption.sources.set"))
    if has_voice and not cues:
        add(_issue("captions_absent", "info", start=0, end=duration,
                   suggestion="No captions render. Generate and review captions if the platform needs them.",
                   command="caption.sources.generate"))
    if not cues:
        return
    size = (tape.view.caption_config or {}).get("font_size")
    low, high = CAPTION_TRIAL_FONT_PX
    if type(size) is int and not low <= size <= high:
        add(_issue("caption_font_outside_trial", "info", start=0, end=duration,
                   measured={"font_size_px": size, "trial_range_px": [low, high], "canvas": "1080x1920"},
                   suggestion="Plan trial uses 60–72 px at 1080x1920. Verify legibility on a phone.",
                   command="caption.configure"))
    by_source = {e["sha256"]: e["cues"] for e in tape.view.source_captions}
    for clip in clips:
        for cue in by_source.get(clip["source"]["sha256"], ()):
            a, b = max(cue["start_ms"], clip["start_ms"]), min(cue["end_ms"], clip["end_ms"])
            if b <= a or (cue["start_ms"] >= clip["start_ms"] and cue["end_ms"] <= clip["end_ms"]):
                continue
            offset = clip["output_start_ms"] - clip["start_ms"]
            add(_issue("caption_cut_at_join", "warning", start=a + offset, end=b + offset,
                       measured={"caption_id": cue["id"], "visible_ms": b - a,
                                 "cue_ms": cue["end_ms"] - cue["start_ms"], "clip_id": clip["clip_id"]},
                       suggestion="A caption crosses this cut and is truncated (fragments under 80 ms are dropped). "
                                  "Retime the cue or move the cut to a phrase boundary.",
                       command="caption.retime", target={"caption_id": cue["id"]}))
    previous = None
    config = tape.view.caption_config or {}
    unknown_width = []
    for cue in cues:
        a, b = cue["start_ms"], cue["end_ms"]
        length, chars = b - a, len(cue["text"])
        target = {"caption_id": cue["id"]}
        layout = line_layout(cue["text"], config, max_chars_per_line=limits.get("max_chars_per_line"))
        if layout["status"] == "unknown":
            unknown_width.append(cue)
        else:
            geometry = {"caption_id": cue["id"], "basis": layout["basis"], "unit": layout["unit"],
                        "line_limit": layout["line_limit"], "font_size_px": config.get("font_size"),
                        "canvas": "1080x1920"}
            if layout["lines"] > limits["max_lines"]:
                add(_issue("caption_too_many_lines", "warning", start=a, end=b,
                           measured={**geometry, "estimated_lines": layout["lines"], "max_lines": limits["max_lines"]},
                           suggestion="Caption would wrap to more lines than the limit at this font size. Split it "
                                      "at a phrase boundary (see caption_grouping) or shorten it.",
                           command="caption.split", target=target))
            if layout["widest_word"] > layout["line_limit"]:
                add(_issue("caption_word_too_wide", "warning", start=a, end=b,
                           measured={**geometry, "widest_word": layout["widest_word"]},
                           suggestion="One word is wider than the safe text width and cannot wrap. Reduce the font "
                                      "size or rewrite the word.", command="caption.configure"))
        if length < limits["min_duration_ms"]:
            add(_issue("caption_too_short", "warning", start=a, end=b,
                       measured={"caption_id": cue["id"], "duration_ms": length, "threshold_ms": limits["min_duration_ms"]},
                       suggestion="Caption is on screen too briefly to read.", command="caption.retime", target=target))
        if chars > CAPTION_MAX_CHARS:
            add(_issue("caption_too_long", "warning", start=a, end=b,
                       measured={"caption_id": cue["id"], "characters": chars, "threshold": CAPTION_MAX_CHARS},
                       suggestion="Caption exceeds Pausio's two-line grouping length. Shorten or split it.",
                       command="caption.correct", target=target))
        cps = round(chars * 1000 / length, 1)
        if cps > limits["max_chars_per_second"]:
            add(_issue("caption_reading_speed_high", "warning", start=a, end=b,
                       measured={"caption_id": cue["id"], "chars_per_second": cps,
                                 "threshold": float(limits["max_chars_per_second"])},
                       suggestion="Reading speed is high. Shorten the text or extend the cue.",
                       command="caption.correct", target=target))
        emphasized, words = emphasis_density(cue)
        if emphasized > EMPHASIS_READABLE_MAX or (emphasized == words >= 2):
            # Highlighting many (or all) words removes the contrast that makes
            # a key term stand out; counts only, never caption text.
            add(_issue("caption_emphasis_dense", "warning", start=a, end=b,
                       measured={"caption_id": cue["id"], "emphasized_words": emphasized, "words": words,
                                 "threshold": EMPHASIS_READABLE_MAX},
                       suggestion="Too many emphasized words in one caption: keep one or two key terms.",
                       command="caption.emphasis.set", target=target))
        if previous is not None and 0 < a - previous["end_ms"] < CAPTION_MIN_GAP_MS:
            gap_start = previous["end_ms"]
            add(_issue("caption_flicker_gap", "info", start=gap_start, end=a,
                       measured={"gap_ms": a - gap_start, "threshold_ms": CAPTION_MIN_GAP_MS,
                                 "crosses_join": any(gap_start <= c["output_start_ms"] <= a for c in clips[1:])},
                       suggestion="A very short gap between captions may flicker. Close or widen the gap.",
                       command="caption.retime", target={"caption_id": previous["id"]}))
        previous = cue
    if unknown_width:
        # One aggregated row: glyph-heavy text (emoji, CJK, combining marks,
        # other scripts) has no width estimate; inspect it on a real frame.
        add(_issue("caption_width_unknown", "unknown", start=unknown_width[0]["start_ms"],
                   end=unknown_width[-1]["end_ms"], evidence="not_measured",
                   measured={"cues": len(unknown_width), "caption_ids": [c["id"] for c in unknown_width[:10]],
                             "font_size_px": config.get("font_size")},
                   suggestion="Line width cannot be estimated for these glyphs. Check the captions on a preview "
                              "frame at phone size.", tool="pausio_get_montage_frame"))


def _caption_modes(tape, add):
    """W2-A per-cue caption modes: fallback and overuse warnings, text-free counts.

    ``requested`` is the cue's own mode or the configured behaviour's label;
    ``rendered`` is what ``captions.ass_document`` draws (word_focus without
    verified word clocks renders semantic). Returns None without captions.
    """
    cues = [c for c in multi_output_captions(tape) if c["end_ms"] - c["start_ms"] >= 80]
    if not cues:
        return None
    config = tape.view.caption_config or {"preset": tape.view.caption_style}
    requested, rendered, explicit, fallbacks, run = {}, {}, 0, 0, []

    def flush():
        if len(run) > WORD_FOCUS_MAX_CONSECUTIVE:
            add(_issue("caption_word_focus_overuse", "warning", start=run[0]["start_ms"], end=run[-1]["end_ms"],
                       measured={"consecutive_cues": len(run), "threshold": WORD_FOCUS_MAX_CONSECUTIVE,
                                 "caption_ids": [c["id"] for c in run[:10]]},
                       suggestion="Word-by-word focus on many consecutive captions tires the eye and loses its "
                                  "punch. Keep it for key passages: set the others to semantic (key terms only).",
                       command="caption.mode.set", target={"caption_ids": [c["id"] for c in run[:10]]}))
        run.clear()

    for cue in cues:
        mode = cue_render_mode(cue, config)
        requested[mode["requested"]] = requested.get(mode["requested"], 0) + 1
        rendered[mode["rendered"]] = rendered.get(mode["rendered"], 0) + 1
        explicit += mode["explicit"]
        fallbacks += mode["fallback"]
        if mode["fallback"]:
            add(_issue("caption_word_focus_untimed", "warning", start=cue["start_ms"], end=cue["end_ms"],
                       measured={"caption_id": cue["id"], "requested": "word_focus", "rendered": mode["rendered"],
                                 "explicit": mode["explicit"]},
                       suggestion="Word focus needs verified word timing; this caption has none and renders with "
                                  "key terms only. Regenerate captions from the transcript or choose semantic.",
                       command="caption.mode.set", target={"caption_ids": [cue["id"]]}))
        if mode["rendered"] == "word_focus":
            run.append(cue)
        else:
            flush()
    flush()
    return {"cues": len(cues), "explicit": explicit, "requested": dict(sorted(requested.items())),
            "rendered": dict(sorted(rendered.items())), "word_focus_fallbacks": fallbacks,
            "max_consecutive_word_focus": WORD_FOCUS_MAX_CONSECUTIVE}


def _edge_range(clips, row, duration):
    clip = next(c for c in clips if c["clip_id"] == row["clip_id"])
    width = min(speech_integrity.JOIN_WINDOW_MS, clip["output_end_ms"] - clip["output_start_ms"])
    at = row["output_ms"]
    return (at, at + width) if row["edge"] == "start" else (at - width, at)


def _speech(report, clips, duration, add):
    """Issues from the speech-integrity report: error only for a proven word cut."""
    for row in report["edges"]:
        if row["status"] == "ok" or row["reason"] == "text_consent_required":
            continue
        a, b = _edge_range(clips, row, duration)
        measured = {"clip_id": row["clip_id"], "edge": row["edge"], "source_ms": row["source_ms"],
                    "output_ms": row["output_ms"], "nearest_word_boundary_ms": row["nearest_word_boundary_ms"],
                    "inside_word": row["inside_word"], "padding_ms": report["padding_ms"],
                    "quiet_interval": row["quiet_interval"], "reason": row["reason"]}
        target = {"clip_id": row["clip_id"]}
        if row["status"] == "clipped":
            add(_issue("speech_word_clipped", "error", start=a, end=b, measured=measured, evidence=row["evidence"],
                       suggestion="The cut falls inside a verified aligned word. Move this clip edge to the "
                                  "nearest word boundary (plus padding) and listen.",
                       command="clip.trim", target=target))
        elif row["status"] == "tight":
            add(_issue("speech_edge_tight", "warning", start=a, end=b, measured=measured, evidence=row["evidence"],
                       suggestion="The cut is within the acoustic padding of a word. Listen to the join; "
                                  "widen the edge if the word sounds clipped.",
                       command="clip.trim", target=target))
        else:
            add(_issue("speech_edge_unverified", "unknown", start=a, end=b, measured=measured,
                       evidence=row["evidence"], tool="pausio_get_montage_audio",
                       suggestion="No word timing observed around this cut (silence is never assumed). "
                                  "Listen to the join or add word timing (local ASR/captions)."))
    if report["reason"] == "text_consent_required":
        add(_issue("speech_evidence_not_authorized", "unknown", start=0, end=duration, evidence="not_authorized",
                   measured={"edges": report["edges_checked"]},
                   suggestion="Word timing is read only under the text grant. Without it every cut stays "
                              "unverified: listen to each join."))
    for row in report["coverage"]:
        if row.get("status") != "checked" or not row["untimed_spans"]:
            continue
        first = row["untimed_output_ranges"][0] if row["untimed_output_ranges"] else None
        add(_issue("speech_timing_coverage_partial", "unknown",
                   start=first and first["start_ms"], end=first and first["end_ms"],
                   measured={"used_ms": row["used_ms"], "timed_ms": row["timed_ms"],
                             "coverage_pct": row["coverage_pct"], "untimed_spans": row["untimed_spans"]},
                   evidence="caption_word_timing" if row["lanes"]["caption_word_timing"]
                   else "asr_transcript" if row["lanes"]["asr_transcript"] else "none",
                   suggestion="Part of this take's used audio has no word timing. Run local ASR or "
                              "regenerate captions to verify cuts there.", command="caption.sources.generate"))
    dup = report["duplicates"]
    for row in dup["source_spans"]:
        r = row["output_range"]
        add(_issue("duplicate_source_span", "warning", start=r["start_ms"], end=r["end_ms"],
                   measured={"clip_id": row["clip_id"], "first_clip_id": row["first_clip_id"],
                             "overlap_ms": row["overlap_ms"],
                             "first_output_ms": row["first_output_range"]["start_ms"]},
                   suggestion="The same source audio plays twice. Trim or remove one clip unless the "
                              "repetition is intentional.", command="clip.trim", target={"clip_id": row["clip_id"]}))
    for row in dup["repeated_joins"]:
        at = row["output_ms"][-1]
        a, b = max(0, at - speech_integrity.JOIN_WINDOW_MS), min(duration, at + speech_integrity.JOIN_WINDOW_MS)
        add(_issue("repeated_join", "warning", start=a, end=b,
                   measured={"count": row["count"], "occurrences_output_ms": row["output_ms"][:8],
                             "from_source_ms": row["from_source_ms"], "to_source_ms": row["to_source_ms"]},
                   suggestion="The same join (same takes and edges) occurs more than once. Remove the "
                              "repeated clip unless intentional.",
                   command="clip.remove", target={"clip_id": row["clip_ids"][-1]}))


def _targets(tape):
    master = tape.view.multi_audio or {}
    if master.get("enabled"):
        return {"integrated_lufs": float(master["target_lufs"]),
                "true_peak_dbtp": master["true_peak_tenths"] / 10,
                "tolerance_lu": LOUDNESS_TOLERANCE_LU, "source": "project_master"}
    return {"integrated_lufs": DEFAULT_TARGET_LUFS, "true_peak_dbtp": DEFAULT_TRUE_PEAK_CEILING_DBTP,
            "tolerance_lu": LOUDNESS_TOLERANCE_LU, "source": "plan_default"}


def _measurements(tape, render):
    report = render["report"]
    output = report["output"] if report else None
    return {
        "targets": _targets(tape),
        "measured_on": render["kind"] if output else None,
        "integrated_lufs": output["integrated_lufs"] if output else None,
        "true_peak_dbtp": output["true_peak_dbtp"] if output else None,
        "loudness_range_lu": output["loudness_range_lu"] if output else None,
        "master_target_status": report["target_status"] if report else None,
        "black_frames": None, "listening": None,
    }


def _render(tape, render, job, duration, has_clips, add):
    if not has_clips:
        return
    prepare = "pausio_prepare_montage_preview"
    if render["status"] == "absent":
        add(_issue("render_absent", "unknown", start=0, end=duration, evidence="not_available",
                   measured={"job": job}, tool=prepare,
                   suggestion="No preview of this revision exists. Run pausio_prepare_montage_preview "
                              "(kind preview) and read readiness again."))
    elif render["status"] == "stale":
        add(_issue("render_stale", "unknown", start=0, end=duration, evidence="stale_render",
                   measured={"job": job}, tool=prepare,
                   suggestion="Existing render belongs to an older timeline; its measures are not reused. "
                              "Run pausio_prepare_montage_preview for the current revision."))
    has_audio = any(c["source"]["has_audio"] for c in tape.view.clips) or bool(tape.view.audio_clips)
    if not has_audio:
        return
    report = render["report"]
    output = report["output"] if report else None
    if render["status"] != "current" or output is None or output["integrated_lufs"] is None:
        add(_issue("loudness_unmeasured", "unknown", start=0, end=duration,
                   evidence="not_available" if render["status"] != "current" else "report_unavailable",
                   tool=prepare if render["status"] != "current" else None,
                   suggestion="Integrated loudness and true peak are measured only on a current rendered preview."))
        if output is None or output.get("true_peak_dbtp") is None:
            return
    targets = _targets(tape)
    level, peak = output["integrated_lufs"], output["true_peak_dbtp"]
    if level is not None and abs(level - targets["integrated_lufs"]) > targets["tolerance_lu"]:
        add(_issue("loudness_off_target", "warning", start=0, end=duration, evidence="preview_report",
                   measured={"integrated_lufs": level, "target_lufs": targets["integrated_lufs"],
                             "tolerance_lu": targets["tolerance_lu"], "measured_on": render["kind"]},
                   suggestion="Enable/adjust mastering toward the target, re-render and listen.",
                   command="audio.master.configure"))
    if peak is not None and peak > targets["true_peak_dbtp"]:
        add(_issue("true_peak_over_ceiling", "warning", start=0, end=duration, evidence="preview_report",
                   measured={"true_peak_dbtp": peak, "ceiling_dbtp": targets["true_peak_dbtp"],
                             "measured_on": render["kind"]},
                   suggestion="Decoded true peak exceeds the ceiling. Lower gains or enable mastering, then re-render.",
                   command="audio.master.configure"))


# ----------------------------------------------------------------- services

def collect(studio, lib, session, variant, tape, *, text, limits=None):
    return assess(tape, sources=source_status(lib, session, tape),
                  render=render_status(studio, lib, session, variant, tape),
                  job=_job(studio, session, variant),
                  speech=speech_integrity.collect(lib, session, tape, text=text), limits=limits)


def _limits(studio, body, keys):
    """Optional ``caption_limits`` overrides; strict like every other argument."""
    if isinstance(body, dict) and "caption_limits" in body:
        studio._keys(body, (*keys, "caption_limits"))
        try:
            return caption_grouping.validate_limits(body["caption_limits"])
        except ValueError as exc:
            raise LibraryError(str(exc)) from exc
    studio._keys(body, keys)
    return None


def for_studio(studio, body):
    """Studio endpoint: same service, local creator, still text-free."""
    limits = _limits(studio, body, ("session", "variant", "revision"))
    with studio.library() as lib:
        tape = studio._tape(lib, body["session"], body["variant"])
        if type(body["revision"]) is not int or body["revision"] != tape.revision:
            raise LibraryError("Versione non aggiornata; ricarica il montaggio.")
        return {**collect(studio, lib, body["session"], body["variant"], tape, text=True, limits=limits),
                "variant": body["variant"]}


def for_mcp(montage, access, studio, args):
    """MCP read under the same scope/variant/grant checks as get_montage."""
    limits = _limits(studio, args, ("scope", "variant", "revision"))
    access.limit(montage.readiness_reads, READINESS_RATE_PER_MINUTE)  # count stale/failed reads too
    with studio.library() as lib:
        tape = montage.bound(access, studio, lib, args)
        montage.revision(tape, args)
        return {**collect(studio, lib, access.session, access.variant, tape, text=access.text, limits=limits),
                "variant": access.variant}
