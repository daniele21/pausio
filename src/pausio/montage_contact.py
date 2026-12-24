"""Bounded contact sheet / keyframe review of the CURRENT full preview (SP-05).

``plan`` is pure: it picks at most ``MAX_FRAMES`` edited-output instants that a
reviewer should look at first (hook, ending, the longest caption, flagged
readiness regions, before/after each join) with their reasons and the source
clock provenance (clip ID, take SHA-256, source ms). ``extract`` reads small
JPEG thumbnails of those instants from the current preview render only (exact
tape digest), never from a stale render or a range, never the whole media.
Studio (local creator) and MCP (``pausio_get_montage_frame`` with
``contact_sheet:true``, under the same frame consent, quota and Director
budget, one unit per frame) share this service. No caption text is returned.
"""
from __future__ import annotations

import base64

from .media_library import LibraryError
from .media_observation import CONTACT_SIZE, frame_jpeg
from .project_commands import multi_output_captions, multi_output_clips

CONTACT_VERSION = 1
MAX_FRAMES = 12
MAX_ISSUE_FRAMES = 4
JOIN_OFFSET_MS = 200       # before/after a cut, inside the neighbouring clip
HOOK_MS = 1000             # inside the first 2 s
END_GUARD_MS = 150         # last decodable frame margin
MERGE_MS = 120             # instants closer than this share one frame


def plan(tape, issues=(), max_frames: int = MAX_FRAMES) -> dict:
    clips = multi_output_clips(tape)
    if not clips:
        raise LibraryError("Aggiungi clip prima del foglio provini.")
    if type(max_frames) is not int or not 1 <= max_frames <= MAX_FRAMES:
        raise LibraryError("Numero di fotogrammi non valido (1–12).")
    duration = clips[-1]["output_end_ms"]
    last = max(0, duration - END_GUARD_MS)
    wanted = []  # (priority, at_ms, reason)
    wanted.append((0, min(HOOK_MS, duration // 2), "hook"))
    wanted.append((1, last, "ending"))
    cues = [c for c in multi_output_captions(tape) if c["end_ms"] - c["start_ms"] >= 80]
    if cues:
        longest = max(cues, key=lambda c: (len(c["text"]), c["end_ms"] - c["start_ms"], -c["start_ms"]))
        wanted.append((2, (longest["start_ms"] + longest["end_ms"]) // 2, "longest_caption"))
    # Localized regions only: a whole-timeline issue (loudness, mute) has no instant to show.
    flagged = [i for i in issues if i.get("output_range") and i.get("severity") in ("error", "warning")
               and i["output_range"]["end_ms"] - i["output_range"]["start_ms"] < duration * 0.8]
    flagged.sort(key=lambda i: (i["severity"] != "error", i["output_range"]["start_ms"]))
    for issue in flagged[:MAX_ISSUE_FRAMES]:
        r = issue["output_range"]
        wanted.append((3, (r["start_ms"] + r["end_ms"]) // 2, "issue:" + issue["code"]))
    for order, clip in enumerate(clips[1:], start=1):
        join = clip["output_start_ms"]
        before = max(clips[order - 1]["output_start_ms"], join - JOIN_OFFSET_MS)
        after = min(clip["output_end_ms"] - 1, join + JOIN_OFFSET_MS)
        wanted.append((4 + order, before, "join_before"))
        wanted.append((4 + order, after, "join_after"))
    chosen, dropped = [], 0  # [at_ms, [reasons]]
    for _, at, reason in sorted(wanted, key=lambda w: w[0]):
        at = max(0, min(last, at))
        near = next((row for row in chosen if abs(row[0] - at) <= MERGE_MS), None)
        if near is not None:
            if reason not in near[1]:
                near[1].append(reason)
            continue
        if len(chosen) >= max_frames:
            dropped += 1
            continue
        chosen.append([at, [reason]])
    instants = []
    for at, reasons in sorted(chosen):
        clip = next((c for c in clips if c["output_start_ms"] <= at < c["output_end_ms"]), clips[-1])
        source_ms = min(clip["end_ms"], clip["start_ms"] + at - clip["output_start_ms"])
        instants.append({"at_ms": at, "reasons": reasons, "clip_id": clip["clip_id"],
                         "asset_id": clip["source"]["sha256"], "source_ms": source_ms})
    return {"duration_ms": duration, "candidates": len(wanted), "instants": instants, "omitted": dropped}


def extract(path, instants) -> list[dict]:
    frames = []
    for row in instants:
        raw = frame_jpeg(path, row["at_ms"], library_input=True, size=CONTACT_SIZE)
        frames.append({**row, "mimeType": "image/jpeg", "data_base64": base64.b64encode(raw).decode("ascii")})
    return frames


def sheet(studio, lib, session, variant, tape, *, issues=None, max_frames=MAX_FRAMES, text=True) -> dict:
    """Contact sheet of the current full preview; fails closed otherwise.

    ``text`` is the caller's text consent for the SP-01 speech evidence that
    readiness uses to locate flagged cuts (Studio: always; MCP: the grant)."""
    from .montage_range import tape_digest
    from .montage_readiness import collect
    if not studio._ready(lib, session, variant, tape, "preview"):
        raise LibraryError("Anteprima completa non disponibile per questa versione: generala prima.")
    path = studio._artifact(lib, session, variant, tape, "preview")
    if issues is None:
        issues = collect(studio, lib, session, variant, tape, text=text)["issues"]
    chosen = plan(tape, issues, max_frames)
    return {"schema_version": CONTACT_VERSION, "revision": tape.revision, "digest": tape_digest(tape),
            "render": "preview", "timebase": "edited_output", "clock": "rendered_preview",
            "duration_ms": chosen["duration_ms"], "max_frames": max_frames,
            "size": {"width": CONTACT_SIZE[0], "height": CONTACT_SIZE[1]},
            "omitted": chosen["omitted"], "frames": extract(path, chosen["instants"]),
            "text_included": False}


def for_studio(studio, body):
    studio._keys(body, ("session", "variant", "revision"))
    with studio.mutation(), studio.library() as lib, lib._write():
        tape = studio._tape(lib, body["session"], body["variant"])
        if type(body["revision"]) is not int or body["revision"] != tape.revision:
            raise LibraryError("Versione non aggiornata; ricarica il montaggio.")
        return {**sheet(studio, lib, body["session"], body["variant"], tape), "variant": body["variant"]}
