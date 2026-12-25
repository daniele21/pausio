"""Read-only evidence for disagreements between Silero and word clocks.

A low Silero speech score is not proof of silence. Boundary estimates are
listening targets, never automatic edit proposals or replacement ASR clocks.
"""
from bisect import bisect_left, bisect_right
from collections import Counter

STEP_MS = 32
LOW_SCORE = 0.15
LEAD_MS = 200
TAIL_MS = 150
MIN_REVIEW_MS = 100
MAX_SHIFT_MS = 160
MAX_DETAILS = 8


def _overlaps(a, b, spans, ends):
    i = bisect_right(ends, a)
    return i < len(spans) and spans[i][0] < b


def _overlap_duration(a, b, spans, ends):
    total = 0
    i = bisect_right(ends, a)
    while i < len(spans) and spans[i][0] < b:
        x,y = spans[i]
        total += min(b,y)-max(a,x)
        i += 1
    return total


def _low_cores(scores, gap):
    first = (gap.start_ms + STEP_MS - 1) // STEP_MS
    last = min(len(scores), gap.end_ms // STEP_MS)
    start = None
    cores = []
    for i in range(first, last):
        if scores[i] <= LOW_SCORE:
            if start is None:
                start = i
        elif start is not None:
            cores.append((start * STEP_MS, i * STEP_MS))
            start = None
    if start is not None:
        cores.append((start * STEP_MS, last * STEP_MS))
    return cores, scores[first:last]


def _excerpt(a, b, duration):
    start = max(0, a - 700)
    end = min(duration, b + 700, start + 6000)
    if end - start < 500:
        start = max(0, min(start, end - 500))
        end = min(duration, max(end, start + 500))
    return {"start_ms": start, "duration_ms": end - start}


def reconcile(gaps, scores, protection, *, start, end, source_duration):
    """Diagnose only acoustic gaps that intersect validated speech protection.

    A suggested review range must be inside a contiguous low-score core, near
    a genuine adjacent-word boundary, and outside hard/uncertain clock spans.
    Never change strict guards or issue a clip.split. Coordinates are source ms.
    """
    if not protection or not protection.intervals:
        return {"available": False, "review_only": True, "conflicts": 0, "review_count": 0,
                "review_ms": 0, "reasons": {}, "details": [], "details_omitted": 0}
    words = protection.words
    # Merge overlapping clocks into an ambiguity flag by checking the whole
    # source ordering. Concerns elsewhere do not remove ordinary strict cuts.
    ordered = all(x[1] <= y[0] for x, y in zip(words, words[1:]))
    pairs = list(zip(words, words[1:])) if ordered else []
    boundaries = [left[1] for left, _ in pairs]
    hard_ends = [b for _, b in protection.hard_intervals]
    ends = [b for _, b in protection.intervals]
    counts = Counter()
    details = []
    for gap in gaps:
        a, b = start + gap.start_ms, min(end, start + gap.end_ms)
        if a >= b:
            continue
        overlap = _overlap_duration(a,b,protection.intervals,ends)
        if not overlap:
            continue
        cores, values = _low_cores(scores, gap)
        # A low-score run must retain acoustic margins and at least 100ms.
        interiors = [(start+x+LEAD_MS, min(end,start+y-TAIL_MS))
                     for x,y in cores if y-x >= LEAD_MS+TAIL_MS+MIN_REVIEW_MS]
        longest = max((y-x for x,y in cores), default=0)
        row = dict(gap_start_ms=a, gap_end_ms=b,
                   protected_overlap_ms=overlap,
                   longest_low_score_ms=longest,
                   mean_score_pct=round(100*sum(values)/len(values)) if values else None,
                   peak_score_pct=round(100*max(values)) if values else None,
                   listen=_excerpt(a,b,source_duration), candidate=None)
        reason = "no_low_score_core"
        best = None
        if interiors:
            reason = "no_verified_boundary"
            if not ordered:
                reason = "ambiguous_word_clocks"
            else:
                first = bisect_left(boundaries, a)
                last = bisect_right(boundaries, b)
                for left, right in pairs[first:last]:
                    la, lb = left
                    ra, rb = right
                    if not (start <= la < lb <= ra < rb <= end) or ra > b:
                        continue
                    reason = "insufficient_boundary_margin" if reason == "no_verified_boundary" else reason
                    # At most 160ms and a quarter of EACH adjacent word clock.
                    lo = lb-min(MAX_SHIFT_MS,(lb-la)//4)
                    hi = ra+min(MAX_SHIFT_MS,(rb-ra)//4)
                    for x,y in interiors:
                        c,d = max(x,lo), min(y,hi)
                        if d-c < MIN_REVIEW_MS or not (c <= lb <= d or c <= ra <= d):
                            continue
                        # Strictly guarded gaps are already available to the
                        # planner; only disagreements are interesting here.
                        if not (c < lb or d > ra):
                            continue
                        if _overlaps(c,d,protection.hard_intervals,hard_ends):
                            reason = "caption_or_unaligned_guard"
                            continue
                        candidate = dict(start_ms=c,end_ms=d, left_word_end_ms=lb,
                                         right_word_start_ms=ra,
                                         left_overlap_ms=max(0,lb-c),
                                         right_overlap_ms=max(0,d-ra))
                        if best is None or d-c > best["end_ms"]-best["start_ms"]:
                            best = candidate
        if best:
            reason = "boundary_review"
            row["candidate"] = best
            row["listen"] = _excerpt(best["start_ms"],best["end_ms"],source_duration)
        row["reason"] = reason
        counts[reason] += 1
        details.append(row)
    # Bound the MCP payload, with candidates first and longest conflicts next.
    details.sort(key=lambda r: (r["candidate"] is None,
                                -(r["gap_end_ms"]-r["gap_start_ms"]),r["gap_start_ms"]))
    return {"available": True, "review_only": True, "conflicts": len(details),
            "review_count": counts["boundary_review"],
            "review_ms": sum(r["candidate"]["end_ms"]-r["candidate"]["start_ms"]
                             for r in details if r["candidate"]),
            "reasons": dict(counts), "details": details[:MAX_DETAILS],
            "details_omitted": max(0,len(details)-MAX_DETAILS)}
