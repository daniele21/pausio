"""Shared application service for sequential editorial workflow v2.

Both loopback Studio HTTP handlers and MCP tool handlers dispatch through this
module so state, validation, locking, optimistic concurrency, and undoable
materialization onto ``ProjectTape`` are identical for human and AI clients.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from copy import deepcopy
from pathlib import Path

from . import avorio
from . import cut_review
from . import style_profiles
from .project_commands import ProjectFormatError, multi_output_captions
from .speech_integrity import load_evidence
from typing import Any

from . import editorial_workflow as wf
from . import editorial_workflow_store as store
from .media_library import LibraryError
from .montage_access import MONTAGE_EDIT_TYPES
from .montage_compare import chain
from .project_commands import ProjectFormatError


def _takes_and_durations(lib: Any, session: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    takes = lib.list_media(session)
    durations = {t["asset_id"]: int(t["metadata"]["duration_ms"]) for t in takes}
    return takes, durations


def _resolve_context(
    studio: Any,
    lib: Any,
    args: dict[str, Any],
    access: Any | None,
    *,
    key: str,
) -> tuple[str, str, Any, str, list[dict[str, Any]], dict[str, int]]:
    variant = args["variant"]
    if access is not None:
        if not (
            access.full_director
            and access.text
            and access.summary().get("active")
            and args[key] == access.scope
        ):
            raise LibraryError("Serve AI Director completo per il workflow editoriale.")
        tape = access.montage.bound(access, studio, lib, args)
        session = access.session
        actor = "mcp"
        takes, durations = _takes_and_durations(lib, session)
        if set(durations) != set(access.assets):
            raise LibraryError("Il workflow richiede tutti i take della sessione.")
    else:
        session = args["session"]
        tape = studio._tape(lib, session, variant)
        actor = "studio"
        takes, durations = _takes_and_durations(lib, session)
    return session, variant, tape, actor, takes, durations


def _check_revision(tape: Any, revision: Any) -> None:
    if type(revision) is not int or revision != tape.revision:
        raise store.ConflictError("Versione del montaggio superata. Rileggi lo stato.")


def _compute_state(
    studio: Any,
    lib: Any,
    session: str,
    variant: str,
    tape: Any,
    takes: list[dict[str, Any]],
) -> dict[str, Any]:
    raw = store.load_raw(lib.db, session, variant)
    legacy = store.read_legacy_v1(lib.db, session, variant)
    digest = chain(tape)[tape.history_cursor]
    takes_fp = wf.takes_fingerprint(takes)
    preview_ready = studio._ready(lib, session, variant, tape, "preview")
    export_ready = studio._ready(lib, session, variant, tape, "export")
    state = wf.compute_workflow_state(
        session=session,
        variant=variant,
        workflow_version=raw["workflow_version"],
        brief=raw["brief"],
        brief_fp=raw["brief_fp"],
        takes_fp=takes_fp,
        analyses=raw["analyses"],
        selections=raw["selections"],
        tape_revision=tape.revision,
        tape_digest=digest,
        preview_ready=preview_ready,
        approved=bool(tape.view.approved),
        export_ready=export_ready,
        legacy_v1=legacy,
    )
    # Alias `revision` for callers expecting the same field name as legacy endpoints,
    # and expose a human-readable `stale_reason` string alongside `stale_reasons`.
    state["revision"] = tape.revision
    row = lib.db.execute("SELECT profile_id FROM editorial_brand_v2 WHERE session=? AND variant=?",
                         (session, variant)).fetchone()
    state["brand_profile"] = row[0] if row else None
    _reason_labels = {
        "brief_missing": "Brief editoriale mancante.",
        "brief_changed": "Brief aggiornato rispetto a questa analisi.",
        "takes_changed": "Elenco take o trascrizioni aggiornati.",
        "content_not_selected": "Seleziona prima la proposta Contenuti.",
        "content_changed": "Selezione Contenuti cambiata.",
        "audio_not_selected": "Seleziona prima il ritmo Audio.",
        "audio_changed": "Selezione Audio cambiata.",
        "upstream_stale": "Una fase precedente è da rivalutare.",
    }
    for phase_data in state["phases"].values():
        reasons = phase_data.get("stale_reasons") or []
        phase_data["stale_reason"] = (
            " ".join(_reason_labels.get(r, r) for r in reasons) if reasons else None
        )
        sel = phase_data.get("selection")
        if isinstance(sel, dict) and not sel.get("title") and sel.get("alternative_title"):
            sel["title"] = sel["alternative_title"]
    state["previous_video_sources"] = _previous_video_sources(raw, state)
    return state


def _previous_video_sources(raw, state):
    """Previous proposals retain their own audio. Never expand the active lock."""
    active = state["locks"].get("audio") or {}
    seen = {v["content_alternative_id"] for v in active.get("video_sources", [])}
    if not seen:
        return []
    parents = {s["selection_id"]: s for s in raw["selections"] if s["phase"] == "audio"}
    contents = {s["selection_id"]: s for s in raw["selections"] if s["phase"] == "content"}
    saved = []
    for row in raw["analyses"]:  # newest first
        origin = row.get("content_alternative_id")
        if row["phase"] != "video" or not origin or origin in seen:
            continue
        if any(row.get(k) != state[k] for k in ("takes_fingerprint", "brief_fingerprint")):
            continue
        parent = parents.get(row.get("parent_selection_id"))
        if not parent:
            continue
        source = next((v for v in parent.get("video_sources", [])
                       if v["content_alternative_id"] == origin), None)
        if source is None:
            continue
        seen.add(origin)
        summary = {k: row[k] for k in ("analysis_id", "version", "summary", "phase")}
        summary["alternatives"] = [
            {k: v for k, v in alt.items() if k != "commands"} for alt in row["alternatives"]
        ]
        content = contents.get(parent.get("parent_selection_id"), {})
        name = next((v["title"] for v in content.get("audio_sources", [])
                     if v["alternative_id"] == origin), origin)
        saved.append({"source": dict(source, title=name), "analysis": summary})
    return saved


def _find_alternative(analysis: dict[str, Any] | None, alternative_id: str) -> dict[str, Any]:
    if not isinstance(analysis, dict):
        raise LibraryError("Analisi non trovata per questa fase.")
    for alt in analysis.get("alternatives", []):
        if alt.get("alternative_id") == alternative_id:
            return alt
    raise LibraryError(f"Alternativa non trovata: {alternative_id!r}.")


def get_state(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    key = "scope" if access is not None else "session"
    studio._keys(args, (key, "variant"))
    with studio.lock, studio.library() as lib:
        session, variant, tape, _, takes, _ = _resolve_context(studio, lib, args, access, key=key)
        return _compute_state(studio, lib, session, variant, tape, takes)


def save_brief(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    key = "scope" if access is not None else "session"
    studio._keys(args, (key, "variant", "workflow_version", "revision", "brief"))
    with studio.lock, studio.library() as lib, lib._write():
        session, variant, tape, _, takes, _ = _resolve_context(studio, lib, args, access, key=key)
        if access is not None:
            access.limit(access.montage.experiment_writes, 12)
        _check_revision(tape, args["revision"])
        try:
            brief = wf.validate_brief(args["brief"])
            brief_fp = wf.brief_fingerprint(brief)
        except wf.WorkflowValidationError as exc:
            raise LibraryError(str(exc)) from exc
        assert brief_fp is not None
        store.save_brief(
            lib.db,
            session,
            variant,
            expected_version=args["workflow_version"],
            brief=brief,
            brief_fp=brief_fp,
        )
        return _compute_state(studio, lib, session, variant, tape, takes)


def branded(payload, profile):
    """Replace presentation only. Keep source cues, emphasis, cuts and direction."""
    from . import style_profiles
    try:
        config = style_profiles.caption_config(style_profiles.resolve(profile, 1, {}))
    except style_profiles.StyleProfileError as exc:
        raise LibraryError(str(exc)) from exc
    result = deepcopy(payload)
    if not isinstance(result.get("alternatives"), list):
        raise LibraryError("Elenco proposte non valido.")
    for alt in result["alternatives"]:
        if not isinstance(alt, dict) or not isinstance(alt.get("commands", []), list):
            raise LibraryError("Proposta video non valida.")
        commands = wf._validate_commands(alt.get("commands", []), phase="video")
        commands = [c for c in commands if c["type"] not in
                    ("style.profile.apply", "caption.configure", "caption.style")]
        commands.append({"type": "style.profile.apply",
                         "payload": {"profile_id": profile, "version": 1, "overrides": {}}})
        alt.update(commands=commands, style_profile=profile, caption_settings=config)
    return result


def apply_brand(studio, args, access=None):
    key = "scope" if access is not None else "session"
    studio._keys(args, (key, "variant", "revision", "workflow_version", "profile_id"))
    with studio.mutation():
        with studio.library() as lib, lib._write():
            session, variant, tape, actor, takes, durations = _resolve_context(
                studio, lib, args, access, key=key)
            _check_revision(tape, args["revision"])
            if access is not None:
                access.limit(access.montage.experiment_writes, 12)
            state = _compute_state(studio, lib, session, variant, tape, takes)
            version = state["workflow_version"]
            if type(args["workflow_version"]) is not int or args["workflow_version"] != version:
                raise store.ConflictError("Workflow aggiornato. Ricarica le proposte.")
            video = state["phases"]["video"]
            lock = state["locks"].get("audio")
            if not lock or video["stale"] or not video.get("by_source") or state["locks"].get("video"):
                raise LibraryError("Servono proposte Video aggiornate e non bloccate.")
            profile = args["profile_id"]
            items = []
            for origin, analysis in video["by_source"].items():
                if analysis["parent_selection_id"] != lock["selection_id"]:
                    raise LibraryError("Selezione Audio cambiata.")
                payload = branded({k: analysis[k] for k in ("summary", "alternatives")}, profile)
                try:
                    normalized = wf.validate_analysis("video", payload, durations=durations,
                        parent_selection=lock, parent_clips=None, take_ids=set(durations))
                except wf.WorkflowValidationError as exc:
                    raise LibraryError(str(exc)) from exc
                normalized["content_alternative_id"] = origin
                ident = analysis["analysis_id"]
                if normalized["alternatives"] != analysis["alternatives"] or state["brand_profile"] != profile:
                    ident = f"ana-video-{uuid.uuid4().hex[:16]}"
                    store.save_analysis(lib.db, session, variant, expected_version=version, analysis_id=ident,
                        phase="video", payload=normalized, actor=actor, brief_fp=state["brief_fingerprint"],
                        takes_fp=state["takes_fingerprint"], parent_selection_id=lock["selection_id"])
                    version += 1
                for alt in normalized["alternatives"]:
                    candidate, _ = build_candidate_tape(studio, lib, session, variant, tape, state,
                                                        "video", ident, alt["alternative_id"])
                    if not candidate.view.clips or sum(c["end_ms"] - c["start_ms"]
                            for c in candidate.view.clips) > 180000:
                        raise LibraryError("Anteprima Video limitata a 3 minuti.")
                    items.append((ident, alt["alternative_id"]))
            if not 1 <= len(items) <= 16:
                raise LibraryError("Seleziona da 1 a 16 proposte video.")
            lib.db.execute("INSERT OR REPLACE INTO editorial_brand_v2 VALUES (?, ?, ?)",
                           (session, variant, profile))
        return studio.start_job(dict(kind="brand-previews", session=session, variant=variant,
            revision=tape.revision, workflow_version=version),
            request_scope=access.scope if access is not None else None, brand_items=items)


def save_analysis(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    key = "scope" if access is not None else "session"
    required = {key, "variant", "workflow_version", "revision", "phase", "summary", "alternatives"}
    optional = {"take_coverage", "parent_selection_id", "restore_cut", "content_alternative_id"}
    if not isinstance(args, dict) or not required.issubset(args) or not set(args).issubset(required | optional):
        raise LibraryError("Parametri non validi.")
    with studio.lock, studio.library() as lib, lib._write():
        session, variant, tape, actor, takes, durations = _resolve_context(
            studio, lib, args, access, key=key
        )
        if access is not None:
            access.limit(access.montage.experiment_writes, 12)
        _check_revision(tape, args["revision"])
        state = _compute_state(studio, lib, session, variant, tape, takes)
        if state["brief_fingerprint"] is None:
            raise LibraryError("Salva prima il brief editoriale.")
        phase = args["phase"]
        parent_selection: dict[str, Any] | None = None
        parent_clips: list[dict[str, Any]] | None = None
        parent_selection_id: str | None = None

        if phase not in ("audio", "video") and "content_alternative_id" in args:
            raise LibraryError("Origine montaggio ammessa solo per Audio o Video.")
        if phase == "audio":
            parent_selection = state["locks"].get("content")
            if not parent_selection:
                raise LibraryError("Seleziona e blocca prima la fase Contenuti.")
            parent_selection_id = parent_selection["selection_id"]
            if args.get("parent_selection_id") not in (None, parent_selection_id):
                raise store.ConflictError("Versione del blocco Contenuti superata. Rileggi lo stato.")
            content_ana = store.get_analysis(lib.db, session, variant, parent_selection["analysis_id"])
            choices = parent_selection.get("audio_sources", [parent_selection])
            origin = args.get("content_alternative_id")
            if len(choices) == 1 and origin is None:
                origin = parent_selection["alternative_id"]
            if origin not in [item["alternative_id"] for item in choices]:
                raise LibraryError("Specifica content_alternative_id tra i montaggi selezionati.")
            parent_alt = _find_alternative(content_ana, origin)
            parent_clips = parent_alt.get("clips")
        elif phase == "video":
            parent_selection = state["locks"].get("audio")
            if not parent_selection:
                raise LibraryError("Seleziona e blocca prima la fase Audio.")
            parent_selection_id = parent_selection["selection_id"]
            if args.get("parent_selection_id") not in (None, parent_selection_id):
                raise store.ConflictError("Versione del blocco Audio superata. Rileggi lo stato.")
            choices = parent_selection.get("video_sources", [parent_selection])
            origin = args.get("content_alternative_id")
            if origin is None and len(choices) == 1:
                origin = choices[0].get("content_alternative_id")
            if origin not in [item.get("content_alternative_id") for item in choices]:
                raise LibraryError("Indica content_alternative_id tra i ritmi scelti.")
        elif phase == "content":
            if args.get("parent_selection_id") is not None:
                raise LibraryError("La fase Contenuti non accetta parent_selection_id.")

        payload: dict[str, Any] = {
            "summary": args["summary"],
            "alternatives": args["alternatives"],
        }
        if "take_coverage" in args:
            payload["take_coverage"] = args["take_coverage"]

        try:
            request = args.get("restore_cut")
            if "restore_cut" in args:
                current = state["phases"]["content"]
                analysis = current.get("analysis")
                if (phase != "content" or args["alternatives"] != [] or "take_coverage" in args
                        or not isinstance(request, dict)
                        or set(request) != {"analysis_id", "alternative_id", "cut_id"}
                        or not analysis or current["analysis_stale"]
                        or analysis["analysis_id"] != request["analysis_id"]):
                    raise LibraryError("Ripristino non valido o analisi superata.")
                alternatives = deepcopy(analysis["alternatives"])
                target = _find_alternative({"alternatives": alternatives}, request["alternative_id"])
                cut_review.restore(target, request["cut_id"])
                for item in alternatives:
                    item.pop("duration_ms", None)
                payload.update(alternatives=alternatives, take_coverage=analysis["take_coverage"])
            if phase == "video":
                if state["brand_profile"]:
                    payload = branded(payload, state["brand_profile"])
                elif isinstance(payload.get("alternatives"), list):
                    # Default only new caption proposals without an explicit visual choice.
                    payload = deepcopy(payload)
                    for alt in payload["alternatives"]:
                        if not isinstance(alt, dict) or alt.get("style_profile") or alt.get("caption_settings"):
                            continue
                        commands = wf._validate_commands(alt.get("commands"), phase="video")
                        if any(c["type"] in ("caption.sources.generate", "caption.sources.set")
                               and "style" not in c["payload"] for c in commands) and not any(
                               c["type"] in ("style.profile.apply", "caption.configure", "caption.style")
                               for c in commands):
                            alt.update(branded({"alternatives": [alt]}, "ibrida_avorio")["alternatives"][0])
            normalized = wf.validate_analysis(
                phase,
                payload,
                durations=durations,
                parent_selection=parent_selection,
                parent_clips=parent_clips,
                take_ids=set(durations),
            )
            if phase in ("content", "audio"):
                evidence = load_evidence(lib, session, {c["asset_id"] for alt in normalized["alternatives"]
                                                       for c in alt["clips"]} | {c["asset_id"] for c in parent_clips or []}, text=True)
                for alt in normalized["alternatives"]:
                    if phase == "content":
                        cut_review.metrics(alt)
                    texts, edges, protected = cut_review.inspect(alt, evidence, durations)
                    if phase == "audio":
                        kept = cut_review.audio_metrics(alt, parent_clips, evidence, durations)
                        protected = protected and kept and alt["protected_words_ok"]
                    alt["protected_words_ok"] = protected and not alt.get("uncertain_edges")
                    if request and alt["alternative_id"] == request["alternative_id"]:
                        alt["assembled_text"] = " ".join(texts)[:8000]
                        alt["uncertain_edges"] = edges
                        alt["tradeoffs"] = "Taglio ripristinato. Riascolta i raccordi prima di selezionare."
        except wf.WorkflowValidationError as exc:
            raise LibraryError(str(exc)) from exc

        if phase in ("audio", "video") and origin:
            normalized["content_alternative_id"] = origin
        analysis_id = f"ana-{phase}-{uuid.uuid4().hex[:16]}"
        store.save_analysis(
            lib.db,
            session,
            variant,
            expected_version=args["workflow_version"],
            analysis_id=analysis_id,
            phase=phase,
            payload=normalized,
            actor=actor,
            brief_fp=state["brief_fingerprint"],
            takes_fp=state["takes_fingerprint"],
            parent_selection_id=parent_selection_id,
        )
        return _compute_state(studio, lib, session, variant, tape, takes)


_PREVIEW_TOKEN_RE = re.compile(r"[0-9a-f]{64}")


def _video_commands(video_alt: dict[str, Any]) -> list[dict[str, Any]]:
    """Return executable commands for a Video alternative, prepending its built-in style profile if unset."""
    cmds = list(video_alt.get("commands") or [])
    sp = video_alt.get("style_profile")
    if (
        isinstance(sp, str)
        and sp
        and not any(c.get("type") == "style.profile.apply" for c in cmds)
    ):
        try:
            style_profiles.builtin(sp, 1)
        except style_profiles.StyleProfileError:
            pass
        else:
            cmds.insert(
                0,
                {
                    "type": "style.profile.apply",
                    "payload": {"profile_id": sp, "version": 1, "overrides": {}},
                },
            )
    return cmds


def preview_path(studio: Any, lib: Any, session: str, variant: str, tape: Any, token: str) -> Path:
    if not isinstance(token, str) or not _PREVIEW_TOKEN_RE.fullmatch(token):
        raise LibraryError("Token anteprima non valido.")
    folder = studio._artifact(lib, session, variant, tape, "review").parent
    path = folder / f"wf-preview-{token}.mp4"
    if path.is_symlink():
        raise LibraryError("Percorso anteprima non sicuro.")
    return path


def build_candidate_tape(
    studio: Any,
    lib: Any,
    session: str,
    variant: str,
    tape: Any,
    state: dict[str, Any],
    phase: str,
    analysis_id: str,
    alternative_id: str,
) -> tuple[Any, str]:
    """Build an in-memory candidate ``ProjectTape`` and deterministic preview token.

    Never saves to SQLite, never modifies ``tape``, and never allows
    ``timeline.approve`` or commands outside ``MONTAGE_EDIT_TYPES``.
    """
    if phase not in ("content", "audio", "video"):
        raise LibraryError(f"Fase non supportata per l'anteprima: {phase!r}.")
    analysis = store.get_analysis(lib.db, session, variant, analysis_id)
    if analysis is None or analysis.get("phase") != phase:
        raise LibraryError("Analisi non trovata per questa fase.")
    alt = _find_alternative(analysis, alternative_id)

    proposed = tape

    def _apply_cmd(cmd_type: str, cmd_payload: dict[str, Any]) -> None:
        nonlocal proposed
        if cmd_type == "timeline.approve" or cmd_type not in MONTAGE_EDIT_TYPES:
            raise LibraryError(f"Comando non consentito nell'anteprima: {cmd_type!r}.")
        try:
            proposed = studio.edit_tape(lib, session, proposed, cmd_type, cmd_payload)
        except ProjectFormatError as exc:
            raise LibraryError(f"Comando {cmd_type} non valido: {exc}") from exc

    if phase == "content":
        applied_clips = _strip_clips(alt["clips"])
        applied_cmds: list[dict[str, Any]] = []
        _apply_cmd("clip.replace", {"clips": applied_clips})
    elif phase == "audio":
        applied_clips = _strip_clips(alt["clips"])
        applied_cmds = list(alt.get("commands") or [])
        _apply_cmd("clip.replace", {"clips": applied_clips})
        for cmd in applied_cmds:
            _apply_cmd(cmd["type"], cmd["payload"])
    elif phase == "video":
        audio_lock = state["locks"].get("audio")
        parent_id = analysis.get("parent_selection_id")
        if parent_id and parent_id != (audio_lock or {}).get("selection_id"):
            if not any(item["analysis"]["analysis_id"] == analysis_id
                       for item in state.get("previous_video_sources", [])):
                raise LibraryError("Proposta non disponibile per queste sorgenti.")
            audio_lock = store.get_selection(lib.db, session, variant, parent_id)
            if not audio_lock or audio_lock.get("phase") != "audio":
                raise LibraryError("Selezione Audio precedente non disponibile.")
        if not audio_lock:
            raise LibraryError("Selezione Audio bloccata richiesta per l'anteprima Video.")
        if audio_lock.get("video_sources"):
            origin = analysis.get("content_alternative_id")
            audio_lock = next(
                (
                    source
                    for source in audio_lock["video_sources"]
                    if source["content_alternative_id"] == origin
                ),
                None,
            )
            if not audio_lock:
                raise LibraryError("Ritmo Audio del Video non trovato.")
        audio_ana = store.get_analysis(lib.db, session, variant, audio_lock["analysis_id"])
        audio_alt = _find_alternative(audio_ana, audio_lock["alternative_id"])
        applied_clips = _strip_clips(audio_alt["clips"])
        applied_cmds = list(audio_alt.get("commands") or []) + _video_commands(alt)
        _apply_cmd("clip.replace", {"clips": applied_clips})
        for cmd in applied_cmds:
            _apply_cmd(cmd["type"], cmd["payload"])

    # Hash base tape digest + exact applied clips/commands (not random event_ids from edit_tape).
    base_digest = chain(tape)[tape.history_cursor]
    key_payload = json.dumps(
        {
            "v": 1,
            "size": [360, 640],
            "base": base_digest,
            "clips": applied_clips,
            "commands": applied_cmds,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    token = hashlib.sha256(key_payload).hexdigest()
    return proposed, token


def get_alternative(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    key = "scope" if access is not None else "session"
    studio._keys(args, (key, "variant", "analysis_id", "alternative_id"))
    with studio.lock, studio.library() as lib:
        session, variant, tape, _, takes, _ = _resolve_context(studio, lib, args, access, key=key)
        analysis = store.get_analysis(lib.db, session, variant, args["analysis_id"])
        alt = _find_alternative(analysis, args["alternative_id"])
        assert analysis is not None
        review = {}
        if analysis["phase"] == "content":
            evidence = load_evidence(lib, session, {c["asset_id"] for c in alt["clips"]}, text=True)
            texts, edges, checked = cut_review.inspect(
                alt, evidence, {t["asset_id"]: t["metadata"]["duration_ms"] for t in takes})
            items = []
            for cut in cut_review.cuts_for(alt):
                try:
                    index = cut_review.position(alt["clips"], cut)
                except wf.WorkflowValidationError:
                    index = None
                items.append(dict(cut, insert_at=index))
            budget = 16000
            for i, t in enumerate(texts):
                texts[i] = t[:budget]
                budget -= len(texts[i])
            review = {"clip_texts": texts, "cuts": items,
                      "edges": edges, "verified_timing": checked}
        preview_token: str | None = None
        rendered_visuals: list[dict[str, Any]] = []
        if analysis["phase"] in ("content", "audio", "video"):
            try:
                state = _compute_state(studio, lib, session, variant, tape, takes)
                candidate, candidate_token = build_candidate_tape(
                    studio,
                    lib,
                    session,
                    variant,
                    tape,
                    state,
                    analysis["phase"],
                    analysis["analysis_id"],
                    alt["alternative_id"],
                )
                cached = preview_path(studio, lib, session, variant, tape, candidate_token)
                if cached.is_file() and not cached.is_symlink():
                    preview_token = candidate_token
                if (
                    analysis["phase"] == "video"
                    and (candidate.view.style_profile or {}).get("profile_id") == "ibrida_avorio"
                ):
                    cues = multi_output_captions(candidate)
                    rendered_visuals = [
                        {
                            "output_start_ms": start,
                            "duration_ms": max(100, stop - start),
                            "kind": (
                                f"avorio · {tag}"
                                if tag in ("receipt", "code", "rules", "check")
                                else "titolo animato"
                            ),
                            "label": title,
                            "reason": (
                                "Inserto avorio generato dal profilo ibrida_avorio"
                                if tag in ("receipt", "code", "rules", "check")
                                else f"Intestazione animata ({tag}) generata dal profilo ibrida_avorio"
                            ),
                        }
                        for start, stop, tag, title in avorio.plan(cues)
                    ]
            except (LibraryError, ProjectFormatError, OSError):
                preview_token = None
                rendered_visuals = []
        return {
            "alternative_id": alt["alternative_id"],
            "review": review,
            "preview_token": preview_token,
            "rendered_visuals": rendered_visuals,
            "session": session,
            "variant": variant,
            "analysis_id": analysis["analysis_id"],
            "phase": analysis["phase"],
            "version": analysis["version"],
            "actor": analysis["actor"],
            "created_at": analysis["created_at"],
            "alternative": alt,
            "take_coverage": analysis.get("take_coverage"),
            "revision": tape.revision,
        }


def select_alternative(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    key = "scope" if access is not None else "session"
    required = {
        key,
        "variant",
        "workflow_version",
        "revision",
        "phase",
        "analysis_id",
        "alternative_id",
        "reason",
    }
    optional = {"decision_mode", "alternative_ids", "audio_choices"}
    if not isinstance(args, dict) or not required.issubset(args) or not set(args).issubset(required | optional):
        raise LibraryError("Parametri non validi.")
    with studio.lock, studio.library() as lib, lib._write():
        session, variant, tape, actor, takes, _ = _resolve_context(
            studio, lib, args, access, key=key
        )
        if access is not None:
            access.limit(access.montage.experiment_writes, 12)
        _check_revision(tape, args["revision"])
        state = _compute_state(studio, lib, session, variant, tape, takes)
        if state["brief_fingerprint"] is None:
            raise LibraryError("Salva prima il brief editoriale.")
        phase = args["phase"]
        analysis = store.get_analysis(lib.db, session, variant, args["analysis_id"])
        if analysis is None or analysis.get("phase") != phase:
            raise LibraryError("Analisi non trovata per questa fase.")

        # Ensure the analysis is still aligned with current brief/takes and upstream lock.
        if (
            analysis.get("brief_fingerprint") != state["brief_fingerprint"]
            or analysis.get("takes_fingerprint") != state["takes_fingerprint"]
        ):
            raise store.ConflictError("Analisi obsoleta rispetto a brief o take correnti.")

        parent_selection_id: str | None = None
        if phase == "audio":
            parent_lock = state["locks"].get("content")
            if not parent_lock:
                raise LibraryError("Seleziona e blocca prima la fase Contenuti.")
            parent_selection_id = parent_lock["selection_id"]
            if analysis.get("parent_selection_id") != parent_selection_id:
                raise store.ConflictError("Analisi Audio basata su un blocco Contenuti superato.")
        elif phase == "video":
            parent_lock = state["locks"].get("audio")
            if not parent_lock:
                raise LibraryError("Seleziona e blocca prima la fase Audio.")
            parent_selection_id = parent_lock["selection_id"]
            if analysis.get("parent_selection_id") != parent_selection_id:
                raise store.ConflictError("Analisi Video basata su un blocco Audio superato.")

        if "alternative_ids" in args:
            ids = args["alternative_ids"]
            if (phase != "content" or not isinstance(ids, list) or not 1 <= len(ids) <= 4
                    or not all(isinstance(x, str) for x in ids) or len(set(ids)) != len(ids)
                    or ids[0] != args["alternative_id"]
                    or (state["phases"]["content"]["analysis"] or {}).get("analysis_id") != args["analysis_id"]):
                raise LibraryError("Selezione non valida. Scegli da uno a quattro montaggi correnti.")
        # Server always assigns actor; MCP callers cannot claim human click.
        decision_mode = "delegated" if access is not None else args.get("decision_mode", "human")
        try:
            selection_payload = wf.validate_selection(
                phase,
                analysis,
                args["alternative_id"],
                args["reason"],
                decision_mode=decision_mode,
            )
        except wf.WorkflowValidationError as exc:
            raise LibraryError(str(exc)) from exc

        if phase == "content" and "alternative_ids" in args:
            selection_payload["audio_sources"] = [
                {k: item[k] for k in ("alternative_id", "title", "duration_ms")}
                for item in (_find_alternative(analysis, aid) for aid in args["alternative_ids"])
            ]
        if "audio_choices" in args:
            refs = args["audio_choices"]
            if phase != "audio" or not isinstance(refs, list) or not 1 <= len(refs) <= 4:
                raise LibraryError("Scegli da uno a quattro ritmi Audio.")
            audio = state["phases"]["audio"]
            current = audio["by_source"] or {"single": audio["analysis"]}
            sources = []
            seen = set()
            for ref in refs:
                if not isinstance(ref, dict) or set(ref) != {"analysis_id", "alternative_id"}:
                    raise LibraryError("Riferimento Audio non valido.")
                row = next((r for r in current.values() if r and r["analysis_id"] == ref["analysis_id"]), None)
                if not row or row.get("parent_selection_id") != parent_selection_id:
                    raise LibraryError("Analisi Audio non corrente.")
                source = row.get("content_alternative_id")
                if not source or source in seen:
                    raise LibraryError("Scegli un solo ritmo per montaggio.")
                seen.add(source)
                alt = _find_alternative(row, ref["alternative_id"])
                sources.append({**ref, "content_alternative_id": source, "title": alt["title"],
                                "duration_ms": alt["duration_ms"], "clip_count": len(alt["clips"])})
            if any(refs[0][key] != args[key] for key in refs[0]):
                raise LibraryError("La prima scelta deve corrispondere al ritmo indicato.")
            selection_payload["video_sources"] = sources
        if phase in ("audio", "video") and "content_alternative_id" in analysis:
            selection_payload["content_alternative_id"] = analysis["content_alternative_id"]
        selection_id = f"sel-{phase}-{uuid.uuid4().hex[:16]}"
        store.save_selection(
            lib.db,
            session,
            variant,
            expected_version=args["workflow_version"],
            selection_id=selection_id,
            phase=phase,
            payload=selection_payload,
            actor=actor,
            analysis_id=analysis["analysis_id"],
            brief_fp=state["brief_fingerprint"],
            takes_fp=state["takes_fingerprint"],
            parent_selection_id=parent_selection_id,
        )
        return _compute_state(studio, lib, session, variant, tape, takes)


def _strip_clips(clips: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"asset_id": c["asset_id"], "start_ms": c["start_ms"], "end_ms": c["end_ms"]}
        for c in clips
    ]


def apply_selection(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    """Materialize a locked workflow selection onto ``ProjectTape`` atomically.

    Never approves or exports the montage. Every change is undoable through the
    existing ``ProjectTape`` history.
    """
    key = "scope" if access is not None else "session"
    studio._keys(args, (key, "variant", "workflow_version", "revision", "phase"))
    with studio.lock, studio.library() as lib, lib._write():
        session, variant, tape, _, takes, _ = _resolve_context(
            studio, lib, args, access, key=key
        )
        if access is not None:
            access.limit(access.starts, 12)
        _check_revision(tape, args["revision"])
        state = _compute_state(studio, lib, session, variant, tape, takes)
        if args["workflow_version"] != state["workflow_version"]:
            raise store.ConflictError("Versione del workflow superata. Rileggi lo stato.")
        phase = args["phase"]
        if phase not in wf.PHASES:
            raise LibraryError(f"Fase non applicabile: {phase!r}.")
        lock = state["locks"].get(phase)
        if not lock:
            raise LibraryError(f"La fase {phase} non ha una selezione valida e aggiornata.")

        if phase == "content" and len(lock.get("audio_sources", [])) > 1:
            raise LibraryError("Più montaggi in confronto. Scegli un risultato Audio prima di applicare.")
        if phase == "audio" and len(lock.get("video_sources", [])) > 1:
            raise LibraryError("Scegli il Video prima di applicare più ritmi.")
        applied_commands = 0
        proposed = tape

        def _apply_cmd(cmd_type: str, cmd_payload: dict[str, Any]) -> None:
            nonlocal proposed, applied_commands
            if cmd_type == "timeline.approve" or cmd_type not in MONTAGE_EDIT_TYPES:
                raise LibraryError(f"Comando non consentito in apply_selection: {cmd_type!r}.")
            try:
                proposed = studio.edit_tape(lib, session, proposed, cmd_type, cmd_payload)
            except ProjectFormatError as exc:
                raise LibraryError(f"Comando {cmd_type} non valido: {exc}") from exc
            applied_commands += 1

        if phase == "content":
            ana = store.get_analysis(lib.db, session, variant, lock["analysis_id"])
            alt = _find_alternative(ana, lock["alternative_id"])
            _apply_cmd("clip.replace", {"clips": _strip_clips(alt["clips"])})
        elif phase == "audio":
            ana = store.get_analysis(lib.db, session, variant, lock["analysis_id"])
            alt = _find_alternative(ana, lock["alternative_id"])
            _apply_cmd("clip.replace", {"clips": _strip_clips(alt["clips"])})
            for cmd in alt.get("commands") or []:
                _apply_cmd(cmd["type"], cmd["payload"])
        elif phase == "video":
            audio_lock = state["locks"].get("audio")
            if not audio_lock:
                raise LibraryError("Selezione Audio bloccata richiesta prima di applicare il Video.")
            if audio_lock.get("video_sources"):
                audio_lock = next((source for source in audio_lock["video_sources"]
                                   if source["content_alternative_id"] == lock.get("content_alternative_id")), None)
                if not audio_lock:
                    raise LibraryError("Ritmo Audio del Video non trovato.")
            audio_ana = store.get_analysis(lib.db, session, variant, audio_lock["analysis_id"])
            audio_alt = _find_alternative(audio_ana, audio_lock["alternative_id"])
            _apply_cmd("clip.replace", {"clips": _strip_clips(audio_alt["clips"])})
            for cmd in audio_alt.get("commands") or []:
                _apply_cmd(cmd["type"], cmd["payload"])
            video_ana = store.get_analysis(lib.db, session, variant, lock["analysis_id"])
            video_alt = _find_alternative(video_ana, lock["alternative_id"])
            for cmd in _video_commands(video_alt):
                _apply_cmd(cmd["type"], cmd["payload"])

        studio._check_sources(lib, session, proposed, verify=True)
        studio._save(lib, session, variant, proposed)
        updated_state = _compute_state(studio, lib, session, variant, proposed, takes)
        return {
            "workflow": updated_state,
            "revision": proposed.revision,
            "applied_commands": applied_commands,
        }


_VARIANT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,59}$")


def _clean_analysis_payload(archived: dict[str, Any]) -> dict[str, Any]:
    """Strip server metadata from a stored analysis so it can be re-validated cleanly."""
    alternatives = deepcopy(archived.get("alternatives") or [])
    for item in alternatives:
        item.pop("duration_ms", None)
    payload: dict[str, Any] = {
        "summary": archived.get("summary", ""),
        "alternatives": alternatives,
    }
    if archived.get("phase") == "content" and "take_coverage" in archived:
        payload["take_coverage"] = deepcopy(archived["take_coverage"])
    return payload


def _clean_selection_payload(sel: dict[str, Any]) -> dict[str, Any]:
    drop = {"selection_id", "phase", "version", "actor", "created_at", "brief_fingerprint", "takes_fingerprint", "parent_selection_id", "analysis_id"}
    return {k: deepcopy(v) for k, v in sel.items() if k not in drop}


def restore_analysis(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    """Non-destructively restore an archived analysis onto the current or a new variant.

    Always append-only: the active analysis stays preserved in history. When
    ``target_variant`` is provided, creates a new unapproved v11 variant, copies
    the current brief and any needed upstream locked chain (content/audio), and
    restores the archived analysis there without touching the source variant.
    """
    from . import montage_variants

    key = "scope" if access is not None else "session"
    required = {key, "variant", "workflow_version", "revision", "analysis_id"}
    optional = {"target_variant"}
    if not isinstance(args, dict) or not required.issubset(args) or not set(args).issubset(required | optional):
        raise LibraryError("Parametri non validi.")

    target_variant = args.get("target_variant")
    if target_variant is not None:
        if not isinstance(target_variant, str) or not _VARIANT_SLUG_RE.fullmatch(target_variant):
            raise LibraryError("Nome nuova variante non valido (usa solo a-z, 0-9, - e _).")

    with studio.lock, studio.library() as lib, lib._write():
        session, variant, tape, actor, takes, durations = _resolve_context(
            studio, lib, args, access, key=key
        )
        if access is not None:
            access.limit(access.montage.experiment_writes, 12)
        _check_revision(tape, args["revision"])
        state = _compute_state(studio, lib, session, variant, tape, takes)
        if args["workflow_version"] != state["workflow_version"]:
            raise store.ConflictError("Versione del workflow superata. Rileggi lo stato.")
        if state["brief_fingerprint"] is None or state["brief"] is None:
            raise LibraryError("Salva prima il brief editoriale.")

        archived = store.get_analysis(lib.db, session, variant, args["analysis_id"])
        if archived is None:
            raise LibraryError("Analisi nello storico non trovata.")
        phase = archived["phase"]
        if phase not in wf.PHASES:
            raise LibraryError(f"Fase non ripristinabile: {phase!r}.")

        raw_payload = _clean_analysis_payload(archived)

        if target_variant is None:
            parent_selection_obj: dict[str, Any] | None = None
            parent_selection_id: str | None = None
            parent_clips: list[dict[str, Any]] | None = None
            origin: str | None = None
            if phase == "audio":
                parent_selection_obj = state["locks"].get("content")
                if not parent_selection_obj:
                    raise LibraryError("Ripristina o blocca prima la fase Contenuti.")
                parent_selection_id = parent_selection_obj["selection_id"]
                content_ana = store.get_analysis(lib.db, session, variant, parent_selection_obj["analysis_id"])
                origin = archived.get("content_alternative_id") or parent_selection_obj.get("alternative_id")
                parent_alt = _find_alternative(content_ana, origin)
                parent_clips = parent_alt.get("clips")
            elif phase == "video":
                parent_selection_obj = state["locks"].get("audio")
                if not parent_selection_obj:
                    raise LibraryError("Ripristina o blocca prima la fase Audio.")
                parent_selection_id = parent_selection_obj["selection_id"]
                origin = archived.get("content_alternative_id") or parent_selection_obj.get("content_alternative_id")

            try:
                normalized = wf.validate_analysis(
                    phase,
                    raw_payload,
                    durations=durations,
                    parent_selection=parent_selection_obj,
                    parent_clips=parent_clips,
                    take_ids=set(durations),
                )
            except wf.WorkflowValidationError as exc:
                raise LibraryError(str(exc)) from exc

            if phase in ("audio", "video") and origin:
                normalized["content_alternative_id"] = origin

            new_id = f"ana-{phase}-{uuid.uuid4().hex[:16]}"
            store.save_analysis(
                lib.db,
                session,
                variant,
                expected_version=state["workflow_version"],
                analysis_id=new_id,
                phase=phase,
                payload=normalized,
                actor=actor,
                brief_fp=state["brief_fingerprint"],
                takes_fp=state["takes_fingerprint"],
                parent_selection_id=parent_selection_id,
            )
            return {
                "workflow": _compute_state(studio, lib, session, variant, tape, takes),
                "variant": variant,
                "phase": phase,
                "restored_analysis_id": new_id,
                "created_variant": False,
            }

        # Branch into a brand-new variant without mutating the source variant.
        if target_variant == variant:
            raise LibraryError("Scegli un nome diverso dalla variante corrente.")
        new_tape = montage_variants.create(lib, session, target_variant)
        if access is not None:
            access.variants.add(target_variant)
            access.agent_variants.add(target_variant)

        raw_src = store.load_raw(lib.db, session, variant)
        sel_by_id = {s["selection_id"]: s for s in raw_src["selections"]}
        brief = deepcopy(state["brief"])
        brief_fp = state["brief_fingerprint"]
        takes_fp = state["takes_fingerprint"]

        ver = store.save_brief(
            lib.db,
            session,
            target_variant,
            expected_version=0,
            brief=brief,
            brief_fp=brief_fp,
        )

        def _copy_chain_selection(src_sel: dict[str, Any], parent_sel_id: str | None) -> tuple[str, dict[str, Any]]:
            nonlocal ver
            src_ana = store.get_analysis(lib.db, session, variant, src_sel["analysis_id"])
            if src_ana is None:
                raise LibraryError("Catena storica incompleta per creare la nuova variante.")
            new_ana_id = f"ana-{src_ana['phase']}-{uuid.uuid4().hex[:16]}"
            ana_copy = _clean_analysis_payload(src_ana)
            if src_ana.get("content_alternative_id"):
                ana_copy["content_alternative_id"] = src_ana["content_alternative_id"]
            ver = store.save_analysis(
                lib.db,
                session,
                target_variant,
                expected_version=ver,
                analysis_id=new_ana_id,
                phase=src_ana["phase"],
                payload=ana_copy,
                actor=actor,
                brief_fp=brief_fp,
                takes_fp=takes_fp,
                parent_selection_id=parent_sel_id,
            )
            new_sel_id = f"sel-{src_sel['phase']}-{uuid.uuid4().hex[:16]}"
            sel_copy = _clean_selection_payload(src_sel)
            ver = store.save_selection(
                lib.db,
                session,
                target_variant,
                expected_version=ver,
                selection_id=new_sel_id,
                phase=src_sel["phase"],
                payload=sel_copy,
                actor=actor,
                analysis_id=new_ana_id,
                brief_fp=brief_fp,
                takes_fp=takes_fp,
                parent_selection_id=parent_sel_id,
            )
            return new_sel_id, src_ana

        target_parent_sel_obj: dict[str, Any] | None = None
        target_parent_sel_id: str | None = None
        parent_clips = None
        origin = archived.get("content_alternative_id")

        if phase == "audio":
            src_c_sel = sel_by_id.get(archived.get("parent_selection_id") or "") or state["locks"].get("content")
            if not src_c_sel:
                raise LibraryError("Selezione Contenuti sorgente non trovata per questa analisi Audio.")
            target_parent_sel_id, src_c_ana = _copy_chain_selection(src_c_sel, None)
            target_parent_sel_obj = store.get_selection(lib.db, session, target_variant, target_parent_sel_id) if hasattr(store, "get_selection") else {**src_c_sel, "selection_id": target_parent_sel_id}
            origin = origin or src_c_sel.get("alternative_id")
            parent_clips = _find_alternative(src_c_ana, origin).get("clips")
        elif phase == "video":
            src_a_sel = sel_by_id.get(archived.get("parent_selection_id") or "") or state["locks"].get("audio")
            if not src_a_sel:
                raise LibraryError("Selezione Audio sorgente non trovata per questa analisi Video.")
            src_c_sel = sel_by_id.get(src_a_sel.get("parent_selection_id") or "") or state["locks"].get("content")
            if not src_c_sel:
                raise LibraryError("Selezione Contenuti sorgente non trovata per questa analisi Video.")
            new_c_sel_id, _ = _copy_chain_selection(src_c_sel, None)
            target_parent_sel_id, _ = _copy_chain_selection(src_a_sel, new_c_sel_id)
            target_parent_sel_obj = {**src_a_sel, "selection_id": target_parent_sel_id}
            origin = origin or src_a_sel.get("content_alternative_id")

        try:
            normalized = wf.validate_analysis(
                phase,
                raw_payload,
                durations=durations,
                parent_selection=target_parent_sel_obj,
                parent_clips=parent_clips,
                take_ids=set(durations),
            )
        except wf.WorkflowValidationError as exc:
            raise LibraryError(str(exc)) from exc

        if phase in ("audio", "video") and origin:
            normalized["content_alternative_id"] = origin

        new_id = f"ana-{phase}-{uuid.uuid4().hex[:16]}"
        store.save_analysis(
            lib.db,
            session,
            target_variant,
            expected_version=ver,
            analysis_id=new_id,
            phase=phase,
            payload=normalized,
            actor=actor,
            brief_fp=brief_fp,
            takes_fp=takes_fp,
            parent_selection_id=target_parent_sel_id,
        )
        return {
            "workflow": _compute_state(studio, lib, session, target_variant, new_tape, takes),
            "variant": target_variant,
            "phase": phase,
            "restored_analysis_id": new_id,
            "created_variant": True,
        }
