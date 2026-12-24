"""Discoverable payload descriptors for the v11 multi-take agent edit allowlist.

A declaration only: the authoritative checks stay in ``project_commands`` (pure
reducer), ``studio_library.SessionStudio.edit_tape`` (asset-id resolution and
caption generation) and ``montage_access`` (scope and consent). Bounds below
are imported from those validators where a constant exists. Every example is
replayed through the real staging handler in ``tests/test_montage_command_catalog.py``;
a descriptor that drifts from the reducer fails that test.

Clocks: ``source`` = integer ms inside the original take (half-open
[start, end)); ``output`` = integer ms on the edited montage timeline (derived
from clip order); ``asset`` = offset inside a composition asset (music, B-roll);
``none`` = no timestamps. Output time shifts after any clip trim/move/split.
"""
from __future__ import annotations

import copy
from typing import Any

from .captions import (CAPTION_BEHAVIORS, CAPTION_CONFIG_RANGES, CAPTION_FONTS, CAPTION_STYLES, CAPTION_WEIGHTS,
                       EMPHASIS_READABLE_MAX, MAX_CAPTION_LENGTH, MAX_CAPTION_WORDS, MAX_CAPTIONS,
                       MAX_EMPHASIS_PER_CUE, MIN_CAPTION_PART_MS)
from . import style_profiles
from .graphic_overlays import ANIMATIONS, KINDS, MAX_GRAPHICS
from . import graphic_compositions as gc
from .image_overlays import MAX_IMAGE_OVERLAYS
from .montage_access import MAX_BATCH_BYTES, MAX_BATCH_EDITS, MONTAGE_EDIT_TYPES
from .project_commands import AUDIO_BUSES, MAX_MULTI_CLIPS, MAX_MULTI_DURATION_MS, MAX_VIDEO_FX
from .scene_templates import MAX_SCENES, TEMPLATES
from .video_overlays import MAX_VIDEO_MS, MAX_VIDEO_OVERLAYS
from .visual_transitions import MAX_TRANSITIONS

# Bump when descriptor shape or capability report keys change incompatibly.
CAPABILITIES_PROTOCOL = "pausio.capabilities/2"
DESCRIPTOR_PAGE_SIZE = 8
MAX_LOOKUP_TYPES = 8

# Placeholder identifiers used by examples; real values come from
# pausio_list_takes / pausio_get_montage. Never send these literally.
EXAMPLE = {
    "take_a": "a" * 64, "take_b": "b" * 64, "clip_1": "1" * 32, "clip_2": "2" * 32,
    "new_clip": "3" * 32, "part_1": "8" * 32, "part_2": "9" * 32, "caption": "c" * 32,
    "audio_asset": "d" * 64, "audio_clip": "d" * 32, "image_asset": "e" * 64, "image": "e" * 32,
    "video_asset": "f" * 64, "video": "f" * 32, "graphic": "4" * 32, "scene": "5" * 32,
    "effect": "6" * 32, "transition": "7" * 32, "transcript": "0" * 64,
    "caption_2": "b" * 32, "new_caption": "a" * 32,
}

# Preconditions an example assumes. Clients read real IDs before writing.
REQUIREMENTS = {
    "timeline_clips": "Two clips exist: clip 1… = take a… source 0–4000 ms, clip 2… = take b… source 1000–5000 ms (output 0–8000 ms).",
    "captions": "Source captions exist for take a…: cue c… \"Ciao a tutti\" at source 500–1500 ms and cue b… "
                "\"benvenuti\" at 1600–2400 ms, both with verified word timing.",
    "audio_clip": "Audio placement d… exists (asset d…, output 1000–3000 ms).",
    "image_overlay": "Image overlay e… exists.", "video_overlay": "Video overlay f… exists.",
    "graphic_overlay": "Graphic 4… exists on clip 1….", "scene_template": "Scene 5… exists.",
    "graphic_composition": "Composition b2b2… (the process_flow example) exists.",
    "video_transform": "Video transform 6… exists on clip 1….",
    "video_transition": "Transition 7… exists between clip 1… and clip 2….",
    "redo_available": "The previous edit was undone.",
    "cached_transcripts": "Every active audio take has a cached transcript (cache_key from pausio_list_takes).",
}

# Consent flags are requirements the server enforces per command; they say
# nothing about whether the current grant includes them.
CONSENTS = {
    "take_in_grant": "asset_id must be a take authorized by the Studio grant.",
    "text": "Studio grant must include text access.",
    "composition_asset": "asset_sha256 / target placement must use a composition asset consented in Studio.",
    "all_audio_assets": "Every existing audio placement must use a consented composition asset.",
    "history_scope": "Undo/redo is rejected if it changes text objects without text access or asset rows without composition consent.",
}

_ID = {"type": "string", "pattern": "^[0-9a-f]{32}$"}
_SHA = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
_HEX_COLOR = {"type": "string", "pattern": "^#[0-9A-F]{6}$"}
_BOOL = {"type": "boolean"}


def _ms(clock: str, minimum: int = 0, maximum: int | None = None, unit: str = "ms") -> dict:
    out = {"type": "integer", "minimum": minimum, "x-unit": unit, "x-clock": clock}
    if maximum is not None:
        out["maximum"] = maximum
    return out


def _int(minimum: int, maximum: int, unit: str) -> dict:
    return {"type": "integer", "minimum": minimum, "maximum": maximum, "x-unit": unit}


def _obj(required: dict, optional: dict | None = None) -> dict:
    return {"type": "object", "properties": {**required, **(optional or {})},
            "required": list(required), "additionalProperties": False}


def _ref(ident: str = "id") -> dict:
    return {**_ID, "description": f"Existing {ident}; read it from pausio_get_montage."}


def _filename(*suffixes: str) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": 160,
            "description": "Safe basename (no path) ending in " + "/".join(suffixes)}


_CLIP_ROW = _obj({"asset_id": {**_SHA, "description": "Authorized take SHA-256"},
                  "start_ms": _ms("source"), "end_ms": _ms("source")},
                 {"clip_id": {**_ID, "description": "Optional new unique clip ID; generated if absent"}})
_AUDIO_ROW = _obj(
    {"id": _ID, "asset_sha256": _SHA, "filename": _filename(".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"),
     "start_ms": _ms("output"), "duration_ms": _ms("none", 1, 180_000), "gain_db": _int(-36, 12, "dB")},
    {"muted": _BOOL, "bus": {"type": "string", "enum": ["fx", *AUDIO_BUSES]},
     "source_start_ms": _ms("asset"), "fade_in_ms": _ms("none"), "fade_out_ms": _ms("none")})
_IMAGE_FIELDS = {"id": _ID, "asset_sha256": _SHA, "start_ms": _ms("output"),
                 "duration_ms": _ms("none", 400, 12_000), "x_pct": _int(0, 100, "percent"),
                 "y_pct": _int(0, 100, "percent"), "width_pct": _int(20, 70, "percent")}
_IMAGE_ROW = _obj({**_IMAGE_FIELDS, "filename": _filename(".png", ".jpg", ".jpeg", ".webp")})
_VIDEO_ROW = _obj({**_IMAGE_FIELDS, "filename": _filename(".mp4", ".mov"),
                   "source_start_ms": _ms("asset", 0, MAX_VIDEO_MS), "full_frame": _BOOL})
_GRAPHIC_ROW = _obj(
    {"id": _ID, "segment_id": {**_ID, "description": "clip_id the graphic is anchored to"},
     "start_ms": _ms("source"), "end_ms": _ms("source"),
     "text": {"type": "string", "minLength": 1, "maxLength": 100}, "kind": {"type": "string", "enum": sorted(KINDS)},
     "animation": {"type": "string", "enum": sorted(ANIMATIONS)}, "x_pct": _int(15, 85, "percent"),
     "y_pct": _int(8, 62, "percent"), "font_size": _int(36, 104, "px@1080x1920"), "color": _HEX_COLOR})
_WORD_INDEX = {"type": "integer", "minimum": 0, "x-unit": "word index",
               "description": "0-based index of a whitespace-separated word of the cue text"}
_EMPHASIS = {"type": "array", "maxItems": MAX_EMPHASIS_PER_CUE, "uniqueItems": True, "items": _WORD_INDEX}
_CUE = _obj({"id": _ID, "start_ms": _ms("source"), "end_ms": _ms("source"),
             "text": {"type": "string", "minLength": 1, "maxLength": MAX_CAPTION_LENGTH}},
            {"words": {"type": "array", "minItems": 1, "maxItems": MAX_CAPTION_WORDS, "items": _obj(
                {"text": {"type": "string", "minLength": 1}, "start_ms": _ms("source"), "end_ms": _ms("source")})},
             "emphasis": {**_EMPHASIS, "minItems": 1,
                          "description": "Sorted key-term word indexes (omit when none)"}})
_STYLE = {"type": "string", "enum": list(CAPTION_STYLES)}
_CAPTION_CONFIG = _obj(
    {"preset": {"type": "string", "enum": [*CAPTION_STYLES, "custom"]},
     **{k: _int(lo, hi, "px@1080x1920" if "size" in k else "percent") for k, (lo, hi) in CAPTION_CONFIG_RANGES.items()},
     "text_color": _HEX_COLOR, "outline_color": _HEX_COLOR, "background": _BOOL, "background_color": _HEX_COLOR},
    {"font_family": {"type": "string", "enum": list(CAPTION_FONTS)},
     # Opt-in (preset custom only), written by style.profile.apply; absent = legacy rendering.
     "behavior": {"type": "string", "enum": list(CAPTION_BEHAVIORS)},
     "emphasis_color": {**_HEX_COLOR, "description": "Key-term colour (default fixed #4DE3FF)"},
     "font_weight": {"type": "integer", "enum": list(CAPTION_WEIGHTS), "description": "Default 700"}})
_STYLE_APPLY = _obj(
    {"profile_id": {"type": "string", "enum": list(style_profiles.PROFILE_IDS),
                    "x-profiles": {f"{p['profile_id']}@{p['version']}": p["tokens"]
                                   for p in style_profiles.catalog()["profiles"]},
                    "description": "x-profiles lists the full published tokens per profile@version"},
     "version": {"type": "integer", "minimum": 1, "maximum": style_profiles.MAX_VERSION, "x-unit": "profile version"},
     "overrides": {"type": "object", "properties": style_profiles.override_schema(), "required": [],
                   "additionalProperties": False,
                   "description": "Bounded flat group.field overrides; {} = the profile as published"}},
    {"graphics_mapping": {"type": "integer", "enum": [1, 2], "default": style_profiles.GRAPHICS_MAPPING,
                          "description": "Token->renderer mapping: 2 (default) also renders easing, corner radius, "
                                         "spacing and the accent (scene accent 'profile'); 1 = SP-03 look"}})
_EFFECT_ROW = _obj(
    {"id": _ID, "segment_id": {**_ID, "description": "clip_id the effect is anchored to"},
     "start_ms": _ms("source"), "end_ms": _ms("source"),
     "kind": {"type": "string", "enum": ["punch", "slow_push", "ease_push", "ratchet", "pulse", "sweep"]},
     "start_scale_pct": _int(100, 130, "percent"), "end_scale_pct": _int(100, 130, "percent"),
     "anchor_x_pct": _int(0, 100, "percent"), "anchor_y_pct": _int(0, 100, "percent")})
_TRANSITION_ROW = _obj({"id": _ID, "left_segment_id": _ID, "right_segment_id": _ID,
                        "kind": {"type": "string", "enum": ["dip_black"]}, "duration_ms": _ms("none", 200, 600)})
_SCENE_ROW = _obj(
    {"id": _ID, "template": {"type": "string", "enum": list(TEMPLATES)}, "start_ms": _ms("output"),
     "duration_ms": _ms("none", min(t.get("min_duration_ms", 2500) for t in TEMPLATES.values()),
                        max(t.get("max_duration_ms", 12000) for t in TEMPLATES.values())),
     "accent": {"type": "string", "enum": ["mint", "orange", "profile"],
                "description": "profile = accent of the active style profile (graphics_mapping 2), else mint"},
     "content": {"type": "object", "description": "Exactly the template's field keys; see pausio_get_scene_templates."}})

_COMPOSITION_ELEMENT = {
    "type": "object", "additionalProperties": False, "required": ["kind", "tone"],
    "properties": {"kind": {"type": "string", "enum": list(gc.ELEMENT_KINDS)},
                   "text": {"type": "string", "minLength": 1, "maxLength": max(gc.TEXT_LIMITS.values()),
                            "description": "Required for title/text/value/step/badge; max " + ", ".join(
                                f"{k} {v}" for k, v in gc.TEXT_LIMITS.items()) + ". One line, no { } \\ or emoji."},
                   "label": {"type": "string", "minLength": 1, "maxLength": gc.LABEL_MAX,
                             "description": "Optional small caption above a value or step (e.g. Prima / Adesso)"},
                   "tone": {"type": "string", "enum": list(gc.TONES),
                            "description": "Colour role mapped to the style profile (accent) or contrast-checked green/red"},
                   "icon": {"type": "string", "enum": list(gc.ICONS),
                            "description": "Required for kind icon; optional on step and badge (badge default by tone)"},
                   "emphasis": {"type": "boolean", "description": "Optional on title/text/value/step: larger, bold"}},
    "description": "Allowed keys per kind: " + "; ".join(
        f"{k}: {'/'.join(sorted((r | o) - {'kind'}))}" for k, (r, o) in gc.ELEMENT_FIELDS.items())}
_EFFECT = {"type": "string", "enum": list(gc.EFFECTS)}
_COMPOSITION_ROW = {
    **_obj({"id": _ID, "start_ms": _ms("output"),
            "duration_ms": _ms("none", gc.MIN_DURATION_MS, gc.MAX_DURATION_MS),
            "layout": {"type": "string", "enum": list(gc.LAYOUTS)},
            "box": _obj({k: _int(lo, hi, "percent") for k, (lo, hi) in gc.BOX_BOUNDS.items()}),
            "panel": {**_BOOL, "description": "Draw the rounded backing panel (false: outlined text only)"},
            "elements": {"type": "array", "minItems": 1, "maxItems": gc.MAX_ELEMENTS, "items": _COMPOSITION_ELEMENT},
            "reveal": _obj({"mode": {"type": "string", "enum": list(gc.REVEAL_MODES)},
                            "step_ms": _ms("none", 0, gc.STEP_MS[1])}),
            "enter": _obj({"effect": _EFFECT, "duration_ms": _ms("none", *gc.EFFECT_MS)}),
            "exit": _obj({"effect": _EFFECT, "duration_ms": _ms("none", *gc.EFFECT_MS)})}),
    "examples": [copy.deepcopy(row) for row in gc.EXAMPLES.values()],
}

E = EXAMPLE
_AUDIO_EXAMPLE = {"id": E["audio_clip"], "asset_sha256": E["audio_asset"], "filename": "music.mp3",
                  "start_ms": 1000, "duration_ms": 2000, "gain_db": -12, "bus": "music"}
_IMAGE_EXAMPLE = {"id": E["image"], "asset_sha256": E["image_asset"], "filename": "chart.png",
                  "start_ms": 1000, "duration_ms": 2000, "x_pct": 50, "y_pct": 30, "width_pct": 40}
_VIDEO_EXAMPLE = {**{k: v for k, v in _IMAGE_EXAMPLE.items() if k != "filename"}, "id": E["video"],
                  "asset_sha256": E["video_asset"], "filename": "broll.mp4", "source_start_ms": 0, "full_frame": False}
_GRAPHIC_EXAMPLE = {"id": E["graphic"], "segment_id": E["clip_1"], "start_ms": 500, "end_ms": 2000,
                    "text": "Key point", "kind": "headline", "animation": "fade", "x_pct": 50, "y_pct": 20,
                    "font_size": 64, "color": "#FFFFFF"}
_EFFECT_EXAMPLE = {"id": E["effect"], "segment_id": E["clip_1"], "start_ms": 500, "end_ms": 2000,
                   "kind": "slow_push", "start_scale_pct": 100, "end_scale_pct": 110,
                   "anchor_x_pct": 50, "anchor_y_pct": 40}
_TRANSITION_EXAMPLE = {"id": E["transition"], "left_segment_id": E["clip_1"], "right_segment_id": E["clip_2"],
                       "kind": "dip_black", "duration_ms": 400}
_SCENE_EXAMPLE = {"id": E["scene"], "template": "floating_insight", "start_ms": 1000, "duration_ms": 1900,
                  "accent": "mint", "content": {"title": "IL RISCHIO È NEI PERMESSI", "detail": "Come lo autorizzi."}}
_CONFIG_EXAMPLE = {"preset": "custom", "x_pct": 50, "y_pct": 78, "font_size": 60, "font_family": "Arial",
                   "text_color": "#FFFFFF", "outline_color": "#000000", "outline_size": 4,
                   "background": False, "background_color": "#000000"}


def _d(clock, payload, example, *, requires=(), consent=(), bounds=(), notes=None):
    return {"clock": clock, "payload": payload, "requires": list(requires), "consent": list(consent),
            "bounds": list(bounds), "notes": notes, "example": example}


_CLIPS = ("timeline_clips",)
_DESCRIPTORS: dict[str, dict[str, Any]] = {
    "clip.add": _d("source", _CLIP_ROW, {"asset_id": E["take_a"], "start_ms": 5000, "end_ms": 6500},
                   requires=_CLIPS, consent=("take_in_grant",),
                   bounds=["0 <= start_ms < end_ms <= take duration", "end_ms - start_ms >= 100",
                           f"<= {MAX_MULTI_CLIPS} clips", f"montage <= {MAX_MULTI_DURATION_MS} ms"],
                   notes="Appends at the end of the output timeline."),
    "clip.replace": _d("source", _obj({"clips": {"type": "array", "minItems": 1, "maxItems": MAX_MULTI_CLIPS,
                                                 "items": _CLIP_ROW}}),
                       {"clips": [{"asset_id": E["take_a"], "start_ms": 0, "end_ms": 1500}]},
                       consent=("take_in_grant",), bounds=["each row as clip.add", "new clip IDs unique"],
                       notes="Replaces the whole timeline; effects anchored to removed clips must be removed first."),
    "clip.trim": _d("source", _obj({"clip_id": _ref("clip_id"), "start_ms": _ms("source"), "end_ms": _ms("source")}),
                    {"clip_id": E["clip_1"], "start_ms": 200, "end_ms": 3500}, requires=_CLIPS,
                    bounds=["0 <= start_ms < end_ms <= take duration", "end_ms - start_ms >= 100",
                            "anchored effects/graphics must stay inside the new range"]),
    "clip.move": _d("none", _obj({"clip_id": _ref("clip_id"), "index": {"type": "integer", "minimum": 0,
                                                                       "x-unit": "timeline index"}}),
                    {"clip_id": E["clip_2"], "index": 0}, requires=_CLIPS, bounds=["0 <= index < clip count"]),
    "clip.remove": _d("none", _obj({"clip_id": _ref("clip_id")}), {"clip_id": E["clip_2"]}, requires=_CLIPS,
                      notes="Rejected while effects, graphics or transitions reference the clip."),
    "clip.split": _d("source", _obj({"clip_id": _ref("clip_id"), "parts": {
                         "type": "array", "minItems": 1, "maxItems": MAX_MULTI_CLIPS,
                         "items": _obj({"clip_id": {**_ID, "description": "New unique clip ID"},
                                        "start_ms": _ms("source"), "end_ms": _ms("source")})}}),
                     {"clip_id": E["clip_2"], "parts": [{"clip_id": E["part_1"], "start_ms": 1000, "end_ms": 2500},
                                                        {"clip_id": E["part_2"], "start_ms": 3000, "end_ms": 5000}]},
                     requires=_CLIPS,
                     bounds=["parts ordered, non-overlapping, inside the original clip", "each part >= 100 ms",
                             f"total clips <= {MAX_MULTI_CLIPS}"],
                     notes="Gaps between parts are removed from the output (pause removal)."),
    "clip.audio.gain": _d("none", _obj({"clip_id": _ref("clip_id"), "gain_db": _int(-18, 12, "dB")}),
                          {"clip_id": E["clip_1"], "gain_db": -3}, requires=_CLIPS,
                          bounds=["take must have audio"]),
    "audio.master.configure": _d("none", _obj(
        {"enabled": _BOOL, "level_clips": _BOOL, "denoise": {"type": "string", "enum": ["off", "light"]},
         "target_lufs": _int(-24, -12, "LUFS"), "true_peak_tenths": _int(-30, -10, "0.1 dBTP")}),
        {"enabled": True, "level_clips": True, "denoise": "off", "target_lufs": -14, "true_peak_tenths": -10}),
    "audio.mixer.configure": _d("none", _obj(
        {"voice_gain_db": _int(-36, 12, "dB"), "voice_muted": _BOOL, "fx_gain_db": _int(-36, 12, "dB"), "fx_muted": _BOOL},
        {"buses": _obj({bus: _obj({"gain_db": _int(-36, 12, "dB"), "muted": _BOOL}) for bus in AUDIO_BUSES})}),
        {"voice_gain_db": 0, "voice_muted": False, "fx_gain_db": -6, "fx_muted": False},
        consent=("all_audio_assets",)),
    "audio.add": _d("output", _obj({"clip": _AUDIO_ROW}), {"clip": _AUDIO_EXAMPLE}, requires=_CLIPS,
                    consent=("composition_asset",),
                    bounds=["start_ms < montage duration", "start_ms + duration_ms <= montage duration",
                            "source_start_ms + duration_ms <= 180000", "fade_in_ms + fade_out_ms <= duration_ms",
                            "<= 16 placements"]),
    "audio.update": _d("output", _obj({"clip_id": _ref("audio placement id"), "start_ms": _ms("output"),
                                       "gain_db": _int(-36, 12, "dB"), "duration_ms": _ms("none", 1, 180_000)},
                                      {k: _AUDIO_ROW["properties"][k] for k in ("bus", "source_start_ms", "fade_in_ms", "fade_out_ms")}),
                       {"clip_id": E["audio_clip"], "start_ms": 2000, "gain_db": -10, "duration_ms": 1500},
                       requires=(*_CLIPS, "audio_clip"), consent=("composition_asset",),
                       bounds=["same as audio.add"]),
    "audio.clip.mix": _d("none", _obj({"clip_id": _ref("audio placement id"), "gain_db": _int(-36, 12, "dB"),
                                       "muted": _BOOL}),
                         {"clip_id": E["audio_clip"], "gain_db": -18, "muted": False},
                         requires=(*_CLIPS, "audio_clip"), consent=("composition_asset",)),
    "audio.remove": _d("none", _obj({"clip_id": _ref("audio placement id")}), {"clip_id": E["audio_clip"]},
                       requires=(*_CLIPS, "audio_clip"), consent=("composition_asset",)),
    "image.overlay.add": _d("output", _obj({"image": _IMAGE_ROW}), {"image": _IMAGE_EXAMPLE}, requires=_CLIPS,
                            consent=("composition_asset",),
                            bounds=["start_ms + duration_ms <= montage duration", f"<= {MAX_IMAGE_OVERLAYS} images"]),
    "image.overlay.update": _d("output", _obj({"image": _IMAGE_ROW}), {"image": {**_IMAGE_EXAMPLE, "x_pct": 30}},
                               requires=(*_CLIPS, "image_overlay"), consent=("composition_asset",),
                               notes="Full replacement of the row with the same id."),
    "image.overlay.remove": _d("none", _obj({"image_id": _ref("image id")}), {"image_id": E["image"]},
                               requires=(*_CLIPS, "image_overlay"), consent=("composition_asset",)),
    "video.overlay.add": _d("output", _obj({"video": _VIDEO_ROW}), {"video": _VIDEO_EXAMPLE}, requires=_CLIPS,
                            consent=("composition_asset",),
                            bounds=["start_ms + duration_ms <= montage duration",
                                    f"source_start_ms + duration_ms <= {MAX_VIDEO_MS}", f"<= {MAX_VIDEO_OVERLAYS} videos"],
                            notes="Silent B-roll; original voice continues."),
    "video.overlay.update": _d("output", _obj({"video": _VIDEO_ROW}), {"video": {**_VIDEO_EXAMPLE, "full_frame": True}},
                               requires=(*_CLIPS, "video_overlay"), consent=("composition_asset",)),
    "video.overlay.remove": _d("none", _obj({"video_id": _ref("video id")}), {"video_id": E["video"]},
                               requires=(*_CLIPS, "video_overlay"), consent=("composition_asset",)),
    "graphic.overlay.add": _d("source", _obj({"graphic": _GRAPHIC_ROW}), {"graphic": _GRAPHIC_EXAMPLE},
                              requires=_CLIPS, consent=("text",),
                              bounds=["inside the anchored clip's kept source range", "400–12000 ms",
                                      "single line, trimmed", f"<= {MAX_GRAPHICS} graphics"]),
    "graphic.overlay.update": _d("source", _obj({"graphic": _GRAPHIC_ROW}),
                                 {"graphic": {**_GRAPHIC_EXAMPLE, "text": "Updated point"}},
                                 requires=(*_CLIPS, "graphic_overlay"), consent=("text",)),
    "graphic.overlay.remove": _d("none", _obj({"graphic_id": _ref("graphic id")}), {"graphic_id": E["graphic"]},
                                 requires=(*_CLIPS, "graphic_overlay"), consent=("text",)),
    "caption.sources.set": _d("source", _obj({"style": _STYLE, "sources": {
                                  "type": "array", "minItems": 1, "maxItems": MAX_MULTI_CLIPS,
                                  "items": _obj({"sha256": {**_SHA, "description": "Active take"},
                                                 "cues": {"type": "array", "minItems": 1, "maxItems": MAX_CAPTIONS,
                                                          "items": _CUE}})}}),
                              {"style": "minimal", "sources": [{"sha256": E["take_a"], "cues": [
                                  {"id": E["caption"], "start_ms": 500, "end_ms": 1500, "text": "Ciao a tutti",
                                   "words": [{"text": "Ciao", "start_ms": 500, "end_ms": 800},
                                             {"text": "a", "start_ms": 850, "end_ms": 950},
                                             {"text": "tutti", "start_ms": 1000, "end_ms": 1450}]},
                                  {"id": E["caption_2"], "start_ms": 1600, "end_ms": 2400, "text": "benvenuti",
                                   "words": [{"text": "benvenuti", "start_ms": 1650, "end_ms": 2300}]}]}]},
                              requires=_CLIPS, consent=("text",),
                              bounds=["cues ordered, non-overlapping, inside the take", "no { } \\ or control chars",
                                      "words (optional) must join to text exactly", f"<= {MAX_CAPTIONS} cues total"],
                              notes="Replaces all captions; captions project onto every occurrence of the take."),
    "caption.sources.generate": _d("none", _obj({"style": _STYLE, "transcripts": {
                                       "type": "object", "description": "{take SHA-256: transcript cache_key} for every active audio take",
                                       "additionalProperties": _SHA}}),
                                   {"style": "social", "transcripts": {E["take_a"]: E["transcript"], E["take_b"]: E["transcript"]}},
                                   requires=(*_CLIPS, "cached_transcripts"), consent=("text",),
                                   notes="Server builds cues from real cached ASR timings; stored as caption.sources.set."),
    "caption.correct": _d("none", _obj({"caption_id": _ref("caption id"),
                                        "text": {"type": "string", "minLength": 1, "maxLength": MAX_CAPTION_LENGTH}},
                                       {"keep_word_timing": {**_BOOL, "description":
                                           "true = keep verified word timing that maps 1:1; absent/false = legacy drop"}}),
                          {"caption_id": E["caption"], "text": "Ciao a tutti", "keep_word_timing": True},
                          requires=(*_CLIPS, "captions"), consent=("text",),
                          notes="Send keep_word_timing: true. Then verified word timing is kept only when every new "
                                "word maps 1:1 to an old timed word (same word or a same-length rewrite); any "
                                "inserted/merged word makes the cue untimed. Without it (legacy payload) the cue's "
                                "word timing is always dropped. Emphasis is re-mapped in both modes."),
    "caption.emphasis.set": _d("none", _obj({"caption_id": _ref("caption id"), "word_indexes": _EMPHASIS}),
                               {"caption_id": E["caption"], "word_indexes": [0]},
                               requires=(*_CLIPS, "captions"), consent=("text",),
                               bounds=[f"0–{MAX_EMPHASIS_PER_CUE} distinct indexes < number of words in the cue text",
                                       "empty list clears emphasis",
                                       f"readiness warns above {EMPHASIS_READABLE_MAX} per cue or when every word is emphasized"],
                               notes="Replaces the cue's key-term set. Words are the whitespace-separated tokens of "
                                     "the source cue text. Rendered as a fixed key colour in every preset; kinetic "
                                     "adds a pulse only on words with verified timing. Survives cuts, undo/redo and "
                                     "corrections (re-mapped; dropped for removed words)."),
    "caption.split": _d("source", _obj({"caption_id": _ref("caption id"),
                                        "at_word": {**_WORD_INDEX, "minimum": 1, "description":
                                                    "0-based index of the first word of the new cue (1..words-1)"},
                                        "new_caption_id": {**_ID, "description": "New caption ID, unique in the montage"}},
                                       {"split_ms": {**_ms("source"), "description":
                                           "Untimed cue: required split instant inside the cue. Timed cue: optional, "
                                           "must lie in the silence between the two words (default: next word start)"}}),
                        {"caption_id": E["caption"], "at_word": 1, "new_caption_id": E["new_caption"]},
                        requires=(*_CLIPS, "captions"), consent=("text",),
                        bounds=["1 <= at_word < number of words in the cue text",
                                "new_caption_id unused by any cue of the montage", f"<= {MAX_CAPTIONS} cues total",
                                f"untimed cue: start_ms + {MIN_CAPTION_PART_MS} <= split_ms <= end_ms - {MIN_CAPTION_PART_MS}"],
                        notes="The cue keeps the words before at_word; the new cue takes the rest, right after it. "
                              "With verified word timing both parts keep their exact word clocks and the split time "
                              "comes from them; an untimed cue needs split_ms and both parts stay untimed (no clock is "
                              "invented). Emphasis follows its words. pausio_get_montage_readiness caption_grouping "
                              "proposes ready-made split/merge commands."),
    "caption.merge": _d("source", _obj({"caption_id": _ref("caption id"),
                                        "next_caption_id": {**_ID, "description":
                                                            "The immediately following cue of the same take"}}),
                        {"caption_id": E["caption"], "next_caption_id": E["caption_2"]},
                        requires=(*_CLIPS, "captions"), consent=("text",),
                        bounds=["next_caption_id directly follows caption_id in the same take",
                                f"merged cue <= {MAX_CAPTION_WORDS} words and <= {MAX_CAPTION_LENGTH} characters",
                                f"merged emphasis <= {MAX_EMPHASIS_PER_CUE} words"],
                        notes="Joins the next cue into caption_id (start of the first, end of the second); "
                              "next_caption_id disappears. Word timing is kept only when both cues are verified; "
                              "otherwise the merged cue is untimed static text. Emphasis indexes are re-mapped."),
    "caption.retime": _d("source", _obj({"caption_id": _ref("caption id"), "start_ms": _ms("source"),
                                         "end_ms": _ms("source")}),
                         {"caption_id": E["caption"], "start_ms": 400, "end_ms": 1600},
                         requires=(*_CLIPS, "captions"), consent=("text",),
                         bounds=["no overlap with neighbouring cues", "end_ms <= take duration"],
                         notes="Drops word timings of that cue (display window changed, speech did not); keeps emphasis."),
    "caption.style": _d("none", _obj({"style": _STYLE}), {"style": "boxed"}, requires=(*_CLIPS, "captions"),
                        consent=("text",), notes="Resets caption_config to the preset."),
    "caption.configure": _d("none", _obj({"config": _CAPTION_CONFIG}), {"config": _CONFIG_EXAMPLE},
                            requires=(*_CLIPS, "captions"), consent=("text",),
                            bounds=["a named preset must equal its defaults exactly; otherwise use preset custom"]),
    "caption.clear": _d("none", _obj({}), {}, requires=(*_CLIPS, "captions"), consent=("text",)),
    "style.profile.apply": _d("none", _STYLE_APPLY,
                              {"profile_id": "clean_tech", "version": 1, "overrides": {"caption.font_size": 66}},
                              requires=_CLIPS,
                              bounds=["profile_id/version from multi_take.style_profiles in pausio_get_capabilities",
                                      "caption.y_pct <= 100 - safe_area.bottom_pct of the profile",
                                      f"caption text contrast >= {style_profiles.TEXT_CONTRAST_MIN}:1 and key-term "
                                      f"accent >= {style_profiles.ACCENT_CONTRAST_MIN}:1 against outline/box",
                                      "fonts only from the allowlist; no paths, URLs, HTML, SVG or ASS"],
                              notes="Stored with the server-resolved tokens (replay never depends on later built-in "
                                    "changes). Sets caption_config to a custom config (profile type, palette, size, "
                                    "treatment, key-term colour) and the card font/backdrop/fade timing the renderer "
                                    "uses for every graphic; later caption.style/configure/sources.set win. Works "
                                    "without captions or graphics (tokens apply when they are added). Validate first: "
                                    "the dry-run report's style_changes lists every changed field. Undo restores the "
                                    "previous style. Writes no text, so no text consent is needed."),
    "video.transform.add": _d("source", _obj({"effect": _EFFECT_ROW}), {"effect": _EFFECT_EXAMPLE}, requires=_CLIPS,
                              bounds=["inside the anchored clip's source range", "250–60000 ms",
                                      "punch: start=end scale; pulse: start 100, >= 900 ms; ratchet >= 1200 ms; sweep >= 1300 ms",
                                      "no overlap on the same clip", f"<= {MAX_VIDEO_FX} effects"]),
    "video.transform.update": _d("source", _obj({"effect": _EFFECT_ROW}), {"effect": {**_EFFECT_EXAMPLE, "end_scale_pct": 115}},
                                 requires=(*_CLIPS, "video_transform")),
    "video.transform.remove": _d("none", _obj({"effect_id": _ref("effect id")}), {"effect_id": E["effect"]},
                                 requires=(*_CLIPS, "video_transform")),
    "video.transition.add": _d("none", _obj({"transition": _TRANSITION_ROW}), {"transition": _TRANSITION_EXAMPLE},
                               requires=_CLIPS,
                               bounds=["left/right are adjacent clips in timeline order", "both clips >= 1200 ms",
                                       f"one per boundary, <= {MAX_TRANSITIONS}"],
                               notes="Output duration unchanged."),
    "video.transition.update": _d("none", _obj({"transition": _TRANSITION_ROW}),
                                  {"transition": {**_TRANSITION_EXAMPLE, "duration_ms": 600}},
                                  requires=(*_CLIPS, "video_transition")),
    "video.transition.remove": _d("none", _obj({"transition_id": _ref("transition id")}),
                                  {"transition_id": E["transition"]}, requires=(*_CLIPS, "video_transition")),
    "scene.template.add": _d("output", _obj({"scene": _SCENE_ROW}), {"scene": _SCENE_EXAMPLE}, requires=_CLIPS,
                             consent=("text",),
                             bounds=["duration within the template's min/max", "start_ms + duration_ms <= montage duration",
                                     "scenes do not overlap", f"<= {MAX_SCENES} scenes"]),
    "scene.template.update": _d("output", _obj({"scene": _SCENE_ROW}), {"scene": {**_SCENE_EXAMPLE, "accent": "orange"}},
                                requires=(*_CLIPS, "scene_template"), consent=("text",)),
    "scene.template.remove": _d("none", _obj({"scene_id": _ref("scene id")}), {"scene_id": E["scene"]},
                                requires=(*_CLIPS, "scene_template"), consent=("text",)),
    "graphic.composition.add": _d(
        "output", _obj({"composition": _COMPOSITION_ROW}), {"composition": copy.deepcopy(gc.EXAMPLES["process_flow"])},
        requires=_CLIPS, consent=("text",),
        bounds=[f"{gc.MIN_DURATION_MS}–{gc.MAX_DURATION_MS} ms inside the montage; compositions do not overlap in time",
                f"<= {gc.MAX_COMPOSITIONS} compositions, 1–{gc.MAX_ELEMENTS} elements, <= {gc.MAX_TITLES} leading titles",
                "box: x+w <= 100 and y+h <= 100 (percent of 1080x1920)",
                "row: 2–4 items; flow: 2–5 steps; compare: one arrow/divider between two sides of 1–3 items; "
                "verdict: 1–3 facts, exactly one badge, <= 2 reason texts",
                "reveal all: step_ms 0; sequential: step_ms 150–1500",
                f"last revealed element visible >= {gc.MIN_HOLD_MS} ms before the exit",
                "text must fit (wrap + shrink to the minimum size) under the active style, else text_overflow"],
        notes="Composable diagram panel in the existing libass pass (no HTML/SVG/ASS input). Use it to show key "
              "facts — steps, before/after, values and a verdict — not to repeat the spoken sentence. The payload "
              "schema lists three worked examples (before_after, process_flow, rule_example). Validate first: the "
              "dry-run report's compositions section returns element rects, sizes, reveal timing and fit/contrast "
              "issues. Layout preflight includes the panel rect."),
    "graphic.composition.update": _d(
        "output", _obj({"composition": _COMPOSITION_ROW}),
        {"composition": {**copy.deepcopy(gc.EXAMPLES["process_flow"]), "duration_ms": 3800}},
        requires=(*_CLIPS, "graphic_composition"), consent=("text",),
        notes="Full replacement of the row with the same id; same checks as add."),
    "graphic.composition.remove": _d("none", _obj({"composition_id": _ref("composition id")}),
                                     {"composition_id": gc.EXAMPLES["process_flow"]["id"]},
                                     requires=(*_CLIPS, "graphic_composition"), consent=("text",)),
    "history.undo": _d("none", _obj({}), {}, requires=_CLIPS, consent=("history_scope",)),
    "history.redo": _d("none", _obj({}), {}, requires=(*_CLIPS, "redo_available"), consent=("history_scope",)),
}

if set(_DESCRIPTORS) != MONTAGE_EDIT_TYPES:  # import-time guard against silent drift
    raise RuntimeError("montage command descriptors out of sync with MONTAGE_EDIT_TYPES")

COMMAND_TYPES = tuple(sorted(_DESCRIPTORS))


class CommandLookupError(ValueError):
    """Bounded, non-echoing lookup failure."""


def descriptor(kind: str) -> dict:
    if not isinstance(kind, str) or kind not in _DESCRIPTORS:
        raise CommandLookupError("Unknown multi-take command type")
    return {"type": kind, "version": 1, **copy.deepcopy(_DESCRIPTORS[kind])}


def command_index() -> list[dict]:
    """Compact, always-returned summary; full payload schemas are paged."""
    return [{"type": k, "clock": d["clock"], "requires": d["requires"], "consent": d["consent"]}
            for k, d in sorted(_DESCRIPTORS.items())]


def lookup(arguments: dict) -> dict:
    """Return full descriptors by explicit type list or by page cursor."""
    if set(arguments) - {"command_types", "cursor"} or len(arguments) != 1:
        raise CommandLookupError("Use exactly one of command_types or cursor")
    if "command_types" in arguments:
        kinds = arguments["command_types"]
        if (not isinstance(kinds, list) or not 1 <= len(kinds) <= MAX_LOOKUP_TYPES
                or len(set(map(str, kinds))) != len(kinds)):
            raise CommandLookupError(f"command_types must list 1–{MAX_LOOKUP_TYPES} distinct types")
        for index, kind in enumerate(kinds):
            if not isinstance(kind, str) or kind not in _DESCRIPTORS:
                raise CommandLookupError(f"Unknown multi-take command type at command_types[{index}]")
        return {"descriptors": [descriptor(k) for k in kinds], "next_cursor": None}
    cursor = arguments["cursor"]
    if (not isinstance(cursor, str) or not cursor.isdigit() or len(cursor) > 3
            or int(cursor) % DESCRIPTOR_PAGE_SIZE or int(cursor) >= len(COMMAND_TYPES)):
        raise CommandLookupError("Invalid cursor")
    start = int(cursor)
    page = COMMAND_TYPES[start:start + DESCRIPTOR_PAGE_SIZE]
    following = start + DESCRIPTOR_PAGE_SIZE
    return {"descriptors": [descriptor(k) for k in page],
            "next_cursor": str(following) if following < len(COMMAND_TYPES) else None}


def discovery_summary() -> dict:
    return {
        "batch": {"max_commands": MAX_BATCH_EDITS, "max_bytes": MAX_BATCH_BYTES, "atomic": True},
        "clocks": {"source": "integer ms inside the original take, half-open",
                   "output": "integer ms on the edited montage; shifts after clip edits",
                   "asset": "integer ms offset inside a composition asset", "none": "no timestamps"},
        "requirements": REQUIREMENTS, "consents": CONSENTS,
        "grant_state": "Not reported here; read pausio_list_sessions and pausio_get_montage for the active grant.",
        "example_ids": "Examples use placeholder IDs (aaaa…, 1111…); always substitute real IDs.",
        "lookup": {"arguments": "command_types (1–8 types) or cursor ('0', '8', …)",
                   "page_size": DESCRIPTOR_PAGE_SIZE, "first_cursor": "0"},
        "index": command_index(),
        "style_profiles": style_profiles.discovery(),
    }
