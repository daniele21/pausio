"""FFprobe/FFmpeg adapters. Executables are external dependencies, no vendored code."""

from __future__ import annotations

import json
import os
import hashlib
import sys
from array import array
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pausio.captions import ass_document, default_caption_config, validate_caption_config
from pausio.graphic_overlays import compose_graphics_ass
from pausio.split_dashboard import compile_speaker_splits
from pausio.image_overlays import validate_image_overlays
from pausio.video_overlays import validate_video_overlays, VIDEO_EXTENSIONS, MAX_VIDEO_BYTES, MAX_VIDEO_MS
from pausio.domain import Interval
from pausio.visual_fx import motion_filter, prepare_motion_fx
from pausio.visual_transitions import compile_dips
from pausio.preview_window import validate_window, append_window_filters, plan_range, range_window as quantize_range


class MediaError(RuntimeError):
    """Media inspection or processing failed."""


@dataclass(frozen=True, slots=True)
class MediaInfo:
    duration_ms: int
    width: int
    height: int
    has_audio: bool
    video_codec: str
    avg_frame_rate: str

    def as_dict(self) -> dict[str, int | bool | str]:
        return asdict(self)


def require_binary(name: str) -> str:
    exe = shutil.which(name)
    if exe is None:
        raise MediaError(f"{name} not found on PATH; install FFmpeg including ffprobe")
    return exe


def ffmpeg_has_filter(name: str, *, executable: str | None = None) -> bool:
    """Inspect one concrete FFmpeg binary; standalone libass is insufficient."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name):
        raise ValueError("Invalid FFmpeg filter name")
    result = _run([executable or require_binary("ffmpeg"), "-hide_banner", "-filters"], timeout_s=20)
    # FFmpeg's optional T/S/C markers vary between builds: some print
    # "... ass V->V", while macOS ffmpeg-full may print " .. ass V->V"
    # (a blank first marker). Identify exact filter names and pad topology,
    # not descriptions or a fixed count of visible marker characters.
    pattern = re.compile(
        r"^\s*(?:[TSC.]{1,3}\s+)?" + re.escape(name)
        + r"\s+[AVN|]+->[AVN|]+(?:\s|$)"
    )
    return any(pattern.match(line) for line in result.stdout.splitlines())



def select_ffmpeg_for_filter(name: str) -> str | None:
    """Prefer the user's PATH then known Homebrew ffmpeg-full installations.

    ffmpeg-full is keg-only: a plain ffmpeg may win on PATH although its
    libass-capable sibling exists. Never change PATH or search untrusted dirs.
    """
    primary = shutil.which("ffmpeg")
    candidates = [primary] if primary else []
    if sys.platform == "darwin":
        for prefix in ("/opt/homebrew", "/usr/local"):
            candidate = Path(prefix) / "opt" / "ffmpeg-full" / "bin" / "ffmpeg"
            if candidate.is_file() and os.access(candidate, os.X_OK):
                path = str(candidate)
                if path not in candidates:
                    candidates.append(path)
    for executable in candidates:
        try:
            if ffmpeg_has_filter(name, executable=executable):
                return executable
        except MediaError:
            # A broken first candidate must not suppress a working fallback.
            continue
    return None


def _run(args: list[str], timeout_s: int = 120) -> subprocess.CompletedProcess[str]:
    try:
        p = subprocess.run(
            args, capture_output=True, text=True, check=False, timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaError(f"command timed out after {timeout_s}s: {args[0]}") from exc
    except OSError as exc:
        raise MediaError(f"could not start {args[0]}: {exc}") from exc
    if p.returncode:
        raise MediaError(f"{Path(args[0]).name} failed (exit {p.returncode}): {p.stderr[-1500:]}")
    return p


def _milliseconds(value: object) -> int | None:
    try:
        duration = Decimal(str(value))
        if not duration.is_finite() or duration <= 0:
            return None
        return int(duration * 1000)
    except (InvalidOperation, TypeError, ValueError):
        return None


def probe(path: Path) -> MediaInfo:
    if not path.is_file():
        raise MediaError(f"video file not found: {path}")
    p = _run([
        require_binary("ffprobe"), "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ])
    try:
        data = json.loads(p.stdout)
        streams = data["streams"]
        video = next(s for s in streams if s.get("codec_type") == "video")
        audio = any(s.get("codec_type") == "audio" for s in streams)
        duration_ms = _milliseconds(data.get("format", {}).get("duration"))
        if duration_ms is None:
            duration_ms = _milliseconds(video.get("duration"))
        if duration_ms is None:
            raise MediaError("duration missing or invalid in ffprobe response")
        return MediaInfo(
            duration_ms=duration_ms, width=int(video["width"]),
            height=int(video["height"]), has_audio=audio,
            video_codec=str(video.get("codec_name", "unknown")),
            avg_frame_rate=str(video.get("avg_frame_rate", "unknown")),
        )
    except (KeyError, StopIteration, TypeError, ValueError) as exc:
        raise MediaError(f"no valid video stream in {path}: {exc}") from exc


def asset_input_options(path: Path) -> list[str]:
    formats = {".png":"png_pipe,image2", ".jpg":"jpeg_pipe,image2", ".jpeg":"jpeg_pipe,image2",
               ".webp":"webp_pipe,image2", ".wav":"wav", ".mp3":"mp3",
               ".m4a":"mov", ".mp4":"mov", ".mov":"mov", ".aac":"aac", ".flac":"flac", ".ogg":"ogg"}
    if path.suffix.lower() not in formats:
        raise MediaError("Unsupported composition asset format")
    return ["-protocol_whitelist", "file", "-format_whitelist", formats[path.suffix.lower()]]


def probe_image(path: Path, *, restricted=False) -> tuple[int, int]:
    """Bounded local-only preflight for still PIP assets.

    FFmpeg image decoding still handles untrusted content; cap file size,
    pixel dimensions and codec before letting it into a rendering graph.
    """
    from pausio.image_overlays import IMAGE_EXTENSIONS, MAX_IMAGE_BYTES
    if (path.is_symlink() or not path.is_file() or
        path.suffix.lower() not in IMAGE_EXTENSIONS or
        not 0 < path.stat().st_size <= MAX_IMAGE_BYTES):
        raise MediaError("Immagine non valida o troppo grande (max 12 MB).")
    proc = _run([
        require_binary("ffprobe"), "-v", "error", *(asset_input_options(path) if restricted else []), "-probesize", "2000000",
        "-analyzeduration", "1000000", "-show_streams", "-of", "json",
        str(path)
    ], timeout_s=20)
    try:
        streams = json.loads(proc.stdout)["streams"]
        images = [s for s in streams if s.get("codec_type") == "video"]
        if len(images) != 1 or any(s.get("codec_type") == "audio" for s in streams):
            raise MediaError("Serve una sola immagine senza audio.")
        item = images[0]
        codec = item.get("codec_name")
        suffix = path.suffix.lower()
        expected = ("png",) if suffix == ".png" else (
            ("mjpeg",) if suffix in {".jpg", ".jpeg"} else ("webp",)
        )
        if codec not in expected:
            raise MediaError("Formato immagine diverso dall'estensione.")
        width, height = int(item["width"]), int(item["height"])
        if not (32 <= width <= 4096 and 32 <= height <= 4096 and
                width * height <= 12_000_000):
            raise MediaError("Immagine fuori dai limiti 32..4096 px / 12 MP.")
        return width, height
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise MediaError("Impossibile leggere l'immagine importata.") from exc


def probe_broll(path: Path) -> MediaInfo:
    """Bounded local MP4/MOV preflight. Only the video stream is rendered."""
    from fractions import Fraction
    if path.is_symlink() or not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS or not 0 < path.stat().st_size <= MAX_VIDEO_BYTES:
        raise MediaError("Video B-roll non valido (MP4/MOV max 32 MiB).")
    result = _run([require_binary("ffprobe"), "-v", "error", *asset_input_options(path),
                   "-probesize", "2000000", "-analyzeduration", "2000000",
                   "-show_streams", "-show_format", "-of", "json", str(path)], timeout_s=20)
    try:
        data = json.loads(result.stdout)
        streams = data["streams"]
        video = [v for v in streams if v["codec_type"] == "video"]
        if len(video) != 1 or len(streams) > 2 or any(v["codec_type"] not in {"video","audio"} for v in streams):
            raise ValueError()
        v = video[0]
        if v.get("disposition", {}).get("attached_pic") or v["codec_name"] not in {"h264","hevc","mpeg4"}:
            raise ValueError()
        w,h = int(v["width"]),int(v["height"])
        length = _milliseconds(v.get("duration"))
        if length is None or not 400 <= length <= MAX_VIDEO_MS or not (32 <= w <= 1920 and 32 <= h <= 1920 and w*h <= 1920*1080):
            raise ValueError()
        fps = Fraction(v["avg_frame_rate"])
        if not 1 <= fps <= 60:
            raise ValueError()
        return MediaInfo(length,w,h,any(x["codec_type"]=="audio" for x in streams),v["codec_name"],v["avg_frame_rate"])
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
        raise MediaError("B-roll richiede un video H.264/HEVC/MPEG4 fino a 1080p, 60 fps, 60 s.") from exc


def probe_audio(path: Path, *, restricted=False) -> int:
    """Validate an audio-only local FX asset; return duration in integer ms."""
    if not path.is_file() or path.is_symlink():
        raise MediaError("Audio file missing or invalid.")
    p = _run([
        require_binary("ffprobe"), "-v", "error", *(asset_input_options(path) if restricted else []), "-show_streams", "-show_format",
        "-of", "json", str(path),
    ])
    try:
        data = json.loads(p.stdout)
        streams = data["streams"]
        audio = next(s for s in streams if s.get("codec_type") == "audio")
        if restricted and (len(streams) != 1 or not 1 <= int(audio.get("channels", 0)) <= 2
                           or not 8000 <= int(audio.get("sample_rate", 0)) <= 96000):
            raise MediaError("Use one mono/stereo audio stream, 8–96 kHz.")
        if any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
               for s in streams):
            raise MediaError("Choose an audio file without video.")
        duration = (_milliseconds(data.get("format", {}).get("duration"))
                    or _milliseconds(audio.get("duration")))
        if duration is None or not 0 < duration <= 180_000:
            raise MediaError("Audio effects must be between 1 ms and 3 minutes.")
        return duration
    except (KeyError, StopIteration, TypeError, ValueError) as exc:
        raise MediaError("The imported file has no valid audio stream.") from exc


_SILENCE_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SILENCE_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


def parse_silences(log: str, duration_ms: int) -> list[Interval]:
    """Parse FFmpeg silencedetect events, including trailing unclosed silence."""
    events: list[Interval] = []
    start: int | None = None
    for line in log.splitlines():
        match_start = _SILENCE_START.search(line)
        if match_start:
            start = max(0, int(Decimal(match_start.group(1)) * 1000))
        match_end = _SILENCE_END.search(line)
        if match_end:
            end = min(duration_ms, max(0, int(Decimal(match_end.group(1)) * 1000)))
            # Some ffmpeg versions log only the end for a leading silent section.
            beginning = 0 if start is None else start
            if end > beginning:
                events.append(Interval(beginning, end))
            start = None
    if start is not None and start < duration_ms:
        events.append(Interval(start, duration_ms))
    return events


def detect_silences(
    path: Path, duration_ms: int, *, noise_db: int = -35, min_detection_ms: int = 550, restricted_input: bool = False,
) -> list[Interval]:
    """FFmpeg signal-level detection: not a speech recognizer or a VAD."""
    if not -90 <= noise_db <= -5:
        raise ValueError("noise_db must be between -90 and -5")
    if min_detection_ms < 50:
        raise ValueError("min_detection_ms must be >= 50")
    duration_sec = min_detection_ms / 1000
    result = _run([
        require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-v", "info",
        *(["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm"] if restricted_input else []),
        "-i", str(path), "-map", "0:a:0", "-vn",
        "-af", f"silencedetect=noise={noise_db}dB:d={duration_sec:.3f}",
        "-f", "null", "-",
    ], timeout_s=900)
    return parse_silences(result.stderr, duration_ms)


def _ivory_layers_compatible(cues, videos):
    """Allow a full-screen cold open strictly before the first caption."""
    if not videos:
        return True
    if len(videos) != 1 or not cues:
        return False
    _, clip = videos[0]
    return (clip["full_frame"] and clip["start_ms"] == 0
            and clip["duration_ms"] <= min(c["start_ms"] for c in cues))


def render(
    source: Path, output: Path, segments: tuple[Interval, ...], *,
    has_audio: bool, overwrite: bool = False, dry_run: bool = False,
    size: tuple[int, int] = (1080, 1920),
    captions: list[dict] | None = None, caption_style: str = "social",
    caption_config: dict | None = None,
    audio_fx: list[tuple[Path, dict]] | None = None,
    audio_mix: dict | None = None,
    video_fx: list[dict] | None = None,
    video_transitions: list[dict] | None = None,
    graphic_overlays: list[dict] | None = None,
    scene_templates: list[dict] | None = None,
    image_overlays: list[tuple[Path, dict]] | None = None,
    video_overlays: list[tuple[Path, dict]] | None = None,
    output_window: tuple[int, int] | None = None,
    clip_sources: tuple[tuple[Path, bool], ...] | None = None,
    multi_audio: dict | None = None,
    clip_speeds: tuple[int, ...] | None = None,
    clip_mutes: tuple[bool, ...] | None = None,
    clip_gains: tuple[int, ...] | None = None,
    audio_report: dict | None = None,
    range_window: tuple[int, int] | None = None,
    graphic_style: dict | None = None,
    brand_outro: dict | None = None,
    ivory_brand: bool = False,
    range_audio: dict | None = None,
) -> list[str]:
    """Render ordered intervals in one re-encode; preserve aspect ratio with padding.

    No shell execution, destructive overwrite disabled by default. Intended for
    short vertical social content, not frame-accurate preservation of every codec.

    ``range_window=(start_ms, duration_ms)`` (multi-source only) compiles the
    SAME graph for just the KEEP pieces intersecting that window of the rendered
    preview clock (see preview_window.plan_range): only those pieces are
    decoded, output-time layers (captions, graphics, scenes, PIP, B-roll, mix)
    run on the absolute timeline, and audio uses the full-timeline mastering
    plan. Range audio is never measured or reported.
    """
    if not source.is_file():
        raise MediaError(f"source not found: {source}")
    review = clip_sources is not None and size == (360, 640)
    if not review and size not in {(1080, 1920), (540, 960)}:
        raise MediaError("unsupported render size")
    if clip_sources is not None:
        if (not 1 <= len(segments) <= 24 or len(clip_sources) != len(segments)
                or sum(s.end_ms-s.start_ms for s in segments) > 600_000
                or any(s.end_ms-s.start_ms < 100 for s in segments)
                or any(type(a) is not bool for _, a in clip_sources)
                or any(not p.is_file() or p.is_symlink() or p.resolve() == output.resolve() for p, _ in clip_sources)
                ):
            raise MediaError("Invalid multi-source render or unsupported v11 effects.")
        has_audio = any(audio for _, audio in clip_sources) or bool(audio_fx)
    elif multi_audio is not None or clip_gains is not None or audio_report is not None or range_window is not None:
        raise MediaError("Multi-take mastering requires the multi-source renderer.")
    if range_window is not None and (output_window is not None or audio_report is not None):
        raise MediaError("A range render is a bounded preview, never a measured or windowed full render.")
    if source.resolve() == output.resolve():
        raise MediaError("input and output must be different files")
    if output.suffix.lower() != ".mp4":
        raise MediaError("output filename must end in .mp4")
    if output.exists() and not overwrite:
        raise MediaError(f"output exists: {output}; pass --overwrite to replace")
    if audio_fx and (len(audio_fx) > 16 or any(not path.is_file() for path, _ in audio_fx)):
        raise MediaError("Audio effects missing or exceed the 16-track limit.")
    from pausio.project_commands import (default_audio_mix, validate_audio_mix,
                                         default_multi_audio, validate_multi_audio, validate_clip_gain)
    from pausio.audio_master import clip_chain, input_args, prepare_master, measure_render, mix_chains
    master = validate_multi_audio(multi_audio) if multi_audio is not None else default_multi_audio()
    if clip_gains is not None and (not isinstance(clip_gains, tuple) or len(clip_gains) != len(segments)):
        raise MediaError("Invalid multi-source gain list.")
    manual_gains = tuple(validate_clip_gain(g) for g in clip_gains) if clip_gains is not None else (0,) * len(segments)
    if clip_sources is not None and master["enabled"] and output_window is not None:
        raise MediaError("Multi-take mastering measures the complete montage, not a preview window.")
    if clip_sources is not None and any(g and not a for g, (_, a) in zip(manual_gains, clip_sources)):
        raise MediaError("Cannot set gain on a video-only clip.")
    mix = validate_audio_mix(audio_mix) if audio_mix is not None else default_audio_mix()
    if captions is not None and not isinstance(captions, list):
        raise MediaError("captions must be a list or None")
    if graphic_overlays is not None and not isinstance(graphic_overlays, list):
        raise MediaError("graphic_overlays must be a list or None")
    images = image_overlays or []
    videos = video_overlays or []
    if videos and clip_sources is None:
        raise MediaError("Video B-roll requires the multi-source renderer.")
    overlays = [(p,c,False) for p,c in images] + [(p,c,True) for p,c in videos]
    if clip_speeds is not None and (len(clip_speeds) != len(segments) or
            any(type(n) is not int or not 50 <= n <= 400 for n in clip_speeds)):
        raise MediaError("Velocità clip non valida.")
    output_ms = sum(round((s.end_ms - s.start_ms) * 100 / (clip_speeds[i] if clip_speeds else 100))
                    for i, s in enumerate(segments))
    try:
        validate_window(output_window, output_ms)
        if range_window is not None:
            if (type(range_window) is not tuple or len(range_window) != 2
                    or quantize_range(*range_window, output_ms) != range_window):
                raise ValueError("Intervallo di anteprima non quantizzato o fuori dal montaggio.")
            plan = plan_range([s.end_ms - s.start_ms for s in segments], range_window, has_audio=has_audio)
        else:
            plan = None
    except ValueError as exc:
        raise MediaError(str(exc)) from exc
    # Pieces actually decoded: (segment index, clip-local head ms, clip-local end ms).
    pieces = [p[:3] for p in plan["pieces"]] if plan else [(i, 0, s.end_ms - s.start_ms) for i, s in enumerate(segments)]
    frame_offset = plan["frame_offset"] if plan else 0
    sample_offset = plan["sample_offset"] if plan else 0
    try:
        validate_image_overlays([clip for _, clip in images], output_ms)
        validate_video_overlays([clip for _, clip in videos], output_ms)
    except ValueError as exc:
        raise MediaError(str(exc)) from exc
    if clip_sources is not None:
        from pausio.project_commands import _audio_clip, _validate_multi_audio_clips
        _validate_multi_audio_clips([_audio_clip(c, output_ms, multi=True) for _, c in audio_fx or []], output_ms)
        for asset, clip in audio_fx or []:
            if probe_audio(asset, restricted=True) < clip["duration_ms"] + clip.get("source_start_ms", 0):
                raise MediaError("Audio asset shorter than the placement.")
            with asset.open("rb") as data:
                if hashlib.file_digest(data, "sha256").hexdigest() != clip["asset_sha256"]:
                    raise MediaError("Audio asset hash differs.")
    for asset, clip in images:
        if asset.is_symlink() or not asset.is_file():
            raise MediaError("Immagine B-roll mancante o non sicura.")
        probe_image(asset, restricted=clip_sources is not None)
        with asset.open("rb") as data:
            digest = hashlib.file_digest(data, "sha256").hexdigest()
        if digest != clip["asset_sha256"]:
            raise MediaError("Hash dell'immagine B-roll differente; reimporta l'asset.")
    for asset, clip in videos:
        info = probe_broll(asset)
        if clip["source_start_ms"] + clip["duration_ms"] > info.duration_ms:
            raise MediaError("Video B-roll sorgente troppo breve.")
        with asset.open("rb") as data:
            if hashlib.file_digest(data, "sha256").hexdigest() != clip["asset_sha256"]:
                raise MediaError("Hash video B-roll diverso.")
    has_text = bool(captions) or bool(graphic_overlays) or bool(scene_templates)
    # Validate subtitle text/style for both preview and final output.
    render_ffmpeg = require_binary("ffmpeg")
    if has_text:
        compose_graphics_ass(captions or [], graphic_overlays or [],
                             style=caption_style, settings=caption_config,
                             scenes=scene_templates, output_ms=output_ms,
                             graphic_style=graphic_style)
        if not dry_run:
            compatible_ffmpeg = select_ffmpeg_for_filter("ass")
            if compatible_ffmpeg is None:
                executable = render_ffmpeg
                raise MediaError(
                    "Il filtro 'ass' non è disponibile negli eseguibili FFmpeg verificati "
                    "(primo nel PATH: " + executable + "). "
                    "Per imprimere sottotitoli serve una build FFmpeg con libass. "
                    "Su macOS: brew install ffmpeg-full, poi riavvia Pausio. "
                    "Pausio cerca automaticamente la build Homebrew, anche se "
                    "non è la prima nel PATH. Non basta installare libass separatamente."
                )
            render_ffmpeg = compatible_ffmpeg

    gain_plan, denoise, master_filter, diagnostics = manual_gains, "off", None, None
    voice_profile = master.get("voice_profile", "off") if master["enabled"] else "off"
    if clip_sources is not None:
        if dry_run and has_audio and (master["enabled"] or any(manual_gains)):
            raise MediaError("Processed multi-take audio requires real measurements; dry run is unavailable.")
        gain_plan, denoise, master_filter, diagnostics = prepare_master(
            render_ffmpeg, segments, clip_sources, manual_gains, master, effects=audio_fx or [], mix=mix,
            clip_speeds=clip_speeds, clip_mutes=clip_mutes)
        if range_window is not None and isinstance(range_audio, dict):
            # Not a measurement: the plan's method and predicted loudnorm mode,
            # so a range can say when its loudness is only approximate.
            from pausio.audio_master import loudnorm_mode
            range_audio.update(method=diagnostics["method"] if diagnostics else "original",
                               loudnorm=loudnorm_mode(diagnostics))

    c2 = None
    if captions:
        config = validate_caption_config(caption_config if caption_config is not None
                                         else default_caption_config(caption_style))
        if config.get("behavior", config["preset"]) == "compact_vivo":
            c2 = config
    ivory_beats = []
    if c2 and ivory_brand:
        from .avorio import visible_plan
        ivory_beats = visible_plan(
            captions, scenes=scene_templates or (), graphics=graphic_overlays or (),
            images=[clip for _, clip in images], videos=[clip for _, clip in videos],
        )
    ivory = bool(ivory_beats)
    # Process transforms BEFORE concat and captions; this maintains stable
    # subtitle/safe-zone coordinates and source-time mapping.
    try:
        motion_groups = prepare_motion_fx(segments, video_fx)
        transition_fades = compile_dips(segments, video_transitions, speeds=clip_speeds)
    except ValueError as exc:
        raise MediaError(str(exc)) from exc
    components: list[str] = []
    concat_inputs: list[str] = []
    # Multi-source inputs are one per decoded piece; a full render has one
    # complete piece per segment, so `j` is both the input and segment index.
    piece_inputs = [Interval(segments[k].start_ms + head, segments[k].start_ms + tail) for k, head, tail in pieces]
    for j, (i, head, tail) in enumerate(pieces):
        seg = segments[i]
        start, end = seg.start_ms / 1000, seg.end_ms / 1000
        if clip_sources is not None:
            # Per-input accurate seeking: no decode through long preceding takes.
            # Normalize each clip BEFORE concat; 30fps output is frame-quantized.
            # A range piece starts `head` (a whole number of frames) into the clip.
            span = (tail-head)/1000
            speed_pct = clip_speeds[i] if clip_speeds is not None else 100
            out_span = span * 100 / speed_pct if speed_pct != 100 else span
            speed_filter = f"setpts=(PTS-STARTPTS)*{100 / speed_pct:.6f}," if speed_pct != 100 else ""
            chain = (f"[{j}:v:0]{speed_filter}fps=30:start_time=0,"
                     f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                     f"pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,"
                     f"tpad=stop_mode=clone:stop_duration=0.1,trim=duration={out_span:.3f},setpts=PTS-STARTPTS")
            if motion_groups.get(i):
                # Frame windows are relative to the piece start: same frames.
                motions = motion_groups[i]
                if speed_pct != 100:
                    motions = [{**fx, **{k: seg.start_ms + round((fx[k]-seg.start_ms)*100/speed_pct)
                                         for k in ("start_ms", "end_ms")}} for fx in motions]
                chain += "," + motion_filter(motions, seg.start_ms + head, size)
            if transition_fades.get(i):
                # Dip fades are clip-local; evaluate them on the clip clock.
                shift = head * 30 // 1000
                chain += (f",settb=1/30,setpts=PTS+{shift}" if shift else "")
                chain += "".join("," + part for part in transition_fades[i])
                chain += ",setpts=PTS-STARTPTS" if shift else ""
            if plan and plan["pieces"][j][3] > frame_offset:
                # Range: place the piece where the full render's concat puts it.
                chain += f",settb=1/30,setpts=PTS+{plan['pieces'][j][3] - frame_offset}"
            components.append(chain + f"[v{j}]")
        elif motion_groups:
            # Native 30fps vertical source per KEEP. Each zoompan d=1 outputs
            # exactly one frame for each normalized input frame. A no-FX region
            # still needs the same pixel format, geometry and timebase.
            chain = (
                f"[0:v:0]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS,"
                f"fps=30,scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease,"
                f"pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2,setsar=1"
            )
            effect_filter = motion_filter(
                motion_groups.get(i, []), seg.start_ms, size
            )
            chain += ("," + effect_filter if effect_filter else ",format=yuv420p")
            chain += "".join("," + part for part in transition_fades.get(i, []))
            components.append(chain + f"[v{i}]")
        else:
            chain=f"[0:v:0]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS"
            if transition_fades:
                chain+=",format=yuv420p"
                chain+="".join(","+part for part in transition_fades.get(i,[]))
            components.append(chain+f"[v{i}]")
        concat_inputs.append(f"[v{j}]")
        if has_audio:
            if clip_sources is not None:
                delay = plan["pieces"][j][4] - sample_offset if plan else 0
                speed_pct = clip_speeds[i] if clip_speeds is not None else 100
                is_muted = clip_mutes[i] if clip_mutes is not None else False
                components.append(clip_chain(j, (tail-head)/1000, clip_sources[i][1], gain_plan[i], denoise, voice_profile,
                                             speed_pct=speed_pct, muted=is_muted)
                                  + (f",adelay={delay}S:all=1" if delay else "") + f"[a{j}]")
            else:
                components.append(
                    f"[0:a:0]aresample=async=1:first_pts=0,atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{j}]"
                )
            concat_inputs.append(f"[a{j}]")
    piece_count = len(pieces)
    if plan:
        # Pieces already carry their absolute offsets; no second concat whose
        # own rounding could move a cut by a frame or a few samples.
        components.append("".join(f"[v{j}]" for j in range(piece_count))
                          + (f"interleave=nb_inputs={piece_count}" if piece_count > 1 else "null") + "[joinedv]")
        if has_audio:
            components.append("".join(f"[a{j}]" for j in range(piece_count))
                              + (f"amix=inputs={piece_count}:duration=longest:dropout_transition=0:normalize=0"
                                 if piece_count > 1 else "anull") + "[joineda]")
    else:
        components.append(
            f"{''.join(concat_inputs)}concat=n={piece_count}:v=1:a={1 if has_audio else 0}"
            + ("[joinedv][joineda]" if has_audio else "[joinedv]")
        )
    # Output-time effects inside a range: only those audible in the decoded span.
    if plan:
        first_ms = min(frame_offset * 1000 / 30, sample_offset / 48)
        last_ms = plan["window"][0] + plan["window"][1] + plan["post_roll_ms"]
        audible_fx = [(p, c) for p, c in audio_fx or []
                      if c["start_ms"] < last_ms and c["start_ms"] + c["duration_ms"] > first_ms]
    else:
        audible_fx = list(audio_fx or [])
    # B-roll is composed AFTER zoom/crop, but BEFORE subtitles and textual
    # graphics, which remain readable over the PIP. Each image is referenced
    # exclusively by its validated local hash and numeric presentation fields.
    split_scenes = [s for s in scene_templates or []
                    if s["template"] == "dashboard_split"]
    normalized = "[normalv]" if split_scenes else (
        "[pipbase]" if overlays else "[basev]" if has_text else "[outv]")
    components.append(
        "[joinedv]" + (f"settb=1/30,setpts=PTS+{frame_offset}," if frame_offset else "") +
        f"fps=30,scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease,"
        f"pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p"
        + normalized
    )
    if split_scenes:
        speaker = compile_speaker_splits(components, normalized, split_scenes, size)
        last_label = "[pipbase]" if overlays else "[basev]" if has_text else "[outv]"
        components.append(f"{speaker}null{last_label}")
    if overlays:
        last = "[pipbase]"
        for i, (_, clip, is_video) in enumerate(overlays):
            # Input order: original video, sound FX, then image assets.
            input_index = (piece_count + len(audible_fx)) if clip_sources is not None else 1 + len(audio_fx or [])
            input_index += i
            width = max(2, round(size[0]*clip["width_pct"]/100)//2*2)
            height = max(2, round(size[1]*0.58)//2*2)
            start = clip["start_ms"]/1000
            end = (clip["start_ms"]+clip["duration_ms"])/1000
            x = clip["x_pct"]/100
            y = clip["y_pct"]/100
            if is_video:
                if clip["full_frame"]:
                    width,height=size
                    x=y=.5
                offset=clip["source_start_ms"]/1000
                duration=clip["duration_ms"]/1000
                geometry=(f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
                          if clip["full_frame"] else f"scale={width}:{height}:force_original_aspect_ratio=decrease")
                components.append(f"[{input_index}:v:0]trim=start={offset:.3f}:duration={duration:.3f},"
                                  f"setpts=PTS-STARTPTS+{start:.3f}/TB,{geometry},setsar=1,format=rgba[pipimage{i}]")
            else:
                # A looped still starts with the range on the absolute clock.
                components.append(f"[{input_index}:v:0]" + (f"settb=1/30,setpts=PTS+{frame_offset}," if frame_offset else "")
                                  + f"scale={width}:{height}:force_original_aspect_ratio=decrease,format=rgba[pipimage{i}]")
            target = "[basev]" if has_text and i==len(overlays)-1 else (
                "[outv]" if i==len(overlays)-1 else f"[pipstage{i}]"
            )
            components.append(
                f"{last}[pipimage{i}]overlay="
                f"x='(main_w-overlay_w)*{x:.3f}':"
                f"y='(main_h-overlay_h)*{y:.3f}':"
                f"enable='gte(t\\,{start:.3f})*lt(t\\,{end:.3f})':"
                + ("eof_action=pass:shortest=0:repeatlast=0:format=auto" if is_video else "shortest=1:format=auto")
                + (",format=yuv420p" if i==len(overlays)-1 else "")
                + target
            )
            last = target
    ac_fonts = any(s["template"] in ("motion_a", "motion_c") for s in scene_templates or ())
    outro_dir = None

    def make_args(destination: Path, subtitle_file: Path | None = None) -> list[str]:
        filters = list(components)
        if has_text:
            # This name is intentionally created in a private ASCII-only /tmp
            # directory; FFmpeg filtergraphs are not shell commands. Use a
            # placeholder for the dry-run command (nothing is executed).
            path = subtitle_file or Path("/tmp/pausio-ass-preview/captions.ass")
            font_arg = f":fontsdir={path.parent}/acfonts" if ac_fonts else ""
            if c2:
                c2_frames = path.parent / "c2-%06d.png"
                index = (piece_count if clip_sources is not None else 1) + len(audible_fx) + len(overlays)
                filters.append(f"[{index}:v]settb=1/30,setpts=PTS+{frame_offset},"
                               f"scale={size[0]}:{size[1] if ivory else round(size[1]*220/768)},format=rgba[c2ink]")
                y = 0 if ivory else round(size[1]*((520 + (c2["y_pct"]-68)*7.68 - 110)/768))
                filters.append(f"[basev]ass=filename={path.as_posix()}{font_arg}[c2base]")
                filters.append(f"[c2base][c2ink]overlay=0:{y}:eof_action=pass:repeatlast=0[outv]")
            else:
                filters.append(f"[basev]ass=filename={path.as_posix()}{font_arg}[outv]")

        effects = audio_fx or []
        # Even projects with no imported FX can modify the voice level.
        mixing = (bool(effects) or mix != default_audio_mix()) and (has_audio or clip_sources is None)
        if clip_sources is not None:
            effects = audible_fx
        if mixing and clip_sources is not None:
            # Range: effects keep their absolute placement, then start with the range.
            filters.extend(mix_chains(effects, mix, output_ms, piece_count, start_sample=sample_offset,
                                      denoise=denoise, voice_profile=voice_profile))
            final_mix = master_filter or "anull"
            if "smart_mix" in mix:
                from .smart_mix import limiter
                final_mix += "," + limiter(mix["smart_mix"])
            filters.append(f"[mixeda]{final_mix}[outa]")
        elif mixing:
            output_duration = sum(s.end_ms - s.start_ms for s in segments) / 1000
            if has_audio:
                voice_volume = "0" if mix["voice_muted"] else f'{mix["voice_gain_db"]}dB'
                filters.append(
                    "[joineda]aresample=48000,aformat=channel_layouts=stereo,"
                    f"volume={voice_volume}[voice]"
                )
            else:
                filters.append(
                    f"anullsrc=r=48000:cl=stereo,atrim=duration={output_duration:.3f}[voice]"
                )
            labels = ["[voice]"]
            for i, (_, clip) in enumerate(effects):
                start_ms = clip["start_ms"]
                if start_ms >= round(output_duration * 1000):
                    continue
                length = min(clip["duration_ms"], round(output_duration * 1000) - start_ms)
                is_muted = mix["fx_muted"] or clip.get("muted", False)
                volume = "0" if is_muted else f'{clip["gain_db"] + mix["fx_gain_db"]}dB'
                filters.append(
                    f"[{i+1}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                    f"atrim=duration={length/1000:.3f},asetpts=PTS-STARTPTS,"
                    f"volume={volume},adelay={start_ms}:all=1[fx{i}]"
                )
                labels.append(f"[fx{i}]")
            if len(labels) > 1:
                filters.append(
                    f"{''.join(labels)}amix=inputs={len(labels)}:"
                    f"duration=first:dropout_transition=0:normalize=0,"
                    f"alimiter=limit=0.95[outa]"
                )
            else:
                filters.append("[voice]alimiter=limit=0.95[outa]")
        if has_audio and master_filter and not (mixing and clip_sources is not None):
            filters.append(f"[joineda]{master_filter}[outa]")
        args = [render_ffmpeg, "-hide_banner", "-nostdin", "-y"]
        if clip_sources is not None:
            args += ["-filter_complex_threads", "2"]
            for (i, _, _), seg in zip(pieces, piece_inputs):
                args += input_args(clip_sources[i][0], seg)
        else:
            args += ["-i", str(source)]
        for path, _ in effects:
            args.extend((asset_input_options(path) if clip_sources is not None else []) + ["-i", str(path)])
        for path, _ in images:
            args.extend((asset_input_options(path) if clip_sources is not None else []) + ["-loop", "1", "-framerate", "30", "-i", str(path)])
        for path, _ in videos:
            args.extend(asset_input_options(path) + ["-i", str(path)])
        if c2:
            args.extend(["-framerate", "30", "-threads", "1", "-i", str(c2_frames)])
        audio_out = ("[outa]" if mixing or master_filter else "[joineda]") if has_audio or effects else None
        if plan:
            # Exact cut on the rendered preview clock: frames by absolute PTS,
            # audio by 48 kHz sample index relative to the first decoded piece.
            first_ms, length_ms = plan["window"]
            skip = first_ms * 48 - sample_offset
            filters.append(f"[outv]trim=start={first_ms/1000:.1f}:end={(first_ms+length_ms)/1000:.1f},"
                           "setpts=PTS-STARTPTS[rangev]")
            video_label, audio_label = "[rangev]", None
            if audio_out:
                filters.append(f"{audio_out}atrim=start_sample={skip}:end_sample={skip + length_ms * 48},"
                               "asetpts=PTS-STARTPTS[rangea]")
                audio_label = "[rangea]"
        else:
            video_label, audio_label = append_window_filters(filters, output_window, audio_label=audio_out)
        if brand_outro and not plan and output_window is None:
            from .brand_outro import append_card
            try:
                body_ms = sum(
                    round((seg.end_ms - seg.start_ms) * 100 / (clip_speeds[i] if clip_speeds else 100))
                    for i, seg in enumerate(segments))
                video_label, audio_label = append_card(
                    args, filters, brand_outro, size, body_ms, video_label, audio_label, outro_dir,
                    effects=audio_fx or () if clip_sources is not None else (), mix=mix)
            except (OSError, ValueError) as exc:
                raise MediaError(str(exc)) from exc
        args.extend(["-filter_complex", ";".join(filters), "-map", video_label])
        if audio_label:
            args.extend(["-map", audio_label,
                         "-c:a", "aac", "-b:a", "80k" if review else "160k"])
        args.extend([
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28" if review else "22",
            *(["-threads", "4", "-maxrate", "550k" if review else "12M", "-bufsize", "1100k" if review else "24M", "-map_metadata", "-1"] if clip_sources is not None else []),
            "-movflags", "+faststart", str(destination),
        ])
        return args

    if dry_run:
        return make_args(output)

    output.parent.mkdir(parents=True, exist_ok=True)
    # Render to a separate same-filesystem file and publish only after success.
    # A failed encoder cannot corrupt a previous approved export.
    with TemporaryDirectory(prefix=".pausio-", dir=output.parent) as tmp, TemporaryDirectory(
            prefix="pausio-outro-", dir="/tmp") as signature_tmp:
        outro_dir = Path(signature_tmp)
        staged_output = Path(tmp) / "render.mp4"
        if has_text:
            # /tmp exists on macOS and Linux and has no path quoting hazards.
            # The dedicated 0700 directory is removed after FFmpeg returns.
            with TemporaryDirectory(prefix="pausio-ass-", dir="/tmp") as subtitle_tmp:
                subtitle_file = Path(subtitle_tmp) / "captions.ass"
                if c2:
                    from .compact_vivo import stage
                    stop_ms = sum(plan["window"]) if plan else output_ms
                    try:
                        stage(subtitle_file.parent, captions, c2, frame_offset,
                              (stop_ms * 30 + 999)//1000, ivory=ivory, beats=ivory_beats)
                    except (ValueError, OSError) as exc:
                        raise MediaError(f"Rendering C2: {exc}") from exc
                if ac_fonts:
                    folder = subtitle_file.parent / "acfonts"
                    folder.mkdir()
                    for name in ("Inter_700Bold.ttf", "PlusJakartaSans_700Bold.ttf"):
                        shutil.copyfile(Path(__file__).with_name("fonts") / name, folder / name)
                subtitle_file.write_text(
                    compose_graphics_ass([] if c2 else captions or [], graphic_overlays or [],
                                         style=caption_style, settings=caption_config,
                                         scenes=scene_templates, output_ms=output_ms,
                                         graphic_style=graphic_style),
                    encoding="utf-8"
                )
                args = make_args(staged_output, subtitle_file)
                _run(args, timeout_s=300 if output_window or plan else 1200)
        else:
            args = make_args(staged_output)
            _run(args, timeout_s=300 if output_window or plan else 1200)
        verified_report = None
        if plan is None and diagnostics is not None and (audio_report is not None or master["enabled"] or any(manual_gains)):
            verified_report = measure_render(staged_output, has_audio, diagnostics, render_ffmpeg)
        if output.exists() and not overwrite:
            # Another process may have written the destination during rendering.
            raise MediaError(f"output appeared during rendering: {output}")
        staged_output.replace(output)
        if audio_report is not None and verified_report is not None:
            audio_report.clear()
            audio_report.update(verified_report)
    return args



def extract_preview_range(
    source: Path, output: Path, *, start_ms: int, duration_ms: int,
    overwrite: bool = True
) -> list[str]:
    """Extract a bounded interval from a CURRENT FFmpeg preview.

    Source is the already-rendered output-timeline MP4. This preserves all
    captions, B-roll, graphic overlays, fades, audio and video FX exactly as
    approved by that rendering. It does not recompute the edit graph.
    The first full preview must exist before using this fast re-review path.
    """
    if (type(start_ms) is not int or type(duration_ms) is not int or
        start_ms < 0 or not 250 <= duration_ms <= 10_000):
        raise MediaError("Intervallo preview: durata 0,25–10 s e inizio valido.")
    if source.suffix.lower() != ".mp4" or not source.is_file() or source.is_symlink():
        raise MediaError("Anteprima FFmpeg corrente assente.")
    if output.suffix.lower() != ".mp4" or source.resolve() == output.resolve():
        raise MediaError("Destinazione preview breve non valida.")
    if output.exists() and not overwrite:
        raise MediaError("Anteprima breve già presente.")
    # Input seek is efficient for a pre-rendered local MP4. Re-encoding only
    # the requested seconds avoids copying from a non-keyframe offset.
    cmd = [
        require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-y",
        "-ss", f"{start_ms / 1000:.3f}", "-i", str(source),
        "-t", f"{duration_ms / 1000:.3f}",
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
    ]
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pausio-range-", dir=output.parent) as tmp:
        staged = Path(tmp) / "range.mp4"
        args = [*cmd, str(staged)]
        _run(args, timeout_s=180)
        if not staged.exists() or not staged.stat().st_size:
            raise MediaError("Il clip della preview è vuoto.")
        if output.exists() and not overwrite:
            raise MediaError("L'anteprima breve è cambiata durante il render.")
        staged.replace(output)
    return [*cmd, str(output)]


def waveform_envelope(
    source: Path,
    duration_ms: int,
    *,
    has_audio: bool,
    bins: int = 900,
) -> list[int]:
    """A compact 0–1000 peak envelope, indexed over ORIGINAL media time.

    Uses FFmpeg to decode into low-rate mono PCM. Never invents a waveform
    from transcription, and never persists or sends raw audio outside localhost.
    To avoid unbounded processing, media longer than 15 minutes yields an
    actionable failure instead of scanning arbitrarily long streams.
    """
    if not has_audio:
        return []
    if not 1 <= bins <= 1800:
        raise ValueError("bins must be in the range 1..1800")
    if not 0 < duration_ms <= 900_000:
        raise MediaError("Waveform disponibile per video fino a 15 minuti.")
    if not source.is_file():
        raise MediaError(f"source not found: {source}")
    command = [
        require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error",
        "-i", str(source), "-t", f"{duration_ms / 1000:.3f}",
        "-map", "0:a:0", "-vn", "-ac", "1",
        "-af", "aresample=2000:async=1:first_pts=0", "-ar", "2000", "-f", "s16le", "-c:a", "pcm_s16le", "-",
    ]
    # 15 minutes at 2 kHz mono 16-bit PCM = under 4 MB of stdout.
    try:
        result = subprocess.run(
            command, capture_output=True, check=False, timeout=180,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaError("Creazione waveform troppo lenta; prova un video più corto.") from exc
    except OSError as exc:
        raise MediaError(f"Impossibile avviare FFmpeg: {exc}") from exc
    if result.returncode:
        raise MediaError(
            "FFmpeg non riesce a leggere la traccia audio: "
            + result.stderr.decode("utf-8", errors="replace")[-500:]
        )
    if not result.stdout:
        return [0] * bins
    samples = array("h")
    samples.frombytes(result.stdout[:len(result.stdout) // 2 * 2])
    if sys.byteorder != "little":
        samples.byteswap()
    peaks = [0] * bins
    # The envelope follows source duration, even when encoded audio has
    # slightly shorter/longer sample counts.
    expected_samples = max(1, round(duration_ms / 1000 * 2000))
    for position, value in enumerate(samples):
        bucket = min(bins - 1, position * bins // expected_samples)
        peaks[bucket] = max(peaks[bucket], abs(value))
    return [min(1000, round(value * 1000 / 32768)) for value in peaks]
