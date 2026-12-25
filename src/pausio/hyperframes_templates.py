"""Versioned, bounded editorial recipes. No caller-supplied HTML/CSS/JS or URLs.

The scene model is the common source for native HyperFrames and visual tests;
the only persisted editing objects remain normal composition assets/commands.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from copy import deepcopy

from .media_library import LibraryError
from . import hyperframes_registry as registry

VERSION = 1
PROFILE = "modern-tech-editorial-v3-registry"
PALETTE = {
    "dark": dict(canvas="#07101F", ink="#F4F7FB", body="#DCE5F2", secondary="#AEBBD0",
                 accent="#6F9CFF", line="#20314A"),
    "light": dict(canvas="#F8FAFC", ink="#081333", body="#1F2D48", secondary="#4A5B78",
                  accent="#145BFF", line="#D5DEEF"),
}

# Field name, label, char limit, demo placeholder. Actual glyph fit is checked
# separately in the native browser before rendering; text is escaped regardless.
TEMPLATES = {
    "editorial-hook": ("Titolo editoriale", 2500, 4000, "image", [
        ("line1", "Prima riga", 32, "Una nuova idea"), ("line2", "Enfasi", 32, "da verificare.")], ()),
    "worked-example": ("Esempio concreto", 4300, 8000, "video", [
        ("context", "Contesto", 28, "Esempio"), ("line1", "Prima riga", 44, "Un input valido"),
        ("line2", "Seconda riga", 44, "produce un esito."),
        ("expression", "Operazione", 32, "A + B"), ("result", "Esito", 22, "Verificato")],
        ("expression_ms", "result_ms")),
    "evidence-metric": ("Dato con fonte", 3000, 8000, "video", [
        ("context", "Contesto", 28, "Valore dimostrativo"), ("value", "Valore", 12, "42"),
        ("unit", "Unità", 24, "ms / richiesta"), ("insight", "Significato", 44, "Tempo di risposta"),
        ("source", "Fonte effettiva", 70, "Fonte: esempio sintetico")], ()),
    "comparison": ("Confronto", 3900, 8000, "video", [
        ("heading", "Titolo", 38, "Due approcci"), ("first_label", "Etichetta A", 18, "Approccio A"),
        ("first", "Descrizione A", 35, "Orientato al compito"), ("second_label", "Etichetta B", 18, "Approccio B"),
        ("second", "Descrizione B", 35, "Orientato al risultato")], ("second_ms",)),
    "process-flow": ("Processo in tre passaggi", 4300, 8000, "video", [
        ("heading", "Titolo", 40, "Dal problema alla soluzione"),
        ("step1", "Passaggio 1", 32, "Definire"), ("step2", "Passaggio 2", 32, "Progettare"),
        ("step3", "Passaggio 3", 32, "Verificare")], ("step2_ms", "step3_ms")),
    "key-takeaway": ("Messaggio chiave", 2500, 5000, "image", [
        ("line1", "Prima riga", 32, "Una scelta concreta"), ("line2", "Enfasi", 32, "fa la differenza.")], ()),
}


def catalog():
    """No filesystem paths or arbitrary source fields are exposed."""
    return {"recipe_version": VERSION, "profile": PROFILE, "registry_revision": registry.REVISION, "themes": list(PALETTE),
            "templates": [{"id": key, "label": spec[0], "min_duration_ms": spec[1],
                           "max_duration_ms": spec[2], "role": spec[3],
                           "registry_components": list(registry.COMPONENTS[key]),
                           "fields": [{"name": n, "label": title, "max_length": limit, "placeholder": demo}
                                      for n, title, limit, demo in spec[4]], "beats": list(spec[5])}
                          for key, spec in TEMPLATES.items()]}


def _invalid():
    return LibraryError("Ricetta HyperFrames non valida: controlla campi, durata e tempi di entrata.")


def validate(raw):
    if not isinstance(raw, dict) or set(raw) not in (
        {"recipe_version", "template", "theme", "duration_ms", "values"},
        {"recipe_version", "template", "theme", "duration_ms", "values", "beats"},
    ):
        raise _invalid()
    key, theme, duration = raw["template"], raw["theme"], raw["duration_ms"]
    if (type(raw["recipe_version"]) is not int or raw["recipe_version"] != VERSION
            or not isinstance(key, str) or key not in TEMPLATES
            or not isinstance(theme, str) or theme not in PALETTE):
        raise _invalid()
    _, lo, hi, role, fields, beat_keys = TEMPLATES[key]
    values = raw["values"]
    if (type(duration) is not int or not lo <= duration <= hi or not isinstance(values, dict)
            or (role == "video" and duration % 100 != 0)):
        raise _invalid()
    if set(values) != {f[0] for f in fields}:
        raise _invalid()
    for name, _, limit, _ in fields:
        value = values[name]
        if (not isinstance(value, str) or not value or value != value.strip() or len(value) > limit
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF for c in value)):
            raise _invalid()
    if key == "evidence-metric" and not re.fullmatch(r"[+−-]?[0-9]+(?:[.,][0-9]+)?", values["value"]):
        raise _invalid()
    defaults = {"expression_ms": 700, "result_ms": 1800, "second_ms": 1400,
                "step2_ms": 700, "step3_ms": 1800}
    beats = raw.get("beats", {k: defaults[k] for k in beat_keys})
    if not isinstance(beats, dict) or set(beats) != set(beat_keys):
        raise _invalid()
    previous = -120
    for k in beat_keys:
        t = beats[k]
        if type(t) is not int or t < max(280, previous + 400) or t > duration - 2300:
            raise _invalid()
        previous = t
    return {**deepcopy(raw), "beats": {k: beats[k] for k in beat_keys}}


def compile_scene(raw):
    recipe = validate(raw)
    key, theme, duration, v, beats = (recipe[k] for k in ("template", "theme", "duration_ms", "values", "beats"))
    p = PALETTE[theme]
    width, height = 1080, 1920
    placement = {"full_frame": True, "x_pct": 50, "y_pct": 50, "width_pct": 50}
    nodes = []

    def shape(atom, x, y, w, h, tone="canvas", radius=0):
        nodes.append(dict(atom=atom, kind="shape", x=x, y=y, w=w, h=h, color=p[tone], radius=radius))

    def text(atom, value, x, y, w, h, size, tone="ink", weight=700, display=False, enter=0):
        nodes.append(dict(atom=atom, kind="text", value=value, x=x, y=y, w=w, h=h, size=size,
                          color=p[tone], weight=weight, family="Plus Jakarta Sans" if display else "Inter", enter=enter))

    if key in {"editorial-hook", "key-takeaway"}:
        width, height = 604, 184
        # Pausio x/y are percentages of remaining free space, not centers.
        placement = {"x_pct": 16, "y_pct": 14, "width_pct": 56}
        shape("surface", 0, 0, width, height, radius=12)
        # Calm title card: two levels, not a second full headline.
        text("heading", v["line1"], 32, 16, 540, 66, 48, display=True, weight=800)
        if key == "key-takeaway":
            shape("rule", 32, 84, 80, 2, "line")
        text("emphasis", v["line2"], 32, 91, 540, 74, 58, "accent", 800, True)
    elif key == "worked-example":
        shape("surface", 0, 0, width, height)
        text("label", v["context"], 96, 490, 816, 48, 34, "secondary")
        text("heading", v["line1"], 96, 555, 816, 103, 76, weight=800, display=True)
        text("heading", v["line2"], 96, 654, 816, 103, 76, weight=800, display=True)
        shape("rule", 96, 800, 816, 2, "line")
        text("body", v["expression"], 96, 840, 816, 91, 64, "body", enter=beats["expression_ms"])
        text("tag", v["result"], 96, 942, 816, 100, 72, "accent", 800, True, beats["result_ms"])
    elif key == "evidence-metric":
        shape("surface", 0, 0, width, height)
        text("label", v["context"], 96, 420, 816, 52, 34, "secondary")
        text("number", v["value"], 96, 500, 816, 170, min(144, int(816 / (max(1, len(v["value"])) * .68))), "accent", enter=280)
        text("unit", v["unit"], 96, 670, 816, 65, 48, "body")
        shape("rule", 96, 780, 816, 2, "line")
        text("heading", v["insight"], 96, 830, 816, 120, 54, weight=800, display=True)
        text("reference", v["source"], 96, 1050, 816, 54, 30, "secondary", 400)
    elif key == "comparison":
        shape("surface", 0, 0, width, height)
        text("heading", v["heading"], 96, 425, 816, 110, 64, weight=800, display=True)
        shape("rule", 96, 565, 816, 2, "line")
        text("label", v["first_label"], 96, 605, 816, 50, 36, "secondary")
        text("body", v["first"], 96, 670, 816, 88, 56, "body", 700)
        shape("rule", 96, 800, 816, 2, "line")
        text("label", v["second_label"], 96, 840, 816, 50, 36, "secondary", enter=beats["second_ms"])
        text("emphasis", v["second"], 96, 905, 816, 88, 56, "accent", 800, True, beats["second_ms"])
    else:  # process-flow: one clear sequence, no decorative badges
        shape("surface", 0, 0, width, height)
        text("heading", v["heading"], 96, 400, 816, 100, 60, weight=800, display=True)
        # Three labelled beats; single blue focus on last step. Dividers not fake progress.
        for i, t in enumerate((0, beats["step2_ms"], beats["step3_ms"])):
            y = 565 + i * 172
            shape("rule", 96, y - 18, 816, 2, "line")
            text("label", f"0{i+1}", 96, y, 92, 82, 40, "secondary", enter=t)
            text("heading", v[f"step{i+1}"], 208, y, 704, 82, 56,
                 "accent" if i == 2 else "ink", 800, True, t)
    if any(n["x"] < 0 or n["y"] < 0 or n["x"] + n["w"] > width or n["y"] + n["h"] > height for n in nodes):
        raise _invalid()
    return dict(version=VERSION, profile=PROFILE, template=key, theme=theme, duration_ms=duration,
                width=width, height=height, placement=placement, nodes=nodes,
                registry_revision=registry.REVISION, registry_components=list(registry.COMPONENTS[key]),
                recipe_sha256=hashlib.sha256(json.dumps(recipe, ensure_ascii=False, sort_keys=True,
                                                       separators=(",", ":")).encode()).hexdigest())


def composition_html(scene):
    """Only call with the result of compile_scene, never a request object."""
    duration = f'{scene["duration_ms"]/1000:.3f}'
    nodes = []
    for i, n in enumerate(scene["nodes"]):
        style = f'position:absolute;left:{n["x"]}px;top:{n["y"]}px;width:{n["w"]}px;height:{n["h"]}px;'
        if n["kind"] == "shape":
            style += f'background:{n["color"]};border-radius:{n["radius"]}px'
        else:
            style += (f'display:flex;align-items:center;color:{n["color"]};font:{n["weight"]} '
                      f'{n["size"]}px "{n["family"]}";line-height:1;white-space:nowrap;overflow:visible')
        attrs, value = registry.fragment(scene["template"], n)
        nodes.append(f'<div id="a{i}" data-atom="{n["atom"]}"{attrs} style="{html.escape(style, quote=True)}">{value}</div>')
    animations = registry.timeline(scene["template"], scene["nodes"])
    static = " data-no-timeline" if not animations else ""
    return f"""<!doctype html><html lang="it"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'">
<style>html,body{{margin:0;padding:0;background:transparent}}*{{box-sizing:border-box}}
@font-face{{font-family:"Plus Jakarta Sans";src:url("./display-800.woff2");font-weight:800}}
@font-face{{font-family:Inter;src:url("./inter-700.woff2");font-weight:700}}
@font-face{{font-family:Inter;src:url("./inter-400.woff2");font-weight:400}}
{registry.CSS}</style></head>
<body><div id="root" data-composition-id="main" data-start="0" data-duration="{duration}" data-width="{scene["width"]}" data-height="{scene["height"]}"{static} style="position:relative;width:{scene["width"]}px;height:{scene["height"]}px;overflow:hidden">
<div id="scene-content" style="position:absolute;inset:0">
{registry.lockup(scene['template'], ''.join(nodes))}</div></div><script src="./gsap.min.js"></script><script>
window.__timelines=window.__timelines||{{}};const tl=gsap.timeline({{paused:true}});
{animations}
window.__timelines.main=tl;
</script></body></html>"""
