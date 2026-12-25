"""Bounded editorial layout/motion recipes (SP-04): read-only expansion only.

A recipe is NOT a command, renderer or second compositor. ``expand`` turns a
versioned request ``{recipe_version, layout, beat, start_ms, duration_ms,
slots[, motion]}`` into a short list of EXISTING typed v11 commands
(``graphic.overlay.add``, ``scene.template.add``, ``image.overlay.add``)
plus a geometry/timing report. Studio and the Director dry-run that list
through the shared D2 validator and apply it with the normal batch/stage/apply
path, so replay, undo, import and rendering are exactly those of the commands.

Geometry first: single-line text fit at the real font size (calibrated
libass estimate, ``text_fit``), the style profile's safe area, caption
clearance from the active caption config (cue timing only, never text),
missing-media fallback, scene overlap, dwell and a motion cap. Facts that
cannot be computed are ``unknown`` (face position: there is no face data).

Pure and deterministic: same request + same project facts -> same commands
and IDs. No FFmpeg, I/O, network, model or arbitrary text/paths/URLs.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from pausio.captions import CAPTION_PRESETS
from pausio.graphic_overlays import PANEL_KINDS
from pausio.scene_templates import TEMPLATES
from pausio.style_profiles import ANCHOR_POSITIONS
from pausio.text_fit import fit_font_size, line_height, text_width
from pausio import modular_scene_layout as modular

FORMAT = "pausio.scene_recipe"
RECIPE_VERSION = 1
W, H = 1080, 1920
MOTIONS = ("standard", "static")
_DATE = re.compile(r"^(?:19|20)\d{2}(?:-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?)?$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
# Profile-less defaults (the clean_tech values): safe area and card type.
_SAFE_DEFAULT = {"top_pct": 8, "bottom_pct": 14, "side_pct": 6}
_LEGACY_FONTS = {"headline": "Arial", "stat": "Impact", "code": "Courier New", "tip": "Avenir Next"}
_LEGACY_TEXT, _LEGACY_ACCENT = "#FFFFFF", "#4DE3FF"
MIN_CARD_FONT = 40
MAX_SCENE_MOTION_SHARE = 0.5  # entrance+exit may use at most half of a beat

_TEXT = "text"
LAYOUTS: dict[str, dict[str, Any]] = {
    "speaker_only": {
        "label": "Solo speaker", "beats": ("hook", "keyword", "lower_third", "takeaway",
                                          "concept_comparison", "process"),
        "intent": "Face stays full-frame; one short card in the upper safe area (or a lower third above captions).",
    },
    "speaker_corner_evidence": {
        "label": "Speaker + prova in angolo", "beats": ("evidence", "stat", "comparison"),
        "intent": "Face stays visible; evidence image or a number sits in an upper corner with its source and date.",
    },
    "fullframe_evidence_then_speaker": {
        "label": "Prova a tutto schermo, poi speaker", "beats": ("evidence", "stat", "comparison"),
        "max_duration_ms": 3500,
        "intent": "A short (<= 3.5 s) evidence or metric takeover, then back to the face. Rare, never periodic.",
    },
    "intentional_split": {
        "label": "Split intenzionale", "beats": ("stat",), "min_duration_ms": 5000, "max_duration_ms": 7000,
        "intent": "Only when a percentage and its three supporting points must be read while the speaker talks.",
    },
}
BEATS: dict[str, dict[str, Any]] = {
    "hook": {"label": "Gancio / titolo", "duration": (1200, 4000), "recommended_ms": 2200,
             "slots": [{"key": "title", "type": _TEXT, "max_length": 42, "required": True,
                        "label": "Titolo d'apertura"}]},
    "keyword": {"label": "Parola chiave", "duration": (900, 3000), "recommended_ms": 1600,
                "slots": [{"key": "keyword", "type": _TEXT, "max_length": 24, "required": True,
                           "label": "Parola o termine"}]},
    "lower_third": {"label": "Sottopancia", "duration": (1500, 5000), "recommended_ms": 3000,
                    "slots": [{"key": "name", "type": _TEXT, "max_length": 32, "required": True, "label": "Nome"},
                              {"key": "role", "type": _TEXT, "max_length": 40, "required": False,
                               "label": "Ruolo o contesto"}]},
    "takeaway": {"label": "Messaggio finale", "duration": (1200, 6000), "recommended_ms": 2800,
                 "slots": [{"key": "text", "type": _TEXT, "max_length": 52, "required": True,
                            "label": "Cosa ricordare"},
                           {"key": "kicker", "type": _TEXT, "max_length": 28, "required": False,
                            "label": "Etichetta (opzionale, usa card strutturata)"},
                           {"key": "subline", "type": _TEXT, "max_length": 54, "required": False,
                            "label": "Dettaglio breve (opzionale)"}]},
    "concept_comparison": {"label": "Confronto concettuale", "duration": (1400, 7000), "recommended_ms": 3200,
                           "slots": [{"key": "left_label", "type": _TEXT, "max_length": 16, "required": True,
                                      "label": "Prima etichetta"},
                                     {"key": "left_text", "type": _TEXT, "max_length": 34, "required": True,
                                      "label": "Primo concetto"},
                                     {"key": "right_label", "type": _TEXT, "max_length": 16, "required": True,
                                      "label": "Seconda etichetta"},
                                     {"key": "right_text", "type": _TEXT, "max_length": 34, "required": True,
                                      "label": "Secondo concetto"}]},
    "process": {"label": "Diagramma di processo", "duration": (1600, 8000), "recommended_ms": 3600,
                "slots": [{"key": "heading", "type": _TEXT, "max_length": 34, "required": True,
                           "label": "Titolo processo"},
                          {"key": "step_one", "type": _TEXT, "max_length": 20, "required": True,
                           "label": "Passaggio 1"},
                          {"key": "step_two", "type": _TEXT, "max_length": 20, "required": True,
                           "label": "Passaggio 2"},
                          {"key": "step_three", "type": _TEXT, "max_length": 20, "required": True,
                           "label": "Passaggio 3"}]},
    "evidence": {"label": "Fonte / prova", "duration": (1500, 6000), "recommended_ms": 3000,
                 "slots": [{"key": "source", "type": _TEXT, "max_length": 40, "required": True,
                            "label": "Fonte (testata, sito, documento)"},
                           {"key": "date", "type": "date", "required": True, "label": "Data (AAAA, AAAA-MM o AAAA-MM-GG)"},
                           {"key": "claim", "type": _TEXT, "max_length": 48, "required": False,
                            "label": "Cosa dimostra (frase verificata)"},
                           {"key": "image", "type": "asset", "required": False,
                            "label": "Immagine di prova del progetto (facoltativa)"}]},
    "stat": {"label": "Un numero", "duration": (1500, 7000), "recommended_ms": 2800,
             "slots": [{"key": "value", "type": _TEXT, "max_length": 13, "required": True, "label": "Valore esatto"},
                       {"key": "unit", "type": _TEXT, "max_length": 22, "required": True, "label": "Unità"},
                       {"key": "context", "type": _TEXT, "max_length": 35, "required": False,
                        "label": "Contesto (obbligatorio a tutto schermo e nello split)"},
                       {"key": "source", "type": _TEXT, "max_length": 28, "required": True, "label": "Fonte"},
                       {"key": "date", "type": "date", "required": True, "label": "Data"},
                       {"key": "point_one", "type": _TEXT, "max_length": 30, "required": False,
                        "label": "Punto 1 (solo split)"},
                       {"key": "point_two", "type": _TEXT, "max_length": 30, "required": False,
                        "label": "Punto 2 (solo split)"},
                       {"key": "point_three", "type": _TEXT, "max_length": 30, "required": False,
                        "label": "Punto 3 (solo split)"}]},
    "comparison": {"label": "Confronto", "duration": (1800, 6000), "recommended_ms": 3000,
                   "slots": [{"key": "left_label", "type": _TEXT, "max_length": 16, "required": True,
                              "label": "Prima etichetta"},
                             {"key": "left_value", "type": _TEXT, "max_length": 10, "required": True,
                              "label": "Primo valore"},
                             {"key": "right_label", "type": _TEXT, "max_length": 16, "required": True,
                              "label": "Seconda etichetta"},
                             {"key": "right_value", "type": _TEXT, "max_length": 10, "required": True,
                              "label": "Secondo valore"},
                             {"key": "source", "type": _TEXT, "max_length": 28, "required": True, "label": "Fonte"},
                             {"key": "date", "type": "date", "required": True, "label": "Data"}]},
}
for _beat in ("concept_comparison", "process", "takeaway"):
    BEATS[_beat]["slots"].extend(dict(field, required=False) for field in modular.PLACEMENT_FIELDS)

# Text boxes of the scene templates a recipe can emit (centre y, size, bold, max width).
_SCENE_TEXT = {
    "metric_spotlight": {"heading": (420, 51, True), "number": (810, 183, True), "unit": (1004, 78, True),
                         "detail": (1320, 39, False), "source_note": (1638, 27, False)},
    "dashboard_split": {"title": (169, 54, True), "task_one": (327, 39, True), "task_two": (470, 39, True),
                        "task_three": (612, 39, True), "budget": (935, 40, True)},
}
_SCENE_MAX_WIDTH = {"task_one": 750, "task_two": 750, "task_three": 750, "budget": 780,
                    "left_label": 380, "right_label": 380, "heading": 860, "kicker": 860}



class RecipeError(ValueError):
    """Bounded, non-echoing request failure (Italian, user-facing)."""


# ------------------------------------------------------------------ catalog

def catalog() -> dict:
    """Read-only discovery for Studio and MCP (``pausio_get_scene_templates``)."""
    return {
        "format": FORMAT, "recipe_version": RECIPE_VERSION,
        "layouts": [{"id": k, "label": v["label"], "intent": v["intent"], "beats": list(v["beats"]),
                     **({"min_duration_ms": v["min_duration_ms"]} if "min_duration_ms" in v else {}),
                     **({"max_duration_ms": v["max_duration_ms"]} if "max_duration_ms" in v else {})}
                    for k, v in LAYOUTS.items()],
        "beats": [{"id": k, "label": v["label"], "min_duration_ms": v["duration"][0],
                   "max_duration_ms": v["duration"][1], "recommended_ms": v["recommended_ms"],
                   "slots": copy.deepcopy(v["slots"])} for k, v in BEATS.items()],
        "motions": list(MOTIONS),
        "request": {"recipe_version": RECIPE_VERSION, "layout": "speaker_only", "beat": "hook",
                    "start_ms": 1000, "duration_ms": 2200, "slots": {"title": "Il titolo verificato"},
                    "motion": "standard"},
        "expands_to": ["graphic.overlay.add", "scene.template.add", "image.overlay.add"],
        "how": "Dry-run with pausio_validate_montage_edits {recipe: <request>} (Studio: Ricette scena). The "
               "result's recipe.commands are ordinary typed commands: stage/apply them unchanged. Recipe "
               "issues with severity error also appear in errors; ok is false until they are fixed.",
        "rules": ["date and source are required for evidence, stat and comparison beats",
                  "an evidence image must be an existing project image asset; without it a text source card "
                  "is used (never labelled or styled as a screenshot)",
                  "legacy graphic cards: one line, shrink to >= 40 px; modular scenes: measured per-field width, up to two lines for body text and bounded shrink, otherwise overflow",
                  "modular overlay y_offset_pct 0–45, scale_pct 80–100; face clearance remains unknown",
                  "graphic cards cannot span a cut (they are anchored to one clip)",
                  "captions: 2 lines assumed at the active caption position; face position unknown"],
    }


# ------------------------------------------------------------------ request

def _slot(spec: dict, value: Any) -> Any:
    label = spec["key"]
    if spec["type"] == "integer":
        if type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
            raise RecipeError(f"Ricetta: {label} deve essere un intero tra {spec['minimum']} e {spec['maximum']}.")
        return value
    if spec["type"] == "date":
        if not isinstance(value, str) or not _DATE.fullmatch(value):
            raise RecipeError(f"Ricetta: {label} deve essere una data AAAA, AAAA-MM o AAAA-MM-GG.")
        return value
    if spec["type"] == "asset":
        if not isinstance(value, str) or not _SHA.fullmatch(value):
            raise RecipeError(f"Ricetta: {label} deve essere l'ID (SHA-256) di un'immagine del progetto.")
        return value
    if (not isinstance(value, str) or value != value.strip() or not 1 <= len(value) <= spec["max_length"]
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise RecipeError(f"Ricetta: {label} deve avere 1–{spec['max_length']} caratteri su una riga.")
    return value


def validate_request(raw: Any) -> dict:
    """Strict request check; unknown fields/slots fail closed."""
    keys = {"recipe_version", "layout", "beat", "start_ms", "duration_ms", "slots"}
    if not isinstance(raw, dict) or not keys <= set(raw) <= keys | {"motion"}:
        raise RecipeError("Ricetta: usa recipe_version, layout, beat, start_ms, duration_ms, slots (e motion).")
    if raw["recipe_version"] != RECIPE_VERSION or type(raw["recipe_version"]) is not int:
        raise RecipeError("Ricetta: versione non supportata.")
    layout, beat = raw["layout"], raw["beat"]
    if not isinstance(layout, str) or layout not in LAYOUTS:
        raise RecipeError("Ricetta: layout sconosciuto.")
    if not isinstance(beat, str) or beat not in LAYOUTS[layout]["beats"]:
        raise RecipeError("Ricetta: questo momento editoriale non è disponibile per il layout scelto.")
    motion = raw.get("motion", "standard")
    if motion not in MOTIONS:
        raise RecipeError("Ricetta: motion deve essere standard o static.")
    start, duration = raw["start_ms"], raw["duration_ms"]
    spec, lay = BEATS[beat], LAYOUTS[layout]
    low = max(spec["duration"][0], lay.get("min_duration_ms", 0))
    high = min(spec["duration"][1], lay.get("max_duration_ms", 10 ** 9))
    if type(start) is not int or type(duration) is not int or start < 0 or not low <= duration <= high:
        raise RecipeError(f"Ricetta: durata {low}–{high} ms e inizio >= 0 (tempo del video montato).")
    slots = raw["slots"]
    specs = {s["key"]: s for s in spec["slots"]}
    if not isinstance(slots, dict) or set(slots) - set(specs):
        raise RecipeError("Ricetta: campi sconosciuti per questo momento.")
    out = {}
    for key, s in specs.items():
        if key in slots:
            out[key] = _slot(s, slots[key])
        elif s["required"]:
            raise RecipeError(f"Ricetta: il campo {key} è obbligatorio.")
    if layout == "intentional_split":
        if not re.fullmatch(r"(?:100|[1-9]?\d)%?", out["value"]):
            raise RecipeError("Ricetta: nello split il valore deve essere una percentuale intera 0–100.")
        for key in ("context", "point_one", "point_two", "point_three"):
            if key not in out:
                raise RecipeError(f"Ricetta: nello split il campo {key} è obbligatorio.")
    elif beat == "stat":
        if any(k in out for k in ("point_one", "point_two", "point_three")):
            raise RecipeError("Ricetta: i punti 1–3 valgono solo per lo split intenzionale.")
        if layout == "fullframe_evidence_then_speaker" and "context" not in out:
            raise RecipeError("Ricetta: a tutto schermo il contesto è obbligatorio.")
    return {"recipe_version": RECIPE_VERSION, "layout": layout, "beat": beat, "start_ms": start,
            "duration_ms": duration, "slots": out, "motion": motion}


# ------------------------------------------------------------------ context

def context(tape, *, assets: list[dict] | None = None) -> dict:
    """Project facts a recipe needs (timing and geometry only, no caption text)."""
    from pausio.project_commands import multi_output_captions, multi_output_clips, multi_output_graphics
    clips = multi_output_clips(tape)
    by_clip = {c["clip_id"]: c for c in clips}

    def output(fx):
        c = by_clip.get(fx["segment_id"])
        return None if c is None else (fx["start_ms"] - c["start_ms"] + c["output_start_ms"],
                                       fx["end_ms"] - c["start_ms"] + c["output_start_ms"])
    view = tape.view
    config = view.caption_config or dict(CAPTION_PRESETS.get(view.caption_style, CAPTION_PRESETS["social"]))
    return {
        "clips": [{k: c[k] for k in ("clip_id", "start_ms", "end_ms", "output_start_ms", "output_end_ms")}
                  for c in clips],
        "duration_ms": clips[-1]["output_end_ms"] if clips else 0,
        "caption_config": dict(config),
        "cues": [(c["start_ms"], c["end_ms"]) for c in multi_output_captions(tape)],
        "style_profile": copy.deepcopy(view.style_profile),
        "graphics": [(g["start_ms"], g["end_ms"]) for g in multi_output_graphics(tape)],
        "scenes": [(s["start_ms"], s["start_ms"] + s["duration_ms"]) for s in view.scene_templates],
        "image_count": len(view.image_overlays),
        "motion": [span for span in (output(fx) for fx in view.video_fx) if span],
        "assets": {a["sha256"]: {"filename": a["filename"], "role": a.get("role"),
                                 "width": a.get("width"), "height": a.get("height")}
                   for a in (assets or []) if isinstance(a, dict) and isinstance(a.get("sha256"), str)},
    }


# ------------------------------------------------------------------ expansion

class _Plan:
    def __init__(self, request: dict, ctx: dict):
        self.r, self.ctx = request, ctx
        profile = ctx.get("style_profile")
        self.tokens = profile["resolved"] if profile else None
        self.mapping = (profile or {}).get("graphics_mapping", 1) if profile else None
        safe = self.tokens["safe_area"] if self.tokens else _SAFE_DEFAULT
        self.safe = {"top_px": round(H * safe["top_pct"] / 100), "bottom_px": round(H * (100 - safe["bottom_pct"]) / 100),
                     "side_px": round(W * safe["side_pct"] / 100)}
        self.start, self.end = request["start_ms"], request["start_ms"] + request["duration_ms"]
        self.commands: list[dict] = []
        self.layers: list[dict] = []
        self.issues: list[dict] = []
        self.fallbacks: list[str] = []
        self.fit: list[dict] = []
        self.boxes: list[tuple[int, dict, str]] = []  # (command index, box px, "card"|"image"|"scene_text")
        self.image_box: dict | None = None

    def issue(self, code: str, severity: str, message: str, index: int | None = None) -> None:
        self.issues.append({"code": code, "severity": severity, "message": message,
                            **({"command_index": index} if index is not None else {})})

    def ident(self, n: int) -> str:
        raw = json.dumps([FORMAT, self.r, n], sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    # profile-derived defaults ------------------------------------------------
    def anchor(self) -> str:
        return self.tokens["graphics"]["anchor"] if self.tokens else "upper_center"

    def card_font(self, kind: str) -> tuple[str, int]:
        if kind == "code":
            return "Courier New", 700
        if self.tokens:
            return self.tokens["type"]["secondary_family"], self.tokens["type"]["secondary_weight"]
        return _LEGACY_FONTS[kind], 700

    def size(self, scale: float = 1.0) -> int:
        base = self.tokens["graphics"]["font_size"] if self.tokens else 60
        return max(36, min(104, round(base * scale)))

    def color(self, accent: bool) -> str:
        if self.tokens:
            return self.tokens["palette"]["accent" if accent else "text"]
        return _LEGACY_ACCENT if accent else _LEGACY_TEXT

    def animation(self, preferred: str) -> str:
        return "fade" if self.r["motion"] == "static" else preferred

    def motion_ms(self) -> int:
        return self.tokens["motion"]["duration_ms"] if self.tokens else 180

    # commands ------------------------------------------------------------------
    def clip(self) -> dict | None:
        for c in self.ctx["clips"]:
            if c["output_start_ms"] <= self.start and self.end <= c["output_end_ms"]:
                return c
        return None

    def graphic(self, text: str, kind: str, animation: str, *, y_pct: int, x_pct: int | None = None,
                accent: bool = False, scale: float = 1.0) -> None:
        index = len(self.commands)
        clip = self.clip()
        if clip is None:
            self.issue("beat_crosses_cut", "error", "La scheda attraversa un taglio: sposta o accorcia il momento "
                       "dentro una sola clip.", index)
            return
        family, weight = self.card_font(kind)
        anchor_x = ANCHOR_POSITIONS[self.anchor()][0] if x_pct is None else x_pct
        side = self.safe["side_px"]
        size = self.size(scale)
        pad = 2 * ((self.tokens["layout"]["spacing_px"] if self.tokens else 12) + size // 4) \
            if kind in PANEL_KINDS and self.mapping == 2 else 0
        fit = fit_font_size(text, family, size, W - 2 * side - pad, minimum=MIN_CARD_FONT, weight=weight)
        size = fit["font_size"]
        width = (fit["width_px"] or 0) + pad
        x_px = round(W * anchor_x / 100)
        if fit["status"] == "fits" and (x_px - width / 2 < side or x_px + width / 2 > W - side):
            # Keep the anchor's side but slide inward until the card is inside the side margins.
            x_px = int(min(max(x_px, side + width / 2), W - side - width / 2))
            new_x = max(15, min(85, round(x_px * 100 / W)))
            while new_x * W / 100 - width / 2 < side and new_x < 85:
                new_x += 1
            while new_x * W / 100 + width / 2 > W - side and new_x > 15:
                new_x -= 1
            self.fallbacks.append("anchor_adjusted_to_safe_area")
            anchor_x = new_x
        height = line_height(size)
        if kind in PANEL_KINDS and self.mapping == 2:
            height += 2 * ((self.tokens["layout"]["spacing_px"]) // 2 + size // 8)
        min_y = (self.safe["top_px"] + height / 2) * 100 / H
        y = max(8, min(62, max(y_pct, int(min_y + .999))))
        if y != y_pct:
            self.fallbacks.append("moved_inside_top_safe_area")
        record = {"command_index": index, "field": "text", "font_family": family, "status": fit["status"],
                  "font_size": size, "width_px": fit["width_px"], "max_width_px": fit["max_width_px"]}
        self.fit.append(record)
        if fit["status"] == "overflow":
            self.issue("text_overflow", "error", "Testo troppo lungo per una riga anche a 40 px: accorcialo.", index)
        elif fit["status"] == "unknown":
            self.issue("text_fit_unknown", "warning", "Larghezza del testo non calcolabile per questo font.", index)
        elif fit.get("shrunk"):
            self.fallbacks.append("text_shrunk_to_fit")
        source_start = clip["start_ms"] + self.start - clip["output_start_ms"]
        row = {"id": self.ident(index), "segment_id": clip["clip_id"], "start_ms": source_start,
               "end_ms": source_start + self.r["duration_ms"], "text": text, "kind": kind,
               "animation": self.animation(animation), "x_pct": anchor_x, "y_pct": y, "font_size": size,
               "color": self.color(accent)}
        self.commands.append({"type": "graphic.overlay.add", "payload": {"graphic": row}})
        box = {"x": round(W * anchor_x / 100 - width / 2), "y": round(H * y / 100 - height / 2),
               "w": width, "h": height} if fit["width_px"] is not None else None
        self.layers.append({"command_index": index, "layer": "graphic_overlay", "z": 2,
                            "anchor": {"x_pct": anchor_x, "y_pct": y}, "box_px": box,
                            "start_ms": self.start, "end_ms": self.end, "timebase": "output"})
        if box:
            self.boxes.append((index, box, "card"))

    def scene(self, template: str, content: dict) -> None:
        index = len(self.commands)
        if any(a < self.end and b > self.start for a, b in self.ctx["scenes"]):
            self.issue("scene_overlap", "error", "Esiste già una scena in questo intervallo.", index)
        accent = "profile" if self.mapping == 2 else "mint"
        if accent == "mint" and self.tokens:
            self.fallbacks.append("profile_accent_needs_graphics_mapping_2")
        row = {"id": self.ident(index), "template": template, "start_ms": self.start,
               "duration_ms": self.r["duration_ms"], "accent": accent, "content": content}
        self.commands.append({"type": "scene.template.add", "payload": {"scene": row}})
        layout = TEMPLATES[template].get("layout", "fullscreen")
        if layout == "fullscreen":
            scene_box = {"x": 0, "y": 0, "w": W, "h": H}
        elif layout == "overlay" and template in modular.RECTS:
            scene_box = dict(zip(("x", "y", "w", "h"), modular.rect(template, content)))
            self.boxes.append((index, scene_box, "scene_panel"))
        else:
            scene_box = {"x": 0, "y": 0, "w": W, "h": H - H * content.get("presenter_height_pct", 45) // 100}
        self.layers.append({"command_index": index, "layer": "scene_template", "z": 3,
                            "anchor": {"layout": layout}, "box_px": scene_box,
                            "start_ms": self.start, "end_ms": self.end, "timebase": "output"})
        tokens = self.tokens if self.mapping == 2 and template != "dashboard_split" else None
        family = tokens["type"]["secondary_family"] if tokens else "Arial"
        if template in modular.RECTS:
            for key, block in modular.text_blocks(template, content, family).items():
                self.fit.append({"command_index": index, "field": key, "font_family": family,
                                 "status": block["status"], "font_size": block["font_size_px"],
                                 "width_px": block["width_px"], "max_width_px": block["max_width_px"],
                                 "line_count": len(block["lines"])})
                self.boxes.append((index, block["box_px"], "scene_text"))
                if block["status"] == "overflow":
                    self.issue("text_overflow", "error", f"Il campo {key} non entra nel riquadro a una dimensione leggibile: accorcialo.", index)
                elif block["status"] == "unknown":
                    self.issue("text_fit_unknown", "warning", f"Font non misurabile per {key}: controlla i pixel.", index)
        for key, (cy, size, bold) in _SCENE_TEXT.get(template, {}).items():
            limit = _SCENE_MAX_WIDTH.get(key, W - 2 * self.safe["side_px"])
            width = text_width(content[key], family, size, weight=700 if bold else 400)
            status = "unknown" if width is None else "fits" if width <= limit else "overflow"
            self.fit.append({"command_index": index, "field": key, "font_family": family, "status": status,
                             "font_size": size, "width_px": width, "max_width_px": limit})
            if status == "overflow":
                self.issue("text_overflow", "error", f"Il campo {key} non entra in una riga del template: accorcialo.",
                           index)
            box = {"x": 540 - (width or 0) // 2, "y": cy - line_height(size) // 2, "w": width or 0,
                   "h": line_height(size)}
            self.boxes.append((index, box, "scene_text"))
        motion = min(self.motion_ms(), 600)
        if 2 * motion > MAX_SCENE_MOTION_SHARE * self.r["duration_ms"]:
            self.issue("excessive_motion", "warning", "Entrata e uscita occupano più di metà del momento.", index)

    def image(self, sha: str, *, width_pct: int, corner: bool) -> bool:
        asset = self.ctx["assets"].get(sha)
        if asset is None or asset.get("role") != "image":
            self.fallbacks.append("missing_media_text_card")
            self.issue("missing_media", "warning", "Immagine non trovata o non autorizzata: uso una scheda "
                       "testuale con fonte e data (non una schermata).")
            return False
        if self.ctx["image_count"] >= 4:
            self.issue("image_limit", "error", "Massimo quattro immagini nel montaggio.")
            return False
        index = len(self.commands)
        side, top = self.safe["side_px"], self.safe["top_px"]
        box_w, box_h = round(W * width_pct / 100), round(H * .58)
        aw, ah = asset.get("width"), asset.get("height")
        if type(aw) is int and type(ah) is int and aw > 0 and ah > 0:
            scale = min(box_w / aw, box_h / ah)
            ow, oh = round(aw * scale), round(ah * scale)
        else:
            ow = oh = None
        if corner:
            right = self.anchor() != "upper_right"  # evidence opposite to the text anchor
            if ow is None:
                x_pct, y_pct = (100 if right else 0), 8
            else:
                x_pct = round(100 * ((W - ow - side) if right else side) / max(1, W - ow))
                y_pct = -(-100 * top // max(1, H - oh))  # ceil: never above the safe area
        else:
            x_pct, y_pct = 50, 38
        row = {"id": self.ident(index), "asset_sha256": sha, "filename": asset["filename"],
               "start_ms": self.start, "duration_ms": self.r["duration_ms"],
               "x_pct": max(0, min(100, x_pct)), "y_pct": max(0, min(100, y_pct)), "width_pct": width_pct}
        self.commands.append({"type": "image.overlay.add", "payload": {"image": row}})
        box = None if ow is None else {"x": round((W - ow) * row["x_pct"] / 100),
                                       "y": round((H - oh) * row["y_pct"] / 100), "w": ow, "h": oh}
        if box is None:
            self.issue("image_geometry_unknown", "warning", "Dimensioni dell'immagine sconosciute: verifica "
                       "l'anteprima.", index)
        self.layers.append({"command_index": index, "layer": "image_overlay", "z": 1,
                            "anchor": {"x_pct": row["x_pct"], "y_pct": row["y_pct"]}, "box_px": box,
                            "start_ms": self.start, "end_ms": self.end, "timebase": "output"})
        if box:
            self.boxes.append((index, box, "image"))
            self.image_box = box
        return True


def _source_line(slots: dict) -> str:
    return f"Fonte: {slots['source']} · {slots['date']}"


def _build(plan: _Plan) -> None:
    r, s = plan.r, plan.r["slots"]
    layout, beat = r["layout"], r["beat"]
    top_y = ANCHOR_POSITIONS[plan.anchor()][1]
    if layout == "speaker_only":
        if beat == "hook":
            plan.graphic(s["title"], "headline", "slide", y_pct=top_y, scale=1.1)
        elif beat == "keyword":
            plan.graphic(s["keyword"], "stat", "pop", y_pct=top_y, accent=True, scale=1.15)
        elif beat == "takeaway":
            if any(k in s for k in ("kicker", "subline", "y_offset_pct", "scale_pct")):
                if len(s["text"]) > 44:
                    plan.issue("slot_too_long", "error", "La tesi della card takeaway supera 44 caratteri: accorciala.")
                    return
                plan.scene("takeaway_card", {
                    "kicker": s.get("kicker", "DA RICORDARE"),
                    "headline": s["text"],
                    **({"subline": s["subline"]} if s.get("subline") else {}),
                    **{k: s[k] for k in ("y_offset_pct", "scale_pct") if k in s},
                })
            else:
                plan.graphic(s["text"], "tip", "fade", y_pct=top_y)
        elif beat == "concept_comparison":
            plan.scene("comparison_card", {
                "left_label": s["left_label"], "left_text": s["left_text"],
                "right_label": s["right_label"], "right_text": s["right_text"],
                "highlight_side": 2,
                **{k: s[k] for k in ("y_offset_pct", "scale_pct") if k in s},
            })
        elif beat == "process":
            plan.scene("process_flow", {
                "heading": s["heading"],
                "step_one": s["step_one"], "step_two": s["step_two"], "step_three": s["step_three"],
                "active_step": 3,
                **{k: s[k] for k in ("y_offset_pct", "scale_pct") if k in s},
            })
        else:  # lower third: above the caption band, never inside it
            plan.graphic(s["name"], "headline", "slide", y_pct=56, x_pct=50, scale=.9)
            if "role" in s:
                plan.graphic(s["role"], "tip", "fade", y_pct=61, x_pct=50, scale=.7)
        return
    if layout in ("speaker_corner_evidence", "fullframe_evidence_then_speaker") and beat == "evidence":
        corner = layout == "speaker_corner_evidence"
        has_image = "image" in s and plan.image(s["image"], width_pct=40 if corner else 70, corner=corner)
        if "image" not in s:
            plan.fallbacks.append("no_media_text_card")
        box = plan.image_box
        if has_image and box:
            # Source and claim sit under the image, centred on it (never on the picture itself).
            x = max(15, min(85, round((box["x"] + box["w"] / 2) * 100 / W)))
            source_y = min(62, (box["y"] + box["h"] + 50) * 100 // H)
            plan.graphic(_source_line(s), "tip", "fade", y_pct=source_y, x_pct=x if corner else 50, scale=.7)
            if "claim" in s:
                plan.graphic(s["claim"], "headline", "fade", y_pct=min(62, source_y + 5), x_pct=50, scale=.8)
        else:
            # Text-only source card: small source eyebrow above the claim, both above the face.
            plan.graphic(_source_line(s), "tip", "fade", y_pct=top_y - (5 if "claim" in s else 0), scale=.7)
            if "claim" in s:
                plan.graphic(s["claim"], "headline", "fade", y_pct=top_y, scale=.85)
        return
    if layout == "speaker_corner_evidence":
        # Source/date eyebrow above the number(s): the whole beat stays in the upper safe band.
        if beat == "stat":
            line = f"{s['context']} · {_source_line(s)}" if "context" in s else _source_line(s)
            plan.graphic(line, "tip", "fade", y_pct=top_y - 5, scale=.6)
            plan.graphic(f"{s['value']} {s['unit']}", "stat", "pop", y_pct=top_y, accent=True)
        else:
            plan.graphic(_source_line(s), "tip", "fade", y_pct=top_y - 5, x_pct=50, scale=.6)
            plan.graphic(f"{s['left_value']} {s['left_label']}", "stat", "fade", y_pct=top_y, x_pct=30, scale=.8)
            plan.graphic(f"{s['right_value']} {s['right_label']}", "stat", "pop", y_pct=top_y, x_pct=70,
                         accent=True, scale=.8)
        return
    if layout == "fullframe_evidence_then_speaker":
        if beat == "stat":
            content = {"heading": s["context"], "number": s["value"], "unit": s["unit"],
                       "detail": f"Fonte: {s['source']}", "source_note": f"Data: {s['date']}"}
        else:
            content = {"heading": f"{s['left_label']} vs {s['right_label']}", "number": s["right_value"],
                       "unit": s["right_label"], "detail": f"contro {s['left_value']} · Fonte: {s['source']}",
                       "source_note": f"Data: {s['date']}"}
        for key in ("heading", "detail", "source_note"):
            limit = next(f["max_length"] for f in TEMPLATES["metric_spotlight"]["fields"] if f["key"] == key)
            if len(content[key]) > limit:
                plan.issue("slot_too_long", "error", f"Testo composto per {key} oltre {limit} caratteri: accorcia "
                           "fonte o etichette.")
                return
        plan.scene("metric_spotlight", content)
        return
    # intentional_split / stat
    content = {"title": s["context"], "task_one": s["point_one"], "task_two": s["point_two"],
               "task_three": s["point_three"], "progress_label": s["unit"][:27],
               "progress_pct": int(s["value"].rstrip("%")), "budget": _source_line(s),
               "presenter_height_pct": 45, "presenter_anchor_pct": 42}
    if len(content["budget"]) > 36:
        plan.issue("slot_too_long", "error", "Fonte e data superano 36 caratteri nello split: accorcia la fonte.")
        return
    plan.scene("dashboard_split", content)
    plan.issue("split_crops_speaker", "info", "Per tutto il momento lo speaker è ritagliato nel 45% inferiore.")


def _caption_band(config: dict) -> dict:
    size, outline = config["font_size"], config["outline_size"]
    cy = round(H * config["y_pct"] / 100)
    pad = 12 if config.get("background") else 0
    half = (2 * line_height(size) + 2 * outline + 2 * pad) // 2
    return {"y_top": cy - half, "y_bottom": cy + half, "assumed_lines": 2, "font_size": size}


def _geometry(plan: _Plan) -> dict:
    ctx = plan.ctx
    cues = [(a, b) for a, b in ctx["cues"] if a < plan.end and b > plan.start]
    band = _caption_band(ctx["caption_config"])
    captions = {"status": "no_captions" if not ctx["cues"] else "no_cues_in_window" if not cues else "checked",
                "band_px": band, "cues_in_window": len(cues)}
    hits = []
    if cues:
        for index, box, kind in plan.boxes:
            if box["y"] < band["y_bottom"] and box["y"] + box["h"] > band["y_top"]:
                hits.append(index)
                if kind == "scene_text":
                    plan.issue("caption_over_scene_text", "warning", "I sottotitoli coprono una riga del template "
                               "in questo intervallo (sono disegnati sopra).", index)
                else:
                    plan.issue("caption_overlap", "error", "L'elemento si sovrappone alla fascia dei sottotitoli.",
                               index)
    captions["overlapping_command_indexes"] = sorted(set(hits))
    own = [(i, b) for i, b, kind in plan.boxes if kind != "scene_text"]
    for index, box in own:
        if (box["y"] < plan.safe["top_px"] - 1 or box["x"] < 0 or box["x"] + box["w"] > W
                or box["y"] + box["h"] > plan.safe["bottom_px"]):
            plan.issue("outside_safe_area", "warning", "Elemento oltre l'area sicura.", index)
    for n, (i, a) in enumerate(own):
        for j, b in own[n + 1:]:
            if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]:
                plan.issue("elements_overlap", "error", "Due elementi della ricetta si sovrappongono.", j)
    motion = [span for span in ctx["motion"] if span[0] < plan.end and span[1] > plan.start]
    if motion:
        plan.issue("motion_overlap", "warning", "Uno zoom è già attivo in questo intervallo: evita due movimenti "
                   "insieme (rimuovi lo zoom o sposta il momento).")
    density = None
    if plan.tokens and ctx["duration_ms"]:
        added = sum(1 for c in plan.commands if c["type"] == "graphic.overlay.add")
        total = len(ctx["graphics"]) + (1 if added else 0)
        # Short videos are measured against one minute (no per-minute inflation under 60 s).
        per_minute = round(total * 60_000 / max(ctx["duration_ms"], 60_000), 2)
        limit = plan.tokens["density"]["max_graphics_per_minute"]
        density = {"cards_per_minute": per_minute, "max_graphics_per_minute": limit}
        if per_minute > limit:
            plan.issue("density_exceeded", "warning", "Più schede al minuto di quante ne preveda lo stile.")
    if plan.end > ctx["duration_ms"]:
        plan.issue("outside_timeline", "error", "Il momento supera la durata del montaggio.")
    text_chars = sum(len(c["payload"].get("graphic", {}).get("text", "")) for c in plan.commands)
    entrance = plan.motion_ms()
    exit_ = round(entrance * .9)
    hold = plan.r["duration_ms"] - entrance - exit_
    dwell_needed = 500 + 50 * text_chars if text_chars else 0  # ~20 characters/s glance reading
    if text_chars and hold < dwell_needed:
        plan.issue("dwell_short", "warning", "Il testo resta visibile troppo poco per essere letto: allunga il "
                   "momento o accorcia il testo.")
    return {"canvas_px": {"w": W, "h": H}, "safe_area_px": plan.safe,
            "safe_area_source": "style_profile" if plan.tokens else "default",
            "captions": captions, "face": {"status": "unknown", "reason": "no_face_data"},
            "text_fit": plan.fit, "motion_overlaps": len(motion), "density": density,
            "timing": {"entrance_ms": entrance, "hold_ms": max(0, hold), "exit_ms": exit_,
                       "dwell_needed_ms": dwell_needed}}


def expand(raw: Any, ctx: dict) -> dict:
    """Request + project facts -> commands, layers and geometry report (never mutates)."""
    request = validate_request(raw)
    if not ctx.get("clips"):
        raise RecipeError("Ricetta: aggiungi almeno una clip al montaggio.")
    plan = _Plan(request, ctx)
    _build(plan)
    geometry = _geometry(plan)
    layers = sorted(plan.layers, key=lambda l: (l["z"], l["command_index"]))
    captions_on_top = bool(ctx["scenes"]) or any(c["type"] == "scene.template.add" for c in plan.commands)
    return {
        "format": FORMAT, "recipe_version": RECIPE_VERSION, "request": request,
        "ok": not any(i["severity"] == "error" for i in plan.issues),
        "commands": plan.commands,
        "layer_order": {"bottom_to_top": ["speaker_video", "image_overlay", *(
            ["graphic_overlay", "scene_template", "captions"] if captions_on_top else
            ["captions", "graphic_overlay"])], "captions_above_graphics": captions_on_top},
        "layers": layers,
        "geometry": geometry,
        "fallbacks": sorted(set(plan.fallbacks)),
        "issues": plan.issues,
        "style": None if not plan.tokens else {
            "profile_id": ctx["style_profile"]["profile_id"], "version": ctx["style_profile"]["version"],
            "graphics_mapping": plan.mapping},
        "static_fallback": request["motion"] == "static",
    }


def validation_errors(result: dict) -> list[dict]:
    """Recipe error issues in the D2 ``errors`` shape (index None = whole recipe)."""
    return [{"index": i.get("command_index"), "type": None, "code": "recipe_" + i["code"], "message": i["message"]}
            for i in result["issues"] if i["severity"] == "error"]
