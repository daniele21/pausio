"""Pure domain model for sequential editorial workflow v2.

This module intentionally has zero dependencies on FFmpeg, SQLite, Studio HTTP,
or ML frameworks. All times are integer milliseconds and all intervals are
half-open ``[start_ms, end_ms)``.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

WORKFLOW_SCHEMA_VERSION = 2
PHASES = ("content", "audio", "video")
ALL_PHASES = ("content", "audio", "video", "review")
PHASE_STATUSES = ("blocked", "ready", "analyzing", "review", "selected", "stale", "failed")
COVERAGE_STATUSES = ("included", "excluded", "missing_transcript", "unusable")
DECISION_MODES = ("human", "delegated")
EDGE_STATUSES = ("ok", "tight", "clipped", "unknown")

_ALT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_CMD_TYPE_RE = re.compile(r"^[a-z][a-z0-9._-]{0,63}$")

_BRIEF_KEYS = frozenset(
    {
        "audience",
        "thesis",
        "context",
        "takeaway",
        "format",
        "tone",
        "target_duration_s",
        "constraints",
        "required_claims",
    }
)
_CLIP_KEYS = frozenset({"asset_id", "start_ms", "end_ms", "reason"})
_CLIP_OPTIONAL_KEYS = frozenset({"speed_pct", "muted"})
_COVERAGE_KEYS = frozenset({"asset_id", "status", "reason"})
_EDGE_KEYS = frozenset({"output_ms", "status", "reason"})
_BEAT_KEYS = frozenset({"output_start_ms", "duration_ms", "kind", "label", "reason"})
_CMD_KEYS = frozenset({"type", "payload"})

_COMMON_ALT_KEYS = frozenset(
    {
        "alternative_id",
        "rank",
        "title",
        "rationale",
        "tradeoffs",
        "limitations",
        "evidence_refs",
        "identical_to",
    }
)
_CUT_KEYS = frozenset({"cut_id", "kind", "asset_id", "start_ms", "end_ms", "reason", "text", "restorable"})
_CUT_KINDS = ("editorial", "acoustic")
_CONTENT_ALT_KEYS = _COMMON_ALT_KEYS | frozenset(
    {
        "clips",
        "assembled_text",
        "exclusions",
        "is_reference",
        "editorial_removed_ms",
        "acoustic_removed_ms",
        "joins_count",
        "protected_words_ok",
        "cut_items",
        "uncertain_edges",
    }
)
_AUDIO_ALT_KEYS = _COMMON_ALT_KEYS | frozenset(
    {
        "clips",
        "vad_profile",
        "pause_removed_ms",
        "joins_count",
        "protected_words_ok",
        "uncertain_edges",
        "audio_settings",
        "commands",
    }
)
_VIDEO_ALT_KEYS = _COMMON_ALT_KEYS | frozenset(
    {
        "clips",
        "direction_label",
        "style_profile",
        "visual_beats",
        "caption_settings",
        "commands",
    }
)

_MAX_ARCHIVE_ITEMS = 20
_MAX_SETTINGS_BYTES = 4096
_MAX_COMMAND_PAYLOAD_BYTES = 8192
_MAX_WORD_TIMED_CAPTION_BYTES = 16384
_MIN_CLIP_MS = 100


class WorkflowValidationError(ValueError):
    """Raised when an editorial workflow v2 payload fails validation."""


def canonical_digest(obj: Any) -> str:
    """Return a deterministic SHA-256 hex digest of canonical JSON."""
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def brief_fingerprint(brief: dict[str, Any] | None) -> str | None:
    """Return a deterministic digest of a normalized brief, or None."""
    if brief is None:
        return None
    normalized = validate_brief(brief)
    return canonical_digest(normalized)


def takes_fingerprint(takes: list[dict[str, Any]]) -> str:
    """Return a deterministic SHA-256 over session takes metadata."""
    if not isinstance(takes, list):
        raise WorkflowValidationError("L'elenco dei take deve essere una lista.")
    rows: list[tuple[str, int, bool, str]] = []
    for take in takes:
        if not isinstance(take, dict):
            raise WorkflowValidationError("Ogni take deve essere un oggetto JSON.")
        asset_id = take.get("asset_id")
        if not isinstance(asset_id, str) or not asset_id:
            raise WorkflowValidationError("Ogni take deve avere un asset_id valido.")
        meta = take.get("metadata") if isinstance(take.get("metadata"), dict) else {}
        duration_ms = take["duration_ms"] if "duration_ms" in take else meta.get("duration_ms", 0)
        if type(duration_ms) is not int or duration_ms < 0:
            raise WorkflowValidationError(f"Durata non valida per il take {asset_id}.")
        has_audio = (
            take["has_audio"] if "has_audio" in take else meta.get("has_audio", False)
        )
        if not isinstance(has_audio, bool):
            raise WorkflowValidationError(f"Flag audio non valido per il take {asset_id}.")
        transcript_key = take.get("transcript_key")
        if transcript_key is None:
            transcript_key = ""
        elif not isinstance(transcript_key, str):
            raise WorkflowValidationError(f"Chiave trascrizione non valida per il take {asset_id}.")
        rows.append((asset_id, duration_ms, has_audio, transcript_key))
    rows.sort()
    return canonical_digest(rows)


def _prose(value: Any, max_len: int, *, allow_empty: bool = False, field: str = "campo") -> str:
    if not isinstance(value, str):
        raise WorkflowValidationError(f"Il campo '{field}' deve essere una stringa.")
    if len(value) > max_len:
        raise WorkflowValidationError(f"Il campo '{field}' supera la lunghezza massima di {max_len} caratteri.")
    for ch in value:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            raise WorkflowValidationError(f"Il campo '{field}' contiene caratteri Unicode non validi.")
        if code == 0x7F or (code < 32 and ch not in ("\n", "\t")):
            raise WorkflowValidationError(f"Il campo '{field}' contiene caratteri di controllo non ammessi.")
    cleaned = value.strip()
    if not allow_empty and not cleaned:
        raise WorkflowValidationError(f"Il campo '{field}' non può essere vuoto.")
    return cleaned


def _string_list(value: Any, *, max_items: int, max_len: int, field: str) -> list[str]:
    if not isinstance(value, list):
        raise WorkflowValidationError(f"Il campo '{field}' deve essere una lista.")
    if len(value) > max_items:
        raise WorkflowValidationError(f"Il campo '{field}' supera il limite di {max_items} elementi.")
    return [_prose(item, max_len, allow_empty=False, field=field) for item in value]


def _check_keys(obj: dict[str, Any], allowed: frozenset[str], label: str) -> None:
    extra = set(obj) - allowed
    if extra:
        joined = ", ".join(sorted(str(k) for k in extra))
        raise WorkflowValidationError(f"Campi non riconosciuti in {label}: {joined}.")


def _bounded_dict(value: Any, *, max_keys: int, max_bytes: int, field: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise WorkflowValidationError(f"Il campo '{field}' deve essere un oggetto JSON o null.")
    if len(value) > max_keys:
        raise WorkflowValidationError(f"Il campo '{field}' supera il limite di {max_keys} chiavi.")
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise WorkflowValidationError(f"Il campo '{field}' non è serializzabile in JSON valido.") from exc
    if len(encoded) > max_bytes:
        raise WorkflowValidationError(f"Il campo '{field}' supera la dimensione massima di {max_bytes} byte.")
    return value


def _validate_clip(item: Any, durations: dict[str, int], *, label: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise WorkflowValidationError(f"Ogni elemento in {label} deve essere un oggetto.")
    _check_keys(item, _CLIP_KEYS | _CLIP_OPTIONAL_KEYS, label)
    if not _CLIP_KEYS.issubset(item):
        raise WorkflowValidationError(f"Ogni elemento in {label} richiede asset_id, start_ms, end_ms e reason.")
    asset_id = item["asset_id"]
    if not isinstance(asset_id, str) or asset_id not in durations:
        raise WorkflowValidationError(f"Take sconosciuto in {label}: {asset_id!r}.")
    start_ms = item["start_ms"]
    end_ms = item["end_ms"]
    if type(start_ms) is not int or type(end_ms) is not int:
        raise WorkflowValidationError(f"Gli intervalli in {label} devono essere interi in millisecondi.")
    max_ms = durations[asset_id]
    if start_ms < 0 or end_ms > max_ms or start_ms > end_ms - _MIN_CLIP_MS:
        raise WorkflowValidationError(
            f"Intervallo non valido in {label} per {asset_id}: [{start_ms}, {end_ms}) (durata {max_ms} ms)."
        )
    reason = _prose(item["reason"], 240, allow_empty=False, field=f"{label}.reason")
    out: dict[str, Any] = {
        "asset_id": asset_id,
        "start_ms": start_ms,
        "end_ms": end_ms,
        "reason": reason,
    }
    if "speed_pct" in item:
        speed = item["speed_pct"]
        if type(speed) is not int or not 50 <= speed <= 400:
            raise WorkflowValidationError(f"Velocità non valida in {label}: deve essere un intero tra 50 e 400.")
        if speed != 100:
            out["speed_pct"] = speed
    if "muted" in item:
        if type(item["muted"]) is not bool:
            raise WorkflowValidationError(f"Flag muted non valido in {label}.")
        if item["muted"]:
            out["muted"] = True
    return out


def _validate_ordered_subset(clips: list[dict[str, Any]], parent_clips: list[dict[str, Any]]) -> None:
    if not parent_clips:
        raise WorkflowValidationError("Manca la selezione contenuti bloccata per validare le clip audio.")
    p_idx = 0
    p_cursor = int(parent_clips[0]["start_ms"])
    for idx, clip in enumerate(clips):
        matched = False
        while p_idx < len(parent_clips):
            parent = parent_clips[p_idx]
            effective_start = max(int(parent["start_ms"]), p_cursor)
            if (
                clip["asset_id"] == parent["asset_id"]
                and effective_start <= clip["start_ms"]
                and clip["end_ms"] <= int(parent["end_ms"])
            ):
                p_cursor = clip["end_ms"]
                matched = True
                break
            p_idx += 1
            if p_idx < len(parent_clips):
                p_cursor = int(parent_clips[p_idx]["start_ms"])
        if not matched:
            raise WorkflowValidationError(
                f"La clip audio #{idx + 1} ({clip['asset_id']} "
                f"{clip['start_ms']}–{clip['end_ms']} ms) è fuori ordine o fuori "
                "dalla selezione contenuti bloccata."
            )


def _validate_commands(value: Any, *, phase: str) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise WorkflowValidationError("Il campo 'commands' deve essere una lista.")
    if len(value) > 24:
        raise WorkflowValidationError("Il campo 'commands' supera il limite di 24 comandi.")
    result: list[dict[str, Any]] = []
    for idx, cmd in enumerate(value):
        if not isinstance(cmd, dict):
            raise WorkflowValidationError(f"Il comando #{idx + 1} deve essere un oggetto.")
        _check_keys(cmd, _CMD_KEYS, f"commands[{idx}]")
        if set(cmd) != _CMD_KEYS:
            raise WorkflowValidationError(f"Il comando #{idx + 1} richiede 'type' e 'payload'.")
        cmd_type = cmd["type"]
        if not isinstance(cmd_type, str) or not _CMD_TYPE_RE.fullmatch(cmd_type):
            raise WorkflowValidationError(f"Tipo comando non valido: {cmd_type!r}.")
        if cmd_type == "timeline.approve":
            raise WorkflowValidationError("Il comando 'timeline.approve' non è mai consentito in un'analisi.")
        if phase == "audio" and cmd_type.startswith(("scene.", "caption.", "style.")):
            raise WorkflowValidationError(
                f"Il comando '{cmd_type}' non è consentito nella fase Audio."
            )
        if phase == "video" and cmd_type.startswith(("clip.", "audio.")):
            raise WorkflowValidationError(
                f"Il comando '{cmd_type}' non è consentito nella fase Video: contenuti e audio sono bloccati."
            )
        payload = _bounded_dict(
            cmd["payload"],
            max_keys=64,
            max_bytes=(_MAX_WORD_TIMED_CAPTION_BYTES if phase == "video" and cmd_type == "caption.sources.set"
                       else _MAX_COMMAND_PAYLOAD_BYTES),
            field=f"commands[{idx}].payload",
        )
        if payload is None:
            raise WorkflowValidationError(f"Il payload del comando #{idx + 1} deve essere un oggetto.")
        if cmd_type == "style.outro.set":
            from .brand_outro import validate
            if any(c["type"] == cmd_type for c in result):
                raise WorkflowValidationError("Una sola outro per proposta.")
            try:
                validate(payload)
            except ValueError as exc:
                raise WorkflowValidationError(str(exc)) from exc
        result.append({"type": cmd_type, "payload": payload})
    return result


def validate_brief(brief: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize an editorial brief."""
    if not isinstance(brief, dict):
        raise WorkflowValidationError("Il brief editoriale deve essere un oggetto JSON.")
    _check_keys(brief, _BRIEF_KEYS, "brief")

    thesis = _prose(brief.get("thesis"), 500, allow_empty=False, field="thesis")
    audience = _prose(brief.get("audience"), 300, allow_empty=False, field="audience")
    context = _prose(brief.get("context", ""), 1000, allow_empty=True, field="context")
    takeaway = _prose(brief.get("takeaway", ""), 500, allow_empty=True, field="takeaway")
    fmt_raw = brief.get("format", "vertical-9x16")
    fmt = _prose(fmt_raw, 80, allow_empty=False, field="format")
    tone = _prose(brief.get("tone", ""), 120, allow_empty=True, field="tone")

    target_duration_s = brief.get("target_duration_s")
    if target_duration_s is not None:
        if type(target_duration_s) is not int or not (5 <= target_duration_s <= 1800):
            raise WorkflowValidationError(
                "Il campo 'target_duration_s' deve essere un intero tra 5 e 1800 secondi."
            )

    constraints = _string_list(
        brief.get("constraints", []),
        max_items=12,
        max_len=240,
        field="constraints",
    )
    required_claims = _string_list(
        brief.get("required_claims", []),
        max_items=12,
        max_len=240,
        field="required_claims",
    )

    return {
        "audience": audience,
        "thesis": thesis,
        "context": context,
        "takeaway": takeaway,
        "format": fmt,
        "tone": tone,
        "target_duration_s": target_duration_s,
        "constraints": constraints,
        "required_claims": required_claims,
    }


def _validate_common_alternative(alt: dict[str, Any], idx: int) -> dict[str, Any]:
    alt_id = alt.get("alternative_id")
    if not isinstance(alt_id, str) or not _ALT_ID_RE.fullmatch(alt_id):
        raise WorkflowValidationError(
            f"alternative_id non valido per l'alternativa #{idx + 1}."
        )
    rank = alt.get("rank")
    if type(rank) is not int or rank < 1:
        raise WorkflowValidationError(
            f"rank deve essere un intero positivo per l'alternativa '{alt_id}'."
        )
    title = _prose(alt.get("title"), 120, allow_empty=False, field=f"{alt_id}.title")
    rationale = _prose(alt.get("rationale"), 1000, allow_empty=False, field=f"{alt_id}.rationale")
    tradeoffs = _prose(alt.get("tradeoffs"), 600, allow_empty=False, field=f"{alt_id}.tradeoffs")
    limitations = _prose(alt.get("limitations", ""), 600, allow_empty=True, field=f"{alt_id}.limitations")
    evidence_refs = _string_list(
        alt.get("evidence_refs", []),
        max_items=24,
        max_len=160,
        field=f"{alt_id}.evidence_refs",
    )
    identical_to = alt.get("identical_to")
    if identical_to is not None and not isinstance(identical_to, str):
        raise WorkflowValidationError(f"identical_to non valido per '{alt_id}'.")
    return {
        "alternative_id": alt_id,
        "rank": rank,
        "title": title,
        "rationale": rationale,
        "tradeoffs": tradeoffs,
        "limitations": limitations,
        "evidence_refs": evidence_refs,
        "identical_to": identical_to,
    }


def validate_analysis(
    phase: str,
    payload: dict[str, Any],
    *,
    durations: dict[str, int],
    parent_selection: dict[str, Any] | None = None,
    parent_clips: list[dict[str, Any]] | None = None,
    take_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Validate and normalize a phase analysis payload."""
    if phase not in PHASES:
        raise WorkflowValidationError(f"Fase non valida: {phase!r}.")
    if not isinstance(payload, dict):
        raise WorkflowValidationError("Il payload dell'analisi deve essere un oggetto JSON.")
    if not isinstance(durations, dict) or not durations:
        raise WorkflowValidationError("Mappatura durate take mancante o vuota.")
    for asset_id, dur in durations.items():
        if not isinstance(asset_id, str) or type(dur) is not int or dur < 0:
            raise WorkflowValidationError(f"Durata non valida per il take {asset_id!r}.")

    allowed_top = {"summary", "alternatives"}
    if phase == "content":
        allowed_top.add("take_coverage")
    _check_keys(payload, frozenset(allowed_top), f"analisi.{phase}")

    if phase == "audio":
        if not isinstance(parent_selection, dict) or parent_selection.get("phase") != "content":
            raise WorkflowValidationError("La fase Audio richiede una selezione Contenuti bloccata.")
        if not isinstance(parent_clips, list) or not parent_clips:
            raise WorkflowValidationError("La fase Audio richiede le clip bloccate della fase Contenuti.")
    elif phase == "video":
        if not isinstance(parent_selection, dict) or parent_selection.get("phase") != "audio":
            raise WorkflowValidationError("La fase Video richiede una selezione Audio bloccata.")

    summary = _prose(payload.get("summary"), 2000, allow_empty=False, field="summary")

    normalized_coverage: list[dict[str, Any]] | None = None
    if phase == "content":
        expected_ids = set(take_ids) if take_ids is not None else set(durations)
        if not expected_ids:
            raise WorkflowValidationError("Nessun take presente nella sessione per la copertura.")
        raw_cov = payload.get("take_coverage")
        if not isinstance(raw_cov, list):
            raise WorkflowValidationError("La fase Contenuti richiede 'take_coverage' (copertura 100% dei take).")
        seen_cov: set[str] = set()
        normalized_coverage = []
        for idx, item in enumerate(raw_cov):
            if not isinstance(item, dict):
                raise WorkflowValidationError(f"Elemento take_coverage #{idx + 1} non valido.")
            _check_keys(item, _COVERAGE_KEYS, f"take_coverage[{idx}]")
            if set(item) != _COVERAGE_KEYS:
                raise WorkflowValidationError(
                    f"take_coverage[{idx}] richiede asset_id, status e reason."
                )
            asset_id = item["asset_id"]
            if not isinstance(asset_id, str) or asset_id not in expected_ids:
                raise WorkflowValidationError(f"Take sconosciuto in take_coverage: {asset_id!r}.")
            if asset_id in seen_cov:
                raise WorkflowValidationError(f"Take duplicato in take_coverage: {asset_id}.")
            status = item["status"]
            if status not in COVERAGE_STATUSES:
                raise WorkflowValidationError(f"Stato copertura non valido per {asset_id}: {status!r}.")
            reason = _prose(item["reason"], 240, allow_empty=False, field=f"take_coverage.{asset_id}.reason")
            seen_cov.add(asset_id)
            normalized_coverage.append({"asset_id": asset_id, "status": status, "reason": reason})
        missing = expected_ids - seen_cov
        if missing:
            raise WorkflowValidationError(
                f"Copertura take incompleta in take_coverage: mancano {', '.join(sorted(missing))}."
            )

    raw_alts = payload.get("alternatives")
    if not isinstance(raw_alts, list) or not (1 <= len(raw_alts) <= 4):
        raise WorkflowValidationError("L'analisi deve proporre da 1 a 4 alternative.")

    alt_allowed = (
        _CONTENT_ALT_KEYS
        if phase == "content"
        else _AUDIO_ALT_KEYS
        if phase == "audio"
        else _VIDEO_ALT_KEYS
    )

    seen_ids: set[str] = set()
    seen_ranks: set[int] = set()
    alternatives: list[dict[str, Any]] = []

    for idx, raw_alt in enumerate(raw_alts):
        if not isinstance(raw_alt, dict):
            raise WorkflowValidationError(f"Alternativa #{idx + 1} non valida.")
        _check_keys(raw_alt, alt_allowed, f"alternatives[{idx}]")
        alt = _validate_common_alternative(raw_alt, idx)
        alt_id = alt["alternative_id"]
        if alt_id in seen_ids:
            raise WorkflowValidationError(f"alternative_id duplicato: {alt_id}.")
        if alt["rank"] in seen_ranks:
            raise WorkflowValidationError(f"rank duplicato: {alt['rank']}.")
        seen_ids.add(alt_id)
        seen_ranks.add(alt["rank"])

        if phase == "content":
            raw_clips = raw_alt.get("clips")
            if not isinstance(raw_clips, list) or not (1 <= len(raw_clips) <= 24):
                raise WorkflowValidationError(
                    f"L'alternativa contenuti '{alt_id}' deve includere da 1 a 24 clip."
                )
            clips = [_validate_clip(c, durations, label=f"{alt_id}.clips") for c in raw_clips]
            alt["clips"] = clips
            alt["duration_ms"] = sum(round((c["end_ms"] - c["start_ms"]) * 100 / c.get("speed_pct", 100)) for c in clips)
            alt["assembled_text"] = _prose(
                raw_alt.get("assembled_text", ""),
                8000,
                allow_empty=True,
                field=f"{alt_id}.assembled_text",
            )
            raw_excl = raw_alt.get("exclusions", [])
            if not isinstance(raw_excl, list) or len(raw_excl) > 24:
                raise WorkflowValidationError(
                    f"exclusions non valido in '{alt_id}' (massimo 24 elementi)."
                )
            alt["exclusions"] = [
                _validate_clip(e, durations, label=f"{alt_id}.exclusions") for e in raw_excl
            ]
            is_ref = raw_alt.get("is_reference")
            if is_ref is not None:
                if not isinstance(is_ref, bool):
                    raise WorkflowValidationError(f"is_reference deve essere booleano per '{alt_id}'.")
                alt["is_reference"] = is_ref
            for ms_key in ("editorial_removed_ms", "acoustic_removed_ms", "joins_count"):
                if ms_key in raw_alt and raw_alt[ms_key] is not None:
                    val = raw_alt[ms_key]
                    if type(val) is not int or val < 0:
                        raise WorkflowValidationError(f"{ms_key} deve essere un intero >= 0 per '{alt_id}'.")
                    alt[ms_key] = val
            if "protected_words_ok" in raw_alt and raw_alt["protected_words_ok"] is not None:
                pw = raw_alt["protected_words_ok"]
                if not isinstance(pw, bool):
                    raise WorkflowValidationError(f"protected_words_ok deve essere booleano per '{alt_id}'.")
                alt["protected_words_ok"] = pw
            if "cut_items" in raw_alt and raw_alt["cut_items"] is not None:
                raw_cuts = raw_alt["cut_items"]
                if not isinstance(raw_cuts, list) or len(raw_cuts) > 48:
                    raise WorkflowValidationError(f"cut_items non valido in '{alt_id}' (massimo 48 elementi).")
                cut_items: list[dict[str, Any]] = []
                for c_idx, ci in enumerate(raw_cuts):
                    if not isinstance(ci, dict):
                        raise WorkflowValidationError(f"cut_items[{c_idx}] non valido in '{alt_id}'.")
                    _check_keys(ci, _CUT_KEYS, f"{alt_id}.cut_items[{c_idx}]")
                    cut_id = _prose(ci.get("cut_id"), 48, allow_empty=False, field=f"{alt_id}.cut_items[{c_idx}].cut_id")
                    kind = ci.get("kind")
                    if kind not in _CUT_KINDS:
                        raise WorkflowValidationError(f"kind non valido in {alt_id}.cut_items[{c_idx}]: {kind!r}.")
                    clip_norm = _validate_clip(
                        {
                            "asset_id": ci.get("asset_id"),
                            "start_ms": ci.get("start_ms"),
                            "end_ms": ci.get("end_ms"),
                            "reason": ci.get("reason"),
                        },
                        durations,
                        label=f"{alt_id}.cut_items[{c_idx}]",
                    )
                    text = _prose(ci.get("text", ""), 500, allow_empty=True, field=f"{alt_id}.cut_items[{c_idx}].text")
                    restorable = ci.get("restorable", True)
                    if not isinstance(restorable, bool):
                        raise WorkflowValidationError(f"restorable deve essere booleano in {alt_id}.cut_items[{c_idx}].")
                    cut_items.append(
                        {"cut_id": cut_id, "kind": kind, **clip_norm, "text": text, "restorable": restorable}
                    )
                alt["cut_items"] = cut_items
            if "uncertain_edges" in raw_alt and raw_alt["uncertain_edges"] is not None:
                raw_edges = raw_alt["uncertain_edges"]
                if not isinstance(raw_edges, list) or len(raw_edges) > 48:
                    raise WorkflowValidationError(f"uncertain_edges non valido in '{alt_id}' (massimo 48 elementi).")
                c_edges: list[dict[str, Any]] = []
                for e_idx, edge in enumerate(raw_edges):
                    if not isinstance(edge, dict):
                        raise WorkflowValidationError(f"uncertain_edges[{e_idx}] non valido in '{alt_id}'.")
                    _check_keys(edge, _EDGE_KEYS, f"{alt_id}.uncertain_edges[{e_idx}]")
                    if set(edge) != _EDGE_KEYS:
                        raise WorkflowValidationError(f"uncertain_edges[{e_idx}] richiede output_ms, status e reason.")
                    output_ms = edge["output_ms"]
                    if type(output_ms) is not int or output_ms < 0:
                        raise WorkflowValidationError(f"output_ms non valido in {alt_id}.uncertain_edges[{e_idx}].")
                    e_status = edge["status"]
                    if e_status not in EDGE_STATUSES:
                        raise WorkflowValidationError(f"status non valido in {alt_id}.uncertain_edges[{e_idx}]: {e_status!r}.")
                    e_reason = _prose(edge["reason"], 240, allow_empty=False, field=f"{alt_id}.uncertain_edges[{e_idx}].reason")
                    c_edges.append({"output_ms": output_ms, "status": e_status, "reason": e_reason})
                alt["uncertain_edges"] = c_edges

        elif phase == "audio":
            raw_clips = raw_alt.get("clips")
            if not isinstance(raw_clips, list) or not (1 <= len(raw_clips) <= 48):
                raise WorkflowValidationError(
                    f"L'alternativa audio '{alt_id}' deve includere da 1 a 48 clip."
                )
            clips = [_validate_clip(c, durations, label=f"{alt_id}.clips") for c in raw_clips]
            _validate_ordered_subset(clips, parent_clips or [])
            alt["clips"] = clips
            alt["duration_ms"] = sum(round((c["end_ms"] - c["start_ms"]) * 100 / c.get("speed_pct", 100)) for c in clips)
            alt["vad_profile"] = _prose(
                raw_alt.get("vad_profile", "energy"),
                60,
                allow_empty=False,
                field=f"{alt_id}.vad_profile",
            )
            pause_removed_ms = raw_alt.get("pause_removed_ms")
            if type(pause_removed_ms) is not int or pause_removed_ms < 0:
                raise WorkflowValidationError(
                    f"pause_removed_ms deve essere un intero >= 0 per '{alt_id}'."
                )
            joins_count = raw_alt.get("joins_count")
            if type(joins_count) is not int or joins_count < 0:
                raise WorkflowValidationError(
                    f"joins_count deve essere un intero >= 0 per '{alt_id}'."
                )
            protected_words_ok = raw_alt.get("protected_words_ok")
            if not isinstance(protected_words_ok, bool):
                raise WorkflowValidationError(
                    f"protected_words_ok deve essere un booleano per '{alt_id}'."
                )
            raw_edges = raw_alt.get("uncertain_edges", [])
            if not isinstance(raw_edges, list) or len(raw_edges) > 48:
                raise WorkflowValidationError(
                    f"uncertain_edges non valido in '{alt_id}' (massimo 48 elementi)."
                )
            edges: list[dict[str, Any]] = []
            for e_idx, edge in enumerate(raw_edges):
                if not isinstance(edge, dict):
                    raise WorkflowValidationError(f"uncertain_edges[{e_idx}] non valido in '{alt_id}'.")
                _check_keys(edge, _EDGE_KEYS, f"{alt_id}.uncertain_edges[{e_idx}]")
                if set(edge) != _EDGE_KEYS:
                    raise WorkflowValidationError(
                        f"uncertain_edges[{e_idx}] richiede output_ms, status e reason."
                    )
                output_ms = edge["output_ms"]
                if type(output_ms) is not int or output_ms < 0:
                    raise WorkflowValidationError(
                        f"output_ms non valido in {alt_id}.uncertain_edges[{e_idx}]."
                    )
                e_status = edge["status"]
                if e_status not in EDGE_STATUSES:
                    raise WorkflowValidationError(
                        f"status non valido in {alt_id}.uncertain_edges[{e_idx}]: {e_status!r}."
                    )
                e_reason = _prose(
                    edge["reason"],
                    240,
                    allow_empty=False,
                    field=f"{alt_id}.uncertain_edges[{e_idx}].reason",
                )
                edges.append({"output_ms": output_ms, "status": e_status, "reason": e_reason})
            alt["pause_removed_ms"] = pause_removed_ms
            alt["joins_count"] = joins_count
            alt["protected_words_ok"] = protected_words_ok
            alt["uncertain_edges"] = edges
            alt["audio_settings"] = _bounded_dict(
                raw_alt.get("audio_settings"),
                max_keys=16,
                max_bytes=_MAX_SETTINGS_BYTES,
                field=f"{alt_id}.audio_settings",
            )
            alt["commands"] = _validate_commands(raw_alt.get("commands"), phase="audio")

        elif phase == "video":
            alt["direction_label"] = _prose(
                raw_alt.get("direction_label"),
                80,
                allow_empty=False,
                field=f"{alt_id}.direction_label",
            )
            alt["style_profile"] = _prose(
                raw_alt.get("style_profile", "default"),
                60,
                allow_empty=False,
                field=f"{alt_id}.style_profile",
            )
            raw_beats = raw_alt.get("visual_beats", [])
            if not isinstance(raw_beats, list) or len(raw_beats) > 32:
                raise WorkflowValidationError(
                    f"visual_beats non valido in '{alt_id}' (massimo 32 elementi)."
                )
            beats: list[dict[str, Any]] = []
            for b_idx, beat in enumerate(raw_beats):
                if not isinstance(beat, dict):
                    raise WorkflowValidationError(f"visual_beats[{b_idx}] non valido in '{alt_id}'.")
                _check_keys(beat, _BEAT_KEYS, f"{alt_id}.visual_beats[{b_idx}]")
                if set(beat) != _BEAT_KEYS:
                    raise WorkflowValidationError(
                        f"visual_beats[{b_idx}] richiede output_start_ms, duration_ms, kind, label e reason."
                    )
                out_start = beat["output_start_ms"]
                dur_ms = beat["duration_ms"]
                if type(out_start) is not int or out_start < 0:
                    raise WorkflowValidationError(
                        f"output_start_ms non valido in {alt_id}.visual_beats[{b_idx}]."
                    )
                if type(dur_ms) is not int or dur_ms < 100:
                    raise WorkflowValidationError(
                        f"duration_ms deve essere un intero >= 100 in {alt_id}.visual_beats[{b_idx}]."
                    )
                kind = _prose(beat["kind"], 40, allow_empty=False, field=f"{alt_id}.visual_beats[{b_idx}].kind")
                label = _prose(beat["label"], 120, allow_empty=False, field=f"{alt_id}.visual_beats[{b_idx}].label")
                reason = _prose(beat["reason"], 240, allow_empty=False, field=f"{alt_id}.visual_beats[{b_idx}].reason")
                beats.append(
                    {
                        "output_start_ms": out_start,
                        "duration_ms": dur_ms,
                        "kind": kind,
                        "label": label,
                        "reason": reason,
                    }
                )
            alt["visual_beats"] = beats
            alt["caption_settings"] = _bounded_dict(
                raw_alt.get("caption_settings"),
                max_keys=16,
                max_bytes=_MAX_SETTINGS_BYTES,
                field=f"{alt_id}.caption_settings",
            )
            alt["commands"] = _validate_commands(raw_alt.get("commands"), phase="video")
            if "clips" in raw_alt and raw_alt["clips"] is not None:
                raw_clips = raw_alt["clips"]
                if not isinstance(raw_clips, list) or not (1 <= len(raw_clips) <= 48):
                    raise WorkflowValidationError(
                        f"L'alternativa video '{alt_id}' deve includere da 1 a 48 clip."
                    )
                clips = [_validate_clip(c, durations, label=f"{alt_id}.clips") for c in raw_clips]
                alt["clips"] = clips
                alt["duration_ms"] = sum(
                    round((c["end_ms"] - c["start_ms"]) * 100 / c.get("speed_pct", 100)) for c in clips
                )

        alternatives.append(alt)

    expected_ranks = set(range(1, len(alternatives) + 1))
    if seen_ranks != expected_ranks:
        raise WorkflowValidationError(
            f"I valori di rank devono essere contigui da 1 a {len(alternatives)}."
        )

    for alt in alternatives:
        ref = alt["identical_to"]
        if ref is not None:
            if ref == alt["alternative_id"] or ref not in seen_ids:
                raise WorkflowValidationError(
                    f"identical_to='{ref}' non valido per l'alternativa '{alt['alternative_id']}'."
                )

    alternatives.sort(key=lambda item: item["rank"])

    result: dict[str, Any] = {
        "phase": phase,
        "summary": summary,
        "alternatives": alternatives,
    }
    if phase == "content":
        result["take_coverage"] = normalized_coverage
    return result


def validate_selection(
    phase: str,
    analysis: dict[str, Any],
    alternative_id: str,
    reason: str,
    decision_mode: str = "human",
) -> dict[str, Any]:
    """Validate selecting an alternative from a phase analysis."""
    if phase not in PHASES:
        raise WorkflowValidationError(f"Fase non valida: {phase!r}.")
    if decision_mode not in DECISION_MODES:
        raise WorkflowValidationError(f"Modalità decisione non valida: {decision_mode!r}.")
    cleaned_reason = _prose(reason, 500, allow_empty=False, field="reason")
    if not isinstance(analysis, dict):
        raise WorkflowValidationError("Analisi mancante o non valida.")
    if analysis.get("phase") is not None and analysis.get("phase") != phase:
        raise WorkflowValidationError(
            f"L'analisi appartiene alla fase '{analysis.get('phase')}', non a '{phase}'."
        )
    alternatives = analysis.get("alternatives")
    if not isinstance(alternatives, list) or not alternatives:
        raise WorkflowValidationError("L'analisi non contiene alternative selezionabili.")
    matched = next(
        (alt for alt in alternatives if isinstance(alt, dict) and alt.get("alternative_id") == alternative_id),
        None,
    )
    if matched is None:
        raise WorkflowValidationError(
            f"Alternativa '{alternative_id}' non presente nell'analisi corrente."
        )

    selection: dict[str, Any] = {
        "phase": phase,
        "alternative_id": alternative_id,
        "alternative_title": matched.get("title", ""),
        "alternative_rank": matched.get("rank"),
        "reason": cleaned_reason,
        "decision_mode": decision_mode,
        "analysis_id": analysis.get("analysis_id"),
        "parent_selection_id": analysis.get("parent_selection_id"),
        "brief_fingerprint": analysis.get("brief_fingerprint"),
        "takes_fingerprint": analysis.get("takes_fingerprint"),
    }
    if "duration_ms" in matched:
        selection["duration_ms"] = matched["duration_ms"]
    if phase in ("content", "audio") and "clips" in matched:
        selection["clips"] = matched["clips"]
    if phase == "video" and "direction_label" in matched:
        selection["direction_label"] = matched["direction_label"]
    return selection


def _entry_input_stale_reasons(
    entry: dict[str, Any],
    brief_fp: str | None,
    takes_fp: str,
) -> list[str]:
    reasons: list[str] = []
    if entry.get("brief_fingerprint") != brief_fp:
        reasons.append("brief_changed")
    if entry.get("takes_fingerprint") != takes_fp:
        reasons.append("takes_changed")
    return reasons


def _analysis_summary(entry: dict[str, Any], *, stale: bool, stale_reasons: list[str]) -> dict[str, Any]:
    alts = entry.get("alternatives") or []
    return {
        "analysis_id": entry.get("analysis_id"),
        "phase": entry.get("phase"),
        "version": entry.get("version"),
        "created_at": entry.get("created_at"),
        "actor": entry.get("actor"),
        "summary": entry.get("summary", ""),
        "alternatives": [
            {
                "alternative_id": a.get("alternative_id"),
                "rank": a.get("rank"),
                "title": a.get("title"),
                "duration_ms": a.get("duration_ms"),
            }
            for a in alts
        ],
        "brief_fingerprint": entry.get("brief_fingerprint"),
        "takes_fingerprint": entry.get("takes_fingerprint"),
        "parent_selection_id": entry.get("parent_selection_id"),
        "alternatives_count": len(alts),
        "stale": stale,
        "stale_reasons": stale_reasons,
    }


def _selection_summary(entry: dict[str, Any], *, stale: bool, stale_reasons: list[str]) -> dict[str, Any]:
    return {
        "selection_id": entry.get("selection_id"),
        "phase": entry.get("phase"),
        "version": entry.get("version"),
        "created_at": entry.get("created_at"),
        "actor": entry.get("actor"),
        "analysis_id": entry.get("analysis_id"),
        "alternative_id": entry.get("alternative_id"),
        "alternative_title": entry.get("alternative_title", ""),
        "decision_mode": entry.get("decision_mode", "human"),
        "brief_fingerprint": entry.get("brief_fingerprint"),
        "takes_fingerprint": entry.get("takes_fingerprint"),
        "parent_selection_id": entry.get("parent_selection_id"),
        "duration_ms": entry.get("duration_ms"),
        "stale": stale,
        "stale_reasons": stale_reasons,
    }


def _next_action_text(phases: dict[str, dict[str, Any]], brief: dict[str, Any] | None) -> str:
    if brief is None:
        return "Compila il brief editoriale per avviare l'analisi dei contenuti."
    content = phases["content"]
    if content["status"] == "stale":
        return "Brief o take aggiornati: riesegui l'analisi Contenuti."
    if content["status"] == "ready":
        return "Avvia l'analisi Contenuti per confrontare da 1 a 4 proposte narrative."
    if content["status"] == "review":
        return "Seleziona l'alternativa Contenuti da bloccare prima dell'analisi Audio."

    audio = phases["audio"]
    if audio["status"] == "stale":
        return "Selezione Contenuti, brief o take aggiornati: riesegui l'analisi Audio."
    if audio["status"] == "ready":
        return "Avvia l'analisi Audio sulla selezione Contenuti bloccata."
    if audio["status"] == "review":
        return "Seleziona la versione Audio da bloccare prima della direzione Video."

    video = phases["video"]
    if video["status"] == "stale":
        return "Selezione Audio, brief o take aggiornati: riesegui l'analisi Video."
    if video["status"] == "ready":
        return "Avvia l'analisi Video sulla selezione Audio bloccata."
    if video["status"] == "review":
        return "Seleziona la direzione Video da bloccare per passare alla revisione finale."

    review = phases["review"]
    if review["status"] == "selected":
        return "Montaggio confermato dall'autore. Pronto per l'esportazione finale da Studio."
    if review["status"] == "ready":
        return "Anteprima pronta: controlla il render e conferma manualmente da Studio."
    if review["status"] == "stale":
        return "Una fase precedente è obsoleta: aggiorna le selezioni prima della revisione finale."
    return "Genera un'anteprima del montaggio corrente prima della conferma finale."


def compute_workflow_state(
    *,
    session: str,
    variant: str,
    workflow_version: int,
    brief: dict[str, Any] | None,
    brief_fp: str | None,
    takes_fp: str,
    analyses: list[dict[str, Any]],
    selections: list[dict[str, Any]],
    tape_revision: int,
    tape_digest: str,
    preview_ready: bool,
    approved: bool = False,
    export_ready: bool = False,
    legacy_v1: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute the canonical workflow v2 state with selective invalidation.

    ``analyses`` and ``selections`` must be ordered newest-first.
    """
    latest_analysis: dict[str, dict[str, Any]] = {}
    latest_selection: dict[str, dict[str, Any]] = {}
    for entry in analyses:
        phase = entry.get("phase")
        if phase in PHASES and phase not in latest_analysis:
            latest_analysis[phase] = entry
    for entry in selections:
        phase = entry.get("phase")
        if phase in PHASES and phase not in latest_selection:
            latest_selection[phase] = entry

    phases: dict[str, dict[str, Any]] = {}
    locks: dict[str, dict[str, Any] | None] = {"content": None, "audio": None, "video": None}
    phase_stale_flags: dict[str, dict[str, Any]] = {}

    # 1. Content phase
    c_ana = latest_analysis.get("content")
    c_sel = latest_selection.get("content")
    if brief_fp is None:
        c_reasons = ["brief_missing"] if (c_ana or c_sel) else []
        c_status = "stale" if (c_ana or c_sel) else "blocked"
        c_ana_stale = bool(c_ana)
        c_sel_stale = bool(c_sel)
    elif c_sel is not None:
        c_reasons = _entry_input_stale_reasons(c_sel, brief_fp, takes_fp)
        c_sel_stale = bool(c_reasons)
        c_ana_stale = bool(c_ana and _entry_input_stale_reasons(c_ana, brief_fp, takes_fp))
        c_status = "stale" if c_sel_stale else "selected"
        if not c_sel_stale:
            locks["content"] = c_sel
    elif c_ana is not None:
        c_reasons = _entry_input_stale_reasons(c_ana, brief_fp, takes_fp)
        c_ana_stale = bool(c_reasons)
        c_sel_stale = False
        c_status = "stale" if c_ana_stale else "review"
    else:
        c_reasons = []
        c_ana_stale = False
        c_sel_stale = False
        c_status = "ready"

    phases["content"] = {
        "phase": "content",
        "status": c_status,
        "stale": c_status == "stale",
        "stale_reasons": c_reasons,
        "analysis": c_ana,
        "analysis_stale": c_ana_stale,
        "selection": c_sel,
        "selection_stale": c_sel_stale,
        "locked_selection_id": c_sel.get("selection_id") if (c_status == "selected" and c_sel) else None,
    }
    phase_stale_flags["content"] = {"ana": c_ana_stale, "sel": c_sel_stale, "reasons": c_reasons}

    # 2. Audio phase
    a_ana = latest_analysis.get("audio")
    a_sel = latest_selection.get("audio")
    c_lock_id = phases["content"]["locked_selection_id"]

    # Each source keeps its own latest audio proposal under the same content lock.
    by_source = {}
    if c_lock_id and c_sel and c_sel.get("audio_sources"):
        for row in analyses:
            if row.get("phase") == "audio" and row.get("parent_selection_id") == c_lock_id:
                by_source.setdefault(row.get("content_alternative_id"), row)
        a_ana = next(iter(by_source.values()), None)
        if a_sel and a_sel.get("parent_selection_id") != c_lock_id:
            a_sel = None
        if a_sel:
            a_ana = by_source.get(a_sel.get("content_alternative_id"), a_ana)
        latest_analysis["audio"] = a_ana
        latest_selection["audio"] = a_sel

    def _audio_reasons(entry: dict[str, Any]) -> list[str]:
        reasons = _entry_input_stale_reasons(entry, brief_fp, takes_fp)
        if c_lock_id is None:
            reasons.append("content_not_selected")
        elif entry.get("parent_selection_id") != c_lock_id:
            reasons.append("content_changed")
        return reasons

    if a_sel is not None:
        a_reasons = _audio_reasons(a_sel)
        a_sel_stale = bool(a_reasons)
        a_ana_stale = bool(a_ana and _audio_reasons(a_ana))
        a_status = "stale" if a_sel_stale else "selected"
        if not a_sel_stale:
            locks["audio"] = a_sel
    elif a_ana is not None:
        a_reasons = _audio_reasons(a_ana)
        a_ana_stale = bool(a_reasons)
        a_sel_stale = False
        a_status = "stale" if a_ana_stale else "review"
    else:
        a_reasons = []
        a_ana_stale = False
        a_sel_stale = False
        a_status = "ready" if c_lock_id is not None else "blocked"

    phases["audio"] = {
        "phase": "audio",
        "by_source": by_source,
        "status": a_status,
        "stale": a_status == "stale",
        "stale_reasons": a_reasons,
        "analysis": a_ana,
        "analysis_stale": a_ana_stale,
        "selection": a_sel,
        "selection_stale": a_sel_stale,
        "locked_selection_id": a_sel.get("selection_id") if (a_status == "selected" and a_sel) else None,
    }
    phase_stale_flags["audio"] = {"ana": a_ana_stale, "sel": a_sel_stale, "reasons": a_reasons}

    # 3. Video phase
    v_ana = latest_analysis.get("video")
    v_sel = latest_selection.get("video")
    a_lock_id = phases["audio"]["locked_selection_id"]

    video_by_source = {}
    if a_lock_id and a_sel and a_sel.get("video_sources"):
        for row in analyses:
            if row.get("phase") == "video" and row.get("parent_selection_id") == a_lock_id:
                video_by_source.setdefault(row["content_alternative_id"], row)
        if v_sel and v_sel.get("parent_selection_id") != a_lock_id:
            v_sel = None
        v_ana = video_by_source.get((v_sel or {}).get("content_alternative_id"),
                                    next(iter(video_by_source.values()), None))
        latest_analysis["video"] = v_ana
        latest_selection["video"] = v_sel

    def _video_reasons(entry: dict[str, Any]) -> list[str]:
        reasons = _entry_input_stale_reasons(entry, brief_fp, takes_fp)
        if a_lock_id is None:
            reasons.append("audio_not_selected")
        elif entry.get("parent_selection_id") != a_lock_id:
            reasons.append("audio_changed")
        return reasons

    if v_sel is not None:
        v_reasons = _video_reasons(v_sel)
        v_sel_stale = bool(v_reasons)
        v_ana_stale = bool(v_ana and _video_reasons(v_ana))
        v_status = "stale" if v_sel_stale else "selected"
        if not v_sel_stale:
            locks["video"] = v_sel
    elif v_ana is not None:
        v_reasons = _video_reasons(v_ana)
        v_ana_stale = bool(v_reasons)
        v_sel_stale = False
        v_status = "stale" if v_ana_stale else "review"
    else:
        v_reasons = []
        v_ana_stale = False
        v_sel_stale = False
        v_status = "ready" if a_lock_id is not None else "blocked"

    phases["video"] = {
        "by_source": video_by_source,
        "phase": "video",
        "status": v_status,
        "stale": v_status == "stale",
        "stale_reasons": v_reasons,
        "analysis": v_ana,
        "analysis_stale": v_ana_stale,
        "selection": v_sel,
        "selection_stale": v_sel_stale,
        "locked_selection_id": v_sel.get("selection_id") if (v_status == "selected" and v_sel) else None,
    }
    phase_stale_flags["video"] = {"ana": v_ana_stale, "sel": v_sel_stale, "reasons": v_reasons}

    # 4. Review phase
    if v_status != "selected":
        if any(phases[p]["status"] == "stale" for p in PHASES):
            r_status = "stale"
            r_reasons = ["upstream_stale"]
        else:
            r_status = "blocked"
            r_reasons = []
    elif approved:
        r_status = "selected"
        r_reasons = []
    elif preview_ready:
        r_status = "ready"
        r_reasons = []
    else:
        r_status = "review"
        r_reasons = []

    phases["review"] = {
        "phase": "review",
        "status": r_status,
        "stale": r_status == "stale",
        "stale_reasons": r_reasons,
        "preview_ready": bool(preview_ready),
        "approved": bool(approved),
        "export_ready": bool(export_ready),
    }

    # Build archived summaries (older or stale entries)
    archived_analyses: list[dict[str, Any]] = []
    for entry in analyses:
        phase = entry.get("phase")
        if phase not in PHASES:
            continue
        if phase == "video" and any(entry is a for a in video_by_source.values()):
            continue
        if phase == "audio" and any(entry is a for a in by_source.values()):
            continue
        is_latest = latest_analysis.get(phase) is entry
        is_stale = phase_stale_flags[phase]["ana"] if is_latest else True
        reasons = phase_stale_flags[phase]["reasons"] if (is_latest and is_stale) else (
            ["superseded"] if not is_latest else []
        )
        if not is_latest or is_stale:
            archived_analyses.append(_analysis_summary(entry, stale=is_stale, stale_reasons=reasons))
            if len(archived_analyses) >= _MAX_ARCHIVE_ITEMS:
                break

    archived_selections: list[dict[str, Any]] = []
    for entry in selections:
        phase = entry.get("phase")
        if phase not in PHASES:
            continue
        is_latest = latest_selection.get(phase) is entry
        is_stale = phase_stale_flags[phase]["sel"] if is_latest else True
        reasons = phase_stale_flags[phase]["reasons"] if (is_latest and is_stale) else (
            ["superseded"] if not is_latest else []
        )
        if not is_latest or is_stale:
            archived_selections.append(_selection_summary(entry, stale=is_stale, stale_reasons=reasons))
            if len(archived_selections) >= _MAX_ARCHIVE_ITEMS:
                break

    active_phase = "review"
    for p in ALL_PHASES:
        if phases[p]["status"] != "selected":
            active_phase = p
            break

    return {
        "schema_version": WORKFLOW_SCHEMA_VERSION,
        "session": session,
        "variant": variant,
        "workflow_version": workflow_version,
        "tape_revision": tape_revision,
        "tape_digest": tape_digest,
        "brief": brief,
        "brief_fingerprint": brief_fp,
        "takes_fingerprint": takes_fp,
        "active_phase": active_phase,
        "next_action": _next_action_text(phases, brief),
        "phases": phases,
        "locks": locks,
        "preview_ready": bool(preview_ready),
        "approved": bool(approved),
        "export_ready": bool(export_ready),
        "archived_analyses": archived_analyses,
        "archived_selections": archived_selections,
        "legacy_v1": legacy_v1 if legacy_v1 is not None else {
            "present": False,
            "version": 0,
            "steps": [],
            "resume": "",
        },
        "timeline_changed": False,
    }
