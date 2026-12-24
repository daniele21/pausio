"""Composable graphic compositions (W2-D): one bounded, typed diagram primitive.

A composition is a short (1.2–8 s) output-timed panel the AI Director or the
creator assembles from a few typed elements (title, text, value, step, arrow,
badge, divider, icon) inside a box given in percent of the 1080x1920 canvas,
with one of five deterministic layouts (stack, row, flow, compare, verdict),
an optional sequential reveal and bounded enter/exit motion. It is data, never
markup: no free ASS, SVG, HTML, font, colour, path or URL is accepted; colours
come from tones mapped to the active style profile tokens, icons from a small
built-in vector set (``composition_render``).

This module is the strict schema: ``validate_composition`` is called by the v11
reducer (``graphic.composition.add/update``) and depends only on the payload
and the montage duration, never on the style profile, so a saved history
replays identically whatever profile is applied later. Text fit is an
authoring-time gate (``composition_layout``) in the shared edit path.

Pure: no FFmpeg, I/O, network or model access.
"""
from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any

MAX_COMPOSITIONS = 12
MAX_ELEMENTS = 8
MAX_TITLES = 2
MIN_DURATION_MS, MAX_DURATION_MS = 1200, 8000
EFFECT_MS = (120, 600)          # enter / exit animation bounds
STEP_MS = (150, 1500)           # sequential reveal interval bounds
MIN_HOLD_MS = 800               # last revealed element stays fully visible at least this long
LAYOUTS = ("stack", "row", "flow", "compare", "verdict")
ELEMENT_KINDS = ("title", "text", "value", "step", "arrow", "badge", "divider", "icon")
TONES = ("neutral", "positive", "negative", "accent")
ICONS = ("check", "cross", "arrow", "warning", "code", "gear")
EFFECTS = ("fade", "slide", "pop")
REVEAL_MODES = ("all", "sequential")
TEXT_LIMITS = {"title": 48, "text": 72, "value": 16, "step": 32, "badge": 32}
LABEL_MAX = 24
SEPARATORS = frozenset({"arrow", "divider"})
# kind -> (required keys, optional keys)
ELEMENT_FIELDS: dict[str, tuple[frozenset, frozenset]] = {
    "title": (frozenset({"kind", "text", "tone"}), frozenset({"emphasis"})),
    "text": (frozenset({"kind", "text", "tone"}), frozenset({"emphasis"})),
    "value": (frozenset({"kind", "text", "tone"}), frozenset({"label", "emphasis"})),
    "step": (frozenset({"kind", "text", "tone"}), frozenset({"label", "icon", "emphasis"})),
    "badge": (frozenset({"kind", "text", "tone"}), frozenset({"icon"})),
    "arrow": (frozenset({"kind", "tone"}), frozenset()),
    "divider": (frozenset({"kind", "tone"}), frozenset()),
    "icon": (frozenset({"kind", "icon", "tone"}), frozenset()),
}
ROW_FIELDS = frozenset({"id", "start_ms", "duration_ms", "layout", "box", "panel", "elements",
                        "reveal", "enter", "exit"})
BOX_FIELDS = frozenset({"x_pct", "y_pct", "w_pct", "h_pct"})
BOX_BOUNDS = {"x_pct": (0, 80), "y_pct": (0, 90), "w_pct": (20, 100), "h_pct": (10, 70)}
# Body kinds each layout accepts (titles are always a leading header).
LAYOUT_KINDS = {
    "stack": frozenset(ELEMENT_KINDS) - {"title"},
    "row": frozenset({"text", "value", "step", "badge", "icon", "arrow", "divider"}),
    "flow": frozenset({"step", "arrow", "icon"}),
    "compare": frozenset({"text", "value", "step", "badge", "icon", "arrow", "divider"}),
    "verdict": frozenset({"text", "value", "step", "badge", "icon", "arrow"}),
}
_ID = re.compile(r"^[0-9a-f]{32}$")
# Characters libass may draw as tofu or that hide/redirect text (bidi, zero
# width, private use, surrogates, unassigned) are rejected, not replaced.
_BAD_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


class CompositionError(ValueError):
    """Strict, non-echoing schema failure (Italian, user-facing)."""


def _fail(message: str) -> None:
    raise CompositionError("Composizione: " + message)


def _int(value: Any, low: int, high: int, label: str) -> int:
    if type(value) is not int or not low <= value <= high:
        _fail(f"{label} deve essere un intero {low}–{high}.")
    return value


def _text(value: Any, limit: int, label: str) -> str:
    if (not isinstance(value, str) or value != value.strip() or not 1 <= len(value) <= limit
            or "  " in value or any(ch in "{}\\" for ch in value)
            or any(ord(ch) > 0xFFFF or unicodedata.category(ch) in _BAD_CATEGORIES for ch in value)):
        _fail(f"{label}: 1–{limit} caratteri su una riga, senza {{ }} \\, caratteri di controllo o emoji.")
    return value


def _element(raw: Any, index: int) -> dict:
    label = f"elemento {index + 1}"
    if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str) or raw["kind"] not in ELEMENT_FIELDS:
        _fail(f"{label}: tipo non supportato.")
    required, optional = ELEMENT_FIELDS[raw["kind"]]
    if not required <= set(raw) <= required | optional:
        _fail(f"{label}: campi mancanti o non ammessi per {raw['kind']}.")
    if not isinstance(raw["tone"], str) or raw["tone"] not in TONES:
        _fail(f"{label}: tono non supportato.")
    out = {"kind": raw["kind"], "tone": raw["tone"]}
    if "text" in required:
        out["text"] = _text(raw["text"], TEXT_LIMITS[raw["kind"]], label)
    if "label" in raw:
        out["label"] = _text(raw["label"], LABEL_MAX, label + " (etichetta)")
    if "icon" in raw:
        if not isinstance(raw["icon"], str) or raw["icon"] not in ICONS:
            _fail(f"{label}: icona non disponibile.")
        out["icon"] = raw["icon"]
    if "emphasis" in raw:
        if type(raw["emphasis"]) is not bool:
            _fail(f"{label}: emphasis deve essere true o false.")
        out["emphasis"] = raw["emphasis"]
    return out


def split_header(elements: list[dict]) -> tuple[list[int], list[int]]:
    """(leading title indexes, body indexes)."""
    head = 0
    while head < len(elements) and elements[head]["kind"] == "title":
        head += 1
    return list(range(head)), list(range(head, len(elements)))


def _structure(layout: str, elements: list[dict]) -> None:
    header, body = split_header(elements)
    if len(header) > MAX_TITLES:
        _fail(f"al massimo {MAX_TITLES} titoli, all'inizio.")
    kinds = [elements[i]["kind"] for i in body]
    if not kinds:
        _fail("serve almeno un elemento oltre al titolo.")
    if any(k not in LAYOUT_KINDS[layout] for k in kinds):
        _fail(f"il layout {layout} non accetta uno degli elementi (i titoli vanno solo all'inizio).")
    if kinds[0] in SEPARATORS or kinds[-1] in SEPARATORS or any(
            a in SEPARATORS and b in SEPARATORS for a, b in zip(kinds, kinds[1:])):
        _fail("frecce e divisori stanno solo fra due elementi.")
    items = [k for k in kinds if k not in SEPARATORS]
    if layout == "row" and not 2 <= len(items) <= 4:
        _fail("il layout row affianca da 2 a 4 elementi.")
    if layout == "flow" and not 2 <= kinds.count("step") <= 5:
        _fail("il layout flow richiede da 2 a 5 passaggi (step).")
    if layout == "compare":
        seps = [i for i, k in enumerate(kinds) if k in SEPARATORS]
        if len(seps) != 1 or not 1 <= seps[0] <= 3 or not 1 <= len(kinds) - seps[0] - 1 <= 3:
            _fail("il confronto ha due lati (1–3 elementi ciascuno) separati da una sola freccia o divisore.")
    if layout == "verdict":
        if kinds.count("badge") != 1:
            _fail("il verdetto richiede esattamente un badge.")
        at = kinds.index("badge")
        before, after = kinds[:at], kinds[at + 1:]
        if not 1 <= len([k for k in before if k not in SEPARATORS]) <= 3 or (before and before[-1] in SEPARATORS):
            _fail("prima del badge servono da 1 a 3 fatti.")
        if any(k != "text" for k in after) or len(after) > 2:
            _fail("dopo il badge sono ammessi al massimo 2 testi di motivazione.")


def reveal_units(row: dict) -> list[int]:
    """Reveal unit per element: -1 = with the panel; separators join the next item."""
    elements = row["elements"]
    header, body = split_header(elements)
    units = [-1] * len(elements)
    unit = 0
    for i in body:
        units[i] = unit
        if elements[i]["kind"] not in SEPARATORS:
            unit += 1
    return units


def timing(row: dict) -> dict:
    """Relative reveal timing (ms from composition start); pure and deterministic."""
    units = reveal_units(row)
    count = max(units) + 1 if units else 0
    enter, exit_ = row["enter"]["duration_ms"], row["exit"]["duration_ms"]
    sequential = row["reveal"]["mode"] == "sequential"
    step = row["reveal"]["step_ms"]
    item_ms = min(enter, max(EFFECT_MS[0], step)) if sequential else enter
    offsets = [0 if u < 0 or not sequential else enter + u * step for u in units]
    last = max(offsets, default=0)
    exit_start = row["duration_ms"] - exit_
    return {"appear_ms": offsets, "item_ms": item_ms, "units": count, "all_visible_ms": last + item_ms,
            "exit_start_ms": exit_start, "full_hold_ms": exit_start - last - item_ms}


def validate_composition(raw: Any, total_ms: int) -> dict:
    """Strict row; unknown fields fail closed. Returns a normalized deep copy."""
    if not isinstance(raw, dict) or set(raw) != ROW_FIELDS:
        _fail("campi obbligatori mancanti o sconosciuti.")
    if type(raw["id"]) is not str or not _ID.fullmatch(raw["id"]):
        _fail("ID non valido.")
    start = raw["start_ms"]
    duration = _int(raw["duration_ms"], MIN_DURATION_MS, MAX_DURATION_MS, "duration_ms")
    if type(start) is not int or start < 0 or type(total_ms) is not int or start + duration > total_ms:
        _fail("deve restare dentro la durata del video montato.")
    if not isinstance(raw["layout"], str) or raw["layout"] not in LAYOUTS:
        _fail("layout non supportato.")
    box = raw["box"]
    if not isinstance(box, dict) or set(box) != BOX_FIELDS:
        _fail("box richiede x_pct, y_pct, w_pct, h_pct.")
    for key, (low, high) in BOX_BOUNDS.items():
        _int(box[key], low, high, "box." + key)
    if box["x_pct"] + box["w_pct"] > 100 or box["y_pct"] + box["h_pct"] > 100:
        _fail("il box deve restare dentro il fotogramma (x+w e y+h al massimo 100).")
    if type(raw["panel"]) is not bool:
        _fail("panel deve essere true o false.")
    items = raw["elements"]
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ELEMENTS:
        _fail(f"da 1 a {MAX_ELEMENTS} elementi.")
    elements = [_element(item, i) for i, item in enumerate(items)]
    _structure(raw["layout"], elements)
    reveal = raw["reveal"]
    if not isinstance(reveal, dict) or set(reveal) != {"mode", "step_ms"} or reveal["mode"] not in REVEAL_MODES:
        _fail("reveal richiede mode (all|sequential) e step_ms.")
    if reveal["mode"] == "all":
        _int(reveal["step_ms"], 0, 0, "reveal.step_ms (con mode all)")
    else:
        _int(reveal["step_ms"], *STEP_MS, "reveal.step_ms")
    motion = {}
    for key in ("enter", "exit"):
        value = raw[key]
        if not isinstance(value, dict) or set(value) != {"effect", "duration_ms"} or value["effect"] not in EFFECTS:
            _fail(f"{key} richiede effect (fade|slide|pop) e duration_ms.")
        motion[key] = {"effect": value["effect"], "duration_ms": _int(value["duration_ms"], *EFFECT_MS, key + ".duration_ms")}
    row = {"id": raw["id"], "start_ms": start, "duration_ms": duration, "layout": raw["layout"],
           "box": {k: box[k] for k in ("x_pct", "y_pct", "w_pct", "h_pct")}, "panel": raw["panel"],
           "elements": elements, "reveal": {"mode": reveal["mode"], "step_ms": reveal["step_ms"]}, **motion}
    if timing(row)["full_hold_ms"] < MIN_HOLD_MS:
        _fail(f"rivelazione troppo lunga: l'ultimo elemento deve restare visibile almeno {MIN_HOLD_MS} ms "
              "prima dell'uscita (allunga la durata, riduci step_ms o gli elementi).")
    return row


def validate_compositions(rows: Any, total_ms: int) -> None:
    if not isinstance(rows, (list, tuple)) or len(rows) > MAX_COMPOSITIONS:
        _fail(f"massimo {MAX_COMPOSITIONS} composizioni per montaggio.")
    seen: set[str] = set()
    previous_end = 0
    for row in sorted(rows, key=lambda r: (r.get("start_ms", -1) if isinstance(r, dict) and type(r.get("start_ms")) is int
                                           else -1)):
        item = validate_composition(row, total_ms)
        if item["id"] in seen or item["start_ms"] < previous_end:
            _fail("ID duplicato o composizioni sovrapposte nel tempo (una alla volta).")
        seen.add(item["id"])
        previous_end = item["start_ms"] + item["duration_ms"]


def redact(row: dict) -> dict:
    """Text-free copy (no text consent): element kinds, tones and icons only."""
    out = copy.deepcopy(row)
    out["elements"] = [{k: v for k, v in e.items() if k not in ("text", "label")} for e in out["elements"]]
    return out


# ------------------------------------------------------------- worked examples
# The three review examples (original designs, Italian content). Used by the D1
# descriptor ``examples``, the Studio "Composizioni" starting points, the
# social-motion-design skill and the tests (each one renders and fits).

def _row(ident: str, layout: str, box: tuple[int, int, int, int], elements: list[dict], *, duration: int,
         step: int, enter: str = "fade", exit_: str = "fade", start: int = 1000) -> dict:
    return {"id": ident, "start_ms": start, "duration_ms": duration, "layout": layout,
            "box": dict(zip(("x_pct", "y_pct", "w_pct", "h_pct"), box)), "panel": True, "elements": elements,
            "reveal": {"mode": "sequential" if step else "all", "step_ms": step},
            "enter": {"effect": enter, "duration_ms": 280}, "exit": {"effect": exit_, "duration_ms": 220}}


EXAMPLES: dict[str, dict] = {
    "before_after": _row("a1" * 16, "compare", (6, 9, 88, 30), [
        {"kind": "title", "text": "Cosa cambia nel lavoro", "tone": "neutral"},
        {"kind": "step", "label": "Prima", "text": "Scrivere codice", "tone": "neutral"},
        {"kind": "arrow", "tone": "accent"},
        {"kind": "step", "label": "Adesso", "text": "Progettare soluzioni", "tone": "accent", "emphasis": True},
    ], duration=3200, step=600, enter="slide"),
    "process_flow": _row("b2" * 16, "flow", (6, 9, 88, 26), [
        {"kind": "title", "text": "Il processo", "tone": "neutral"},
        {"kind": "step", "text": "Requisiti", "tone": "neutral"},
        {"kind": "arrow", "tone": "accent"},
        {"kind": "step", "text": "Codice", "tone": "neutral", "icon": "code"},
        {"kind": "arrow", "tone": "accent"},
        {"kind": "step", "text": "Verifica", "tone": "positive", "icon": "check"},
    ], duration=3400, step=550, enter="pop"),
    "rule_example": _row("c3" * 16, "verdict", (6, 9, 88, 36), [
        {"kind": "value", "label": "Pagamento", "text": "100 €", "tone": "neutral"},
        {"kind": "value", "label": "Rimborso richiesto", "text": "120 €", "tone": "negative"},
        {"kind": "badge", "text": "Requisito non rispettato", "tone": "negative"},
        {"kind": "text", "text": "Il rimborso non può superare il pagamento", "tone": "neutral"},
    ], duration=4600, step=650, enter="fade"),
}


def catalog() -> dict:
    """Read-only discovery (Studio, MCP ``pausio_get_scene_templates``)."""
    return {
        "command": "graphic.composition.add", "timebase": "output", "canvas_px": {"w": 1080, "h": 1920},
        "duration_ms": {"min": MIN_DURATION_MS, "max": MAX_DURATION_MS, "recommended": [2000, 4000]},
        "max_compositions": MAX_COMPOSITIONS, "max_elements": MAX_ELEMENTS, "max_titles": MAX_TITLES,
        "layouts": {
            "stack": "Vertical list (title, short text, badge, icon); arrows point down.",
            "row": "2–4 items side by side (values, steps); arrows/dividers between them.",
            "flow": "2–5 steps with arrows; horizontal when it fits, otherwise vertical.",
            "compare": "Two sides (1–3 items each) split by one arrow or divider: before/after, A vs B.",
            "verdict": "1–3 facts in a row, one badge (the verdict), up to 2 reason texts.",
        },
        "elements": {k: {"required": sorted(r - {"kind"}), "optional": sorted(o),
                         **({"max_length": TEXT_LIMITS[k]} if k in TEXT_LIMITS else {})}
                     for k, (r, o) in ELEMENT_FIELDS.items()},
        "label_max_length": LABEL_MAX, "tones": list(TONES), "icons": list(ICONS), "effects": list(EFFECTS),
        "reveal": {"modes": list(REVEAL_MODES), "step_ms": list(STEP_MS), "all_requires_step_ms": 0},
        "effect_ms": list(EFFECT_MS), "min_hold_ms": MIN_HOLD_MS,
        "box_pct": {k: list(v) for k, v in BOX_BOUNDS.items()},
        "rules": ["titles only at the start; arrows/dividers only between two items",
                  "the box is the maximum area: the panel hugs its content from the top edge of the box",
                  "text wraps (title 2, text 3, step/badge 2 lines) and shrinks to a minimum size; beyond that "
                  "the edit is rejected with text_overflow",
                  "colours come from tones mapped to the active style profile and are contrast-checked",
                  "the last revealed element stays fully visible >= min_hold_ms before the exit",
                  "show key facts (values, steps, verdict) — do not repeat the spoken sentence",
                  "one composition at a time; keep it 2–4 s unless it must be read"],
        "examples": copy.deepcopy(EXAMPLES),
    }
