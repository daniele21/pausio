"""Server-computed metrics, L1 warnings and detail sections of proposals.

Client-sent metrics are never accepted (``proposal_payloads`` rejects them as
unknown fields). Speech facts come from the source-hash-bound local evidence
(``speech_integrity.load_evidence``: cached ASR words of each take) and
``cut_review``; nothing is inferred from text length and silence is never
claimed as proven. Only ``load`` touches the library; everything else is pure.
"""
from __future__ import annotations

import hashlib
from typing import Any

from . import cut_review
from .editorial_workflow import canonical_digest
from .speech_integrity import classify, load_evidence
from .timeline_remap import clip_output_duration_ms, total_output_ms
from .word_alignment import complete_words

SEVERITY = {"ok": 0, "unknown": 1, "tight": 2, "clipped": 3}
RISKY = ("tight", "clipped")
EDGE_REASONS = {
    "ok": "Pausa osservata tra parole verificate: conferma all'ascolto.",
    "tight": "Bordo vicino a una parola: riascolta il raccordo.",
    "clipped": "Il bordo cade dentro una parola verificata.",
    "unknown": "Tempi parola non disponibili qui: ascolta il raccordo.",
}
NO_TRANSCRIPT = "Trascrizione non disponibile: ascolta il raccordo."
NO_CONSENT = "Tempi parola non condivisi senza il consenso al testo: ascolta il raccordo."
ELEMENT_TYPES = frozenset({"graphic.overlay.add", "scene.template.add", "image.overlay.add",
                           "video.overlay.add", "video.transform.add", "video.transition.add"})
MAX_WORDS = 3000
MAX_TEXT_CHARS = 8000
MAX_SECTION_ITEMS = 200


# --------------------------------------------------------------- evidence

def load(lib: Any, session: str, assets: set[str]) -> dict:
    """Cached ASR evidence per take (server-side; never returned raw)."""
    return load_evidence(lib, session, assets, text=True) if assets else {}


def transcript_key(take: dict) -> str | None:
    """Cache key of the transcript ``load_evidence`` would read for ``take``."""
    for record in take.get("derived", ()):
        if record.get("kind") == "transcript" and record.get("present"):
            return record["cache_key"]
    return None


def takes_fingerprint(takes_by_id: dict[str, dict], assets: list[str] | set[str]) -> str | None:
    """Fingerprint of the takes a node depends on, or ``None`` if one is gone."""
    rows = []
    for asset in sorted(set(assets)):
        take = takes_by_id.get(asset)
        if take is None or not take.get("present", False):
            return None
        meta = take.get("metadata") or {}
        rows.append([asset, int(meta.get("duration_ms", 0)), bool(meta.get("has_audio", False)),
                     transcript_key(take) or ""])
    return canonical_digest(rows)


def _lanes(evidence: dict, asset: str, duration: int) -> tuple[list, list]:
    words, phrases = [], []
    for row in ((evidence.get(asset) or {}).get("transcript") or {}).get("segments", []):
        verified = complete_words(row, duration)
        phrases.append((row["start_ms"], row["end_ms"], "asr_transcript", bool(verified)))
        words += [(w["start_ms"], w["end_ms"], "asr_transcript") for w in verified]
    words.sort()
    return words, phrases


class EdgeJudge:
    """Classify clip edges against verified ASR word clocks (``speech_integrity.classify``)."""

    def __init__(self, evidence: dict, durations: dict[str, int], has_audio: dict[str, bool], *,
                 text: bool = True) -> None:
        self.evidence = evidence
        self.durations = durations
        self.has_audio = has_audio
        self.text = text   # word clocks are text-derived (same policy as speech_integrity)
        self._cache: dict[str, tuple[list, list]] = {}

    def __call__(self, asset: str, t: int) -> tuple[str, str] | None:
        duration = self.durations.get(asset)
        if duration is None:
            return "unknown", "Take non disponibile."
        if t <= 0 or t >= duration:
            return None   # source boundary: nothing is cut
        if not self.has_audio.get(asset, True):
            return "ok", "Take senza audio."
        if not self.text:
            return "unknown", NO_CONSENT
        if (self.evidence.get(asset) or {}).get("transcript") is None:
            return "unknown", NO_TRANSCRIPT
        if asset not in self._cache:
            self._cache[asset] = _lanes(self.evidence, asset, duration)
        words, phrases = self._cache[asset]
        status = classify(t, words, phrases)[0]
        return status, EDGE_REASONS[status]


def _seamless(a: dict, b: dict) -> bool:
    return a["asset_id"] == b["asset_id"] and a["end_ms"] == b["start_ms"]


def output_starts(clips: list[dict]) -> list[int]:
    starts, cursor = [], 0
    for clip in clips:
        starts.append(cursor)
        cursor += clip_output_duration_ms(clip)
    return starts


def joins(clips: list[dict], judge: EdgeJudge) -> list[dict]:
    """Non-seamless joins between consecutive clips with the worst edge status."""
    starts = output_starts(clips)
    out = []
    for i in range(len(clips) - 1):
        x, y = clips[i], clips[i + 1]
        if _seamless(x, y):
            continue
        checks = [r for r in (judge(x["asset_id"], x["end_ms"]), judge(y["asset_id"], y["start_ms"])) if r]
        if not checks:
            status, reason = "ok", "Raccordo tra fine e inizio di due take."
        else:
            status, reason = max(checks, key=lambda r: SEVERITY[r[0]])
        out.append({"output_ms": starts[i + 1], "status": status, "reason": reason})
    return out


def _edges(clips: list[dict], judge: EdgeJudge) -> list[dict]:
    """Every cut edge (clip start/end that is not a source boundary or seamless continuation)."""
    starts = output_starts(clips)
    out = []
    for i, clip in enumerate(clips):
        prev = clips[i - 1] if i else None
        nxt = clips[i + 1] if i + 1 < len(clips) else None
        for t, seamless, at in ((clip["start_ms"], prev is not None and _seamless(prev, clip), starts[i]),
                                (clip["end_ms"], nxt is not None and _seamless(clip, nxt),
                                 starts[i] + clip_output_duration_ms(clip))):
            if seamless:
                continue
            result = judge(clip["asset_id"], t)
            if result:
                out.append({"index": i, "asset_id": clip["asset_id"], "source_ms": t,
                            "output_ms": at, "status": result[0]})
    return out


def _source_ms(clips: list[dict]) -> int:
    return sum(c["end_ms"] - c["start_ms"] for c in clips)


# ---------------------------------------------------------------- metrics

def story_metrics(payload: dict, judge: EdgeJudge) -> tuple[dict, list[dict]]:
    clips = payload["clips"]
    metrics = {"duration_ms": total_output_ms(clips), "takes_used": len({c["asset_id"] for c in clips})}
    warnings = []
    clipped = [e for e in _edges(clips, judge) if e["status"] == "clipped"]
    if clipped:
        warnings.append({"code": "word_clipped", "severity": "warning",
                         "message": f"{len(clipped)} bordi tagliano una parola: riascolta prima di portarla avanti.",
                         "output_ms": clipped[0]["output_ms"]})
    return metrics, warnings


def cut_metrics(payload: dict, parent_payload: dict, judge: EdgeJudge) -> tuple[dict, list[dict], list[tuple[str, str]]]:
    """Metrics, warnings and blocking errors (new cut inside a verified word)."""
    clips, parent = payload["clips"], parent_payload["clips"]
    found = joins(clips, judge)
    risky = [j for j in found if j["status"] in RISKY]
    metrics = {"duration_ms": total_output_ms(clips),
               "pause_removed_ms": max(0, _source_ms(parent) - _source_ms(clips)),
               "joins_count": len(found), "risky_joins": len(risky)}
    warnings = []
    if risky:
        warnings.append({"code": "risky_joins", "severity": "warning",
                         "message": f"{len(risky)} raccordi stretti o tagliati da ascoltare.",
                         "output_ms": risky[0]["output_ms"]})
    bounds = {(c["asset_id"], c["start_ms"]) for c in parent} | {(c["asset_id"], c["end_ms"]) for c in parent}
    errors = []
    for edge in _edges(clips, judge):
        if edge["status"] == "clipped" and (edge["asset_id"], edge["source_ms"]) not in bounds:
            errors.append((f"clips[{edge['index']}]",
                           f"Il nuovo taglio a {edge['source_ms']} ms del take cade dentro una parola "
                           "verificata: sposta il bordo fuori dalla parola."))
    return metrics, warnings, errors[:8]


def element_count(commands: list[dict]) -> int:
    count = sum(1 for c in commands if c["type"] in ELEMENT_TYPES)
    return count + sum(1 for c in commands if c["type"] == "style.outro.set"
                       and c["payload"].get("template") != "off")


def look_metrics(payload: dict, path_duration_ms: int, style_label: str) -> tuple[dict, list[dict]]:
    return {"duration_ms": path_duration_ms, "element_count": element_count(payload["commands"]),
            "style_label": style_label[:80]}, []


def has_music(payload: dict) -> bool:
    settings = payload["settings"]
    if settings["music"] is not None and settings["intensity"] != "off":
        return True
    return any(c["type"] == "audio.add" and isinstance(c["payload"].get("clip"), dict)
               and c["payload"]["clip"].get("bus") == "music" for c in payload["commands"])


def sound_metrics(payload: dict, path_duration_ms: int) -> tuple[dict, list[dict]]:
    return {"duration_ms": path_duration_ms, "intensity": payload["settings"]["intensity"],
            "has_music": has_music(payload)}, []


# --------------------------------------------------------------- sections

def clips_section(clips: list[dict]) -> list[dict]:
    out = []
    for clip, start in zip(clips, output_starts(clips)):
        row = {"asset_id": clip["asset_id"], "start_ms": clip["start_ms"], "end_ms": clip["end_ms"],
               "output_start_ms": start, "reason": clip.get("reason", "")}
        if clip.get("speed_pct", 100) != 100:
            row["speed_pct"] = clip["speed_pct"]
        out.append(row)
    return out


def words_section(clips: list[dict], evidence: dict, durations: dict[str, int]) -> list[dict]:
    """Verified words of each clip on the output clock (bounded)."""
    if any(c["asset_id"] not in durations for c in clips):
        return []
    out = []
    per_clip = cut_review.clip_words(clips, evidence, durations)
    for clip, start, words in zip(clips, output_starts(clips), per_clip):
        speed = clip.get("speed_pct", 100)
        for word in words:
            out.append({"asset_id": clip["asset_id"], "start_ms": word["start_ms"], "end_ms": word["end_ms"],
                        "output_ms": start + round((word["start_ms"] - clip["start_ms"]) * 100 / speed),
                        "text": word["text"][:80]})
            if len(out) >= MAX_WORDS:
                return out
    return out


def text_section(clips: list[dict], evidence: dict, durations: dict[str, int]) -> str:
    """Text re-assembled from real words of the kept clips (``cut_review.inspect``)."""
    if any(c["asset_id"] not in durations for c in clips):
        return ""
    texts, _, _ = cut_review.inspect({"clips": clips}, evidence, durations)
    return " ".join(t for t in texts if t)[:MAX_TEXT_CHARS]


def _range_text(asset: str, a: int, b: int, evidence: dict, durations: dict[str, int]) -> str:
    if asset not in durations:
        return ""
    words = cut_review.clip_words([{"asset_id": asset, "start_ms": a, "end_ms": b}], evidence, durations)[0]
    return " ".join(w["text"] for w in words)[:500]


def assign_parents(clips: list[dict], parent_clips: list[dict]) -> list[int]:
    """Index of the story clip that contains each cut clip (same walk as the v2 ordered-subset check)."""
    owners: list[int] = []
    p_idx = 0
    cursor = parent_clips[0]["start_ms"] if parent_clips else 0
    for clip in clips:
        while p_idx < len(parent_clips):
            parent = parent_clips[p_idx]
            if (clip["asset_id"] == parent["asset_id"] and max(parent["start_ms"], cursor) <= clip["start_ms"]
                    and clip["end_ms"] <= parent["end_ms"]):
                cursor = clip["end_ms"]
                owners.append(p_idx)
                break
            p_idx += 1
            if p_idx < len(parent_clips):
                cursor = parent_clips[p_idx]["start_ms"]
        else:
            raise ValueError("clip outside the parent story")
    return owners


def gap_cuts(clips: list[dict], parent_clips: list[dict]) -> list[dict]:
    """Ranges of the story that a cut removed (restorable with ``restore_cut``)."""
    owners = assign_parents(clips, parent_clips)
    out = []
    for p_idx, parent in enumerate(parent_clips):
        covered = sorted((c["start_ms"], c["end_ms"]) for c, o in zip(clips, owners) if o == p_idx)
        cursor = parent["start_ms"]
        for a, b in covered + [(parent["end_ms"], parent["end_ms"])]:
            if a > cursor:
                ident = hashlib.sha256(f"{p_idx}:{parent['asset_id']}:{cursor}:{a}".encode()).hexdigest()[:16]
                out.append({"cut_id": f"gap-{ident}", "kind": "acoustic", "asset_id": parent["asset_id"],
                            "start_ms": cursor, "end_ms": a, "parent_index": p_idx})
            cursor = max(cursor, b)
    return out


def restore_gap(clips: list[dict], parent_clips: list[dict], cut_id: str) -> list[dict]:
    """Put a removed story range back into a cut (merging seamless pieces)."""
    gap = next((g for g in gap_cuts(clips, parent_clips) if g["cut_id"] == cut_id), None)
    if gap is None:
        raise ValueError("Taglio non trovato in questa proposta.")
    parent = parent_clips[gap["parent_index"]]
    piece = {"asset_id": gap["asset_id"], "start_ms": gap["start_ms"], "end_ms": gap["end_ms"],
             "reason": "Intervallo ripristinato"}
    for key in ("speed_pct", "muted"):
        if key in parent:
            piece[key] = parent[key]
    owners = assign_parents(clips, parent_clips)
    ordered = sorted(list(zip(owners, clips)) + [(gap["parent_index"], piece)],
                     key=lambda pair: (pair[0], pair[1]["start_ms"]))
    merged: list[dict] = []
    for _, clip in ordered:
        last = merged[-1] if merged else None
        if (last is not None and _seamless(last, clip) and last.get("speed_pct", 100) == clip.get("speed_pct", 100)
                and bool(last.get("muted")) == bool(clip.get("muted"))):
            merged[-1] = dict(last, end_ms=clip["end_ms"])
        else:
            merged.append(dict(clip))
    return merged


def cuts_section(stage: str, payload: dict, parent_payload: dict | None, evidence: dict,
                 durations: dict[str, int], *, text: bool) -> list[dict]:
    if stage == "story":
        rows = [{"cut_id": c["cut_id"], "kind": c["kind"], "asset_id": c["asset_id"], "start_ms": c["start_ms"],
                 "end_ms": c["end_ms"], "restorable": bool(c.get("restorable", True))}
                for c in cut_review.cuts_for(payload)]
    elif stage == "cut" and parent_payload is not None:
        try:
            rows = [{k: g[k] for k in ("cut_id", "kind", "asset_id", "start_ms", "end_ms")} | {"restorable": True}
                    for g in gap_cuts(payload["clips"], parent_payload["clips"])]
        except ValueError:
            rows = []
    else:
        return []
    out = []
    for row in rows[:MAX_SECTION_ITEMS]:
        row["text"] = _range_text(row["asset_id"], row["start_ms"], row["end_ms"], evidence, durations) if text else ""
        out.append({k: row[k] for k in ("cut_id", "kind", "asset_id", "start_ms", "end_ms", "text", "restorable")})
    return out


def beats_section(payload: dict) -> list[dict]:
    return [dict(b) for b in payload.get("visual_beats", [])][:MAX_SECTION_ITEMS]


def events_section(payload: dict, path_duration_ms: int) -> list[dict]:
    settings = payload["settings"]
    out = []
    if settings["music"] is not None and settings["intensity"] != "off":
        out.append({"output_start_ms": 0, "duration_ms": path_duration_ms, "kind": "sottofondo",
                    "label": f"Sottofondo {settings['music']}"})
    for cmd in payload["commands"]:
        row = cmd["payload"].get("clip") if cmd["type"] == "audio.add" else None
        if not isinstance(row, dict) or type(row.get("start_ms")) is not int or type(row.get("duration_ms")) is not int:
            continue
        event = {"output_start_ms": row["start_ms"], "duration_ms": row["duration_ms"],
                 "kind": str(row.get("bus", "fx"))[:40], "label": str(row.get("filename") or row.get("id") or "")[:120]}
        if type(row.get("gain_db")) in (int, float):
            event["gain_db"] = row["gain_db"]
        out.append(event)
        if len(out) >= MAX_SECTION_ITEMS:
            break
    return out
