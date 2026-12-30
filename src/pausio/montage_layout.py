"""Layout collision preflight for a v11 montage (SP-05, D3). Pure, no I/O.

Bounding rectangles on the canonical 1080x1920 libass canvas (the same
PlayRes the renderer uses for preview and export) for captions, graphic
overlays, scene templates and PIP/B-roll overlays over OUTPUT time, plus
documented 9:16 platform safe-area rectangles. Overlaps are reported only when
two elements are visible at the same time AND their rectangles intersect;
timing alone never implies occlusion. Text extents are conservative
estimates (allowlisted font width ratios, never font downloads or shaping);
an element whose geometry Pausio cannot model is reported ``unknown``.
Face clearance needs face geometry Pausio does not store: always ``unknown``.

The output contains element IDs and numbers only, never caption/graphic text.
"""
from __future__ import annotations

import math

from .captions import validate_caption_config, default_caption_config
from .project_commands import multi_output_captions, multi_output_graphics
from .style_profiles import graphic_style
from .graphic_overlays import _graphic_style as render_graphic_style, card_box
from .text_fit import text_width
from . import modular_scene_layout as modular

LAYOUT_VERSION = 1
CANVAS = (1080, 1920)
MIN_TIME_OVERLAP_MS = 34          # one frame at 30 fps
MIN_OVERLAP_PX = 24               # both sides of the intersection
MIN_OVERLAP_RATIO = 0.01          # of the smaller rectangle
MAX_LAYOUT_ISSUES = 40

# Average advance width / font size for BOLD mixed-case text (conservative:
# slightly above typical Latin averages) of each allowlisted family.
CHAR_WIDTH = {"Arial": 0.62, "Helvetica Neue": 0.62, "Avenir Next": 0.64, "Verdana": 0.72,
              "Georgia": 0.64, "Courier New": 0.62, "Impact": 0.52, "Times New Roman": 0.58}
LINE_HEIGHT = 1.25
CAPTION_MARGIN_X = 105            # ass_document Style MarginL/MarginR
GRAPHIC_MARGIN_X = 40             # graphic card styles MarginL/MarginR
PIP_MAX_HEIGHT = 0.58             # media.render PIP box height (share of canvas)

# 9:16 social UI margins: ASSUMPTIONS from public creator guidance for
# TikTok/Reels/Shorts overlays (status/tabs on top, caption/handle/music and
# navigation at the bottom, action rail on the right). Not verified per app
# version or device; tune here and re-check on a phone.
SAFE_AREA_PROFILE = "social_9x16_v1"
SAFE_AREAS = {
    "safe_top": (0, 0, 1080, 192),             # 10 %: status bar, tabs
    "safe_bottom": (0, 1600, 1080, 1920),      # 1/6: description, handle, nav bar
    "safe_right_rail": (960, 960, 1080, 1600), # like/comment/share column
    "safe_left": (0, 192, 48, 1600),           # edge crop on some devices
}

# Static rectangles of scene templates (libass coordinates, union of panels
# and their drop shadow). Full-screen scenes cover the canvas.
_SCENE_RECTS = {
    "avorio_title_v1": (152, 160, 928, 268),
    "floating_insight": (66, 168, 1014, 596),
    "permission_mock": (68, 142, 1012, 930),
    "code_inspector": (64, 124, 1016, 980),
}
_FULLSCREEN = frozenset({"avorio_action_v1", "avorio_code_v1", "avorio_rules_v1",
                         "avorio_check_v1", "metric_spotlight", "stat_reveal", "permission_dialog", "code_highlight"})


def _text_box(text, font, size, x, y, outline, margin, *, wrap=True, weight=700):
    """Centered (\\an5) text block; returns rect and line count.

    Width uses the libass-calibrated ``text_fit`` estimate (SP-04, the same one
    the renderer sizes card panels with); ``CHAR_WIDTH`` is only the fallback.
    """
    measured = text_width(text, font, size, weight=weight)
    width = (measured if measured is not None else len(text) * CHAR_WIDTH.get(font, 0.72) * size) + 2 * outline
    usable = CANVAS[0] - 2 * margin
    lines = max(1, math.ceil(width / usable)) if wrap else 1
    w = min(width, usable)
    h = lines * size * LINE_HEIGHT + 2 * outline
    return (x - w / 2, y - h / 2, x + w / 2, y + h / 2), lines


def _fit(box_w, box_h, dims):
    if not dims or not all(type(v) is int and v > 0 for v in dims):
        return box_w, box_h, "conservative"
    scale = min(box_w / dims[0], box_h / dims[1])
    return dims[0] * scale, dims[1] * scale, "asset_dimensions"


def elements(tape, dims=None):
    """(elements, unknown rows). ``dims`` maps asset SHA-256 -> (width, height)."""
    dims = dims or {}
    rows, unknown = [], []
    config = tape.view.caption_config or default_caption_config(tape.view.caption_style)
    try:
        config = validate_caption_config(config)
    except ValueError:
        config = None
    for cue in multi_output_captions(tape):
        if cue["end_ms"] - cue["start_ms"] < 80:
            continue  # the renderer drops these fragments
        if config is None:
            unknown.append({"kind": "caption", "id": cue["id"], "start": cue["start_ms"], "end": cue["end_ms"]})
            continue
        if config.get("behavior", config["preset"]) == "compact_vivo":
            from .compact_vivo import layout
            try:
                boxes = layout(cue, config)
                if not boxes:
                    raise ValueError("Empty cue")
            except ValueError:
                unknown.append({"kind": "caption", "id": cue["id"],
                                "start": cue["start_ms"], "end": cue["end_ms"]})
                continue
            lines = len(boxes)
            left = min(row[0] for row in boxes) - 11
            right = max(x + words[-1][3] + words[-1][4] + 11 for x, _, _, words in boxes)
            y = 410 + (config["y_pct"] - 68) * 7.68
            pad = round(25 * config["font_size"] / 68)
            rect = tuple(v * 2.5 for v in (left, y + boxes[0][1] - pad,
                                          right, y + boxes[-1][1] + pad))
        else:
            rect, lines = _text_box(cue["text"], config["font_family"], config["font_size"],
                                    config["x_pct"] * CANVAS[0] / 100, config["y_pct"] * CANVAS[1] / 100,
                                    config["outline_size"], CAPTION_MARGIN_X, weight=config.get("font_weight", 700))
        rows.append({"kind": "caption", "id": cue["id"], "start": cue["start_ms"], "end": cue["end_ms"],
                     "rect": rect, "layer": "ass_caption", "geometry": "estimated", "lines": lines})
    fonts = {"headline": ("Arial", 5), "stat": ("Impact", 10), "code": ("Courier New", 12), "tip": ("Avenir Next", 9)}
    brand = graphic_style(getattr(tape.view, "style_profile", None))
    if brand:  # SP-03: the renderer draws every non-code card in the profile's secondary family
        fonts = {k: (("Courier New" if k == "code" else brand["font_family"]), pad) for k, (_, pad) in fonts.items()}
    weight = brand["font_weight"] if brand else 700
    panel_style = render_graphic_style(brand) if brand and brand.get("mapping") == 2 else None
    for g in multi_output_graphics(tape):
        font, pad = fonts[g["kind"]]
        x, y = g["x_pct"] * CANVAS[0] / 100, g["y_pct"] * CANVAS[1] / 100
        box = card_box(g["text"], g["kind"], g["font_size"], panel_style) if panel_style else None
        if box is not None:  # SP-04 mapping 2: the rounded panel the renderer draws (\an5 at the card position)
            w, h = box
            rect, lines = (x - w / 2, y - h / 2, x + w / 2, y + h / 2), 1
        else:
            rect, lines = _text_box(g["text"], font, g["font_size"], x, y, pad, GRAPHIC_MARGIN_X,
                                    weight=700 if g["kind"] == "code" else weight)
        if g["animation"] == "slide":  # \move from y+42 to y
            rect = (rect[0], rect[1], rect[2], rect[3] + 42)
        rows.append({"kind": "graphic", "id": g["id"], "start": g["start_ms"], "end": g["end_ms"],
                     "rect": rect, "layer": "ass_graphic", "geometry": "estimated", "lines": lines})
    for scene in tape.view.scene_templates:
        a, b, name = scene["start_ms"], scene["start_ms"] + scene["duration_ms"], scene["template"]
        if name in _FULLSCREEN:
            kind, rect = "scene_fullscreen", (0, 0, *CANVAS)
        elif name == "dashboard_split":
            height = scene["content"].get("presenter_height_pct") if isinstance(scene.get("content"), dict) else None
            if type(height) is not int:
                unknown.append({"kind": "scene", "id": scene["id"], "start": a, "end": b})
                continue
            kind, rect = "scene_split", (0, 0, CANVAS[0], CANVAS[1] - CANVAS[1] * height // 100)
        elif name in modular.RECTS:
            x, y, w, h = modular.rect(name, scene["content"], shadow=True)
            kind, rect = "scene_card", (x, y, x+w, y+h)
        elif name in _SCENE_RECTS:
            kind, rect = "scene_card", _SCENE_RECTS[name]
        else:
            unknown.append({"kind": "scene", "id": scene["id"], "start": a, "end": b})
            continue
        rows.append({"kind": kind, "id": scene["id"], "start": a, "end": b, "rect": rect,
                     "layer": "ass_scene", "geometry": "template"})
    for row, is_video in ([(r, False) for r in tape.view.image_overlays] + [(r, True) for r in tape.view.video_overlays]):
        a, b = row["start_ms"], row["start_ms"] + row["duration_ms"]
        if is_video and row.get("full_frame"):
            rows.append({"kind": "broll_fullscreen", "id": row["id"], "start": a, "end": b,
                         "rect": (0, 0, *CANVAS), "layer": "video_overlay", "geometry": "full_frame"})
            continue
        w, h, how = _fit(CANVAS[0] * row["width_pct"] / 100, CANVAS[1] * PIP_MAX_HEIGHT, dims.get(row["asset_sha256"]))
        x0, y0 = (CANVAS[0] - w) * row["x_pct"] / 100, (CANVAS[1] - h) * row["y_pct"] / 100
        rows.append({"kind": "pip_video" if is_video else "pip_image", "id": row["id"], "start": a, "end": b,
                     "rect": (x0, y0, x0 + w, y0 + h), "layer": "video_overlay" if is_video else "image_overlay",
                     "geometry": how})
    return rows, unknown


def _intersection(r, s):
    w, h = min(r[2], s[2]) - max(r[0], s[0]), min(r[3], s[3]) - max(r[1], s[1])
    if w < MIN_OVERLAP_PX or h < MIN_OVERLAP_PX:
        return None
    smaller = min((r[2] - r[0]) * (r[3] - r[1]), (s[2] - s[0]) * (s[3] - s[1]))
    ratio = w * h / smaller if smaller > 0 else 0
    return (round(w), round(h), round(ratio, 3)) if ratio >= MIN_OVERLAP_RATIO else None


_TEXT = {"caption", "graphic"}
_PIP = {"pip_image", "pip_video"}
_SCENE = {"scene_card", "scene_fullscreen", "scene_split"}


def _relation(a, b):
    """'overlap' | 'occluded' | None for an (unordered) pair of element kinds."""
    ka, kb = a["kind"], b["kind"]
    kinds = {ka, kb}
    if "broll_fullscreen" in kinds:
        other = kb if ka == "broll_fullscreen" else ka
        # Full-frame B-roll is a background under every ASS layer; a PIP
        # image composited before it is hidden underneath.
        return "occluded" if other == "pip_image" else None
    if "caption" in kinds:
        other = kb if ka == "caption" else ka
        if other in ("scene_fullscreen", "scene_split"):
            return None  # captions are drawn above full-screen/split scene backgrounds by design
        return "overlap"
    if kinds & _SCENE:
        return "occluded"  # graphics (ASS layer 1) and PIP (pre-ASS) are drawn under scenes
    return "overlap"


def preflight(tape, dims=None):
    """Layout issues (as montage_readiness._issue kwargs) and a summary."""
    rows, unknown = elements(tape, dims)
    issues = []
    brand = graphic_style(getattr(tape.view, "style_profile", None))
    family = brand["font_family"] if brand and brand.get("mapping") == 2 else "Arial"
    for scene in tape.view.scene_templates:
        if scene["template"] not in modular.RECTS:
            continue
        for field, block in modular.text_blocks(scene["template"], scene["content"], family).items():
            if block["status"] != "overflow":
                continue
            issues.append(dict(
                code="layout_text_overflow", severity="error",
                start=scene["start_ms"], end=scene["start_ms"]+scene["duration_ms"],
                evidence="layout_geometry",
                measured={"a_kind": "scene_card", "a_id": scene["id"], "field": field,
                          "width_px": block["width_px"], "max_width_px": block["max_width_px"],
                          "font_size": block["font_size_px"], "geometry": "estimated"},
                command="scene.template.update", target={"scene_id": scene["id"]}))
    rows.sort(key=lambda r: (r["start"], r["kind"], r["id"]))
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if b["start"] >= a["end"]:
                break
            start, end = max(a["start"], b["start"]), min(a["end"], b["end"])
            if end - start < MIN_TIME_OVERLAP_MS or a["kind"] == b["kind"] == "caption":
                continue
            relation = _relation(a, b)
            hit = relation and _intersection(a["rect"], b["rect"])
            if not hit:
                continue
            under, over = (a, b) if relation == "occluded" and _rank(a) < _rank(b) else (b, a)
            first, second = (under, over) if relation == "occluded" else (a, b)
            issues.append(dict(
                code="layout_occluded" if relation == "occluded" else "layout_overlap", severity="warning",
                start=start, end=end, evidence="layout_geometry",
                measured={"a_kind": first["kind"], "a_id": first["id"], "b_kind": second["kind"], "b_id": second["id"],
                          "overlap_px": [hit[0], hit[1]], "overlap_ratio": hit[2],
                          "geometry": _geometry(first, second), "canvas": "1080x1920"},
                command=_fix(first if relation == "overlap" else under), target=_target(first if relation == "overlap" else under)))
    for row in rows:
        if row["kind"] in ("scene_fullscreen", "broll_fullscreen", "scene_split"):
            continue  # backgrounds intentionally fill the frame
        for zone, rect in SAFE_AREAS.items():
            hit = _intersection(row["rect"], rect)
            if hit:
                issues.append(dict(
                    code="layout_safe_area", severity="warning", start=row["start"], end=row["end"],
                    evidence="layout_geometry",
                    measured={"a_kind": row["kind"], "a_id": row["id"], "b_kind": "safe_area", "b_id": zone,
                              "overlap_px": [hit[0], hit[1]], "overlap_ratio": hit[2],
                              "geometry": row["geometry"], "canvas": "1080x1920", "profile": SAFE_AREA_PROFILE},
                    command=_fix(row), target=_target(row)))
    for row in unknown:
        issues.append(dict(code="layout_geometry_unknown", severity="unknown", start=row["start"], end=row["end"],
                           evidence="not_available", measured={"a_kind": row["kind"], "a_id": row["id"]}))
    issues.sort(key=lambda r: (r["start"], r["code"], r["measured"]["a_id"]))
    omitted = max(0, len(issues) - MAX_LAYOUT_ISSUES)
    summary = {"status": "computed" if not unknown else "partial", "elements": len(rows),
               "unknown_elements": len(unknown),
               "overlaps": sum(r["code"] == "layout_overlap" for r in issues),
               "occlusions": sum(r["code"] == "layout_occluded" for r in issues),
               "safe_area": sum(r["code"] == "layout_safe_area" for r in issues),
               "text_overflow": sum(r["code"] == "layout_text_overflow" for r in issues),
               "omitted": omitted, "safe_area_profile": SAFE_AREA_PROFILE, "canvas": "1080x1920",
               "conservative_elements": sum(r["geometry"] == "conservative" for r in rows),
               "face_clearance": "unknown"}
    return issues[:MAX_LAYOUT_ISSUES], summary


def _rank(row):
    # Composite order: PIP images < video overlays < ASS captions/graphics/scenes
    # (scenes above graphics; captions above scenes when scenes exist).
    return {"pip_image": 0, "pip_video": 1, "broll_fullscreen": 1, "graphic": 2, "scene_card": 3,
            "scene_split": 3, "scene_fullscreen": 3, "caption": 4}[row["kind"]]


def _geometry(a, b):
    kinds = {a["geometry"], b["geometry"]}
    return "conservative" if "conservative" in kinds else "estimated" if "estimated" in kinds else "exact"


_FIX = {"caption": ("caption.configure", None), "graphic": ("graphic.overlay.update", "graphic_id"),
        "scene_card": ("scene.template.update", "scene_id"), "pip_image": ("image.overlay.update", "image_id"),
        "pip_video": ("video.overlay.update", "video_id")}


def _fix(row):
    return _FIX.get(row["kind"], (None, None))[0]


def _target(row):
    field = _FIX.get(row["kind"], (None, None))[1]
    return {field: row["id"]} if field else None
