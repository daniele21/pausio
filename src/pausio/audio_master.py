"""Local multi-take audio mastering. All measurements use trimmed originals.

The video compiler reuses these exact per-clip chains. Analysis runs audio-only
with the same input seek, sample layout and gains; the video is encoded once.
No external models, arbitrary filters, or source modification.
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

from pausio.media import MediaError, _run, require_binary

MASTER_VERSION = 1
MAX_ANALYSIS_S = 900
MAX_GAIN_DB = 12
MIN_SIGNAL_LUFS = -45.0
HEADROOM_DB = 0.7
LRA_TARGET = 11
_LOG_LIMIT = 1024 * 1024


def input_args(path, span):
    return ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm",
            "-threads", "2", "-ss", f"{span.start_ms/1000:.3f}",
            "-t", f"{(span.end_ms-span.start_ms)/1000+0.15:.3f}", "-i", str(path)]


def clip_chain(index, duration, has_audio, gain=0.0, denoise=False):
    """Identical source-time chain for analysis and A/V concat."""
    if not has_audio:
        return f"anullsrc=r=48000:cl=stereo,atrim=duration={duration:.3f}"
    chain = f"[{index}:a:0]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo"
    if denoise:
        # afftdn at 48 kHz introduces ~25 ms analysis latency. Pre-trim the
        # exact kept span, flush the filter with a short silent tail, then
        # compensate on the source clock before concatenating. No neighboring
        # take or discarded speech is mixed into the clip.
        chain += (f",apad,atrim=duration={duration:.3f},apad=pad_dur=0.050,"
                  "afftdn=nr=6:nf=-45:tn=0,atrim=start=0.025,asetpts=PTS-STARTPTS")
    if gain:
        chain += f",volume={gain:.2f}dB:precision=double"
    return chain + f",apad,atrim=duration={duration:.3f},asetpts=PTS-STARTPTS"


def _number(value):
    try:
        n = float(value)
        return round(n, 2) if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def _ebu(log):
    if len(log) > _LOG_LIMIT or "Summary:" not in log:
        raise MediaError("Loudness measurement summary missing.")
    summary = log.rsplit("Summary:", 1)[1]
    def get(label):
        m = re.search(label + r"\s*([-+]?(?:\d+(?:\.\d+)?|inf|nan))", summary)
        if not m:
            raise MediaError("Loudness measurement field missing.")
        return _number(m[1])
    i, peak = get(r"\bI:"), get("Peak:")
    # Unmeasurable short/quiet audio can report the EBU gate floor.
    if i == -70:
        i = None
    return {"integrated_lufs": i, "true_peak_dbtp": peak,
            "loudness_range_lu": get(r"\bLRA:") if i is not None else None}


def _loudnorm_stats(log):
    if len(log) > _LOG_LIMIT:
        raise MediaError("Loudness summary exceeds limit.")
    # Parse only the final FFmpeg summary, never source metadata as filter text.
    matches = list(re.finditer(r'\{\s*"input_i"\s*:.*?\}', log, re.DOTALL))
    if not matches:
        raise MediaError("Loudnorm measurement missing.")
    data = json.loads(matches[-1][0])
    keys = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    if any(k not in data for k in keys):
        raise MediaError("Incomplete loudnorm measurement.")
    return {k: _number(data[k]) for k in keys}


def _run_analysis(args, deadline):
    remaining = int(deadline - time.monotonic())
    if remaining < 1:
        raise MediaError("Audio analysis time budget exhausted.")
    return _run(args, timeout_s=min(180, remaining)).stderr


def _base(ffmpeg):
    return [ffmpeg, "-hide_banner", "-nostdin", "-v", "info", "-nostats",
            "-filter_complex_threads", "2"]


def _peak_limiter(target):
    # Sample limiter is only fallback for unmeasurable input or manual gain
    # without loudnorm; decoded true peaks are still checked separately.
    limit = 10 ** ((target - HEADROOM_DB)/20)
    return f"alimiter=limit={limit:.6f}:level=0:latency=1"


def mix_chains(effects, mix, output_ms, input_count, *, voice="[joineda]", start_sample=0):
    """Build the same numeric-only mix for measurement and finished video.

    ``start_sample`` (48 kHz) is where a range render's voice starts on the
    montage clock: each effect is placed exactly as in the full mix and then
    started at that sample, so fades and offsets are unchanged."""
    voice_volume = "0" if mix["voice_muted"] else f'{mix["voice_gain_db"]}dB'
    chains = [f"{voice}aresample=48000,aformat=channel_layouts=stereo,volume={voice_volume}[voice]"]
    labels = ["[voice]"]
    for i, (_, clip) in enumerate(effects):
        start = clip["start_ms"]
        length = min(clip["duration_ms"], output_ms-start)
        bus = mix.get("buses", {}).get(clip.get("bus", "fx"), {})
        muted = mix["fx_muted"] or clip.get("muted", False) or bus.get("muted", False)
        volume = "0" if muted else f'{clip["gain_db"] + mix["fx_gain_db"] + bus.get("gain_db", 0)}dB'
        offset = clip.get("source_start_ms", 0)
        fade_in, fade_out = clip.get("fade_in_ms", 0), clip.get("fade_out_ms", 0)
        fades = (f"afade=t=in:st=0:d={fade_in/1000:.3f}," if fade_in else "")
        if fade_out:
            fades += f"afade=t=out:st={(length-fade_out)/1000:.3f}:d={fade_out/1000:.3f},"
        chains.append(f"[{input_count+i}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                      f"atrim=start={offset/1000:.3f}:duration={length/1000:.3f},asetpts=PTS-STARTPTS,"
                      f"{fades}volume={volume},adelay={start}:all=1"
                      + (f",atrim=start_sample={start_sample},asetpts=PTS-STARTPTS" if start_sample else "") + f"[fx{i}]")
        labels.append(f"[fx{i}]")
    chains.append("".join(labels) + (f"amix=inputs={len(labels)}:duration=first:dropout_transition=0:normalize=0"
                  if len(labels)>1 else "anull") + "[mixeda]")
    return chains


def prepare_master(ffmpeg, segments, inputs, manual_gains, config, *, effects=(), mix=None):
    """Return bounded internal gain/filter plan plus diagnostic observations.

    Low-signal/short clips do not get automatic boost. Manual gain is added
    *after* automatic clip leveling. No audio track is synthesized when all
    sources are video-only.
    """
    deadline = time.monotonic() + MAX_ANALYSIS_S
    enabled = config["enabled"]
    denoise = enabled and config["denoise"] == "light"
    target = config["target_lufs"]
    peak = config["true_peak_tenths"] / 10
    gains, clips = [], []
    from .project_commands import default_audio_mix
    from .media import asset_input_options
    mix = mix if mix is not None else default_audio_mix()
    mixing = bool(effects) or mix != default_audio_mix()
    output_ms = sum(s.end_ms-s.start_ms for s in segments)
    any_audio = any(has_audio for _, has_audio in inputs) or bool(effects)
    report = {"schema_version": MASTER_VERSION, "settings": dict(config),
              "clips": clips, "baseline": None, "pre_master": None, "effective_target_lufs": None,
              "method": "original", "warnings": []}
    if not any_audio:
        report["method"] = "no-audio"
        return tuple(0 for _ in inputs), False, None, report
    for span, (path, has_audio), manual in zip(segments, inputs, manual_gains):
        duration = (span.end_ms-span.start_ms)/1000
        auto, observed, reason = 0.0, None, "disabled"
        if not has_audio:
            reason = "no-audio"
        elif enabled and config["level_clips"]:
            if duration < 0.4:
                reason = "too-short"
            else:
                log = _run_analysis(_base(ffmpeg) + input_args(path, span) +
                    ["-vn", "-af", clip_chain(0, duration, True, denoise=denoise).removeprefix("[0:a:0]") +
                     ",ebur128=peak=true:framelog=verbose", "-map", "0:a:0", "-f", "null", "-"], deadline)
                observed = _ebu(log)["integrated_lufs"]
                if observed is None or observed < MIN_SIGNAL_LUFS:
                    reason = "low-signal"
                else:
                    auto = round(max(-MAX_GAIN_DB, min(MAX_GAIN_DB, target-observed)), 2)
                    reason = "bounded" if abs(target-observed) > MAX_GAIN_DB else "measured"
        applied = round(auto + manual, 2) if has_audio else 0
        gains.append(applied)
        clips.append({"measured_lufs": observed, "auto_gain_db": auto,
                      "manual_gain_db": manual, "applied_gain_db": applied, "status": reason})
    if not enabled and not any(gains) and not mixing:
        return tuple(gains), False, None, report
    args = _base(ffmpeg)
    for span, (path, _) in zip(segments, inputs):
        args += input_args(path, span)

    for path, _ in effects:
        args += asset_input_options(path) + ["-i", str(path)]

    def assembly_chains(gain_values, clean):
        chains = [clip_chain(i, (span.end_ms-span.start_ms)/1000, has_audio, gain, clean) + f"[a{i}]"
                  for i, (span, (_, has_audio), gain) in enumerate(zip(segments, inputs, gain_values))]
        chains.append("".join(f"[a{i}]" for i in range(len(inputs))) +
                      f"concat=n={len(inputs)}:v=0:a=1[joineda]")
        return chains

    if any(gains) or denoise:
        raw = assembly_chains([0]*len(inputs), False)
        report["baseline"] = _ebu(_run_analysis(args + ["-filter_complex",
            ";".join(raw + ["[joineda]ebur128=peak=true:framelog=verbose[measure]"]),
            "-map", "[measure]", "-vn", "-f", "null", "-"], deadline))
    if not enabled:
        report["method"] = "manual-gain-limiter"
        return tuple(gains), False, _peak_limiter(peak), report
    if any(x["status"] in {"low-signal", "too-short", "bounded"} for x in clips):
        report["warnings"].append("Alcune clip non raggiungono il livello desiderato: gain limitato o segnale non misurabile.")
    chains = assembly_chains(gains, denoise)
    if mixing:
        chains += mix_chains(effects, mix, output_ms, len(inputs))
    measure_label = "[mixeda]" if mixing else "[joineda]"
    internal_peak = peak - HEADROOM_DB
    def first_pass(goal):
        filter_ = f"loudnorm=I={goal}:LRA={LRA_TARGET}:TP={internal_peak:.1f}:print_format=json"
        return _loudnorm_stats(_run_analysis(args + ["-filter_complex",
            ";".join(chains + [f"{measure_label}{filter_}[measure]"]), "-map", "[measure]", "-vn", "-f", "null", "-"], deadline))
    stats = first_pass(target)
    report["pre_master"] = {"integrated_lufs": stats["input_i"], "true_peak_dbtp": stats["input_tp"],
                            "loudness_range_lu": stats["input_lra"]}
    if report["baseline"] is None:
        report["baseline"] = dict(report["pre_master"])
    if stats["input_i"] is None or stats["input_i"] < MIN_SIGNAL_LUFS:
        report["warnings"].append("Mix silenzioso o troppo debole per una normalizzazione affidabile; nessun boost globale.")
        report["method"] = "low-signal-limiter"
        return tuple(gains), denoise, _peak_limiter(peak), report
    effective = round(min(target, stats["input_i"] + MAX_GAIN_DB), 1)
    if effective != target:
        report["warnings"].append("Boost globale limitato a 12 dB; il target potrebbe non essere raggiungibile.")
        stats = first_pass(effective)
    # Strict finite bounds for every FFmpeg option; invalid stats fail closed.
    for key, low, high in (("input_i",-99,0), ("input_tp",-99,99), ("input_lra",0,99),
                           ("input_thresh",-99,0), ("target_offset",-99,99)):
        value = stats[key]
        if value is None or not low <= value <= high:
            raise MediaError("Loudnorm produced invalid measurement.")
    normalizer = (f"loudnorm=I={effective}:LRA={LRA_TARGET}:TP={internal_peak:.1f}:"
                  f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
                  f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
                  f"offset={stats['target_offset']}:linear=true:print_format=none,aresample=48000")
    report["method"] = "two-pass-loudnorm"
    report["effective_target_lufs"] = effective
    return tuple(gains), denoise, normalizer, report


def loudnorm_mode(report: dict | None) -> str:
    """Predicted FFmpeg loudnorm mode of a two-pass plan (documented rule):
    linear only if the source LRA fits the target LRA and the linear gain keeps
    the true peak under the internal ceiling; otherwise FFmpeg falls back to
    dynamic normalization, which a short range cannot reproduce exactly."""
    if not isinstance(report, dict) or report.get("method") != "two-pass-loudnorm":
        return "not_applicable"
    stats, target = report.get("pre_master") or {}, report.get("effective_target_lufs")
    level, peak, spread = (stats.get(k) for k in ("integrated_lufs", "true_peak_dbtp", "loudness_range_lu"))
    ceiling = report["settings"]["true_peak_tenths"] / 10 - HEADROOM_DB
    if None in (level, peak, spread, target):
        return "unknown"
    return "linear" if spread <= LRA_TARGET and peak + (target - level) <= ceiling else "dynamic_fallback"


def measure_render(path: Path, has_audio: bool, report: dict, ffmpeg=None) -> dict:
    """Measure decoded AAC, not predicted/filter-only levels."""
    if not has_audio:
        return {**report, "output": None, "target_status": "no-audio"}
    log = _run(_base(ffmpeg or require_binary("ffmpeg")) +
               ["-protocol_whitelist", "file", "-format_whitelist", "mov", "-i", str(path),
                "-map", "0:a:0", "-vn", "-af", "ebur128=peak=true:framelog=verbose",
                "-f", "null", "-"], timeout_s=180).stderr
    measured = _ebu(log)
    settings = report["settings"]
    peak = measured["true_peak_dbtp"]
    if settings["enabled"]:
        level = measured["integrated_lufs"]
        if level is None:
            status = "unmeasurable"
        elif abs(level-settings["target_lufs"]) <= 1 and peak is not None and peak <= settings["true_peak_tenths"]/10:
            status = "met"
        else:
            status = "outside-target"
        if status != "met":
            report["warnings"].append("Il file AAC misurato non raggiunge entrambi i target; rivedi e ascolta il risultato.")
    else:
        status = "not-requested"
    if peak is not None and peak >= -1:
        report["warnings"].append("Picco reale elevato nel file decodificato; ascolta e riduci il gain se necessario.")
    return {**report, "output": measured, "target_status": status}
