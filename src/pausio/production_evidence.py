"""Read-only evidence for the Director to build proposals (cut/look/sound). Never creates proposals.

Owned by track C (evidence). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.

``get_evidence(studio, {session, node_id, kind})`` reads the node's path and
returns measured facts for the *next* stage, never a decision:

* ``kind="cut"`` on a **story** node: per story clip, pause gaps per VAD
  profile (WebRTC 0–3, Silero 35/50/65 when installed, adaptive energy only
  as a fallback), raw vs ASR-guarded removable time, protected speech spans
  (complete aligned words are never cut; partial/unaligned phrases are
  protected whole), edge risk of the story's own joins, VAD/ASR
  disagreements and bounded source-time listening windows. Never a cut list,
  never a split.
* ``kind="look"`` on a **cut** node: the output-time map of the cut, ASR
  phrase boundaries and composed caption cues, literal key moments (numbers,
  file names, practical steps), motion timing points, framing/free-space
  hints. All on the OUTPUT clock of the cut's path.
* ``kind="sound"`` on a **look** node: take loudness, output-time events
  (joins, captions, visual beats, scene/graphic/motion commands) and the
  read-only ``sound_director`` placement plan when the path composes.

Bounded by construction: capped lists, integer ms, explicit ``source``/
``output`` clocks, ``null``/``unknown``/``unavailable`` instead of guesses, no
private paths, no media bytes. Heavy acoustic work (decode + VAD) only runs on
uncached story-clip windows within a per-call budget, is cached per take hash,
source window and transcript cache, and whatever does not fit is reported in
``pending`` (call again) instead of blocking. With ``access`` (MCP Director)
transcript/caption/label text is returned only under ``access.text``; word
clocks are still used server-side for protection, which only adds safety.
look/sound compose the path with track B's ``production_render.compose_tape``
(in memory, never saved); a composition error degrades to the payload clock
with ``composition{status: unavailable, reason}`` instead of failing. The MCP
adapter already limits this tool (analysis class); the per-grant evidence
limiter here is defence in depth and does not apply to local Studio calls.

Response (``schema_version`` 1). Common keys: ``kind``, ``session``,
``node_id``, ``node_stage``, ``for_stage``, ``node_status``, ``parent_kept``,
``path[{node_id, stage}]``, ``review_only: true``, ``text_included``,
``clocks``, ``status: complete|partial``, ``pending[{code, message, action?,
asset_ids?, clip_indexes?}]`` (retry or prepare), ``unavailable[...]`` (same
shape, not computable now), ``notes[]``, ``truncated?``.

* cut: ``engines{webrtc, silero, energy}``, ``presets[]``, ``totals{
  story_duration_ms, clips, analyzed_clips, candidates{safe, uncertain, risky},
  edges{ok, tight, clipped, unknown}, profiles[{engine, level, profile, clips,
  gaps, raw_ms, guarded_ms|null, guarded_unknown_clips, potential_ms{preset},
  guarded_potential_ms{preset}|null}]}``; ``clips[{index, asset_id,
  source{start_ms, end_ms}, output{start_ms, end_ms}, speed_pct, status:
  analyzed|partial|pending|no_audio|unavailable, reason, alignment{transcript,
  mode, phrases, aligned_phrases, coverage_pct|null, untimed[]},
  protected{words, spans[{start_ms, end_ms, kind: words|unaligned}],
  spans_omitted, head_free_ms|null, tail_free_ms|null}, edges[{edge, source_ms,
  output_ms, status, reason, nearest_word_boundary_ms, inside_word}], energy{},
  profiles{name: {gaps, raw_ms, guarded_ms|null, silero_conflicts?}},
  disagreements{vad_over_protected, asr_only, silero|null}, candidates{counts},
  anomalies[]}]``; ``candidates[{id, clip_index, output_start_ms,
  output_end_ms, start_ms, end_ms, duration_ms, unprotected_ms|null,
  classification, reasons[], sources[], profiles{name: ms}, touches_protection,
  sentence_boundary, clause_boundary, silero_mean_pct|null, quiet_ratio,
  listen{start_ms, duration_ms}, guards{left_end_ms, right_start_ms,
  inside}|null, left_word?, right_word?, punctuation?}]`` (≤200, story order),
  ``candidates_omitted``, ``disagreements[...]`` (Silero 50 vs word clocks,
  ≤24), ``listening_windows[{rank, clock: source, asset_id, start_ms,
  duration_ms, reasons[], refs[]}]`` (≤24, priority order).
* look: ``composition{status: composed|unavailable, digest|reason, detail?}``,
  ``timeline{clock_source: composed|payload, duration_ms, outro_tail_ms?,
  clips[{index, clip_id?, asset_id, start_ms, end_ms, speed_pct,
  output_start_ms, output_end_ms}], joins[{output_ms, from_index, to_index,
  take_change, source_gap_ms}]}``,
  ``phrases{items[{output_start_ms, output_end_ms, clip_index, aligned,
  partial, words, text?}]}``, ``captions{status: composed|none|unavailable,
  items[...]}``, ``moments{text_source, items[{kind: code|stat|tip,
  score_0_100, output_start_ms, output_end_ms, clip_index, clip_id?, asset_id,
  source_ms, quote?}]}``, ``motion{points[{kind: cut_join|phrase_start,
  output_ms, clip_index, asset_id, source_ms, segment_ms, eligible[]}], rules{},
  suggestions{preset: {advisory, candidates[], missing_signals[]}}|null}``,
  ``face{status: unavailable}``, ``layout{canvas, safe_areas, caption_anchor,
  face_clearance: unknown, occupied[]|null}``.
* sound: ``composition``, ``timeline``, ``speech{takes[{asset_id, status,
  integrated_lufs, loudness_range_lu, true_peak_dbtp, rms_dbfs, peak_risk,
  quiet_percent}], output_quiet{items[...]}}``, ``captions{status}``,
  ``events[{output_ms, duration_ms?, kind: join|caption_cue|speech_phrase|
  visual_beat|visual, source, slot?, label?}]`` (≤200), ``placement_plan{status,
  settings: brand_defaults, advisory, clock: output, hook_ms, cues, skipped,
  missing, commands, smart_mix, blocked, manual_count}`` or ``{status:
  unavailable, reason}``.
"""
from __future__ import annotations

from collections import OrderedDict, deque
from contextlib import nullcontext
import importlib.util
import subprocess
import threading
import time
import weakref
from typing import Any

from . import evidence_helpers as h
from . import production_render
from . import production_tree_store as store
from .domain import Interval
from .media import MediaError
from .media_library import LibraryError
from .pause_evidence import analyze_pause_evidence, energy_profile
from .planner import CUT_PRESETS, propose_segments
from .production_contract import CHILD_STAGE, EVIDENCE_KINDS, LIMITS, STAGES, ProductionError
from .speech_integrity import classify
from .speech_trials import MODES, decode, detections, gaps_from_flags, silero_scores, trial_policy
from .word_alignment import speech_protection
from .word_reconciliation import reconcile

SCHEMA_VERSION = 1
ENGINE = "pausio.evidence-v1"
ARG_KEYS = frozenset({"session", "node_id", "kind"})
# Evidence kind -> stage of the node it is read on (story->cut, cut->look, look->sound).
NODE_STAGE = {kind: stage for stage, kind in CHILD_STAGE.items() if kind}

# Response bounds.
MAX_CANDIDATES = 200
MAX_LISTEN = 24
MAX_MOMENTS = 64
MAX_MOTION = 64
MAX_PHRASES = 200
MAX_CAPTIONS = 200
MAX_EVENTS = 200
MAX_DISAGREEMENTS = 24
MAX_SPANS_PER_CLIP = 48
MAX_SPANS_TOTAL = 512             # protected spans across all clips of one response
MAX_CANDIDATE_BYTES = 80 * 1024   # candidates are kept by priority within this budget
MAX_UNTIMED_PER_CLIP = 8
MAX_QUIET = 64
MIN_QUIET_MS = 250                # shorter projected quiet fragments are clip-edge noise
MAX_OCCUPIED = 32
MAX_IDS = 32
MAX_RESPONSE_BYTES = 192 * 1024   # default json.dumps encoding (the conservative measure)

# Compute bounds per call ("fresh" = not served from the cache).
MAX_FRESH_AUDIO_MS = 600_000      # decode + WebRTC + energy: well under 1 s locally
MAX_FRESH_SILERO_MS = 180_000     # one Silero pass shared by the three thresholds
MAX_CLIP_AUDIO_MS = 600_000       # speech_trials.decode window limit
CALL_BUDGET_S = 20.0
RATE_PER_MINUTE = 12              # MCP evidence reads (like readiness/compare)
CACHE_ENTRIES = 128

SILERO_REVIEW_LEVEL = 50
PROFILE_ORDER = [f"webrtc:{v}" for v in MODES["webrtc"]] + [f"silero:{v}" for v in MODES["silero"]] + ["energy:adaptive"]
CLASS_ORDER = {"safe": 0, "uncertain": 1, "risky": 2}

NOTES = {
    "cut": [
        "Evidenze, non decisioni: nessuna lista di tagli pronta e nessuno split automatico.",
        "Un punteggio VAD basso non prova l'assenza di parlato: ascolta le finestre prima di scegliere tagli incerti.",
        "Mai un nuovo taglio dentro una parola allineata completa; frasi parziali o non allineate restano protette per intero.",
        "raw_ms è il potenziale acustico grezzo; guarded_ms esclude il parlato protetto da ASR (null = protezione non disponibile).",
        "Orologi: start_ms/end_ms sono ms sorgente del take (asset_id); output_* sono ms nel video della storia.",
    ],
    "look": [
        "Evidenze, non decisioni: momenti e punti di movimento sono segnali tecnici letterali, mai giudizi semantici.",
        "Tutti i tempi output_* sono ms nel video composto del taglio; source_ms è il tempo nel take.",
    ],
    "sound": [
        "Evidenze, non decisioni: il piano di piazzamento usa le impostazioni predefinite del brand ed è solo un aiuto.",
        "I livelli audio sono misurati sul take intero (audio-qc), non sul video composto: dopo il render usa get_readiness.",
        "Tutti i tempi output_* sono ms nel video composto del percorso fino alla grafica.",
    ],
}


# ------------------------------------------------------------------ cache

class _Cache:
    """Bounded LRU of per-clip acoustic measurements (deterministic, text included)."""

    def __init__(self, size: int = CACHE_ENTRIES) -> None:
        self.size = size
        self.items: OrderedDict = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            value = self.items.get(key)
            if value is not None:
                self.items.move_to_end(key)
            return value

    def put(self, key, value) -> None:
        with self.lock:
            self.items[key] = value
            self.items.move_to_end(key)
            while len(self.items) > self.size:
                self.items.popitem(last=False)


_STATE_LOCK = threading.Lock()
_CACHES: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_SHARED_CACHE = _Cache()
_QUEUES: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_SHARED_QUEUE: deque = deque()


def _cache(studio: Any) -> _Cache:
    with _STATE_LOCK:
        try:
            return _CACHES.setdefault(studio, _Cache())
        except TypeError:  # not weak-referenceable: one process-wide cache
            return _SHARED_CACHE


def _sliding_limit(queue: deque, count: int) -> None:
    now = time.monotonic()
    while queue and queue[0] <= now - 60:
        queue.popleft()
    if len(queue) >= count:
        raise LibraryError("Limite raggiunto. Riprova tra un minuto.")
    queue.append(now)


def _rate_limit(studio: Any, access: Any) -> None:
    """MCP only: ``RATE_PER_MINUTE`` evidence reads per grant holder; failed reads count too."""
    if access is None:
        return
    queue = getattr(access, "evidence_reads", None)
    if queue is None:
        with _STATE_LOCK:
            try:
                queue = _QUEUES.setdefault(access, deque())
            except TypeError:
                queue = _SHARED_QUEUE
    limit = getattr(access, "limit", None) or _sliding_limit
    lock = getattr(studio, "lock", None)
    with lock if lock is not None else nullcontext():
        try:
            limit(queue, RATE_PER_MINUTE)
        except LibraryError as exc:
            raise ProductionError("rate_limited", "Troppe letture di evidenze: riprova tra un minuto.") from exc


def _silero_available() -> bool:
    return importlib.util.find_spec("silero_vad_lite") is not None


def _webrtc_available() -> bool:
    return importlib.util.find_spec("webrtcvad") is not None


# ----------------------------------------------------------------- inputs

def _parse_args(args: Any, access: Any) -> tuple[str, str, str]:
    if not isinstance(args, dict):
        raise ProductionError("invalid_argument", "È richiesto un oggetto JSON.")
    unknown = sorted(str(k)[:64] for k in args if k not in ARG_KEYS)
    missing = sorted(ARG_KEYS - set(args))
    if unknown or missing:
        details = [{"index": None, "field": k, "message": "campo non ammesso"} for k in unknown[:16]]
        details += [{"index": None, "field": k, "message": "campo obbligatorio"} for k in missing]
        raise ProductionError("invalid_argument", "Servono solo session, node_id e kind.", details=details)
    session, node_id, kind = args["session"], args["node_id"], args["kind"]
    for field, value in (("session", session), ("node_id", node_id)):
        if not isinstance(value, str) or not 1 <= len(value) <= 256:
            raise ProductionError("invalid_argument", f"{field} non valido.",
                                  details=[{"index": None, "field": field, "message": "stringa non vuota (≤256)"}])
    if not isinstance(kind, str) or kind not in EVIDENCE_KINDS:
        raise ProductionError("invalid_argument", "kind deve essere cut, look o sound.",
                              details=[{"index": None, "field": "kind", "message": "cut | look | sound"}])
    if access is not None and getattr(access, "session", None) != session:
        raise ProductionError("forbidden", "Progetto non autorizzato per questo accesso.")
    return session, node_id, kind


def _load_path(lib: Any, session: str, node_id: str, kind: str) -> list[dict]:
    path = store.load_path(lib.db, session, node_id)
    if not path or path[-1].get("node_id") != node_id:
        raise ProductionError("not_found", "Proposta non trovata.")
    stage = path[-1].get("stage")
    if stage != NODE_STAGE[kind]:
        raise ProductionError(
            "stage_order", f"Le evidenze '{kind}' si leggono su una proposta '{NODE_STAGE[kind]}'.",
            details=[{"index": None, "field": "kind",
                      "message": f"nodo di stadio {stage!r}: usa kind={CHILD_STAGE.get(stage)!r}"}])
    if [n.get("stage") for n in path] != list(STAGES[:len(path)]):
        raise ProductionError("stage_order", "Percorso della proposta incoerente.")
    return path


def _clips(node: dict) -> list[dict]:
    """Clips of a stored (already validated) story/cut payload, re-checked defensively."""
    clips = (node.get("payload") or {}).get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= LIMITS["clips_per_node"]:
        raise ProductionError("internal", "Proposta senza clip leggibili.")
    out = []
    for clip in clips:
        if not isinstance(clip, dict):
            raise ProductionError("internal", "Clip della proposta non leggibile.")
        asset, a, b = clip.get("asset_id"), clip.get("start_ms"), clip.get("end_ms")
        speed = clip.get("speed_pct", 100)
        if (not isinstance(asset, str) or type(a) is not int or type(b) is not int or not 0 <= a < b
                or type(speed) is not int or not 50 <= speed <= 400):
            raise ProductionError("internal", "Clip della proposta non leggibile.")
        out.append({"asset_id": asset, "start_ms": a, "end_ms": b, "speed_pct": speed})
    return out


def _authorize(access: Any, assets) -> None:
    check = getattr(access, "check", None) if access is not None else None
    if check is None:
        return
    for asset in sorted(set(assets)):
        try:
            check(asset)
        except LibraryError as exc:
            raise ProductionError("forbidden", "Take non autorizzato per questo accesso.") from exc


class _Context:
    """Per-call state: library, cached take evidence, pending/unavailable reasons."""

    def __init__(self, studio: Any, lib: Any, session: str, text: bool) -> None:
        self.studio, self.lib, self.session, self.text = studio, lib, session, text
        self.takes = {t["asset_id"]: t for t in lib.list_media(session)}
        self.deadline = time.monotonic() + CALL_BUDGET_S
        self.cache = _cache(studio)
        self._evidence: dict[str, dict] = {}
        self.pending: dict[str, dict] = {}
        self.unavailable: dict[str, dict] = {}
        self.deferred_clips: set[int] = set()

    # Reasons are aggregated by code with bounded id lists.
    def _note(self, bucket: dict, code: str, message: str, action: str | None, asset: str | None,
              clip: int | None) -> None:
        row = bucket.setdefault(code, {"code": code, "message": message})
        if action:
            row["action"] = action
        for key, value in (("asset_ids", asset), ("clip_indexes", clip)):
            if value is None:
                continue
            items = row.setdefault(key, [])
            if value not in items and len(items) < MAX_IDS:
                items.append(value)

    def defer(self, code, message, *, action=None, asset=None, clip=None) -> None:
        self._note(self.pending, code, message, action, asset, clip)
        if clip is not None:
            self.deferred_clips.add(clip)

    def missing(self, code, message, *, action=None, asset=None, clip=None) -> None:
        self._note(self.unavailable, code, message, action, asset, clip)

    def evidence(self, asset: str) -> dict:
        """Cached transcript / audio-qc of one take; corrupt caches are absent, never inferred."""
        if asset in self._evidence:
            return self._evidence[asset]
        take = self.takes.get(asset)
        row = {"transcript": None, "transcript_key": None, "transcript_bytes": None, "audio_qc": None,
               "phrases": None}
        for record in (take or {}).get("derived", ()):
            if not record.get("present"):
                continue
            try:
                if record["kind"] == "transcript" and row["transcript"] is None:
                    row["transcript"] = self.lib.transcript(self.session, asset, record["cache_key"])
                    row["transcript_key"] = record["cache_key"]
                    row["transcript_bytes"] = record.get("size_bytes")
                elif record["kind"] == "audio-qc" and row["audio_qc"] is None:
                    row["audio_qc"] = self.lib.audio_qc(self.session, asset, record["cache_key"])
            except (LibraryError, OSError, ValueError, KeyError, TypeError):
                continue
        if take is not None and row["transcript"] is not None:
            row["phrases"] = h.phrases(row["transcript"], take["metadata"]["duration_ms"])
        self._evidence[asset] = row
        return row

    def phrases_by_asset(self, rows: list[dict], *, purpose: str) -> dict[str, list[dict]]:
        out = {}
        for asset in dict.fromkeys(r["asset_id"] for r in rows):
            take = self.takes.get(asset)
            if take is None or not take["metadata"].get("has_audio"):
                out[asset] = []
                continue
            phrases = self.evidence(asset)["phrases"]
            if phrases is None:
                self.defer("transcript_missing", f"Trascrizione assente: {purpose} incompleti.",
                           action="pausio_prepare_takes", asset=asset)
            out[asset] = phrases or []
        return out

    def original(self, asset: str):
        """Hash-verified original (verification cached by the Studio when available)."""
        verify = getattr(self.studio, "_verify_cached", None)
        if verify is None:
            return self.lib.original(self.session, asset)
        row = self.lib._asset(self.session, asset)
        return verify(self.lib, self.lib._original_path(row), row["size_bytes"], asset)


# ------------------------------------------------------------- cut: measure

def _energy_gaps(profile: dict) -> list[Interval]:
    """Adaptive-level fallback gaps (≥350 ms between louder frames). Level, not speech."""
    threshold = profile["quiet_threshold_db"]
    if threshold is None:
        return []
    return gaps_from_flags([value > threshold for value in profile["frames"]], profile["step_ms"])


def measure_clip(pcm: bytes, a: int, b: int, duration: int, transcript: dict | None, *,
                 webrtc: bool, silero: bool) -> dict:
    """Acoustic + ASR evidence for one source window ``[a, b)`` of a take.

    ``pcm`` is 16 kHz mono s16le starting at ``a``. Pure given its inputs (the
    optional VAD libraries aside); everything returned is in source ms and
    JSON-ready. Word text is kept here and stripped by the caller without the
    text grant.
    """
    protection = speech_protection(duration, transcript)
    phrase_rows = h.phrases(transcript, duration) if transcript is not None else None
    profiles: dict[str, list[Interval]] = {}
    engines = {"webrtc": "not_run", "silero": "not_run", "energy": "not_used"}
    scores = None
    if webrtc:
        try:
            for level, gaps in detections(pcm, "webrtc", list(MODES["webrtc"])):
                profiles[f"webrtc:{level}"] = gaps
            engines["webrtc"] = "used"
        except ImportError:
            profiles = {}
            engines["webrtc"] = "failed"
    if silero:
        try:
            scores = silero_scores(pcm)
            for level, gaps in detections(pcm, "silero", list(MODES["silero"]), scores=scores):
                profiles[f"silero:{level}"] = gaps
            engines["silero"] = "used"
        except (ImportError, ValueError):
            scores = None
            engines["silero"] = "failed"
            profiles = {k: v for k, v in profiles.items() if not k.startswith("silero:")}
    if not profiles:
        profiles["energy:adaptive"] = _energy_gaps(energy_profile(pcm))
        engines["energy"] = "fallback"

    vad_map: dict[str, list[Interval]] = {}
    for engine in ("webrtc", "silero", "energy"):
        names = [n for n in profiles if n.startswith(engine + ":")]
        if names:
            spans = h.merge_spans([(a + g.start_ms, a + g.end_ms) for n in names for g in profiles[n]])
            vad_map[engine] = [Interval(x, y) for x, y in spans]
    report = analyze_pause_evidence(pcm, duration_ms=duration, transcript=transcript, vad_gaps_by_engine=vad_map,
                                    silero_scores=scores, max_candidates=10_000, window=(a, b),
                                    strict_asr_gaps=True)
    known = bool(protection.intervals)

    rows, review = [], None
    for name in sorted(profiles, key=PROFILE_ORDER.index):
        gaps = profiles[name]
        row = {"profile": name, "gaps": len(gaps), "longest_ms": max((g.duration_ms for g in gaps), default=0),
               "raw_ms": sum(g.duration_ms for g in gaps), "guarded_ms": None, "protected_count": None,
               "potential_ms": {}, "guarded_potential_ms": None}
        for preset in CUT_PRESETS:
            kept = propose_segments(b - a, gaps, trial_policy(preset))
            row["potential_ms"][preset] = (b - a) - sum(k.duration_ms for k in kept)
        if known:
            safe, touched = protection.safe_gaps(gaps, start=a, end=b)
            row.update(guarded_ms=sum(s.duration_ms for s in safe), protected_count=touched,
                       guarded_potential_ms={})
            for preset in CUT_PRESETS:
                kept = propose_segments(b - a, safe, trial_policy(preset))
                row["guarded_potential_ms"][preset] = (b - a) - sum(k.duration_ms for k in kept)
        if name.startswith("silero:") and scores is not None:
            rec = reconcile(gaps, scores, protection, start=a, end=b, source_duration=duration)
            row.update(silero_conflicts=rec["conflicts"], silero_review_count=rec["review_count"])
            if name == f"silero:{SILERO_REVIEW_LEVEL}":
                review = rec
        rows.append(row)

    candidates = []
    for c in report["candidates"]:
        s, e = c["start_ms"], c["end_ms"]
        overlap = {}
        for name, gaps in profiles.items():
            ms = sum(max(0, min(e, a + g.end_ms) - max(s, a + g.start_ms)) for g in gaps)
            if ms:
                overlap[name] = ms
        classification, reasons = c["classification"], list(c["reasons"])
        if classification == "safe" and not known:
            # No ASR clocks: a quiet VAD gap alone never proves absence of speech.
            classification = "uncertain"
            reasons.append("no_word_protection")
        candidates.append({
            "start_ms": s, "end_ms": e, "duration_ms": c["duration_ms"],
            "unprotected_ms": c["unprotected_ms"] if known else None,
            "classification": classification, "reasons": reasons, "sources": list(c["sources"]),
            "profiles": dict(sorted(overlap.items(), key=lambda kv: PROFILE_ORDER.index(kv[0]))),
            "touches_protection": c["touches_protection"], "sentence_boundary": c["sentence_boundary"],
            "clause_boundary": c["clause_boundary"], "silero_mean_pct": c["silero_mean_pct"],
            "quiet_ratio": c["energy"]["quiet_ratio"],
            "listen": c["listen"], "guards": h.guards_around(protection, s, e) if known else None,
            "left_word": c["left_word"] or None, "right_word": c["right_word"] or None,
            "punctuation": c["punctuation"] or None,
        })
    candidates.sort(key=lambda c: (c["start_ms"], c["end_ms"]))

    words, lanes = h.word_lanes(phrase_rows or [])
    edges = {}
    for edge, t in (("start", a), ("end", b)):
        if t in (0, duration):
            edges[edge] = {"source_ms": t, "status": "ok", "reason": "take_boundary",
                           "nearest_word_boundary_ms": None, "inside_word": False}
            continue
        status, _, near, inside, reason = classify(t, words, lanes)
        edges[edge] = {"source_ms": t, "status": status,
                       "reason": "no_transcript" if transcript is None else reason,
                       "nearest_word_boundary_ms": near, "inside_word": inside}

    overlapping = [p for p in (phrase_rows or []) if p["start_ms"] < b and p["end_ms"] > a]
    aligned = sum(1 for p in overlapping if p["words"])
    if transcript is None:
        mode = "unavailable"
    elif not overlapping:
        mode = "no_phrases"
    else:
        mode = "word" if aligned == len(overlapping) else "segment" if not aligned else "mixed"
    coverage, holes = h.alignment_coverage(a, b, phrase_rows)
    vad = {"webrtc", "silero"}
    return {
        "engines": engines,
        "energy": report["energy"],
        "alignment": {
            "transcript": "present" if transcript is not None else "missing",
            "mode": mode,
            "phrases": len(overlapping), "aligned_phrases": aligned,
            "coverage_pct": coverage,
            "untimed": [{"start_ms": x, "end_ms": y} for x, y in holes[:MAX_UNTIMED_PER_CLIP]],
        },
        "protected": h.clip_protection(protection, a, b),
        "edges": edges,
        "profiles": rows,
        "candidates": candidates,
        "silero_review": review,
        "disagreements": {
            "vad_over_protected": sum(1 for c in candidates if vad & set(c["sources"]) and c["touches_protection"]),
            "asr_only": sum(1 for c in candidates if "asr" in c["sources"] and not vad & set(c["sources"])),
        },
        "anomalies": [{k: x[k] for k in ("code", "severity", "message")} for x in report["anomalies"]],
    }


def _measure_cached(ctx: _Context, row: dict, budget: dict, silero_ok: bool, webrtc_ok: bool) -> dict | None:
    """Cached measurement or a fresh one within the budget; ``None`` means deferred/unavailable."""
    asset, a, b, index = row["asset_id"], row["start_ms"], row["end_ms"], row["index"]
    take = ctx.takes[asset]
    ev = ctx.evidence(asset)
    base = (ENGINE, ctx.session, asset, a, b, ev["transcript_key"], ev["transcript_bytes"], webrtc_ok)
    cached = ctx.cache.get(base + ("full" if silero_ok else "webrtc",))
    if cached is not None:
        return cached
    length = b - a
    if length > MAX_CLIP_AUDIO_MS:
        ctx.missing("clip_too_long", "Clip oltre 10 minuti: analisi acustica non eseguita.", clip=index)
        return None
    partial = ctx.cache.get(base + ("partial",)) if silero_ok else None
    # The first fresh clip of a call always runs (≤ MAX_CLIP_AUDIO_MS), so
    # repeated calls make progress even when one clip exceeds a budget.
    over = ((budget["audio"] and budget["audio"] + length > MAX_FRESH_AUDIO_MS)
            or time.monotonic() > ctx.deadline)
    use_silero = silero_ok and not over and (
        not budget["silero"] or budget["silero"] + length <= MAX_FRESH_SILERO_MS)
    if partial is not None and not use_silero:
        ctx.defer("silero_budget", "Silero rinviato per limite di calcolo: richiama get_evidence.", clip=index)
        return partial
    if over:
        ctx.defer("analysis_budget", "Analisi acustica rinviata per limite di calcolo: richiama get_evidence "
                                     "(i risultati già calcolati restano in cache).", clip=index)
        return None
    try:
        pcm = decode(ctx.original(asset), a, b)
    except LibraryError:
        ctx.missing("take_unverified", "Take non verificabile (hash o file mancante).", asset=asset, clip=index)
        return None
    except (MediaError, OSError, ValueError, subprocess.SubprocessError):
        ctx.missing("decode_failed", "Audio della clip non decodificabile.", asset=asset, clip=index)
        return None
    result = measure_clip(pcm, a, b, take["metadata"]["duration_ms"], ev["transcript"],
                          webrtc=webrtc_ok, silero=use_silero)
    budget["audio"] += length
    if use_silero:
        budget["silero"] += length
    if silero_ok and result["engines"]["silero"] != "used":
        # Budget skip or runtime failure: keep it as partial, retry Silero later.
        ctx.cache.put(base + ("partial",), result)
        ctx.defer("silero_budget", "Silero rinviato o non riuscito: richiama get_evidence.", clip=index)
    else:
        ctx.cache.put(base + ("full" if silero_ok else "webrtc",), result)
    return result


# -------------------------------------------------------------- cut: report

def _by_priority(candidates: list[dict], cap: int, max_bytes: float) -> list[dict]:
    """Best ``cap`` candidates within ``max_bytes`` (safe, then uncertain, then risky;
    longest first), returned in story order. Deterministic."""
    keep, used = [], 0
    for c in sorted(candidates, key=lambda c: (CLASS_ORDER[c["classification"]], -c["duration_ms"],
                                               c["clip_index"], c["start_ms"])):
        size = h.json_size(c)
        if len(keep) >= cap or used + size > max_bytes:
            break
        keep.append(c)
        used += size
    return sorted(keep, key=lambda c: (c["clip_index"], c["start_ms"]))


def _strip_candidate(c: dict, text: bool) -> dict:
    if text:
        return c
    return {k: v for k, v in c.items() if k not in ("left_word", "right_word", "punctuation")}


def _cut(ctx: _Context, path: list[dict]) -> dict:
    story = path[-1]
    rows = h.output_map(_clips(story))
    silero_ok, webrtc_ok = _silero_available(), _webrtc_available()
    budget = {"audio": 0, "silero": 0}
    clips_out, candidates, listen, disagreements = [], [], [], []
    totals: dict[str, dict] = {}
    engines_used = {"webrtc": set(), "silero": set(), "energy": set()}
    edge_counts = dict.fromkeys(("ok", "tight", "clipped", "unknown"), 0)
    class_counts = dict.fromkeys(CLASS_ORDER, 0)
    # Listening priority: risky story joins, Silero boundary reviews, unverified
    # joins, then uncertain pauses and VAD gaps over protected speech.
    edge_windows, silero_windows, unknown_windows = [], [], []
    span_budget = MAX_SPANS_TOTAL
    assets_of: dict[str, str] = {}
    for row in rows:
        asset, index = row["asset_id"], row["index"]
        prev = rows[index - 1] if index else None
        nxt = rows[index + 1] if index + 1 < len(rows) else None
        out = {"index": index, "asset_id": asset,
               "source": {"start_ms": row["start_ms"], "end_ms": row["end_ms"]},
               "output": {"start_ms": row["output_start_ms"], "end_ms": row["output_end_ms"]},
               "speed_pct": row["speed_pct"], "status": "analyzed", "reason": None}
        take = ctx.takes.get(asset)
        if take is None:
            out.update(status="unavailable", reason="take_missing")
            ctx.missing("take_missing", "Take non più presente nel progetto.", asset=asset, clip=index)
            clips_out.append(out)
            continue
        duration = take["metadata"]["duration_ms"]
        if row["end_ms"] > duration:
            out.update(status="unavailable", reason="clip_out_of_bounds")
            ctx.missing("clip_out_of_bounds", "Clip oltre la durata del take.", asset=asset, clip=index)
            clips_out.append(out)
            continue
        if not take["metadata"].get("has_audio"):
            out.update(status="no_audio", reason="take_has_no_audio")
            clips_out.append(out)
            continue
        ev = ctx.evidence(asset)
        if ev["transcript"] is None:
            ctx.defer("transcript_missing", "Trascrizione assente: nessuna parola protetta, nessuna pausa "
                                            "classificata sicura.", action="pausio_prepare_takes", asset=asset)
        m = _measure_cached(ctx, row, budget, silero_ok, webrtc_ok)
        if m is None:
            out.update(status="pending" if index in ctx.deferred_clips else "unavailable", reason="not_analyzed")
            clips_out.append(out)
            continue
        if silero_ok and m["engines"]["silero"] != "used":
            out["status"] = "partial"
        for engine, state in m["engines"].items():
            engines_used[engine].add(state)

        edges = []
        for edge, neighbour, at in (("start", prev, row["output_start_ms"]), ("end", nxt, row["output_end_ms"])):
            e = dict(m["edges"][edge])
            t = e["source_ms"]
            if neighbour is not None and neighbour["asset_id"] == asset and \
                    neighbour["end_ms" if edge == "start" else "start_ms"] == t:
                e.update(status="ok", reason="continuous", nearest_word_boundary_ms=None, inside_word=False)
            edge_counts[e["status"]] += 1
            edges.append({"edge": edge, "source_ms": t, "output_ms": at, **{k: e[k] for k in (
                "status", "reason", "nearest_word_boundary_ms", "inside_word")}})
            if e["status"] in ("clipped", "tight", "unknown") and e["reason"] not in ("continuous", "take_boundary"):
                lo, hi = h.listen_window(t, t, duration)
                target = edge_windows if e["status"] != "unknown" else unknown_windows
                target.append({"asset_id": asset, "start_ms": lo, "end_ms": hi, "reason": f"edge_{e['status']}",
                               "ref": f"clip:{index}:{edge}"})

        prot = m["protected"]
        shown = prot["spans"][:min(MAX_SPANS_PER_CLIP, span_budget)]
        span_budget -= len(shown)
        out.update({
            "alignment": m["alignment"],
            "protected": {"words": prot["words"], "spans": shown, "spans_omitted": len(prot["spans"]) - len(shown),
                          "head_free_ms": prot["head_free_ms"], "tail_free_ms": prot["tail_free_ms"]},
            "edges": edges,
            "energy": m["energy"],
            "profiles": {p["profile"]: {k: p[k] for k in ("gaps", "raw_ms", "guarded_ms", "silero_conflicts")
                                        if k in p} for p in m["profiles"]},
            "disagreements": dict(m["disagreements"], silero=None if m["silero_review"] is None else {
                "level": SILERO_REVIEW_LEVEL, **{k: m["silero_review"][k] for k in (
                    "conflicts", "review_count", "review_ms", "reasons")}}),
            "candidates": {c: sum(1 for x in m["candidates"] if x["classification"] == c) for c in CLASS_ORDER},
            "anomalies": [x["code"] for x in m["anomalies"]],
        })
        for name, count in out["candidates"].items():
            class_counts[name] += count
        clips_out.append(out)

        for p in m["profiles"]:
            t = totals.setdefault(p["profile"], {"profile": p["profile"], "clips": 0, "gaps": 0, "raw_ms": 0,
                                                 "guarded_ms": 0, "guarded_unknown_clips": 0,
                                                 "potential_ms": dict.fromkeys(CUT_PRESETS, 0),
                                                 "guarded_potential_ms": dict.fromkeys(CUT_PRESETS, 0)})
            t["clips"] += 1
            t["gaps"] += p["gaps"]
            t["raw_ms"] += p["raw_ms"]
            for preset in CUT_PRESETS:
                t["potential_ms"][preset] += p["potential_ms"][preset]
            if p["guarded_ms"] is None:
                t["guarded_unknown_clips"] += 1
            else:
                t["guarded_ms"] += p["guarded_ms"]
                for preset in CUT_PRESETS:
                    t["guarded_potential_ms"][preset] += p["guarded_potential_ms"][preset]

        for c in m["candidates"]:
            item = {"id": f"{index}:{c['start_ms']}", "clip_index": index,
                    "output_start_ms": h.to_output(row, c["start_ms"]),
                    "output_end_ms": h.to_output(row, c["end_ms"]), **_strip_candidate(c, ctx.text)}
            candidates.append(item)
            assets_of[item["id"]] = asset
        review = m["silero_review"]
        if review is not None:
            for d in review["details"]:
                disagreements.append({"clip_index": index, "asset_id": asset, "level": SILERO_REVIEW_LEVEL, **d})
                if d.get("candidate"):
                    silero_windows.append({"asset_id": asset, "start_ms": d["listen"]["start_ms"],
                                           "end_ms": d["listen"]["start_ms"] + d["listen"]["duration_ms"],
                                           "reason": "silero_boundary_review",
                                           "ref": f"clip:{index}:{d['gap_start_ms']}"})

    for c in sorted(candidates, key=lambda c: (-c["duration_ms"], c["clip_index"], c["start_ms"])):
        if c["classification"] == "uncertain" or (c["touches_protection"] and {"webrtc", "silero"} & set(c["sources"])):
            listen.append({"asset_id": assets_of[c["id"]], "start_ms": c["listen"]["start_ms"],
                           "end_ms": c["listen"]["start_ms"] + c["listen"]["duration_ms"],
                           "reason": "uncertain_pause" if c["classification"] == "uncertain" else "vad_over_protected",
                           "ref": c["id"]})
    windows = h.merge_listening(edge_windows + silero_windows + unknown_windows + listen, MAX_LISTEN)

    total = len(candidates)
    candidates = _by_priority(candidates, MAX_CANDIDATES, MAX_CANDIDATE_BYTES)
    disagreements.sort(key=lambda d: (d.get("candidate") is None, d["clip_index"], d["gap_start_ms"]))

    profiles = []
    for name in PROFILE_ORDER:
        t = totals.get(name)
        if t is None:
            continue
        if t["guarded_unknown_clips"] == t["clips"]:
            t["guarded_ms"] = None
            t["guarded_potential_ms"] = None
        engine, level = name.split(":")
        profiles.append({"engine": engine, "level": int(level) if level.isdigit() else level, **t})

    def engine_state(engine: str) -> str:
        """used | partial (some clips pending) | failed | not_installed | not_run; energy: fallback | not_used."""
        states = engines_used[engine]
        if engine == "energy":
            return "fallback" if "fallback" in states else "not_used"
        if not (webrtc_ok if engine == "webrtc" else silero_ok):
            return "not_installed"
        if not states:
            return "not_run"
        if states == {"used"}:
            return "used"
        return "partial" if "used" in states or "not_run" in states else "failed"

    if not silero_ok:
        ctx.missing("silero_not_installed", "Silero non installato (extra 'silero'): profili solo WebRTC.")
    return {
        "engines": {e: engine_state(e) for e in ("webrtc", "silero", "energy")},
        "presets": list(CUT_PRESETS),
        "totals": {
            "story_duration_ms": rows[-1]["output_end_ms"],
            "clips": len(rows),
            "analyzed_clips": sum(1 for c in clips_out if c["status"] in ("analyzed", "partial")),
            "candidates": class_counts, "edges": edge_counts, "profiles": profiles,
        },
        "clips": clips_out,
        "candidates": candidates,
        "candidates_omitted": total - len(candidates),
        "disagreements": disagreements[:MAX_DISAGREEMENTS],
        "disagreements_omitted": max(0, len(disagreements) - MAX_DISAGREEMENTS),
        "listening_windows": windows,
    }


# ------------------------------------------------------- look/sound shared

def _compose(ctx: _Context, path: list[dict]) -> tuple[Any, dict]:
    """Compose the path through track B; degrade to an explicit unavailable state."""
    try:
        tape, digest = production_render.compose_tape(ctx.studio, ctx.lib, ctx.session, path)
    except ProductionError as exc:
        code = "composition_unavailable" if exc.code == "not_implemented" else "composition_failed"
        return None, {"status": "unavailable", "reason": code, "detail": exc.code}
    except (LibraryError, ValueError, KeyError, TypeError):
        return None, {"status": "unavailable", "reason": "composition_failed", "detail": "internal"}
    if not getattr(tape, "is_multi_source", False):
        return None, {"status": "unavailable", "reason": "composition_failed", "detail": "not_multi_source"}
    return tape, {"status": "composed", "digest": digest if isinstance(digest, str) else None}


def _tape_rows(tape: Any) -> list[dict]:
    from .project_commands import multi_output_clips
    return [{"index": i, "clip_id": c["clip_id"], "asset_id": c["source"]["sha256"], "start_ms": c["start_ms"],
             "end_ms": c["end_ms"], "speed_pct": c.get("speed_pct", 100), "output_start_ms": c["output_start_ms"],
             "output_end_ms": c["output_end_ms"]} for i, c in enumerate(multi_output_clips(tape))]


def _timeline(rows: list[dict], tape: Any) -> dict:
    """Output map of the path. ``duration_ms`` ends with the last clip; a brand
    outro card (composed paths only) follows it for ``outro_tail_ms``."""
    out = {"clock_source": "composed" if tape is not None else "payload",
           "duration_ms": rows[-1]["output_end_ms"] if rows else 0,
           "clips": [{k: r[k] for k in ("index", "clip_id", "asset_id", "start_ms", "end_ms", "speed_pct",
                                         "output_start_ms", "output_end_ms") if k in r} for r in rows],
           "joins": h.joins(rows)}
    if tape is not None:
        from .brand_outro import tail_ms
        out["outro_tail_ms"] = int(tail_ms(tape))
    return out


def _locate(rows: list[dict], output_ms: int) -> dict | None:
    for row in rows:
        if row["output_start_ms"] <= output_ms < row["output_end_ms"]:
            return row
    return None


def _phrases_out(cues: list[dict], text: bool) -> dict:
    items = []
    for c in cues[:MAX_PHRASES]:
        item = {k: c[k] for k in ("output_start_ms", "output_end_ms", "clip_index", "aligned", "partial", "words")}
        if text:
            item["text"] = c["text"]
        items.append(item)
    return {"source": "asr_transcript", "items": items, "omitted": max(0, len(cues) - MAX_PHRASES)}


def _captions(tape: Any, rows: list[dict], text: bool) -> tuple[dict, list[dict]]:
    """Composed caption cues (output clock) and the internal cue list for moments."""
    from .project_commands import multi_output_captions
    cues = []
    for cue in multi_output_captions(tape):
        row = _locate(rows, cue["start_ms"])
        source = None
        if row is not None:
            source = row["start_ms"] + round((cue["start_ms"] - row["output_start_ms"]) * row["speed_pct"] / 100)
        cues.append({"id": cue.get("id"), "output_start_ms": cue["start_ms"], "output_end_ms": cue["end_ms"],
                     "words": len(cue.get("words") or ()) or None, "text": h.clean_text(cue.get("text")),
                     "clip_index": row["index"] if row else None, "asset_id": row["asset_id"] if row else None,
                     "clip_id": row.get("clip_id") if row else None, "source_start_ms": source})
    cues.sort(key=lambda c: (c["output_start_ms"], c["output_end_ms"]))
    items = []
    for c in cues[:MAX_CAPTIONS]:
        item = {k: c[k] for k in ("id", "output_start_ms", "output_end_ms", "words", "clip_index")}
        if text:
            item["text"] = c["text"]
        items.append(item)
    status = "composed" if cues else "none"
    return {"status": status, "items": items, "omitted": max(0, len(cues) - MAX_CAPTIONS)}, cues


# ------------------------------------------------------------------ look

def _look(ctx: _Context, path: list[dict]) -> dict:
    payload_rows = h.output_map(_clips(path[-1]))
    tape, composition = _compose(ctx, path)
    rows = _tape_rows(tape) if tape is not None else payload_rows
    if tape is None:
        ctx.missing(composition["reason"], "Composizione del percorso non disponibile: niente sottotitoli "
                                           "composti, suggerimenti di movimento né ingombri.")
    phrases = ctx.phrases_by_asset(rows, purpose="frasi e momenti chiave")
    phrase_cues = h.phrase_cues(rows, phrases)
    captions, caption_cues = (_captions(tape, rows, ctx.text) if tape is not None
                              else ({"status": "unavailable", "items": [], "omitted": 0}, []))

    text_cues = caption_cues if caption_cues else phrase_cues
    moments = h.literal_moments(text_cues)
    by_index = {r["index"]: r for r in rows}
    moment_items = []
    for m in moments[:MAX_MOMENTS]:
        item = {k: m[k] for k in ("kind", "score_0_100", "output_start_ms", "output_end_ms", "clip_index",
                                  "asset_id", "source_ms")}
        clip = by_index.get(m["clip_index"])
        if clip is not None and "clip_id" in clip:
            item["clip_id"] = clip["clip_id"]
        if ctx.text:
            item["quote"] = m["quote"]
        moment_items.append(item)

    points = h.motion_points(rows, phrases)
    motion = {"points": points[:MAX_MOTION], "omitted": max(0, len(points) - MAX_MOTION),
              "rules": h.motion_rules(), "suggestions": None}
    if tape is not None:
        from .visual_fx_auto import propose_montage_visual_fx
        suggestions = {}
        for preset in h.MOTION_PROFILES:
            try:
                plan = propose_montage_visual_fx(tape, preset)
            except (ValueError, KeyError, TypeError):
                continue
            suggestions[preset] = {"advisory": True, "candidates": plan["candidates"],
                                   "missing_signals": plan["missing_signals"]}
        motion["suggestions"] = suggestions

    return {
        "composition": composition,
        "timeline": _timeline(rows, tape),
        "phrases": _phrases_out(phrase_cues, ctx.text),
        "captions": captions,
        "moments": {"text_source": "captions" if caption_cues else "asr_transcript", "items": moment_items,
                    "omitted": max(0, len(moments) - MAX_MOMENTS)},
        "motion": motion,
        "face": {"status": "unavailable", "reason": "not_cached",
                 "message": "Inquadratura non in cache: usa pausio_analyze_montage_face su una proposta.",
                 "action": "pausio_analyze_montage_face"},
        "layout": _layout(tape),
    }


def _layout(tape: Any) -> dict:
    from . import montage_layout
    from .captions import default_caption_config
    try:
        config = (default_caption_config() if tape is None
                  else tape.view.caption_config or default_caption_config(tape.view.caption_style))
    except ValueError:
        config = {}
    out = {"canvas": list(montage_layout.CANVAS), "safe_area_profile": montage_layout.SAFE_AREA_PROFILE,
           "safe_areas": {k: list(v) for k, v in montage_layout.SAFE_AREAS.items()},
           "caption_anchor": {k: config.get(k) for k in ("x_pct", "y_pct", "font_size") if k in config},
           "geometry": "estimated", "face_clearance": "unknown", "occupied": None}
    if tape is not None:
        try:
            rows, unknown = montage_layout.elements(tape)
        except (ValueError, KeyError, TypeError):
            return out
        occupied = [{"kind": r["kind"], "id": r["id"], "output_start_ms": r["start"], "output_end_ms": r["end"],
                     "rect": [round(v) for v in r["rect"]], "geometry": r["geometry"]}
                    for r in sorted(rows, key=lambda r: (r["start"], r["kind"], r["id"]))]
        out["occupied"] = occupied[:MAX_OCCUPIED]
        out["occupied_omitted"] = max(0, len(occupied) - MAX_OCCUPIED)
        out["unknown_elements"] = len(unknown)
    return out


# ------------------------------------------------------------------ sound

def _speech_levels(ctx: _Context, rows: list[dict]) -> dict:
    takes, quiet = [], []
    for asset in dict.fromkeys(r["asset_id"] for r in rows):
        take = ctx.takes.get(asset)
        if take is None or not take["metadata"].get("has_audio"):
            takes.append({"asset_id": asset, "status": "no_audio" if take else "take_missing"})
            continue
        qc = ctx.evidence(asset)["audio_qc"]
        if qc is None:
            ctx.defer("audio_qc_missing", "Controllo audio assente: livelli e silenzi non misurati.",
                      action="pausio_prepare_takes", asset=asset)
            takes.append({"asset_id": asset, "status": "missing"})
            continue
        takes.append({"asset_id": asset, "status": "measured", "clock": "take",
                      **{k: qc.get(k) for k in ("integrated_lufs", "loudness_range_lu", "true_peak_dbtp",
                                                "rms_dbfs", "peak_risk", "quiet_percent")}})
        spans = [(int(i["start_ms"]), int(i["end_ms"])) for i in qc.get("quiet_intervals", ())
                 if isinstance(i, dict) and type(i.get("start_ms")) is int and type(i.get("end_ms")) is int]
        quiet += [q for q in h.project_spans(rows, asset, spans)
                  if q["output_end_ms"] - q["output_start_ms"] >= MIN_QUIET_MS]
    quiet.sort(key=lambda r: (r["output_start_ms"], r["output_end_ms"]))
    return {"takes": takes, "output_quiet": {"threshold_db": -35, "min_ms": MIN_QUIET_MS, "items": quiet[:MAX_QUIET],
                                             "omitted": max(0, len(quiet) - MAX_QUIET)}}


def _beats(look: dict, text: bool) -> list[dict]:
    out = []
    for beat in (look.get("payload") or {}).get("visual_beats") or ():
        if not isinstance(beat, dict):
            continue
        start, duration = beat.get("output_start_ms"), beat.get("duration_ms")
        if type(start) is not int or type(duration) is not int or start < 0 or duration <= 0:
            continue
        item = {"output_ms": start, "duration_ms": duration, "kind": "visual_beat", "source": "look_payload",
                "beat_kind": h.clean_text(beat.get("kind"), 40)}
        if text:
            item["label"] = h.clean_text(beat.get("label"), 80)
        out.append(item)
    return out


def _sound(ctx: _Context, path: list[dict]) -> dict:
    look = path[-1]
    payload_rows = h.output_map(_clips(path[-2]))
    tape, composition = _compose(ctx, path)
    rows = _tape_rows(tape) if tape is not None else payload_rows
    if tape is None:
        ctx.missing(composition["reason"], "Composizione del percorso non disponibile: niente eventi visivi "
                                           "composti né piano di piazzamento.")
    events = [{"output_ms": j["output_ms"], "kind": "join", "source": "timeline",
               "take_change": j["take_change"]} for j in h.joins(rows)]
    captions, caption_cues = ({"status": "unavailable"}, []) if tape is None else _captions(tape, rows, False)
    if caption_cues:
        events += [{"output_ms": c["output_start_ms"], "duration_ms": c["output_end_ms"] - c["output_start_ms"],
                    "kind": "caption_cue", "source": "composed"} for c in caption_cues]
    else:
        cues = h.phrase_cues(rows, ctx.phrases_by_asset(rows, purpose="eventi del parlato"))
        events += [{"output_ms": c["output_start_ms"], "duration_ms": c["output_end_ms"] - c["output_start_ms"],
                    "kind": "speech_phrase", "source": "asr_transcript"} for c in cues]
    events += _beats(look, ctx.text)
    plan = {"status": "unavailable", "reason": composition.get("reason")}
    if tape is not None:
        from .sound_director import _events
        by_id = {r["clip_id"]: r for r in rows}
        clips = {cid: {"clip_id": cid, "start_ms": r["start_ms"], "end_ms": r["end_ms"], "speed_pct": r["speed_pct"],
                       "output_start_ms": r["output_start_ms"], "output_end_ms": r["output_end_ms"]}
                 for cid, r in by_id.items()}
        try:
            visual = sorted(_events(tape.view, clips))
        except (KeyError, ValueError, TypeError):
            visual = []
            ctx.missing("visual_events_failed", "Eventi visivi composti non leggibili.")
        events += [{"output_ms": at, "kind": "visual", "label": str(label)[:40], "slot": slot, "source": "composed"}
                   for at, slot, label in visual]
        plan = _placement(ctx, tape)
    events.sort(key=lambda e: (e["output_ms"], e["kind"]))
    return {
        "composition": composition,
        "timeline": _timeline(rows, tape),
        "speech": _speech_levels(ctx, rows),
        "captions": {"status": captions.get("status", "unavailable")},
        "events": events[:MAX_EVENTS],
        "events_omitted": max(0, len(events) - MAX_EVENTS),
        "placement_plan": plan,
    }


def _placement(ctx: _Context, tape: Any) -> dict:
    """Read-only ``sound_director`` plan with the brand defaults (Director placement aid)."""
    from . import sound_director, sound_library, sound_profile
    try:
        profile = {"settings": sound_profile.defaults(), "outro": "A", "version": 0}
        plan = sound_director.plan(tape, profile, sound_library.shared_catalog(ctx.lib))
    except LibraryError as exc:
        return {"status": "unavailable", "reason": "plan_rejected", "message": str(exc)[:200]}
    except (ValueError, KeyError, TypeError, OSError):
        return {"status": "unavailable", "reason": "plan_failed"}
    return {"status": "available", "settings": "brand_defaults", "advisory": True, "clock": "output",
            **{k: plan[k] for k in ("hook_ms", "cues", "skipped", "missing", "commands", "smart_mix",
                                    "blocked", "manual_count")}}


# ------------------------------------------------------------------ entry

def _bound(result: dict) -> dict:
    """Last-resort size guard (the per-list caps normally suffice): halve the
    longest evidence list, by priority for pause candidates, keeping the
    ``*omitted`` counters exact; finally drop per-clip span/profile detail."""
    lists = [(result, "candidates", "candidates_omitted"), (result, "disagreements", "disagreements_omitted"),
             (result, "events", "events_omitted")]
    lists += [(result[k], "items", "omitted") for k in ("phrases", "captions", "moments")
              if isinstance(result.get(k), dict)]
    if isinstance(result.get("motion"), dict):
        lists.append((result["motion"], "points", "omitted"))
    while h.json_size(result) > MAX_RESPONSE_BYTES:
        result["truncated"] = True
        holder, key, counter = max(lists, key=lambda t: len(t[0].get(t[1]) or ()))
        items = holder.get(key) or []
        if len(items) < 2:
            for clip in result.get("clips", ()):
                prot = clip.get("protected") or {}
                if prot.get("spans"):
                    prot["spans_omitted"] = prot.get("spans_omitted", 0) + len(prot["spans"])
                    prot["spans"] = []
                clip.pop("profiles", None)
            break
        keep = len(items) // 2
        holder[key] = _by_priority(items, keep, float("inf")) if key == "candidates" else items[:keep]
        holder[counter] = holder.get(counter, 0) + len(items) - keep
    return result


def get_evidence(studio: Any, args: dict, access: Any = None) -> dict:
    """Read-only evidence for the next stage of a node (see module docstring).

    ``args = {session, node_id, kind}`` (no other field); ``kind`` must match
    the node stage: cut→story, look→cut, sound→look (else ``stage_order``).
    """
    session, node_id, kind = _parse_args(args, access)
    _rate_limit(studio, access)
    text = access is None or getattr(access, "text", False) is True
    with studio.library() as lib:
        try:
            lib._require_session(session)
        except LibraryError as exc:
            raise ProductionError("not_found", "Progetto non trovato.") from exc
        path = _load_path(lib, session, node_id, kind)
        clip_nodes = [n for n in path if n.get("stage") in ("story", "cut")]
        _authorize(access, [c["asset_id"] for n in clip_nodes for c in _clips(n)])
        ctx = _Context(studio, lib, session, text)
        body = {"cut": _cut, "look": _look, "sound": _sound}[kind](ctx, path)
    node = path[-1]
    result = {
        "schema_version": SCHEMA_VERSION, "engine": ENGINE, "kind": kind, "session": session,
        "node_id": node_id, "node_stage": node["stage"], "for_stage": kind,
        "node_status": node.get("status"), "parent_kept": node.get("status") == "kept",
        "path": [{"node_id": n.get("node_id"), "stage": n.get("stage")} for n in path],
        "review_only": True, "text_included": text,
        "clocks": {"source": "ms nel take (asset_id), intervalli [start, end)",
                   "output": "ms nel video composto del percorso fino a questa proposta"},
        **body,
        "status": "partial" if ctx.pending else "complete",
        "pending": sorted(ctx.pending.values(), key=lambda r: r["code"]),
        "unavailable": sorted(ctx.unavailable.values(), key=lambda r: r["code"]),
        "notes": NOTES[kind],
    }
    return _bound(result)
