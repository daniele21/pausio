"""Portable, versioned, deterministic editing instructions for Pausio Studio.

The UI sends *commands*, never an untracked changed timeline. This module
validates and replays every event without FFmpeg, ASR, browser or file access.
A .pausio.json is data, not executable instructions or a source path.
"""

from __future__ import annotations

import copy
import re
import uuid
from dataclasses import dataclass, fields
from typing import Any

from pausio.captions import (
    remap_captions, correct_caption, validate_emphasis, split_caption, merge_captions,
    CAPTION_STYLES, MAX_CAPTION_WORDS, MAX_CAPTIONS, MAX_CAPTION_LENGTH,
    default_caption_config, validate_caption_config
)
from pausio.domain import EditPlan, Interval
from pausio.visual_transitions import compile_dips, MAX_TRANSITIONS
from pausio.graphic_overlays import validate_graphic, validate_graphics
from pausio.video_overlays import validate_video_overlay, validate_video_overlays
from pausio.image_overlays import validate_image_overlay, validate_image_overlays
from pausio.scene_templates import validate_scene, validate_scenes
from pausio.planner import CUT_PRESETS, validate_cut_settings
from pausio.style_profiles import StyleProfileError, validate_applied as validate_style_profile, \
    caption_config as style_caption_config

FORMAT = "pausio.project"
VERSION = 10
MULTI_SOURCE_VERSION = 11
MULTI_SOURCE_MEDIA = {"kind": "multi-source"}
MAX_MULTI_CLIPS = 24
MAX_MULTI_DURATION_MS = 600_000
MULTI_TYPES = frozenset({"clip.add", "clip.replace", "clip.trim", "clip.move", "clip.remove", "clip.audio.gain", "clip.speed.set", "audio.master.configure", "timeline.approve",
                         "clip.split", "caption.sources.set", "caption.correct", "caption.retime",
                         "caption.emphasis.set", "caption.split", "caption.merge", "caption.style", "caption.configure", "caption.clear",
                         "style.profile.apply",
                         "video.transform.add", "video.transform.update", "video.transform.remove",
                         "video.transition.add", "video.transition.update", "video.transition.remove",
                         "scene.template.add", "scene.template.update", "scene.template.remove", "audio.add", "audio.update", "audio.remove", "audio.clip.mix", "audio.mixer.configure", "image.overlay.add", "image.overlay.update", "image.overlay.remove", "graphic.overlay.add", "graphic.overlay.update", "graphic.overlay.remove", "video.overlay.add", "video.overlay.update", "video.overlay.remove"})
PREVIOUS_VERSION = 9
V8_VERSION = 8
V7_VERSION = 7
V6_VERSION = 6
V5_VERSION = 5
V4_VERSION = 4
V3_VERSION = 3
MIGRATION_VERSION = 2
LEGACY_VERSION = 1
MAX_COMMANDS = 2000
MAX_REVISION = 2_147_483_647
MAX_SEGMENTS = 200
_MAX_NAME = 160
_HEX = re.compile(r"^[0-9a-f]{64}$")
_ID = re.compile(r"^[0-9a-f]{32}$")
_TYPES = frozenset({
    "analysis.propose",
    "timeline.replace",
    "segment.update",
    "segment.remove",
    "segment.insert",
    "timeline.restore_suggestion",
    "timeline.keep_all",
    "timeline.approve",
    "caption.set",
    "caption.correct",
    "caption.retime",
    "caption.style",
    "caption.configure",
    "caption.clear",
    "audio.add",
    "audio.update",
    "audio.remove",
    "audio.mixer.configure",
    "audio.clip.mix",
    "image.overlay.add",
    "image.overlay.update",
    "image.overlay.remove",
    "graphic.overlay.add",
    "graphic.overlay.update",
    "graphic.overlay.remove",
    "scene.template.add",
    "scene.template.update",
    "scene.template.remove",
    "video.transform.add",
    "video.transform.update",
    "video.transform.remove",
    "video.transition.add",
    "video.transition.update",
    "video.transition.remove",
})
UI_COMMANDS = frozenset(_TYPES - {"analysis.propose", "timeline.replace"})


class ProjectFormatError(ValueError):
    """Reject malformed, stale or unsupported editing instructions."""


def _object(value: Any, keys: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) != keys:
        raise ProjectFormatError(f"{label}: expected fields {sorted(keys)}")
    return value


def _integer(value: Any, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ProjectFormatError(f"{label}: expected integer milliseconds")
    return value


def _id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ProjectFormatError(f"{label}: expected 32 lowercase hex characters")
    return value


def _validate_media(media: Any) -> dict:
    d = _object(media, {"filename", "sha256", "duration_ms", "has_audio"}, "media")
    filename = d["filename"]
    if (
        not isinstance(filename, str) or not 1 <= len(filename) <= _MAX_NAME
        or "/" in filename or "\\" in filename or filename in {".", ".."}
        or "\x00" in filename
    ):
        raise ProjectFormatError("media.filename must be a safe basename (no path)")
    if not isinstance(d["sha256"], str) or not _HEX.fullmatch(d["sha256"]):
        raise ProjectFormatError("media.sha256 must be a lowercase SHA-256 digest")
    duration = _integer(d["duration_ms"], "media.duration_ms")
    if not 0 < duration <= 172_800_000:
        raise ProjectFormatError("media duration must be between 1 ms and 48 hours")
    if not isinstance(d["has_audio"], bool):
        raise ProjectFormatError("media.has_audio must be boolean")
    return copy.deepcopy(d)


def _segments(raw: Any, duration_ms: int) -> list[dict]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_SEGMENTS:
        raise ProjectFormatError("segments must be a nonempty list (maximum 200)")
    seen = set()
    cleaned = []
    for row in raw:
        s = _object(row, {"id", "start_ms", "end_ms"}, "segment")
        ident = _id(s["id"], "segment.id")
        if ident in seen:
            raise ProjectFormatError("duplicate segment id")
        seen.add(ident)
        start = _integer(s["start_ms"], "start_ms")
        end = _integer(s["end_ms"], "end_ms")
        try:
            Interval(start, end)
        except ValueError as exc:
            raise ProjectFormatError(str(exc)) from exc
        cleaned.append({"id": ident, "start_ms": start, "end_ms": end})
    _check_timeline(cleaned, duration_ms)
    return cleaned


def _check_timeline(rows: list[dict], duration_ms: int) -> None:
    if not 1 <= len(rows) <= MAX_SEGMENTS:
        raise ProjectFormatError("plan must retain 1..200 segments")
    previous = 0
    for s in rows:
        if s["start_ms"] < previous or s["end_ms"] > duration_ms:
            raise ProjectFormatError("segments must be ordered, non-overlapping, and in bounds")
        previous = s["end_ms"]


def _caption_text(value: Any) -> str:
    if (
        not isinstance(value, str) or not value.strip()
        or len(value) > MAX_CAPTION_LENGTH
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
        or any(ch in value for ch in "{}\\")
    ):
        raise ProjectFormatError("Testo sottotitolo non valido (massimo 300 caratteri).")
    return value.strip()


def _keep_word_timing(payload: dict, kind: str) -> bool:
    """Opt-in v2 correction semantics. Absent/false = legacy drop (replay-compatible)."""
    if set(payload) == {"caption_id", "text"}:
        return False
    _object(payload, {"caption_id", "text", "keep_word_timing"}, kind)
    if type(payload["keep_word_timing"]) is not bool:
        raise ProjectFormatError("keep_word_timing: valore vero/falso.")
    return payload["keep_word_timing"]


def _captions(raw: Any, duration_ms: int, *, allow_emphasis: bool = True) -> list[dict]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_CAPTIONS:
        raise ProjectFormatError("I sottotitoli devono essere tra 1 e 500.")
    last_end = 0
    ids = set()
    result = []
    for row in raw:
        if not isinstance(row, dict) or not (
            {"id", "start_ms", "end_ms", "text"} <= set(row)
            <= {"id", "start_ms", "end_ms", "text", "words", "emphasis"}
        ):
            raise ProjectFormatError("caption: campi non validi.")
        cue = row
        ident = _id(cue["id"], "caption.id")
        start = _integer(cue["start_ms"], "caption.start_ms")
        end = _integer(cue["end_ms"], "caption.end_ms")
        if ident in ids or start < last_end or not start < end <= duration_ms:
            raise ProjectFormatError("Sottotitoli sovrapposti, duplicati o fuori dal video.")
        ids.add(ident)
        last_end = end
        caption = {"id": ident, "start_ms": start, "end_ms": end,
                   "text": _caption_text(cue["text"])}
        if "words" in cue:
            words = cue["words"]
            if not isinstance(words, list) or not 1 <= len(words) <= MAX_CAPTION_WORDS:
                raise ProjectFormatError("Allineamento: servono da 1 a 12 parole.")
            verified = []
            prior_end = start
            for raw_word in words:
                word = _object(raw_word, {"text", "start_ms", "end_ms"}, "caption word")
                a = _integer(word["start_ms"], "word.start_ms")
                b = _integer(word["end_ms"], "word.end_ms")
                value = _caption_text(word["text"])
                if not prior_end <= a < b <= end:
                    raise ProjectFormatError("Allineamento parola fuori dal sottotitolo.")
                verified.append({"text": value, "start_ms": a, "end_ms": b})
                prior_end = b
            joined = re.sub(r"\s+([,.;:!?%])", r"\1",
                            " ".join(w["text"] for w in verified))
            if joined != caption["text"]:
                raise ProjectFormatError("Parole allineate diverse dal sottotitolo.")
            caption["words"] = verified
        if "emphasis" in cue:
            if not allow_emphasis:
                raise ProjectFormatError("caption: enfasi disponibile solo nei montaggi v11.")
            # Canonical form: a non-empty sorted index list, absent when empty.
            try:
                emphasis = validate_emphasis(cue["emphasis"], caption["text"])
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            if not emphasis or emphasis != cue["emphasis"]:
                raise ProjectFormatError("Enfasi: indici ordinati e non vuoti.")
            caption["emphasis"] = emphasis
        result.append(caption)
    return result


def _group_captions(kind: str, payload: Any, source_captions: dict, sources: dict) -> dict:
    """v11 ``caption.split`` / ``caption.merge`` on one source's cue list (SP-02).

    split ``{caption_id, at_word, new_caption_id[, split_ms]}``: the cue keeps
    words before ``at_word``; a new cue (``new_caption_id``, unique across all
    sources) takes the rest. merge ``{caption_id, next_caption_id}``: the next
    cue of the *same* source is appended to ``caption_id`` and removed.
    Timing rules live in ``captions.split_caption`` / ``merge_captions``.
    """
    if kind == "caption.split":
        if isinstance(payload, dict) and "split_ms" in payload:
            _object(payload, {"caption_id", "at_word", "new_caption_id", "split_ms"}, kind)
            split_ms = _integer(payload["split_ms"], "split_ms")
        else:
            _object(payload, {"caption_id", "at_word", "new_caption_id"}, kind)
            split_ms = None
        new_id = _id(payload["new_caption_id"], "new_caption_id")
        if any(c["id"] == new_id for cues in source_captions.values() for c in cues):
            raise ProjectFormatError("new_caption_id già usato da un altro sottotitolo.")
        if sum(len(cues) for cues in source_captions.values()) >= MAX_CAPTIONS:
            raise ProjectFormatError("Massimo 500 sottotitoli per montaggio.")
    else:
        _object(payload, {"caption_id", "next_caption_id"}, kind)
        _id(payload["next_caption_id"], "next_caption_id")
    ident = _id(payload["caption_id"], "caption_id")
    sha = next((sha for sha, cues in source_captions.items() if any(c["id"] == ident for c in cues)), None)
    if sha is None:
        raise ProjectFormatError("Sottotitolo non trovato.")
    cues = source_captions[sha]
    index = next(i for i, c in enumerate(cues) if c["id"] == ident)
    try:
        if kind == "caption.split":
            replacement = list(split_caption(cues[index], payload["at_word"], new_id, split_ms))
            updated = cues[:index] + replacement + cues[index + 1:]
        else:
            if index + 1 >= len(cues) or cues[index + 1]["id"] != payload["next_caption_id"]:
                raise ProjectFormatError("Unione: next_caption_id deve essere il sottotitolo successivo della stessa sorgente.")
            updated = cues[:index] + [merge_captions(cues[index], cues[index + 1])] + cues[index + 2:]
    except ValueError as exc:
        raise ProjectFormatError(str(exc)) from exc
    return {**source_captions, sha: _captions(updated, sources[sha]["duration_ms"])}


VOICE_PROFILES = ("off", "clean", "broadcast")
DENOISE_MODES = ("off", "light", "medium", "noisy_room")


def default_multi_audio() -> dict:
    """Old v11 projects retain original audio unless the user opts in."""
    return {"enabled": False, "level_clips": True, "denoise": "off",
            "voice_profile": "off", "target_lufs": -16, "true_peak_tenths": -15}


def validate_multi_audio(raw: Any) -> dict:
    required = set(default_multi_audio()) - {"voice_profile"}
    if (not isinstance(raw, dict) or not required <= set(raw)
            or set(raw) - required - {"voice_profile"}):
        raise ProjectFormatError("Invalid audio.master.configure fields")
    config = {**raw, "voice_profile": raw.get("voice_profile", "off")}
    for key in ("enabled", "level_clips"):
        if type(config[key]) is not bool:
            raise ProjectFormatError(f"{key} must be boolean")
    if not isinstance(config["denoise"], str) or config["denoise"] not in DENOISE_MODES:
        raise ProjectFormatError("denoise must be off, light, medium or noisy_room")
    if not isinstance(config["voice_profile"], str) or config["voice_profile"] not in VOICE_PROFILES:
        raise ProjectFormatError("voice_profile must be off, clean or broadcast")
    for key, low, high in (("target_lufs", -24, -12), ("true_peak_tenths", -30, -10)):
        if type(config[key]) is not int or not low <= config[key] <= high:
            raise ProjectFormatError(f"{key} outside supported range")
    return dict(config)


def validate_clip_gain(value: Any) -> int:
    gain = value
    if type(gain) is not int or not -18 <= gain <= 12:
        raise ProjectFormatError("Gain must be an integer from -18 to +12 dB")
    return gain


def validate_clip_speed(value: Any) -> int:
    if type(value) is not int or not 50 <= value <= 400:
        raise ProjectFormatError("La velocità deve essere un intero tra 50% e 400%.")
    return value


def default_audio_mix() -> dict:
    """Canonical default for old projects without mixer events."""
    return {"voice_gain_db": 0, "voice_muted": False,
            "fx_gain_db": 0, "fx_muted": False}


AUDIO_BUSES = ("music", "riser", "sfx", "voiceover")
_REQUIRED_AUDIO_BUSES = frozenset({"music", "riser", "sfx"})
AUDIO_PLACEMENT_FIELDS = {"outro_music", "bus", "source_start_ms", "fade_in_ms", "fade_out_ms"}
MAX_AUDIO_CLIP_MS = 180_000
MAX_VOICEOVER_CLIP_MS = 600_000


def validate_audio_mix(raw: Any) -> dict:
    required = set(default_audio_mix())
    if not isinstance(raw, dict) or not required <= set(raw) or set(raw) - required - {"buses","smart_mix"}:
        raise ProjectFormatError("Invalid audio mixer fields")
    mix = raw
    if "smart_mix" in mix:
        from .smart_mix import validate
        try:
            validate(mix["smart_mix"])
        except ValueError as exc:
            raise ProjectFormatError(str(exc)) from exc
    if "buses" in mix:
        buses = mix["buses"]
        if (not isinstance(buses, dict) or not _REQUIRED_AUDIO_BUSES <= set(buses)
                or set(buses) - set(AUDIO_BUSES)):
            raise ProjectFormatError("Invalid audio buses fields")
        for bus, params in buses.items():
            _object(params, {"gain_db", "muted"}, bus)
            if type(params["gain_db"]) is not int or not -36 <= params["gain_db"] <= 12 or type(params["muted"]) is not bool:
                raise ProjectFormatError("Invalid audio bus gain/mute")
    for key in ("voice_gain_db", "fx_gain_db"):
        if type(mix[key]) is not int or not -36 <= mix[key] <= 12:
            raise ProjectFormatError(f"{key} must be an integer from -36 to +12 dB")
    for key in ("voice_muted", "fx_muted"):
        if type(mix[key]) is not bool:
            raise ProjectFormatError(f"{key} must be boolean")
    return copy.deepcopy(mix)


def _audio_clip(raw: Any, media_duration: int, *, multi=False) -> dict:
    fields = {"id", "asset_sha256", "filename", "start_ms", "duration_ms", "gain_db"}
    if not isinstance(raw, dict) or not fields <= set(raw) or set(raw) - fields - {"muted"} - (AUDIO_PLACEMENT_FIELDS if multi else set()):
        raise ProjectFormatError("audio clip has missing or unknown fields")
    clip = raw
    ident = _id(clip["id"], "audio clip.id")
    digest = clip["asset_sha256"]
    if not isinstance(digest, str) or not _HEX.fullmatch(digest):
        raise ProjectFormatError("audio asset digest must be SHA-256")
    name = clip["filename"]
    if (not isinstance(name, str) or not 1 <= len(name) <= _MAX_NAME
            or "/" in name or "\\" in name or any(ord(ch) < 32 for ch in name)
            or not name.lower().endswith((".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"))):
        raise ProjectFormatError("audio filename not supported")
    start = _integer(clip["start_ms"], "audio.start_ms")
    length = _integer(clip["duration_ms"], "audio.duration_ms")
    gain = clip["gain_db"]
    bus = clip.get("bus", "fx") if multi else "fx"
    if multi and (not isinstance(bus, str) or bus not in ("fx", *AUDIO_BUSES)):
        raise ProjectFormatError("Invalid audio bus")
    max_len = MAX_VOICEOVER_CLIP_MS if (multi and bus == "voiceover") else MAX_AUDIO_CLIP_MS
    if not 0 <= start < media_duration or not 0 < length <= max_len:
        raise ProjectFormatError("audio effect start/duration outside bounds")
    if type(gain) is not int or not -36 <= gain <= 12:
        raise ProjectFormatError("audio gain_db must be between -36 and 12")
    if "muted" in clip and type(clip["muted"]) is not bool:
        raise ProjectFormatError("audio clip.muted must be boolean")
    result = {
        "id": ident, "asset_sha256": digest, "filename": name,
        "start_ms": start, "duration_ms": length, "gain_db": gain
    }
    if "muted" in clip:
        result["muted"] = clip["muted"]
    if multi:
        offset, fade_in, fade_out = (clip.get(k, 0) for k in ("source_start_ms", "fade_in_ms", "fade_out_ms"))
        if any(type(n) is not int or n < 0 for n in (offset, fade_in, fade_out)) or offset + length > max_len or fade_in + fade_out > length:
            raise ProjectFormatError("Invalid audio source range or fades")
        if "outro_music" in clip:
            from .brand_outro import MUSIC
            if type(clip["outro_music"]) is not bool or (clip["outro_music"] and
                    (bus != "music" or digest not in MUSIC)):
                raise ProjectFormatError("Scegli un tema musicale Moltisanti per l’outro A.")
        result.update({k: clip[k] for k in AUDIO_PLACEMENT_FIELDS if k in clip})
    return result


MAX_VIDEO_FX = 18


def _video_transform(raw: Any, segments: list[dict], duration_ms: int) -> dict:
    """Validate one source-anchored motion event; no FFmpeg expressions allowed."""
    fields = {"id", "segment_id", "start_ms", "end_ms", "kind",
              "start_scale_pct", "end_scale_pct", "anchor_x_pct", "anchor_y_pct"}
    fx = _object(raw, fields, "video transform")
    result = dict(fx)
    _id(fx["id"], "video effect.id")
    _id(fx["segment_id"], "video effect.segment_id")
    segment = next((row for row in segments if row["id"] == fx["segment_id"]), None)
    if segment is None:
        raise ProjectFormatError("Video FX refers to a removed segment")
    start = _integer(fx["start_ms"], "video FX start_ms")
    end = _integer(fx["end_ms"], "video FX end_ms")
    if not (0 <= start < end <= duration_ms and
            segment["start_ms"] <= start and end <= segment["end_ms"]):
        raise ProjectFormatError("Video FX must be inside its source KEEP segment")
    if end - start < 250 or end - start > 60_000:
        raise ProjectFormatError("Video FX must last between 250ms and 60 seconds")
    if type(fx["kind"]) is not str or fx["kind"] not in ("punch", "slow_push", "ease_push", "ratchet", "pulse", "sweep"):
        raise ProjectFormatError("Unsupported video FX kind")
    for key in ("start_scale_pct", "end_scale_pct"):
        value = _integer(fx[key], key)
        if not 100 <= value <= 130:
            raise ProjectFormatError("Video zoom limited to 1.00x-1.30x")
    if fx["kind"] == "ratchet" and end-start < 1200:
        raise ProjectFormatError("Ratchet needs at least 1.2s for three stable steps")
    if fx["kind"] == "pulse" and end-start < 900:
        raise ProjectFormatError("Pulse needs 900ms to rise and return smoothly")
    if fx["kind"] == "sweep" and end-start < 1300:
        raise ProjectFormatError("Sweep needs 1300ms of source KEEP footage")
    if fx["kind"] == "pulse" and fx["start_scale_pct"] != 100:
        raise ProjectFormatError("Pulse must start from 100%; end zoom is its peak")
    if fx["kind"] == "punch" and fx["start_scale_pct"] != fx["end_scale_pct"]:
        raise ProjectFormatError("Punch must have a constant zoom")
    for key in ("anchor_x_pct", "anchor_y_pct"):
        value = _integer(fx[key], key)
        if not 0 <= value <= 100:
            raise ProjectFormatError("Video FX anchor must be 0..100 percent")
    return result


def _validate_video_fx(items: list[dict], segments: list[dict], duration_ms: int) -> None:
    if len(items) > MAX_VIDEO_FX:
        raise ProjectFormatError("Maximum 18 video effects per project")
    unique = set()
    for fx in items:
        _video_transform(fx, segments, duration_ms)
        if fx["id"] in unique:
            raise ProjectFormatError("Duplicate video effect ID")
        unique.add(fx["id"])
    for i, left in enumerate(items):
        for right in items[i + 1:]:
            if (left["segment_id"] == right["segment_id"] and
                    left["start_ms"] < right["end_ms"] and
                    right["start_ms"] < left["end_ms"]):
                raise ProjectFormatError("Overlapping video FX must be resolved before applying")


def _video_transition(raw: Any, segments: list[dict]) -> dict:
    """A dip on a specific ADJACENT original KEEP pair, no A/V overlap."""
    trans = _object(raw, {"id","left_segment_id","right_segment_id",
                          "kind","duration_ms"}, "video transition")
    _id(trans["id"], "transition.id")
    left = _id(trans["left_segment_id"], "transition.left")
    right = _id(trans["right_segment_id"], "transition.right")
    if trans["kind"] != "dip_black" or type(trans["kind"]) is not str:
        raise ProjectFormatError("Unsupported video cut transition")
    duration=_integer(trans["duration_ms"],"transition.duration_ms")
    if not 200<=duration<=600:
        raise ProjectFormatError("Transition must last 200..600 ms")
    pair=next((i for i in range(len(segments)-1)
               if segments[i]["id"]==left and segments[i+1]["id"]==right),None)
    if pair is None:
        raise ProjectFormatError("Transition requires two adjacent KEEP segments")
    return dict(trans)


def _validate_video_transitions(items: list[dict], segments: list[dict]) -> None:
    if len(items)>MAX_TRANSITIONS:
        raise ProjectFormatError("Too many video transitions")
    ids=set()
    pairs=[]
    for item in items:
        row=_video_transition(item,segments)
        if row["id"] in ids:
            raise ProjectFormatError("Duplicate visual transition ID")
        ids.add(row["id"])
        pair=next(i for i in range(len(segments)-1)
                  if segments[i]["id"]==row["left_segment_id"] and
                     segments[i+1]["id"]==row["right_segment_id"])
        pairs.append({"boundary_index":pair,"kind":row["kind"],
                      "duration_ms":row["duration_ms"]})
    try:
        compile_dips(tuple(Interval(s["start_ms"],s["end_ms"]) for s in segments),pairs)
    except ValueError as exc:
        raise ProjectFormatError(str(exc)) from exc


@dataclass(frozen=True)
class ProjectView:
    segments: tuple[dict, ...] = ()
    suggested: tuple[dict, ...] | None = None
    approved: bool = False
    analysis_settings: dict | None = None
    detected_silences: int | None = None
    captions: tuple[dict, ...] = ()
    caption_style: str = "social"
    caption_config: dict | None = None
    audio_clips: tuple[dict, ...] = ()
    audio_mix: dict | None = None
    video_fx: tuple[dict, ...] = ()
    video_transitions: tuple[dict, ...] = ()
    graphic_overlays: tuple[dict, ...] = ()
    image_overlays: tuple[dict, ...] = ()
    video_overlays: tuple[dict, ...] = ()
    scene_templates: tuple[dict, ...] = ()
    clips: tuple[dict, ...] = ()
    multi_audio: dict | None = None
    source_captions: tuple[dict, ...] = ()
    # SP-03: {profile_id, version, overrides, resolved} of the last
    # style.profile.apply (v11 only); None = no profile, legacy behaviour.
    style_profile: dict | None = None


def _validate_multi_audio_clips(items, total):
    if sum(bool(c.get("outro_music")) for c in items) > 1:
        raise ProjectFormatError("Disattiva prima il tema già scelto per l’outro A.")
    if len(items) > 16 or len({row["id"] for row in items}) != len(items):
        raise ProjectFormatError("Massimo 16 tracce audio con ID distinti.")
    if any(row["start_ms"] + row["duration_ms"] > total for row in items):
        raise ProjectFormatError("Traccia audio fuori dalla timeline; modifica prima il suo intervallo.")


def _audio_extent(clips):
    # Keep older v11 projects readable if a speed edit shortened the body.
    # The renderer independently enforces the actual output bound.
    from .timeline_remap import total_output_ms
    return max(total_output_ms(clips), sum(c["end_ms"]-c["start_ms"] for c in clips))


def _replay_multi(commands: tuple[dict, ...]) -> ProjectView:
    """Ordered, repeatable source intervals; output time is derived, never edited."""
    clips: list[dict] = []
    seen: set[str] = set()
    used_clips: set[str] = set()
    sources: dict[str, dict] = {}
    approved = False
    multi_audio = default_multi_audio()
    source_captions: dict[str, list[dict]] = {}
    video_fx: list[dict] = []
    video_transitions: list[dict] = []
    caption_style = "social"
    caption_config = None
    style_profile = None
    scene_templates: list[dict] = []
    audio_clips, image_overlays, graphic_overlays, video_overlays = [], [], [], []
    audio_mix = default_audio_mix()
    for raw in commands:
        cmd = _object(raw, {"id", "type", "payload"}, "command")
        event = _id(cmd["id"], "command.id")
        if event in seen:
            raise ProjectFormatError("duplicate command id")
        seen.add(event)
        kind, payload = cmd["type"], cmd["payload"]
        if not isinstance(kind, str) or kind not in MULTI_TYPES:
            raise ProjectFormatError("unsupported multi-source command")
        if kind == "timeline.approve":
            _object(payload, set(), kind)
            if not clips:
                raise ProjectFormatError("Aggiungi almeno una clip prima di confermare.")
            approved = True
            continue
        if kind == "audio.master.configure":
            multi_audio = validate_multi_audio(payload)
            approved = False
            continue
        if kind == "audio.mixer.configure":
            audio_mix = validate_audio_mix(payload)
            approved = False
            continue
        if kind == "style.profile.apply":
            # Stored resolved tokens are authoritative (never re-read from the
            # built-in registry). Captions take the profile's custom config;
            # later caption.style/configure/sources.set win (last writer).
            try:
                style_profile = validate_style_profile(payload)
            except StyleProfileError as exc:
                raise ProjectFormatError(str(exc)) from exc
            caption_config = style_caption_config(style_profile["resolved"])
            caption_style = caption_config["preset"]
            approved = False
            continue
        if kind.startswith("audio."):
            total = _audio_extent(clips)
            if kind == "audio.add":
                _object(payload, {"clip"}, kind)
                row = _audio_clip(payload["clip"], total, multi=True)
                audio_clips = [*audio_clips, row]
            else:
                fields = {"clip_id"} | ({"start_ms", "gain_db", "duration_ms"} if kind == "audio.update"
                                       else {"gain_db", "muted"} if kind == "audio.clip.mix" else set())
                if kind == "audio.update":
                    if not isinstance(payload, dict) or not fields <= set(payload) or set(payload) - fields - AUDIO_PLACEMENT_FIELDS:
                        raise ProjectFormatError("Invalid audio placement fields")
                else:
                    _object(payload, fields, kind)
                ident = _id(payload["clip_id"], "clip_id")
                if not any(row["id"] == ident for row in audio_clips):
                    raise ProjectFormatError("Asset audio non trovato.")
                if kind == "audio.remove":
                    audio_clips = [row for row in audio_clips if row["id"] != ident]
                else:
                    changes = {k:v for k,v in payload.items() if k != "clip_id"}
                    audio_clips = [_audio_clip({**row, **changes}, total, multi=True) if row["id"] == ident else row for row in audio_clips]
            _validate_multi_audio_clips(audio_clips, total)
            approved = False
            continue
        if kind.startswith("video.overlay."):
            total = sum(c["end_ms"]-c["start_ms"] for c in clips)
            try:
                if kind.endswith(".remove"):
                    _object(payload, {"video_id"}, kind)
                    ident = _id(payload["video_id"], "video_id")
                    if not any(x["id"] == ident for x in video_overlays):
                        raise ProjectFormatError("Video B-roll non trovato.")
                    video_overlays = [x for x in video_overlays if x["id"] != ident]
                else:
                    _object(payload, {"video"}, kind)
                    row = validate_video_overlay(payload["video"], total)
                    if kind.endswith(".add"):
                        video_overlays = [*video_overlays, row]
                    else:
                        if not any(x["id"] == row["id"] for x in video_overlays):
                            raise ProjectFormatError("Video B-roll non trovato.")
                        video_overlays = [row if x["id"] == row["id"] else x for x in video_overlays]
                validate_video_overlays(video_overlays, total)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            approved = False
            continue
        if kind.startswith(("image.overlay.", "graphic.overlay.")):
            total = sum(c["end_ms"]-c["start_ms"] for c in clips)
            is_image = kind.startswith("image.")
            items = image_overlays if is_image else graphic_overlays
            field = "image" if is_image else "graphic"
            segments = [{"id": c["clip_id"], "start_ms": c["start_ms"], "end_ms": c["end_ms"]} for c in clips]
            duration = max((c["source"]["duration_ms"] for c in clips), default=0)
            try:
                if kind.endswith(".remove"):
                    _object(payload, {field+"_id"}, kind)
                    ident = _id(payload[field+"_id"], field+"_id")
                    if not any(row["id"] == ident for row in items):
                        raise ProjectFormatError("Overlay non trovato.")
                    items = [row for row in items if row["id"] != ident]
                else:
                    _object(payload, {field}, kind)
                    row = (validate_image_overlay(payload[field], total) if is_image else
                           validate_graphic(payload[field], segments, duration))
                    if kind.endswith(".add"):
                        items = [*items, row]
                    else:
                        if not any(item["id"] == row["id"] for item in items):
                            raise ProjectFormatError("Overlay non trovato.")
                        items = [row if item["id"] == row["id"] else item for item in items]
                if is_image:
                    validate_image_overlays(items, total)
                    image_overlays = items
                else:
                    validate_graphics(items, segments, duration)
                    graphic_overlays = items
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            approved = False
            continue
        if kind.startswith("scene.template."):
            total = sum(c["end_ms"]-c["start_ms"] for c in clips)
            try:
                if kind.endswith(".remove"):
                    _object(payload, {"scene_id"}, kind)
                    ident = _id(payload["scene_id"], "scene_id")
                    if not any(row["id"] == ident for row in scene_templates):
                        raise ProjectFormatError("Scena non trovata.")
                    updated = [row for row in scene_templates if row["id"] != ident]
                else:
                    _object(payload, {"scene"}, kind)
                    scene = validate_scene(payload["scene"], total, profile_accent=True)
                    if kind.endswith(".add"):
                        updated = [*scene_templates, scene]
                    else:
                        if not any(row["id"] == scene["id"] for row in scene_templates):
                            raise ProjectFormatError("Scena non trovata.")
                        updated = [scene if row["id"] == scene["id"] else row for row in scene_templates]
                validate_scenes(updated, total, profile_accent=True)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            scene_templates = updated
            approved = False
            continue
        if kind.startswith("video."):
            segments = [{"id": c["clip_id"], "start_ms": c["start_ms"], "end_ms": c["end_ms"]} for c in clips]
            duration = max((c["source"]["duration_ms"] for c in clips), default=0)
            is_motion = kind.startswith("video.transform.")
            items = video_fx if is_motion else video_transitions
            field = "effect" if is_motion else "transition"
            if kind.endswith(".remove"):
                _object(payload, {field+"_id"}, kind)
                ident = _id(payload[field+"_id"], field+"_id")
                if not any(row["id"] == ident for row in items):
                    raise ProjectFormatError("Effetto o transizione non trovato.")
                items = [row for row in items if row["id"] != ident]
            else:
                _object(payload, {field}, kind)
                item = (_video_transform(payload[field], segments, duration) if is_motion
                        else _video_transition(payload[field], segments))
                if kind.endswith(".add"):
                    items = [*items, item]
                else:
                    if not any(row["id"] == item["id"] for row in items):
                        raise ProjectFormatError("Effetto o transizione non trovato.")
                    items = [item if row["id"] == item["id"] else row for row in items]
            if is_motion:
                _validate_video_fx(items, segments, duration)
                video_fx = items
            else:
                _validate_video_transitions(items, segments)
                video_transitions = items
            approved = False
            continue
        if kind.startswith("caption."):
            if kind == "caption.sources.set":
                _object(payload, {"sources", "style"}, kind)
                style = payload["style"]
                if style not in CAPTION_STYLES:
                    raise ProjectFormatError("Stile sottotitoli non valido.")
                entries = payload["sources"]
                if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_MULTI_CLIPS:
                    raise ProjectFormatError("Sorgenti sottotitoli non valide.")
                next_captions = {}
                ids = set()
                for entry in entries:
                    _object(entry, {"sha256", "cues"}, kind)
                    sha = entry["sha256"]
                    if not isinstance(sha, str) or sha not in {c["source"]["sha256"] for c in clips} or sha in next_captions:
                        raise ProjectFormatError("Sorgente sottotitoli non attiva o duplicata.")
                    cues = _captions(entry["cues"], sources[sha]["duration_ms"])
                    for cue in cues:
                        if cue["id"] in ids:
                            raise ProjectFormatError("ID sottotitolo duplicato.")
                        ids.add(cue["id"])
                    if len(ids) > MAX_CAPTIONS:
                        raise ProjectFormatError("Massimo 500 sottotitoli per montaggio.")
                    next_captions[sha] = cues
                source_captions = next_captions
                caption_style = style
                caption_config = default_caption_config(style)
            elif kind in {"caption.correct", "caption.retime"}:
                if kind == "caption.correct":
                    keep = _keep_word_timing(payload, kind)
                else:
                    _object(payload, {"caption_id", "start_ms", "end_ms"}, kind)
                ident = _id(payload["caption_id"], "caption_id")
                found = False
                for sha, cues in source_captions.items():
                    if not any(c["id"] == ident for c in cues):
                        continue
                    found = True
                    if kind == "caption.correct":
                        # Legacy payload drops word clocks exactly as before; with
                        # keep_word_timing only 1:1 verified clocks survive
                        # (captions.correct_caption). Emphasis is re-mapped in both.
                        text = _caption_text(payload["text"])
                        updated = [correct_caption(c, text, keep_word_timing=keep) if c["id"] == ident else c
                                   for c in cues]
                    else:
                        # Retime changes the display window, not when words were
                        # spoken: verified word clocks are dropped, emphasis kept.
                        changes = {"start_ms": payload["start_ms"], "end_ms": payload["end_ms"]}
                        updated = [{**{k:v for k,v in c.items() if k != "words"}, **changes}
                                   if c["id"] == ident else c for c in cues]
                    source_captions[sha] = _captions(updated, sources[sha]["duration_ms"])
                    break
                if not found:
                    raise ProjectFormatError("Sottotitolo non trovato.")
            elif kind == "caption.emphasis.set":
                _object(payload, {"caption_id", "word_indexes"}, kind)
                ident = _id(payload["caption_id"], "caption_id")
                sha = next((sha for sha, cues in source_captions.items()
                            if any(c["id"] == ident for c in cues)), None)
                if sha is None:
                    raise ProjectFormatError("Sottotitolo non trovato.")
                updated = []
                for cue in source_captions[sha]:
                    if cue["id"] == ident:
                        try:
                            emphasis = validate_emphasis(payload["word_indexes"], cue["text"])
                        except ValueError as exc:
                            raise ProjectFormatError(str(exc)) from exc
                        cue = {k: v for k, v in cue.items() if k != "emphasis"}
                        if emphasis:
                            cue["emphasis"] = emphasis
                    updated.append(cue)
                source_captions[sha] = _captions(updated, sources[sha]["duration_ms"])
            elif kind in {"caption.split", "caption.merge"}:
                source_captions = _group_captions(kind, payload, source_captions, sources)
            elif kind == "caption.clear":
                _object(payload, set(), kind)
                if not source_captions:
                    raise ProjectFormatError("Nessun sottotitolo da rimuovere.")
                source_captions = {}
            elif kind == "caption.style":
                _object(payload, {"style"}, kind)
                if not source_captions or payload["style"] not in CAPTION_STYLES:
                    raise ProjectFormatError("Stile sottotitoli non disponibile.")
                caption_style = payload["style"]
                caption_config = default_caption_config(caption_style)
            elif kind == "caption.configure":
                _object(payload, {"config"}, kind)
                if not source_captions:
                    raise ProjectFormatError("Genera prima i sottotitoli.")
                try:
                    caption_config = validate_caption_config(payload["config"])
                except ValueError as exc:
                    raise ProjectFormatError(str(exc)) from exc
                caption_style = caption_config["preset"]
            approved = False
            continue
        if kind == "clip.split":
            _object(payload, {"clip_id", "parts"}, kind)
            ident = _id(payload["clip_id"], "clip_id")
            index = next((i for i, c in enumerate(clips) if c["clip_id"] == ident), None)
            if index is None:
                raise ProjectFormatError("Clip non trovata.")
            original = clips[index]
            parts = payload["parts"]
            if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_MULTI_CLIPS - len(clips) + 1:
                raise ProjectFormatError("Troppi intervalli: massimo 24 clip.")
            previous = original["start_ms"]
            replacement = []
            for part in parts:
                _object(part, {"clip_id", "start_ms", "end_ms"}, kind)
                child = _id(part["clip_id"], "clip_id")
                start = _integer(part["start_ms"], "start_ms")
                end = _integer(part["end_ms"], "end_ms")
                if child in used_clips or not previous <= start < end <= original["end_ms"] or end-start < 100:
                    raise ProjectFormatError("Intervalli della proposta non validi.")
                used_clips.add(child)
                previous = end
                replacement.append({**original, "clip_id": child, "start_ms": start, "end_ms": end})
            clips[index:index+1] = replacement
        elif kind in {"clip.add", "clip.replace"}:
            if kind == "clip.replace":
                _object(payload, {"clips"}, kind)
                additions = payload["clips"]
                if not isinstance(additions, list) or not 1 <= len(additions) <= MAX_MULTI_CLIPS:
                    raise ProjectFormatError("Invalid replacement clip list")
                clips = []
            else:
                additions = [payload]
            for addition in additions:
                _object(addition, {"clip_id", "source", "start_ms", "end_ms"}, kind)
                ident = _id(addition["clip_id"], "clip_id")
                if ident in used_clips or len(clips) >= MAX_MULTI_CLIPS:
                    raise ProjectFormatError("duplicate clip or clip limit reached")
                used_clips.add(ident)
                source = _validate_media(addition["source"])
                old = sources.setdefault(source["sha256"], source)
                if any(old[k] != source[k] for k in ("duration_ms", "has_audio")):
                    raise ProjectFormatError("conflicting source metadata")
                clips.append({"clip_id": ident, "source": source,
                              "start_ms": addition["start_ms"], "end_ms": addition["end_ms"]})
        else:
            fields = {"clip_id"} | ({"start_ms", "end_ms"} if kind == "clip.trim" else
                                     {"index"} if kind == "clip.move" else
                                     {"gain_db"} if kind == "clip.audio.gain" else
                                     {"speed_pct"} if kind == "clip.speed.set" else set())
            if kind == "clip.speed.set":
                if not isinstance(payload, dict) or not fields <= set(payload) or set(payload) - fields - {"muted"}:
                    raise ProjectFormatError("Invalid clip.speed.set fields")
            else:
                _object(payload, fields, kind)
            ident = _id(payload["clip_id"], "clip_id")
            index = next((i for i, c in enumerate(clips) if c["clip_id"] == ident), None)
            if index is None:
                raise ProjectFormatError("clip target does not exist")
            if kind == "clip.remove":
                clips.pop(index)
            elif kind == "clip.audio.gain":
                if not clips[index]["source"]["has_audio"]:
                    raise ProjectFormatError("Clip senza audio.")
                clips[index] = {**clips[index], "gain_db": validate_clip_gain(payload["gain_db"])}
            elif kind == "clip.speed.set":
                speed = validate_clip_speed(payload["speed_pct"])
                updated = dict(clips[index])
                if speed == 100:
                    updated.pop("speed_pct", None)
                else:
                    updated["speed_pct"] = speed
                if "muted" in payload:
                    if type(payload["muted"]) is not bool:
                        raise ProjectFormatError("muted must be boolean")
                    if payload["muted"]:
                        updated["muted"] = True
                    else:
                        updated.pop("muted", None)
                clips[index] = updated
            elif kind == "clip.move":
                target = _integer(payload["index"], "index")
                if not 0 <= target < len(clips):
                    raise ProjectFormatError("clip index outside timeline")
                clips.insert(target, clips.pop(index))
            else:
                clips[index] = {**clips[index], "start_ms": payload["start_ms"], "end_ms": payload["end_ms"]}
        total = 0
        for clip in clips:
            start = _integer(clip["start_ms"], "start_ms")
            end = _integer(clip["end_ms"], "end_ms")
            if not 0 <= start < end <= clip["source"]["duration_ms"] or end-start < 100:
                raise ProjectFormatError("Intervallo clip non valido (minimo 100 ms).")
            total += end-start
        if total > MAX_MULTI_DURATION_MS:
            raise ProjectFormatError("Montaggio troppo lungo (massimo 10 minuti).")
        try:
            validate_scenes(scene_templates, total, profile_accent=True)
            validate_image_overlays(image_overlays, total)
            validate_video_overlays(video_overlays, total)
            _validate_multi_audio_clips(audio_clips, _audio_extent(clips))
        except ValueError as exc:
            raise ProjectFormatError("Modifica prima le scene che uscirebbero dalla timeline.") from exc
        # A trim/move/split must not silently drop or re-anchor existing FX.
        segments = [{"id": c["clip_id"], "start_ms": c["start_ms"], "end_ms": c["end_ms"]} for c in clips]
        duration = max((c["source"]["duration_ms"] for c in clips), default=0)
        try:
            _validate_video_fx(video_fx, segments, duration)
            _validate_video_transitions(video_transitions, segments)
            validate_graphics(graphic_overlays, segments, duration)
        except ValueError as exc:
            raise ProjectFormatError("Rimuovi o modifica prima gli effetti video collegati alla clip/taglio.") from exc
        approved = False
    return ProjectView(clips=tuple(copy.deepcopy(clips)), approved=approved, multi_audio=multi_audio,
                       caption_style=caption_style, caption_config=copy.deepcopy(caption_config),
                       style_profile=copy.deepcopy(style_profile),
                       video_fx=tuple(copy.deepcopy(video_fx)), video_transitions=tuple(copy.deepcopy(video_transitions)),
                       scene_templates=tuple(copy.deepcopy(scene_templates)),
                       audio_clips=tuple(copy.deepcopy(audio_clips)), audio_mix=audio_mix,
                       image_overlays=tuple(copy.deepcopy(image_overlays)), video_overlays=tuple(copy.deepcopy(video_overlays)), graphic_overlays=tuple(copy.deepcopy(graphic_overlays)),
                       source_captions=tuple({"sha256": sha, "cues": copy.deepcopy(cues)}
                                             for sha, cues in source_captions.items()))


def output_time(clip, source_ms):
    return clip["output_start_ms"] + round(
        (source_ms - clip["start_ms"]) * 100 / clip.get("speed_pct", 100)
    )


def multi_output_graphics(tape: ProjectTape) -> list[dict]:
    by_clip = {c["clip_id"]: c for c in multi_output_clips(tape)}
    return [{**g, "start_ms": output_time(by_clip[g["segment_id"]], g["start_ms"]),
             "end_ms": output_time(by_clip[g["segment_id"]], g["end_ms"])}
            for g in tape.view.graphic_overlays]


def multi_output_captions(tape: ProjectTape) -> list[dict]:
    """Project source-anchored captions independently for each clip occurrence."""
    if not tape.is_multi_source:
        raise ProjectFormatError("Expected multi-source project")
    by_asset = {entry["sha256"]: entry["cues"] for entry in tape.view.source_captions}
    output = []
    for clip in multi_output_clips(tape):
        offset = clip["output_start_ms"]
        speed = clip.get("speed_pct", 100)
        cues = remap_captions(by_asset.get(clip["source"]["sha256"], []),
                              (Interval(clip["start_ms"], clip["end_ms"]),))
        for cue in cues:
            if speed != 100:
                s = round(cue["start_ms"] * 100 / speed)
                e = max(s + 1, round(cue["end_ms"] * 100 / speed))
                mapped = {**cue, "start_ms": s + offset, "end_ms": e + offset}
                if "words" in cue:
                    mapped["words"] = [{**w, "start_ms": round(w["start_ms"] * 100 / speed) + offset,
                                        "end_ms": max(round(w["start_ms"] * 100 / speed) + 1,
                                                      round(w["end_ms"] * 100 / speed)) + offset}
                                       for w in cue["words"]]
            else:
                mapped = {**cue, "start_ms": cue["start_ms"] + offset,
                          "end_ms": cue["end_ms"] + offset}
                if "words" in cue:
                    mapped["words"] = [{**w, "start_ms": w["start_ms"] + offset,
                                        "end_ms": w["end_ms"] + offset} for w in cue["words"]]
            output.append(mapped)
    return output


def multi_output_clips(tape: ProjectTape) -> list[dict]:
    """Source/output half-open interval mapping for UI and renderer."""
    if not tape.is_multi_source:
        raise ProjectFormatError("Expected multi-source project")
    output = 0
    rows = []
    for clip in tape.view.clips:
        speed = clip.get("speed_pct", 100)
        end = output + round((clip["end_ms"] - clip["start_ms"]) * 100 / speed)
        rows.append({**copy.deepcopy(clip), "output_start_ms": output, "output_end_ms": end})
        output = end
    return rows


def _replay(media: dict, commands: tuple[dict, ...]) -> ProjectView:
    if media == MULTI_SOURCE_MEDIA:
        return _replay_multi(commands)
    duration = media["duration_ms"]
    current: list[dict] = []
    suggestion: list[dict] | None = None
    approved = False
    analysis_settings: dict | None = None
    detected_silences: int | None = None
    captions: list[dict] = []
    caption_style = "social"
    caption_config = default_caption_config()
    audio_clips: list[dict] = []
    audio_mix = default_audio_mix()
    video_fx: list[dict] = []
    video_transitions: list[dict] = []
    graphic_overlays: list[dict] = []
    image_overlays: list[dict] = []
    scene_templates: list[dict] = []
    used_events: set[str] = set()

    for command in commands:
        cmd = _object(command, {"id", "type", "payload"}, "command")
        eid = _id(cmd["id"], "command.id")
        if eid in used_events:
            raise ProjectFormatError("duplicate command id")
        used_events.add(eid)
        kind = cmd["type"]
        if not isinstance(kind, str) or kind not in _TYPES:
            raise ProjectFormatError(f"unknown command type: {kind}")
        payload = cmd["payload"]
        if kind == "analysis.propose":
            legacy_fields = {"segments", "engine", "policy", "noise_db"}
            new_fields = legacy_fields | {"settings", "detected_silences"}
            if not isinstance(payload, dict) or set(payload) not in (legacy_fields, new_fields):
                raise ProjectFormatError("analysis.propose: invalid or incomplete payload")
            if payload["engine"] != "ffmpeg.silencedetect" or payload["policy"] != "ai-natural":
                raise ProjectFormatError("unsupported analysis engine or policy")
            if type(payload["noise_db"]) is not int or not -90 <= payload["noise_db"] <= -5:
                raise ProjectFormatError("noise_db out of bounds")
            if set(payload) == new_fields:
                try:
                    analysis_settings = validate_cut_settings(payload["settings"])
                except ValueError as exc:
                    raise ProjectFormatError(str(exc)) from exc
                if analysis_settings["noise_db"] != payload["noise_db"]:
                    raise ProjectFormatError("analysis noise threshold does not match settings")
                count = payload["detected_silences"]
                if type(count) is not int or not 0 <= count <= 1_000_000:
                    raise ProjectFormatError("detected_silences must be a nonnegative integer")
                detected_silences = count
            else:
                # Legacy proposals omitted full policy parameters.
                settings = {"preset": "custom", **CUT_PRESETS["natural"]}
                settings["noise_db"] = payload["noise_db"]
                if payload["noise_db"] == CUT_PRESETS["natural"]["noise_db"]:
                    settings["preset"] = "natural"
                analysis_settings = settings
                detected_silences = None
            current = _segments(payload["segments"], duration)
            suggestion = copy.deepcopy(current)
            approved = False
        elif kind == "timeline.replace":
            _object(payload, {"segments"}, kind)
            current = _segments(payload["segments"], duration)
            approved = False
        elif kind == "segment.update":
            _object(payload, {"segment_id", "start_ms", "end_ms"}, kind)
            ident = _id(payload["segment_id"], "segment_id")
            start, end = _integer(payload["start_ms"], "start_ms"), _integer(payload["end_ms"], "end_ms")
            if not any(s["id"] == ident for s in current):
                raise ProjectFormatError("segment.update target does not exist")
            current = [
                {**s, "start_ms": start, "end_ms": end} if s["id"] == ident else s
                for s in current
            ]
            _segments(current, duration)
            approved = False
        elif kind == "segment.remove":
            _object(payload, {"segment_id"}, kind)
            ident = _id(payload["segment_id"], "segment_id")
            if not any(s["id"] == ident for s in current):
                raise ProjectFormatError("segment.remove target does not exist")
            current = [s for s in current if s["id"] != ident]
            _check_timeline(current, duration)
            approved = False
        elif kind == "segment.insert":
            _object(payload, {"segment"}, kind)
            row = _segments([payload["segment"]], duration)[0]
            current = sorted([*current, row], key=lambda s: s["start_ms"])
            _segments(current, duration)
            approved = False
        elif kind == "timeline.restore_suggestion":
            _object(payload, set(), kind)
            if suggestion is None:
                raise ProjectFormatError("no analysis suggestion to restore")
            current = copy.deepcopy(suggestion)
            approved = False
        elif kind == "timeline.keep_all":
            _object(payload, set(), kind)
            current = [{"id": eid, "start_ms": 0, "end_ms": duration}]
            approved = False
        elif kind == "timeline.approve":
            _object(payload, set(), kind)
            if not current:
                raise ProjectFormatError("cannot approve an empty timeline")
            approved = True
        elif kind == "caption.set":
            _object(payload, {"cues", "style"}, kind)
            if payload["style"] not in CAPTION_STYLES:
                raise ProjectFormatError("Stile sottotitoli non supportato.")
            captions = _captions(payload["cues"], duration, allow_emphasis=False)
            caption_style = payload["style"]
            caption_config = default_caption_config(caption_style)
            approved = False
        elif kind == "caption.correct":
            keep = _keep_word_timing(payload, kind)
            ident = _id(payload["caption_id"], "caption_id")
            text = _caption_text(payload["text"])
            if not any(c["id"] == ident for c in captions):
                raise ProjectFormatError("Sottotitolo non trovato.")
            if keep:
                # Edited text proves timing only for tokens that map one-to-one
                # to verified ASR words; otherwise the cue becomes untimed.
                captions = _captions([correct_caption(c, text) if c["id"] == ident else c
                                      for c in captions], duration, allow_emphasis=False)
            else:
                # Legacy payload (replay compatibility): once edited, the ASR
                # word text no longer proves timestamps. Invalidate alignment.
                captions = [
                    {**{k:v for k,v in c.items() if k != "words"}, "text": text}
                    if c["id"] == ident else c for c in captions
                ]
            approved = False
        elif kind == "caption.retime":
            _object(payload, {"caption_id", "start_ms", "end_ms"}, kind)
            ident = _id(payload["caption_id"], "caption_id")
            start = _integer(payload["start_ms"], "caption.start_ms")
            end = _integer(payload["end_ms"], "caption.end_ms")
            if not any(c["id"] == ident for c in captions):
                raise ProjectFormatError("Sottotitolo non trovato.")
            # Validate the COMPLETE proposed cue sequence, not just its target:
            # editing one cue must never create overlaps or leave source bounds.
            proposed = [
                {**{k:v for k,v in cue.items() if k != "words"},
                 "start_ms": start, "end_ms": end}
                if cue["id"] == ident else cue for cue in captions
            ]
            captions = _captions(proposed, duration)
            approved = False
        elif kind == "caption.style":
            _object(payload, {"style"}, kind)
            if payload["style"] not in CAPTION_STYLES or not captions:
                raise ProjectFormatError("Stile sottotitoli non disponibile.")
            caption_style = payload["style"]
            caption_config = default_caption_config(caption_style)
            approved = False
        elif kind == "caption.configure":
            _object(payload, {"config"}, kind)
            if not captions:
                raise ProjectFormatError("Genera prima i sottotitoli.")
            try:
                caption_config = validate_caption_config(payload["config"])
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            caption_style = caption_config["preset"]
            approved = False
        elif kind == "caption.clear":
            _object(payload, set(), kind)
            if not captions:
                raise ProjectFormatError("Nessun sottotitolo da rimuovere.")
            captions = []
            approved = False
        elif kind == "audio.add":
            _object(payload, {"clip"}, kind)
            clip = _audio_clip(payload["clip"], duration)
            if len(audio_clips) >= 16 or any(item["id"] == clip["id"] for item in audio_clips):
                raise ProjectFormatError("Maximum 16 audio effects; clip ID must be unique")
            audio_clips.append(clip)
            approved = False
        elif kind == "audio.update":
            _object(payload, {"clip_id", "start_ms", "gain_db"}, kind)
            target = _id(payload["clip_id"], "audio clip.id")
            if not any(item["id"] == target for item in audio_clips):
                raise ProjectFormatError("audio effect not found")
            audio_clips = [
                _audio_clip({**item, "start_ms": payload["start_ms"],
                             "gain_db": payload["gain_db"]}, duration)
                if item["id"] == target else item for item in audio_clips
            ]
            approved = False
        elif kind == "audio.mixer.configure":
            _object(payload, set(default_audio_mix()), kind)
            audio_mix = validate_audio_mix(payload)
            approved = False
        elif kind == "audio.clip.mix":
            _object(payload, {"clip_id", "gain_db", "muted"}, kind)
            target = _id(payload["clip_id"], "audio clip.id")
            if not any(item["id"] == target for item in audio_clips):
                raise ProjectFormatError("audio effect not found")
            if type(payload["muted"]) is not bool:
                raise ProjectFormatError("audio clip.muted must be boolean")
            audio_clips = [
                _audio_clip({**item, "gain_db": payload["gain_db"],
                             "muted": payload["muted"]}, duration)
                if item["id"] == target else item for item in audio_clips
            ]
            approved = False
        elif kind == "video.transition.add":
            _object(payload, {"transition"}, kind)
            row=_video_transition(payload["transition"],current)
            video_transitions=[*video_transitions,row]
            _validate_video_transitions(video_transitions,current)
            approved=False
        elif kind == "video.transition.update":
            _object(payload, {"transition"}, kind)
            row=_video_transition(payload["transition"],current)
            if not any(t["id"]==row["id"] for t in video_transitions):
                raise ProjectFormatError("Video transition to update does not exist")
            video_transitions=[row if t["id"]==row["id"] else t
                               for t in video_transitions]
            _validate_video_transitions(video_transitions,current)
            approved=False
        elif kind == "video.transition.remove":
            _object(payload, {"transition_id"}, kind)
            identity=_id(payload["transition_id"],"transition_id")
            if not any(t["id"]==identity for t in video_transitions):
                raise ProjectFormatError("Transition to remove does not exist")
            video_transitions=[t for t in video_transitions if t["id"]!=identity]
            approved=False
        elif kind == "image.overlay.add":
            _object(payload, {"image"}, kind)
            total = sum(item["end_ms"] - item["start_ms"] for item in current)
            try:
                row = validate_image_overlay(payload["image"], total)
                validate_image_overlays([*image_overlays, row], total)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            image_overlays = [*image_overlays, row]
            approved = False
        elif kind == "image.overlay.update":
            _object(payload, {"image"}, kind)
            total = sum(item["end_ms"] - item["start_ms"] for item in current)
            try:
                row = validate_image_overlay(payload["image"], total)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            if not any(image["id"] == row["id"] for image in image_overlays):
                raise ProjectFormatError("Immagine PIP da aggiornare inesistente.")
            updated = [row if image["id"] == row["id"] else image
                       for image in image_overlays]
            try:
                validate_image_overlays(updated, total)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            image_overlays = updated
            approved = False
        elif kind == "image.overlay.remove":
            _object(payload, {"image_id"}, kind)
            ident = _id(payload["image_id"], "image_id")
            if not any(image["id"] == ident for image in image_overlays):
                raise ProjectFormatError("Immagine PIP da rimuovere inesistente.")
            image_overlays = [image for image in image_overlays if image["id"] != ident]
            approved = False
        elif kind == "graphic.overlay.add":
            _object(payload, {"graphic"}, kind)
            try:
                item = validate_graphic(payload["graphic"], current, duration)
                validate_graphics([*graphic_overlays, item], current, duration)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            graphic_overlays = [*graphic_overlays, item]
            approved = False
        elif kind == "graphic.overlay.update":
            _object(payload, {"graphic"}, kind)
            try:
                item = validate_graphic(payload["graphic"], current, duration)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            if not any(g["id"] == item["id"] for g in graphic_overlays):
                raise ProjectFormatError("Grafica da modificare inesistente.")
            updated = [item if g["id"] == item["id"] else g for g in graphic_overlays]
            try:
                validate_graphics(updated, current, duration)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            graphic_overlays = updated
            approved = False
        elif kind == "graphic.overlay.remove":
            _object(payload, {"graphic_id"}, kind)
            ident = _id(payload["graphic_id"], "graphic_id")
            if not any(g["id"] == ident for g in graphic_overlays):
                raise ProjectFormatError("Grafica da rimuovere inesistente.")
            graphic_overlays = [g for g in graphic_overlays if g["id"] != ident]
            approved = False
        elif kind == "scene.template.add":
            _object(payload, {"scene"}, kind)
            total = sum(item["end_ms"]-item["start_ms"] for item in current)
            try:
                row = validate_scene(payload["scene"], total)
                validate_scenes([*scene_templates, row], total)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            scene_templates = [*scene_templates, row]
            approved = False
        elif kind == "scene.template.update":
            _object(payload, {"scene"}, kind)
            total = sum(item["end_ms"]-item["start_ms"] for item in current)
            try:
                row = validate_scene(payload["scene"], total)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            if not any(scene["id"] == row["id"] for scene in scene_templates):
                raise ProjectFormatError("Scena da aggiornare inesistente.")
            updated = [row if scene["id"] == row["id"] else scene
                       for scene in scene_templates]
            try:
                validate_scenes(updated, total)
            except ValueError as exc:
                raise ProjectFormatError(str(exc)) from exc
            scene_templates = updated
            approved = False
        elif kind == "scene.template.remove":
            _object(payload, {"scene_id"}, kind)
            identity = _id(payload["scene_id"], "scene_id")
            if not any(scene["id"] == identity for scene in scene_templates):
                raise ProjectFormatError("Scena da rimuovere inesistente.")
            scene_templates = [scene for scene in scene_templates
                               if scene["id"] != identity]
            approved = False
        elif kind == "video.transform.add":
            _object(payload, {"effect"}, kind)
            effect = _video_transform(payload["effect"], current, duration)
            video_fx = [*video_fx, effect]
            _validate_video_fx(video_fx, current, duration)
            approved = False
        elif kind == "video.transform.update":
            _object(payload, {"effect"}, kind)
            effect = _video_transform(payload["effect"], current, duration)
            if not any(row["id"] == effect["id"] for row in video_fx):
                raise ProjectFormatError("Video FX to update does not exist")
            video_fx = [effect if row["id"] == effect["id"] else row for row in video_fx]
            _validate_video_fx(video_fx, current, duration)
            approved = False
        elif kind == "video.transform.remove":
            _object(payload, {"effect_id"}, kind)
            ident = _id(payload["effect_id"], "video effect_id")
            if not any(row["id"] == ident for row in video_fx):
                raise ProjectFormatError("Video FX to remove does not exist")
            video_fx = [row for row in video_fx if row["id"] != ident]
            approved = False
        elif kind == "audio.remove":
            _object(payload, {"clip_id"}, kind)
            target = _id(payload["clip_id"], "audio clip.id")
            if not any(item["id"] == target for item in audio_clips):
                raise ProjectFormatError("audio effect not found")
            audio_clips = [item for item in audio_clips if item["id"] != target]
            approved = False

    _validate_video_fx(video_fx, current, duration)
    _validate_video_transitions(video_transitions,current)
    try:
        validate_scenes(scene_templates, sum(row["end_ms"]-row["start_ms"]
                                            for row in current))
        validate_graphics(graphic_overlays, current, duration)
        if current:
            validate_image_overlays(
                image_overlays,
                sum(row["end_ms"]-row["start_ms"] for row in current)
            )
        elif image_overlays:
            raise ValueError("Immagine PIP senza segmenti mantenuti.")
    except ValueError as exc:
        raise ProjectFormatError(str(exc)) from exc
    return ProjectView(
        segments=tuple(copy.deepcopy(current)),
        suggested=tuple(copy.deepcopy(suggestion)) if suggestion is not None else None,
        approved=approved,
        analysis_settings=copy.deepcopy(analysis_settings),
        detected_silences=detected_silences,
        captions=tuple(copy.deepcopy(captions)),
        caption_style=caption_style,
        caption_config=copy.deepcopy(caption_config),
        audio_clips=tuple(copy.deepcopy(audio_clips)),
        audio_mix=copy.deepcopy(audio_mix),
        video_fx=tuple(copy.deepcopy(video_fx)),
        video_transitions=tuple(copy.deepcopy(video_transitions)),
        graphic_overlays=tuple(copy.deepcopy(graphic_overlays)),
        image_overlays=tuple(copy.deepcopy(image_overlays)),
        scene_templates=tuple(copy.deepcopy(scene_templates)),
    )


def _check_sound_edit(before: ProjectView, after: ProjectView) -> None:
    """Sound design may change the mix and placements, and invalidate approval."""
    changed = [
        f.name for f in fields(ProjectView)
        if f.name not in {"audio_clips", "audio_mix", "approved"}
        and getattr(before, f.name) != getattr(after, f.name)
    ]
    if changed or (after.approved and not before.approved):
        raise ProjectFormatError("Modifica audio bloccata: " + ", ".join(changed or ["approved"]))


class ProjectTape:
    """Event history + active cursor; redo tail is preserved in exported v2 projects.

    Undo/redo are structured history operations. Moving the cursor never rewrites
    an existing event, while a new edit after undo forks and discards only the
    inactive redo tail. Revision is a monotonic concurrency token independent
    of command count and cursor.
    """

    def __init__(
        self,
        media: dict,
        commands: list[dict] | tuple[dict, ...] = (),
        *,
        history_cursor: int | None = None,
        revision: int | None = None,
    ) -> None:
        self.is_multi_source = media == MULTI_SOURCE_MEDIA
        self.media = copy.deepcopy(MULTI_SOURCE_MEDIA) if self.is_multi_source else _validate_media(media)
        if not isinstance(commands, (list, tuple)) or len(commands) > MAX_COMMANDS:
            raise ProjectFormatError(f"commands must be an array of at most {MAX_COMMANDS}")
        self.commands = tuple(copy.deepcopy(list(commands)))
        cursor = len(self.commands) if history_cursor is None else history_cursor
        if type(cursor) is not int or not 0 <= cursor <= len(self.commands):
            raise ProjectFormatError("history_cursor must be inside the command history")
        rev = len(self.commands) if revision is None else revision
        if type(rev) is not int or not len(self.commands) <= rev <= MAX_REVISION:
            raise ProjectFormatError("revision must be monotonic and >= command count")
        # Validate the entire redo tail as well as the active prefix, even if
        # a damaged event is currently invisible on the timeline.
        _replay(self.media, self.commands)
        self.history_cursor = cursor
        self.revision = rev
        self.view = _replay(self.media, self.commands[:cursor])

    @property
    def can_undo(self) -> bool:
        return self.history_cursor > 0

    @property
    def can_redo(self) -> bool:
        return self.history_cursor < len(self.commands)

    @property
    def active_command(self) -> dict | None:
        if self.history_cursor == 0:
            return None
        return copy.deepcopy(self.commands[self.history_cursor - 1])

    def _move(self, target: int) -> ProjectTape:
        if self.revision >= MAX_REVISION:
            raise ProjectFormatError("project revision limit reached")
        return ProjectTape(
            self.media, self.commands,
            history_cursor=target, revision=self.revision + 1,
        )

    def undo(self) -> ProjectTape:
        if not self.can_undo:
            raise ProjectFormatError("non ci sono altre modifiche da annullare")
        return self._move(self.history_cursor - 1)

    def redo(self) -> ProjectTape:
        if not self.can_redo:
            raise ProjectFormatError("non ci sono altre modifiche da ripristinare")
        return self._move(self.history_cursor + 1)

    def append(self, kind: str, payload: dict, *, event_id: str | None = None) -> ProjectTape:
        if self.history_cursor >= MAX_COMMANDS or self.revision >= MAX_REVISION:
            raise ProjectFormatError("command history limit reached; create a new project")
        if not isinstance(kind, str) or kind not in (MULTI_TYPES if self.is_multi_source else _TYPES):
            raise ProjectFormatError(f"unsupported command type: {kind}")
        if not isinstance(payload, dict):
            raise ProjectFormatError("command payload must be an object")
        new_commands = (
            *self.commands[:self.history_cursor],
            {"id": event_id or uuid.uuid4().hex, "type": kind,
             "payload": copy.deepcopy(payload)},
        )
        candidate = ProjectTape(
            self.media, new_commands,
            history_cursor=len(new_commands), revision=self.revision + 1,
        )
        if kind in {"audio.add", "audio.update", "audio.remove", "audio.clip.mix", "audio.mixer.configure"}:
            _check_sound_edit(self.view, candidate.view)
        return candidate

    def edit_plan(self, source: str) -> EditPlan | None:
        if self.is_multi_source:
            raise ProjectFormatError("Multi-source projects require original-source clip mapping")
        if not self.view.segments:
            return None
        return EditPlan(
            source=source,
            source_duration_ms=self.media["duration_ms"],
            has_audio=self.media["has_audio"],
            segments=tuple(Interval(s["start_ms"], s["end_ms"]) for s in self.view.segments),
        )

    def as_dict(self) -> dict:
        return {
            "format": FORMAT,
            "schema_version": MULTI_SOURCE_VERSION if self.is_multi_source else VERSION,
            "media": copy.deepcopy(self.media),
            "commands": copy.deepcopy(list(self.commands)),
            "history_cursor": self.history_cursor,
            "revision": self.revision,
        }

    @classmethod
    def from_dict(cls, document: Any) -> ProjectTape:
        if not isinstance(document, dict) or document.get("format") != FORMAT:
            raise ProjectFormatError("unsupported project format")
        version = document.get("schema_version")
        if type(version) is not int:
            raise ProjectFormatError("project schema_version must be an integer")
        if version == MULTI_SOURCE_VERSION:
            obj = _object(document, {"format", "schema_version", "media", "commands", "history_cursor", "revision"}, "project")
            if obj["media"] != MULTI_SOURCE_MEDIA:
                raise ProjectFormatError("v11 requires multi-source media mode")
            return cls(obj["media"], obj["commands"], history_cursor=obj["history_cursor"], revision=obj["revision"])
        if document.get("media") == MULTI_SOURCE_MEDIA:
            raise ProjectFormatError("multi-source projects require schema v11")
        if version == LEGACY_VERSION:
            obj = _object(
                document, {"format", "schema_version", "media", "commands"}, "legacy project"
            )
            # V1 files are intentionally read-only inputs; exporting always
            # upgrades to V2 with cursor at the end and preserved event IDs.
            return cls(obj["media"], obj["commands"])
        if version in (MIGRATION_VERSION, V3_VERSION, V4_VERSION, V5_VERSION, V6_VERSION, V7_VERSION, V8_VERSION, PREVIOUS_VERSION, VERSION):
            obj = _object(
                document,
                {"format", "schema_version", "media", "commands",
                 "history_cursor", "revision"},
                "project",
            )
            return cls(
                obj["media"], obj["commands"],
                history_cursor=obj["history_cursor"], revision=obj["revision"],
            )
        raise ProjectFormatError("unsupported project format or schema version")

    def require_media(self, *, sha256: str, duration_ms: int, has_audio: bool) -> None:
        if self.is_multi_source:
            raise ProjectFormatError("Apri un progetto multi-sorgente dalla libreria sessioni.")
        if (
            self.media["sha256"] != sha256
            or self.media["duration_ms"] != duration_ms
            or self.media["has_audio"] != has_audio
        ):
            raise ProjectFormatError(
                "Il progetto si riferisce a un altro video: importa il file originale corretto."
            )
