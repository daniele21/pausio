"""Bounded objective audio measurements, not speech/semantic assessment."""
from __future__ import annotations

import math
import re
from pathlib import Path

from pausio.media import MediaError, _run, parse_silences, require_binary

QC_VERSION = 1
MAX_DURATION_MS = 30 * 60 * 1000
MAX_QC_BYTES = 512 * 1024
QUIET_DB = -35
QUIET_MIN_MS = 450


def measure_audio(source: Path, duration_ms: int) -> dict:
    if type(duration_ms) is not int or not 0 < duration_ms <= MAX_DURATION_MS:
        raise MediaError("Audio analysis supports takes up to 30 minutes.")
    log = _run([
        require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-v", "info", "-nostats",
        "-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm",
        "-i", str(source), "-map", "0:a:0", "-vn", "-sn", "-dn",
        "-af", f"silencedetect=n={QUIET_DB}dB:d={QUIET_MIN_MS/1000},"
               "ebur128=peak=true:framelog=verbose,astats=metadata=0:reset=0",
        "-f", "null", "-",
    ], timeout_s=900).stderr
    if len(log) > 4 * 1024 * 1024 or "Summary:" not in log or "Overall" not in log:
        raise MediaError("Audio analysis did not produce bounded measurement summaries.")

    def number(pattern, section):
        match = re.search(pattern + r"\s*([-+]?(?:\d+(?:\.\d+)?|inf|nan))", section)
        if not match:
            return None
        value = float(match[1])
        return round(value, 2) if math.isfinite(value) else None

    ebu = log.rsplit("Summary:", 1)[1]
    stats = log.rsplit("Overall", 1)[1]
    peak = number(r"Peak:", ebu)
    loudness = number(r"\bI:", ebu)
    # EBU's gate floor is not a measured loudness for silent material.
    if loudness == -70 and (peak is None or peak < -70):
        loudness = None
    intervals = [{"start_ms": i.start_ms, "end_ms": i.end_ms}
                 for i in parse_silences(log, duration_ms)]
    lengths = [i["end_ms"]-i["start_ms"] for i in intervals]
    quiet_ms = sum(lengths)
    return {
        "schema_version": QC_VERSION, "duration_ms": duration_ms,
        "integrated_lufs": loudness, "loudness_range_lu": number(r"\bLRA:", ebu) if loudness is not None else None,
        "true_peak_dbtp": peak, "rms_dbfs": number(r"RMS level dB:", stats),
        "peak_risk": None if peak is None else peak >= -1,
        "quiet_threshold_db": QUIET_DB, "quiet_min_ms": QUIET_MIN_MS,
        "quiet_ms": quiet_ms, "quiet_percent": round(100 * quiet_ms / duration_ms, 2),
        "longest_quiet_ms": max(lengths, default=0), "quiet_intervals": intervals,
    }
