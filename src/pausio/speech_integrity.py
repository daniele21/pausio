"""Per-edge speech-integrity evidence for D2 dry run, D3 readiness and D4 compare.

Pure assessment over the canonical tape plus source-hash-bound local evidence:
verified caption word clocks, the cached local ASR transcript of the take
(asset ID == source SHA-256) and, only as weak supporting evidence, the cached
``audio-qc`` quiet intervals (silencedetect). Never returns caption or
transcript text, never infers timing from text length, never decodes media,
and never treats ASR silence or a quiet interval as proof that no word is cut.

Status per output clip edge (source time ``t``, padding ``p``):

* ``clipped`` – ``t`` lies inside a verified aligned word by at least ``p``
  on both sides (a proven word cut, given the clock).
* ``tight``   – ``t`` is inside a word by less than ``p`` or within ``p`` of a
  word boundary (clock imprecision/acoustic tail may be audible).
* ``ok``      – no verified word within ``p`` *and* verified words are observed
  on both sides within ``NEIGHBOR_WINDOW_MS``. The gap is observed, not
  proven silent: listening still decides.
* ``unknown`` – anything else: no text grant, no word timing near the edge,
  or the edge lies inside a phrase without word clocks.
"""
from __future__ import annotations

from .project_commands import multi_output_clips
from .word_alignment import complete_words

SCHEMA_VERSION = 1
EDGE_PADDING_MS = 60          # acoustic padding around a verified word clock
NEIGHBOR_WINDOW_MS = 3000     # words on both sides must be this close for "ok"
JOIN_WINDOW_MS = 500          # readiness output range around an edge/join
MAX_ITEMS = 64                # >= 2 * MAX_MULTI_CLIPS (24): edges are never truncated
MAX_UNTIMED_RANGES = 8
STATUSES = ("ok", "clipped", "tight", "unknown")
EVIDENCE = ("caption_word_timing", "asr_transcript", "vad", "none")
_LANE_ORDER = {"caption_word_timing": 0, "asr_transcript": 1}


# ------------------------------------------------------------------ evidence

def load_evidence(lib, session, shas, *, text):
    """Cached per-take evidence, bound to the take's SHA-256 (no hashing of originals).

    Transcripts are read only under text consent. Unreadable/corrupt caches
    are treated as absent (never as silence)."""
    takes = {t["asset_id"]: t for t in lib.list_media(session)}
    out = {}
    for sha in sorted(set(shas)):
        take, row = takes.get(sha), {"transcript": None, "transcript_cache_key": None, "quiet": None}
        for record in (take or {}).get("derived", ()):
            if not record["present"]:
                continue
            try:
                if record["kind"] == "transcript" and text and row["transcript"] is None:
                    row.update(transcript=lib.transcript(session, sha, record["cache_key"]),
                               transcript_cache_key=record["cache_key"])
                elif record["kind"] == "audio-qc" and row["quiet"] is None:
                    qc = lib.audio_qc(session, sha, record["cache_key"])
                    row["quiet"] = [(int(i["start_ms"]), int(i["end_ms"])) for i in qc.get("quiet_intervals", ())]
            except Exception:  # corrupt/oversized cache: evidence absent, not inferred
                continue
        out[sha] = row
    return out


def _lanes(tape, sha, duration, evidence):
    """Verified words and phrase spans ``(start, end, lane, has_word_clocks)`` for one take."""
    words, phrases = [], []
    cues = [c for e in tape.view.source_captions if e["sha256"] == sha for c in e["cues"]]
    transcript = (evidence or {}).get("transcript")
    asr = {"present": transcript is not None, "segments": 0, "aligned_segments": 0, "fallback_segments": 0,
           "word_timestamps_available": None, "cache_key": (evidence or {}).get("transcript_cache_key")}
    caption = {"cues": len(cues), "aligned_cues": 0, "fallback_cues": 0}
    for lane, rows, stats, keys in (("caption_word_timing", cues, caption, ("aligned_cues", "fallback_cues")),
                                    ("asr_transcript", (transcript or {}).get("segments", ()), asr,
                                     ("aligned_segments", "fallback_segments"))):
        for row in rows:
            if lane == "asr_transcript":
                stats["segments"] += 1
            verified = complete_words(row, duration)
            if verified:
                stats[keys[0]] += 1
                words += [(w["start_ms"], w["end_ms"], lane) for w in verified]
                phrases.append((row["start_ms"], row["end_ms"], lane, True))
            else:
                stats[keys[1]] += 1
                phrases.append((row["start_ms"], row["end_ms"], lane, False))
    if transcript is not None:
        asr["word_timestamps_available"] = transcript.get("word_timestamps_available")
    words.sort()
    return words, phrases, caption, asr


# --------------------------------------------------------------------- edges

def _edges(clips):
    """Cut edges: skip source boundaries and seamless same-take continuations."""
    edges, skipped = [], {"source_boundary": 0, "continuous": 0}
    for i, clip in enumerate(clips):
        sha = clip["source"]["sha256"]
        prev = clips[i-1] if i else None
        nxt = clips[i+1] if i + 1 < len(clips) else None
        for edge, t, at, neighbour, touch in (
                ("start", clip["start_ms"], clip["output_start_ms"], prev, "end_ms"),
                ("end", clip["end_ms"], clip["output_end_ms"], nxt, "start_ms")):
            if t == (0 if edge == "start" else clip["source"]["duration_ms"]):
                skipped["source_boundary"] += 1
            elif neighbour and neighbour["source"]["sha256"] == sha and neighbour[touch] == t:
                skipped["continuous"] += 1
            else:
                edges.append((clip, edge, t, at))
    return edges, skipped


def _quiet(evidence, t):
    quiet = (evidence or {}).get("quiet")
    return None if quiet is None else any(a <= t < b for a, b in quiet)


def classify(t, words, phrases, *, padding=EDGE_PADDING_MS, window=NEIGHBOR_WINDOW_MS):
    """(status, evidence lane or None, nearest boundary distance, inside_word, reason)."""
    inside = [(min(t - a, b - t), lane) for a, b, lane in words if a < t < b]
    if inside:
        depth, lane = max(inside, key=lambda r: (r[0], -_LANE_ORDER[r[1]]))
        return ("clipped" if depth >= padding else "tight"), lane, depth, True, None
    phrase = [lane for a, b, lane, timed in phrases if not timed and a < t < b]
    covered = [lane for a, b, lane, timed in phrases if timed and a < t < b]
    if phrase and not covered:
        return "unknown", min(phrase, key=_LANE_ORDER.get), None, False, "inside_phrase_without_word_timing"
    if not words:
        return "unknown", None, None, False, "no_word_timing"
    dist = [((a - t) if a >= t else (t - b), lane) for a, b, lane in words]
    nearest, lane = min(dist, key=lambda r: (r[0], _LANE_ORDER[r[1]]))
    if nearest < padding:
        return "tight", lane, nearest, False, None
    before = any(b <= t and t - b <= window for a, b, _ in words)
    after = any(a >= t and a - t <= window for a, b, _ in words)
    if before and after:
        return "ok", lane, nearest, False, None
    return "unknown", lane, nearest, False, "no_word_timing_near_edge"


def _union(spans):
    out = []
    for a, b in sorted((s[0], s[1]) for s in spans if s[1] > s[0]):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _subtract(spans, holes):
    out = []
    holes = _union(holes)
    for a, b in spans:
        cursor = a
        for x, y in holes:
            if y <= cursor or x >= b:
                continue
            if x > cursor:
                out.append([cursor, x])
            cursor = max(cursor, y)
        if cursor < b:
            out.append([cursor, b])
    return out


def _to_output(clips, sha, a, b):
    rows = []
    for c in clips:
        if c["source"]["sha256"] != sha:
            continue
        lo, hi = max(a, c["start_ms"]), min(b, c["end_ms"])
        if hi > lo:
            shift = c["output_start_ms"] - c["start_ms"]
            rows.append({"start_ms": lo + shift, "end_ms": hi + shift})
    return rows


def _coverage(clips, sha, duration, phrases, caption, asr):
    used = _union([(c["start_ms"], c["end_ms"]) for c in clips if c["source"]["sha256"] == sha])
    used_ms = sum(b - a for a, b in used)
    asr_timed = asr["present"] and asr["aligned_segments"] > 0
    timed = [(0, duration)] if asr_timed else []
    timed += [(a, b) for a, b, lane, ok in phrases if ok and lane == "caption_word_timing"]
    timed = _subtract(_union(timed), [(a, b) for a, b, lane, ok in phrases if not ok])
    # A phrase verified in one lane re-covers the other lane's untimed phrase.
    timed = _union(timed + [(a, b) for a, b, lane, ok in phrases if ok])
    gaps = _subtract(used, timed)
    timed_ms = used_ms - sum(b - a for a, b in gaps)
    outputs = [r for a, b in gaps for r in _to_output(clips, sha, a, b)]
    outputs.sort(key=lambda r: r["start_ms"])
    return {"asset_id": sha, "bound_to": "source_sha256", "used_ms": used_ms, "timed_ms": timed_ms,
            "coverage_pct": round(100 * timed_ms / used_ms, 1) if used_ms else None,
            "untimed_spans": len(gaps), "untimed_output_ranges": outputs[:MAX_UNTIMED_RANGES],
            "lanes": {"caption_word_timing": caption["aligned_cues"] > 0, "asr_transcript": asr_timed},
            "captions": caption, "asr": asr}


# ---------------------------------------------------------------- duplicates

def duplicates(clips):
    """Numeric evidence only: same-take overlapping source spans and repeated joins."""
    spans = []
    for i, a in enumerate(clips):
        for b in clips[i+1:]:
            if a["source"]["sha256"] != b["source"]["sha256"]:
                continue
            lo, hi = max(a["start_ms"], b["start_ms"]), min(a["end_ms"], b["end_ms"])
            if hi <= lo:
                continue
            spans.append({"asset_id": a["source"]["sha256"], "clip_id": b["clip_id"], "first_clip_id": a["clip_id"],
                          "source_range": {"start_ms": lo, "end_ms": hi}, "overlap_ms": hi - lo,
                          "first_output_range": _to_output([a], a["source"]["sha256"], lo, hi)[0],
                          "output_range": _to_output([b], b["source"]["sha256"], lo, hi)[0]})
    groups = {}
    for a, b in zip(clips, clips[1:]):
        if a["source"]["sha256"] == b["source"]["sha256"] and a["end_ms"] == b["start_ms"]:
            continue  # seamless continuation, not a join
        key = (a["source"]["sha256"], a["end_ms"], b["source"]["sha256"], b["start_ms"])
        groups.setdefault(key, []).append((b["output_start_ms"], b["clip_id"]))
    joins = [{"from_asset_id": k[0], "from_source_ms": k[1], "to_asset_id": k[2], "to_source_ms": k[3],
              "count": len(v), "output_ms": [at for at, _ in v][:MAX_ITEMS], "clip_ids": [c for _, c in v][:MAX_ITEMS]}
             for k, v in groups.items() if len(v) > 1]
    joins.sort(key=lambda r: r["output_ms"][0])
    return {"source_spans": spans[:MAX_ITEMS], "source_spans_truncated": len(spans) > MAX_ITEMS,
            "repeated_joins": joins[:MAX_ITEMS], "repeated_joins_truncated": len(joins) > MAX_ITEMS}


# -------------------------------------------------------------------- report

def analyze(tape, *, evidence, text, base=None, padding=EDGE_PADDING_MS):
    """Text-free report. ``base`` (D2) marks edges absent from the base tape as new."""
    clips = multi_output_clips(tape)
    edges, skipped = _edges(clips)
    old = None
    if base is not None:
        old = {(c["source"]["sha256"], e, t) for c, e, t, _ in _edges(multi_output_clips(base))[0]}
    lanes = {}
    for clip in clips:
        sha = clip["source"]["sha256"]
        if sha not in lanes and clip["source"]["has_audio"] and text:
            lanes[sha] = _lanes(tape, sha, clip["source"]["duration_ms"], evidence.get(sha))
    rows, counts = [], dict.fromkeys(STATUSES, 0)
    for clip, edge, t, at in edges:
        sha = clip["source"]["sha256"]
        row = {"clip_id": clip["clip_id"], "asset_id": sha, "edge": edge, "source_ms": t, "output_ms": at}
        if old is not None:
            row["new"] = (sha, edge, t) not in old
        quiet = _quiet(evidence.get(sha), t)
        if not clip["source"]["has_audio"]:
            status, lane, near, inside, reason = "ok", None, None, False, "take_has_no_audio"
        elif not text:
            status, lane, near, inside, reason = "unknown", None, None, False, "text_consent_required"
        else:
            words, phrases = lanes[sha][:2]
            status, lane, near, inside, reason = classify(t, words, phrases, padding=padding)
        if lane is None and status == "unknown" and quiet is not None:
            lane = "vad"  # quiet-interval context only; never decides the status
        row.update(status=status, evidence=lane or "none", nearest_word_boundary_ms=near,
                   inside_word=inside, quiet_interval=quiet, reason=reason)
        counts[status] += 1
        rows.append(row)
    coverage = []
    for sha in dict.fromkeys(c["source"]["sha256"] for c in clips):
        source = next(c["source"] for c in clips if c["source"]["sha256"] == sha)
        if not source["has_audio"]:
            coverage.append({"asset_id": sha, "bound_to": "source_sha256", "status": "no_audio"})
        elif not text:
            coverage.append({"asset_id": sha, "bound_to": "source_sha256", "status": "unknown",
                             "reason": "text_consent_required"})
        else:
            _, phrases, caption, asr = lanes[sha]
            coverage.append({**_coverage(clips, sha, source["duration_ms"], phrases, caption, asr),
                             "status": "checked"})
    if not clips:
        status = "unknown"
    elif not text and any(c["source"]["has_audio"] for c in clips):
        status = "unknown"
    else:
        status = "partial" if counts["unknown"] else "checked"
    return {"schema_version": SCHEMA_VERSION, "status": status,
            "reason": "empty_timeline" if not clips else "text_consent_required" if status == "unknown" else None,
            "padding_ms": padding, "neighbor_window_ms": NEIGHBOR_WINDOW_MS, "timebase": "source_and_output",
            "edges_checked": len(rows), "edges_skipped": skipped, "counts": counts,
            "edges": rows[:MAX_ITEMS], "edges_truncated": len(rows) > MAX_ITEMS,
            "coverage": coverage[:MAX_ITEMS], "duplicates": duplicates(clips),
            "silence_proven": False, "text_included": False}


def collect(lib, session, tape, *, text, base=None):
    shas = {c["source"]["sha256"] for c in tape.view.clips}
    return analyze(tape, evidence=load_evidence(lib, session, shas, text=text), text=text, base=base)
