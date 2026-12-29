"""Moltisanti A+C. Compile selected speech to ordinary output-time scene commands."""
from __future__ import annotations

import hashlib
import re
import textwrap

from .captions import _ass_color

PROFILE = "moltisanti_ac"
OVERRIDES = {"palette.accent": "#6F9CFF", "palette.background": "#07101F",
             "palette.primary": "#081333", "palette.text": "#F4F7FB",
             "type.primary_family": "Inter", "type.primary_weight": 700,
             "caption.y_pct": 74, "motion.duration_ms": 360}


def field(key, label, maximum, example):
    return dict(key=key, label=label, type="text", max_length=maximum, default=example)


TEMPLATES = {
    "motion_a": dict(label="Moltisanti A · Riquadro", layout="overlay",
                     min_duration_ms=2500, max_duration_ms=6000, recommended_duration_ms=3200,
                     fields=[field("kicker", "Etichetta", 24, "AI LOCALE"),
                             field("first", "Prima riga", 22, "L’AI funziona"),
                             field("second", "Seconda riga", 22, "senza internet?")]),
    "motion_c": dict(label="Moltisanti C · Percorso", layout="fullscreen",
                     min_duration_ms=3200, max_duration_ms=8000, recommended_duration_ms=4000,
                     fields=[field("heading", "Titolo", 30, "Sul telefono"),
                             field("input", "Ingresso", 14, "Domanda"),
                             field("node", "Elaborazione", 12, "AI"),
                             field("output", "Uscita", 14, "Risposta")]),
}


def compose(scene, event, safe):
    """Fixed vector geometry shared by preview, range and export."""
    start = scene["start_ms"]
    end = start + scene["duration_ms"]
    data = scene["content"]
    ink, blue, panel = "#F4F7FB", "#6F9CFF", "#0B1628"
    out = []

    def paint(layer, delay, color, tags, value):
        out.append(event(layer, start + delay, end, value,
                         r"\bord0\shad0\fad(360,240)\c" + _ass_color(color) + tags))

    def rect(x, y, w, h, color, delay=0, layer=2, r=0):
        a, b = x+w, y+h
        path = (f"m {x+r} {y} l {a-r} {y} b {a} {y} {a} {y} {a} {y+r} "
                f"l {a} {b-r} b {a} {b} {a} {b} {a-r} {b} l {x+r} {b} "
                f"b {x} {b} {x} {b} {x} {b-r} l {x} {y+r} b {x} {y} {x} {y} {x+r} {y}")
        paint(layer, delay, color, r"\an7\pos(0,0)\p1", path)

    def label(key, x, y, size, color, delay, width, left=False):
        value = data[key]
        family = "Inter" if size < 50 else "Plus Jakarta Sans"
        size = min(size, int(width / sum(1 if ch.isupper() or ord(ch)>1024 else .68 for ch in value)))
        tags = (rf"\an{4 if left else 5}\move({x},{y+16},{x},{y},0,360)"
                rf"\fn{family}\fs{size}\b1\q2")
        paint(6, delay, color, tags, safe(value))

    if scene["template"] == "motion_a":
        rect(72, 912, 840, 336, panel, r=32)
        rect(112, 971, 44, 6, blue, layer=3)
        label("kicker", 176, 974, 34, blue, 60, 675, True)
        label("first", 112, 1074, 80, ink, 130, 760, True)
        label("second", 112, 1164, 80, blue, 270, 760, True)
    else:
        rect(0, 0, 1080, 1920, "#07101F")
        for i in range(0, 1920, 80):
            rect(0, i, 1080, 1, "#14233E", layer=3)
            if i < 1080:
                rect(i, 0, 1, 1920, "#14233E", layer=3)
        label("heading", 496, 326, 72, blue, 80, 820)
        rect(236, 440, 520, 800, blue, 130, 4, 64)
        rect(240, 444, 512, 792, panel, 140, 5, 60)
        rect(440, 478, 112, 12, ink, 190, 6, 6)
        label("input", 496, 586, 52, ink, 260, 440)
        for y, delay in [(650, 400), (958, 950)]:
            rect(494, y, 4, 82, blue, delay, 6)
            paint(7, delay, ink, rf"\an7\move(489,{y},489,{y+70},0,460)\p1",
                  "m 0 0 l 14 0 14 14 0 14")
        rect(290, 760, 412, 160, "#145BFF", 720, 6, 32)
        label("node", 496, 840, 72, "#FFFFFF", 810, 368)
        label("output", 496, 1112, 52, ink, 1300, 440)
    return "".join(out)


def speech(clips, groups):
    from . import timeline_remap
    cursor = 0
    for clip, words in zip(clips, groups, strict=True):
        if not clip.get("muted"):
            for word in words:
                offset = round((word["start_ms"] - clip["start_ms"]) * 100 / clip.get("speed_pct", 100))
                yield cursor + offset, word["text"]
        cursor += timeline_remap.clip_output_duration_ms(clip)


def terms(value):
    return set(re.findall(r"\w{4,}", value.casefold())) - {"come", "della", "questo", "quale", "sono"}


def plan(alt, brief, clips, groups):
    """Director beats take precedence. Otherwise quote short, relevant speech only."""
    from . import timeline_remap
    from .scene_templates import validate_scene
    total = timeline_remap.total_output_ms(clips)
    words = list(speech(clips, groups))
    commands = alt["commands"]
    direction = alt["direction_label"].casefold()
    constraints = " ".join(brief.get("constraints", []))
    if re.search(r"senza grafic|solo (?:voce|volto|parlato)|no graphics", direction+" "+constraints.lower()):
        return
    busy = []
    first_generated = len(commands)
    for cmd in commands:
        if cmd["type"].startswith(("graphic.", "video.overlay.", "image.overlay.")):
            return
        if cmd["type"].startswith("scene."):
            scene = cmd["payload"].get("scene")
            if not isinstance(scene, dict) or not all(type(scene.get(k)) is int for k in ("start_ms", "duration_ms")):
                return
            busy.append((scene["start_ms"], scene["start_ms"]+scene["duration_ms"]))
    def add(kind, at, duration, parts, strict=False):
        keys = [f["key"] for f in TEMPLATES[kind]["fields"]]
        ident = hashlib.sha256(f"{alt['alternative_id']}:{kind}:{at}".encode()).hexdigest()[:32]
        try:
            content = dict(zip(keys, parts, strict=True))
            scene = validate_scene(dict(id=ident, template=kind, accent="profile", content=content,
                                        start_ms=at, duration_ms=duration), total, profile_accent=True)
        except ValueError:
            if strict:
                raise ValueError("Campi o durata A+C non validi. Controlla il catalogo scene.")
            return
        if any(c["type"] == "scene.template.add" and c["payload"]["scene"].get("id") == ident
               for c in commands):
            return
        if not any(at <= t < at+duration for t, _ in words):
            if strict:
                raise ValueError("A+C richiede parole temporizzate nel passaggio scelto.")
            return
        if len(busy) >= 16 or len(commands) >= 24 or any(
                at < b+400 and a < at+duration+400 for a,b in busy):
            if strict:
                raise ValueError("A+C richiede spazio libero e almeno 400 ms tra le scene.")
            return
        busy.append((at, at+duration))
        commands.append({"type":"scene.template.add", "payload":{"scene":scene}})
        commands[first_generated:] = sorted(commands[first_generated:], key=lambda c: c["payload"]["scene"]["start_ms"])

    beats = [b for b in alt["visual_beats"] if b["kind"] in TEMPLATES]
    if beats:
        for b in beats:
            add(b["kind"], b["output_start_ms"], b["duration_ms"],
                [s.strip() for s in b["label"].split("|")], True)
        return
    if not words or any(c["type"].startswith("scene.") for c in commands):
        return
    focus = terms(" ".join([direction, brief.get("thesis",""), brief.get("takeaway",""),
                            *(b["label"] for b in alt["visual_beats"])]))
    if not re.search(r"\bsolo (a|riquadro)\b", direction):
        for i,(at,_) in enumerate(words):
            if i and not re.search(r"[.!?;:]$", words[i-1][1]) and at-words[i-1][0]<950:
                continue
            fragment = []
            for t,word in words[i:i+24]:
                if t-at>6000:
                    break
                fragment.append(word)
                if re.search(r"[.!?;]$",word):
                    break
            sentence = " ".join(fragment)
            if not terms(sentence) & focus or at+3200>total:
                continue
            steps = re.fullmatch(r"prima ([^,]{1,14}),? poi ([^,]{1,12}),? (?:e )?infine ([^,.!?]{1,14})[.]?",
                                 sentence,re.I)
            if steps:
                add("motion_c",at,min(4000,total-at),["Tre passaggi",*steps.groups()])
                break
            if (re.search(r"\b(?:modello|ai|assistente)\b", sentence, re.I)
                    and re.search(r"\b(?:elabora|gira|funziona|esegue)\b",sentence,re.I)
                    and re.search(r"\b(?:sul|nel) (?:mio |tuo )?(?:telefono|dispositivo|smartphone)\b",sentence,re.I)
                    and not re.search(r"\b(?:non|mai|forse|se|cloud)\b|\?",sentence,re.I)):
                add("motion_c",at,min(4000,total-at),["Sul dispositivo","Ingresso","Modello","Uscita"])
                break
    if re.search(r"\bsolo (c|schema)\b", direction):
        return
    candidates = []
    phrase = []
    for i,(at,w) in enumerate(words):
        if not phrase:
            start = at
        phrase.append(w)
        if i+1<len(words) and not re.search(r"[.!?;:]$",w) and words[i+1][0]-at<950:
            continue
        copy = " ".join(phrase)
        phrase = []
        score = len(terms(copy) & focus)
        if score and 2 <= len(copy.split()) and len(copy)<=43 and start+2500<=total:
            candidates.append((-score,start,copy))
    for _,at,copy in sorted(candidates):
        lines = textwrap.wrap(copy,width=max(12,(len(copy)+1)//2),break_long_words=False,break_on_hyphens=False)
        if len(lines)!=2:
            lines = textwrap.wrap(copy,22,break_long_words=False,break_on_hyphens=False)
        if len(lines)==1:
            lines=copy.split(" ",1)
        before = len(commands)
        add("motion_a",at,min(3200,total-at),["DOMANDA" if copy.endswith("?") else "IN EVIDENZA",*lines])
        if len(commands)>before:
            break
