"""ASS events for graphic compositions (W2-D) in the existing libass pass.

Consumes the deterministic placement of ``composition_layout`` and emits
fixed-template Dialogue events: a rounded panel and accent rule, step chips,
verdict pills, arrows, dividers and a small built-in icon set, all drawn as
ASS vector paths (``\\p1``) generated here from integer coordinates — never
from project text. Text goes through the same override-stripping as captions
(and the schema already rejects ``{ } \\``). Timestamps are OUTPUT ms.

Every visible part is two events: the main one (reveal entrance with the
eased profile motion) and the exit one (the composition exit effect), so the
timing per element is explicit and testable. Icons are original geometric
paths (check, cross, arrow, warning, code, gear) authored for Pausio.
"""
from __future__ import annotations

import math

from .captions import _ass_color, _ass_text, _ass_time
from .composition_layout import compute, ink_on, theme
from .graphic_compositions import timing
from .graphic_overlays import _rounded_box

STYLE = ("Style: Composition,Arial,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,"
         "0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n")
PANEL_ALPHA = "26"            # ~85 % opaque backing panel
SLIDE_PX, EXIT_SLIDE_PX = 36, 28
LAYER_PANEL, LAYER_SHAPE, LAYER_TEXT, LAYER_DETAIL = 5, 6, 7, 8


# ------------------------------------------------------------------ vector paths

def _path(polygons: list[list[tuple[float, float]]], size: float, grid: float = 100) -> str:
    """Scale polygons from a grid to ``size`` px and normalise the min corner to (0,0)."""
    pts = [[(x * size / grid, y * size / grid) for x, y in poly] for poly in polygons]
    mx = min(x for poly in pts for x, _ in poly)
    my = min(y for poly in pts for _, y in poly)
    out = []
    for poly in pts:
        coords = [(round(x - mx), round(y - my)) for x, y in poly]
        out.append(f"m {coords[0][0]} {coords[0][1]} l " + " ".join(f"{x} {y}" for x, y in coords[1:]))
    return " ".join(out)


def _rotate(points, degrees, cx=50, cy=50, scale=1.0):
    a = math.radians(degrees)
    return [(cx + ((x - cx) * math.cos(a) - (y - cy) * math.sin(a)) * scale,
             cy + ((x - cx) * math.sin(a) + (y - cy) * math.cos(a)) * scale) for x, y in points]


_PLUS = [(39, 0), (61, 0), (61, 39), (100, 39), (100, 61), (61, 61), (61, 100), (39, 100), (39, 61), (0, 61),
         (0, 39), (39, 39)]


def _gear() -> list[tuple[float, float]]:
    pts = []
    for k in range(8):
        a = k * 45
        for r, d in ((36, -16), (50, -9), (50, 9), (36, 16)):
            t = math.radians(a + d)
            pts.append((50 + r * math.cos(t), 50 + r * math.sin(t)))
    return pts


def _circle(r: float, cx: float = 50, cy: float = 50, n: int = 16) -> list[tuple[float, float]]:
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


# name -> (main polygons, detail polygons drawn on top in the contrasting ink)
ICON_SHAPES = {
    "check": ([[(6, 54), (21, 39), (40, 58), (79, 19), (94, 34), (40, 88)]], []),
    "cross": ([_rotate(_PLUS, 45, scale=.86)], []),
    "arrow": ([[(0, 38), (56, 38), (56, 12), (100, 50), (56, 88), (56, 62), (0, 62)]], []),
    "warning": ([[(50, 2), (98, 92), (2, 92)]], [[(44, 32), (56, 32), (54, 64), (46, 64)], [(44, 72), (56, 72), (56, 83), (44, 83)]]),
    "code": ([[(30, 22), (40, 32), (22, 50), (40, 68), (30, 78), (2, 50)],
              [(70, 22), (98, 50), (70, 78), (60, 68), (78, 50), (60, 32)],
              [(55, 22), (65, 26), (45, 78), (35, 74)]], []),
    "gear": ([_gear()], [_circle(15)]),
}


def icon_path(name: str, size: int) -> tuple[str, str | None, tuple[float, float]]:
    """(main path, detail path or None, detail offset) for an icon of ``size`` px.

    The detail path is positioned relative to the main path's normalised origin.
    """
    main, detail = ICON_SHAPES[name]
    pts = [p for poly in main for p in poly]
    mx, my = min(x for x, _ in pts), min(y for _, y in pts)
    w = (max(x for x, _ in pts) - mx) * size / 100
    h = (max(y for _, y in pts) - my) * size / 100
    if not detail:
        return _path(main, size), None, (0, 0)
    dpts = [p for poly in detail for p in poly]
    dmx = min(x for x, _ in dpts)
    dmy = min(y for _, y in dpts)
    dw = (max(x for x, _ in dpts) - dmx) * size / 100
    dh = (max(y for _, y in dpts) - dmy) * size / 100
    # Offset of the detail centre from the main centre (both drawn \an5).
    dx = (dmx - mx) * size / 100 + dw / 2 - w / 2
    dy = (dmy - my) * size / 100 + dh / 2 - h / 2
    return _path(main, size), _path(detail, size), (dx, dy)


def _arrow_path(w: int, h: int, direction: str) -> str:
    if direction == "down":
        shaft = round(w * .34)
        head = round(h * .48)
        x0 = (w - shaft) // 2
        return (f"m {x0} 0 l {x0 + shaft} 0 {x0 + shaft} {h - head} {w} {h - head} {w // 2} {h} "
                f"0 {h - head} {x0} {h - head}")
    shaft = round(h * .34)
    head = round(w * .46)
    y0 = (h - shaft) // 2
    return (f"m 0 {y0} l {w - head} {y0} {w - head} 0 {w} {h // 2} {w - head} {h} "
            f"{w - head} {y0 + shaft} 0 {y0 + shaft}")


# ------------------------------------------------------------------ animation tags

def _accel(easing: str, entering: bool) -> str:
    if easing == "linear":
        return ""
    return ",0.5" if entering else ",2"


def _alpha_in(target: str, ms: int, easing: str) -> str:
    if easing == "ease_in_out":
        half = ms // 2
        return fr"\alpha&HFF&\t(0,{half},2,\alpha&HA0&)\t({half},{ms},0.5,\alpha&H{target}&)"
    return fr"\alpha&HFF&\t(0,{ms}{_accel(easing, True)},\alpha&H{target}&)"


def _alpha_out(target: str, ms: int, easing: str) -> str:
    return fr"\alpha&H{target}&\t(0,{ms}{_accel(easing, False)},\alpha&HFF&)"


def _enter_tags(effect: str, ms: int, easing: str, cx: int, cy: int, alpha: str) -> str:
    pos = fr"\move({cx},{cy + SLIDE_PX},{cx},{cy},0,{ms})" if effect == "slide" else fr"\pos({cx},{cy})"
    scale = fr"\fscx80\fscy80\t(0,{ms}{_accel(easing, True)},\fscx100\fscy100)" if effect == "pop" else ""
    return r"\an5" + pos + _alpha_in(alpha, ms, easing) + scale


def _exit_tags(effect: str, ms: int, easing: str, cx: int, cy: int, alpha: str) -> str:
    pos = fr"\move({cx},{cy},{cx},{cy - EXIT_SLIDE_PX},0,{ms})" if effect == "slide" else fr"\pos({cx},{cy})"
    scale = fr"\t(0,{ms},\fscx88\fscy88)" if effect == "pop" else ""
    return r"\an5" + pos + _alpha_out(alpha, ms, easing) + scale


# ------------------------------------------------------------------ events

class _Emitter:
    def __init__(self, row: dict, th: dict):
        self.row, self.th = row, th
        self.t = timing(row)
        self.start = row["start_ms"]
        self.exit_at = row["start_ms"] + self.t["exit_start_ms"]
        self.end = row["start_ms"] + row["duration_ms"]
        self.events: list[str] = []
        self.outline = "" if row["panel"] else r"\bord3\3c&H000000&"

    def part(self, layer: int, appear: int, item_ms: int, cx: float, cy: float, body: str, style: str,
             alpha: str = "00") -> None:
        cx, cy = round(cx), round(cy)
        a = self.start + appear
        enter, exit_ = self.row["enter"], self.row["exit"]
        easing = self.th["easing"]
        tags = _enter_tags(enter["effect"], item_ms, easing, cx, cy, alpha) + style
        self.events.append(f"Dialogue: {layer},{_ass_time(a)},{_ass_time(self.exit_at)},Composition,,0,0,0,,"
                           f"{{{tags}}}{body}\n")
        tags = _exit_tags(exit_["effect"], exit_["duration_ms"], easing, cx, cy, alpha) + style
        self.events.append(f"Dialogue: {layer},{_ass_time(self.exit_at)},{_ass_time(self.end)},Composition,,0,0,0,,"
                           f"{{{tags}}}{body}\n")

    def shape(self, layer, appear, item_ms, cx, cy, path, color, *, alpha="00", border=None):
        style = (fr"\bord3\3c{_ass_color(border)}" if border else r"\bord0") + fr"\shad0\c{_ass_color(color)}\p1"
        self.part(layer, appear, item_ms, cx, cy, path, style, alpha)

    def text(self, appear, item_ms, cx, cy, block, color, *, outline=None):
        lines = [_ass_text(line) for line in block["lines"]]
        body = r"\N".join(line for line in lines if line)
        if not body:
            return
        style = (fr"\q2\fn{self.th['font_family']}\fs{block['size']}\b{1 if block['bold'] else 0}"
                 fr"\c{_ass_color(color)}" + (outline if outline is not None else (self.outline or r"\bord0")) + r"\shad0")
        self.part(LAYER_TEXT, appear, item_ms, cx, cy, body, style)

    def icon(self, appear, item_ms, cx, cy, name, size, color, detail_color):
        main, detail, (dx, dy) = icon_path(name, size)
        self.shape(LAYER_TEXT, appear, item_ms, cx, cy, main, color)
        if detail:
            self.shape(LAYER_DETAIL, appear, item_ms, cx + dx, cy + dy, detail, detail_color)


def compose_events(row: dict, gs: dict | None) -> str:
    """Events for one validated composition under a render-validated graphic style."""
    th = theme(gs)
    layout = compute(row, th)
    em = _Emitter(row, th)
    t = em.t
    enter_ms = row["enter"]["duration_ms"]
    panel = layout["panel"]
    if row["panel"]:
        w, h = panel["w"], panel["h"]
        em.shape(LAYER_PANEL, 0, enter_ms, panel["x"] + w / 2, panel["y"] + h / 2,
                 _rounded_box(w, h, th["radius"]), th["panel"], alpha=PANEL_ALPHA)
        rule_w = 72
        em.shape(LAYER_SHAPE, 0, enter_ms, panel["x"] + w / 2, panel["y"] + layout["pad"] + 3,
                 _rounded_box(rule_w, 6, 3), th["accent"])
    for i, el in enumerate(row["elements"]):
        p = layout["placed"][i]
        appear = t["appear_ms"][i]
        item_ms = enter_ms if appear == 0 else t["item_ms"]
        tone = th["tones"][el["tone"]]
        kind = el["kind"]
        cx, top = p["cx"], p["cy"] - p["h"] / 2
        if kind in ("title", "text"):
            color = tone if el["tone"] != "neutral" else (th["text"] if kind == "title" else th["muted"])
            em.text(appear, item_ms, cx, p["cy"], p["text"], color)
            continue
        if kind == "arrow":
            color = tone if el["tone"] != "neutral" else th["line"]
            em.shape(LAYER_SHAPE, appear, item_ms, cx, p["cy"], _arrow_path(p["w"], p["h"], p["dir"]), color)
            continue
        if kind == "divider":
            color = tone if el["tone"] != "neutral" else th["line"]
            em.shape(LAYER_SHAPE, appear, item_ms, cx, p["cy"], _rounded_box(p["w"], p["h"], 2), color)
            continue
        if kind == "icon":
            em.icon(appear, item_ms, cx, p["cy"], el["icon"], p["w"], tone, ink_on(tone))
            continue
        label = p.get("label")
        if label:
            em.text(appear, item_ms, cx, top + label["h"] / 2, label, th["muted"])
            top += label["h"] + p["label_gap"]
        if kind == "value":
            em.text(appear, item_ms, cx, top + p["text"]["h"] / 2, p["text"], tone)
            continue
        sw, sh = p["shape"]["w"], p["shape"]["h"]
        sy = top + sh / 2
        if kind == "step":
            border = tone if el["tone"] != "neutral" else th["line"]
            em.shape(LAYER_SHAPE, appear, item_ms, cx, sy, _rounded_box(sw, sh, min(th["radius"], sh // 2)),
                     th["chip"], border=border)
            fill, ink, icon_color = th["chip"], th["text"], tone
        else:  # badge: filled pill in the tone colour, ink chosen for contrast
            em.shape(LAYER_SHAPE, appear, item_ms, cx, sy, _rounded_box(sw, sh, sh // 2), tone)
            fill, ink = tone, ink_on(tone)
            icon_color = ink
        text = p["text"]
        content = text["w"] + (p["icon_size"] + p["icon_gap"] if p.get("icon") else 0)
        left = cx - content / 2
        if p.get("icon"):
            em.icon(appear, item_ms, left + p["icon_size"] / 2, sy, p["icon"], p["icon_size"], icon_color, fill)
            left += p["icon_size"] + p["icon_gap"]
        em.text(appear, item_ms, left + text["w"] / 2, sy, text, ink, outline=r"\bord0")
    return "".join(em.events)


def compose_composition_events(rows: list[dict], total_ms: int, gs: dict | None) -> str:
    """All compositions (validated again render-side) in start order."""
    from .graphic_compositions import validate_compositions
    validate_compositions(rows, total_ms)
    return "".join(compose_events(row, gs) for row in sorted(rows, key=lambda r: (r["start_ms"], r["id"])))
