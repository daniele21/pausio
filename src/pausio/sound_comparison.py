"""Read-only intensity comparisons. Rebuild the chosen mix from local settings only."""

import hashlib
import json

from . import sound_library, sound_profile
from .media_library import LibraryError

LEVELS = ("minimal", "balanced", "expressive")


def _key(result):
    # Include placement changes, unavailable sounds and mixer settings. A sync can
    # change the plan even when neither the tape nor the profile version changes.
    return hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()


def describe(current, result):
    def events(plan):
        return {(c["start_ms"], c["slot"], c["sound"], c["duration_ms"], c["gain_db"])
                for c in plan["cues"]}

    saved, proposed = events(current), events(result)
    return {
        "added": len(proposed - saved),
        "removed": len(saved - proposed),
        "count": len(proposed),
        "missing": result["missing"],
        "preview_key": None if result["blocked"] else _key(result),
    }


def materialize(tape, profile, available, level, preview_key, *, verify_only=False):
    from .sound_director import plan

    if level not in LEVELS or not isinstance(preview_key, str):
        raise LibraryError("Intensità o confronto non valido.")
    settings = {**profile["settings"], "intensity": level}
    result = plan(tape, {**profile, "settings": settings}, available)
    if result["blocked"] or _key(result) != preview_key:
        raise LibraryError("Il piano è cambiato. Ricalcola il confronto.")
    if verify_only:
        return None
    # append returns a new tape and runs the same sound-only guard as Studio.
    candidate = tape
    for cmd in result["commands"]:
        candidate = candidate.append(cmd["type"], cmd["payload"])
    return candidate


def prepare(lib, tape, body, *, verify_only=False):
    """Call under the Studio lock before rendering and before returning media."""
    if not lib.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sound_profile_v1'"
    ).fetchone():
        raise LibraryError("Calcola il confronto prima di ascoltare.")
    scope = body["session"], body["variant"]
    brand = lib.db.execute(
        "SELECT profile_id FROM editorial_brand_v2 WHERE session=? AND variant=?", scope
    ).fetchone()
    if brand and brand[0] != sound_profile.BRAND:
        raise LibraryError("Seleziona Moltisanti Signature per il confronto.")
    row = lib.db.execute(
        "SELECT template FROM editorial_outro_v1 WHERE session=? AND variant=? AND profile_id=?",
        (*scope, sound_profile.BRAND),
    ).fetchone()
    profile = sound_profile.read(lib.db, *scope, row[0] if row else "A")
    if type(body["version"]) is not int or profile["version"] != body["version"]:
        raise LibraryError("Preferenze cambiate. Ricarica la regia.")
    return materialize(tape, profile, sound_library.shared_catalog(lib),
                       body["intensity"], body["preview_key"], verify_only=verify_only)
