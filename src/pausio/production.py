"""Pure production recipes over active v11 events. No files, grants or approvals."""
from hashlib import sha256
import re
from statistics import median

from .brand_outro import CARDS, MUSIC
from .style_profiles import request_payload
from .project_commands import MULTI_SOURCE_MEDIA, ProjectTape, multi_output_captions, multi_output_clips

HUMAN = "25e201d7a41b6cf3435e532c8854554e39e06d6255a0430c9042ce40bed9963a"
ROLES = ("hook", "context", "reveal", "explain", "implication", "takeaway", "outro")
SOUNDS = ("riser", "impact", "outro")
BOUNDS = {"opening_db": (-36, 12), "zoom_pct": (100, 130), "titles_per_minute": (0, 12),
          "zooms_per_minute": (0, 12), "emphasis_pct": (0, 100),
          **{key + "_db": (-36, 12) for key in SOUNDS}}


def builtins():
    """Editorial starting points. Only capture measures an actual reference."""
    return {
        key: dict(id=key, name=name, version="1.0", brand="moltisanti_signature",
                  music="Human Intelligence", outro="A", mix=mix, zoom_pct=zoom,
                  titles_per_minute=titles, zooms_per_minute=motion, emphasis_pct=15,
                  riser_db=gain, opening_db=0 if key == "insight" else gain,
                  impact_db=-6 if key == "insight" else gain-3, outro_db=-36)
        for key, name, mix, zoom, titles, motion, gain in (
            ("insight", "AI Insight", "Balanced", 104, 7, 2, -11),
            ("demo", "AI Demo", "Minimal", 104, 3, 2, -18),
            ("signal", "AI Signal", "Expressive", 112, 8, 8, -9))
    }


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def validate_style(style):
    if isinstance(style, str):
        style = builtins().get(style)
    if not isinstance(style, dict) or set(style) != set(builtins()["insight"]):
        raise ValueError("Campi dello stile di produzione non validi.")
    for key, (low, high) in BOUNDS.items():
        if not _integer(style[key], low, high):
            raise ValueError(f"{key} deve essere un intero tra {low} e {high}.")
    for key, pattern in (("id", r"[a-z][a-z0-9_-]{0,39}"), ("version", r"[0-9]{1,4}\.[0-9]{1,4}"),
                         ("name", r"[\w .-]{1,60}")):
        if not isinstance(style[key], str) or not re.fullmatch(pattern, style[key]):
            raise ValueError(f"Stile di produzione, {key} non valido.")
    for key in ("brand", "outro", "music", "mix"):
        if style[key] not in [row[key] for row in builtins().values()]:
            raise ValueError(f"Stile di produzione, {key} sconosciuto.")
    return dict(style)


def _observe(tape, duration):
    view = tape.view
    cues = multi_output_captions(tape)
    words = sum(len(c["text"].split()) for c in cues)
    marked = [c for c in cues if c.get("emphasis")]
    return dict(duration_ms=duration, clips=len(view.clips),
                titles=sum(g["y_pct"] <= 35 for g in view.graphic_overlays),
                zooms=len(view.video_fx), captions=len(cues), caption_style=view.caption_style,
                emphasis_pct=round(100*sum(len(c["emphasis"]) for c in marked)/words) if words else None,
                highlighted_thirds=len({min(2, 3*c["start_ms"]//duration) for c in marked}),
                opening_riser=any(c.get("bus") == "riser" and c["start_ms"] < 3000
                                  and not c.get("muted") for c in view.audio_clips),
                brand=(view.style_profile or {}).get("profile_id"),
                outro=(view.style_profile or {}).get("outro", {}).get("template"),
                human_intelligence=any(c.get("outro_music") and c["asset_sha256"] == HUMAN
                                       and not c.get("muted") for c in view.audio_clips))


def _capture(view, style, observed):
    # Reuse statistics only, never copy transcript, titles, names or asset identifiers.
    for key in ("titles", "zooms"):
        style[key+"_per_minute"] = min(12, round(observed[key]*60000/observed["duration_ms"]))
    if observed["emphasis_pct"] is not None:
        style["emphasis_pct"] = min(100, observed["emphasis_pct"])
    if view.video_fx:
        style["zoom_pct"] = round(median(max(f["start_scale_pct"], f["end_scale_pct"])
                                         for f in view.video_fx))
    for clip in view.audio_clips:
        if clip.get("bus") == "riser" and clip["start_ms"] < 3000:
            style["opening_db"] = clip["gain_db"]
    for key, bus in zip(SOUNDS, ("riser", "sfx", "music")):
        gains = [c["gain_db"] for c in view.audio_clips
                 if c.get("bus") == bus and not c.get("muted")
                 and (key != "outro" or c.get("outro_music"))]
        if gains:
            style[key+"_db"] = round(median(gains))
    return {"style": validate_style(style), "observed": observed}


def _beats(data, duration, style):
    beats = data.get("beats", [])
    if not isinstance(beats, list) or len(beats) > 24:
        raise ValueError("Massimo 24 momenti narrativi.")
    if not beats:
        beats = [{"at_ms": duration*p//100, "role": role}
                 for role, p in zip(ROLES, (0, 9, 20, 38, 58, 80, 95))]
    last = -1
    result = []
    for beat in beats:
        if (not isinstance(beat, dict) or beat.get("role") not in ROLES
                or not _integer(beat.get("at_ms"), last+1, duration-1)
                or set(beat) - {"at_ms", "role", "title", "zoom", "sound", "caption_id", "word_indexes"}
                or type(beat.get("zoom", False)) is not bool
                or ("title" in beat and (not isinstance(beat["title"], str)
                    or not 1 <= len(beat["title"].strip()) <= 100))
                or beat.get("sound", "none") not in (*SOUNDS, "none")
                or ("caption_id" in beat) != ("word_indexes" in beat)):
            raise ValueError("Momento narrativo non valido o fuori ordine.")
        last, role = beat["at_ms"], beat["role"]
        sound = {"hook": "riser", "reveal": "riser", "outro": "outro",
                 "implication": "impact"}.get(role, "none")
        if style["mix"] == "Minimal" and role not in ("hook", "outro"):
            sound = "none"
        if style["mix"] == "Balanced" and role == "takeaway":
            sound = "riser"
        rank = ("hook", "reveal", "implication", "takeaway", "explain", "context", "outro").index(role)
        motion = rank < min(6, max(1, round(duration*style["zooms_per_minute"]/60000)))
        result.append({"zoom": motion and bool(style["zooms_per_minute"]), "sound": sound, **beat})
    return result


def _identifier(*parts):
    return sha256(repr(parts).encode()).hexdigest()[:32]


def _visuals(beat, clip, limit, style, graphics, effects, warnings):
    at = beat["at_ms"]
    speed = clip.get("speed_pct", 100)
    start = clip["start_ms"] + round((at-clip["output_start_ms"])*speed/100)

    for field, rows, minimum in (("title", graphics, 400), ("zoom", effects, 900)):
        if not beat.get(field):
            continue
        span = 2000 if field == "title" else 4500
        end = min(clip["end_ms"], start+round(min(span, limit-at)*speed/100))
        if end-start < minimum or any(
                row["segment_id"] == clip["clip_id"] and row["start_ms"] < end
                and row["end_ms"] > start for row in rows):
            warnings.append(f"{field} a {at} ms omesso per spazio insufficiente o sovrapposizione.")
            continue
        row = dict(id=_identifier(field, clip["clip_id"], start), segment_id=clip["clip_id"],
                   start_ms=start, end_ms=end)
        if field == "title":
            row.update(kind="tip", animation="slide", text=beat[field], x_pct=74,
                       y_pct=13, font_size=68, color="#4BF6CB")
            yield {"type": "graphic.overlay.add", "payload": {"graphic": row}}
        else:
            row.update(kind="pulse", start_scale_pct=100, end_scale_pct=style["zoom_pct"],
                       anchor_x_pct=42, anchor_y_pct=31)
            yield {"type": "video.transform.add", "payload": {"effect": row}}
        rows.append(row)


def _audio(beat, asset, duration, style, outro):
    key, at = beat["sound"], beat["at_ms"]
    if not isinstance(asset, dict) or set(asset) != {"asset_sha256", "filename", "duration_ms"} or not (
            _integer(asset["duration_ms"], 1, 180000)):
        raise ValueError("Audio non valido, usare un asset del catalogo autorizzato.")
    length = min(duration-at, asset["duration_ms"], 2200)
    clip = dict(asset, start_ms=at, duration_ms=length, id=_identifier(key, at),
                bus="riser" if key == "riser" else "sfx", gain_db=style[key+"_db"],
                fade_in_ms=min(40, length//4), fade_out_ms=min(150, length//4))
    if key == "riser" and beat["role"] == "hook":
        clip.update(gain_db=style["opening_db"])
    if key == "outro":
        offset = MUSIC[HUMAN][0]
        if (outro != "A" or asset["asset_sha256"] != HUMAN
                or asset["duration_ms"] < max(30000, offset + CARDS["A"][0])):
            raise ValueError("Richiesta la traccia completa Human Intelligence e l’outro A.")
        clip.update(bus="music", outro_music=True, start_ms=duration-1, duration_ms=1,
                    source_start_ms=29999, fade_in_ms=0, fade_out_ms=0)
    return clip


def _keywords(cue):
    """Prefer a number, acronym or descriptive term. Preserve original token indexes."""
    ignored = {"questo", "questa", "quindi", "quello", "quella", "anche", "quando",
               "perché", "della", "delle", "degli", "nella", "dello", "dalla", "sono",
               "come", "essere", "tutto", "ancora", "molto", "abbiamo", "sempre"}
    ranked = []
    for i, token in enumerate(cue["text"].split()):
        word = token.strip(".,;:!?«»()'’\"")
        if not re.fullmatch(r"[\w%+-]{1,28}", word) or word.casefold() in ignored:
            continue
        salient = any(c.isdigit() for c in word) or (word.isupper() and len(word) > 1)
        if salient or len(word) >= 5:
            ranked.append((salient, len(word), -i))
    return [-r[2] for r in sorted(ranked, reverse=True)]


def _distributed(items, count):
    if count >= len(items):
        return items
    return [items[(2*i+1)*len(items)//(2*count)] for i in range(count)]


def _speech_map(beats, cues, style, duration, graphics, warnings):
    """Snap to the nearest visible cue inside each narrative window."""
    if not cues:
        return beats
    snapped = []
    titles = {g["text"].casefold() for g in graphics if g["y_pct"] <= 35}
    capacity = max(0, min(12-len(graphics), round(style["titles_per_minute"]*duration/60000)
                          - sum(g["y_pct"] <= 35 for g in graphics)))
    candidates = []
    for i, beat in enumerate(beats):
        at = beat["at_ms"]
        low = (beats[i-1]["at_ms"]+at)//2 if i else 0
        high = (beats[i+1]["at_ms"]+at)//2 if i+1 < len(beats) else duration
        window = [c for c in cues if low <= c["start_ms"] < high]
        if not window:
            if beat["role"] == "outro":
                snapped.append(beat)
            continue
        cue = min(window, key=lambda c: abs(c["start_ms"]-at))
        beat["at_ms"] = cue["start_ms"]
        snapped.append(beat)
        indexes = _keywords(cue)
        if beat["role"] != "outro" and indexes:
            text = cue["text"].strip()
            if len(text) > 32:
                text = text.split()[indexes[0]]
            if text.casefold() not in titles and text.isprintable():
                titles.add(text.casefold())
                candidates.append((beat, text))
    for beat, text in _distributed(candidates, capacity):
        beat["title"] = text
    if capacity > len(candidates):
        warnings.append("Pochi titoli distinti nei sottotitoli. Verifica la mappa narrativa.")
    return snapped


def _emphasis(view, beats, cues, style, edits, warnings):
    # A trimmed or repeated cue may use a different token space at the source.
    from collections import Counter
    source = {c["id"]: c for entry in view.source_captions for c in entry["cues"]}
    frequency = Counter(c["id"] for c in cues)
    target = round(sum(len(c["text"].split()) for c in cues)*style["emphasis_pct"]/100)
    remaining = target - sum(len(c.get("emphasis", [])) for c in cues)
    if remaining <= 0:
        return
    candidates = [(c, _keywords(c)) for c in cues if frequency[c["id"]] == 1
                  and not source[c["id"]].get("emphasis")
                  and source[c["id"]]["text"].split() == c["text"].split()]
    candidates = [pair for pair in candidates if pair[1]]
    by_time = {b["at_ms"]: b for b in beats}
    free = min(24-len(edits), 24-len(beats))
    selected = _distributed(candidates, min(remaining, max(0, free)))
    for i, (cue, indexes) in enumerate(selected):
        count = min(2, (remaining+len(selected)-i-1)//(len(selected)-i))
        payload = dict(caption_id=cue["id"], word_indexes=sorted(indexes[:count]))
        remaining -= len(payload["word_indexes"])
        at = cue["start_ms"]
        if at not in by_time:
            by_time[at] = dict(at_ms=at, role="explain", zoom=False, sound="none")
            beats.append(by_time[at])
        by_time[at].update(payload)
        edits.append({"type": "caption.emphasis.set", "payload": payload})
    beats.sort(key=lambda b: b["at_ms"])
    if remaining:
        warnings.append("Enfasi parziale per disponibilità delle parole o limite di 24 modifiche.")


def _plan(tape, clips, duration, style, data):
    view = tape.view
    beats = _beats(data, duration, style)
    sounds = data.get("sounds", {})
    if not isinstance(sounds, dict) or set(sounds)-set(SOUNDS):
        raise ValueError("Catalogo suoni non valido.")
    edits, warnings = [], []
    graphics, effects, audio = list(view.graphic_overlays), list(view.video_fx), list(view.audio_clips)
    cues = multi_output_captions(tape) if not data.get("beats") else []
    if cues:
        beats = _speech_map(beats, cues, style, duration, graphics, warnings)
    profile = view.style_profile
    if profile is None:
        profile = dict(profile_id=style["brand"], version=1, outro={"template": style["outro"]},
                       overrides={"caption.font_size": 60, "palette.primary": "#F6F4ED"})
        edits.append({"type": "style.profile.apply", "payload": profile})
    outro = profile.get("outro", {}).get("template")
    for idx, beat in enumerate(beats):
        at = beat["at_ms"]
        clip = next(c for c in clips if c["output_start_ms"] <= at < c["output_end_ms"])
        limit = next((b["at_ms"] for b in beats[idx+1:] if b.get("title") or b["zoom"]
                      or b["sound"] != "none"), duration)
        edits.extend(_visuals(beat, clip, limit, style, graphics, effects, warnings))
        if "caption_id" in beat:
            edits.append({"type": "caption.emphasis.set",
                          "payload": {k: beat[k] for k in ("caption_id", "word_indexes")}})
        sound = beat["sound"]
        if sound == "none":
            continue
        if sound not in sounds:
            warnings.append(f"{sound} a {at} ms senza asset selezionato.")
            continue
        item = _audio(beat, sounds[sound], duration, style, outro)
        if any((item.get("outro_music") and old.get("outro_music"))
               or (item["bus"] == old.get("bus") and item["start_ms"] == old["start_ms"])
               for old in audio):
            warnings.append(f"{sound} a {at} ms già occupato.")
            continue
        audio.append(item)
        edits.append({"type": "audio.add", "payload": {"clip": item}})
    if cues and style["emphasis_pct"]:
        _emphasis(view, beats, cues, style, edits, warnings)
    if len(edits) > 24:
        raise ValueError("Il piano supera 24 modifiche. Riduci i momenti richiesti.")
    if style["titles_per_minute"] and not graphics:
        warnings.append("Indica i titoli nei momenti narrativi per le grafiche superiori.")
    if style["emphasis_pct"] and not any("caption_id" in b for b in beats):
        warnings.append("Controlla le parole chiave su tutto il parlato.")
    # Exercise the canonical reducer without changing the source or returning resolved tokens.
    trial = list(tape.commands)
    for i, edit in enumerate(edits):
        event = dict(edit, id=_identifier("production", len(tape.commands), i))
        if event["type"] == "style.profile.apply":
            event["payload"] = request_payload(event["payload"])
        trial.append(event)
    ProjectTape(MULTI_SOURCE_MEDIA, trial)
    return dict(commands=edits, beats=beats, warnings=warnings)


def _feedback(data):
    views = data.get("views")
    fields = ("completions", "saves", "shares")
    if (set(data)-{"views", *fields} or not _integer(views, 1, 10**12)
            or "completions" not in data or any(not _integer(data.get(k, 0), 0, views) for k in fields)):
        raise ValueError("Servono visualizzazioni positive e conteggi tra zero e visualizzazioni.")
    rates = {k: round(100*data[k]/views, 2) for k in fields if k in data}
    suggestion = ("Campione piccolo, raccogli più visualizzazioni prima di cambiare il formato."
                  if views < 100 else "Prova un’apertura più breve a parità di contenuto."
                  if rates["completions"] < 50 else
                  "Mantieni l’apertura e prova un esempio pratico nella chiusura.")
    return {"rates_pct": rates, "suggestions": [suggestion], "auto_applied": False}


def run(action, data, commands):
    if not isinstance(data, dict):
        raise ValueError("Dati di produzione non validi.")
    if action == "feedback":
        return _feedback(data)
    style = validate_style(data.get("style", "insight"))
    tape = ProjectTape(MULTI_SOURCE_MEDIA, commands)
    clips = multi_output_clips(tape)
    if not clips:
        raise ValueError("Seleziona un montaggio con almeno una clip.")
    duration = clips[-1]["output_end_ms"]
    if action == "plan":
        return _plan(tape, clips, duration, style, data)
    observed = _observe(tape, duration)
    if action == "capture":
        return _capture(tape.view, style, observed)
    if action == "quality":
        checks = {key: observed[key] == style[key] for key in ("brand", "outro")}
        for key in ("titles", "zooms"):
            target = round(duration*style[key+"_per_minute"]/60000)
            checks[key] = abs(target-observed[key]) <= max(1, target//3) and (
                target == 0 or observed[key] > 0)
        checks.update(opening_riser=observed["opening_riser"],
                      outro_music=observed["human_intelligence"],
                      emphasis=(abs(observed["emphasis_pct"]-style["emphasis_pct"]) <= 5
                                if observed["captions"] else None),
                      distribution=observed["highlighted_thirds"] == 3 if observed["captions"] else None)
        return {"checks": checks, "observed": observed, "listening": "unknown",
                "publication_ready_claimed": False}
    raise ValueError("Azione di produzione sconosciuta.")
