"""Private per-variant experiment log for Director/human draft trials (SP-06).

One entry records a baseline/candidate pair of D4 history references, the one
editorial variable that was tested, the measures D4 ``compare`` reported for
that exact pair at record time (computed here, never accepted from the
client), the verdict (kept / reverted / undecided), which evidence was
unavailable and which draft was active afterwards.

The log lives next to the measurement ledger in the variant's private folder
(``assemblies/<session>/<variant>/experiments.json``, 0600, atomic replace,
newest ``KEEP`` entries). Writing it never touches the tape: no command, cursor,
revision, redo tail, proposal, render or Director budget changes. MCP needs the
same grant as ``pausio_compare_montage_drafts``; the Studio creator records
locally. An optional free note is stored only in that local file and is never
returned over MCP (``has_note`` only); no caption/transcript text is stored by
Pausio itself. See docs/DECISIONS.md "SP-06".
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid

from .media_library import LibraryError
from . import montage_compare

LOG_VERSION = 1
KEEP = 100                    # newest entries kept per variant
RECENT = 10                   # entries echoed in compare/record responses
NOTE_MAX = 280
MAX_FILE_BYTES = 1024 * 1024
RECORD_PER_MINUTE = 12
VARIABLES = ("cut_timing", "pause_length", "clip_order", "clip_selection", "captions", "caption_emphasis",
             "visual_fx", "transitions", "graphics", "b_roll", "audio_mix", "loudness", "other")
VERDICTS = ("kept", "reverted", "undecided")
EVIDENCE_FLAGS = ("baseline_loudness_unknown", "candidate_loudness_unknown", "word_coverage_unknown",
                  "word_coverage_partial", "baseline_pixels_unavailable", "candidate_pixels_unavailable")
_FILE = "experiments.json"
_LOCK = threading.Lock()
_REF = re.compile(r"[0-9a-f]{64}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


# ------------------------------------------------------------------ storage

def _folder(studio, lib, session, variant, tape):
    return studio._artifact(lib, session, variant, tape, "preview").parent


def _valid_entry(row):
    try:
        return (isinstance(row, dict) and isinstance(row.get("id"), str) and re.fullmatch(r"[0-9a-f]{32}", row["id"])
                and row.get("variable") in VARIABLES and row.get("verdict") in VERDICTS
                and all(isinstance(row.get(k), dict) and _REF.fullmatch(str(row[k].get("digest", "")))
                        for k in ("baseline", "candidate", "active_after"))
                and isinstance(row.get("measures"), dict) and isinstance(row.get("evidence_unavailable"), list)
                and (row.get("note") is None or isinstance(row["note"], str)))
    except (TypeError, AttributeError):
        return False


def read(folder):
    """Entries oldest first. A missing, oversized or malformed file reads as
    empty; malformed rows are skipped (never guessed)."""
    path = folder / _FILE
    try:
        if folder.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            return []
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(doc, dict) or doc.get("schema_version") != LOG_VERSION or not isinstance(doc.get("entries"), list):
        return []
    return [row for row in doc["entries"] if _valid_entry(row)][-KEEP:]


def _write(folder, entries):
    raw = json.dumps({"schema_version": LOG_VERSION, "entries": entries[-KEEP:]},
                     ensure_ascii=False, allow_nan=False, sort_keys=True).encode("utf-8")
    staged = folder / f".{uuid.uuid4().hex}.tmp"
    try:
        with staged.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        staged.replace(folder / _FILE)  # atomic: readers see the old or the new log
    finally:
        staged.unlink(missing_ok=True)


def append(folder, entry):
    with _LOCK:
        entries = read(folder)
        entries.append(entry)
        _write(folder, entries)
        return entries[-KEEP:]


# ------------------------------------------------------------------ entries

def public(row):
    """MCP/compare projection: the free note never leaves the Mac."""
    return {**{k: v for k, v in row.items() if k != "note"}, "has_note": bool(row.get("note"))}


_WORD_EVIDENCE_REDACTED = "word_evidence_redacted"


def visible(row, scope):
    """An agent sees an entry only if every asset both drafts used is in its
    current grant. Entries without a recorded footprint (pre-scope) are hidden."""
    if scope is None:
        return True
    assets = row.get("assets")
    if not isinstance(assets, dict):
        return False
    takes = set(assets.get("takes", ()))
    return takes <= scope["takes"] and set(assets.get("composition", ())) <= scope["composition"]


def scoped(row, scope):
    """Projection for the reader: word-timing evidence recorded under text
    consent is redacted for a reader without it (D2/D3/D4 would say unknown)."""
    if scope is None or scope["text"] or not row.get("text_evidence", True):
        return row
    m = dict(row["measures"])
    m["joins"] = {**m["joins"], "word_check": "unknown", "inside_words": None}
    m["issues"] = {c: d for c, d in m["issues"].items() if not c.startswith("speech_")}
    flags = [f for f in row["evidence_unavailable"] if not f.startswith("word_coverage_")]
    return {**row, "measures": m, "evidence_unavailable": [*flags, _WORD_EVIDENCE_REDACTED]}


def summary(entries, scope=None):
    shown = [scoped(row, scope) for row in entries if visible(row, scope)]
    by = {v: 0 for v in VERDICTS}
    for row in shown:
        by[row["verdict"]] += 1
    return {"count": len(shown), "max_entries": KEEP, "by_verdict": by,
            "omitted_outside_grant": len(entries) - len(shown),
            "recent": [public(row) for row in reversed(shown[-RECENT:])], "notes_included": False}


def log_summary(studio, lib, session, variant, tape, scope=None):
    return summary(read(_folder(studio, lib, session, variant, tape)), scope)


def measures(result):
    """Numbers only, copied from one D4 compare result."""
    d, b, c = result["deltas"], result["baseline"], result["candidate"]
    words = d["joins"]["new_boundaries_inside_words"]
    return {
        "identical": result["identical"],
        "baseline_duration_ms": b["duration_ms"], "candidate_duration_ms": c["duration_ms"],
        "duration_ms": d["duration_ms"],
        "clips": {k: v["count"] for k, v in d["clips"].items()},
        "joins": {"count": d["joins"]["count"], "added": d["joins"]["added"], "removed": d["joins"]["removed"],
                  "word_check": words.get("status"),
                  "inside_words": len(words["intersections"]) if isinstance(words.get("intersections"), list) else None},
        "captions": {"cue_count": d["captions"]["cue_count"], "cue_overlaps": d["captions"]["cue_overlaps"]},
        "issues": dict(d["issues"]),
        "readiness": {"baseline": b["readiness"]["summary"], "candidate": c["readiness"]["summary"]},
        "loudness": dict(d["loudness"]),
        "evidence": {"baseline_render": b["render"]["status"], "candidate_render": c["render"]["status"],
                     "baseline_loudness": b["loudness"]["status"], "candidate_loudness": c["loudness"]["status"]},
    }


def evidence_unavailable(result):
    flags = []
    if result["baseline"]["loudness"]["status"] != "measured":
        flags.append("baseline_loudness_unknown")
    if result["candidate"]["loudness"]["status"] != "measured":
        flags.append("candidate_loudness_unknown")
    status = result["deltas"]["joins"]["new_boundaries_inside_words"].get("status")
    if status == "unknown":
        flags.append("word_coverage_unknown")
    elif status == "partial":
        flags.append("word_coverage_partial")
    fetch = result["matched_frames"]["fetch"]["edited_output"]
    if not fetch.get("baseline"):
        flags.append("baseline_pixels_unavailable")
    if not fetch.get("candidate"):
        flags.append("candidate_pixels_unavailable")
    return flags


def _note(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > NOTE_MAX or _CONTROL.search(value):
        raise LibraryError(f"Nota non valida (testo semplice, massimo {NOTE_MAX} caratteri).")
    return value.strip() or None


def record(studio, lib, session, variant, tape, args, *, actor, text, check_tape=None, composition=None,
           scope=None):
    """Compare the exact pair now and append one entry; the tape is never written."""
    if args.get("variable") not in VARIABLES:
        raise LibraryError("Variabile dell'esperimento non valida.")
    if args.get("verdict") not in VERDICTS:
        raise LibraryError("Esito dell'esperimento non valido.")
    note = _note(args.get("note"))
    result = montage_compare.compare(studio, lib, session, variant, tape, args.get("baseline"), args.get("candidate"),
                                     text=text, check_tape=check_tape, composition=composition, log_scope=scope)
    cursor = tape.history_cursor
    digests = montage_compare.chain(tape)
    footprint = {"takes": set(), "composition": set()}
    for side in ("baseline", "candidate"):
        _, draft = montage_compare.resolve(tape, digests, {"history_index": result[side]["history_index"],
                                                           "digest": result[side]["digest"]}, 0, side)
        used = montage_compare.draft_assets(draft)
        footprint["takes"] |= set(used["takes"]); footprint["composition"] |= set(used["composition"])
    ref = lambda side: {"history_index": result[side]["history_index"], "digest": result[side]["digest"]}
    entry = {"id": uuid.uuid4().hex, "recorded_at": int(time.time()), "actor": actor, "revision": tape.revision,
             "baseline": ref("baseline"), "candidate": ref("candidate"),
             "active_after": {"history_index": cursor, "digest": digests[cursor]},
             "variable": args["variable"], "verdict": args["verdict"], "note": note,
             "measures": measures(result), "evidence_unavailable": evidence_unavailable(result),
             # Grant footprint, so later readers only see entries their own grant covers.
             "assets": {"takes": sorted(footprint["takes"]), "composition": sorted(footprint["composition"])},
             "text_evidence": bool(text)}
    folder = _folder(studio, lib, session, variant, tape)
    entries = append(folder, entry)
    return {"schema_version": LOG_VERSION, "variant": variant, "revision": tape.revision,
            "entry": public(scoped(entry, scope)), "log": summary(entries, scope), "timeline_changed": False}


# ----------------------------------------------------------------- services

_REQUIRED = ("variant", "revision", "variable", "verdict")
_OPTIONAL = ("baseline", "candidate", "note")


def _args(args, scope_key):
    if not isinstance(args, dict) or not {scope_key, *_REQUIRED} <= set(args) <= {scope_key, *_REQUIRED, *_OPTIONAL}:
        raise LibraryError("Parametri non validi.")


def for_studio(studio, body):
    """Studio creator: record locally (the note may be set here)."""
    _args(body, "session")
    with studio.library() as lib:
        tape = studio._tape(lib, body["session"], body["variant"])
        if type(body["revision"]) is not int or body["revision"] != tape.revision:
            raise LibraryError("Versione non aggiornata; ricarica il montaggio.")
        return record(studio, lib, body["session"], body["variant"], tape, body, actor="studio", text=True)


def list_for_studio(studio, body):
    """Studio-only read with local notes, plus the addressable history."""
    studio._keys(body, ("session", "variant"))
    with studio.library() as lib:
        tape = studio._tape(lib, body["session"], body["variant"])
        entries = read(_folder(studio, lib, body["session"], body["variant"], tape))
        return {"schema_version": LOG_VERSION, "variant": body["variant"], "revision": tape.revision,
                "history": montage_compare.history_points(tape), "count": len(entries), "max_entries": KEEP,
                "entries": list(reversed(entries)), "notes_included": True}


def for_mcp(montage, access, studio, args):
    """Same grant and checks as compare; never returns notes."""
    _args(args, "scope")
    access.limit(montage.experiment_writes, RECORD_PER_MINUTE)
    with studio.library() as lib:
        tape = montage.bound(access, studio, lib, args)
        montage.revision(tape, args)
        if not access.summary().get("active"):
            raise LibraryError("Consenso scaduto.")
        return record(studio, lib, access.session, access.variant, tape, args, actor="mcp", text=access.text,
                      check_tape=lambda t: montage.check_tape(access, t), composition=access.composition,
                      scope=montage_compare.log_scope(access))
