"""One revision-bound production service for local Studio and scoped Director."""
import hashlib
import json
import re

from . import montage_readiness, production
from .media_library import LibraryError

LAYERS = {"clips", "voice", "mix", "music", "effects", "captions", "graphics", "zoom", "outro"}
FIELDS = {"get": (), "capture": (), "plan": ("style", "beats", "sounds"),
          "quality": ("style",), "feedback": ("views", "completions", "saves", "shares", "style", "record"),
          "save": ("id", "style", "version"), "apply": ("commands", "allowed_layers")}


def _layers(v):
    profile = dict(v.style_profile or {})
    outro = profile.pop("outro", None)
    return {
        "clips": [dict((k, x) for k, x in c.items() if k != "gain_db") for c in v.clips],
        "voice": ([(c["clip_id"], c["gain_db"]) for c in v.clips if "gain_db" in c],
                  [c for c in v.audio_clips if c.get("bus") == "voiceover"]),
        "mix": (v.audio_mix, v.multi_audio),
        "captions": (v.captions, v.caption_config, v.caption_style, v.source_captions),
        "graphics": (profile, v.graphic_overlays, v.image_overlays, v.video_overlays,
                     v.scene_templates),
        "zoom": (v.video_fx, v.video_transitions),
        "outro": outro,
        "music": [c for c in v.audio_clips if c.get("bus") == "music" or c.get("outro_music")],
        "effects": [c for c in v.audio_clips if c.get("bus") not in ("music", "voiceover") and not c.get("outro_music")],
    }


def guard(base, candidate, allowed):
    before, after = _layers(base.view), _layers(candidate.view)
    changed = {key for key in before if before[key] != after[key]}
    denied = changed.difference(allowed)
    if denied or candidate.view.approved or base.view.approved:
        raise LibraryError("Modifica bloccata. Livelli protetti o montaggio confermato: "
                           + ", ".join(sorted(denied)))
    return sorted(changed)


def _styles(db, data=None):
    if data is not None:
        key, expected = data.get("id"), data.get("version")
        if (not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", key)
                or type(expected) is not int or expected < 0 or key in production.builtins()):
            raise LibraryError("Scegli un ID personalizzato e una versione valida.")
        style = production.validate_style(data.get("style"))
        db.execute("""CREATE TABLE IF NOT EXISTS production_styles (
            id TEXT NOT NULL, version INTEGER NOT NULL, style TEXT NOT NULL,
            PRIMARY KEY(id, version))""")
        current = db.execute("SELECT max(version) FROM production_styles WHERE id=?", (key,)).fetchone()[0]
        if (current or 0) != expected:
            raise LibraryError("Stile aggiornato, rileggi le versioni.")
        if not current and db.execute("SELECT count(DISTINCT id) FROM production_styles").fetchone()[0] >= 64:
            raise LibraryError("Limite di 64 stili locali raggiunto.")
        db.execute("INSERT INTO production_styles VALUES(?,?,?)",
                   (key, expected + 1, json.dumps(style, allow_nan=False)))
        return {"id": key, "version": expected + 1, "style": style}
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='production_styles'").fetchone():
        return {"styles": []}
    rows = db.execute("""SELECT id,version,style FROM production_styles
        WHERE (id,version) IN (SELECT id,max(version) FROM production_styles GROUP BY id)
        ORDER BY id""")
    return {"styles": [dict(id=k, version=v, style=json.loads(s)) for k, v, s in rows]}


def _feedback(lib, session, variant, revision, data):
    """Compare only identical recipes. One aggregate per draft revision."""
    record = data.get("record", False)
    if type(record) is not bool:
        raise LibraryError("Specifica se registrare i dati.")
    style = production.validate_style(data.get("style", "insight"))
    key = hashlib.sha256(json.dumps(style, sort_keys=True).encode()).hexdigest()
    counts = {k: v for k, v in data.items() if k not in ("record", "style")}
    result = production.run("feedback", counts, [])
    prior = []
    db = lib.db
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='production_results'").fetchone():
        prior = [json.loads(row[0]) for row in db.execute(
            """SELECT counts FROM production_results WHERE recipe=?
               AND NOT (session_id=? AND variant=? AND revision=?)
               ORDER BY rowid DESC LIMIT 50""", (key, session, variant, revision))]
    baseline = {}
    for field in result["rates_pct"]:
        rows = [r for r in prior if field in r]
        if rows:
            baseline[field] = round(100 * sum(r[field] for r in rows) / sum(r["views"] for r in rows), 2)
    if record:
        with lib._write():
            db.execute("""CREATE TABLE IF NOT EXISTS production_results (
                session_id TEXT NOT NULL, variant TEXT NOT NULL, revision INTEGER NOT NULL,
                recipe TEXT NOT NULL, counts TEXT NOT NULL,
                PRIMARY KEY(session_id,variant,revision),
                FOREIGN KEY(session_id,variant) REFERENCES assemblies(session_id,variant)
                ON DELETE CASCADE)""")
            db.execute("INSERT OR REPLACE INTO production_results VALUES (?,?,?,?,?)",
                       (session, variant, revision, key, json.dumps(counts)))
    return dict(result, baseline=baseline, samples=len(prior), recorded=record)


def _execute(studio, session, body, access=None):
    action, data = body["action"], body["data"]
    if (not isinstance(action, str) or action not in FIELDS or not isinstance(data, dict)
            or set(data).difference(FIELDS[action]) or type(body["revision"]) is not int):
        raise LibraryError("Parametri produzione non validi.")
    variant = body["variant"]
    if access:
        access.limit(access.montage.readiness_reads, 12)
    with studio.library() as lib:
        tape = (access.montage.bound(access, studio, lib, body) if access
                else studio._tape(lib, session, variant))
        if tape.revision != body["revision"]:
            raise LibraryError("Versione non aggiornata. Rileggi il montaggio.")
        if action == "get":
            return dict(_styles(lib.db), presets=production.builtins())
        if action == "save":
            with lib._write():
                return _styles(lib.db, data)
        if action == "feedback":
            return _feedback(lib, session, variant, tape.revision, data)
        if action != "apply":
            if action == "quality":
                report = montage_readiness.collect(studio, lib, session, variant, tape, text=True)
                data = dict(data, readiness=report)
            result = production.run(action, data, list(tape.commands[:tape.history_cursor]))
            if action == "quality":
                result["readiness"] = report
            return dict(result, revision=tape.revision)
        allowed = data.get("allowed_layers")
        if (not isinstance(allowed, list) or not allowed or len(allowed) > len(LAYERS)
                or any(not isinstance(k, str) or k not in LAYERS for k in allowed)
                or len(set(allowed)) != len(allowed)):
            raise LibraryError("Indica i livelli modificabili.")
        commands = data.get("commands")
        if not access:
            from .studio_command_editor import build
            with lib._write():
                candidate = build(studio, lib, session, tape, commands)
                changed = guard(tape, candidate, allowed)
                studio._check_sources(lib, session, candidate)
                studio._save(lib, session, variant, candidate)
                return dict(applied=True, revision=candidate.revision, changed_layers=changed)
    return access.montage.handle(access, studio, "pausio_apply_montage_edits",
                                 dict(scope=access.scope, variant=variant, revision=tape.revision,
                                      commands=commands), production_layers=allowed)


def _dispatch(studio, session, body, access=None):
    try:
        with studio.lock:
            if body["action"] in ("save", "apply"):
                with studio.mutation():
                    return _execute(studio, session, body, access)
            return _execute(studio, session, body, access)
    except LibraryError:
        raise
    except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
        raise LibraryError(str(exc) if isinstance(exc, ValueError) else "Dati produzione non validi.") from exc


def for_studio(studio, body):
    studio._keys(body, ("session", "variant", "revision", "action", "data"))
    return _dispatch(studio, body["session"], body)


def for_mcp(montage, access, studio, args, action):
    return _dispatch(studio, access.session, dict(args, action=action), access)
