"""Read-only comparison of two drafts of one variant's history (D4).

A draft is a position ``k`` of the variant's existing command history: the
state ``_replay(commands[:k])`` the user saw at that cursor, including the
inactive redo tail. A reference is ``{history_index, digest}`` where digest is
a hash chain over the media header and ``commands[:k]`` (event IDs are unique),
so a reference either resolves to exactly the same content or is rejected as
stale; a new edit after Undo truncates the tail and invalidates only tail
references. Nothing is stored, no snapshot is written, the cursor, revision,
redo tail and pending proposal are never touched. See docs/DECISIONS.md (D4).

One application service for MCP and Studio. Never returns caption, graphic or
transcript text (IDs and numbers only), never renders or reads media bytes.
Loudness comes only from a measured report whose content-addressed digest
equals an exactly reconstructed tape document: the sidecar of an existing
render, or the bounded per-variant measurement ledger Studio keeps after that
render was replaced. Nothing is re-measured.
"""
from __future__ import annotations

import hashlib
import json
import re
from types import SimpleNamespace

from .media_library import LibraryError
from .project_commands import ProjectTape, multi_output_captions, multi_output_clips
from . import montage_batch
from . import montage_readiness as readiness
from . import speech_integrity

COMPARE_VERSION = 1
COMPARE_PER_MINUTE = 12
HISTORY_POINTS = 40           # most recent positions listed for discovery
MAX_IDS = 64
MAX_MATCHED_FRAMES = 6
RENDER_PROBE_REVISIONS = 4096  # revisions searched for a tip-time render digest
_RENDER_KINDS = ("preview", "review")
_CAPTION_CODES = ("caption_cut_at_join", "caption_too_short", "caption_too_long",
                  "caption_reading_speed_high", "caption_flicker_gap", "caption_emphasis_dense",
                  "caption_too_many_lines", "caption_word_too_wide", "caption_word_focus_untimed",
                  "caption_word_focus_overuse")
_COMPOSITION_LAYERS = ("audio_clips", "image_overlays", "video_overlays")
_SEED = b"pausio-draft-history-v1\0"


# ------------------------------------------------------------------ history

def chain(tape):
    """Digest of every history position 0..len(commands); O(history bytes)."""
    h = hashlib.sha256(_SEED + json.dumps(tape.media, sort_keys=True).encode())
    out = [h.hexdigest()]
    for command in tape.commands:
        h = hashlib.sha256(h.digest() + json.dumps(command, sort_keys=True).encode())
        out.append(h.hexdigest())
    return out


def _position(tape, index):
    if index == tape.history_cursor:
        return "active"
    return "past" if index < tape.history_cursor else "redo_tail"


def history_points(tape, digests=None):
    """Bounded discovery list of addressable drafts (type names only, no payloads)."""
    digests = digests or chain(tape)
    total = len(tape.commands)
    first = max(0, total + 1 - HISTORY_POINTS)
    return {"cursor": tape.history_cursor, "length": total, "omitted_older": first,
            "points": [{"history_index": i, "digest": digests[i], "position": _position(tape, i),
                        "command_type": tape.commands[i-1]["type"] if i else None}
                       for i in range(first, total + 1)]}


def resolve(tape, digests, ref, default, label):
    """Return (index, side tape). ``None`` selects ``default`` at request time."""
    if ref is None:
        index = default
        if index < 0:
            raise LibraryError("Nessuna bozza precedente nella cronologia.")
    else:
        if not isinstance(ref, dict) or set(ref) != {"history_index", "digest"}:
            raise LibraryError(f"Riferimento {label} non valido.")
        index = ref["history_index"]
        if type(index) is not int or not 0 <= index <= len(tape.commands):
            raise LibraryError(f"Bozza {label} inesistente nella cronologia.")
        if not isinstance(ref["digest"], str) or ref["digest"] != digests[index]:
            raise LibraryError(f"Bozza {label} non più presente nella cronologia; rileggi il montaggio.")
    if index == tape.history_cursor:
        return index, tape
    # Read-only reconstruction; the revision is the current token (never saved).
    return index, ProjectTape(tape.media, tape.commands[:index], history_cursor=index, revision=tape.revision)


# ------------------------------------------------------------------- render

def _render_digests(studio, lib, session, variant, tape):
    folder = studio._artifact(lib, session, variant, tape, "preview").parent
    found = {}
    for kind in _RENDER_KINDS:
        pattern = re.compile(kind + r"-([0-9a-f]{64})\.mp4")
        found[kind] = {m.group(1) for p in folder.glob(kind + "-*.mp4")
                       if (m := pattern.fullmatch(p.name)) and not p.is_symlink() and p.is_file()}
        ledger = folder / "measurements"
        if ledger.is_dir() and not ledger.is_symlink():
            pattern = re.compile(kind + r"-([0-9a-f]{64})\.json")
            found[kind] |= {m.group(1) for p in ledger.glob(kind + "-*.json")
                            if (m := pattern.fullmatch(p.name)) and not p.is_symlink() and p.is_file()}
    return found


def _probe(tape, index, digests_on_disk, side=None):
    """Revisions r whose tip-time document {commands[:index], cursor index, r} was rendered.

    Artifacts are content-addressed by the full tape document including the
    monotonic revision, which history does not record. A position rendered
    while it was the tip (no redo tail) is found exactly by trying the bounded
    recent revision range; anything else stays unknown.
    """
    if not any(digests_on_disk.values()):
        return []
    if side is None or len(side.commands) != index:  # active side may carry a redo tail
        side = ProjectTape(tape.media, tape.commands[:index], history_cursor=index, revision=tape.revision)
    doc = side.as_dict()
    doc["revision"] = 0
    raw = json.dumps(doc, sort_keys=True)
    tail = ', "revision": 0, "schema_version": %d}' % doc["schema_version"]
    if not raw.endswith(tail):  # defensive: serialization changed, fail closed
        return []
    head = hashlib.sha256(raw[:-len(tail)].encode())
    hits = []
    for revision in range(tape.revision, max(index, tape.revision - RENDER_PROBE_REVISIONS) - 1, -1):
        h = head.copy()
        h.update((', "revision": %d, "schema_version": %d}' % (revision, doc["schema_version"])).encode())
        digest = h.hexdigest()
        for kind in _RENDER_KINDS:
            if digest in digests_on_disk[kind]:
                hits.append((revision, kind))
    return hits


def side_render(studio, lib, session, variant, current, index, side, disk):
    """Measured render of this exact draft, if one exists; never starts a job."""
    if index == current.history_cursor:
        status = readiness.render_status(studio, lib, session, variant, current)
        if status["status"] == "current":
            return status, {"status": "current", "kind": status["kind"], "matched_revision": current.revision}
        for kind in _RENDER_KINDS:
            report = studio._measured_report(lib, session, variant, current, kind)
            if report is not None:
                return ({"kind": kind, "status": "current", "revision": current.revision, "report": report},
                        {"status": "measured_report", "kind": kind, "matched_revision": current.revision})
    else:
        status = {"kind": None, "status": "unknown", "revision": None, "report": None}
    for revision, kind in _probe(current, index, disk, side):
        probe = ProjectTape(current.media, current.commands[:index], history_cursor=index, revision=revision)
        if studio._ready(lib, session, variant, probe, kind):
            report = studio._audio_report(lib, session, variant, probe, kind)
            return ({"kind": kind, "status": "current", "revision": revision, "report": report},
                    {"status": "matched_digest", "kind": kind, "matched_revision": revision})
        # The render was replaced; its measured report is still exact for this document.
        report = studio._measured_report(lib, session, variant, probe, kind)
        if report is not None:
            return ({"kind": kind, "status": "current", "revision": revision, "report": report},
                    {"status": "measured_report", "kind": kind, "matched_revision": revision})
    return status, {"status": status["status"], "kind": status["kind"], "matched_revision": None}


def _loudness(render):
    output = (render["report"] or {}).get("output")
    if render["status"] != "current" or not output or output.get("integrated_lufs") is None:
        reason = "no_measured_render_for_exact_digest" if render["status"] != "current" else "report_unavailable"
        return {"status": "unknown", "reason": reason, "measured_on": None, "integrated_lufs": None,
                "true_peak_dbtp": None, "loudness_range_lu": None, "master_target_status": None}
    return {"status": "measured", "reason": None, "measured_on": render["kind"],
            "integrated_lufs": output["integrated_lufs"], "true_peak_dbtp": output["true_peak_dbtp"],
            "loudness_range_lu": output["loudness_range_lu"],
            "master_target_status": render["report"].get("target_status")}


# --------------------------------------------------------------------- facts

_EMPTY = SimpleNamespace(view=SimpleNamespace(clips=()))


def _strip_words(result):
    if "intersections" in result:
        result = {**result, "intersections": [{k: v for k, v in hit.items() if k != "word"}
                                              for hit in result["intersections"]]}
    return result


def _joins(clips):
    return [((a["source"]["sha256"], a["end_ms"], b["source"]["sha256"], b["start_ms"]), b["output_start_ms"])
            for a, b in zip(clips, clips[1:])]


def _side(studio, lib, session, variant, current, index, tape, digest, disk, text, evidence):
    clips = multi_output_clips(tape)
    render, render_info = side_render(studio, lib, session, variant, current, index, tape, disk)
    speech = speech_integrity.analyze(tape, evidence=evidence, text=text)
    assessed = readiness.assess(tape, sources=readiness.source_status(lib, session, tape), render=render,
                                speech=speech)
    codes = {}
    for issue in assessed["issues"]:
        codes[issue["code"]] = codes.get(issue["code"], 0) + 1
    words = montage_batch.word_intersections(_EMPTY, tape, text=text)
    collisions = montage_batch.caption_collisions(tape)
    return {
        "history_index": index, "digest": digest, "position": _position(current, index),
        "command_type": current.commands[index-1]["type"] if index else None,
        "revision": current.revision if index == current.history_cursor else None,
        "duration_ms": clips[-1]["output_end_ms"] if clips else 0,
        "clip_count": len(clips), "approved": tape.view.approved,
        "joins": {"count": max(0, len(clips) - 1),
                  "inside_words": None if words["status"] == "unknown" else len(words["intersections"]),
                  "word_check": words["status"],
                  "caption_cut_at_join": codes.get("caption_cut_at_join", 0),
                  "clip_very_short": codes.get("clip_very_short", 0),
                  # SP-01: same per-edge statuses as readiness (counts only).
                  "speech_check": speech["status"], "speech_edges": speech["counts"],
                  "duplicate_source_spans": len(speech["duplicates"]["source_spans"]),
                  "repeated_joins": len(speech["duplicates"]["repeated_joins"])},
        "captions": {"cue_count": collisions["cue_count"], "cue_overlaps": len(collisions["cue_overlaps"]),
                     "scene_template_overlaps": len(collisions["scene_template_overlaps"]),
                     "issues": {c: codes.get(c, 0) for c in _CAPTION_CODES}},
        "readiness": {"summary": {k: assessed["summary"][k] for k in readiness.SEVERITIES},
                      "status": assessed["summary"]["status"], "issue_codes": codes,
                      "issues_omitted": assessed["issues_omitted"]},
        "render": render_info, "loudness": _loudness(render),
    }, clips


def _pair(before, after):
    """Order-preserving pairing of two sorted time lists: every item of the
    shorter list is paired, minimizing total time shift (ties keep the earlier
    item). Returns the unpaired indexes of (before, after)."""
    if len(before) > len(after):
        extra_after, extra_before = _pair(after, before)
        return extra_before, extra_after
    n, m, inf = len(before), len(after), float("inf")
    # cost[i][j]: first i of before paired within first j of after.
    cost = [[0.0] * (m + 1)] + [[inf] * (m + 1) for _ in range(n)]
    for i in range(1, n + 1):
        for j in range(i, m + 1):
            cost[i][j] = min(cost[i - 1][j - 1] + abs(before[i - 1] - after[j - 1]), cost[i][j - 1])
    paired, i, j = set(), n, m
    while i:
        if cost[i][j] == cost[i][j - 1] and j > i:
            j -= 1
        else:
            paired.add(j - 1); i -= 1; j -= 1
    return [], [j for j in range(m) if j not in paired]


def _join_delta(before, after):
    """Added/removed join output times, keeping duplicate joins (same sources and
    edges) as separate occurrences matched deterministically by output time."""
    groups = {}
    for side, joins in ((0, before), (1, after)):
        for key, at in joins:
            groups.setdefault(key, ([], []))[side].append(at)
    added, removed = [], []
    for old, new in groups.values():
        old.sort(); new.sort()
        gone, extra = _pair(old, new)
        removed += [old[i] for i in gone]
        added += [new[j] for j in extra]
    return sorted(added), sorted(removed)


def _clip_delta(before, after):
    def content(row):
        return json.dumps({k: v for k, v in row.items() if k not in ("output_start_ms", "output_end_ms")}, sort_keys=True)
    old, new = {r["clip_id"]: r for r in before}, {r["clip_id"]: r for r in after}
    added = [i for i in new if i not in old]
    removed = [i for i in old if i not in new]
    changed = [i for i in new if i in old and content(new[i]) != content(old[i])]
    moved = [i for i in new if i in old and i not in changed and new[i]["output_start_ms"] != old[i]["output_start_ms"]]
    return {name: {"count": len(rows), "clip_ids": rows[:MAX_IDS]}
            for name, rows in (("added", added), ("removed", removed), ("changed", changed), ("moved", moved))}


def _cue_ids(tape):
    counts = {}
    for cue in multi_output_captions(tape):
        counts[cue["id"]] = counts.get(cue["id"], 0) + 1
    return counts


def _matched_frames(before, after, *, fetchable):
    """Output timestamps showing the same source instant on both sides (no pixels)."""
    fetch = {"source_timebase": {"tool": "pausio_get_take_frame", "arguments": ["asset_id", "source_ms as at_ms"],
                                 "requires": ["ai_director_grant", "modality.frames"]},
             "edited_output": {"tool": "pausio_get_montage_frame", **fetchable,
                               "note": "only the side equal to the current revision with a current preview"}}
    if not before or not after:
        return {"status": "unknown", "reason": "empty_timeline", "matches": [], "shared_source_ms": 0,
                "fetch": fetch, "pixels_included": False}
    matches, shared = [], 0
    for c in after:
        sha = c["source"]["sha256"]
        spans = []
        for b in before:
            if b["source"]["sha256"] != sha:
                continue
            lo, hi = max(b["start_ms"], c["start_ms"]), min(b["end_ms"], c["end_ms"])
            if hi <= lo:
                continue
            spans.append((lo, hi))
            mid = (lo + hi) // 2
            matches.append({"asset_id": sha, "source_ms": mid,
                            "baseline_output_ms": b["output_start_ms"] + mid - b["start_ms"],
                            "candidate_output_ms": c["output_start_ms"] + mid - c["start_ms"],
                            "baseline_clip_id": b["clip_id"], "candidate_clip_id": c["clip_id"]})
        end = None
        for lo, hi in sorted(spans):  # union of overlaps inside this candidate clip
            lo = max(lo, end) if end is not None else lo
            if hi > lo:
                shared += hi - lo
                end = hi
    matches.sort(key=lambda m: (m["candidate_output_ms"], m["baseline_output_ms"]))
    if len(matches) > MAX_MATCHED_FRAMES:
        step = (len(matches) - 1) / (MAX_MATCHED_FRAMES - 1)
        matches = [matches[round(i * step)] for i in range(MAX_MATCHED_FRAMES)]
    return {"status": "computed", "reason": None, "matches": matches, "shared_source_ms": shared,
            "fetch": fetch, "pixels_included": False}


def _filter_layers(ranges, baseline, candidate, composition):
    if composition is None:  # local creator in Studio sees every layer
        return {**ranges, "layers_omitted_unauthorized": 0}
    rows = {(name, r["id"]): r["asset_sha256"] for t in (baseline, candidate)
            for name in _COMPOSITION_LAYERS for r in getattr(t.view, name)}
    kept = [i for i in ranges["layers"]
            if i["layer"] not in _COMPOSITION_LAYERS or rows.get((i["layer"], i["id"])) in composition]
    return {**ranges, "layers": kept, "layers_omitted_unauthorized": len(ranges["layers"]) - len(kept)}


def draft_assets(tape):
    """Takes (clips and caption sources) and composition assets one draft uses."""
    takes = {c["source"]["sha256"] for c in tape.view.clips} | {e["sha256"] for e in tape.view.source_captions}
    composition = {r["asset_sha256"] for name in _COMPOSITION_LAYERS for r in getattr(tape.view, name)}
    return {"takes": sorted(takes), "composition": sorted(composition)}


def compare(studio, lib, session, variant, current, baseline_ref, candidate_ref, *, text,
            check_tape=None, composition=None, log_scope=None):
    digests = chain(current)
    b_index, baseline = resolve(current, digests, baseline_ref, current.history_cursor - 1, "di partenza")
    c_index, candidate = resolve(current, digests, candidate_ref, current.history_cursor, "candidata")
    if check_tape is not None:
        for tape in (baseline, candidate):
            try:
                check_tape(tape)
            except LibraryError:
                raise LibraryError("La bozza usa take fuori dall'autorizzazione corrente.") from None
    disk = _render_digests(studio, lib, session, variant, current)
    # Source-hash-bound evidence is independent of history position: load once.
    evidence = speech_integrity.load_evidence(
        lib, session, {c["source"]["sha256"] for t in (baseline, candidate) for c in t.view.clips}, text=text)
    base, b_clips = _side(studio, lib, session, variant, current, b_index, baseline, digests[b_index], disk, text,
                          evidence)
    cand, c_clips = _side(studio, lib, session, variant, current, c_index, candidate, digests[c_index], disk, text,
                          evidence)
    added_joins, removed_joins = _join_delta(_joins(b_clips), _joins(c_clips))
    b_cues, c_cues = _cue_ids(baseline), _cue_ids(candidate)
    cues_added = sorted(i for i in c_cues if c_cues[i] > b_cues.get(i, 0))
    cues_removed = sorted(i for i in b_cues if b_cues[i] > c_cues.get(i, 0))
    codes = sorted(set(base["readiness"]["issue_codes"]) | set(cand["readiness"]["issue_codes"]))
    issue_delta = {c: cand["readiness"]["issue_codes"].get(c, 0) - base["readiness"]["issue_codes"].get(c, 0)
                   for c in codes}
    lb, lc = base["loudness"], cand["loudness"]
    loud = {"status": "unknown", "integrated_lu": None, "true_peak_db": None}
    if lb["status"] == lc["status"] == "measured":
        loud = {"status": "measured",
                "integrated_lu": round(lc["integrated_lufs"] - lb["integrated_lufs"], 2),
                "true_peak_db": None if None in (lb["true_peak_dbtp"], lc["true_peak_dbtp"])
                else round(lc["true_peak_dbtp"] - lb["true_peak_dbtp"], 2)}
    preview = studio._ready(lib, session, variant, current, "preview")
    fetchable = {"baseline": preview and b_index == current.history_cursor,
                 "candidate": preview and c_index == current.history_cursor}
    return {
        "schema_version": COMPARE_VERSION, "variant": variant, "revision": current.revision,
        "timebase": "edited_output",
        # Same position, or different positions replaying to the same state.
        "identical": digests[b_index] == digests[c_index] or baseline.view == candidate.view,
        "baseline": base, "candidate": cand,
        "deltas": {
            "duration_ms": cand["duration_ms"] - base["duration_ms"],
            "clips": _clip_delta(b_clips, c_clips),
            "changed_ranges": _filter_layers(montage_batch.changed_ranges(baseline, candidate),
                                             baseline, candidate, composition),
            "joins": {"count": cand["joins"]["count"] - base["joins"]["count"],
                      "added": len(added_joins), "removed": len(removed_joins),
                      "added_output_ms": added_joins[:MAX_IDS],
                      "new_boundaries_inside_words": _strip_words(
                          montage_batch.word_intersections(baseline, candidate, text=text))},
            "captions": {"cue_count": cand["captions"]["cue_count"] - base["captions"]["cue_count"],
                         "cue_overlaps": cand["captions"]["cue_overlaps"] - base["captions"]["cue_overlaps"],
                         "cues_added": {"count": len(cues_added), "cue_ids": cues_added[:MAX_IDS]},
                         "cues_removed": {"count": len(cues_removed), "cue_ids": cues_removed[:MAX_IDS]}},
            "issues": {c: d for c, d in issue_delta.items() if d},
            "loudness": loud,
        },
        "matched_frames": _matched_frames(b_clips, c_clips, fetchable=fetchable),
        "history": history_points(current, digests),
        # SP-06: recent private experiment entries of this variant (no notes).
        # Filtered to the reader's current grant (log_scope None = local Studio creator).
        "experiment_log": _experiments().log_summary(studio, lib, session, variant, current, scope=log_scope),
        "text_included": False, "read_only": True, "persisted": False,
    }


def _experiments():
    from . import montage_experiments  # imports this module
    return montage_experiments


# ----------------------------------------------------------------- services

_REQUIRED, _OPTIONAL = ("variant", "revision"), ("baseline", "candidate")


def _args(studio, args, scope_key):
    if not isinstance(args, dict) or not {scope_key, *_REQUIRED} <= set(args) <= {scope_key, *_REQUIRED, *_OPTIONAL}:
        raise LibraryError("Parametri non validi.")
    return args.get("baseline"), args.get("candidate")


def for_studio(studio, body):
    """Studio endpoint: same service for the local creator, still text-free."""
    baseline, candidate = _args(studio, body, "session")
    with studio.library() as lib:
        tape = studio._tape(lib, body["session"], body["variant"])
        if type(body["revision"]) is not int or body["revision"] != tape.revision:
            raise LibraryError("Versione non aggiornata; ricarica il montaggio.")
        return compare(studio, lib, body["session"], body["variant"], tape, baseline, candidate, text=True)


def for_mcp(montage, access, studio, args):
    """MCP read under the get_montage scope/variant/grant checks; single variant only."""
    baseline, candidate = _args(studio, args, "scope")
    access.limit(montage.comparisons, COMPARE_PER_MINUTE)  # count failed reads too
    with studio.library() as lib:
        tape = montage.bound(access, studio, lib, args)
        montage.revision(tape, args)
        result = compare(studio, lib, access.session, access.variant, tape, baseline, candidate,
                         text=access.text, check_tape=lambda t: montage.check_tape(access, t),
                         composition=access.composition, log_scope=log_scope(access))
    if not access.summary().get("active"):
        raise LibraryError("Consenso scaduto.")
    return result


def log_scope(access):
    """What an agent grant may see of the experiment log."""
    return {"takes": frozenset(access.assets), "composition": frozenset(access.composition or ()),
            "text": bool(access.text)}
