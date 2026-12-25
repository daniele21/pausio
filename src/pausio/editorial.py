"""Private, revision-bound editorial notebook. Never executes an edit."""
import json
import time
from .media_library import LibraryError
from .montage_compare import chain

GUIDE = {
    "brief": "Indica pubblico, tesi, prova, risultato atteso, formato, vincoli e durata indicativa.",
    "analysis": "Per ogni take annota contenuto, voce, audio, immagine e campioni osservati. Distingui le incognite.",
    "direction": "Confronta aperture, tesi ed evidenze disponibili. Presenta alternative e chiedi la scelta narrativa.",
    "paper": "Ordina intervalli sorgente, motivazioni ed esclusioni. Verifica riferimenti e raccordi prima del montaggio.",
    "natural": "Mantieni respiro e tono. Salva la selezione più fedele al girato.",
    "balanced": "Elimina doppioni e false partenze. Confronta con Natural sugli stessi passaggi.",
    "tight": "Prova la versione breve. Verifica ogni bordo con parole, VAD e ascolto. Scarta tagli incerti.",
    "review": "Confronta bozze e ascolta i raccordi. Registra la scelta dell’autore prima di bloccare il montaggio.",
    "design": "Confronta brevi render con e senza grafica sul girato. Registra la scelta dello stile.",
    "quality": "Controlla il render corrente, fonti, audio, sottotitoli e segnalazioni. Annota i dubbi irrisolti.",
    "delivery": "Riepiloga esiti e limiti. Solo l’autore conferma ed esporta da Studio.",
}


def check(condition):
    if not condition:
        raise LibraryError("Scheda editoriale non valida. Controlla fase, testo e intervalli sorgente.")


def prose(value, limit):
    check(isinstance(value, str) and 0 < len(value.strip()) <= limit and
          all(c in "\n\t" or ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF for c in value))
    return value.strip()


def validate(step, note, clips, durations):
    check(isinstance(step, str) and step in GUIDE)
    note = prose(note, 2000)
    check(isinstance(clips, list) and len(clips) <= 24)
    if step in ("paper", "natural", "balanced", "tight"):
        check(clips)
    for row in clips:
        check(isinstance(row, dict) and set(row) == {"asset_id","start_ms","end_ms","reason"})
        asset, start, end = row["asset_id"], row["start_ms"], row["end_ms"]
        check(isinstance(asset, str) and asset in durations and type(start) is type(end) is int
              and 0 <= start <= end - 100 and end <= durations[asset])
        prose(row["reason"], 240)
    return note


def handle(studio, args, access=None, *, save=False):
    key = "scope" if access else "session"
    keys = [key, "variant"]
    if save:
        keys += ["revision", "version", "step", "note", "clips"]
    studio._keys(args, keys)
    variant = args["variant"]
    session = access.session if access else args["session"]
    with studio.lock, studio.library() as lib, lib._write():
        if access:
            if not (access.full_director and access.text and access.summary().get("active")
                    and args[key] == access.scope):
                raise LibraryError("Serve AI Director completo per il piano condiviso.")
            tape = access.montage.bound(access, studio, lib, args)
        else:
            tape = studio._tape(lib, session, variant)
        durations = {t["asset_id"]:t["metadata"]["duration_ms"] for t in lib.list_media(session)}
        if access and set(durations) != set(access.assets):
            raise LibraryError("Il piano richiede tutti i take della sessione.")
        db = lib.db
        db.execute("""CREATE TABLE IF NOT EXISTS editorial_v1 (
            session TEXT, variant TEXT, version INTEGER, entry TEXT NOT NULL,
            PRIMARY KEY(session,variant,version),
            FOREIGN KEY(session,variant) REFERENCES assemblies(session_id,variant) ON DELETE CASCADE)""")
        pair = (session, variant)
        rows = db.execute("SELECT version,entry FROM editorial_v1 WHERE session=? AND variant=? ORDER BY version DESC",
                          pair).fetchall()
        version = rows[0][0] if rows else 0
        digest = chain(tape)[tape.history_cursor]
        if save:
            if any(type(args[k]) is not int or args[k] != expected for k, expected in
                   (("version",version),("revision",tape.revision))):
                raise LibraryError("Versione superata. Rileggi piano e montaggio.")
            if access:
                access.limit(access.montage.experiment_writes, 12)
            note = validate(args["step"],args["note"],args["clips"],durations)
            version += 1
            entry = dict(version=version, step=args["step"], note=note, clips=args["clips"],
                         revision=tape.revision, history_index=tape.history_cursor, digest=digest,
                         actor="mcp" if access else "studio", created_at=int(time.time()))
            raw = json.dumps(entry, ensure_ascii=False)
            check(len(raw.encode()) <= 16384)
            db.execute("INSERT INTO editorial_v1 VALUES(?,?,?,?)", (*pair,version,raw))
            db.execute("DELETE FROM editorial_v1 WHERE session=? AND variant=? AND version<=?", (*pair,version-100))
            rows = [(version,raw), *rows[:99]]
        latest, recent = {}, []
        for _, raw in rows:
            item = json.loads(raw)
            item["stale"] = item["digest"] != digest or item["revision"] != tape.revision
            latest.setdefault(item["step"], item)
            if len(recent) < 10:
                recent.append({k:item[k] for k in ("version","step","actor","revision","created_at")})
        from .editorial_trials import ready
        return dict(trials=ready(latest, tape), schema_version=1, revision=tape.revision, version=version, variant=variant,
                    latest=latest, recent=recent, guide=GUIDE, timeline_changed=False,
                    resume=recent[0]["step"] if recent else "brief")
