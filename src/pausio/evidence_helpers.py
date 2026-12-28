"""Pure helpers for the v3 read-only evidence (``production_evidence``).

No I/O, FFmpeg, model inference or project mutation. Two clocks, always named:

* **source** — integer ms inside one take (``asset_id`` = SHA-256 of the take);
* **output** — integer ms in the composed video of a path: clips back to back,
  speed applied exactly like the v11 reducer (``multi_output_clips``).

Nothing here decides a cut, a graphic or a sound: helpers only measure and
project facts that the Director reads before authoring a proposal.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
import json
import unicodedata
from typing import Any

from .editorial_planner import literal_signal
from .pause_evidence import _listen_window
from .speech_integrity import _subtract, _union
from .timeline_remap import clip_output_duration_ms
from .visual_fx_auto import PROFILE_RULES
from .word_alignment import complete_words

# visual_fx_auto profiles a Director can pick (``personalizzato`` is custom).
MOTION_PROFILES = ("naturale", "educativo", "dinamico")
MAX_TEXT_CHARS = 300


# ------------------------------------------------------------------- clocks

def output_map(clips: list[dict]) -> list[dict]:
    """Payload clips -> rows with both clocks (same rounding as the reducer)."""
    rows, cursor = [], 0
    for index, clip in enumerate(clips):
        duration = clip_output_duration_ms(clip)
        rows.append({
            "index": index, "asset_id": clip["asset_id"],
            "start_ms": int(clip["start_ms"]), "end_ms": int(clip["end_ms"]),
            "speed_pct": int(clip.get("speed_pct", 100)),
            "output_start_ms": cursor, "output_end_ms": cursor + duration,
        })
        cursor += duration
    return rows


def to_output(row: dict, source_ms: int) -> int:
    """Source ms inside ``row`` -> output ms (``project_commands.output_time``)."""
    return row["output_start_ms"] + round((source_ms - row["start_ms"]) * 100 / row["speed_pct"])


def is_join(prev: dict | None, row: dict) -> bool:
    """A real edit point: not the first clip and not a seamless same-take continuation."""
    return prev is not None and not (prev["asset_id"] == row["asset_id"] and prev["end_ms"] == row["start_ms"])


def joins(rows: list[dict]) -> list[dict]:
    out = []
    for prev, row in zip(rows, rows[1:]):
        if not is_join(prev, row):
            continue
        same = prev["asset_id"] == row["asset_id"]
        out.append({"output_ms": row["output_start_ms"], "from_index": prev["index"], "to_index": row["index"],
                    "take_change": not same,
                    "source_gap_ms": row["start_ms"] - prev["end_ms"] if same else None})
    return out


def project_spans(rows: list[dict], asset_id: str, spans: list[tuple[int, int]]) -> list[dict]:
    """Source spans of one take -> output spans, once per clip occurrence."""
    out = []
    for row in rows:
        if row["asset_id"] != asset_id:
            continue
        for a, b in spans:
            lo, hi = max(a, row["start_ms"]), min(b, row["end_ms"])
            if hi > lo:
                out.append({"output_start_ms": to_output(row, lo), "output_end_ms": to_output(row, hi),
                            "clip_index": row["index"]})
    out.sort(key=lambda r: (r["output_start_ms"], r["output_end_ms"]))
    return out


# --------------------------------------------------------------- transcripts

def clean_text(value: Any, limit: int = MAX_TEXT_CHARS) -> str | None:
    """Untrusted text as plain bounded text (control characters dropped)."""
    if not isinstance(value, str):
        return None
    text = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in value)
    text = " ".join(text.split())
    return text[:limit] if text else None


def phrases(transcript: dict | None, duration_ms: int) -> list[dict]:
    """ASR phrases in source time; ``words`` only when the phrase is completely aligned."""
    rows = []
    for row in (transcript or {}).get("segments", ()):
        if not isinstance(row, dict):
            continue
        a, b = row.get("start_ms"), row.get("end_ms")
        if type(a) is not int or type(b) is not int or not 0 <= a < b:
            continue
        words = complete_words(row, duration_ms)
        rows.append({"start_ms": a, "end_ms": min(b, duration_ms), "words": tuple(words),
                     "text": row.get("text") if isinstance(row.get("text"), str) else ""})
    rows.sort(key=lambda r: (r["start_ms"], r["end_ms"]))
    return rows


def word_lanes(phrase_rows: list[dict]) -> tuple[list, list]:
    """(words, phrases) in the shape of ``speech_integrity.classify`` (ASR lane only)."""
    words, lanes = [], []
    for p in phrase_rows:
        lanes.append((p["start_ms"], p["end_ms"], "asr_transcript", bool(p["words"])))
        words += [(w["start_ms"], w["end_ms"], "asr_transcript") for w in p["words"]]
    words.sort()
    return words, lanes


def phrase_cues(rows: list[dict], phrases_by_asset: dict[str, list[dict]]) -> list[dict]:
    """ASR phrases projected on the output clock, once per clip occurrence.

    Aligned phrases keep only the words whose real clocks lie inside the clip
    (never stretched). Unaligned phrases are clamped to the clip, flagged
    ``aligned: False`` and keep their text only when wholly inside the clip.
    ``text`` is internal here; callers drop it without the text grant.
    """
    cues = []
    for row in rows:
        a, b = row["start_ms"], row["end_ms"]
        for p in phrases_by_asset.get(row["asset_id"], ()):
            if p["end_ms"] <= a or p["start_ms"] >= b:
                continue
            if p["words"]:
                inside = [w for w in p["words"] if a <= w["start_ms"] and w["end_ms"] <= b]
                if not inside:
                    continue
                s, e = inside[0]["start_ms"], inside[-1]["end_ms"]
                text = clean_text(" ".join(w["text"].strip() for w in inside))
                partial, words = len(inside) != len(p["words"]), len(inside)
            else:
                s, e = max(a, p["start_ms"]), min(b, p["end_ms"])
                partial = (s, e) != (p["start_ms"], p["end_ms"])
                text = None if partial else clean_text(p["text"])
                words = None
            cues.append({"clip_index": row["index"], "asset_id": row["asset_id"],
                         "source_start_ms": s, "source_end_ms": e,
                         "output_start_ms": to_output(row, s), "output_end_ms": to_output(row, e),
                         "aligned": words is not None, "partial": partial, "words": words, "text": text})
    cues.sort(key=lambda c: (c["output_start_ms"], c["output_end_ms"], c["clip_index"]))
    return cues


def alignment_coverage(a: int, b: int, phrase_rows: list[dict] | None) -> tuple[float | None, list[tuple[int, int]]]:
    """Share of ``[a, b)`` with verified word clocks (``speech_integrity`` semantics).

    With at least one aligned phrase ASR covers the take and unaligned phrases
    are the untimed holes; with none, coverage is 0; without a transcript
    (``None``) it is unknown.
    """
    if phrase_rows is None or b <= a:
        return None, []
    if not any(p["words"] for p in phrase_rows):
        return 0.0, [(a, b)]
    holes = _union([(max(a, p["start_ms"]), min(b, p["end_ms"])) for p in phrase_rows
                    if not p["words"] and p["start_ms"] < b and p["end_ms"] > a])
    holes = _subtract(holes, [(p["start_ms"], p["end_ms"]) for p in phrase_rows if p["words"]])
    untimed = sum(y - x for x, y in holes)
    return round(100 * (b - a - untimed) / (b - a), 1), [(x, y) for x, y in holes]


# ------------------------------------------------------------- protection

def clip_protection(protection: Any, a: int, b: int) -> dict:
    """Protected source spans inside ``[a, b)`` (merged), plus unguarded head/tail.

    ``kind`` is ``words`` for verified aligned words and ``unaligned`` when the
    span touches a phrase protected as a whole (no reliable word clocks).
    """
    spans = []
    hard = protection.hard_intervals
    for x, y in protection.intervals:
        if y <= a:
            continue
        if x >= b:
            break
        lo, hi = max(a, x), min(b, y)
        kind = "unaligned" if any(p < hi and q > lo for p, q in hard) else "words"
        spans.append({"start_ms": lo, "end_ms": hi, "kind": kind})
    known = bool(protection.intervals)
    return {
        "spans": spans,
        "words": sum(1 for x, y in protection.words if a <= x and y <= b),
        "head_free_ms": (spans[0]["start_ms"] - a if spans else b - a) if known else None,
        "tail_free_ms": (b - spans[-1]["end_ms"] if spans else b - a) if known else None,
    }


def guards_around(protection: Any, start_ms: int, end_ms: int) -> dict:
    """Protected speech around a pause, source ms (``None`` when absent).

    ``left_end_ms`` ends the last protected span starting before the pause and
    ``right_start_ms`` starts the first one ending after it. A value inside
    ``[start, end)`` means protected speech reaches into the pause itself;
    ``inside`` counts protected spans lying wholly within the pause.
    """
    spans = protection.intervals
    i = bisect_left([x for x, _ in spans], start_ms)
    j = bisect_right([y for _, y in spans], end_ms)
    return {"left_end_ms": spans[i - 1][1] if i else None,
            "right_start_ms": spans[j][0] if j < len(spans) else None,
            "inside": sum(1 for x, y in spans[i:j] if start_ms <= x and y <= end_ms)}


# ---------------------------------------------------------------- moments

def literal_moments(cues: list[dict]) -> list[dict]:
    """Numbers, file/config names and practical-step openers read literally
    in reviewed text (``editorial_planner.literal_signal``). Never semantic."""
    out = []
    for cue in cues:
        text = cue.get("text")
        if not text or len(text) > MAX_TEXT_CHARS or cue["output_end_ms"] - cue["output_start_ms"] < 500:
            continue
        signal = literal_signal(text)
        if signal is None:
            continue
        kind, score, quote = signal
        out.append({"kind": kind, "score_0_100": score,
                    "output_start_ms": cue["output_start_ms"], "output_end_ms": cue["output_end_ms"],
                    "clip_index": cue.get("clip_index"), "asset_id": cue.get("asset_id"),
                    "source_ms": cue.get("source_start_ms"), "quote": quote})
    out.sort(key=lambda m: (m["output_start_ms"], m["kind"]))
    return out


def motion_points(rows: list[dict], phrases_by_asset: dict[str, list[dict]]) -> list[dict]:
    """Technical motion timing cues (``visual_fx_auto`` signals), output clock.

    ``cut_join``: just after a real join (punch-in style), ``phrase_start``: a
    real ASR phrase start inside a long continuous clip (slow-push style).
    ``eligible`` lists the profiles whose rules accept the point; density
    (``max_per_min``/``gap_ms``) is left to the Director.
    """
    points = []
    prev = None
    for row in rows:
        a, b = row["start_ms"], row["end_ms"]
        length = b - a
        if is_join(prev, row):
            at = a + min(150, length // 12)
            eligible = [n for n in MOTION_PROFILES if length >= PROFILE_RULES[n]["min_segment_ms"]]
            points.append({"kind": "cut_join", "output_ms": to_output(row, at), "clip_index": row["index"],
                           "asset_id": row["asset_id"], "source_ms": at, "segment_ms": length,
                           "eligible": eligible})
        for p in phrases_by_asset.get(row["asset_id"], ()):
            moment = p["start_ms"]
            if moment < a + 650 or moment >= b:
                continue
            eligible = [n for n in MOTION_PROFILES
                        if length >= PROFILE_RULES[n]["push_ms"] + 900
                        and moment <= b - PROFILE_RULES[n]["push_ms"] - 150]
            if eligible:
                points.append({"kind": "phrase_start", "output_ms": to_output(row, moment),
                               "clip_index": row["index"], "asset_id": row["asset_id"], "source_ms": moment,
                               "segment_ms": length, "eligible": eligible})
        prev = row
    points.sort(key=lambda p: (p["output_ms"], p["kind"]))
    return points


def motion_rules() -> dict:
    keys = ("max_per_min", "gap_ms", "min_segment_ms", "punch_pct", "push_pct", "push_ms")
    return {n: {k: PROFILE_RULES[n][k] for k in keys} for n in MOTION_PROFILES}


# --------------------------------------------------------------- listening

def listen_window(start_ms: int, end_ms: int, duration_ms: int) -> tuple[int, int]:
    """Bounded source excerpt (0.5–6 s) around ``[start, end)`` (pause_evidence rule)."""
    window = _listen_window(start_ms, end_ms, duration_ms)
    return window["start_ms"], window["start_ms"] + window["duration_ms"]


def merge_listening(items: list[dict], cap: int, max_ms: int = 6000) -> list[dict]:
    """Merge overlapping windows of one take (≤ ``max_ms``) keeping priority order.

    ``items`` are ``{asset_id, start_ms, end_ms, reason, ref}`` already sorted
    by priority; the first ``cap`` merged windows are returned.
    """
    merged: list[dict] = []
    for item in items:
        for win in merged:
            if (win["asset_id"] == item["asset_id"] and item["start_ms"] < win["end_ms"]
                    and item["end_ms"] > win["start_ms"]
                    and max(win["end_ms"], item["end_ms"]) - min(win["start_ms"], item["start_ms"]) <= max_ms):
                win["start_ms"] = min(win["start_ms"], item["start_ms"])
                win["end_ms"] = max(win["end_ms"], item["end_ms"])
                if item["reason"] not in win["reasons"]:
                    win["reasons"].append(item["reason"])
                if len(win["refs"]) < 8 and item["ref"] not in win["refs"]:
                    win["refs"].append(item["ref"])
                break
        else:
            merged.append({"asset_id": item["asset_id"], "start_ms": item["start_ms"], "end_ms": item["end_ms"],
                           "reasons": [item["reason"]], "refs": [item["ref"]]})
    out = []
    for rank, win in enumerate(merged[:cap], 1):
        out.append({"rank": rank, "clock": "source", "asset_id": win["asset_id"], "start_ms": win["start_ms"],
                    "duration_ms": win["end_ms"] - win["start_ms"], "reasons": win["reasons"], "refs": win["refs"]})
    return out


# ------------------------------------------------------------------ misc

def merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    return [(a, b) for a, b in _union(spans)]


def json_size(value: Any) -> int:
    """Bytes of the default ``json.dumps`` encoding (ASCII escapes, spaced
    separators): the largest common serialization, so bounds stay conservative."""
    return len(json.dumps(value))
