"""Shared bounded geometry for the three Editorial Tech overlay primitives.

Coordinates are 1080x1920 output pixels. Placement is an explicit reversible
edit, not automatic face detection. Text widths are conservative estimates,
not a substitute for inspecting rendered pixels and the actual phone UI.
"""
from __future__ import annotations

from .text_fit import line_height, text_width

RECTS = {"comparison_card": (64, 156, 952, 460),
         "process_flow": (64, 156, 952, 400),
         "takeaway_card": (64, 156, 952, 360)}
PLACEMENT_FIELDS = (
    {"key": "y_offset_pct", "label": "Sposta in basso (% fotogramma)",
     "type": "integer", "minimum": 0, "maximum": 45, "default": 0, "required": False},
    {"key": "scale_pct", "label": "Dimensione grafica (%)",
     "type": "integer", "minimum": 80, "maximum": 100, "default": 100, "required": False},
)


def placement(content):
    return content.get("scale_pct", 100) / 100, round(1920 * content.get("y_offset_pct", 0) / 100)


def point(content, x, y):
    scale, offset = placement(content)
    return round(540 + (x - 540) * scale), round(156 + (y - 156) * scale + offset)


def rect(template, content, *, shadow=False):
    x, y, w, h = RECTS[template]
    x0, y0 = point(content, x, y)
    x1, y1 = point(content, x + w, y + h)
    return (x0, y0, x1 - x0, y1 - y0 + (28 if shadow else 0))


def _width(text, family, size, weight):
    # The renderer replaces ASS override characters with full-width glyphs.
    text = text.replace("{", "｛").replace("}", "｝").replace("\\", "＼")
    return text_width(text, family, size, weight=weight)


def fit_block(text, family, size, max_width, *, min_size, weight=700, lines=2):
    """Fit at most two lines at word boundaries, then reduce font size.

    Keep a truthful overflow status if the readable minimum cannot fit; never
    silently drop or truncate content. No shaping/installed-font guarantee.
    """
    choices = [[text]]
    if lines == 2:
        choices += [[text[:i].rstrip(), text[i+1:].lstrip()]
                    for i, ch in enumerate(text) if ch == " " and text[:i].strip() and text[i+1:].strip()]
    if _width(text, family, size, weight) is None:
        return {"lines": [text], "font_size": size, "width_px": None, "status": "unknown"}
    for current in range(size, min_size - 1, -1):
        scored = [(max(_width(line, family, current, weight) for line in choice), choice)
                  for choice in choices]
        # At a given size prefer one line if it fits, then the best balanced pair.
        result = min(scored, key=lambda it: (it[0] > max_width, len(it[1]), it[0]))
        if result[0] <= max_width:
            return {"lines": result[1], "font_size": current, "width_px": result[0], "status": "fits"}
    best = min(scored, key=lambda it: it[0])
    return {"lines": best[1], "font_size": min_size, "width_px": best[0], "status": "overflow"}


def text_blocks(template, content, family):
    """Field -> fitted text, center/box and actual scaled nominal font."""
    if template == "comparison_card":
        active = content["highlight_side"]
        fields = {"left_label": (304, 266, 26, 380, 20, True, 1),
                  "right_label": (776, 266, 26, 380, 20, True, 1),
                  "left_text": (304, 408, 36, 380, 27, active == 1, 2),
                  "right_text": (776, 408, 36, 380, 27, active == 2, 2)}
    elif template == "process_flow":
        fields = {"heading": (540, 208, 26, 860, 20, True, 1)}
        for i, key in enumerate(("step_one", "step_two", "step_three"), 1):
            fields[key] = (228 + (i-1)*312, 406, 34, 224, 25, content["active_step"] == i, 2)
    else:
        fields = {"kicker": (540, 220, 26, 860, 20, True, 1),
                  "headline": (540, 304 if content.get("subline") else 354, 50, 840, 36, True, 2)}
        if content.get("subline"):
            fields["subline"] = (540, 446, 30, 840, 23, False, 2)
    scale, _ = placement(content)
    out = {}
    for key, (x, y, size, width, minimum, bold, count) in fields.items():
        fit = fit_block(content[key], family, size, width, min_size=minimum,
                        weight=700 if bold else 400, lines=count)
        actual_size = round(fit["font_size"] * scale)
        actual_width = None if fit["width_px"] is None else round(fit["width_px"] * scale)
        tx, ty = point(content, x, y)
        height = line_height(actual_size) * len(fit["lines"])
        # Include the 20px entry translation in the box.
        box = {"x": tx - (actual_width or 0)//2, "y": ty-height//2,
               "w": actual_width or 0, "h": height + round(20*scale)}
        out[key] = {**fit, "font_size_px": actual_size, "width_px": actual_width,
                    "max_width_px": round(width*scale), "box_px": box}
    return out
