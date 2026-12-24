"""Deterministic, source-bound informational graphic cards for talking-head videos.

Pure validator/remapper and safe ASS composer. No HTML, shell, remote URLs,
user-provided FFmpeg filter expressions, model inference or arbitrary fonts.
"""
from __future__ import annotations

import re
from typing import Any

from pausio.domain import Interval
from pausio.captions import ass_document, _ass_time, _ass_text, _ass_color, CAPTION_FONTS, CAPTION_WEIGHTS
from pausio.scene_templates import compose_scene_events
from pausio.text_fit import line_height, text_width

MAX_GRAPHICS = 12
KINDS = frozenset({"headline", "stat", "code", "tip"})
ANIMATIONS = frozenset({"fade", "pop", "slide"})
FIELDS = frozenset({"id", "segment_id", "start_ms", "end_ms", "text",
                    "kind", "animation", "x_pct", "y_pct",
                    "font_size", "color"})
IDENTITY = re.compile(r"^[0-9a-f]{32}$")
COLOR = re.compile(r"^#[0-9A-F]{6}$")


def validate_graphic(raw: Any, segments: list[dict], source_duration_ms: int) -> dict:
    if not isinstance(raw, dict) or set(raw) != FIELDS:
        raise ValueError("Grafica: campi obbligatori o sconosciuti.")
    if not all(isinstance(raw[k], str) and IDENTITY.fullmatch(raw[k])
               for k in ("id", "segment_id")):
        raise ValueError("Grafica: ID non valido.")
    segment = next((s for s in segments if s["id"] == raw["segment_id"]), None)
    if segment is None:
        raise ValueError("Grafica: intervallo sorgente inesistente.")
    a, b = raw["start_ms"], raw["end_ms"]
    if not (type(a) is int and type(b) is int
            and 0 <= a < b <= source_duration_ms
            and segment["start_ms"] <= a and b <= segment["end_ms"]
            and 400 <= b-a <= 12000):
        raise ValueError("Grafica: usa 400 ms–12 s dentro lo stesso intervallo mantenuto.")
    text = raw["text"]
    if not (isinstance(text, str) and 1 <= len(text.strip()) <= 100
            and text == text.strip()
            and not any(ord(char) < 32 or ord(char) == 127 for char in text)):
        raise ValueError("Grafica: testo obbligatorio, massimo 100 caratteri e una riga.")
    if type(raw["kind"]) is not str or raw["kind"] not in KINDS:
        raise ValueError("Grafica: stile non supportato.")
    if type(raw["animation"]) is not str or raw["animation"] not in ANIMATIONS:
        raise ValueError("Grafica: animazione non supportata.")
    for key, low, high in (("x_pct", 15, 85), ("y_pct", 8, 62),
                            ("font_size", 36, 104)):
        value = raw[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"Grafica: {key} fuori dai limiti {low}–{high}.")
    if not isinstance(raw["color"], str) or not COLOR.fullmatch(raw["color"]):
        raise ValueError("Grafica: colore in formato #RRGGBB maiuscolo.")
    return dict(raw)


def validate_graphics(items: Any, segments: list[dict], duration_ms: int) -> None:
    if not isinstance(items, list) or len(items) > MAX_GRAPHICS:
        raise ValueError("Troppi elementi grafici (massimo 12).")
    seen: set[str] = set()
    for graphic in items:
        item = validate_graphic(graphic, segments, duration_ms)
        if item["id"] in seen:
            raise ValueError("Grafica: ID duplicato.")
        seen.add(item["id"])


def remap_graphics(graphics: tuple[dict, ...] | list[dict],
                   keep: tuple[Interval, ...]) -> list[dict]:
    """Map original-source graphic intervals to output time, preserving IDs."""
    out: list[dict] = []
    offset = 0
    for seg in keep:
        for graphic in graphics:
            a = max(seg.start_ms, graphic["start_ms"])
            b = min(seg.end_ms, graphic["end_ms"])
            if b-a >= 400:
                out.append({**graphic, "start_ms": offset + a-seg.start_ms,
                            "end_ms": offset + b-seg.start_ms})
        offset += seg.end_ms-seg.start_ms
    return sorted(out, key=lambda row: (row["start_ms"], row["id"]))


_STYLE_V1 = frozenset({"font_family", "font_weight", "panel_color", "motion_ms"})
_STYLE_V2 = _STYLE_V1 | {"mapping", "easing", "corner_radius_px", "spacing_px", "accent_color", "text_color"}
EASINGS = ("linear", "ease_out", "ease_in_out")


def _graphic_style(raw: dict | None) -> dict | None:
    """Render-side re-check of profile card tokens (allowlisted values only)."""
    if raw is None:
        return None
    if (not isinstance(raw, dict) or set(raw) not in (_STYLE_V1, _STYLE_V2)
            or raw["font_family"] not in CAPTION_FONTS or raw["font_weight"] not in CAPTION_WEIGHTS
            or not isinstance(raw["panel_color"], str) or not COLOR.fullmatch(raw["panel_color"])
            or type(raw["motion_ms"]) is not int or not 120 <= raw["motion_ms"] <= 600):
        raise ValueError("Stile grafiche non valido.")
    if set(raw) == _STYLE_V2 and (
            raw["mapping"] != 2 or raw["easing"] not in EASINGS
            or type(raw["corner_radius_px"]) is not int or not 0 <= raw["corner_radius_px"] <= 48
            or type(raw["spacing_px"]) is not int or not 4 <= raw["spacing_px"] <= 32
            or not all(isinstance(raw[k], str) and COLOR.fullmatch(raw[k]) for k in ("accent_color", "text_color"))):
        raise ValueError("Stile grafiche non valido.")
    weight = raw["font_weight"]
    out = {"font_family": raw["font_family"], "panel": raw["panel_color"], "motion_ms": raw["motion_ms"],
           "weight": weight, "bold": "-1" if weight == 700 else "0" if weight == 400 else str(weight)}
    if set(raw) == _STYLE_V2:
        out.update({k: raw[k] for k in ("mapping", "easing", "corner_radius_px", "spacing_px",
                                         "accent_color", "text_color")})
    return out


def _rounded_box(w: int, h: int, r: int) -> str:
    """Rounded rectangle drawn from (0,0); ``\\an5`` centres it on the card."""
    r = max(0, min(r, w // 2, h // 2))
    if r == 0:
        return f"m 0 0 l {w} 0 {w} {h} 0 {h}"
    k = round(r * .5523)
    return (f"m {r} 0 l {w-r} 0 b {w-r+k} 0 {w} {r-k} {w} {r} l {w} {h-r} "
            f"b {w} {h-r+k} {w-r+k} {h} {w-r} {h} l {r} {h} b {r-k} {h} 0 {h-r+k} 0 {h-r} "
            f"l 0 {r} b 0 {r-k} {r-k} 0 {r} 0")


def _fade(target: str, tag: str, fade_in: int, fade_out: int, duration: int, easing: str) -> str:
    """Eased opacity in/out with ASS ``\t`` acceleration (SP-04 mapping 2)."""
    fade_in = max(0, min(fade_in, duration // 2))
    fade_out = max(0, min(fade_out, duration - fade_in))
    hidden = f"\\{tag}&HFF&"
    shown = f"\\{tag}&H{target}&"
    if easing == "ease_in_out":
        half = fade_in // 2
        entrance = f"\\t(0,{half},2,\\{tag}&H80&)\\t({half},{fade_in},0.5,{shown})"
        exit_ = f"\\t({duration - fade_out},{duration},2,{hidden})"
    else:
        accel_in, accel_out = (0.5, 2) if easing == "ease_out" else (1, 1)
        entrance = f"\\t(0,{fade_in},{accel_in},{shown})"
        exit_ = f"\\t({duration - fade_out},{duration},{accel_out},{hidden})"
    return hidden + entrance + exit_


def card_box(text: str, kind: str, font_size: int, gs: dict) -> tuple[int, int] | None:
    """Estimated rounded-panel size of a mapping-2 boxed card (None: no panel)."""
    if kind not in PANEL_KINDS:
        return None
    family = "Courier New" if kind == "code" else gs["font_family"]
    width = text_width(text, family, font_size, weight=gs["weight"]) or font_size * len(text)
    pad_x = gs["spacing_px"] + font_size // 4
    pad_y = gs["spacing_px"] // 2 + font_size // 8
    return min(1080, width + 2 * pad_x), line_height(font_size) + 2 * pad_y


PANEL_KINDS = frozenset({"stat", "code", "tip"})


def compose_graphics_ass(cues: list[dict], graphics: list[dict], *,
                         style: str = "social", settings: dict | None = None,
                         scenes: list[dict] | None = None,
                         output_ms: int | None = None,
                         graphic_style: dict | None = None,
                         compositions: list[dict] | None = None) -> str:
    """Compose captions and overlays in one libass pass after zoom/crop.

    Pixel coordinates use the same ASS PlayRes 1080x1920 for preview and export.
    No user-controlled ASS override text is evaluated. ``graphic_style``
    (SP-03 ``style_profiles.graphic_style``) swaps the allowlisted card font,
    weight, backdrop colour and fade timing; None keeps the legacy styles.
    ``compositions`` (W2-D, output ms) adds composable diagram panels above
    the graphic cards; None/[] leaves the document byte-identical.
    """
    gs = _graphic_style(graphic_style)
    base = ass_document(cues, style=style, settings=settings)
    scene_rows = scenes or []
    if scene_rows or compositions:
        if type(output_ms) is not int or output_ms <= 0:
            raise ValueError("La durata del montaggio è necessaria per le scene.")
        # Captions remain on top of full-screen scene backgrounds and labels
        # (and of composition panels, W2-D).
        base = base.replace("Dialogue: 0,", "Dialogue: 10,")
    # Distinct native libass card styles; no user-provided fonts or filters.
    def style_line(name: str, font: str, border: int, outline: int,
                   back_color: str, bold: str = "-1") -> str:
        return (
            f"Style: {name},{font},64,&H00FFFFFF,&H00FFFFFF,&H00000000,"
            f"{back_color},{bold},0,0,0,100,100,0,0,"
            f"{border},{outline},0,5,40,40,0,1\n"
        )
    if gs is None:
        fonts = {"headline": "Arial", "stat": "Impact", "code": "Courier New", "tip": "Avenir Next"}
        overlay_style = (
            style_line("Graphic", "Arial", 1, 5, "&H70000000")
            + style_line("GraphicHeadline", "Arial", 1, 5, "&H70000000")
            + style_line("GraphicStat", "Impact", 3, 10, "&H550D1724")
            + style_line("GraphicCode", "Courier New", 3, 12, "&H50131520")
            + style_line("GraphicTip", "Avenir Next", 3, 9, "&H5533291C")
        )
        fade_in, fade_out, pop_in, pop_out, pop_scale, slide = 180, 160, 100, 130, 190, 260
    else:
        # One brand family/weight for every card except code (monospace kept).
        family, bold, panel = gs["font_family"], gs["bold"], gs["panel"]
        fonts = {"headline": family, "stat": family, "code": "Courier New", "tip": family}
        overlay_style = (
            style_line("Graphic", family, 1, 5, _ass_color(panel, alpha="70"), bold)
            + style_line("GraphicHeadline", family, 1, 5, _ass_color(panel, alpha="70"), bold)
            + style_line("GraphicStat", family, 3, 10, _ass_color(panel, alpha="55"), bold)
            + style_line("GraphicCode", "Courier New", 3, 12, _ass_color(panel, alpha="50"))
            + style_line("GraphicTip", family, 3, 9, _ass_color(panel, alpha="55"), bold)
        )
        m = gs["motion_ms"]
        fade_in, fade_out, pop_in, pop_out = m, round(m * 0.9), round(m * 0.55), round(m * 0.72)
        pop_scale, slide = round(m * 1.05), round(m * 1.45)
    if scene_rows:
        overlay_style += style_line("Scene", "Arial", 1, 0, "&H00000000")
    composition_events = ""
    if compositions:
        from pausio.composition_render import STYLE as COMPOSITION_STYLE, compose_composition_events
        overlay_style += COMPOSITION_STYLE
        composition_events = compose_composition_events(compositions, output_ms, gs)
    result = base.replace("[Events]\n", overlay_style+"[Events]\n", 1)
    events = []
    for g in graphics:
        # Render-side hard check (all values are already source-validated).
        if (not isinstance(g, dict) or set(g) != FIELDS or
            type(g["start_ms"]) is not int or type(g["end_ms"]) is not int or
            g["end_ms"]-g["start_ms"] < 400 or
            type(g["kind"]) is not str or g["kind"] not in KINDS or
            type(g["animation"]) is not str or g["animation"] not in ANIMATIONS):
            raise ValueError("Grafica di rendering non valida.")
        x = round(g["x_pct"] * 1080 / 100)
        y = round(g["y_pct"] * 1920 / 100)
        color = _ass_color(g["color"])
        size = g["font_size"]
        style_name, padding = {
            "headline": ("GraphicHeadline", 5),
            "stat": ("GraphicStat", 10),
            "code": ("GraphicCode", 12),
            "tip": ("GraphicTip", 9),
        }[g["kind"]]
        font = fonts[g["kind"]]
        # Native fixed ASS templates, never raw expressions from a project.
        pos = (fr"\move({x},{y+42},{x},{y},0,{slide})"
               if g["animation"] == "slide" else fr"\pos({x},{y})")
        effect = (fr"\fscx85\fscy85\t(0,{pop_scale},\fscx100\fscy100)"
                  if g["animation"] == "pop" else "")
        fade = fr"\fad({fade_in},{fade_out})" if g["animation"] != "pop" else fr"\fad({pop_in},{pop_out})"
        line = _ass_text(g["text"])
        if not line:
            continue
        if gs is not None and "mapping" in gs:
            events.extend(_card_v2(g, line, x, y, pos, effect, font, size, color, gs,
                                   fade_in if g["animation"] != "pop" else pop_in,
                                   fade_out if g["animation"] != "pop" else pop_out))
            continue
        overrides = (fr"\an5{pos}\fn{font}\fs{size}\c{color}"
                     fr"\bord{padding}\shad0{fade}{effect}")
        events.append(
            f"Dialogue: 1,{_ass_time(g['start_ms'])},{_ass_time(g['end_ms'])},"
            f"{style_name},,0,0,0,,{{{overrides}}}{line}\n"
        )
    scene_events = (compose_scene_events(scene_rows, output_ms, style=graphic_style if gs and "mapping" in gs else None)
                    if scene_rows else "")
    return result + "".join(events) + scene_events + composition_events


def _card_v2(g: dict, line: str, x: int, y: int, pos: str, effect: str, font: str, size: int,
             color: str, gs: dict, fade_in: int, fade_out: int) -> list[str]:
    """SP-04 mapping 2: profile panel (radius/spacing/backdrop) + eased fades.

    Boxed kinds get a rounded vector panel sized from the calibrated text
    estimate (never narrower than the libass text); the headline keeps its
    outline. The card's own colour, size and position are unchanged.
    """
    start, end = _ass_time(g["start_ms"]), _ass_time(g["end_ms"])
    duration = g["end_ms"] - g["start_ms"]
    easing = gs["easing"]
    if effect and easing == "ease_out":  # pop scale decelerates like the fade
        effect = effect.replace(r",\fscx100", r",0.5,\fscx100", 1)
    rows = []
    box = card_box(g["text"], g["kind"], size, gs)
    if box is not None:
        w, h = box
        panel = (fr"\an5{pos}\bord0\shad0\c{_ass_color(gs['panel'])}"
                 + _fade("30", "1a", fade_in, fade_out, duration, easing) + effect + r"\p1")
        rows.append(f"Dialogue: 1,{start},{end},Graphic,,0,0,0,,{{{panel}}}"
                    f"{_rounded_box(w, h, gs['corner_radius_px'])}\n")
        text_tags = (fr"\an5{pos}\fn{font}\fs{size}\c{color}\bord0\shad0"
                     + _fade("00", "alpha", fade_in, fade_out, duration, easing) + effect)
        rows.append(f"Dialogue: 2,{start},{end},GraphicHeadline,,0,0,0,,{{{text_tags}}}{line}\n")
    else:
        text_tags = (fr"\an5{pos}\fn{font}\fs{size}\c{color}\bord5\shad0"
                     + _fade("00", "alpha", fade_in, fade_out, duration, easing) + effect)
        rows.append(f"Dialogue: 1,{start},{end},GraphicHeadline,,0,0,0,,{{{text_tags}}}{line}\n")
    return rows
