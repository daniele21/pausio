"""Generate three pacing trials without changing the saved timeline."""
import hashlib
import json
import tempfile
import time
from pathlib import Path

from . import speech_integrity
from .editorial import validate
from .media import probe, render
from .media_library import LibraryError
from .montage_compare import chain

PROFILES = {"natural": None, "balanced": 240, "tight": 140}


def split(rows, evidence, padding):
    """Only remove quiet interiors between consecutive verified words."""
    if padding is None:
        return rows
    out = []
    budget = 24 - len(rows)
    for row in rows:
        ev = evidence[row["asset_id"]]
        a, b = row["start_ms"], row["end_ms"]
        words, phrases = ev["words"], ev["phrases"]
        for left, right in zip(words, words[1:]):
            if not budget:
                break
            begin, end = left[1] + padding, right[0] - padding
            if left[0] < row["start_ms"] or right[1] > b:
                continue
            if begin < a + 300 or end > b - 300 or end - begin < 160:
                continue
            if any(x < end and y > begin and not verified for x, y, _, verified in phrases):
                continue
            if not any(x <= begin and y >= end for x, y in ev["quiet"] or ()):
                continue
            out.append(dict(row, start_ms=a, end_ms=begin))
            a = end
            budget -= 1
        out.append(dict(row, start_ms=a))
    return out


def current(lib, session, variant, tape):
    if not lib.db.execute("SELECT 1 FROM sqlite_master WHERE name='editorial_v1'").fetchone():
        return {}
    rows = lib.db.execute("SELECT entry FROM editorial_v1 WHERE session=? AND variant=? ORDER BY version DESC",
                          (session, variant))
    latest = {}
    for raw, in rows:
        item = json.loads(raw)
        latest.setdefault(item["step"], item)
    return latest


def ready(latest, tape):
    paper = latest.get("paper")
    if not paper or paper["revision"] != tape.revision or paper["digest"] != chain(tape)[tape.history_cursor]:
        return {}
    if any(latest.get(k, {}).get("version", 0) > paper["version"] for k in ("brief","direction")):
        return {}
    items = {k: latest.get(k, {}) for k in PROFILES}
    if not all(i.get("trial", {}).get("paper_version") == paper["version"] for i in items.values()):
        return {}
    return {k:i["trial"] for k,i in items.items()}


def media(studio, lib, session, variant, tape, name, token=None):
    item = ready(current(lib, session, variant, tape), tape).get(name)
    if not item or (token is not None and token != item["sha256"]):
        raise LibraryError("Confronto superato. Rigenera le prove.")
    directory = studio._artifact(lib, session, variant, tape, "review").parent
    path = directory / ("trial-" + item["sha256"] + ".mp4")
    if path.is_symlink() or not path.is_file():
        raise LibraryError("Prova non disponibile.")
    return studio._verify_cached(lib, path, item["bytes"], item["sha256"]), item["duration_ms"]


def baseline(studio, lib, body):
    studio._keys(body, ("session","variant","revision","version","kind"))
    session, variant = body["session"], body["variant"]
    tape = studio._tape(lib, session, variant)
    latest = current(lib, session, variant, tape)
    paper = latest.get("paper")
    if (not paper or type(body["version"]) is not int or type(body["revision"]) is not int
            or max(i["version"] for i in latest.values()) != body["version"]
            or tape.revision != body["revision"] or paper["revision"] != tape.revision
            or paper["digest"] != chain(tape)[tape.history_cursor]
            or any(latest.get(k, {}).get("version", 0) > paper["version"] for k in ("brief","direction"))):
        raise LibraryError("Salva lo storyboard aggiornato e rileggi il piano.")
    if sum(c["end_ms"]-c["start_ms"] for c in paper["clips"]) > 180000:
        raise LibraryError("Confronto limitato a tre minuti.")
    return tape, paper


def run(studio, lib, body):
    session, variant = body["session"], body["variant"]
    tape, paper = baseline(studio, lib, body)
    rows = paper["clips"]
    durations = {t["asset_id"]:t["metadata"]["duration_ms"] for t in lib.list_media(session)}
    validate("paper", paper["note"], rows, durations)
    evidence = speech_integrity.load_evidence(lib, session, [c["asset_id"] for c in rows], text=True)
    for sha, ev in evidence.items():
        words, phrases, _, _ = speech_integrity._lanes(tape, sha, durations[sha], ev)
        ev.update(words=speech_integrity._union([(a,b) for a,b,_ in words]), phrases=phrases)
    folder = studio._artifact(lib, session, variant, tape, "review").parent
    lib._space(256*1024**2)
    entries, cache = [], {}
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for index, (name, padding) in enumerate(PROFILES.items(), 1):
            clips = split(rows, evidence, padding)
            key = tuple((c["asset_id"],c["start_ms"],c["end_ms"]) for c in clips)
            if key not in cache:
                payload = {"clips":[dict(asset_id=s,start_ms=a,end_ms=b) for s,a,b in key]}
                trial = studio.edit_tape(lib, session, tape, "clip.replace", payload)
                paths = studio._check_sources(lib, session, trial, verify=True)
                segments, inputs, opts = studio._render_inputs(trial, paths)
                staged = Path(tmp) / (name + ".mp4")
                render(inputs[0][0], staged, segments, size=(360,640), **opts)
                info = probe(staged)
                size = staged.stat().st_size
                if (size > 64*1024**2 or (info.width,info.height) != (360,640)
                        or abs(info.duration_ms-sum(b-a for _,a,b in key)) > max(150,len(key)*50)
                        or info.has_audio != (any(a for _,a in inputs) or bool(trial.view.audio_clips))):
                    raise LibraryError("Verifica render fallita.")
                digest = hashlib.sha256(staged.read_bytes()).hexdigest()
                checks = speech_integrity.analyze(trial, evidence=evidence, text=True)
                cache[key] = (staged, dict(sha256=digest, bytes=size, duration_ms=info.duration_ms,
                    paper_version=paper["version"], source_profile=name, speech_edges=checks["counts"],
                    joins=len(clips)-1, has_audio=info.has_audio))
            _, metrics = cache[key]
            metrics = dict(metrics, saved_ms=entries[0]["trial"]["duration_ms"]-metrics["duration_ms"] if entries else 0)
            item = dict(paper, version=body["version"]+index, step=name, clips=clips, trial=metrics,
                        created_at=int(time.time()), actor="director" if studio.job_scope else "studio",
                        note="Ritmo automatico. Controlla i raccordi prima della scelta.")
            entries.append(item)
            studio.job = {**studio.job, "done":index}
        for staged, metrics in cache.values():
            staged.replace(folder / ("trial-"+metrics["sha256"]+".mp4"))
        lib.db.executemany("INSERT INTO editorial_v1 VALUES(?,?,?,?)",
            [(session,variant,i["version"],json.dumps(i)) for i in entries])
        lib.db.execute("DELETE FROM editorial_v1 WHERE session=? AND variant=? AND version<=?",
                       (session,variant,body["version"]-97))
    keep = {"trial-"+i["trial"]["sha256"]+".mp4" for i in entries}
    for path in folder.glob("trial-*.mp4"):
        if path.name not in keep and path.is_file() and not path.is_symlink():
            path.unlink(missing_ok=True)
