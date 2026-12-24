"""Versioned 9:16 platform safe-area profiles and the ONE active-profile resolver (W2-B).

Every consumer (SP-05 layout preflight, SP-04 recipe geometry, SP-03 caption
position checks, readiness, Studio overlay, MCP) reads the active safe area
through :func:`active` (or the helpers built on it: :func:`zones`,
:func:`safe_rect`, :func:`margins`, :func:`clear_span`, :func:`violations`,
:func:`caption_check`). Other packages (caption placement, face boxes) call
these helpers instead of hard-coding margins.

A profile is DATA on the canonical 1080x1920 libass canvas (the PlayRes used
for preview and export): four full-length edge bands (``edges_px``) plus a few
partial zones (``rails``, e.g. a right-hand action column that only covers
part of the height). Each entry carries provenance: ``basis`` is
``published_guidance`` or ``assumption``; ``verified`` stays ``False`` unless
someone checked the values against current platform documentation AND real
devices. Pausio has no network access: the Shorts/TikTok values below are
labelled ASSUMPTIONS that model the listed UI elements; update them here
(bump the version, never edit a released version in place) after checking.

Replay safety: ``delivery.target.set`` stores the server-resolved geometry in
the canonical event (``resolved``), exactly like ``style.profile.apply``. A
project without that event keeps the historic ``social_9x16_v1`` behaviour in
every consumer byte-identically (``source: "default"``); SP-04 recipes then
keep using the style-profile safe area as before. See docs/DECISIONS.md.

Pure, deterministic, no I/O, FFmpeg, model or network access.
"""
from __future__ import annotations

import copy
import re
from typing import Any

FORMAT = "pausio.safe_area_profile"
SCHEMA_VERSION = 1
COMMAND = "delivery.target.set"
W, H = 1080, 1920
CANVAS = "1080x1920"
DEFAULT_PROFILE = ("social_9x16_v1", 1)
MAX_RAILS = 4
# Caption box used by caption_check (same constants as montage_layout: libass
# Style MarginL/MarginR and the line height factor).
CAPTION_MARGIN_X = 105
LINE_HEIGHT = 1.25
_IDENT = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
_ZONE = re.compile(r"^safe_[a-z_]{2,24}$")
EDGE_LIMITS = {"top": (0, 720), "bottom": (0, 960), "left": (0, 270), "right": (0, 270)}


class SafeAreaError(ValueError):
    """Bounded, non-echoing validation failure (Italian, user-facing)."""


def _pct(value: float, total: int) -> int:
    """Percent of an edge rounded UP to whole pixels (conservative)."""
    whole, rest = divmod(round(value * total * 1000), 100_000)
    return whole + (1 if rest else 0)


_SOCIAL = {
    "label": "Social 9:16 generico (storico)",
    "platform": "generic", "basis": "assumption", "verified": False,
    "provenance": "Pausio SP-05 assumption from public creator guidance for TikTok/Reels/Shorts overlays. "
                  "Kept unchanged so existing projects replay and report identically.",
    "models": {"top": "status bar, feed tabs", "bottom": "description, handle, navigation bar",
               "left": "edge crop on some devices", "rails": "like/comment/share column"},
    "edges_px": {"top": 192, "bottom": 320, "left": 48, "right": 0},
    "rails": [{"id": "safe_right_rail", "rect": [960, 960, 1080, 1600]}],
}
_META = {
    "label": "Meta Reels (prudente)",
    "platform": "meta_reels", "basis": "published_guidance", "verified": False,
    "provenance": "Meta's published Reels ads safe-zone guidance: keep about 14 % at the top, 35 % at the bottom "
                  "and 6 % on each side free of text and logos. A prudent reference for organic Reels too, not a "
                  "universal rule; not re-checked against the live page in this offline build.",
    "models": {"top": "account/audio header and top controls", "bottom": "caption, CTA, profile and actions",
               "left": "side margin", "right": "side margin and action icons"},
    "edges_px": {"top": _pct(14, H), "bottom": _pct(35, H), "left": _pct(6, W), "right": _pct(6, W)},
    "rails": [],
}
_SHORTS = {
    "label": "YouTube Shorts (ipotesi)",
    "platform": "youtube_shorts", "basis": "assumption", "verified": False,
    "provenance": "ASSUMPTION (no official numbers available offline): models the Shorts player UI on a phone. "
                  "Verify on current app versions/devices and update with a new version.",
    "models": {"top": "status bar, search/camera/menu buttons",
               "bottom": "title/description, channel handle and Subscribe, sound/remix chip, bottom navigation",
               "left": "edge crop", "rails": "like, dislike, comment, share, remix, sound buttons"},
    "edges_px": {"top": 240, "bottom": 576, "left": 48, "right": 0},
    "rails": [{"id": "safe_right_rail", "rect": [936, 768, 1080, 1344]}],
}
_TIKTOK = {
    "label": "TikTok (ipotesi)",
    "platform": "tiktok", "basis": "assumption", "verified": False,
    "provenance": "ASSUMPTION (no official numbers available offline): models the For You feed UI on a phone. "
                  "Verify on current app versions/devices and update with a new version.",
    "models": {"top": "status bar, LIVE / Following / For You tabs, search",
               "bottom": "username, caption text, sound ticker, bottom navigation",
               "left": "edge crop", "rails": "avatar/follow, like, comment, bookmark, share, sound disc"},
    "edges_px": {"top": 208, "bottom": 480, "left": 60, "right": 0},
    "rails": [{"id": "safe_right_rail", "rect": [944, 704, 1080, 1440]}],
}


def _union(*profiles: dict) -> dict:
    """Most restrictive combination: max of each edge, bounding box of the rails."""
    edges = {k: max(p["edges_px"][k] for p in profiles) for k in EDGE_LIMITS}
    rails = [r["rect"] for p in profiles for r in p["rails"]]
    out = []
    if rails:
        x0, y0 = min(r[0] for r in rails), max(min(r[1] for r in rails), edges["top"])
        x1, y1 = max(r[2] for r in rails), min(max(r[3] for r in rails), H - edges["bottom"])
        if x0 < W - edges["right"] and y0 < y1:
            out.append({"id": "safe_right_rail", "rect": [x0, y0, x1, y1]})
    return {"edges_px": edges, "rails": out}


PROFILES: dict[tuple[str, int], dict[str, Any]] = {
    ("social_9x16_v1", 1): _SOCIAL,
    ("meta_reels_conservative", 1): _META,
    ("youtube_shorts", 1): _SHORTS,
    ("tiktok", 1): _TIKTOK,
    ("multi_platform_prudent", 1): {
        "label": "Multi-piattaforma prudente",
        "platform": "multi", "basis": "derived", "verified": False,
        "provenance": "Derived: the most restrictive combination (largest edge band, union of action rails) of "
                      "meta_reels_conservative v1, youtube_shorts v1 and tiktok v1. Inherits their assumptions.",
        "models": {"top": "union of the three", "bottom": "union of the three", "left": "union of the three",
                   "right": "union of the three", "rails": "union of the three action columns"},
        **_union(_META, _SHORTS, _TIKTOK),
    },
}
PROFILE_IDS = tuple(ident for ident, _ in PROFILES)


# ----------------------------------------------------------------- validation

def validate_geometry(raw: Any) -> dict:
    """Strict check of a resolved geometry ``{edges_px, rails}`` (never consults the registry)."""
    if not isinstance(raw, dict) or set(raw) != {"edges_px", "rails"}:
        raise SafeAreaError("Area sicura: geometria incompleta o con campi sconosciuti.")
    edges = raw["edges_px"]
    if not isinstance(edges, dict) or set(edges) != set(EDGE_LIMITS):
        raise SafeAreaError("Area sicura: margini incompleti.")
    out_edges = {}
    for key, (low, high) in EDGE_LIMITS.items():
        value = edges[key]
        if type(value) is not int or not low <= value <= high:
            raise SafeAreaError(f"Area sicura: margine {key} fuori intervallo ({low}–{high} px).")
        out_edges[key] = value
    rails = raw["rails"]
    if not isinstance(rails, list) or len(rails) > MAX_RAILS:
        raise SafeAreaError(f"Area sicura: al massimo {MAX_RAILS} zone parziali.")
    out_rails, seen = [], set()
    for row in rails:
        if not isinstance(row, dict) or set(row) != {"id", "rect"}:
            raise SafeAreaError("Area sicura: zona parziale non valida.")
        ident, rect = row["id"], row["rect"]
        if not isinstance(ident, str) or not _ZONE.fullmatch(ident) or ident in seen or ident in _EDGE_IDS.values():
            raise SafeAreaError("Area sicura: identificativo di zona non valido o duplicato.")
        if (not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect)
                or not (0 <= rect[0] < rect[2] <= W and 0 <= rect[1] < rect[3] <= H)):
            raise SafeAreaError("Area sicura: rettangolo fuori dal fotogramma 1080x1920.")
        seen.add(ident)
        out_rails.append({"id": ident, "rect": list(rect)})
    if out_edges["top"] + out_edges["bottom"] >= H or out_edges["left"] + out_edges["right"] >= W:
        raise SafeAreaError("Area sicura: i margini non lasciano spazio utile.")
    return {"edges_px": out_edges, "rails": out_rails}


def resolve(profile_id: Any, version: Any) -> dict:
    if not isinstance(profile_id, str) or type(version) is not int or (profile_id, version) not in PROFILES:
        raise SafeAreaError("Piattaforma di destinazione o versione sconosciute.")
    entry = PROFILES[(profile_id, version)]
    return validate_geometry({"edges_px": copy.deepcopy(entry["edges_px"]), "rails": copy.deepcopy(entry["rails"])})


def request_payload(raw: Any) -> dict:
    """Expand a client request ``{profile_id, version}`` into the canonical payload."""
    if not isinstance(raw, dict) or set(raw) != {"profile_id", "version"}:
        raise SafeAreaError("delivery.target.set: usa esattamente profile_id e version "
                            "(la geometria la calcola Pausio).")
    return {"profile_id": raw["profile_id"], "version": raw["version"],
            "resolved": resolve(raw["profile_id"], raw["version"])}


def validate_applied(raw: Any) -> dict:
    """Reducer-side check of a canonical payload. Never consults today's registry."""
    if not isinstance(raw, dict) or set(raw) != {"profile_id", "version", "resolved"}:
        raise SafeAreaError("delivery.target.set: campi obbligatori o sconosciuti.")
    ident, version = raw["profile_id"], raw["version"]
    if not isinstance(ident, str) or not _IDENT.fullmatch(ident):
        raise SafeAreaError("delivery.target.set: profile_id non valido.")
    if type(version) is not int or not 1 <= version <= 999:
        raise SafeAreaError("delivery.target.set: versione non valida.")
    return {"profile_id": ident, "version": version, "resolved": validate_geometry(raw["resolved"])}


# ------------------------------------------------------------------- resolver

_EDGE_IDS = {"top": "safe_top", "bottom": "safe_bottom", "left": "safe_left", "right": "safe_right"}


def _zones(geometry: dict) -> list[dict]:
    """Zone rectangles in a stable order: top, bottom, rails, left, right."""
    e = geometry["edges_px"]
    top, bottom = e["top"], H - e["bottom"]
    out = []
    if e["top"]:
        out.append({"id": "safe_top", "rect": [0, 0, W, top]})
    if e["bottom"]:
        out.append({"id": "safe_bottom", "rect": [0, bottom, W, H]})
    out.extend({"id": r["id"], "rect": list(r["rect"])} for r in geometry["rails"])
    if e["left"]:
        out.append({"id": "safe_left", "rect": [0, top, e["left"], bottom]})
    if e["right"]:
        out.append({"id": "safe_right", "rect": [W - e["right"], top, W, bottom]})
    return out


def _view(obj: Any):
    return getattr(obj, "view", obj)


def active(obj: Any) -> dict:
    """THE active safe area of a ProjectTape or ProjectView (None = no project -> default).

    ``source`` is ``"project"`` when the project selected a delivery target
    (``delivery.target.set``), otherwise ``"default"`` (historic
    ``social_9x16_v1`` behaviour). Geometry comes from the stored event, never
    from today's registry; label/provenance are looked up for display only.
    """
    if isinstance(obj, dict) and obj.get("canvas") == CANVAS and "zones" in obj and "source" in obj:
        return copy.deepcopy(obj)  # an already-resolved state (e.g. a recipe context)
    target = getattr(_view(obj), "delivery_target", None) if obj is not None else None
    if target:
        ident, version, geometry, source = target["profile_id"], target["version"], target["resolved"], "project"
    else:
        (ident, version), source = DEFAULT_PROFILE, "default"
        geometry = {"edges_px": PROFILES[DEFAULT_PROFILE]["edges_px"], "rails": PROFILES[DEFAULT_PROFILE]["rails"]}
    entry = PROFILES.get((ident, version))
    geometry = copy.deepcopy(geometry)
    zones = _zones(geometry)
    rect = _safe_rect(geometry)
    return {"profile_id": ident, "version": version, "source": source,
            "label": entry["label"] if entry else ident,
            "basis": entry["basis"] if entry else "stored",
            "verified": bool(entry and entry["verified"]),
            "known": entry is not None and entry["edges_px"] == geometry["edges_px"] and entry["rails"] == geometry["rails"],
            "canvas": CANVAS, **geometry, "zones": zones, "safe_rect": rect,
            "margins_px": {"top": rect[1], "bottom": H - rect[3], "left": rect[0], "right": W - rect[2]}}


def _safe_rect(geometry: dict) -> list[int]:
    e = geometry["edges_px"]
    right = min([W - e["right"], *(r["rect"][0] for r in geometry["rails"])])
    return [e["left"], e["top"], right, H - e["bottom"]]


def zones(obj: Any) -> list[dict]:
    """``[{id, rect:[x0, y0, x1, y1]}]`` unsafe zones (px on 1080x1920)."""
    return active(obj)["zones"]


def safe_rect(obj: Any) -> tuple[int, int, int, int]:
    """Conservative content rectangle clear of EVERY zone (rails included)."""
    return tuple(active(obj)["safe_rect"])


def margins(obj: Any) -> dict:
    """Per-edge margins of :func:`safe_rect` in px: ``{top, bottom, left, right}``."""
    return dict(active(obj)["margins_px"])


def clear_span(obj: Any, y0: float, y1: float) -> tuple[int, int] | None:
    """Widest horizontal ``(x0, x1)`` for a band [y0, y1) clear of every zone.

    Partial rails narrow the span only where they overlap the band. ``None``
    when the band enters the top or bottom edge zone.
    """
    state = active(obj)
    e = state["edges_px"]
    if y0 < e["top"] or y1 > H - e["bottom"]:
        return None
    x0, x1 = e["left"], W - e["right"]
    for rail in state["rails"]:
        r = rail["rect"]
        if r[1] < y1 and y0 < r[3]:
            if r[0] >= (x0 + x1) / 2:
                x1 = min(x1, r[0])
            else:
                x0 = max(x0, r[2])
    return (x0, x1) if x0 < x1 else None


def _overlap(rect, zone, min_px: float = 1, min_ratio: float = 0.0):
    w = min(rect[2], zone[2]) - max(rect[0], zone[0])
    h = min(rect[3], zone[3]) - max(rect[1], zone[1])
    if w < min_px or h < min_px:
        return None
    smaller = min((rect[2] - rect[0]) * (rect[3] - rect[1]), (zone[2] - zone[0]) * (zone[3] - zone[1]))
    ratio = w * h / smaller if smaller > 0 else 0
    return (round(w), round(h), round(ratio, 3)) if ratio >= min_ratio else None


def violations(obj: Any, rect, *, min_px: float = 1) -> list[str]:
    """Zone ids a rectangle ``(x0, y0, x1, y1)`` enters (by at least ``min_px`` on both axes)."""
    return [z["id"] for z in zones(obj) if _overlap(rect, z["rect"], min_px)]


def caption_box(config: dict, lines: int = 2) -> tuple[float, float, float, float]:
    """Widest possible caption block (text-free) for a caption config: full usable width, ``lines`` lines."""
    size, outline = config["font_size"], config["outline_size"]
    pad = 12 if config.get("background") else 0
    h = lines * size * LINE_HEIGHT + 2 * outline + 2 * pad
    cy = config["y_pct"] * H / 100
    cx = config.get("x_pct", 50) * W / 100
    half_w = (W - 2 * CAPTION_MARGIN_X) / 2
    return (cx - half_w, cy - h / 2, cx + half_w, cy + h / 2)


def caption_check(obj: Any, config: dict | None = None, *, lines: int = 2) -> dict:
    """Is the caption position clear of the active zones? Numbers and zone ids only.

    Uses the same intersection thresholds as the SP-05 layout preflight, so a
    caption that passes here produces no ``layout_safe_area`` for its block
    of ``lines`` full-width lines.
    """
    from .montage_layout import MIN_OVERLAP_PX, MIN_OVERLAP_RATIO
    view = _view(obj)
    if config is None:
        from .captions import CAPTION_PRESETS
        config = view.caption_config or CAPTION_PRESETS.get(view.caption_style, CAPTION_PRESETS["social"])
    state = active(view)
    box = caption_box(config, lines)
    hits = [z["id"] for z in state["zones"] if _overlap(box, z["rect"], MIN_OVERLAP_PX, MIN_OVERLAP_RATIO)]
    best = None
    for y in range(int(config["y_pct"]), 0, -1):
        probe = caption_box({**config, "y_pct": y}, lines)
        if not any(_overlap(probe, z["rect"], MIN_OVERLAP_PX, MIN_OVERLAP_RATIO) for z in state["zones"]):
            best = y
            break
    return {"status": "clear" if not hits else "enters_zone", "zones": hits, "y_pct": config["y_pct"],
            "max_clear_y_pct": config["y_pct"] if not hits else best, "assumed_lines": lines,
            "font_size": config["font_size"], "profile_id": state["profile_id"], "version": state["version"]}


# ------------------------------------------------------------------ discovery

def catalog() -> dict:
    """Full text-free profile catalog for Studio (zones for the overlay preview)."""
    return {"format": FORMAT, "schema_version": SCHEMA_VERSION, "command": COMMAND, "canvas": CANVAS,
            "default": {"profile_id": DEFAULT_PROFILE[0], "version": DEFAULT_PROFILE[1]},
            "profiles": [{"profile_id": ident, "version": version, "label": e["label"], "platform": e["platform"],
                          "basis": e["basis"], "verified": e["verified"], "provenance": e["provenance"],
                          "models": dict(e["models"]), "edges_px": dict(e["edges_px"]),
                          "rails": copy.deepcopy(e["rails"]), "zones": _zones(e),
                          "safe_rect": _safe_rect(e)}
                         for (ident, version), e in PROFILES.items()]}


def discovery() -> dict:
    """Compact capability summary for pausio_get_capabilities."""
    return {"format": FORMAT, "schema_version": SCHEMA_VERSION, "command": COMMAND, "canvas": CANVAS,
            "default": f"{DEFAULT_PROFILE[0]} v{DEFAULT_PROFILE[1]} (no delivery target selected)",
            "profiles": [{"profile_id": ident, "version": version, "basis": e["basis"], "verified": e["verified"],
                          "safe_rect": _safe_rect(e)} for (ident, version), e in PROFILES.items()],
            "zones": "pausio_get_capabilities command_types=['delivery.target.set'] -> payload.properties."
                     "profile_id.x-profiles (edges, rails, provenance)",
            "consumers": ["layout_safe_area (readiness)", "scene recipe geometry", "caption position check",
                          "readiness info safe_area_profile"]}
