"""Compile variant sound direction into reversible v11 commands on the output clock."""

import json
from hashlib import sha256

from . import smart_mix
from . import sound_library as library
from .media_library import LibraryError
from .project_commands import multi_output_captions, multi_output_clips, output_time
from .sound_profile import BRAND, resolve

DEFAULT = {
    "automatic": False,
    "hook_ms": 0,
    "spacing_ms": 0,
    "max_cues": 10,
    "visuals": True,
    "markers": [],
}
SCENES = {
    "metric_spotlight": "U07",
    "stat_reveal": "U07",
    "permission_mock": "U01",
    "permission_dialog": "U01",
    "code_inspector": "U08",
    "code_highlight": "U08",
    "process_flow": "U09",
    "floating_insight": "U03",
    "takeaway_card": "complete",
}
GRAPHICS = {"headline": "U06", "stat": "U07", "code": "U08", "tip": "U05"}


def validate(config):
    from .sound_profile import FIELDS

    if not isinstance(config, dict) or config.keys() != DEFAULT.keys():
        raise LibraryError("Configurazione regia incompleta.")
    for key in ("automatic", "visuals"):
        if type(config[key]) is not bool:
            raise LibraryError("Opzione regia non valida.")
    for key, lo, hi in (("hook_ms", 0, 3600000), ("spacing_ms", 0, 10000), ("max_cues", 1, 12)):
        if type(config[key]) is not int or not lo <= config[key] <= hi:
            raise LibraryError(f"Valore fuori intervallo per {key}.")
    rows = config["markers"]
    if not isinstance(rows, list) or len(rows) > 12:
        raise LibraryError("Massimo 12 eventi espliciti.")
    for m in rows:
        if (
            not isinstance(m, dict)
            or set(m) != {"slot", "at_ms"}
            or not isinstance(m["slot"], str)
            or m["slot"] not in FIELDS
            or m["slot"] not in ("complete",)
            and not m["slot"].startswith("U")
            or type(m["at_ms"]) is not int
            or not 0 <= m["at_ms"] <= 3600000
        ):
            raise LibraryError("Evento sonoro non valido.")


def _events(view, clips):
    def projected(row):
        clip = clips[row["segment_id"]]
        return output_time(clip, row["start_ms"])

    for row in view.scene_templates:
        yield row["start_ms"], SCENES.get(row["template"], "U05"), row["template"]
    for row in view.graphic_overlays:
        yield projected(row), GRAPHICS[row["kind"]], row["kind"]
    for row in view.video_fx:
        slot = "U15" if row["end_scale_pct"] < row["start_scale_pct"] else "U14"
        yield projected(row), "U13" if row["kind"] == "sweep" else slot, row["kind"]
    for row in view.video_transitions:
        yield clips[row["right_segment_id"]]["output_start_ms"], "U13", row["kind"]
    for row in view.image_overlays:
        yield row["start_ms"], "U05", "Immagine"
    for row in view.video_overlays:
        yield row["start_ms"], "U13", "B-roll"


def _identity(clip):
    # Recompute ownership from all placement fields. A manual edit breaks ownership.
    raw = json.dumps({k: v for k, v in clip.items() if k != "id"}, sort_keys=True)
    return "a1d3" + sha256(raw.encode()).hexdigest()[:28]


def managed_clips(view):
    return {c["id"]: c for c in view.audio_clips if c["id"] == _identity(c)}


def plan(tape, profile, available):
    view = tape.view
    clips = multi_output_clips(tape)
    if not clips or view.approved:
        raise LibraryError("Seleziona una bozza con almeno una clip.")
    end = clips[-1]["output_end_ms"]
    settings = profile["settings"]
    cfg = settings.get("director", DEFAULT)
    outro = (view.style_profile or {}).get("outro", {}).get("template", profile["outro"])
    slots = resolve(settings, outro)
    owned = managed_clips(view)
    manual = [c for c in view.audio_clips if c["id"] not in owned]
    limit = min(cfg["max_cues"], 16 - len(manual))
    spacing = cfg["spacing_ms"] or {"dynamic": 450, "documentary": 1700, "creator": 800}.get(
        settings["profile"], 1000
    )
    hook = cfg["hook_ms"]
    origin = "Hook esplicito"
    if not hook:
        hook = next(
            (
                x["end_ms"]
                for x in multi_output_captions(tape)
                if 1000 <= x["end_ms"] <= 5500 and x["end_ms"] < end
            ),
            0,
        )
        origin = "Fine sottotitolo"
        if not hook:
            hook = next(
                (x["output_end_ms"] for x in clips[:-1] if 900 <= x["output_end_ms"] <= 5500), 0
            )
            origin = "Stacco"
        if not hook:
            hook = min(3000, end // 3)
            origin = "Stima temporale"
    if hook >= end and ("hook" in slots or "riser" in slots):
        raise LibraryError("Fine hook oltre il montaggio.")
    events = [
        (0, "music", "Sottofondo"),
        (hook, "riser", origin),
        (hook, "hook", origin),
        (end, "outro_" + outro.lower(), "Chiusura"),
    ]
    if "music" in slots:
        length = library.lookup(slots["music"])["duration_ms"]
        events.extend(
            (t, "music", "Ripresa sottofondo")
            for t in range(length, end - settings["slots"]["music"]["offset_ms"], length)
        )
    events.extend((m["at_ms"], m["slot"], "Marker") for m in cfg["markers"])
    if cfg["visuals"]:
        events.extend(sorted(_events(view, {c["clip_id"]: c for c in clips})))
    desired = {}
    cues = []
    skipped = []
    missing = set()
    accents = [
        (c["start_ms"], c["start_ms"] + c["duration_ms"])
        for c in manual
        if c.get("bus") not in ("music", "voiceover") and not c.get("muted")
    ]
    for at, slot, reason in events:
        if slot not in slots:
            continue
        sound = slots[slot]
        item = library.lookup(sound)
        prefs = settings["slots"][slot]
        length = item["duration_ms"]
        music = slot == "music"
        rise = slot == "riser"
        lead = item.get("rise_ms", length) if rise else length if slot.startswith("outro") else 0
        start = at - lead + prefs["offset_ms"]
        stop = min(end, start + length)
        error = None
        if start < 0 or stop <= start or (rise and start + lead > end):
            error = "Fuori intervallo"
        elif len(cues) >= limit:
            error = "Limite eventi"
        elif music and any(c.get("bus") == "music" for c in manual):
            error = "Musica manuale"
        elif not music and any(start < b and stop > a for a, b in accents):
            error = "Sovrapposizione"
        elif (slot.startswith("U") or slot == "complete") and any(
            abs(start - a) < spacing for a, b in accents
        ):
            error = "Distanza minima"
        if not error and item["sha256"] not in available:
            missing.add(sound)
            error = "Da sincronizzare"
        if error:
            skipped.append({"slot": slot, "at_ms": at, "reason": error})
            continue
        duration = stop - start
        clip = {
            "asset_sha256": item["sha256"],
            "filename": library.filename(item),
            "start_ms": start,
            "duration_ms": duration,
            "gain_db": prefs["gain_db"],
            "muted": False,
            "bus": "music" if music else "riser" if rise else "sfx",
            "fade_in_ms": min(300, duration // 4) if music else 0,
            "fade_out_ms": min(750 if music else 30 if duration < length else 0, duration // 3),
        }
        clip["id"] = _identity(clip)
        if any(c["id"] == clip["id"] for c in manual):
            skipped.append({"slot": slot, "at_ms": at, "reason": "Modifica manuale"})
            continue
        desired[clip["id"]] = clip
        cues.append(
            {
                "slot": slot,
                "sound": sound,
                "start_ms": start,
                "duration_ms": duration,
                "gain_db": prefs["gain_db"],
                "reason": reason,
            }
        )
        if not music:
            accents.append((start, stop))
    commands = [
        {"type": "audio.remove", "payload": {"clip_id": k}} for k in owned if k not in desired
    ]
    commands.extend(
        {"type": "audio.add", "payload": {"clip": c}} for k, c in desired.items() if k not in owned
    )
    mix = smart_mix.resolve(view.audio_mix, settings)
    if mix != view.audio_mix:
        commands.insert(0, {"type": "audio.mixer.configure", "payload": mix})
    if len(commands) > 24:
        raise LibraryError(
            "Oltre 24 modifiche. Applica prima il mixer oppure riduci il limite eventi."
        )
    if missing and owned:
        commands = []
    return {
        "revision": tape.revision,
        "version": profile["version"],
        "hook_ms": hook,
        "cues": sorted(cues, key=lambda x: x["start_ms"]),
        "skipped": skipped,
        "missing": sorted(missing),
        "commands": commands,
        "manual_count": len(manual),
        "smart_mix": mix.get("smart_mix"),
        "blocked": bool(missing and owned),
    }


def compare_intensities(tape, profile, available):
    """Plan against one immutable draft and one snapshot of locally available assets."""
    from .sound_comparison import LEVELS, describe

    current = plan(tape, profile, available)
    rows = []
    for level in LEVELS:
        selected = level == profile["settings"]["intensity"]
        settings = {**profile["settings"], "intensity": level}
        try:
            result = current if selected else plan(tape, {**profile, "settings": settings}, available)
        except LibraryError:
            # One invalid alternative must not prevent use of the saved settings.
            rows.append({"level": level, "selected": False, "summary": "Piano non disponibile"})
            continue
        cues = [f'{c["start_ms"]} ms · {c["sound"]} ({c["gain_db"]} dB)' for c in result["cues"]]
        summary = " / ".join(cues) or "Nessun evento automatico"
        if result["missing"]:
            summary += " · Da sincronizzare " + ", ".join(result["missing"])
        rows.append({"level": level, "selected": selected, "summary": summary,
                     **describe(current, result)})
    return {**current, "comparison": rows}


def for_variant(lib, tape, profile, brand, *, compare=False):
    if brand != BRAND:
        raise LibraryError("Seleziona Moltisanti Signature per la regia sonora.")
    planner = compare_intensities if compare else plan
    return planner(tape, profile, library.shared_catalog(lib))
