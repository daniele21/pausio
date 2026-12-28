"""Variant-local sound direction. These preferences never edit an approved tape."""

from __future__ import annotations

import base64
import json
import os

from . import editorial_workflow_store as store
from . import smart_mix
from . import sound_library as sounds
from .media_library import LibraryError

BRAND = "moltisanti_signature"
QUALITY_RANGES = {
    "silence_ms": (1000, 250, 5000),
    "silence_db": (-50, -80, -25),
    "peak_tenths": (-10, -60, 0),
    "sync_tolerance_ms": (50, 0, 500),
}
QUALITY_DEFAULTS = {k: v[0] for k, v in QUALITY_RANGES.items()}
PROFILES = ("auto", "creator", "dynamic", "documentary")
LEVELS = ("off", "minimal", "balanced", "expressive")
FIELDS = {
    "music": ("Musica", "01", -20),
    "hook": ("Dopo l’hook", "H1", -10),
    "riser": ("Salita", "R12-D", -15),
    "complete": ("Risposta AI", "C2", -12),
    "outro_a": ("Firma A", "A1", -10),
    "outro_b": ("Firma B", "B1", -10),
}
for index in range(1, 17):
    code = f"U{index:02}-M"
    FIELDS[code[:3]] = (sounds.lookup(code)["name"], code, -14)


def options(slot):
    prefix = {
        "music": "0",
        "hook": "H",
        "riser": "R",
        "complete": "C",
        "outro_a": "A",
        "outro_b": "B",
    }.get(slot, slot)
    return ["auto", "off"] + [k for k in sounds.CATALOG if k.startswith(prefix)]


def director_defaults():
    from .sound_director import DEFAULT

    return {**DEFAULT, "markers": []}


def defaults():
    return {
        "profile": "auto",
        "quality": dict(QUALITY_DEFAULTS),
        "smart_mix": {**smart_mix.DEFAULT, "mode": "inherit"},
        "director": director_defaults(),
        "intensity": "balanced",
        "slots": {
            key: {"sound": "auto", "gain_db": gain, "offset_ms": 0}
            for key, (_, _, gain) in FIELDS.items()
        },
    }


def validate(value):
    def names(obj, keys):
        if not isinstance(obj, dict) or set(obj) != set(keys):
            raise LibraryError("Campi del profilo sonoro non validi.")

    from .sound_director import validate as validate_director

    if isinstance(value, dict) and "quality" in value:
        quality = value["quality"]
        names(quality, QUALITY_RANGES)
        for key, (_, low, high) in QUALITY_RANGES.items():
            if type(quality[key]) is not int or not low <= quality[key] <= high:
                raise LibraryError(f"Soglia di controllo non valida per {key}.")
        value = {k: v for k, v in value.items() if k != "quality"}
    if isinstance(value, dict) and "smart_mix" in value:
        try:
            smart_mix.validate(value["smart_mix"], profile=True)
        except ValueError as exc:
            raise LibraryError(str(exc)) from exc
        value = {k: v for k, v in value.items() if k != "smart_mix"}
    if isinstance(value, dict) and "director" in value:
        names(value, ("profile", "intensity", "slots", "director"))
        validate_director(value["director"])
    else:
        names(value, ("profile", "intensity", "slots"))
    if value["profile"] not in PROFILES or value["intensity"] not in LEVELS:
        raise LibraryError("Profilo o intensità non validi.")
    names(value["slots"], FIELDS)
    for k, v in value["slots"].items():
        names(v, ("sound", "gain_db", "offset_ms"))
        if (
            v["sound"] not in options(k)
            or type(v["gain_db"]) is not int
            or not -36 <= v["gain_db"] <= 12
            or type(v["offset_ms"]) is not int
            or abs(v["offset_ms"]) > 5000
        ):
            raise LibraryError(f"Parametri non validi per {k}.")


def resolve(settings, outro):
    active = {}
    for key, v in settings["slots"].items():
        if key.startswith("outro_") and key != "outro_" + outro.lower():
            continue
        if settings["intensity"] == "off" or v["sound"] == "off":
            continue
        sound = v["sound"]
        if sound == "auto":
            sound = FIELDS[key][1]
            if key == "music":
                sound = {"creator": "05", "documentary": "02"}.get(settings["profile"], sound)
            if key.startswith("U") and settings["intensity"] == "expressive":
                sound = key + "-E"
            if settings["intensity"] == "minimal" and (key.startswith("U") or key == "riser"):
                continue
        active[key] = sound
    if active.get("riser", "").endswith("-I"):
        active.pop("hook", None)
    return active


def read(db, session, variant, outro):
    row = db.execute(
        "SELECT version,settings FROM sound_profile_v1 WHERE session=? AND variant=?",
        (session, variant),
    ).fetchone()
    settings = json.loads(row[1]) if row else defaults()
    validate(settings)
    settings.setdefault("director", director_defaults())
    settings.setdefault("quality", dict(QUALITY_DEFAULTS))
    settings.setdefault("smart_mix", {**smart_mix.DEFAULT, "mode": "inherit"})
    return {
        "profile_id": BRAND,
        "version": row[0] if row else 0,
        "settings": settings,
        "resolved": resolve(settings, outro),
        "outro": outro,
    }


def save(lib, session, variant, args):
    value = args["settings"]
    validate(value)
    with lib._write():
        previous = read(lib.db, session, variant, "A")
        if type(args["version"]) is not int or previous["version"] != args["version"]:
            raise LibraryError("Versione audio superata. Ricarica prima di salvare.")
        value = {**previous["settings"], **value}
        lib.db.execute(
            "INSERT OR REPLACE INTO sound_profile_v1 VALUES (?,?,?,?)",
            (session, variant, args["version"] + 1, json.dumps(value)),
        )


def sample(access, tape, lib, item, start):
    from .audio_observation import ObservationError, brand_excerpt
    from .mcp_audio_observation import _levels

    if not access.montage.share_state(tape, access)["audio"] or not access.director_capacity(
        "audio"
    ):
        raise LibraryError("Condivisione audio non disponibile.")
    access.limit(access.montage.audio_reads, 4)
    if type(start) is not int or not 0 <= start < item["duration_ms"]:
        raise LibraryError("Posizione di ascolto non valida.")
    data = sounds.cached(lib, item)
    access.director_record("audio")
    try:
        raw = brand_excerpt(data, start)
    except ObservationError as exc:
        raise LibraryError("Anteprima sonora non disponibile.") from exc
    if not access.summary().get("active"):
        raise LibraryError("Consenso scaduto.")
    return dict(
        sound_id=item["id"],
        start_ms=start,
        data_base64=base64.b64encode(raw).decode(),
        **_levels(raw),
    )


OPERATIONS = {
    "check_sound_quality": ("revision", "version"),
    "plan_sound_direction": ("revision", "version"),
    "get_sound_library": (),
    "sync_sound_library": ("revision",),
    "save_sound_profile": ("revision", "version", "settings"),
    "audition_brand_sound": ("sound_id", "start_ms"),
}


def handle(studio, op, args, access=None):
    from .editorial_workflow_service import _check_revision, _resolve_context

    if op == "check_sound_quality":
        from .sound_quality_service import QualityRequest

        # Session tools dispatch under the Studio lock. Defer the scan until
        # the HTTP handler exits that section and revalidate the grant twice.
        request = QualityRequest(args)
        return request if access is not None else request.run(studio)

    # The local Brand Kit can be browsed before creating the first project.
    # MCP always enters the scoped branch, including read-only requests.
    if access is None and isinstance(args, dict) and "session" not in args:
        if op in ("save_sound_profile", "plan_sound_direction"):
            raise LibraryError("Seleziona un montaggio.")
        studio._keys(args, OPERATIONS[op])
        with studio.lock, studio.library() as lib:
            if op == "audition_brand_sound":
                return _listen(lib, args)
            if op == "sync_sound_library":
                if studio.closed or args["revision"] != 0:
                    raise LibraryError("Versione non valida.")
                studio.sound_sync.start(studio, None)
            return _response(studio, lib, 0, {"version": 0, "settings": defaults(), "resolved": {}})

    key = "scope" if access is not None else "session"
    studio._keys(args, (key, "variant", *OPERATIONS[op]))
    with studio.lock, studio.library() as lib:
        session, variant, tape, *_ = _resolve_context(studio, lib, args, access, key=key)
        if "revision" in args:
            _check_revision(tape, args["revision"])
            if studio.closed or studio.job["status"] == "running":
                raise LibraryError("Studio chiuso o elaborazione in corso.")
            if access is not None and op != "plan_sound_direction":
                access.limit(access.montage.experiment_writes, 12)
        store.ensure_tables(lib.db)
        if op == "sync_sound_library":
            studio.sound_sync.start(studio, access.scope if access is not None else None)
        elif op == "save_sound_profile":

            def same_video(item):
                return (
                    item
                    and item["session"] == session
                    and item["variant"] == variant
                    and item["phase"] == "video"
                )

            if same_video(studio.preview_active) or any(map(same_video, studio.preview_queue)):
                raise LibraryError("Attendi le anteprime Video prima di cambiare regia.")
            save(lib, session, variant, args)
            for token, item in list(studio.preview_recent.items()):
                if same_video(item):
                    del studio.preview_recent[token]
        elif op == "audition_brand_sound":
            item = sounds.lookup(args["sound_id"])
            if access is None:
                return _listen(lib, args)
            return sample(access, tape, lib, item, args["start_ms"])
        row = lib.db.execute(
            "SELECT template FROM editorial_outro_v1 WHERE session=? AND variant=? AND profile_id=?",
            (session, variant, BRAND),
        ).fetchone()
        profile = read(lib.db, session, variant, row[0] if row else "A")
        if op == "plan_sound_direction":
            from .sound_director import for_variant

            if type(args["version"]) is not int or profile["version"] != args["version"]:
                raise LibraryError("Preferenze cambiate. Ricarica la regia.")
            brand = lib.db.execute(
                "SELECT profile_id FROM editorial_brand_v2 WHERE session=? AND variant=?",
                (session, variant),
            ).fetchone()
            return for_variant(lib, tape, profile, brand[0] if brand else BRAND, compare=True)
        return _response(studio, lib, tape.revision, profile)


def _listen(lib, args):
    if type(args["start_ms"]) is not int or args["start_ms"] != 0:
        raise LibraryError("Usa il cursore del lettore locale.")
    return sounds.cached(lib, sounds.lookup(args["sound_id"]))


def _response(studio, lib, revision, profile):
    return dict(
        **profile,
        revision=revision,
        drive_configured=bool(os.getenv(sounds.DRIVE_ENV)),
        sync=studio.sound_sync.state,
        catalog=sounds.inventory(lib),
        profiles=PROFILES,
        intensities=LEVELS,
        fields={k: {"label": v[0], "choices": options(k)} for k, v in FIELDS.items()},
    )
