"""Bounded local video inspection and proxy generation for the media library.

Proxy timestamps are for browsing; an original's source clock remains authoritative
for edit commands and final rendering. No arbitrary formats, filters or network URLs.
"""
from __future__ import annotations

import json
import math
import os
from fractions import Fraction
from pathlib import Path

from pausio.media import MediaError, _milliseconds, _run, require_binary

VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".m4v", ".mkv", ".webm"})
MAX_DURATION_MS = 2 * 60 * 60 * 1000
MAX_PIXELS = 4096 * 2160
VIDEO_CODECS = frozenset({"h264", "hevc", "av1", "vp8", "vp9", "mpeg4", "prores"})
AUDIO_CODECS = frozenset({"aac", "opus", "vorbis", "mp3", "flac", "alac", "pcm_s16le", "pcm_s24le", "pcm_s16be", "pcm_s24be"})
# Short-side, long-side, VBV maxrate, buffer, CRF. A profile change bumps version.
PROXY_PROFILES = {"720p": (720, 1280, 2000, 4000, 25), "360p": (360, 640, 800, 1600, 27)}
PROXY_VERSION = 1
_INPUT_FLAGS = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm",
                "-probesize", "10000000", "-analyzeduration", "5000000"]


def inspect_library_video(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise MediaError("Not a supported local video file.")
    try:
        # Restrict demuxers/protocols before opening media (a renamed playlist is not a video).
        try:
            result = _run([require_binary("ffprobe"), "-v", "error", *_INPUT_FLAGS,
                       "-show_entries", "format=format_name,duration:stream=codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,start_time,time_base,duration,sample_rate,channels:stream_disposition=attached_pic:stream_side_data=rotation",
                           "-of", "json", str(path.resolve())], timeout_s=30)
        except MediaError as exc:
            raise MediaError("Local video probe failed or timed out.") from exc
        raw = json.loads(result.stdout)
        streams = raw["streams"]
        video = [s for s in streams if s["codec_type"] == "video"]
        audio = [s for s in streams if s["codec_type"] == "audio"]
        if not (len(streams) <= 8 and len(video) == 1 and len(audio) <= 1):
            raise MediaError("Expected one video and at most one audio track.")
        v = video[0]
        if v.get("disposition", {}).get("attached_pic") or v["codec_name"] not in VIDEO_CODECS:
            raise MediaError("Unsupported video codec or attached picture.")
        w, h = int(v["width"]), int(v["height"])
        if not (2 <= w <= 4096 and 2 <= h <= 4096 and w*h <= MAX_PIXELS):
            raise MediaError("Video exceeds the supported 4K pixel budget.")
        duration = _milliseconds(raw["format"].get("duration")) or _milliseconds(v.get("duration"))
        if duration is None or not 1 <= duration <= MAX_DURATION_MS:
            raise MediaError("Video duration missing or exceeds two hours.")
        # Browser WebM may omit average FPS; use the declared nominal rate
        # only for admission, never synthesize an edit clock from it.
        try:
            fps = Fraction(v["avg_frame_rate"])
        except (KeyError, ValueError, ZeroDivisionError):
            fps = Fraction(v["r_frame_rate"])
        if fps == 0:
            fps = Fraction(v["r_frame_rate"])
        if not 0 < fps <= 120:
            raise MediaError("Frame rate outside supported range (0–120 fps).")
        if audio:
            a = audio[0]
            if (a["codec_name"] not in AUDIO_CODECS or
                    not 1 <= int(a["channels"]) <= 8 or
                    not 8000 <= int(a["sample_rate"]) <= 192000):
                raise MediaError("Unsupported audio codec, channels or sample rate.")
        rotation = next((int(s["rotation"]) for s in v.get("side_data_list", []) if "rotation" in s), 0)
        if rotation % 90:
            raise MediaError("Unsupported display rotation.")
        return {"duration_ms": duration, "width": w, "height": h,
                "display_width": h if rotation % 180 else w,
                "display_height": w if rotation % 180 else h,
                "rotation": rotation, "has_audio": bool(audio),
                "video_codec": v["codec_name"], "avg_frame_rate": v["avg_frame_rate"],
                "r_frame_rate": v.get("r_frame_rate"), "time_base": v.get("time_base"),
                "video_start_time": v.get("start_time"),
                "audio_start_time": audio[0].get("start_time") if audio else None,
                "audio_codec": audio[0]["codec_name"] if audio else None,
                "sample_rate": int(audio[0]["sample_rate"]) if audio else None,
                "channels": int(audio[0]["channels"]) if audio else None}
    except MediaError:
        # Do not publish decoder logs containing private source paths.
        raise
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError) as exc:
        raise MediaError("Invalid or unsupported video stream metadata.") from exc


def proxy_budget(duration_ms: int, profile: str) -> int:
    if profile not in PROXY_PROFILES:
        raise ValueError("Unknown proxy profile.")
    rate = PROXY_PROFILES[profile][2] + 128
    return max(8 * 1024**2, math.ceil(duration_ms * rate / 8 * 1.25) + 2 * 1024**2)


def ffmpeg_identity() -> str:
    return _run([require_binary("ffmpeg"), "-version"], timeout_s=10).stdout.splitlines()[0][:256]


def generate_proxy(source: Path, staged: Path, metadata: dict, profile: str) -> dict:
    """Write only a caller-created private staging path and verify actual output."""
    if profile not in PROXY_PROFILES or staged.suffix != ".mp4":
        raise ValueError("Invalid proxy profile or destination.")
    if source.resolve() == staged.resolve() or staged.is_symlink() or not staged.is_file():
        raise MediaError("Unsafe proxy destination.")
    short, long, rate, buf, crf = PROXY_PROFILES[profile]
    # FFmpeg autorotates phone display matrices before this filter. No upscale,
    # no crop/pad and no forced CFR: preserve the visible source geometry.
    scale = (f"scale=w='min(iw,if(gte(iw,ih),{long},{short}))':"
             f"h='min(ih,if(gte(iw,ih),{short},{long}))':"
             "force_original_aspect_ratio=decrease:force_divisible_by=2")
    try:
        _run([require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error",
              "-y", *_INPUT_FLAGS, "-threads", "2", "-i", str(source),
              "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
              "-map_metadata", "-1", "-map_chapters", "-1",
              "-filter_threads", "2", "-vf", scale, "-fps_mode", "passthrough",
              "-c:v", "libx264", "-threads", "4", "-preset", "veryfast",
              "-crf", str(crf), "-maxrate", f"{rate}k", "-bufsize", f"{buf}k",
              "-pix_fmt", "yuv420p", "-g", "60", "-c:a", "aac", "-b:a", "96k",
              "-movflags", "+faststart", "-fs", str(proxy_budget(metadata["duration_ms"], profile)),
              str(staged)], timeout_s=3600)
    except MediaError as exc:
        raise MediaError("Proxy encoding failed or timed out; original retained.") from exc
    os.chmod(staged, 0o600)
    info = inspect_library_video(staged)
    if (info["video_codec"] != "h264" or info["has_audio"] != metadata["has_audio"] or
            min(info["width"], info["height"]) > short or max(info["width"], info["height"]) > long or
            abs(info["duration_ms"] - metadata["duration_ms"]) > 250):
        raise MediaError("Proxy failed validation (duration, streams or geometry).")
    return info
