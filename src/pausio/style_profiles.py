"""Portable, versioned brand/style profiles (SP-03). Pure data + strict validation.

A profile is a small set of *tokens* (palette, type, caption treatment,
safe area, graphic anchor, layout, motion, density, audio hints). It is never
HTML, SVG, ASS text, a font path or a URL: every value is an allowlisted enum,
a ``#RRGGBB`` colour or a bounded integer.

``style.profile.apply`` (v11) stores the profile id, version, the bounded
overrides AND the fully resolved tokens in the canonical project, so a replay
never depends on today's built-in values (see docs/DECISIONS.md, SP-03). The
fixed v1 mappings below (``caption_config`` and ``graphic_style``) turn
resolved tokens into the existing caption configuration and the graphic card
defaults that the single ASS renderer reads for preview, export and range.

No FFmpeg, I/O, model or network access in this module.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from pausio.captions import CAPTION_BEHAVIORS, CAPTION_FONTS, CAPTION_WEIGHTS

FORMAT = "pausio.style_profile"
SCHEMA_VERSION = 1
FONT_WEIGHTS = CAPTION_WEIGHTS
CAPTION_TREATMENTS = ("outline", "box")
GRAPHIC_ANCHORS = ("upper_left", "upper_center", "upper_right", "center")
EASINGS = ("linear", "ease_out", "ease_in_out")
# Minimum WCAG contrast of caption text and key-term colour against what is
# actually behind the glyphs (the outline colour, or the box colour).
TEXT_CONTRAST_MIN = 4.5
ACCENT_CONTRAST_MIN = 3.0
_COLOR = re.compile(r"^#[0-9A-F]{6}$")

PALETTE_KEYS = ("primary", "secondary", "accent", "text", "background")
# group -> field -> ("color" | "font" | "weight" | (enum tuple) | (min, max))
FIELDS: dict[str, dict[str, Any]] = {
    "palette": {k: "color" for k in PALETTE_KEYS},
    "type": {"primary_family": "font", "primary_weight": "weight",
             "secondary_family": "font", "secondary_weight": "weight"},
    # 60-72 px is the SP-02 readability trial at 1080x1920.
    "caption": {"behavior": CAPTION_BEHAVIORS, "treatment": CAPTION_TREATMENTS,
                "font_size": (60, 72), "outline_size": (0, 8), "outline_color": "color",
                "y_pct": (60, 85)},
    "safe_area": {"top_pct": (4, 20), "bottom_pct": (8, 30), "side_pct": (3, 12)},
    "graphics": {"anchor": GRAPHIC_ANCHORS, "font_size": (40, 96)},
    "layout": {"spacing_px": (4, 32), "corner_radius_px": (0, 48)},
    "motion": {"easing": EASINGS, "duration_ms": (120, 600)},
    "density": {"max_graphics_per_minute": (0, 6), "max_emphasis_per_cue": (0, 2)},
    # Hints only: same units as audio.master.configure; never applied implicitly.
    "audio": {"target_lufs": (-18, -12), "true_peak_tenths": (-30, -10)},
}
# Bounded, flat ``group.field`` overrides a creator or agent may send.
OVERRIDABLE = (
    *(f"palette.{k}" for k in PALETTE_KEYS),
    "type.primary_family", "type.primary_weight", "type.secondary_family", "type.secondary_weight",
    "caption.behavior", "caption.treatment", "caption.font_size", "caption.y_pct",
    "graphics.anchor", "motion.duration_ms", "density.max_graphics_per_minute",
)
MAX_OVERRIDES = len(OVERRIDABLE)
# Graphic anchor -> (x_pct, y_pct) defaults for new cards (graphic y range 8-62).
ANCHOR_POSITIONS = {"upper_left": (30, 18), "upper_center": (50, 18),
                    "upper_right": (70, 18), "center": (50, 40)}

_BASE_AUDIO = {"target_lufs": -14, "true_peak_tenths": -10}
BUILTINS: dict[tuple[str, int], dict[str, Any]] = {
    ("moltisanti_signature", 1): {
        "label": "Moltisanti Signature",
         "intent": "C2 · Sottotitoli progressivi Inter Bold, riquadri compatti e accento menta.",
        "tokens": {
            "palette": {"primary": "#1E293B", "secondary": "#64748B", "accent": "#4BF6CB",
                        "text": "#FFFFFF", "background": "#081529"},
            "type": {"primary_family": "Inter", "primary_weight": 700,
                     "secondary_family": "Inter", "secondary_weight": 500},
            "caption": {"behavior": "compact_vivo", "treatment": "box", "font_size": 68,
                        "outline_size": 0, "outline_color": "#081529", "y_pct": 68},
            "safe_area": {"top_pct": 8, "bottom_pct": 14, "side_pct": 6},
            "graphics": {"anchor": "upper_center", "font_size": 56},
            "layout": {"spacing_px": 16, "corner_radius_px": 12},
            "motion": {"easing": "ease_out", "duration_ms": 220},
            "density": {"max_graphics_per_minute": 2, "max_emphasis_per_cue": 1},
            "audio": dict(_BASE_AUDIO),
        },
    },
    ("clean_tech", 1): {
        "label": "Clean Tech",
        "intent": "Speaker-led and minimal: understated sans type, outline captions, one accent "
                  "for key terms, rare small cards at the top. For tutorials and product talk.",
        "tokens": {
            "palette": {"primary": "#1E293B", "secondary": "#64748B", "accent": "#4DE3FF",
                        "text": "#FFFFFF", "background": "#0F172A"},
            "type": {"primary_family": "Helvetica Neue", "primary_weight": 600,
                     "secondary_family": "Helvetica Neue", "secondary_weight": 500},
            "caption": {"behavior": "static", "treatment": "outline", "font_size": 62,
                        "outline_size": 3, "outline_color": "#000000", "y_pct": 80},
            "safe_area": {"top_pct": 8, "bottom_pct": 14, "side_pct": 6},
            "graphics": {"anchor": "upper_center", "font_size": 56},
            "layout": {"spacing_px": 16, "corner_radius_px": 12},
            "motion": {"easing": "ease_out", "duration_ms": 220},
            "density": {"max_graphics_per_minute": 2, "max_emphasis_per_cue": 1},
            "audio": dict(_BASE_AUDIO),
        },
    },
    ("editorial_explainer", 1): {
        "label": "Editorial Explainer",
        "intent": "Short evidence cards and highlighted key terms: boxed captions, serif card type, "
                  "warm accent, cards anchored top-left. For explainers with sources and numbers.",
        "tokens": {
            "palette": {"primary": "#1B1B1F", "secondary": "#F4EBDD", "accent": "#FFCD65",
                        "text": "#FFFFFF", "background": "#161616"},
            "type": {"primary_family": "Avenir Next", "primary_weight": 700,
                     "secondary_family": "Georgia", "secondary_weight": 400},
            "caption": {"behavior": "static", "treatment": "box", "font_size": 66,
                        "outline_size": 3, "outline_color": "#000000", "y_pct": 78},
            "safe_area": {"top_pct": 8, "bottom_pct": 16, "side_pct": 6},
            "graphics": {"anchor": "upper_left", "font_size": 60},
            "layout": {"spacing_px": 20, "corner_radius_px": 8},
            "motion": {"easing": "ease_in_out", "duration_ms": 280},
            "density": {"max_graphics_per_minute": 3, "max_emphasis_per_cue": 2},
            "audio": dict(_BASE_AUDIO),
        },
    },
    ("dynamic_social", 1): {
        "label": "Dynamic Social",
        "intent": "Stronger hook and occasional controlled emphasis: heavy sans, larger kinetic "
                  "captions (pulse only on verified word timing), bright accent. Not on every cut.",
        "tokens": {
            "palette": {"primary": "#111111", "secondary": "#FF4D6D", "accent": "#FFE14D",
                        "text": "#FFFFFF", "background": "#000000"},
            "type": {"primary_family": "Avenir Next", "primary_weight": 800,
                     "secondary_family": "Avenir Next", "secondary_weight": 700},
            "caption": {"behavior": "kinetic", "treatment": "outline", "font_size": 70,
                        "outline_size": 5, "outline_color": "#000000", "y_pct": 76},
            "safe_area": {"top_pct": 8, "bottom_pct": 18, "side_pct": 6},
            "graphics": {"anchor": "upper_center", "font_size": 72},
            "layout": {"spacing_px": 12, "corner_radius_px": 20},
            "motion": {"easing": "ease_out", "duration_ms": 180},
            "density": {"max_graphics_per_minute": 4, "max_emphasis_per_cue": 2},
            "audio": dict(_BASE_AUDIO),
        },
    },
    ("editorial_tech", 1): {
        "label": "Editorial Tech",
        "intent": "Strategic tech explainer: anthracite panels, crisp white captions with cyan "
                  "key-term emphasis, modular upper-frame cards over the speaker.",
        "tokens": {
            "palette": {"primary": "#111827", "secondary": "#94A3B8", "accent": "#67E8F9",
                        "text": "#F8FAFC", "background": "#111827"},
            "type": {"primary_family": "Avenir Next", "primary_weight": 600,
                     "secondary_family": "Avenir Next", "secondary_weight": 600},
            "caption": {"behavior": "static", "treatment": "outline", "font_size": 64,
                        "outline_size": 3, "outline_color": "#000000", "y_pct": 79},
            "safe_area": {"top_pct": 8, "bottom_pct": 15, "side_pct": 6},
            "graphics": {"anchor": "upper_center", "font_size": 54},
            "layout": {"spacing_px": 16, "corner_radius_px": 16},
            "motion": {"easing": "ease_out", "duration_ms": 240},
            "density": {"max_graphics_per_minute": 2, "max_emphasis_per_cue": 2},
            "audio": dict(_BASE_AUDIO),
        },
    },
}
_ivory = copy.deepcopy(BUILTINS[("moltisanti_signature", 1)])
_ivory.update(label="04 · Ibrida Avorio", intent="Titoli animati in alto, dimostrazioni avorio e sottotitoli C2 con accento menta.")
_ivory["tokens"]["palette"]["primary"] = "#F6F4ED"
_ivory["tokens"]["density"]["max_graphics_per_minute"] = 6
BUILTINS[("ibrida_avorio", 1)] = _ivory
PROFILE_IDS = tuple(sorted({ident for ident, _ in BUILTINS}))
MAX_VERSION = max(version for _, version in BUILTINS)
# Token -> renderer mapping used for NEW applications (1 = SP-03, 2 = SP-04).
GRAPHICS_MAPPING = 2


class StyleProfileError(ValueError):
    """Bounded, non-echoing validation failure (Italian, user-facing)."""


def _luminance(color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _value(kind: Any, value: Any, label: str) -> Any:
    if kind == "color":
        if not isinstance(value, str) or not _COLOR.fullmatch(value):
            raise StyleProfileError(f"{label}: usa un colore esadecimale #RRGGBB maiuscolo.")
    elif kind == "font":
        if not isinstance(value, str) or value not in CAPTION_FONTS:
            raise StyleProfileError(f"{label}: font non consentito; scegli uno dei font disponibili.")
    elif kind == "weight":
        if type(value) is not int or value not in FONT_WEIGHTS:
            raise StyleProfileError(f"{label}: peso del font non consentito (400–800 a passi di 100).")
    elif isinstance(kind, tuple) and kind and all(isinstance(k, str) for k in kind):
        if not isinstance(value, str) or value not in kind:
            raise StyleProfileError(f"{label}: valore non consentito.")
    else:
        low, high = kind
        if type(value) is not int or not low <= value <= high:
            raise StyleProfileError(f"{label}: inserisci un intero tra {low} e {high}.")
    return value


def backing_color(tokens: dict) -> str:
    """The colour actually behind caption glyphs for the chosen treatment."""
    caption = tokens["caption"]
    return tokens["palette"]["background"] if caption["treatment"] == "box" else caption["outline_color"]


def validate_tokens(raw: Any) -> dict:
    """Strictly validate a complete resolved token set (unknown/missing keys fail)."""
    if not isinstance(raw, dict) or set(raw) != set(FIELDS):
        raise StyleProfileError("Profilo di stile incompleto o con campi sconosciuti.")
    out: dict[str, dict] = {}
    for group, fields in FIELDS.items():
        values = raw[group]
        if not isinstance(values, dict) or set(values) != set(fields):
            raise StyleProfileError(f"Profilo di stile: gruppo {group} incompleto o con campi sconosciuti.")
        out[group] = {key: _value(kind, values[key], f"{group}.{key}") for key, kind in fields.items()}
    caption, palette, safe = out["caption"], out["palette"], out["safe_area"]
    if caption["behavior"] == "compact_vivo" and (
        out["type"]["primary_family"] != "Inter" or out["type"]["primary_weight"] != 700
        or caption["treatment"] != "box"
    ):
        raise StyleProfileError("C2 richiede Inter Bold e riquadro.")
    if caption["treatment"] == "outline" and caption["outline_size"] < 2:
        raise StyleProfileError("caption.outline_size: il contorno deve essere almeno 2 px per restare leggibile.")
    if caption["y_pct"] > 100 - safe["bottom_pct"]:
        raise StyleProfileError("caption.y_pct: i sottotitoli uscirebbero dall'area sicura inferiore.")
    if ANCHOR_POSITIONS[out["graphics"]["anchor"]][1] < safe["top_pct"]:
        raise StyleProfileError("graphics.anchor: la grafica uscirebbe dall'area sicura superiore.")
    behind = backing_color(out)
    if contrast(palette["text"], behind) < TEXT_CONTRAST_MIN:
        raise StyleProfileError("palette.text: contrasto insufficiente con contorno o riquadro (minimo 4,5:1).")
    if palette["accent"] == palette["text"] or contrast(palette["accent"], behind) < ACCENT_CONTRAST_MIN:
        raise StyleProfileError("palette.accent: deve differire dal testo e avere contrasto almeno 3:1.")
    return out


def validate_overrides(raw: Any) -> dict:
    if not isinstance(raw, dict) or len(raw) > MAX_OVERRIDES:
        raise StyleProfileError("Personalizzazioni non valide.")
    out = {}
    for key in sorted(raw):
        if not isinstance(key, str) or key not in OVERRIDABLE:
            raise StyleProfileError("Personalizzazione non consentita per questo profilo.")
        group, field = key.split(".")
        out[key] = _value(FIELDS[group][field], raw[key], key)
    return out


def builtin(profile_id: Any, version: Any) -> dict:
    if not isinstance(profile_id, str) or type(version) is not int or (profile_id, version) not in BUILTINS:
        raise StyleProfileError("Profilo di stile o versione sconosciuti.")
    return BUILTINS[(profile_id, version)]


def resolve(profile_id: Any, version: Any, overrides: Any) -> dict:
    """Built-in tokens + validated overrides -> strictly validated resolved tokens."""
    tokens = copy.deepcopy(builtin(profile_id, version)["tokens"])
    for key, value in validate_overrides(overrides).items():
        group, field = key.split(".")
        tokens[group][field] = value
    return validate_tokens(tokens)


def _with_outro(raw, result):
    if "outro" in raw:
        from .brand_outro import validate
        try:
            result["outro"] = validate(raw["outro"])
        except ValueError as exc:
            raise StyleProfileError(str(exc)) from exc
    return result


def request_payload(raw: Any) -> dict:
    """Expand a client request ``{profile_id, version, overrides[, graphics_mapping]}``.

    ``graphics_mapping`` (SP-04) defaults to 2 for NEW applications: the
    renderer then also consumes easing, corner radius, spacing and the palette
    accent (see ``graphic_style``). ``1`` keeps the SP-03 v1 mapping. The
    canonical payload stores ``graphics_mapping: 2`` only for mapping 2, so a
    stored v1 event (no key) keeps rendering exactly as before.
    """
    keys = {"profile_id", "version", "overrides"}
    if not isinstance(raw, dict) or not keys <= set(raw) <= keys | {"graphics_mapping", "outro"}:
        raise StyleProfileError("style.profile.apply: usa esattamente profile_id, version e overrides "
                                "(i valori risolti li calcola Pausio).")
    mapping = raw.get("graphics_mapping", GRAPHICS_MAPPING)
    if type(mapping) is not int or mapping not in (1, 2):
        raise StyleProfileError("style.profile.apply: graphics_mapping deve essere 1 o 2.")
    overrides = validate_overrides(raw["overrides"])
    payload = {"profile_id": raw["profile_id"], "version": raw["version"], "overrides": overrides,
               "resolved": resolve(raw["profile_id"], raw["version"], overrides)}
    if mapping == 2:
        payload["graphics_mapping"] = 2
    return _with_outro(raw, payload)


def validate_applied(raw: Any) -> dict:
    """Reducer-side check of a canonical payload. Never consults today's built-ins.

    ``resolved`` must be a complete valid token set that agrees with every
    override, so a saved history replays identically even if a future build
    changes or drops that built-in version.
    """
    keys = {"profile_id", "version", "overrides", "resolved"}
    if not isinstance(raw, dict) or not keys <= set(raw) <= keys | {"graphics_mapping", "outro"}:
        raise StyleProfileError("style.profile.apply: campi obbligatori o sconosciuti.")
    if "graphics_mapping" in raw and (type(raw["graphics_mapping"]) is not int or raw["graphics_mapping"] != 2):
        raise StyleProfileError("style.profile.apply: graphics_mapping non valido.")
    ident, version = raw["profile_id"], raw["version"]
    if not isinstance(ident, str) or not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", ident):
        raise StyleProfileError("style.profile.apply: profile_id non valido.")
    if type(version) is not int or not 1 <= version <= 999:
        raise StyleProfileError("style.profile.apply: versione non valida.")
    overrides = validate_overrides(raw["overrides"])
    resolved = validate_tokens(raw["resolved"])
    for key, value in overrides.items():
        group, field = key.split(".")
        if resolved[group][field] != value:
            raise StyleProfileError("style.profile.apply: valori risolti in disaccordo con le personalizzazioni.")
    out = {"profile_id": ident, "version": version, "overrides": overrides, "resolved": resolved}
    if "graphics_mapping" in raw:
        out["graphics_mapping"] = 2
    return _with_outro(raw, out)


# --------------------------------------------------------------- v1 mappings
# Fixed format semantics: changing them would change replay, so a new mapping
# needs a new command field or version, never an in-place edit.

def caption_config(resolved: dict) -> dict:
    """Resolved tokens -> a ``custom`` caption config (with opt-in profile keys)."""
    caption, palette, kind = resolved["caption"], resolved["palette"], resolved["type"]
    config = {"preset": "custom", "x_pct": 50, "y_pct": caption["y_pct"], "font_size": caption["font_size"],
              "font_family": kind["primary_family"], "text_color": palette["text"],
              "outline_color": caption["outline_color"], "outline_size": caption["outline_size"],
              "background": caption["treatment"] == "box", "background_color": palette["background"],
              "behavior": caption["behavior"], "emphasis_color": palette["accent"],
              "font_weight": kind["primary_weight"]}
    return config


def graphic_style(state: dict | None) -> dict | None:
    """Card typography/backdrop/motion the renderer applies; None = legacy fixed styles.

    v1 (SP-03, no ``graphics_mapping`` in the event): family, weight, backdrop
    and fade timing. v2 (SP-04, ``graphics_mapping: 2``) adds the stored
    easing, corner radius, spacing and the palette accent/text, consumed by
    the rounded card panels and the profile accent of scene templates.
    """
    if not state:
        return None
    resolved = state["resolved"]
    style = {"font_family": resolved["type"]["secondary_family"],
             "font_weight": resolved["type"]["secondary_weight"],
             "panel_color": resolved["palette"]["background"],
             "motion_ms": resolved["motion"]["duration_ms"]}
    if state.get("graphics_mapping") == 2:
        style.update(mapping=2, easing=resolved["motion"]["easing"],
                     corner_radius_px=resolved["layout"]["corner_radius_px"],
                     spacing_px=resolved["layout"]["spacing_px"],
                     accent_color=resolved["palette"]["accent"], text_color=resolved["palette"]["text"])
    return style


def graphic_defaults(resolved: dict) -> dict:
    """Defaults for a NEW graphic card; existing cards keep their own values."""
    x, y = ANCHOR_POSITIONS[resolved["graphics"]["anchor"]]
    return {"x_pct": x, "y_pct": y, "font_size": resolved["graphics"]["font_size"],
            "color": resolved["palette"]["accent"]}


def caption_matches(state: dict | None, config: dict | None) -> bool | None:
    """Whether the current caption config is still the profile's (last writer wins)."""
    if not state:
        return None
    return config == caption_config(state["resolved"])


# --------------------------------------------------------------- discovery

def _bounds(kind: Any) -> dict:
    if kind == "color":
        return {"type": "string", "pattern": "^#[0-9A-F]{6}$"}
    if kind == "font":
        return {"type": "string", "enum": list(CAPTION_FONTS)}
    if kind == "weight":
        return {"type": "integer", "enum": list(FONT_WEIGHTS)}
    if isinstance(kind, tuple) and all(isinstance(k, str) for k in kind):
        return {"type": "string", "enum": list(kind)}
    return {"type": "integer", "minimum": kind[0], "maximum": kind[1]}


def override_schema() -> dict:
    """JSON-schema properties for the flat override keys (shared with D1 descriptor)."""
    out = {}
    for key in OVERRIDABLE:
        group, field = key.split(".")
        prop = _bounds(FIELDS[group][field])
        if prop["type"] == "integer" and "minimum" in prop:
            prop["x-unit"] = ("ms" if field.endswith("_ms") else "px@1080x1920" if field.endswith(("_size", "_px"))
                              else "percent" if field.endswith("_pct") else "per minute")
            if field.endswith("_ms"):
                prop["x-clock"] = "none"
        out[key] = prop
    return out


def catalog() -> dict:
    """Bounded, text-free profile catalog for Studio and MCP capabilities."""
    return {
        "format": FORMAT, "schema_version": SCHEMA_VERSION,
        "profiles": [{"profile_id": ident, "version": version, "label": entry["label"], "intent": entry["intent"],
                      "tokens": copy.deepcopy(entry["tokens"]),
                      "graphic_defaults": graphic_defaults(entry["tokens"])}
                     for (ident, version), entry in sorted(BUILTINS.items())],
        "overridable": override_schema(),
        "contrast": {"text_min": TEXT_CONTRAST_MIN, "accent_min": ACCENT_CONTRAST_MIN},
        "fonts": "Allowlisted families resolved by libass from fonts installed on this Mac; the nearest "
                 "installed weight is used. No font files, paths or downloads.",
        "applies": "caption_config (custom, with behavior/emphasis_color/font_weight), graphic card type/backdrop/"
                   "fade timing in the ASS renderer, defaults for new cards. graphics_mapping 2 (default for new "
                   "applications) also renders easing, corner radius, spacing and the palette accent of scene "
                   "templates with accent 'profile'. Audio and density are hints only.",
        "fallback": "Without captions or graphics the tokens are stored and apply when they are added; kinetic/"
                    "word_focus degrade to static text with key-term colour where word timing is not verified.",
    }


def discovery() -> dict:
    """Compact capability summary; full tokens are in the style.profile.apply descriptor."""
    def compact(prop):
        return prop.get("enum") or ([prop["minimum"], prop["maximum"]] if "minimum" in prop else "#RRGGBB")
    return {"format": FORMAT, "schema_version": SCHEMA_VERSION, "command": "style.profile.apply",
            "profiles": [{"profile_id": ident, "version": version, "label": entry["label"], "intent": entry["intent"]}
                         for (ident, version), entry in sorted(BUILTINS.items())],
            "overridable": {k: compact(v) for k, v in override_schema().items()},
            "contrast_min": {"text": TEXT_CONTRAST_MIN, "accent": ACCENT_CONTRAST_MIN},
            "preview": "pausio_validate_montage_edits report.style_changes (before/after per field, fallbacks, density)",
            "tokens": "pausio_get_capabilities command_types=['style.profile.apply'] -> payload.properties."
                      "profile_id.x-profiles"}


# --------------------------------------------------------------- dry-run recipe

def _flat(prefix: str, row: dict | None) -> dict:
    return {f"{prefix}.{k}": v for k, v in (row or {}).items()}


def changes(base_view, candidate_view, *, duration_ms: int, cue_count: int, timed_cues: int,
            emphasis_counts: list[int]) -> dict | None:
    """Text-free preview of a style change for the D2 dry-run report (None = unchanged)."""
    before, after = base_view.style_profile, candidate_view.style_profile
    if before == after:
        return None

    def ident(state):
        return None if not state else {"profile_id": state["profile_id"], "version": state["version"],
                                       "overrides": dict(state["overrides"]),
                                       "graphics_mapping": state.get("graphics_mapping", 1)}
    old = {**_flat("caption", base_view.caption_config), **_flat("graphic", graphic_style(before))}
    new = {**_flat("caption", candidate_view.caption_config), **_flat("graphic", graphic_style(after))}
    fields = [{"field": k, "before": old.get(k), "after": new.get(k)}
              for k in sorted(old.keys() | new.keys()) if old.get(k) != new.get(k)]
    fallbacks = []
    if after:
        behavior = after["resolved"]["caption"]["behavior"]
        if not cue_count:
            fallbacks.append("no_captions_tokens_stored")
        elif behavior != "static" and timed_cues < cue_count:
            fallbacks.append("untimed_cues_render_static")
        if not candidate_view.graphic_overlays:
            fallbacks.append("no_graphics_defaults_for_new_cards")
    density = None
    if after:
        limits = after["resolved"]["density"]
        minutes = max(duration_ms, 1) / 60_000
        density = {"graphics": len(candidate_view.graphic_overlays),
                   "graphics_per_minute": round(len(candidate_view.graphic_overlays) / minutes, 2) if duration_ms else None,
                   "max_graphics_per_minute": limits["max_graphics_per_minute"],
                   "cues_over_emphasis": sum(1 for n in emphasis_counts if n > limits["max_emphasis_per_cue"]),
                   "max_emphasis_per_cue": limits["max_emphasis_per_cue"]}
    return {"profile": {"before": ident(before), "after": ident(after)},
            "fields": fields, "fallbacks": fallbacks, "density": density,
            "audio_hints": dict(after["resolved"]["audio"]) if after else None,
            "graphic_defaults": graphic_defaults(after["resolved"]) if after else None}
