"""Versioned, realistic editorial UI compositions in the one libass renderer.

The underlying talking head is visible for the three compact UI variants.
Only a short metric moment takes over the frame. All geometry, visual
tokens, fonts, animation timings and mock disclaimers are code-owned.
No input-supplied HTML/CSS/SVG, FFmpeg expression, path or URL is evaluated.
"""
from __future__ import annotations

from typing import Callable

from pausio.captions import _ass_color, _ass_time
from pausio import modular_scene_layout as modular

W, H = 1080, 1920
# Neutral, brand-agnostic design, not a screenshot of a named product.
INK = "#121823"
PAPER = "#F8FAFC"
MUTED = "#728197"
SUBTLE = "#E5EBF1"
NIGHT = "#101C2D"
NIGHT_PANEL = "#1B2B40"
WHITE = "#FFFFFF"


def _rounded(x: int, y: int, w: int, h: int, r: int) -> str:
    """Cubic Bézier rounded rectangle in ASS vector drawing coordinates."""
    r = max(1, min(r, w // 2, h // 2))
    k = round(r * .5523)
    return (
        f"m {x+r} {y} l {x+w-r} {y} "
        f"b {x+w-r+k} {y} {x+w} {y+r-k} {x+w} {y+r} "
        f"l {x+w} {y+h-r} "
        f"b {x+w} {y+h-r+k} {x+w-r+k} {y+h} {x+w-r} {y+h} "
        f"l {x+r} {y+h} "
        f"b {x+r-k} {y+h} {x} {y+h-r+k} {x} {y+h-r} "
        f"l {x} {y+r} "
        f"b {x} {y+r-k} {x+r-k} {y} {x+r} {y}"
    )


class _Canvas:
    def __init__(self, scene: dict, event: Callable, safe: Callable,
                 tokens: dict | None = None, accent: str | None = None):
        self.scene = scene
        self.event = event
        self.safe = safe
        self.start = scene["start_ms"]
        self.end = self.start + scene["duration_ms"]
        self.accent = accent or ("#E88852" if scene["accent"] == "orange" else "#42B5A6")
        # SP-04 profile tokens (graphics_mapping 2); None = legacy geometry.
        self.tokens = tokens
        self.parts: list[str] = []
        self.modular = scene["template"] in modular.RECTS
        self.scale = modular.placement(scene["content"])[0] if self.modular else 1
        family = tokens["font_family"] if tokens else "Arial"
        self.blocks = modular.text_blocks(scene["template"], scene["content"], family) if self.modular else {}

    def radius(self, legacy: int) -> int:
        """Profile corner radius: large panels 2x token, small chips 1x token."""
        if self.tokens is None:
            return legacy
        r = self.tokens["corner_radius_px"]
        return min(48, 2 * r) if legacy >= 30 else min(r, legacy)

    def panel(self, x: int, y: int, w: int, h: int, *,
              radius: int = 26, color: str = WHITE, delay: int = 0,
              shadow: bool = True, layer: int = 2,
              alpha: int = 0) -> None:
        a = self.start + delay
        if a >= self.end:
            return
        if self.modular:
            x1, y1 = modular.point(self.scene["content"], x+w, y+h)
            x, y = modular.point(self.scene["content"], x, y)
            w, h = x1-x, y1-y
        path = _rounded(x, y, w, h, round(self.radius(radius)*self.scale))
        if shadow:
            tags = (r"\an7\pos(0,28)\bord0\shad0\blur16\c"
                    + _ass_color("#07111F") + r"\1a&H75&\p1\fad(130,140)")
            self.parts.append(self.event(layer-1, a, self.end, path, tags))
        tags = (r"\an7\pos(0,0)\bord0\shad0\c" + _ass_color(color)
                + fr"\1a&H{alpha:02X}&\p1\fad(130,140)")
        self.parts.append(self.event(layer, a, self.end, path, tags))

    def type(self, value: str, x: int, y: int, size: int, color: str,
             *, delay: int = 0, layer: int = 5, mono: bool = False,
             weight: bool = True, motion: bool = True,
             field: str | None = None) -> None:
        a = self.start + delay
        if a >= self.end:
            return
        m = self.tokens["motion_ms"] if self.tokens else 220
        if self.modular:
            x, y = modular.point(self.scene["content"], x, y)
            size = round(size*self.scale)
        if field is not None:
            size = self.blocks[field]["font_size_px"]
        pos = (fr"\move({x},{y+round(20*self.scale)},{x},{y},0,{m})" if motion
               else fr"\pos({x},{y})")
        family = self.tokens["font_family"] if self.tokens else "Arial"
        font = "Courier New" if mono else family
        fade = (r"\fad(100,140)" if self.tokens is None
                else fr"\fad({round(m * .5)},{round(m * .65)})")
        tags = (fr"\an5{pos}\fn{font}\fs{size}\b{1 if weight else 0}"
                r"\bord0\shad0\c" + _ass_color(color) + fade)
        rendered = self.safe(value)
        if field is not None:
            rendered = r"\N".join(self.safe(line) for line in self.blocks[field]["lines"])
        self.parts.append(self.event(layer, a, self.end, rendered, tags))

    def badge(self, value: str, x: int, y: int, w: int, *,
              color: str, delay: int = 0, dark: bool = False) -> None:
        self.panel(x, y, w, 70, color=color, radius=20, delay=delay,
                   shadow=False, layer=3)
        self.type(value, x+w//2, y+36, 29,
                  WHITE if dark else NIGHT, delay=delay+100, mono=False)

    def output(self) -> str:
        return "".join(self.parts)


def _floating_insight(c: _Canvas, d: dict) -> None:
    # One short upper-third notification, face remains full-frame.
    c.panel(66, 168, 948, 400, radius=46)
    c.panel(96, 204, 888, 3, color=SUBTLE, radius=1, shadow=False)
    c.badge("INSIGHT", 112, 250, 184, color="#E7F4EF")
    c.type(d["title"], 540, 389, 51, INK, delay=190)
    c.type(d["detail"], 540, 495, 36, MUTED, delay=420, weight=False)


def _permission_mock(c: _Canvas, d: dict) -> None:
    # Explicitly illustrative; never pretend that this is an actual screenshot.
    c.panel(68, 142, 944, 718, radius=44)
    c.panel(70, 144, 940, 102, radius=42, color="#F0F4F8", shadow=False)
    for i, color in enumerate(("#E5A8A0", "#E9D4A2", "#ABD7C5")):
        c.panel(112+i*39, 184, 19, 19, radius=9,
                color=color, shadow=False, layer=4)
    c.type("AGENT PERMISSIONS", 557, 193, 31, MUTED, delay=160,
           mono=True, weight=False)
    c.badge("DEMO", 118, 290, 140, color="#FFF0DC")
    c.type(d["title"], 540, 422, 49, INK, delay=280)
    c.panel(124, 491, 832, 112, radius=19, color="#EDF2F6",
            delay=330, shadow=False)
    c.type(d["command"], 540, 547, 33, NIGHT, delay=460, mono=True)
    c.panel(124, 656, 376, 103, radius=20, color=SUBTLE,
            delay=650, shadow=False)
    c.panel(526, 656, 430, 103, radius=20, color="#F4D2C4",
            delay=650, shadow=False)
    c.type(d["once"], 312, 706, 32, INK, delay=760)
    c.type(d["persistent"], 740, 706, 32, "#883B24", delay=1050)
    c.type("SIMULAZIONE UI · NON È UNO SCREENSHOT",
           540, 901, 25, WHITE, delay=250, weight=False)


def _code_inspector(c: _Canvas, d: dict) -> None:
    # A product-like local settings editor: no real secret bytes.
    c.panel(64, 124, 952, 775, radius=38, color=NIGHT)
    c.panel(66, 126, 948, 112, radius=36, color=NIGHT_PANEL, shadow=False)
    c.panel(112, 169, 16, 16, radius=7,
            color=c.accent, shadow=False, layer=4)
    c.type(d["filename"], 550, 184, 32, WHITE, delay=210, mono=True)
    c.badge("LOCAL", 110, 276, 160, color="#315466", dark=True)
    for i, key in enumerate(("line_one", "line_two", "highlight")):
        y = 424 + i*128
        if i == 2:
            c.panel(100, y-48, 870, 96, radius=18,
                    color="#533C3E", delay=780, shadow=False)
            c.panel(104, y-48, 7, 96, radius=2,
                    color=c.accent, delay=790, shadow=False)
        c.type(f"{i+1:02d}", 148, y, 27, MUTED,
               delay=330+i*220, mono=True, weight=False)
        c.type(d[key], 580, y, 32,
               "#FFC9AA" if i==2 else "#E0E8F0",
               delay=380+i*220, mono=True)
    c.type("ESEMPIO ILLUSTRATIVO · NESSUNA CREDENZIALE REALE",
           540, 951, 25, WHITE, delay=350, weight=False)


def _metric_spotlight(c: _Canvas, d: dict) -> None:
    # Full-frame insert is intentional and rare, surrounded by face-first beats.
    c.panel(0, 0, W, H, radius=2, color="#F4F2ED", shadow=False)
    c.panel(76, 118, 928, 8, radius=4, color=c.accent, shadow=False)
    c.badge("EVIDENZA", 102, 234, 228, color="#E9E7E1")
    c.type(d["heading"], 540, 420, 51, INK, delay=180)
    c.type(d["number"], 540, 810, 183, "#A84D2F", delay=380)
    c.type(d["unit"], 540, 1004, 78, INK, delay=640)
    c.panel(115, 1164, 850, 2, radius=1,
            color="#CBD0D5", shadow=False, delay=800)
    c.type(d["detail"], 540, 1320, 39, MUTED,
           delay=910, weight=False)
    c.type(d["source_note"], 540, 1638, 27, MUTED,
           delay=1100, weight=False)


def _card_palette(c: _Canvas) -> tuple[str, str, str]:
    panel = c.tokens.get("panel_color", "#111827") if c.tokens else "#111827"
    text = c.tokens.get("text_color", "#F8FAFC") if c.tokens else "#F8FAFC"
    return panel, text, "#94A3B8"


def _comparison_card(c: _Canvas, d: dict) -> None:
    panel, text, muted = _card_palette(c)
    c.panel(64, 156, 952, 460, radius=32, color=panel)
    highlight = d["highlight_side"]
    sides = (
        (92, d["left_label"], d["left_text"], highlight == 1, 140),
        (564, d["right_label"], d["right_text"], highlight == 2, 320),
    )
    for i, (x, label, body, active, delay) in enumerate(sides):
        prefix = ("left", "right")[i]
        c.panel(x, 196, 424, 380, radius=22, color="#1E293B",
                delay=delay, shadow=False, layer=3)
        if active:
            c.panel(x, 196, 424, 6, radius=3, color=c.accent,
                    delay=delay, shadow=False, layer=4)
        c.type(label, x + 212, 266, 26, c.accent if active else muted,
               delay=delay + 80, layer=5, field=prefix+"_label")
        c.type(body, x + 212, 408, 36, text if active else "#CBD5E1",
               delay=delay + 120, layer=5, weight=active, field=prefix+"_text")
    c.type("→", 540, 386, 42, c.accent, delay=280, layer=5, motion=False)


def _process_flow(c: _Canvas, d: dict) -> None:
    panel, text, muted = _card_palette(c)
    duration = c.end - c.start
    c.panel(64, 156, 952, 400, radius=32, color=panel)
    c.type(d["heading"], 540, 208, 26, muted, delay=80, layer=5, field="heading")
    active_step = d["active_step"]
    raw_delays = (150, 460, 770)
    max_delay = max(0, duration - 400)
    delays = [min(delay, max_delay) for delay in raw_delays]
    keys = ("step_one", "step_two", "step_three")
    xs = (96, 408, 720)
    for idx, (x, key, delay) in enumerate(zip(xs, keys, delays), start=1):
        active = idx == active_step
        c.panel(x, 266, 264, 224, radius=20, color="#1E293B",
                delay=delay, shadow=False, layer=3)
        if active:
            c.panel(x, 266, 264, 6, radius=3, color=c.accent,
                    delay=delay, shadow=False, layer=4)
        c.type(f"{idx:02d}", x + 132, 314, 24, c.accent if active else muted,
               delay=delay + 60, layer=5)
        c.type(d[key], x + 132, 406, 34, text if active else "#CBD5E1",
               delay=delay + 110, layer=5, weight=active, field=key)
        if idx < 3:
            arrow_delay = min(delay + 150, max_delay)
            c.type("→", x + 288, 378, 34, c.accent,
                   delay=arrow_delay, layer=5, motion=False)


def _takeaway_card(c: _Canvas, d: dict) -> None:
    panel, text, muted = _card_palette(c)
    c.panel(64, 156, 952, 360, radius=32, color=panel)
    c.panel(64, 156, 10, 360, radius=5, color=c.accent,
            delay=0, shadow=False, layer=4)
    c.type(d["kicker"], 540, 220, 26, c.accent, delay=120, layer=5, field="kicker")
    c.type(d["headline"], 540, 304 if d.get("subline") else 354, 50, text, delay=240, layer=5, field="headline")
    if d.get("subline"):
        c.panel(120, 390, 840, 2, radius=1, color="#334155",
                delay=340, shadow=False, layer=4)
        c.type(d["subline"], 540, 446, 30, muted, delay=420, layer=5,
               weight=False, field="subline")


def compose_editorial_card(scene: dict, event: Callable, safe: Callable, *,
                           tokens: dict | None = None, accent: str | None = None) -> str:
    """Compile one validated event into deterministic libass dialogue rows.

    ``tokens``/``accent`` come from an SP-04 (graphics_mapping 2) profile; both
    None reproduce the legacy rows exactly."""
    templates = {
        "floating_insight": _floating_insight,
        "permission_mock": _permission_mock,
        "code_inspector": _code_inspector,
        "metric_spotlight": _metric_spotlight,
        "comparison_card": _comparison_card,
        "process_flow": _process_flow,
        "takeaway_card": _takeaway_card,
    }
    render = templates[scene["template"]]
    canvas = _Canvas(scene, event, safe, tokens, accent)
    render(canvas, scene["content"])
    return canvas.output()
