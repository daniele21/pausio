"""Deterministic layout engine for graphic compositions (W2-D). Pure, no I/O.

Places a validated composition row inside its box on the canonical 1080x1920
libass canvas: wraps and shrinks text with the libass-calibrated ``text_fit``
widths (title 2 lines, text 3, step/badge 2, value/label 1), tries a few
uniform scale steps down to each kind's minimum size, then reports
``text_overflow`` (a line cannot fit) or ``box_overflow`` (the content is
taller than the box). The panel hugs its content from the top edge of the box.

``compute`` returns the internal placement used by ``composition_render`` and
a text-free JSON ``report`` (element rects, sizes, line counts, reveal timing,
reading-time and contrast checks) shared by the dry-run, the SP-05 layout
preflight and the SP-04 recipes. Same row + same style tokens -> same output.
"""
from __future__ import annotations

from .graphic_compositions import SEPARATORS, reveal_units, split_header, timing
from .style_profiles import ACCENT_CONTRAST_MIN, TEXT_CONTRAST_MIN, contrast
from .text_fit import line_height, text_width

W, H = 1080, 1920
SCALES = (1.0, 0.9, 0.8, 0.7, 0.6)
# kind -> (base px, minimum px, max lines, bold)
TYPE = {"title": (58, 40, 2, True), "text": (42, 30, 3, False), "value": (76, 44, 1, True),
        "step": (44, 30, 2, True), "badge": (44, 32, 2, True), "label": (32, 24, 1, False)}
LEGACY = {"font_family": "Arial", "text": "#FFFFFF", "panel": "#0F172A", "accent": "#4DE3FF",
          "radius": 18, "spacing": 16, "easing": "ease_out"}
FALLBACK_PANEL = "#0F172A"
TONE_CANDIDATES = {"positive": ("#3DDC97", "#22C55E", "#15803D"), "negative": ("#FF6B6B", "#F87171", "#B91C1C")}
DARK_INK, LIGHT_INK = "#0B0F14", "#FFFFFF"
WORDS_PER_SECOND = 4.0          # glance reading of short on-screen text (with narration)
LONG_DWELL_MS = 6000
DENSE_WORDS = 24


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def mix(a: str, b: str, t: float) -> str:
    """Linear sRGB-space blend a->b (t=0 -> a), uppercase #RRGGBB."""
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(_rgb(a), _rgb(b)))


def theme(gs: dict | None) -> dict:
    """Composition tokens from a render-validated graphic style (``graphic_overlays._graphic_style``).

    Colours are contrast-checked against the panel: text >= 4.5:1, tones and
    accent >= 3:1 (large/bold), with deterministic fallbacks listed in
    ``fallbacks``. None = profile-less defaults.
    """
    fallbacks: list[str] = []
    if gs is None:
        base = dict(LEGACY)
    else:
        v2 = gs.get("mapping") == 2
        base = {"font_family": gs["font_family"], "panel": gs["panel"],
                "text": gs["text_color"] if v2 else LEGACY["text"],
                "accent": gs["accent_color"] if v2 else LEGACY["accent"],
                "radius": gs["corner_radius_px"] if v2 else LEGACY["radius"],
                "spacing": gs["spacing_px"] if v2 else LEGACY["spacing"],
                "easing": gs["easing"] if v2 else LEGACY["easing"]}
    text, panel = base["text"], base["panel"]
    if contrast(text, panel) < TEXT_CONTRAST_MIN:
        panel = FALLBACK_PANEL
        fallbacks.append("panel_color_low_contrast")
        if contrast(text, panel) < TEXT_CONTRAST_MIN:
            text = LIGHT_INK
            fallbacks.append("text_color_low_contrast")
    muted = mix(text, panel, 0.3)
    if contrast(muted, panel) < TEXT_CONTRAST_MIN:
        muted = text
    accent = base["accent"]
    if contrast(accent, panel) < ACCENT_CONTRAST_MIN:
        accent = text
        fallbacks.append("accent_low_contrast")
    tones = {"neutral": text, "accent": accent}
    for tone, candidates in TONE_CANDIDATES.items():
        tones[tone] = next((c for c in candidates if contrast(c, panel) >= ACCENT_CONTRAST_MIN), text)
        if tones[tone] == text:
            fallbacks.append(tone + "_low_contrast")
    return {"font_family": base["font_family"], "text": text, "muted": muted, "panel": panel,
            "chip": mix(panel, "#FFFFFF", 0.1), "line": mix(text, panel, 0.55), "accent": accent, "tones": tones,
            "radius": base["radius"], "spacing": base["spacing"], "easing": base["easing"], "fallbacks": fallbacks,
            "contrast": {"text_on_panel": round(contrast(text, panel), 2),
                         **{f"{t}_on_panel": round(contrast(c, panel), 2) for t, c in sorted(tones.items())}}}


def theme_for_state(style_profile: dict | None) -> dict:
    """Theme of a tape's stored style profile (same validation as the renderer)."""
    from .graphic_overlays import _graphic_style
    from .style_profiles import graphic_style
    return theme(_graphic_style(graphic_style(style_profile)))


def ink_on(color: str) -> str:
    """Dark or light text, whichever contrasts more with ``color``."""
    return DARK_INK if contrast(DARK_INK, color) >= contrast(LIGHT_INK, color) else LIGHT_INK


# ------------------------------------------------------------------ measuring

def _width(text: str, family: str, size: int, bold: bool) -> int:
    measured = text_width(text, family, size, weight=700 if bold else 400)
    return measured if measured is not None else int(len(text) * 0.72 * size + .999)


def _even(value: float) -> int:
    return int(round(value / 2) * 2)


def _wrap(text: str, family: str, size: int, bold: bool, max_w: int, max_lines: int) -> tuple[list[str], int, bool]:
    """Greedy word wrap; (lines, widest px, fits)."""
    lines: list[str] = []
    for word in text.split(" "):
        candidate = (lines[-1] + " " + word) if lines else word
        if lines and _width(candidate, family, size, bold) <= max_w:
            lines[-1] = candidate
        else:
            lines.append(word)
    widest = max(_width(line, family, size, bold) for line in lines)
    return lines, widest, len(lines) <= max_lines and widest <= max_w


def _text_block(text: str, kind: str, scale: float, max_w: int, family: str, *, emphasis: bool = False) -> dict:
    base, minimum, max_lines, bold = TYPE[kind]
    size = max(minimum, _even(base * scale * (1.12 if emphasis else 1.0)))
    lines, widest, fits = _wrap(text, family, size, bold or emphasis, max(1, max_w), max_lines)
    return {"lines": lines, "size": size, "bold": bold or emphasis, "w": widest,
            "h": len(lines) * line_height(size), "fits": fits}


def _measure(el: dict, slot_w: int, scale: float, family: str, vertical: bool) -> dict:
    kind = el["kind"]
    s = lambda v: max(1, round(v * scale))  # noqa: E731 - tiny local scaler
    if kind == "arrow":
        w, h = (s(44), s(52)) if vertical else (s(52), s(40))
        return {"kind": kind, "dir": "down" if vertical else "right", "w": w, "h": h, "fits": True}
    if kind == "divider":
        return ({"kind": kind, "dir": "h", "w": max(40, round(slot_w * .6)), "h": 4, "fits": True} if vertical
                else {"kind": kind, "dir": "v", "w": 4, "h": s(80), "fits": True})
    if kind == "icon":
        size = s(96)
        return {"kind": kind, "w": size, "h": size, "fits": size <= slot_w}
    emphasis = el.get("emphasis", False)
    if kind in ("title", "text"):
        block = _text_block(el["text"], kind, scale, slot_w, family, emphasis=emphasis)
        return {"kind": kind, "text": block, "w": block["w"], "h": block["h"], "fits": block["fits"]}
    label = _text_block(el["label"], "label", scale, slot_w, family) if "label" in el else None
    label_gap = s(8)
    label_h = label["h"] + label_gap if label else 0
    if kind == "value":
        value = _text_block(el["text"], "value", scale, slot_w, family, emphasis=emphasis)
        w = max(value["w"], label["w"] if label else 0)
        return {"kind": kind, "label": label, "label_gap": label_gap, "text": value, "w": w, "h": label_h + value["h"],
                "fits": value["fits"] and (label is None or label["fits"])}
    pad_x, pad_y = max(14, s(24)), max(10, s(16))
    icon_name = el.get("icon") or ({"positive": "check", "negative": "cross", "accent": "warning"}.get(el["tone"])
                                   if kind == "badge" else None)
    icon_size = _even(TYPE[kind][0] * scale) if icon_name else 0
    icon_room = icon_size + s(14) if icon_name else 0
    text = _text_block(el["text"], kind, scale, slot_w - 2 * pad_x - icon_room, family, emphasis=emphasis)
    shape_w = min(slot_w, text["w"] + 2 * pad_x + icon_room)
    shape_h = max(text["h"], icon_size) + 2 * pad_y
    return {"kind": kind, "label": label, "label_gap": label_gap, "text": text, "icon": icon_name,
            "icon_size": icon_size, "icon_gap": s(14), "shape": {"w": shape_w, "h": shape_h}, "pad_x": pad_x, "w": max(shape_w, label["w"] if label else 0),
            "h": label_h + shape_h, "fits": text["fits"] and (label is None or label["fits"])}


# ------------------------------------------------------------------ placing

class _Attempt:
    def __init__(self, row: dict, scale: float, family: str, inner_w: int, gap: int):
        self.row, self.scale, self.family, self.inner_w, self.gap = row, scale, family, inner_w, gap
        self.placed: dict[int, dict] = {}
        self.fits = True

    def block(self, index: int, slot_w: int, vertical: bool) -> dict:
        b = _measure(self.row["elements"][index], int(slot_w), self.scale, self.family, vertical)
        self.fits = self.fits and b["fits"]
        return b

    def put(self, index: int, block: dict, cx: float, cy: float) -> None:
        self.placed[index] = {**block, "cx": round(cx), "cy": round(cy)}

    def stack(self, indexes: list[int], x: float, w: float, y: float) -> float:
        blocks = [(i, self.block(i, w, True)) for i in indexes]
        cursor = y
        for n, (i, b) in enumerate(blocks):
            if n:
                cursor += self.gap
            self.put(i, b, x + w / 2, cursor + b["h"] / 2)
            cursor += b["h"]
        return cursor - y

    def row_(self, indexes: list[int], x: float, w: float, y: float) -> float:
        kinds = [self.row["elements"][i]["kind"] for i in indexes]
        seps = {i: self.block(i, w, False) for i, k in zip(indexes, kinds) if k in SEPARATORS}
        items = [i for i in indexes if i not in seps]
        # Items keep a full gap between them; an arrow/divider sits closer (half gap each side).
        gaps = sum(self.gap / 2 if a in seps or b in seps else self.gap for a, b in zip(indexes, indexes[1:]))
        free = w - sum(b["w"] for b in seps.values()) - gaps
        slot = free / max(1, len(items))
        if slot < 120:
            self.fits = False
        blocks = {i: (seps[i] if i in seps else self.block(i, slot, False)) for i in indexes}
        height = max(b["h"] for i, b in blocks.items() if i not in seps) if items else 0
        cursor = x
        for n, i in enumerate(indexes):
            b = blocks[i]
            width = b["w"] if i in seps else slot
            if b["kind"] == "divider":
                b = {**b, "h": max(4, round(height * .8))}
            self.put(i, b, cursor + width / 2, y + height / 2)
            following = indexes[n + 1] if n + 1 < len(indexes) else None
            cursor += width + (self.gap / 2 if i in seps or following in seps else self.gap)
        return height

    def compare(self, indexes: list[int], x: float, w: float, y: float) -> float:
        at = next(n for n, i in enumerate(indexes) if self.row["elements"][i]["kind"] in SEPARATORS)
        left, sep, right = indexes[:at], indexes[at], indexes[at + 1:]
        sep_block = self.block(sep, w, False)
        col = (w - sep_block["w"] - 2 * self.gap) / 2
        if col < 160:
            self.fits = False
        hl = self._column(left, x, col)
        hr = self._column(right, x + col + 2 * self.gap + sep_block["w"], col)
        height = max(hl, hr)
        for indexes_ in (left, right):  # both sides start on the same line (labels align)
            for i in indexes_:
                self.placed[i]["cy"] = round(self.placed[i]["cy"] + y)
        if sep_block["kind"] == "divider":
            sep_block = {**sep_block, "h": max(4, round(height * .85))}
        self.put(sep, sep_block, x + col + self.gap + sep_block["w"] / 2, y + height / 2)
        return height

    def _column(self, indexes: list[int], x: float, w: float) -> float:
        return self.stack(indexes, x, w, 0)


def _attempt(row: dict, scale: float, th: dict, orientation: str) -> tuple[_Attempt, float]:
    box = row["box"]
    bw = W * box["w_pct"] / 100
    gap = round((th["spacing"] + 10) * max(scale, .7))
    pad = th["spacing"] + 16
    ix = W * box["x_pct"] / 100 + pad
    iw = bw - 2 * pad
    att = _Attempt(row, scale, th["font_family"], int(iw), gap)
    header, body = split_header(row["elements"])
    y = H * box["y_pct"] / 100 + pad
    top = y
    if row["panel"]:
        y += 6 + round(gap * .75)  # accent rule
    if header:
        y += att.stack(header, ix, iw, y) + round(gap * 1.2)
    layout = row["layout"]
    if layout == "stack" or (layout == "flow" and orientation == "v"):
        y += att.stack(body, ix, iw, y)
    elif layout in ("row", "flow"):
        y += att.row_(body, ix, iw, y)
    elif layout == "compare":
        y += att.compare(body, ix, iw, y)
    else:  # verdict: facts row, badge, reasons
        kinds = [row["elements"][i]["kind"] for i in body]
        at = kinds.index("badge")
        y += att.row_(body[:at], ix, iw, y) + round(gap * 1.2)
        y += att.stack(body[at:], ix, iw, y)
    return att, y - top


def compute(row: dict, th: dict) -> dict:
    """Placement + report for one validated row under theme ``th``."""
    box = row["box"]
    pad = th["spacing"] + 16
    inner_h = H * box["h_pct"] / 100 - 2 * pad
    # flow prefers horizontal down to 0.8, then vertical, then the smaller sizes alternately.
    candidates = ([("h", s) for s in SCALES] if row["layout"] != "flow" else
                  [("h", s) for s in SCALES[:3]] + [("v", s) for s in SCALES[:3]]
                  + [(o, s) for s in SCALES[3:] for o in ("h", "v")])
    chosen = None
    for orientation, scale in candidates:
        att, height = _attempt(row, scale, th, orientation)
        if att.fits and height <= inner_h:
            chosen = (att, height, orientation, "fits")
            break
    if chosen is None:
        orientation = "v" if row["layout"] == "flow" else "h"
        att, height = _attempt(row, SCALES[-1], th, orientation)
        chosen = (att, height, orientation, "overflow")
    att, height, orientation, status = chosen
    x, y = round(W * box["x_pct"] / 100), round(H * box["y_pct"] / 100)
    panel = {"x": x, "y": y, "w": round(W * box["w_pct"] / 100), "h": round(height + 2 * pad)}
    return {"placed": att.placed, "panel": panel, "pad": pad, "gap": att.gap, "scale": att.scale,
            "orientation": "vertical" if orientation == "v" else "horizontal", "status": status,
            "content_fits_width": att.fits, "content_h": round(height), "inner_h": round(inner_h),
            "report": _report(row, th, att, panel, status, height, inner_h, orientation)}


def _rect(p: dict) -> list[int]:
    return [round(p["cx"] - p["w"] / 2), round(p["cy"] - p["h"] / 2), round(p["w"]), round(p["h"])]


def _words(row: dict) -> int:
    """Words with at least one letter or digit ("100 €" is one word)."""
    return sum(1 for e in row["elements"] for k in ("text", "label")
               for w in e.get(k, "").split() if any(ch.isalnum() for ch in w))


def _report(row, th, att, panel, status, height, inner_h, orientation) -> dict:
    t = timing(row)
    units = reveal_units(row)
    elements, issues = [], []
    for i, el in enumerate(row["elements"]):
        p = att.placed[i]
        text = p.get("text")
        item = {"index": i, "kind": el["kind"], "rect": _rect(p), "unit": units[i], "appear_ms": t["appear_ms"][i],
                "status": "fits" if p["fits"] else "overflow"}
        if text:
            item.update(font_size=text["size"], lines=len(text["lines"]))
        if p.get("label"):
            item.update(label_font_size=p["label"]["size"], label_lines=len(p["label"]["lines"]))
        elements.append(item)
        if not p["fits"] and el["kind"] not in SEPARATORS:
            issues.append({"code": "text_overflow", "severity": "error", "element_index": i,
                           "message": f"Il testo dell'elemento {i + 1} non entra nel riquadro anche al corpo minimo: "
                                      "accorcialo o allarga il box."})
    if att.fits and height > inner_h:
        issues.append({"code": "box_overflow", "severity": "error", "element_index": None,
                       "message": "Il contenuto è più alto del box anche al corpo minimo: aumenta h_pct o togli elementi."})
    words = _words(row)
    needed = round(300 + 1000 * words / WORDS_PER_SECOND)
    if t["exit_start_ms"] < needed:
        issues.append({"code": "dwell_short", "severity": "warning", "element_index": None,
                       "message": "Troppo poco tempo per leggere tutto: allunga la durata o togli testo."})
    if words > DENSE_WORDS:
        issues.append({"code": "dense_text", "severity": "warning", "element_index": None,
                       "message": "Troppe parole: mostra solo l'informazione chiave, non la frase pronunciata."})
    if row["duration_ms"] > LONG_DWELL_MS:
        issues.append({"code": "long_dwell", "severity": "info", "element_index": None,
                       "message": "Oltre 6 s: tienila solo se va davvero letta."})
    for code in th["fallbacks"]:
        issues.append({"code": code, "severity": "info", "element_index": None,
                       "message": "Colore sostituito per mantenere il contrasto sul pannello."})
    return {"id": row["id"], "layout": row["layout"], "status": status,
            "orientation": "vertical" if orientation == "v" else "horizontal", "scale": att.scale,
            "canvas": "1080x1920", "timebase": "output", "start_ms": row["start_ms"],
            "end_ms": row["start_ms"] + row["duration_ms"],
            "box_px": [round(W * row["box"][k] / 100) if k[0] in "xw" else round(H * row["box"][k] / 100)
                       for k in ("x_pct", "y_pct", "w_pct", "h_pct")],
            "panel_px": [panel["x"], panel["y"], panel["w"], panel["h"]], "elements": elements,
            "timing": {"appear_ms": t["appear_ms"], "item_ms": t["item_ms"], "enter_ms": row["enter"]["duration_ms"],
                       "exit_ms": row["exit"]["duration_ms"], "exit_start_ms": t["exit_start_ms"],
                       "all_visible_ms": t["all_visible_ms"], "full_hold_ms": t["full_hold_ms"],
                       "words": words, "reading_needed_ms": needed},
            "contrast": th["contrast"], "font_family": th["font_family"], "issues": issues}


def report(row: dict, style_profile: dict | None) -> dict:
    """Text-free JSON report for a stored row under a tape's style profile."""
    return compute(row, theme_for_state(style_profile))["report"]


def fit_errors(row: dict, style_profile: dict | None) -> list[dict]:
    return [i for i in report(row, style_profile)["issues"] if i["severity"] == "error"]
