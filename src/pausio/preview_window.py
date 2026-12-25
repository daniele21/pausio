"""Pure output-timeline window selection for the canonical FFmpeg render graph.

No alternate renderer, no source-time guessing and no optional dependencies.
Windowing runs *after* captions, camera motion, PIP, graphic overlays and mix.
"""
from __future__ import annotations


def validate_window(window: tuple[int, int] | None, total_ms: int) -> None:
    """Bound a preview to 250 ms–10 s inside the edited output timeline."""
    if window is None:
        return
    if (type(window) is not tuple or len(window) != 2
        or type(window[0]) is not int or type(window[1]) is not int
        or window[0] < 0 or not 250 <= window[1] <= 10_000
        or window[0] + window[1] > total_ms):
        raise ValueError("Intervallo output non valido: scegli 0,25–10 secondi.")


def append_window_filters(
    filters: list[str], window: tuple[int, int] | None, *,
    audio_label: str | None,
) -> tuple[str, str | None]:
    """Append a deterministic bounded trim to the final composed A/V outputs.

    Input is already validated by validate_window(); labels are internal
    constants, never untrusted project data.
    """
    if window is None:
        return "[outv]", audio_label
    start, duration = window
    first, last = start / 1000, (start + duration) / 1000
    filters.append(
        f"[outv]trim=start={first:.3f}:end={last:.3f},"
        "setpts=PTS-STARTPTS[rangev]"
    )
    if audio_label is not None:
        filters.append(
            f"{audio_label}atrim=start={first:.3f}:end={last:.3f},"
            "asetpts=PTS-STARTPTS[rangea]"
        )
    return "[rangev]", "[rangea]" if audio_label else None


# --- Multi-take range previews (issue #65) ---------------------------------
#
# The multi-source compiler trims every clip to round(span * 30 fps) frames
# (FFmpeg ``trim=duration`` rounds to the nearest frame) while its audio keeps
# the exact span, and ``concat`` starts the next clip, video AND audio, where
# the longer of the two streams ended, in microseconds. The rendered preview
# clock below therefore drifts from the integer-millisecond editor clock by
# under one frame per cut. A range is expressed on this rendered clock: it is
# what the player and the frame/audio observation tools show.

FPS = 30
RANGE_MIN_MS = 500
RANGE_MAX_MS = 8000
RANGE_STEP_MS = 100   # 3 frames at 30 fps and 4800 samples at 48 kHz
PRE_ROLL_MS = 500     # audio limiter / denoise state before the window
POST_ROLL_MS = 300


def _round(num: int, den: int) -> int:
    """FFmpeg AV_ROUND_NEAR_INF for non-negative rationals."""
    return (2 * num + den) // (2 * den)


def clip_frames(span_ms: int) -> int:
    """Frames the multi-source compiler keeps for one KEEP span."""
    return _round(span_ms * FPS, 1000)


def clip_starts(spans: list[int], has_audio: bool) -> list[int]:
    """Start of each clip on the rendered clock, in microseconds (concat)."""
    starts, at = [], 0
    for span in spans:
        starts.append(at)
        video = _round(clip_frames(span) * 1_000_000, FPS)
        at += max(video, span * 1000) if has_audio else video
    return starts + [at]


def range_window(start_ms, duration_ms, total_ms: int) -> tuple[int, int]:
    """Validate and quantize a requested output window to 100 ms steps.

    The start is floored and the duration rounded to 100 ms, then the window
    is clamped to the timeline end (shifting the start back if needed). A
    window must keep 500–8000 ms; anything else fails closed.
    """
    if (type(start_ms) is not int or type(duration_ms) is not int
            or type(total_ms) is not int or start_ms < 0
            or not RANGE_MIN_MS <= duration_ms <= RANGE_MAX_MS):
        raise ValueError("Intervallo: inizio ≥ 0 e durata 0,5–8 secondi.")
    if start_ms >= total_ms:
        raise ValueError("L'intervallo inizia oltre la fine del montaggio.")
    limit = total_ms // RANGE_STEP_MS * RANGE_STEP_MS
    start = start_ms // RANGE_STEP_MS * RANGE_STEP_MS
    duration = (duration_ms + RANGE_STEP_MS // 2) // RANGE_STEP_MS * RANGE_STEP_MS
    duration = min(duration, limit)
    if duration < RANGE_MIN_MS:
        raise ValueError("Montaggio troppo breve per un'anteprima di intervallo.")
    start = max(0, min(start, limit - duration))
    return start, duration


def plan_range(spans: list[int], window: tuple[int, int], *, has_audio: bool) -> dict:
    """Pure piece plan for rendering only ``window`` of a multi-take montage.

    Each piece is ``(clip_index, head_ms, end_ms, video_frame, audio_sample)``:
    clip-local milliseconds plus the piece's start on the rendered clock as an
    absolute 30 fps frame index and 48 kHz sample index, exactly where the full
    render's concat puts it. Heads are multiples of 100 ms, so the clip's frame
    grid, motion frame indices and dip fades stay identical. A pre/post roll
    keeps stateful audio processing (limiter, denoise) warmed up as in the
    full render.
    """
    start, duration = window
    if (not spans or any(type(s) is not int or s < 100 for s in spans)
            or start % RANGE_STEP_MS or duration % RANGE_STEP_MS
            or not RANGE_MIN_MS <= duration <= RANGE_MAX_MS or start < 0
            or start + duration > sum(spans)):
        raise ValueError("Piano intervallo non valido.")
    end = start + duration
    starts = clip_starts(spans, has_audio)
    lo = max(0, start - PRE_ROLL_MS) * 1000
    hi = min(starts[-1], (end + POST_ROLL_MS) * 1000)
    pieces = []
    for index, span in enumerate(spans):
        clip_start, clip_end = starts[index], starts[index + 1]
        if clip_end <= lo or clip_start >= hi:
            continue
        head = max(0, lo - clip_start) // 1000 // RANGE_STEP_MS * RANGE_STEP_MS
        while head and span - head < 100:   # renderer minimum piece length
            head -= RANGE_STEP_MS
        tail = min(span, max(head + 100, -(-(hi - clip_start) // 1000)))
        pieces.append((index, head, tail,
                       _round(clip_start * FPS, 1_000_000) + head * FPS // 1000,
                       _round(clip_start * 48, 1000) + head * 48))
    if not pieces:
        raise ValueError("Piano intervallo vuoto.")
    first, last = pieces[0], pieces[-1]
    covered_from = min(first[3] * 1000 / FPS, first[4] / 48)
    covered_to = (starts[last[0] + 1] if last[2] == spans[last[0]] else starts[last[0]] + last[2] * 1000) / 1000
    if covered_from > start or covered_to < end:
        raise ValueError("Piano intervallo incompleto.")
    return {"pieces": pieces, "window": (start, duration),
            "frame_offset": first[3], "sample_offset": first[4],
            "pre_roll_ms": round(start - covered_from),
            "post_roll_ms": max(0, round(covered_to - end))}
