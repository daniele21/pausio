"""Read-only multi-evidence pause discovery and bidirectional reconciliation.

Combines independent signals without weakening strict speech protection:
- VAD detections (WebRTC / Silero)
- Whisper ASR inter-word gaps (including gaps shorter than 350 ms)
- Adaptive local acoustic energy (dBFS relative to take speech/noise floor)
- Linguistic cues (punctuation / sentence endings on the preceding word)

Every candidate is classified as ``safe``, ``uncertain``, or ``risky``.
This module never mutates edit plans, lowers word-protection margins, or
invents word timestamps.
"""
from __future__ import annotations

from bisect import bisect_right
import math
import struct
from typing import Any

from pausio.domain import Interval
from pausio.word_alignment import complete_words, speech_protection
from pausio.word_reconciliation import LEAD_MS, TAIL_MS, STEP_MS as SILERO_STEP_MS

SAMPLE_RATE = 16000
DEFAULT_STEP_MS = 20
DEFAULT_MIN_ASR_GAP_MS = 150
MIN_SAFE_GAP_MS = LEAD_MS + TAIL_MS + 100
MAX_CANDIDATES = 24
WAVEFORM_BARS = 16
SENTENCE_END = (".", "!", "?", "…")
CLAUSE_END = (",", ";", ":")


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return -90.0
    idx = (len(sorted_vals) - 1) * pct
    lo = int(math.floor(idx))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = idx - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def _frame_db(pcm: bytes, step_ms: int = DEFAULT_STEP_MS, sample_rate: int = SAMPLE_RATE) -> list[float]:
    samples_per_frame = max(1, (sample_rate * step_ms) // 1000)
    bytes_per_frame = samples_per_frame * 2
    values: list[float] = []
    for offset in range(0, len(pcm) - bytes_per_frame + 1, bytes_per_frame):
        samples = struct.unpack_from(f"<{samples_per_frame}h", pcm, offset)
        if not samples:
            values.append(-90.0)
            continue
        mean_sq = sum(s * s for s in samples) / samples_per_frame
        rms = math.sqrt(mean_sq) / 32768.0
        db = 20.0 * math.log10(max(rms, 1e-5))
        values.append(max(-90.0, min(0.0, db)))
    return values


def energy_profile(
    pcm: bytes,
    *,
    step_ms: int = DEFAULT_STEP_MS,
    sample_rate: int = SAMPLE_RATE,
) -> dict[str, Any]:
    """Compute adaptive local loudness statistics from 16 kHz mono s16le PCM."""
    frames = _frame_db(pcm, step_ms=step_ms, sample_rate=sample_rate)
    if not frames:
        return {
            "step_ms": step_ms,
            "frames": frames,
            "noise_floor_db": None,
            "speech_level_db": None,
            "dynamic_range_db": 0.0,
            "quiet_threshold_db": None,
        }
    ordered = sorted(frames)
    noise_floor = _percentile(ordered, 0.10)
    speech_level = _percentile(ordered, 0.90)
    dynamic_range = max(0.0, speech_level - noise_floor)
    # Adaptive threshold sits between noise floor and speech level, capped conservatively.
    if dynamic_range < 6.0:
        quiet_threshold = noise_floor + 3.0
    else:
        quiet_threshold = noise_floor + min(12.0, dynamic_range * 0.40)
    return {
        "step_ms": step_ms,
        "frames": frames,
        "noise_floor_db": round(noise_floor, 1),
        "speech_level_db": round(speech_level, 1),
        "dynamic_range_db": round(dynamic_range, 1),
        "quiet_threshold_db": round(quiet_threshold, 1),
    }


def _energy_summary(profile: dict[str, Any], start_ms: int, end_ms: int) -> dict[str, Any]:
    frames: list[float] = profile["frames"]
    step_ms: int = profile["step_ms"]
    quiet_db = profile["quiet_threshold_db"]
    if not frames or quiet_db is None or end_ms <= start_ms:
        return {
            "mean_db": None,
            "min_db": None,
            "quiet_ratio": None,
            "waveform": [],
        }
    lo = max(0, start_ms // step_ms)
    hi = min(len(frames), max(lo + 1, (end_ms + step_ms - 1) // step_ms))
    window = frames[lo:hi]
    if not window:
        return {"mean_db": None, "min_db": None, "quiet_ratio": None, "waveform": []}
    quiet_count = sum(1 for v in window if v <= quiet_db)
    # Compact normalized waveform (0..100) for UI inspection without raw audio export.
    bars: list[int] = []
    floor = profile["noise_floor_db"] if profile["noise_floor_db"] is not None else -60.0
    ceil = profile["speech_level_db"] if profile["speech_level_db"] is not None else -12.0
    span = max(6.0, ceil - floor)
    bucket_count = min(WAVEFORM_BARS, len(window))
    for i in range(bucket_count):
        b0 = (i * len(window)) // bucket_count
        b1 = max(b0 + 1, ((i + 1) * len(window)) // bucket_count)
        peak = max(window[b0:b1])
        norm = int(round(max(0.0, min(100.0, ((peak - floor) / span) * 100.0))))
        bars.append(norm)
    return {
        "mean_db": round(sum(window) / len(window), 1),
        "min_db": round(min(window), 1),
        "quiet_ratio": round(quiet_count / len(window), 3),
        "waveform": bars,
    }


def _punctuation_kind(word_text: str) -> tuple[str, bool, bool]:
    stripped = word_text.strip().rstrip("\"'”’)]")
    if not stripped:
        return "", False, False
    last = stripped[-1]
    if last in SENTENCE_END:
        return last, True, False
    if last in CLAUSE_END:
        return last, False, True
    return "", False, False


def asr_interword_gaps(
    transcript: dict[str, Any] | None,
    duration_ms: int,
    *,
    min_gap_ms: int = DEFAULT_MIN_ASR_GAP_MS,
    skip_unaligned: bool = False,
) -> list[dict[str, Any]]:
    """Extract candidate pauses directly from verified Whisper word timestamps.

    With ``skip_unaligned`` a gap between two verified words that contains a
    phrase without complete word clocks (speech ASR heard but could not time)
    is dropped: it is not an inter-word pause. Off by default (unchanged).
    """
    if not transcript or duration_ms <= 0:
        return []
    ordered_words: list[dict[str, Any]] = []
    unaligned: list[tuple[int, int]] = []
    for row in transcript.get("segments", ()):
        words = complete_words(row, duration_ms)
        if not words:
            a, b = row.get("start_ms"), row.get("end_ms")
            if type(a) is int and type(b) is int and a < b:
                unaligned.append((a, b))
            continue
        for w in words:
            ordered_words.append(w)
    ordered_words.sort(key=lambda w: (w["start_ms"], w["end_ms"]))
    gaps: list[dict[str, Any]] = []
    for left, right in zip(ordered_words, ordered_words[1:]):
        gap_start = left["end_ms"]
        gap_end = right["start_ms"]
        if skip_unaligned and any(a < gap_end and b > gap_start for a, b in unaligned):
            continue
        if gap_end - gap_start >= min_gap_ms:
            punct, is_sentence, is_clause = _punctuation_kind(left["text"])
            gaps.append(
                {
                    "start_ms": gap_start,
                    "end_ms": gap_end,
                    "duration_ms": gap_end - gap_start,
                    "left_word": left["text"].strip()[:40],
                    "right_word": right["text"].strip()[:40],
                    "punctuation": punct,
                    "sentence_boundary": is_sentence,
                    "clause_boundary": is_clause,
                }
            )
    return gaps


def _listen_window(start_ms: int, end_ms: int, duration_ms: int) -> dict[str, int]:
    a = max(0, start_ms - 700)
    b = min(duration_ms, end_ms + 700, a + 6000)
    if b - a < 500:
        a = max(0, min(a, b - 500))
        b = min(duration_ms, max(b, a + 500))
    return {"start_ms": a, "duration_ms": max(0, b - a)}


def _overlaps(a: int, b: int, spans: list[tuple[int, int]] | tuple[tuple[int, int], ...]) -> bool:
    for x, y in spans:
        if x >= b:
            break
        if y > a:
            return True
    return False


def _overlap_ms(a: int, b: int, spans: list[tuple[int, int]] | tuple[tuple[int, int], ...]) -> int:
    total = 0
    for x, y in spans:
        if x >= b:
            break
        if y > a:
            total += min(b, y) - max(a, x)
    return total


def _merge_windows(windows: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for a, b in sorted(windows):
        if a >= b:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def _silero_mean_score(scores: list[float] | None, start_ms: int, end_ms: int) -> float | None:
    if not scores or end_ms <= start_ms:
        return None
    lo = max(0, start_ms // SILERO_STEP_MS)
    hi = min(len(scores), max(lo + 1, (end_ms + SILERO_STEP_MS - 1) // SILERO_STEP_MS))
    window = scores[lo:hi]
    if not window:
        return None
    return round(100.0 * sum(window) / len(window), 1)


def detect_anomalies(
    *,
    duration_ms: int,
    vad_gaps_by_engine: dict[str, list[Interval]],
    asr_gaps: list[dict[str, Any]],
    protection_summary: dict[str, Any],
    energy: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Surface anomalous detector behavior so results are never trusted blindly."""
    anomalies: list[dict[str, str]] = []
    webrtc_gaps = vad_gaps_by_engine.get("webrtc", [])
    silero_gaps = vad_gaps_by_engine.get("silero", [])
    if duration_ms >= 15_000 and "webrtc" in vad_gaps_by_engine and not webrtc_gaps:
        anomalies.append(
            {
                "code": "webrtc_zero_gaps",
                "severity": "warning",
                "message": (
                    "WebRTC non ha rilevato alcuna pausa su un take >= 15 s: "
                    "verificare rumore di fondo, microfono o soglie prima di concludere che non ci siano pause."
                ),
            }
        )
    if silero_gaps and all(c["classification"] != "safe" for c in candidates if "silero" in c["sources"]):
        anomalies.append(
            {
                "code": "silero_all_conflicted",
                "severity": "warning",
                "message": (
                    "Tutte le pause rilevate da Silero entrano in conflitto con la protezione parole ASR "
                    "o hanno margine insufficiente: ascoltare i candidati incerti prima del taglio."
                ),
            }
        )
    missed = sum(1 for c in candidates if "asr" in c["sources"] and "webrtc" not in c["sources"] and "silero" not in c["sources"])
    if missed >= 1:
        anomalies.append(
            {
                "code": "asr_gaps_missed_by_vad",
                "severity": "info",
                "message": (
                    f"{missed} pause candidate tra parole Whisper non sono state rilevate dai VAD: "
                    "sono mantenute per revisione bidirezionale."
                ),
            }
        )
    if protection_summary.get("mode") in ("segment", "unavailable"):
        anomalies.append(
            {
                "code": "missing_word_timing",
                "severity": "warning",
                "message": "Timestamp a livello parola assenti o parziali: la protezione resta conservativa a livello frase.",
            }
        )
    if energy.get("noise_floor_db") is not None and energy.get("dynamic_range_db", 0.0) < 8.0:
        anomalies.append(
            {
                "code": "low_dynamic_range",
                "severity": "warning",
                "message": (
                    f"Gamma dinamica ridotta ({energy['dynamic_range_db']:.1f} dB): "
                    "il rumore di fondo è vicino al livello del parlato e riduce l'affidabilità dei VAD."
                ),
            }
        )
    return anomalies


def analyze_pause_evidence(
    pcm: bytes,
    *,
    duration_ms: int,
    transcript: dict[str, Any] | None = None,
    cues: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
    vad_gaps_by_engine: dict[str, list[Interval]] | None = None,
    silero_scores: list[float] | None = None,
    min_asr_gap_ms: int = DEFAULT_MIN_ASR_GAP_MS,
    max_candidates: int = MAX_CANDIDATES,
    window: tuple[int, int] | None = None,
    strict_asr_gaps: bool = False,
) -> dict[str, Any]:
    """Build a read-only multi-evidence pause report without loosening protection.

    ``window`` (optional, source ms ``(start, end)``) declares that ``pcm`` and
    ``silero_scores`` begin at ``start`` (a clip excerpt) instead of 0. Speech
    protection and ASR gaps still use the whole take (``duration_ms``), so a
    word crossing the window edge keeps its real clocks; VAD gaps are given in
    source time and candidates (not listening ranges) are confined to the
    window. ``strict_asr_gaps`` drops ASR gaps spanning an unaligned phrase
    (see ``asr_interword_gaps``). Defaults keep the original behaviour.
    """
    lo, hi = (0, duration_ms) if window is None else (max(0, window[0]), min(duration_ms, window[1]))
    vad_map = {k: list(v) for k, v in (vad_gaps_by_engine or {}).items()}
    protection = speech_protection(duration_ms, transcript, cues)
    energy = energy_profile(pcm)
    asr_gaps = asr_interword_gaps(transcript, duration_ms, min_gap_ms=min_asr_gap_ms,
                                  skip_unaligned=strict_asr_gaps)
    if window is not None:
        asr_gaps = [g for g in asr_gaps if g["start_ms"] < hi and g["end_ms"] > lo]

    raw_windows: list[tuple[int, int]] = []
    for gap_list in vad_map.values():
        for g in gap_list:
            raw_windows.append((max(lo, g.start_ms), min(hi, g.end_ms)))
    for g in asr_gaps:
        raw_windows.append((max(lo, g["start_ms"]), min(hi, g["end_ms"])))
    merged = _merge_windows(raw_windows)

    hard_spans = protection.hard_intervals
    protected_spans = protection.intervals
    protected_ends = [b for _, b in protected_spans]

    candidates: list[dict[str, Any]] = []
    for start_ms, end_ms in merged:
        dur_ms = end_ms - start_ms
        if dur_ms < min_asr_gap_ms:
            continue
        sources: list[str] = []
        for eng in ("webrtc", "silero"):
            if eng in vad_map and _overlaps(start_ms, end_ms, [(g.start_ms, g.end_ms) for g in vad_map[eng]]):
                sources.append(eng)
        matching_asr = [g for g in asr_gaps if g["start_ms"] < end_ms and g["end_ms"] > start_ms]
        if matching_asr:
            sources.append("asr")
        ev = _energy_summary(energy, start_ms - lo, end_ms - lo)
        if ev["quiet_ratio"] is not None and ev["quiet_ratio"] >= 0.55:
            sources.append("energy")

        # Strict intersection check: how much of this candidate is unprotected?
        unprotected_ms = dur_ms - _overlap_ms(start_ms, end_ms, protected_spans)
        hard_overlap_ms = _overlap_ms(start_ms, end_ms, hard_spans)
        silero_pct = _silero_mean_score(silero_scores, start_ms - lo, end_ms - lo)

        sentence_boundary = any(g["sentence_boundary"] for g in matching_asr)
        clause_boundary = any(g["clause_boundary"] for g in matching_asr)

        reasons: list[str] = []
        if hard_overlap_ms > 0:
            classification = "risky"
            reasons.append("hard_guard_overlap")
        elif (
            unprotected_ms >= MIN_SAFE_GAP_MS
            and ("webrtc" in sources or "silero" in sources)
            and (ev["quiet_ratio"] is None or ev["quiet_ratio"] >= 0.65)
            and (silero_pct is None or silero_pct <= 20.0)
        ):
            classification = "safe"
            reasons.append("unprotected_quiet_vad_gap")
        elif (
            (ev["quiet_ratio"] is not None and ev["quiet_ratio"] >= 0.45)
            and (
                "asr" in sources
                or "silero" in sources
                or "webrtc" in sources
                or sentence_boundary
            )
        ):
            classification = "uncertain"
            if "asr" in sources and "webrtc" not in sources and "silero" not in sources:
                reasons.append("asr_only_quiet_gap")
            if unprotected_ms < MIN_SAFE_GAP_MS:
                reasons.append("tight_word_margin")
            if silero_pct is not None and silero_pct > 20.0:
                reasons.append("elevated_silero_score")
        else:
            classification = "risky"
            if ev["quiet_ratio"] is not None and ev["quiet_ratio"] < 0.45:
                reasons.append("high_local_energy")
            if unprotected_ms < MIN_SAFE_GAP_MS:
                reasons.append("insufficient_margin")

        # Keep quick reference to whether bisect shows protection overlap.
        idx = bisect_right(protected_ends, start_ms)
        touches_protection = idx < len(protected_spans) and protected_spans[idx][0] < end_ms

        candidates.append(
            {
                "start_ms": start_ms,
                "end_ms": end_ms,
                "duration_ms": dur_ms,
                "unprotected_ms": max(0, unprotected_ms),
                "classification": classification,
                "sources": sources,
                "reasons": reasons,
                "touches_protection": touches_protection,
                "sentence_boundary": sentence_boundary,
                "clause_boundary": clause_boundary,
                "silero_mean_pct": silero_pct,
                "energy": ev,
                "listen": _listen_window(start_ms, end_ms, duration_ms),
                "left_word": matching_asr[0]["left_word"] if matching_asr else "",
                "right_word": matching_asr[-1]["right_word"] if matching_asr else "",
                "punctuation": matching_asr[0]["punctuation"] if matching_asr else "",
            }
        )

    order = {"safe": 0, "uncertain": 1, "risky": 2}
    candidates.sort(key=lambda c: (order[c["classification"]], -c["duration_ms"], c["start_ms"]))
    omitted = max(0, len(candidates) - max_candidates)
    shown = candidates[:max_candidates]

    anomalies = detect_anomalies(
        duration_ms=hi - lo,
        vad_gaps_by_engine=vad_map,
        asr_gaps=asr_gaps,
        protection_summary=protection.summary,
        energy=energy,
        candidates=candidates,
    )

    counts = {"safe": 0, "uncertain": 0, "risky": 0}
    for c in candidates:
        counts[c["classification"]] += 1

    return {
        "schema_version": 1,
        "review_only": True,
        "protection_mode": protection.summary["mode"],
        "energy": {
            "noise_floor_db": energy["noise_floor_db"],
            "speech_level_db": energy["speech_level_db"],
            "dynamic_range_db": energy["dynamic_range_db"],
            "quiet_threshold_db": energy["quiet_threshold_db"],
        },
        "source_counts": {
            "webrtc": len(vad_map.get("webrtc", [])),
            "silero": len(vad_map.get("silero", [])),
            "asr_interword": len(asr_gaps),
        },
        "summary": counts,
        "anomalies": anomalies,
        "candidates": shown,
        "candidates_omitted": omitted,
    }
