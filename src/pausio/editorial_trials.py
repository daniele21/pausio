"""Render distinct editorial selections or pacing trials without changing the timeline."""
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
MODES = ("auto", "semantic", "rhythm")
VAD = ("energy", "silero", "none")


def options(body):
    mode, vad = body.get("mode", "auto"), body.get("vad", "energy")
    if mode not in MODES or vad not in VAD:
        raise LibraryError("Modalità di confronto non valida.")
    return mode, vad


def selection(latest, paper, tape, mode):
    """Use only alternatives saved against the current storyboard/revision.

    An incomplete set of manual selections must never be silently overwritten.
    Generated semantic cards retain their original selection for repeat trials.
    """
    digest = chain(tape)[tape.history_cursor]
    proposed = {}
    for name in PROFILES:
        item = latest.get(name, {})
        trial = item.get("trial", {})
        if trial and trial.get("mode") != "semantic":
            continue
        if (item.get("version", 0) <= paper["version"] or item.get("revision") != tape.revision
                or item.get("digest") != digest):
            continue
        proposed[name] = (item.get("selection_clips", item["clips"]), item["note"])
    if mode == "rhythm":
        if proposed:
            raise LibraryError("Le selezioni editoriali sono salvate. Salva un nuovo storyboard per confrontare solo il ritmo.")
        return mode, {name: (paper["clips"], paper["note"]) for name in PROFILES}
    if proposed or mode == "semantic":
        if set(proposed) != set(PROFILES):
            raise LibraryError("Salva tutte e tre le selezioni editoriali dopo lo storyboard.")
        return "semantic", proposed
    return "rhythm", {name: (paper["clips"], paper["note"]) for name in PROFILES}


def acoustic_evidence(lib, session, rows, evidence, vad, cache):
    """Keep energy detection as before or run local Silero on selected windows.
    No unprotected or unavailable word evidence becomes an automatic cut.
    """
    if vad != "silero":
        return evidence if vad == "energy" else {sha: dict(ev, quiet=[]) for sha, ev in evidence.items()}
    from .speech_trials import voice_gaps
    out = {sha: dict(ev, quiet=[]) for sha, ev in evidence.items()}
    for row in rows:
        sha, a, b = row["asset_id"], row["start_ms"], row["end_ms"]
        key = sha, a, b
        if key not in cache:
            source = lib._asset(session, sha)
            if not json.loads(source["metadata"])["has_audio"]:
                cache[key] = []
            else:
                gaps = voice_gaps(lib.original(session, sha), a, b, "silero", 50)
                cache[key] = [(a + gap.start_ms, a + gap.end_ms) for gap in gaps]
        out[sha]["quiet"].extend(cache[key])
    return out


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
    studio._keys(body, ("session","variant","revision","version","kind", *(k for k in ("mode","vad") if k in body)))
    mode, vad = options(body)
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
    mode, selections = selection(latest, paper, tape, mode)
    durations = {t["asset_id"]:t["metadata"]["duration_ms"] for t in lib.list_media(session)}
    for rows, note in selections.values():
        validate("paper", note, rows, durations)
        if sum(c["end_ms"]-c["start_ms"] for c in rows) > 180000:
            raise LibraryError("Confronto limitato a tre minuti per prova.")
    return tape, paper, mode, vad, selections


def run(studio, lib, body):
    session, variant = body["session"], body["variant"]
    tape, paper, mode, vad, selections = baseline(studio, lib, body)
    all_rows = [c for rows, _ in selections.values() for c in rows]
    durations = {t["asset_id"]:t["metadata"]["duration_ms"] for t in lib.list_media(session)}
    evidence = speech_integrity.load_evidence(lib, session, [c["asset_id"] for c in all_rows], text=True)
    for sha, ev in evidence.items():
        words, phrases, _, _ = speech_integrity._lanes(tape, sha, durations[sha], ev)
        ev.update(words=speech_integrity._union([(a,b) for a,b,_ in words]), phrases=phrases)
    folder = studio._artifact(lib, session, variant, tape, "review").parent
    lib._space(256*1024**2)
    entries, cache, vad_cache = [], {}, {}
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for index, (name, padding) in enumerate(PROFILES.items(), 1):
            rows, note = selections[name]
            acoustic = acoustic_evidence(lib, session, rows, evidence, vad, vad_cache)
            clips = split(rows, acoustic, padding)
            selected_ms = sum(c["end_ms"]-c["start_ms"] for c in rows)
            kept_ms = sum(c["end_ms"]-c["start_ms"] for c in clips)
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
                    joins=len(clips)-1, has_audio=info.has_audio, edges=[
                        {k:edge[k] for k in ("asset_id","edge","source_ms","output_ms","status") if k in edge}
                        for edge in checks["edges"]]))
            _, metrics = cache[key]
            metrics = dict(metrics, saved_ms=entries[0]["trial"]["duration_ms"]-metrics["duration_ms"] if entries else 0,
                           mode=mode, vad=vad, selected_ms=selected_ms, pause_removed_ms=selected_ms-kept_ms)
            item = dict(paper, version=body["version"]+index, step=name, clips=clips, trial=metrics,
                        created_at=int(time.time()), actor="director" if studio.job_scope else "studio",
                        note=note if mode == "semantic" else "Ritmo automatico. Controlla i raccordi prima della scelta.")
            if mode == "semantic":
                item["selection_clips"] = rows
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
