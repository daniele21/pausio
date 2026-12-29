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

from .brand_outro import tail_ms
from . import motion_ac
from . import avorio
from . import cut_review
from . import style_profiles
from . import timeline_remap
from .project_commands import ProjectFormatError, multi_output_captions, multi_output_graphics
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
    state["brand_outros"] = dict(lib.db.execute(
        "SELECT profile_id, template FROM editorial_outro_v1 WHERE session=? AND variant=?",
        (session, variant)))
    # A pack is scoped by explicit usage in this variant. Never attach topic
    # specific copy to unrelated sessions, or change existing proposal IDs.
    if state["brand_profile"] and any(
        c["type"] == "style.outro.set" and c["payload"].get("template") in ("A", "B")
        for analysis in (state["phases"]["video"].get("by_source") or {}).values()
        for alt in analysis.get("alternatives", []) for c in alt.get("commands", [])
    ):
        state["brand_outros"].setdefault(state["brand_profile"], "A")
    state["brand_default"] = "moltisanti_signature"
    state["brand_outros"].setdefault("moltisanti_signature", "A")
    state["director_outro"] = {
        "template": state["brand_outros"].get(state["brand_profile"] or state["brand_default"], "A"),
        "instruction": "Read the brief and selected transcript only. Write a new concrete closing thesis in the speaker's language per Video. Send style.outro.set payload {text, topic} (A up to 96, B up to 48 characters, topic optional up to 28). Never reuse prior copy or invent claims.",
    }
    state["brand_catalog"] = _all_brand_profiles(lib.db)
    tokens = style_profiles.resolve("editorial_tech", 1, motion_ac.OVERRIDES)
    state["brand_catalog"].insert(1, dict(profile_id=motion_ac.PROFILE, version=1,
        label="Moltisanti A+C", custom=False, tokens=tokens,
        graphic_defaults=style_profiles.graphic_defaults(tokens),
        intent="A · Riquadro sul parlato. C · Schema a schermo intero. Usa solo parole temporizzate delle clip scelte."))
    state["director_motion"] = dict(profile_id=motion_ac.PROFILE,
        instruction="Read the locked transcript and brief. Use motion_a or motion_c beats only for useful evidence. "
                    "A label: kicker|first|second. C label: heading|input|node|output. "
                    "Use output ms and the scene catalog bounds. Without beats only conservative local suggestions are generated.")
    from . import sound_profile
    if (state["brand_profile"] or state["brand_default"]) == sound_profile.BRAND:
        state["sound_profile"] = sound_profile.read(
            lib.db, session, variant, state["director_outro"]["template"])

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


def _all_brand_profiles(db: Any) -> list[dict[str, Any]]:
    builtins = [{**p, "custom": False} for p in style_profiles.catalog()["profiles"]]
    signature = next(p for p in builtins if p["profile_id"] == "moltisanti_signature")
    ivory = next(p for p in builtins if p["profile_id"] == "ibrida_avorio")
    signature.update(tokens=deepcopy(ivory["tokens"]), graphic_defaults=deepcopy(ivory["graphic_defaults"]),
                     intent="Ibrida Avorio C2 · Chiusura editoriale A o Navy B con frase del Director.")
    return [signature] + [p for p in builtins if p is not signature] + store.list_custom_brands(db)


def _brand_meta() -> dict[str, Any]:
    from .captions import CAPTION_BEHAVIORS, CAPTION_FONTS, CAPTION_WEIGHTS
    return {
        "fonts": list(CAPTION_FONTS),
        "behaviors": list(CAPTION_BEHAVIORS),
        "weights": list(CAPTION_WEIGHTS),
        "treatments": list(style_profiles.CAPTION_TREATMENTS),
        "anchors": list(style_profiles.GRAPHIC_ANCHORS),
        "easings": list(style_profiles.EASINGS),
    }


def list_brand_profiles(studio: Any, args: dict[str, Any] | None = None) -> dict[str, Any]:
    if args is not None and (not isinstance(args, dict) or set(args)):
        raise LibraryError("Parametri non validi.")
    with studio.lock, studio.library() as lib:
        return {"profiles": _all_brand_profiles(lib.db), **_brand_meta()}


def save_brand_profile(studio: Any, args: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise LibraryError("Parametri non validi.")
    allowed = {"profile_id", "label", "intent", "base_profile_id", "tokens"}
    if not {"label", "tokens"}.issubset(args) or not set(args).issubset(allowed):
        raise LibraryError("Campi profilo non validi.")
    label = args["label"]
    if not isinstance(label, str) or not 1 <= len(label.strip()) <= 80:
        raise LibraryError("Inserisci un nome per lo stile (1–80 caratteri).")
    label = label.strip()
    intent = args.get("intent", "")
    if not isinstance(intent, str) or len(intent.strip()) > 240:
        raise LibraryError("La descrizione non può superare 240 caratteri.")
    intent = intent.strip()
    base_id = args.get("base_profile_id")
    if base_id is not None and (not isinstance(base_id, str) or base_id not in style_profiles.PROFILE_IDS):
        raise LibraryError("Profilo base non valido.")
    raw_id = args.get("profile_id")
    if raw_id is None or raw_id == "":
        profile_id = f"custom_{uuid.uuid4().hex[:10]}"
    else:
        if not isinstance(raw_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,47}", raw_id):
            raise LibraryError("ID profilo non valido.")
        if raw_id in style_profiles.PROFILE_IDS:
            raise LibraryError("Non puoi sovrascrivere uno stile di sistema: duplicalo per crearne uno personalizzato.")
        profile_id = raw_id
    try:
        tokens = style_profiles.validate_tokens(args["tokens"])
    except style_profiles.StyleProfileError as exc:
        raise LibraryError(str(exc)) from exc
    with studio.mutation(), studio.library() as lib, lib._write():
        saved = store.upsert_custom_brand(lib.db, profile_id, label, intent, base_id, tokens)
        return {"profile": saved, "profiles": _all_brand_profiles(lib.db), **_brand_meta()}


def delete_brand_profile(studio: Any, args: dict[str, Any]) -> dict[str, Any]:
    studio._keys(args, ("profile_id",))
    profile_id = args["profile_id"]
    if not isinstance(profile_id, str) or profile_id in style_profiles.PROFILE_IDS:
        raise LibraryError("Non puoi eliminare uno stile di sistema.")
    with studio.mutation(), studio.library() as lib, lib._write():
        if not store.delete_custom_brand(lib.db, profile_id):
            raise LibraryError("Stile personalizzato non trovato.")
        return {"deleted": profile_id, "profiles": _all_brand_profiles(lib.db), **_brand_meta()}


def _resolve_brand_apply(profile: str, db: Any = None) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Return (builtin_profile_id, overrides, caption_config) for builtin or custom brand profiles."""
    if profile == motion_ac.PROFILE:
        tokens = style_profiles.resolve("editorial_tech", 1, motion_ac.OVERRIDES)
        return "editorial_tech", dict(motion_ac.OVERRIDES), style_profiles.caption_config(tokens)
    if profile == "moltisanti_signature":
        # Compile to the existing renderer without mutating historical v1 tapes.
        profile = "ibrida_avorio"
    if profile in style_profiles.PROFILE_IDS:
        return profile, {}, style_profiles.caption_config(style_profiles.resolve(profile, 1, {}))
    custom = store.get_custom_brand(db, profile) if db is not None else None
    if custom is None:
        raise style_profiles.StyleProfileError("Profilo del brand non trovato.")
    base_id = custom.get("base_profile_id") or "clean_tech"
    if base_id not in style_profiles.PROFILE_IDS:
        base_id = "clean_tech"
    base_tokens = style_profiles.builtin(base_id, 1)["tokens"]
    overrides: dict[str, Any] = {}
    for key in style_profiles.OVERRIDABLE:
        group, field = key.split(".")
        value = custom["tokens"][group][field]
        if value != base_tokens[group][field]:
            overrides[key] = value
    resolved = style_profiles.resolve(base_id, 1, overrides)
    return base_id, overrides, style_profiles.caption_config(resolved)


def branded(payload, profile, *, db=None):
    """Replace presentation only. Keep source cues, emphasis, cuts and direction."""
    from . import style_profiles
    try:
        base_id, overrides, config = _resolve_brand_apply(profile, db=db)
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
                         "payload": {"profile_id": base_id, "version": 1, "overrides": overrides}})
        alt.update(commands=commands, style_profile=base_id, caption_settings=config)
    return result


def _generate_motion(lib, session, variant, state, origin, durations, alternatives):
    _, _, audio = _video_audio_alt(lib, session, variant, state, {"content_alternative_id": origin})
    if not audio:
        raise LibraryError("Selezione Audio non disponibile per A+C.")
    for alt in alternatives:
        clips = alt.get("clips") or audio["clips"]
        evidence = load_evidence(lib, session, {c["asset_id"] for c in clips}, text=True)
        words = cut_review.clip_words(clips, evidence, durations)
        try:
            motion_ac.plan(alt, state["brief"] or {}, clips, words)
            alt["commands"] = wf._validate_commands(alt["commands"], phase="video")
        except ValueError as exc:
            raise LibraryError(str(exc)) from exc


def apply_brand(studio, args, access=None):
    key = "scope" if access is not None else "session"
    fields = (key, "variant", "revision", "workflow_version", "profile_id")
    studio._keys(args, fields + (("outro",) if "outro" in args else ()))
    if "outro" in args and args["outro"] not in ("A", "B", "off"):
        raise LibraryError("Outro non valida.")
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
            if "outro" in args:
                lib.db.execute("INSERT OR REPLACE INTO editorial_outro_v1 VALUES (?, ?, ?, ?)",
                               (session, variant, profile, args["outro"]))
            items = []
            for origin, analysis in video["by_source"].items():
                if analysis["parent_selection_id"] != lock["selection_id"]:
                    raise LibraryError("Selezione Audio cambiata.")
                payload = branded({k: analysis[k] for k in ("summary", "alternatives")}, profile, db=lib.db)
                for alt in payload["alternatives"]:
                    alt.pop("duration_ms", None)
                try:
                    normalized = wf.validate_analysis("video", payload, durations=durations,
                        parent_selection=lock, parent_clips=None, take_ids=set(durations))
                except wf.WorkflowValidationError as exc:
                    raise LibraryError(str(exc)) from exc
                if profile == motion_ac.PROFILE:
                    _generate_motion(lib, session, variant, state, origin, durations, normalized["alternatives"])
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
                    if not candidate.view.clips or timeline_remap.total_output_ms(candidate.view.clips) + tail_ms(candidate) > 180000:
                        raise LibraryError("Anteprima Video limitata a 3 minuti.")
                    items.append((ident, alt["alternative_id"]))
            if not 1 <= len(items) <= 16:
                raise LibraryError("Seleziona da 1 a 16 proposte video.")
            lib.db.execute("INSERT OR REPLACE INTO editorial_brand_v2 VALUES (?, ?, ?)",
                           (session, variant, profile))
        return studio.start_job(dict(kind="brand-previews", session=session, variant=variant,
            revision=tape.revision, workflow_version=version),
            request_scope=access.scope if access is not None else None, brand_items=items)


def _video_audio_alt(
    lib: Any,
    session: str,
    variant: str,
    state: dict[str, Any],
    analysis: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Resolve (audio_lock, audio_analysis, audio_alternative) underlying a video analysis."""
    audio_lock = state["locks"].get("audio")
    parent_id = analysis.get("parent_selection_id")
    if parent_id and parent_id != (audio_lock or {}).get("selection_id"):
        audio_lock = store.get_selection(lib.db, session, variant, parent_id)
    if audio_lock and audio_lock.get("video_sources"):
        origin_cid = analysis.get("content_alternative_id")
        audio_lock = next(
            (s for s in audio_lock["video_sources"] if s.get("content_alternative_id") == origin_cid),
            None,
        )
    if not audio_lock:
        return None, None, None
    audio_ana = store.get_analysis(lib.db, session, variant, audio_lock["analysis_id"])
    if not audio_ana:
        return audio_lock, None, None
    try:
        audio_alt = _find_alternative(audio_ana, audio_lock["alternative_id"])
    except LibraryError:
        return audio_lock, audio_ana, None
    return audio_lock, audio_ana, audio_alt


def _resolve_edit_analysis(
    lib: Any,
    session: str,
    variant: str,
    state: dict[str, Any],
    phase: str,
    origin: str | None,
    req_analysis_id: Any,
) -> dict[str, Any] | None:
    """Resolve the target analysis for create_cut/create_speed.

    Content edits stay strict (non-stale active analysis only). Audio and Video
    edits also accept ``by_source[origin]`` or a stored analysis of the same
    phase and ``origin`` so edits stay anchored directly to the active proposal.
    """
    if not isinstance(req_analysis_id, str) or not req_analysis_id:
        return None
    if phase == "content":
        current = state["phases"]["content"]
        analysis = current.get("analysis")
        if not analysis or current["analysis_stale"] or analysis["analysis_id"] != req_analysis_id:
            return None
        return analysis
    phase_state = state["phases"][phase]
    by_source = phase_state.get("by_source") or {}
    candidate = by_source.get(origin) if origin in by_source else phase_state.get("analysis")
    if candidate and candidate.get("analysis_id") == req_analysis_id:
        return candidate
    stored = store.get_analysis(lib.db, session, variant, req_analysis_id)
    if stored and stored.get("phase") == phase:
        stored_origin = stored.get("content_alternative_id")
        if stored_origin is None or origin is None or stored_origin == origin:
            return stored
    return None


def _director_config(value, default):
    from .brand_outro import validate
    if not isinstance(value, dict):
        raise LibraryError("Configurazione outro mancante.")
    try:
        config = validate({"template": default, **value})
    except ValueError as exc:
        raise LibraryError(str(exc)) from exc
    if config["template"] != "off" and "text" not in config:
        raise LibraryError("AI Director: genera la frase finale dal brief e dal parlato selezionato.")
    return config


def save_analysis(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    key = "scope" if access is not None else "session"
    required = {key, "variant", "workflow_version", "revision", "phase", "summary", "alternatives"}
    optional = {"create_outro", "take_coverage", "parent_selection_id", "restore_cut", "create_cut", "create_speed", "content_alternative_id"}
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
            create_req = args.get("create_cut")
            speed_req = args.get("create_speed")
            created_alt_id: str | None = None
            if sum(k in args for k in ("restore_cut", "create_cut", "create_speed", "create_outro")) > 1:
                raise LibraryError("Usa una sola operazione tra restore_cut, create_cut e create_speed.")
            if "create_outro" in args:
                req = args["create_outro"]
                if (phase != "video" or args["alternatives"] != [] or not isinstance(req, dict)
                        or set(req) != {"analysis_id", "alternative_id", "outro"}
                        or state["locks"].get("video") or state["phases"]["video"]["stale"]):
                    raise LibraryError("Seleziona una proposta Video attiva e non bloccata.")
                analysis = state["phases"]["video"]["by_source"].get(origin)
                if not analysis or analysis["analysis_id"] != req["analysis_id"]:
                    raise LibraryError("Ricarica la proposta Video.")
                alternatives = deepcopy(analysis["alternatives"])
                if len(alternatives) >= 4:
                    raise LibraryError("Quattro proposte già presenti. Nessuna è stata sostituita.")
                for item in alternatives:
                    item.pop("duration_ms", None)
                clone = deepcopy(_find_alternative(analysis, req["alternative_id"]))
                clone.pop("duration_ms", None)
                created_alt_id = "outro-" + uuid.uuid4().hex[:16]
                config = _director_config(req["outro"], state["director_outro"]["template"])
                clone.update(alternative_id=created_alt_id, rank=len(alternatives)+1, identical_to=None,
                             title=clone["title"][:90] + " · Outro " + config["template"],
                             rationale=config.get("text", "Senza chiusura"), limitations="",
                             tradeoffs="Stesso parlato e grafica. Cambia la chiusura.")
                clone["commands"] = [c for c in clone["commands"] if c["type"] != "style.outro.set"]
                if not clone.get("style_profile") and not any(c["type"] == "style.profile.apply" for c in clone["commands"]):
                    clone = branded({"alternatives": [clone]}, "moltisanti_signature")["alternatives"][0]
                clone["commands"].append({"type": "style.outro.set", "payload": config})
                payload["alternatives"] = alternatives + [clone]
            elif "restore_cut" in args:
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
            elif "create_cut" in args:
                if phase not in ("content", "audio", "video") or args["alternatives"] != [] or "take_coverage" in args:
                    raise LibraryError("Taglio manuale non valido per questa fase.")
                allowed_cut = {"analysis_id", "alternative_id", "asset_id", "start_ms", "end_ms", "reason", "kind", "title", "replace_alternative_id", "overwrite"}
                required_cut = {"analysis_id", "alternative_id", "asset_id", "start_ms", "end_ms"}
                analysis = (
                    _resolve_edit_analysis(lib, session, variant, state, phase, origin if phase in ("audio", "video") else None, create_req.get("analysis_id"))
                    if isinstance(create_req, dict) else None
                )
                if (not isinstance(create_req, dict)
                        or not required_cut.issubset(create_req)
                        or not set(create_req).issubset(allowed_cut)
                        or not analysis):
                    raise LibraryError("Taglio manuale non valido o analisi superata.")
                overwrite = create_req.get("overwrite", False)
                if type(overwrite) is not bool:
                    raise LibraryError("overwrite deve essere booleano.")
                if overwrite and create_req.get("replace_alternative_id"):
                    raise LibraryError("overwrite e replace_alternative_id sono mutuamente esclusivi.")
                alternatives = deepcopy(analysis["alternatives"])
                base_alt = _find_alternative({"alternatives": alternatives}, create_req["alternative_id"])
                new_alt = deepcopy(base_alt)
                created_alt_id = base_alt["alternative_id"] if overwrite else f"alt-cut-{uuid.uuid4().hex[:8]}"
                raw_title = create_req.get("title")
                if isinstance(raw_title, str) and raw_title.strip():
                    title = raw_title.strip()[:120]
                elif overwrite:
                    title = base_alt["title"]
                else:
                    suffix = " (taglio)"
                    title = base_alt["title"][: 120 - len(suffix)] + suffix
                cut_kind = create_req.get("kind", "editorial")
                if cut_kind not in ("editorial", "acoustic"):
                    raise LibraryError("Tipo di taglio non valido.")
                cut_reason = create_req.get("reason")
                if not isinstance(cut_reason, str) or not cut_reason.strip():
                    cut_reason = "Taglio manuale"
                cut_reason = cut_reason.strip()[:300]
                if phase == "video":
                    base_clips = new_alt.get("clips")
                    if not base_clips:
                        _, _, audio_alt = _video_audio_alt(lib, session, variant, state, analysis)
                        if not audio_alt:
                            raise LibraryError("Clip di base della proposta Video non trovate.")
                        base_clips = audio_alt["clips"]
                    old_clips = deepcopy(base_clips)
                    work = {"clips": deepcopy(base_clips)}
                    cut_review.add_cut(
                        work,
                        create_req["asset_id"],
                        create_req["start_ms"],
                        create_req["end_ms"],
                        reason=cut_reason,
                        kind=cut_kind,
                        cut_id=f"manual-{uuid.uuid4().hex[:8]}",
                        audio_only=True,
                    )
                    new_alt["clips"] = work["clips"]
                    mapper = timeline_remap.build_clip_mapper(old_clips, new_alt["clips"])
                    if isinstance(new_alt.get("commands"), list):
                        new_alt["commands"] = timeline_remap.remap_commands(new_alt["commands"], mapper)
                    if isinstance(new_alt.get("visual_beats"), list):
                        new_alt["visual_beats"] = timeline_remap.remap_visual_beats(new_alt["visual_beats"], mapper)
                else:
                    old_clips = deepcopy(new_alt["clips"])
                    cut_review.add_cut(
                        new_alt,
                        create_req["asset_id"],
                        create_req["start_ms"],
                        create_req["end_ms"],
                        reason=cut_reason,
                        kind=cut_kind,
                        cut_id=f"manual-{uuid.uuid4().hex[:8]}",
                        audio_only=(phase == "audio"),
                    )
                    if phase == "audio" and isinstance(new_alt.get("commands"), list):
                        mapper = timeline_remap.build_clip_mapper(old_clips, new_alt["clips"])
                        new_alt["commands"] = timeline_remap.remap_commands(new_alt["commands"], mapper)
                new_alt["alternative_id"] = created_alt_id
                new_alt["title"] = title
                new_alt["rationale"] = (
                    f"{'Aggiornata' if overwrite else 'Derivata'} da '{base_alt['title']}' con taglio manuale "
                    f"{create_req['start_ms']}–{create_req['end_ms']} ms: {cut_reason}"
                )[:1000]
                new_alt["tradeoffs"] = (
                    "Proposta aggiornata con taglio manuale. Riascolta il raccordo o usa Annulla."
                    if overwrite
                    else "Taglio manuale salvato come nuova proposta. Riascolta il raccordo prima di selezionare."
                )
                if overwrite:
                    idx = next(i for i, a in enumerate(alternatives) if a["alternative_id"] == base_alt["alternative_id"])
                    new_alt["rank"] = base_alt["rank"]
                    alternatives[idx] = new_alt
                elif len(alternatives) < 4:
                    new_alt["rank"] = max(a["rank"] for a in alternatives) + 1
                    alternatives.append(new_alt)
                else:
                    replace_id = create_req.get("replace_alternative_id")
                    if replace_id:
                        if replace_id == base_alt["alternative_id"]:
                            raise LibraryError("Non puoi sostituire la stessa proposta di partenza.")
                        idx = next((i for i, a in enumerate(alternatives) if a["alternative_id"] == replace_id), None)
                        if idx is None:
                            raise LibraryError("Proposta da sostituire non trovata.")
                        new_alt["rank"] = alternatives[idx]["rank"]
                        alternatives[idx] = new_alt
                    else:
                        base_copy = deepcopy(base_alt)
                        base_copy["rank"] = 1
                        new_alt["rank"] = 2
                        alternatives = [base_copy, new_alt]
                for item in alternatives:
                    item.pop("duration_ms", None)
                payload.update(alternatives=alternatives)
                if phase == "content":
                    payload["take_coverage"] = analysis["take_coverage"]
            elif "create_speed" in args:
                if phase not in ("content", "audio", "video") or args["alternatives"] != [] or "take_coverage" in args:
                    raise LibraryError("Modifica velocità non valida per questa fase.")
                allowed_spd = {"analysis_id", "alternative_id", "asset_id", "start_ms", "end_ms",
                               "speed_pct", "muted", "reason", "title", "replace_alternative_id", "overwrite"}
                required_spd = {"analysis_id", "alternative_id", "asset_id", "start_ms", "end_ms", "speed_pct"}
                analysis = (
                    _resolve_edit_analysis(lib, session, variant, state, phase, origin if phase in ("audio", "video") else None, speed_req.get("analysis_id"))
                    if isinstance(speed_req, dict) else None
                )
                if (not isinstance(speed_req, dict)
                        or not required_spd.issubset(speed_req)
                        or not set(speed_req).issubset(allowed_spd)
                        or not analysis):
                    raise LibraryError("Modifica velocità non valida o analisi superata.")
                overwrite = speed_req.get("overwrite", False)
                if type(overwrite) is not bool:
                    raise LibraryError("overwrite deve essere booleano.")
                if overwrite and speed_req.get("replace_alternative_id"):
                    raise LibraryError("overwrite e replace_alternative_id sono mutuamente esclusivi.")
                alternatives = deepcopy(analysis["alternatives"])
                base_alt = _find_alternative({"alternatives": alternatives}, speed_req["alternative_id"])
                new_alt = deepcopy(base_alt)
                created_alt_id = base_alt["alternative_id"] if overwrite else f"alt-spd-{uuid.uuid4().hex[:8]}"
                speed_pct = speed_req["speed_pct"]
                muted = speed_req.get("muted", False)
                label = f"{speed_pct / 100:g}x"
                raw_title = speed_req.get("title")
                if isinstance(raw_title, str) and raw_title.strip():
                    title = raw_title.strip()[:120]
                elif overwrite:
                    title = base_alt["title"]
                else:
                    suffix = f" ({label})"
                    title = base_alt["title"][: 120 - len(suffix)] + suffix
                spd_reason = speed_req.get("reason")
                if not isinstance(spd_reason, str) or not spd_reason.strip():
                    spd_reason = f"Velocità {label}" + (" (muto)" if muted else "")
                if phase == "video":
                    base_clips = new_alt.get("clips")
                    if not base_clips:
                        _, _, audio_alt = _video_audio_alt(lib, session, variant, state, analysis)
                        if not audio_alt:
                            raise LibraryError("Clip di base della proposta Video non trovate.")
                        base_clips = audio_alt["clips"]
                    old_clips = deepcopy(base_clips)
                    work = {"clips": deepcopy(base_clips)}
                    cut_review.set_speed(
                        work,
                        speed_req["asset_id"],
                        speed_req["start_ms"],
                        speed_req["end_ms"],
                        speed_pct,
                        muted=muted,
                        reason=spd_reason,
                        audio_only=True,
                    )
                    new_alt["clips"] = work["clips"]
                    mapper = timeline_remap.build_clip_mapper(old_clips, new_alt["clips"])
                    if isinstance(new_alt.get("commands"), list):
                        new_alt["commands"] = timeline_remap.remap_commands(new_alt["commands"], mapper)
                    if isinstance(new_alt.get("visual_beats"), list):
                        new_alt["visual_beats"] = timeline_remap.remap_visual_beats(new_alt["visual_beats"], mapper)
                else:
                    old_clips = deepcopy(new_alt["clips"])
                    cut_review.set_speed(
                        new_alt,
                        speed_req["asset_id"],
                        speed_req["start_ms"],
                        speed_req["end_ms"],
                        speed_pct,
                        muted=muted,
                        reason=spd_reason,
                        audio_only=(phase == "audio"),
                    )
                    if phase == "audio" and isinstance(new_alt.get("commands"), list):
                        mapper = timeline_remap.build_clip_mapper(old_clips, new_alt["clips"])
                        new_alt["commands"] = timeline_remap.remap_commands(new_alt["commands"], mapper)
                new_alt["alternative_id"] = created_alt_id
                new_alt["title"] = title
                new_alt["rationale"] = (
                    f"{'Aggiornata' if overwrite else 'Derivata'} da '{base_alt['title']}' con velocità {label} "
                    f"su {speed_req['start_ms']}–{speed_req['end_ms']} ms"
                    + (" (audio silenziato)." if muted else ".")
                )[:1000]
                new_alt["tradeoffs"] = (
                    "Proposta aggiornata con velocità modificata. Verifica ritmo e audio o usa Annulla."
                    if overwrite
                    else "Velocità modificata come nuova proposta. Verifica ritmo e audio prima di selezionare."
                )
                if overwrite:
                    idx = next(i for i, a in enumerate(alternatives) if a["alternative_id"] == base_alt["alternative_id"])
                    new_alt["rank"] = base_alt["rank"]
                    alternatives[idx] = new_alt
                elif len(alternatives) < 4:
                    new_alt["rank"] = max(a["rank"] for a in alternatives) + 1
                    alternatives.append(new_alt)
                else:
                    replace_id = speed_req.get("replace_alternative_id")
                    if replace_id:
                        if replace_id == base_alt["alternative_id"]:
                            raise LibraryError("Non puoi sostituire la stessa proposta di partenza.")
                        idx = next((i for i, a in enumerate(alternatives) if a["alternative_id"] == replace_id), None)
                        if idx is None:
                            raise LibraryError("Proposta da sostituire non trovata.")
                        new_alt["rank"] = alternatives[idx]["rank"]
                        alternatives[idx] = new_alt
                    else:
                        base_copy = deepcopy(base_alt)
                        base_copy["rank"] = 1
                        new_alt["rank"] = 2
                        alternatives = [base_copy, new_alt]
                for item in alternatives:
                    item.pop("duration_ms", None)
                payload.update(alternatives=alternatives)
                if phase == "content":
                    payload["take_coverage"] = analysis["take_coverage"]
            motion_ids = set()
            if phase == "video" and not created_alt_id:
                payload = deepcopy(payload)
                prior = (state["phases"]["video"].get("by_source") or {}).get(origin, {})
                existing = {a["alternative_id"]: a for a in prior.get("alternatives", [])}
                for alt in payload["alternatives"] if isinstance(payload["alternatives"], list) else []:
                    if not isinstance(alt, dict):
                        continue
                    ident = alt.get("alternative_id")
                    old = existing.get(ident) if isinstance(ident, str) else None
                    if old and alt == {k:v for k,v in old.items() if k != "duration_ms"}:
                        continue
                    commands = alt.get("commands") or []
                    if not isinstance(commands, list) or not all(isinstance(c, dict) for c in commands):
                        raise LibraryError("Comandi Video non validi.")
                    explicit = alt.get("style_profile") or next(
                        (c["payload"].get("profile_id") for c in commands
                         if c.get("type") == "style.profile.apply" and isinstance(c.get("payload"), dict)), None)
                    profile = state["brand_profile"] or explicit or "moltisanti_signature"
                    if not isinstance(profile, str):
                        raise LibraryError("Profilo non valido.")
                    default = state["brand_outros"].get(profile, "A")
                    directive = next((c for c in commands if c.get("type") == "style.outro.set"), None)
                    if directive:
                        directive["payload"] = _director_config(directive.get("payload"), default)
                    elif (not old and profile == "moltisanti_signature" and default != "off"
                          and access is not None and any(c.get("type") in ("caption.sources.set", "caption.sources.generate") for c in commands)):
                        raise LibraryError("AI Director: leggi il brief e la trascrizione delle clip scelte. "
                                           "Genera una tesi conclusiva e invia style.outro.set con payload "
                                           "{text, topic} oppure template off se richiesto.")
                    if profile == motion_ac.PROFILE and isinstance(ident, str):
                        motion_ids.add(ident)
                    if state["brand_profile"] or profile == motion_ac.PROFILE or (profile == "moltisanti_signature" and not old
                            and (explicit or not alt.get("caption_settings"))):
                        alt.update(branded({"alternatives": [alt]}, profile, db=lib.db)["alternatives"][0])
            normalized = wf.validate_analysis(
                phase,
                payload,
                durations=durations,
                parent_selection=parent_selection,
                parent_clips=parent_clips,
                take_ids=set(durations),
            )
            if motion_ids:
                _generate_motion(lib, session, variant, state, origin, durations,
                                 [a for a in normalized["alternatives"] if a["alternative_id"] in motion_ids])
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
                    if created_alt_id and alt["alternative_id"] == created_alt_id:
                        if phase == "content":
                            alt["assembled_text"] = " ".join(texts)[:8000]
                        alt["uncertain_edges"] = edges
        except wf.WorkflowValidationError as exc:
            raise LibraryError(str(exc)) from exc

        if phase in ("audio", "video") and origin:
            normalized["content_alternative_id"] = origin
        if created_alt_id:
            target_alt = _find_alternative(normalized, created_alt_id)
            mem_analysis = dict(normalized, parent_selection_id=parent_selection_id)
            _materialize_alt(
                studio,
                lib,
                session,
                variant,
                tape,
                state,
                phase,
                mem_analysis,
                target_alt,
                audio_lock=parent_selection if phase == "video" else None,
            )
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
    outro = next((c["payload"] for c in cmds if c["type"] == "style.outro.set"), None)
    if outro is not None:
        cmds = deepcopy([c for c in cmds if c["type"] != "style.outro.set"])
        style = next((c for c in reversed(cmds) if c["type"] == "style.profile.apply"), None)
        if not style:
            raise LibraryError("Seleziona un profilo brand per la chiusura.")
        style["payload"]["outro"] = outro
    return cmds


def preview_path(studio: Any, lib: Any, session: str, variant: str, tape: Any, token: str) -> Path:
    if not isinstance(token, str) or not _PREVIEW_TOKEN_RE.fullmatch(token):
        raise LibraryError("Token anteprima non valido.")
    folder = studio._artifact(lib, session, variant, tape, "review").parent
    path = folder / f"wf-preview-{token}.mp4"
    if path.is_symlink():
        raise LibraryError("Percorso anteprima non sicuro.")
    return path


def _materialize_alt(
    studio: Any,
    lib: Any,
    session: str,
    variant: str,
    tape: Any,
    state: dict[str, Any],
    phase: str,
    analysis: dict[str, Any],
    alt: dict[str, Any],
    *,
    audio_lock: dict[str, Any] | None = None,
    allow_previous_video: bool = True,
) -> tuple[Any, list[dict[str, Any]], list[dict[str, Any]], int]:
    """Materialize an alternative onto an in-memory ``ProjectTape``.

    Returns ``(proposed_tape, applied_clips, applied_cmds, applied_count)``.
    Never mutates ``tape`` or writes to SQLite, and never allows
    ``timeline.approve`` or commands outside ``MONTAGE_EDIT_TYPES``.
    """
    proposed = tape
    applied_count = 0

    def _apply_cmd(cmd_type: str, cmd_payload: dict[str, Any]) -> None:
        nonlocal proposed, applied_count
        if cmd_type == "timeline.approve" or cmd_type not in MONTAGE_EDIT_TYPES:
            raise LibraryError(f"Comando non consentito nell'anteprima: {cmd_type!r}.")
        try:
            proposed = studio.edit_tape(lib, session, proposed, cmd_type, cmd_payload)
        except ProjectFormatError as exc:
            raise LibraryError(f"Comando {cmd_type} non valido: {exc}") from exc
        applied_count += 1

    if phase == "content":
        applied_clips = _strip_clips(alt["clips"])
        applied_cmds: list[dict[str, Any]] = []
        _apply_cmd("clip.replace", {"clips": applied_clips})
        _apply_clip_speeds(_apply_cmd, proposed, alt["clips"])
    elif phase == "audio":
        applied_clips = _strip_clips(alt["clips"])
        applied_cmds = list(alt.get("commands") or [])
        _apply_cmd("clip.replace", {"clips": applied_clips})
        _apply_clip_speeds(_apply_cmd, proposed, alt["clips"])
        for cmd in applied_cmds:
            _apply_cmd(cmd["type"], cmd["payload"])
    elif phase == "video":
        resolved_audio_lock = audio_lock if audio_lock is not None else state["locks"].get("audio")
        parent_id = analysis.get("parent_selection_id")
        analysis_id = analysis.get("analysis_id")
        if (
            allow_previous_video
            and audio_lock is None
            and parent_id
            and parent_id != (resolved_audio_lock or {}).get("selection_id")
        ):
            if not any(
                item["analysis"]["analysis_id"] == analysis_id
                for item in state.get("previous_video_sources", [])
            ):
                raise LibraryError("Proposta non disponibile per queste sorgenti.")
            resolved_audio_lock = store.get_selection(lib.db, session, variant, parent_id)
            if not resolved_audio_lock or resolved_audio_lock.get("phase") != "audio":
                raise LibraryError("Selezione Audio precedente non disponibile.")
        if not resolved_audio_lock:
            raise LibraryError("Selezione Audio bloccata richiesta per il Video.")
        if resolved_audio_lock.get("video_sources"):
            origin = analysis.get("content_alternative_id")
            resolved_audio_lock = next(
                (
                    source
                    for source in resolved_audio_lock["video_sources"]
                    if source["content_alternative_id"] == origin
                ),
                None,
            )
            if not resolved_audio_lock:
                raise LibraryError("Ritmo Audio del Video non trovato.")
        audio_ana = store.get_analysis(lib.db, session, variant, resolved_audio_lock["analysis_id"])
        audio_alt = _find_alternative(audio_ana, resolved_audio_lock["alternative_id"])
        inherited_audio_cmds = list(audio_alt.get("commands") or [])
        effective_clips = alt.get("clips") or audio_alt["clips"]
        if alt.get("clips"):
            audio_mapper = timeline_remap.build_clip_mapper(audio_alt["clips"], effective_clips)
            inherited_audio_cmds = timeline_remap.remap_commands(inherited_audio_cmds, audio_mapper)
        applied_clips = _strip_clips(effective_clips)
        sound = state.get("sound_profile")
        automatic = sound and sound["settings"].get("director", {}).get("automatic")
        # A previous score can extend beyond a shorter recut. Only release
        # unchanged Director placements in the private candidate before replacing clips.
        removals = []
        if automatic:
            from .sound_director import for_variant, managed_clips
            for clip_id in managed_clips(proposed.view):
                _apply_cmd("audio.remove", {"clip_id": clip_id})
                removals.append({"type": "audio.remove", "payload": {"clip_id": clip_id}})
        video_cmds = _video_commands(alt)
        # Clear previously applied scenes/graphics when a Video proposal supplies
        # replacements, so re-applying or previewing never collides with old ones.
        if any(c["type"] == "scene.template.add" for c in video_cmds):
            for existing in list(proposed.view.scene_templates):
                _apply_cmd("scene.template.remove", {"scene_id": existing["id"]})
                removals.append({"type": "scene.template.remove", "payload": {"scene_id": existing["id"]}})
        if any(c["type"] == "graphic.overlay.add" for c in video_cmds):
            for existing in list(proposed.view.graphic_overlays):
                _apply_cmd("graphic.overlay.remove", {"graphic_id": existing["id"]})
                removals.append({"type": "graphic.overlay.remove", "payload": {"graphic_id": existing["id"]}})
        applied_cmds = inherited_audio_cmds + video_cmds
        _apply_cmd("clip.replace", {"clips": applied_clips})
        _apply_clip_speeds(_apply_cmd, proposed, effective_clips)
        for cmd in applied_cmds:
            _apply_cmd(cmd["type"], cmd["payload"])
        if removals:
            applied_cmds = removals + applied_cmds
        if automatic:
            plan = for_variant(lib, proposed, sound, sound["profile_id"])
            if plan["missing"]:
                raise LibraryError("Sincronizza i suoni o disattiva la regia automatica: " +
                                   ", ".join(plan["missing"]))
            for command in plan["commands"]:
                _apply_cmd(command["type"], command["payload"])
            applied_cmds.extend(plan["commands"])
    else:
        raise LibraryError(f"Fase non supportata per la materializzazione: {phase!r}.")

    return proposed, applied_clips, applied_cmds, applied_count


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

    proposed, applied_clips, applied_cmds, _ = _materialize_alt(
        studio, lib, session, variant, tape, state, phase, analysis, alt
    )

    # Hash base tape digest + exact applied clips/commands (not random event_ids from edit_tape).
    base_digest = chain(tape)[tape.history_cursor]
    key_payload = json.dumps(
        {
            "v": 3 if (proposed.view.style_profile or {}).get("profile_id") == "ibrida_avorio" else 1,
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
        clip_words: list[list[dict[str, Any]]] = []
        source_clips: list[dict[str, Any]] | None = None
        audio_source: dict[str, Any] | None = None
        durations = {t["asset_id"]: t["metadata"]["duration_ms"] for t in takes}
        if analysis["phase"] == "content":
            evidence = load_evidence(lib, session, {c["asset_id"] for c in alt["clips"]}, text=True)
            texts, edges, checked = cut_review.inspect(alt, evidence, durations)
            clip_words = cut_review.clip_words(alt["clips"], evidence, durations)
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
            review = {"clip_texts": texts, "clip_words": clip_words, "cuts": items,
                      "edges": edges, "verified_timing": checked}
        elif analysis["phase"] == "audio":
            evidence = load_evidence(lib, session, {c["asset_id"] for c in alt["clips"]}, text=True)
            clip_words = cut_review.clip_words(alt["clips"], evidence, durations)
            review = {"clip_texts": [], "clip_words": clip_words, "cuts": [],
                      "edges": list(alt.get("uncertain_edges") or []), "verified_timing": bool(alt.get("protected_words_ok"))}
        elif analysis["phase"] == "video":
            state_for_vid = _compute_state(studio, lib, session, variant, tape, takes)
            audio_lock, audio_ana, audio_alt = _video_audio_alt(lib, session, variant, state_for_vid, analysis)
            effective_clips = alt.get("clips") or (audio_alt["clips"] if audio_alt else None)
            if effective_clips:
                source_clips = list(effective_clips)
                if audio_lock and audio_ana and audio_alt:
                    audio_source = {
                        "analysis_id": audio_ana["analysis_id"],
                        "alternative_id": audio_alt["alternative_id"],
                        "content_alternative_id": (
                            audio_ana.get("content_alternative_id")
                            or audio_lock.get("content_alternative_id")
                            or analysis.get("content_alternative_id")
                        ),
                    }
                evidence = load_evidence(lib, session, {c["asset_id"] for c in source_clips}, text=True)
                clip_words = cut_review.clip_words(source_clips, evidence, durations)
                review = {"clip_texts": [], "clip_words": clip_words, "cuts": [],
                          "edges": [], "verified_timing": bool(audio_alt.get("protected_words_ok") if audio_alt else True)}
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
                    and candidate.view.style_profile.get("version") == 1
                    and (candidate.view.caption_config or {}).get(
                        "behavior", candidate.view.caption_style
                    ) == "compact_vivo"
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
                        for start, stop, tag, title in avorio.visible_plan(
                            cues, scenes=candidate.view.scene_templates,
                            graphics=multi_output_graphics(candidate),
                            images=candidate.view.image_overlays, videos=candidate.view.video_overlays,
                        )
                    ]
                if analysis["phase"] == "video":
                    rendered_visuals.extend(
                        {"output_start_ms": g["start_ms"], "duration_ms": g["end_ms"] - g["start_ms"],
                         "kind": "titolo superiore", "label": g["text"], "reason": "Grafica indipendente"}
                        for g in multi_output_graphics(candidate)
                        if g["kind"] == "tip" and g["y_pct"] <= 35
                    )
                    for scene in candidate.view.scene_templates:
                        kind = scene["template"]
                        if kind in motion_ac.TEMPLATES:
                            rendered_visuals.append(dict(
                                output_start_ms=scene["start_ms"], duration_ms=scene["duration_ms"],
                                kind=kind, label=" · ".join(scene["content"][f["key"]]
                                                         for f in motion_ac.TEMPLATES[kind]["fields"]),
                                reason=motion_ac.TEMPLATES[kind]["label"]))
                    rendered_visuals.sort(key=lambda row: row["output_start_ms"])
            except (LibraryError, ProjectFormatError, OSError):
                preview_token = None
                rendered_visuals = []
        return {
            "alternative_id": alt["alternative_id"],
            "review": review,
            "clip_words": clip_words,
            "source_clips": source_clips,
            "audio_source": audio_source,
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
    optional = {"decision_mode", "alternative_ids", "audio_choices", "video_choices"}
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
        if "video_choices" in args:
            refs = args["video_choices"]
            if phase != "video" or not isinstance(refs, list) or not 1 <= len(refs) <= 8:
                raise LibraryError("Scegli da una a otto direzioni Video.")
            video = state["phases"]["video"]
            current = video.get("by_source") or {"single": video["analysis"]}
            chosen = []
            seen_pairs = set()
            for ref in refs:
                if not isinstance(ref, dict) or set(ref) != {"analysis_id", "alternative_id"}:
                    raise LibraryError("Riferimento Video non valido.")
                pair = (ref["analysis_id"], ref["alternative_id"])
                if not all(isinstance(x, str) and x for x in pair) or pair in seen_pairs:
                    raise LibraryError("Riferimento Video duplicato o non valido.")
                seen_pairs.add(pair)
                row = next((r for r in current.values() if r and r["analysis_id"] == ref["analysis_id"]), None)
                if not row or row.get("parent_selection_id") != parent_selection_id:
                    raise LibraryError("Analisi Video non corrente.")
                alt = _find_alternative(row, ref["alternative_id"])
                chosen.append({
                    **ref,
                    "content_alternative_id": row.get("content_alternative_id"),
                    "title": alt.get("title", ""),
                    "direction_label": alt.get("direction_label", ""),
                    "style_profile": alt.get("style_profile", ""),
                    "duration_ms": alt.get("duration_ms"),
                })
            if any(refs[0][k] != args[k] for k in ("analysis_id", "alternative_id")):
                raise LibraryError("La prima scelta deve corrispondere alla direzione indicata.")
            selection_payload["video_choices"] = chosen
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


def _apply_clip_speeds(apply_cmd: Any, proposed: Any, clips: list[dict[str, Any]]) -> None:
    for tape_clip, wf_clip in zip(proposed.view.clips, clips):
        speed = wf_clip.get("speed_pct", 100)
        muted = bool(wf_clip.get("muted", False))
        if speed != 100 or muted:
            payload: dict[str, Any] = {"clip_id": tape_clip["clip_id"], "speed_pct": speed}
            if muted:
                payload["muted"] = True
            apply_cmd("clip.speed.set", payload)


def apply_selection(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    """Materialize a locked workflow selection onto ``ProjectTape`` atomically.

    Never approves or exports the montage. Every change is undoable through the
    existing ``ProjectTape`` history.
    """
    key = "scope" if access is not None else "session"
    required = {key, "variant", "workflow_version", "revision", "phase"}
    optional = {"analysis_id", "alternative_id"}
    if not isinstance(args, dict) or not required.issubset(args) or not set(args).issubset(required | optional):
        raise LibraryError("Parametri non validi.")
    if ("analysis_id" in args) != ("alternative_id" in args):
        raise LibraryError("Specifica sia analysis_id sia alternative_id.")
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

        target_ana_id = lock["analysis_id"]
        target_alt_id = lock["alternative_id"]
        if "analysis_id" in args:
            if phase != "video":
                raise LibraryError("La scelta puntuale è supportata solo nella fase Video.")
            req_pair = (args["analysis_id"], args["alternative_id"])
            allowed = {(lock["analysis_id"], lock["alternative_id"])} | {
                (c["analysis_id"], c["alternative_id"])
                for c in lock.get("video_choices", [])
                if isinstance(c, dict) and "analysis_id" in c and "alternative_id" in c
            }
            if req_pair not in allowed:
                raise LibraryError("La direzione richiesta non è tra quelle bloccate in fase Video.")
            target_ana_id, target_alt_id = req_pair

        ana = store.get_analysis(lib.db, session, variant, target_ana_id)
        alt = _find_alternative(ana, target_alt_id)
        assert ana is not None
        proposed, _, _, applied_commands = _materialize_alt(
            studio,
            lib,
            session,
            variant,
            tape,
            state,
            phase,
            ana,
            alt,
            audio_lock=state["locks"].get("audio") if phase == "video" else None,
            allow_previous_video=False,
        )

        studio._check_sources(lib, session, proposed, verify=True)
        studio._save(lib, session, variant, proposed)
        updated_state = _compute_state(studio, lib, session, variant, proposed, takes)
        return {
            "workflow": updated_state,
            "revision": proposed.revision,
            "applied_commands": applied_commands,
        }


def _slugify_variant(base: str, suffix: str, taken: set[str]) -> str:
    clean_base = re.sub(r"[^a-z0-9_-]+", "-", base.lower()).strip("-_") or "bozza"
    clean_suffix = re.sub(r"[^a-z0-9_-]+", "-", suffix.lower()).strip("-_") or "v"
    prefix = f"{clean_base[:34]}-{clean_suffix[:18]}".strip("-_")
    if not prefix or not prefix[0].isalnum():
        prefix = f"v-{prefix}"
    candidate = prefix[:58]
    n = 2
    while candidate in taken or not _VARIANT_SLUG_RE.fullmatch(candidate):
        tail = f"-{n}"
        candidate = f"{prefix[: 58 - len(tail)]}{tail}"
        n += 1
    taken.add(candidate)
    return candidate


def branch_video_choices(studio: Any, args: dict[str, Any], access: Any | None = None) -> dict[str, Any]:
    """Branch each locked Phase-3 video_choice into its own materialized, unapproved variant."""
    from . import montage_variants

    key = "scope" if access is not None else "session"
    required = {key, "variant", "workflow_version", "revision"}
    optional = {"prefix"}
    if not isinstance(args, dict) or not required.issubset(args) or not set(args).issubset(required | optional):
        raise LibraryError("Parametri non validi.")
    with studio.lock, studio.library() as lib, lib._write():
        session, variant, tape, actor, takes, durations = _resolve_context(
            studio, lib, args, access, key=key
        )
        if access is not None:
            access.limit(access.starts, 6)
        _check_revision(tape, args["revision"])
        state = _compute_state(studio, lib, session, variant, tape, takes)
        if args["workflow_version"] != state["workflow_version"]:
            raise store.ConflictError("Versione del workflow superata. Rileggi lo stato.")
        if state["brief_fingerprint"] is None or state["brief"] is None:
            raise LibraryError("Salva prima il brief editoriale.")
        video_lock = state["locks"].get("video")
        audio_lock = state["locks"].get("audio")
        content_lock = state["locks"].get("content")
        if not video_lock or not audio_lock or not content_lock:
            raise LibraryError("Blocca prima Contenuti, Audio e Video.")

        choices = video_lock.get("video_choices") or [
            {"analysis_id": video_lock["analysis_id"], "alternative_id": video_lock["alternative_id"]}
        ]
        if not 1 <= len(choices) <= 8:
            raise LibraryError("Numero di direzioni Video non valido.")

        raw_prefix = args.get("prefix")
        base_prefix = raw_prefix.strip() if isinstance(raw_prefix, str) and raw_prefix.strip() else variant
        existing_rows = lib.db.execute(
            "SELECT variant FROM assemblies WHERE session_id=?", (session,)
        ).fetchall()
        taken = {r["variant"] for r in existing_rows}

        brief = deepcopy(state["brief"])
        brief_fp = state["brief_fingerprint"]
        takes_fp = state["takes_fingerprint"]
        created: list[dict[str, Any]] = []

        for idx, choice in enumerate(choices, start=1):
            src_v_ana = store.get_analysis(lib.db, session, variant, choice["analysis_id"])
            if src_v_ana is None or src_v_ana.get("phase") != "video":
                raise LibraryError("Analisi Video non trovata per una delle scelte.")
            alt = _find_alternative(src_v_ana, choice["alternative_id"])
            slug_hint = alt.get("title") or choice["alternative_id"]
            target_variant = _slugify_variant(base_prefix, f"{idx}-{slug_hint}", taken)

            new_tape = montage_variants.create(lib, session, target_variant)
            if access is not None:
                access.variants.add(target_variant)
                access.agent_variants.add(target_variant)

            ver = store.save_brief(
                lib.db,
                session,
                target_variant,
                expected_version=0,
                brief=brief,
                brief_fp=brief_fp,
            )

            # Copy content lock
            src_c_ana = store.get_analysis(lib.db, session, variant, content_lock["analysis_id"])
            if src_c_ana is None:
                raise LibraryError("Analisi Contenuti sorgente mancante.")
            c_ana_id = f"ana-content-{uuid.uuid4().hex[:16]}"
            ver = store.save_analysis(
                lib.db,
                session,
                target_variant,
                expected_version=ver,
                analysis_id=c_ana_id,
                phase="content",
                payload=_clean_analysis_payload(src_c_ana),
                actor=actor,
                brief_fp=brief_fp,
                takes_fp=takes_fp,
                parent_selection_id=None,
            )["version"]
            c_sel_id = f"sel-content-{uuid.uuid4().hex[:16]}"
            ver = store.save_selection(
                lib.db,
                session,
                target_variant,
                expected_version=ver,
                selection_id=c_sel_id,
                phase="content",
                payload=_clean_selection_payload(content_lock),
                actor=actor,
                analysis_id=c_ana_id,
                brief_fp=brief_fp,
                takes_fp=takes_fp,
                parent_selection_id=None,
            )["version"]

            # Copy matching audio lock (resolving source when multi-audio)
            origin_cid = src_v_ana.get("content_alternative_id")
            audio_entry = next(
                (s for s in audio_lock.get("video_sources", []) if s.get("content_alternative_id") == origin_cid),
                None,
            )
            src_a_ana_id = audio_entry["analysis_id"] if audio_entry else audio_lock["analysis_id"]
            src_a_alt_id = audio_entry["alternative_id"] if audio_entry else audio_lock["alternative_id"]
            src_a_ana = store.get_analysis(lib.db, session, variant, src_a_ana_id)
            if src_a_ana is None:
                raise LibraryError("Analisi Audio sorgente mancante.")
            a_ana_payload = _clean_analysis_payload(src_a_ana)
            if src_a_ana.get("content_alternative_id"):
                a_ana_payload["content_alternative_id"] = src_a_ana["content_alternative_id"]
            a_ana_id = f"ana-audio-{uuid.uuid4().hex[:16]}"
            ver = store.save_analysis(
                lib.db,
                session,
                target_variant,
                expected_version=ver,
                analysis_id=a_ana_id,
                phase="audio",
                payload=a_ana_payload,
                actor=actor,
                brief_fp=brief_fp,
                takes_fp=takes_fp,
                parent_selection_id=c_sel_id,
            )["version"]
            a_sel_payload = _clean_selection_payload(audio_lock)
            a_sel_payload["alternative_id"] = src_a_alt_id
            a_sel_payload.pop("video_sources", None)
            if src_a_ana.get("content_alternative_id"):
                a_sel_payload["content_alternative_id"] = src_a_ana["content_alternative_id"]
            a_sel_id = f"sel-audio-{uuid.uuid4().hex[:16]}"
            ver = store.save_selection(
                lib.db,
                session,
                target_variant,
                expected_version=ver,
                selection_id=a_sel_id,
                phase="audio",
                payload=a_sel_payload,
                actor=actor,
                analysis_id=a_ana_id,
                brief_fp=brief_fp,
                takes_fp=takes_fp,
                parent_selection_id=c_sel_id,
            )["version"]

            # Copy video analysis and single locked selection for this choice
            v_ana_payload = _clean_analysis_payload(src_v_ana)
            if origin_cid:
                v_ana_payload["content_alternative_id"] = origin_cid
            v_ana_id = f"ana-video-{uuid.uuid4().hex[:16]}"
            ver = store.save_analysis(
                lib.db,
                session,
                target_variant,
                expected_version=ver,
                analysis_id=v_ana_id,
                phase="video",
                payload=v_ana_payload,
                actor=actor,
                brief_fp=brief_fp,
                takes_fp=takes_fp,
                parent_selection_id=a_sel_id,
            )["version"]
            v_sel_payload = wf.validate_selection(
                "video",
                src_v_ana,
                choice["alternative_id"],
                video_lock.get("reason", "") or f"Variante da {variant}",
                decision_mode=video_lock.get("decision_mode", "human"),
            )
            if origin_cid:
                v_sel_payload["content_alternative_id"] = origin_cid
            v_sel_id = f"sel-video-{uuid.uuid4().hex[:16]}"
            ver = store.save_selection(
                lib.db,
                session,
                target_variant,
                expected_version=ver,
                selection_id=v_sel_id,
                phase="video",
                payload=v_sel_payload,
                actor=actor,
                analysis_id=v_ana_id,
                brief_fp=brief_fp,
                takes_fp=takes_fp,
                parent_selection_id=a_sel_id,
            )["version"]

            # Materialize directly onto the new variant's ProjectTape (unapproved)
            target_state = _compute_state(studio, lib, session, target_variant, new_tape, takes)
            target_v_ana = store.get_analysis(lib.db, session, target_variant, v_ana_id)
            assert target_v_ana is not None
            target_alt = _find_alternative(target_v_ana, choice["alternative_id"])
            proposed, _, _, _ = _materialize_alt(
                studio,
                lib,
                session,
                target_variant,
                new_tape,
                target_state,
                "video",
                target_v_ana,
                target_alt,
                audio_lock=target_state["locks"].get("audio"),
                allow_previous_video=False,
            )
            studio._check_sources(lib, session, proposed, verify=True)
            studio._save(lib, session, target_variant, proposed)

            created.append({
                "variant": target_variant,
                "title": alt.get("title", target_variant),
                "analysis_id": v_ana_id,
                "alternative_id": choice["alternative_id"],
                "revision": proposed.revision,
            })

        return {
            "source_variant": variant,
            "created": created,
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
