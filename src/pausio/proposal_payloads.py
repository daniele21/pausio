"""Per-stage validation of proposal payloads (API §4). Pure: no I/O.

Reuses the v2 per-item validators of ``editorial_workflow`` (clips, prose,
bounded dicts, ordered subset, outro) and enforces the v3 technical
``LIMITS``. Every function returns indexed errors ``{index, field, message}``
instead of raising, so ``propose(dry_run=True)`` can report all problems of a
call at once. Proposal text is untrusted data: it is bounded and
control-character free, never interpreted.
"""
from __future__ import annotations

import re
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable

from . import cut_review
from . import editorial_workflow as wf
from . import timeline_remap
from .brand_outro import validate as validate_outro
from .montage_access import MONTAGE_EDIT_TYPES
from .production_contract import COVERAGE_STATUSES, DERIVE_KINDS, LIMITS, ProductionError

COMMON_KEYS = frozenset({"title", "summary", "rationale", "tradeoffs", "limitations",
                         "rank", "recommended", "evidence_refs"})
STAGE_KEYS = {
    # ``cut_items`` is maintained by ``derive`` only (restorable story cuts, v2
    # shape) and checked against the clips; clients cannot send it.
    "story": frozenset({"clips", "assembled_text", "exclusions", "cut_items"}),
    "cut": frozenset({"clips", "engine", "audio_commands"}),
    "look": frozenset({"direction", "style_profile", "caption_settings", "commands", "visual_beats"}),
    "sound": frozenset({"settings", "commands"}),
}
# Fields written only by ``derive`` (never accepted from a client proposal).
SERVER_KEYS = frozenset({"cut_items"})
LOOK_PREFIXES = ("caption.", "graphic.", "scene.", "video.", "image.", "style.")
# Output-time placements: (payload field holding the row with start_ms).
PLACEMENTS = {"audio.add": "clip", "image.overlay.add": "image", "video.overlay.add": "video",
              "scene.template.add": "scene"}
INTENSITIES = ("off", "minimal", "balanced", "expressive")
_DIRECTION_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_MUSIC_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
# Same bounds as the v3 MCP tool schemas (mcp_tool_catalog), so Studio and the
# Director accept exactly the same payloads.
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
MAX_MS = 3_600_000
MAX_STYLE_ID = 60
MAX_VAD_NAME = 24
MAX_PADDING_MS = 5000
_MAX_COMMAND_PAYLOAD_BYTES = 8192
_MAX_CAPTION_SOURCES_BYTES = 16384
_MAX_SETTINGS_BYTES = 4096
_MAX_ASSEMBLED_TEXT = 8000
_MAX_BEATS = 32


class PayloadError(ValueError):
    """One field-level validation failure (``field`` is a JSON-path-like hint)."""

    def __init__(self, field_name: str, message: str) -> None:
        super().__init__(message)
        self.field = field_name
        self.message = message


@dataclass
class StageContext:
    """Everything a stage validator needs besides the raw proposal."""

    stage: str
    durations: dict[str, int]                    # present takes only
    parent: dict | None = None                   # load_node dict of the parent
    path_duration_ms: int = 0                    # output duration of the parent path (look/sound)
    style_label: Callable[[str], str | None] = field(default=lambda _ident: None)


def error(index: int | None, field_name: str, message: str) -> dict:
    return {"index": index, "field": field_name, "message": str(message)[:300]}


def _one_line(value: Any, max_len: int, field_name: str, *, allow_empty: bool = False) -> str:
    text = wf._prose(value, max_len, allow_empty=allow_empty, field=field_name)
    if "\n" in text or "\t" in text:
        raise wf.WorkflowValidationError(f"Il campo '{field_name}' deve stare su una riga.")
    return text


class _Collector:
    def __init__(self, index: int | None) -> None:
        self.index = index
        self.errors: list[dict] = []

    def run(self, field_name: str, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except PayloadError as exc:
            self.errors.append(error(self.index, exc.field, exc.message))
        except wf.WorkflowValidationError as exc:
            self.errors.append(error(self.index, field_name, str(exc)))
        return None


# ------------------------------------------------------------------ common

def validate_common(raw: dict, index: int | None, col: _Collector) -> dict:
    common: dict[str, Any] = {}
    common["title"] = col.run("title", lambda: _one_line(raw.get("title"), LIMITS["title_chars"], "title"))
    common["summary"] = col.run("summary", lambda: _one_line(raw.get("summary"), LIMITS["summary_chars"], "summary"))
    common["rationale"] = col.run("rationale", lambda: wf._prose(raw.get("rationale"), LIMITS["rationale_chars"],
                                                                 field="rationale"))
    common["tradeoffs"] = col.run("tradeoffs", lambda: wf._prose(raw.get("tradeoffs"), 600, allow_empty=True,
                                                                 field="tradeoffs"))
    common["limitations"] = col.run("limitations", lambda: wf._prose(raw.get("limitations", ""), 600,
                                                                     allow_empty=True, field="limitations"))

    def rank() -> int | None:
        value = raw.get("rank")
        if value is None:
            return None
        if type(value) is not int or not 1 <= value <= LIMITS["nodes_per_project"]:
            raise PayloadError("rank", f"rank deve essere un intero tra 1 e {LIMITS['nodes_per_project']}.")
        return value
    common["rank"] = col.run("rank", rank)

    def recommended() -> bool:
        value = raw.get("recommended", False)
        if type(value) is not bool:
            raise PayloadError("recommended", "recommended deve essere vero o falso.")
        return value
    common["recommended"] = col.run("recommended", recommended)
    common["evidence_refs"] = col.run("evidence_refs", lambda: wf._string_list(
        raw.get("evidence_refs", []), max_items=24, max_len=160, field="evidence_refs"))
    return common


# ------------------------------------------------------------------- clips

def _clip_list(value: Any, durations: dict[str, int], field_name: str, col: _Collector, *,
               min_items: int, max_items: int) -> list[dict] | None:
    if not isinstance(value, list) or not min_items <= len(value) <= max_items:
        col.errors.append(error(col.index, field_name,
                                f"'{field_name}' deve contenere da {min_items} a {max_items} clip."))
        return None
    out: list[dict] = []
    ok = True
    for i, item in enumerate(value):
        label = f"{field_name}[{i}]"
        if isinstance(item, dict) and any(type(item.get(k)) is int and item[k] > MAX_MS for k in ("start_ms", "end_ms")):
            col.errors.append(error(col.index, label, f"{label}: tempi oltre {MAX_MS} ms."))
            ok = False
            continue
        clip = col.run(label, lambda item=item, label=label: wf._validate_clip(item, durations, label=label))
        if clip is None:
            ok = False
        else:
            out.append(clip)
    return out if ok else None


def _cut_items(value: Any, clips: list[dict] | None, durations: dict[str, int], col: _Collector) -> list[dict] | None:
    if not isinstance(value, list) or len(value) > LIMITS["clips_per_node"]:
        col.errors.append(error(col.index, "cut_items", f"cut_items: massimo {LIMITS['clips_per_node']} elementi."))
        return None
    items: list[dict] = []
    for i, raw in enumerate(value):
        label = f"cut_items[{i}]"

        def one(raw=raw, label=label) -> dict:
            if not isinstance(raw, dict):
                raise PayloadError(label, f"{label} deve essere un oggetto.")
            wf._check_keys(raw, frozenset({"cut_id", "kind", "asset_id", "start_ms", "end_ms", "reason",
                                           "text", "restorable"}), label)
            cut_id = wf._prose(raw.get("cut_id"), 48, field=f"{label}.cut_id")
            if raw.get("kind") not in ("editorial", "acoustic"):
                raise PayloadError(label, f"{label}.kind deve essere editorial o acoustic.")
            clip = wf._validate_clip({k: raw.get(k) for k in ("asset_id", "start_ms", "end_ms", "reason")},
                                     durations, label=label)
            text = wf._prose(raw.get("text", ""), 500, allow_empty=True, field=f"{label}.text")
            restorable = raw.get("restorable", True)
            if type(restorable) is not bool:
                raise PayloadError(label, f"{label}.restorable deve essere vero o falso.")
            return {"cut_id": cut_id, "kind": raw["kind"], **clip, "text": text, "restorable": restorable}
        item = col.run(label, one)
        if item is None:
            return None
        items.append(item)
    if clips is not None:
        def consistent() -> None:
            scratch = {"clips": [dict(c) for c in clips], "cut_items": [dict(c) for c in items]}
            cut_review.metrics(scratch)   # unique ids, no overlap with kept clips or other cuts
        col.run("cut_items", consistent)
    return items


def ordered_subset(clips: list[dict], parent_clips: list[dict]) -> None:
    """v2 ``_validate_ordered_subset`` with a v3 message (no "locked selection" wording)."""
    try:
        wf._validate_ordered_subset(clips, parent_clips)
    except wf.WorkflowValidationError as exc:
        match = re.search(r"#(\d+)", str(exc))
        idx = int(match.group(1)) - 1 if match else None
        name = f"clips[{idx}]" if idx is not None else "clips"
        raise PayloadError(name, f"La clip {'#' + str(idx + 1) + ' ' if idx is not None else ''}è fuori ordine "
                                 "o fuori dalle clip della storia di partenza.") from exc


def path_clips(path: list[dict]) -> list[dict]:
    """Clips that a path plays: the cut's clips, else the story's."""
    for node in reversed(path):
        if node["stage"] in ("cut", "story"):
            return list(node["payload"]["clips"])
    return []


# ---------------------------------------------------------------- commands

def validate_commands(value: Any, *, stage: str, field_name: str, path_duration_ms: int = 0,
                      max_items: int | None = None) -> list[dict]:
    """Typed command list for one stage (raises ``PayloadError``)."""
    limit = LIMITS["commands_per_node"] if max_items is None else max_items
    if not isinstance(value, list):
        raise PayloadError(field_name, f"'{field_name}' deve essere una lista di comandi.")
    if len(value) > limit:
        raise PayloadError(field_name, f"'{field_name}' supera il limite di {limit} comandi.")
    result: list[dict] = []
    for idx, cmd in enumerate(value):
        name = f"{field_name}[{idx}]"
        if not isinstance(cmd, dict) or set(cmd) != {"type", "payload"}:
            raise PayloadError(name, f"{name} richiede esattamente 'type' e 'payload'.")
        kind = cmd["type"]
        if not isinstance(kind, str) or not wf._CMD_TYPE_RE.fullmatch(kind):
            raise PayloadError(name, f"Tipo di comando non valido in {name}.")
        _check_type(kind, stage, name)
        payload = cmd["payload"]
        try:
            payload = wf._bounded_dict(payload, max_keys=64, field=f"{name}.payload",
                                       max_bytes=_MAX_CAPTION_SOURCES_BYTES if kind == "caption.sources.set"
                                       else _MAX_COMMAND_PAYLOAD_BYTES)
        except wf.WorkflowValidationError as exc:
            raise PayloadError(name, str(exc)) from exc
        if payload is None:
            raise PayloadError(name, f"Il payload di {name} deve essere un oggetto.")
        if kind == "style.outro.set":
            if any(c["type"] == kind for c in result):
                raise PayloadError(name, "Una sola chiusura (style.outro.set) per proposta.")
            try:
                validate_outro(payload)
            except ValueError as exc:
                raise PayloadError(name, str(exc)) from exc
        row = payload.get(PLACEMENTS.get(kind, ""), None)
        if path_duration_ms > 0 and isinstance(row, dict) and type(row.get("start_ms")) is int \
                and row["start_ms"] >= path_duration_ms:
            raise PayloadError(name, f"{name} inizia a {row['start_ms']} ms, oltre la fine del video "
                                     f"({path_duration_ms} ms).")
        result.append({"type": kind, "payload": payload})
    return result


def _check_type(kind: str, stage: str, name: str) -> None:
    if kind.startswith("history.") or kind == "timeline.approve":
        raise PayloadError(name, f"Il comando «{kind}» non è ammesso in una proposta.")
    if stage == "look":
        if kind.startswith("clip."):
            raise PayloadError(name, f"«{kind}» non è ammesso nella grafica: le clip si cambiano nel taglio.")
        if kind.startswith("audio."):
            raise PayloadError(name, f"«{kind}» non è ammesso nella grafica: i suoni vanno nello step Suono.")
        if not kind.startswith(LOOK_PREFIXES) or (kind not in MONTAGE_EDIT_TYPES and kind != "style.outro.set"):
            raise PayloadError(name, f"Comando grafico sconosciuto: «{kind}».")
        return
    if not kind.startswith("audio."):
        where = "nello step Suono" if stage == "sound" else "nei comandi audio del taglio"
        raise PayloadError(name, f"«{kind}» non è ammesso {where}: solo comandi audio.*.")
    if kind not in MONTAGE_EDIT_TYPES:
        raise PayloadError(name, f"Comando audio sconosciuto: «{kind}».")


# ------------------------------------------------------------------ stages

def _story(raw: dict, ctx: StageContext, col: _Collector) -> dict:
    payload: dict[str, Any] = {}
    clips = _clip_list(raw.get("clips"), ctx.durations, "clips", col, min_items=1,
                       max_items=LIMITS["clips_per_node"])
    payload["clips"] = clips
    if "assembled_text" in raw:
        payload["assembled_text"] = col.run("assembled_text", lambda: wf._prose(
            raw["assembled_text"], _MAX_ASSEMBLED_TEXT, allow_empty=True, field="assembled_text"))
    if "exclusions" in raw:
        payload["exclusions"] = _clip_list(raw["exclusions"], ctx.durations, "exclusions", col, min_items=0,
                                           max_items=LIMITS["clips_per_node"])
    if "cut_items" in raw:
        payload["cut_items"] = _cut_items(raw["cut_items"], clips, ctx.durations, col)
    return payload


def _cut(raw: dict, ctx: StageContext, col: _Collector) -> dict:
    payload: dict[str, Any] = {}
    clips = _clip_list(raw.get("clips"), ctx.durations, "clips", col, min_items=1,
                       max_items=LIMITS["clips_per_node"])
    if clips is not None and ctx.parent is not None:
        before = len(col.errors)
        col.run("clips", lambda: ordered_subset(clips, ctx.parent["payload"]["clips"]))
        if len(col.errors) > before:
            clips = None
    payload["clips"] = clips
    if "engine" in raw:
        def engine() -> dict:
            # Descriptive only (which detector/settings the Director used).
            value = raw["engine"]
            if not isinstance(value, dict) or not set(value) <= {"vad", "threshold", "padding_ms"}:
                raise PayloadError("engine", "engine ammette solo vad, threshold e padding_ms.")
            out: dict[str, Any] = {}
            if "vad" in value:
                out["vad"] = _one_line(value["vad"], MAX_VAD_NAME, "engine.vad")
            if "threshold" in value:
                threshold = value["threshold"]
                if (type(threshold) not in (int, float) or threshold != threshold
                        or not 0 <= threshold <= 100):
                    raise PayloadError("engine.threshold", "engine.threshold deve essere un numero tra 0 e 100.")
                out["threshold"] = threshold
            if "padding_ms" in value:
                padding = value["padding_ms"]
                if type(padding) is not int or not 0 <= padding <= MAX_PADDING_MS:
                    raise PayloadError("engine.padding_ms",
                                       f"engine.padding_ms deve essere un intero tra 0 e {MAX_PADDING_MS}.")
                out["padding_ms"] = padding
            return out
        payload["engine"] = col.run("engine", engine)
    if "audio_commands" in raw:
        payload["audio_commands"] = col.run("audio_commands", lambda: validate_commands(
            raw["audio_commands"], stage="cut", field_name="audio_commands"))
    return payload


def _look(raw: dict, ctx: StageContext, col: _Collector) -> dict:
    payload: dict[str, Any] = {}

    def direction() -> dict:
        value = raw.get("direction")
        if not isinstance(value, dict) or set(value) != {"id", "label"}:
            raise PayloadError("direction", "direction richiede esattamente id e label.")
        if not isinstance(value["id"], str) or not _DIRECTION_ID.fullmatch(value["id"]):
            raise PayloadError("direction.id", "direction.id: minuscole, cifre, '-' o '_' (max 48).")
        return {"id": value["id"], "label": _one_line(value["label"], 80, "direction.label")}
    payload["direction"] = col.run("direction", direction)

    def style() -> str:
        value = raw.get("style_profile")
        if not isinstance(value, str) or not value or len(value) > MAX_STYLE_ID or ctx.style_label(value) is None:
            raise PayloadError("style_profile", "style_profile: profilo di stile sconosciuto (vedi il brand kit).")
        return value
    payload["style_profile"] = col.run("style_profile", style)
    if "caption_settings" in raw:
        payload["caption_settings"] = col.run("caption_settings", lambda: wf._bounded_dict(
            raw["caption_settings"], max_keys=16, max_bytes=_MAX_SETTINGS_BYTES, field="caption_settings"))
    payload["commands"] = col.run("commands", lambda: validate_commands(
        raw.get("commands"), stage="look", field_name="commands", path_duration_ms=ctx.path_duration_ms))
    if "visual_beats" in raw:
        payload["visual_beats"] = col.run("visual_beats", lambda: _beats(raw["visual_beats"], ctx.path_duration_ms))
    return payload


def _beats(value: Any, duration_ms: int) -> list[dict]:
    if not isinstance(value, list) or len(value) > _MAX_BEATS:
        raise PayloadError("visual_beats", f"visual_beats: massimo {_MAX_BEATS} elementi.")
    keys = frozenset({"output_start_ms", "duration_ms", "kind", "label", "reason"})
    beats = []
    for i, beat in enumerate(value):
        name = f"visual_beats[{i}]"
        if not isinstance(beat, dict) or set(beat) != keys:
            raise PayloadError(name, f"{name} richiede output_start_ms, duration_ms, kind, label e reason.")
        start, length = beat["output_start_ms"], beat["duration_ms"]
        if type(start) is not int or not 0 <= start <= MAX_MS or (duration_ms > 0 and start >= duration_ms):
            raise PayloadError(name, f"{name}.output_start_ms fuori dalla durata del video.")
        if type(length) is not int or not 100 <= length <= MAX_MS:
            raise PayloadError(name, f"{name}.duration_ms deve essere un intero ≥ 100.")
        beats.append({"output_start_ms": start, "duration_ms": length,
                      "kind": _one_line(beat["kind"], 40, f"{name}.kind"),
                      "label": _one_line(beat["label"], 120, f"{name}.label"),
                      "reason": wf._prose(beat["reason"], 240, field=f"{name}.reason")})
    return beats


def _sound(raw: dict, ctx: StageContext, col: _Collector) -> dict:
    payload: dict[str, Any] = {}
    payload["settings"] = col.run("settings", lambda: _settings(raw.get("settings")))
    payload["commands"] = col.run("commands", lambda: validate_commands(
        raw.get("commands"), stage="sound", field_name="commands", path_duration_ms=ctx.path_duration_ms))
    return payload


def _settings(value: Any) -> dict:
    from . import smart_mix, sound_profile
    if not isinstance(value, dict) or not {"music", "intensity"} <= set(value) \
            or not set(value) <= {"music", "intensity", "slots", "smart_mix"}:
        raise PayloadError("settings", "settings richiede music e intensity (slots e smart_mix facoltativi).")
    music = value["music"]
    if music is not None and (not isinstance(music, str) or not _MUSIC_ID.fullmatch(music)
                              or music == "off" or music not in sound_profile.options("music")):
        raise PayloadError("settings.music", "settings.music: sottofondo sconosciuto (null = nessun sottofondo).")
    if value["intensity"] not in INTENSITIES:
        raise PayloadError("settings.intensity", f"settings.intensity deve essere uno tra {', '.join(INTENSITIES)}.")
    out: dict[str, Any] = {"music": music, "intensity": value["intensity"]}
    if "slots" in value:
        slots = value["slots"]
        if not isinstance(slots, dict) or not set(slots) <= set(sound_profile.FIELDS):
            raise PayloadError("settings.slots", "settings.slots: slot sonori sconosciuti.")
        for key, slot in slots.items():
            if (not isinstance(slot, dict) or set(slot) != {"sound", "gain_db", "offset_ms"}
                    or slot["sound"] not in sound_profile.options(key)
                    or type(slot["gain_db"]) is not int or not -36 <= slot["gain_db"] <= 12
                    or type(slot["offset_ms"]) is not int or abs(slot["offset_ms"]) > 5000):
                raise PayloadError(f"settings.slots.{key}", f"Parametri non validi per lo slot {key}.")
        out["slots"] = {k: dict(v) for k, v in slots.items()}
    if "smart_mix" in value:
        try:
            smart_mix.validate(value["smart_mix"], profile=True)
        except ValueError as exc:
            raise PayloadError("settings.smart_mix", str(exc)) from exc
        out["smart_mix"] = dict(value["smart_mix"])
    return out


_STAGE_VALIDATORS = {"story": _story, "cut": _cut, "look": _look, "sound": _sound}


def validate_proposal(stage: str, raw: Any, ctx: StageContext, *, index: int | None,
                      server_fields: bool = False) -> tuple[dict | None, list[dict]]:
    """Validate one proposal. Returns ``({"common", "payload"}, [])`` or ``(None, errors)``.

    Client metrics are not accepted (unknown fields are rejected); the
    server computes them in ``proposal_metrics``. ``server_fields`` admits
    fields only ``derive`` produces (story ``cut_items``)."""
    col = _Collector(index)
    if not isinstance(raw, dict):
        return None, [error(index, "proposal", "Ogni proposta deve essere un oggetto JSON.")]
    allowed = STAGE_KEYS[stage] if server_fields else STAGE_KEYS[stage] - SERVER_KEYS
    unknown = set(raw) - COMMON_KEYS - allowed
    if unknown:
        col.errors.append(error(index, "proposal", "Campi non riconosciuti: " +
                                ", ".join(sorted(str(k)[:40] for k in unknown)[:8]) + "."))
    common = validate_common(raw, index, col)
    payload = _STAGE_VALIDATORS[stage](raw, ctx, col)
    if col.errors:
        return None, col.errors
    if common["evidence_refs"]:
        payload["evidence_refs"] = common["evidence_refs"]
    return {"common": common, "payload": payload}, []


# ------------------------------------------------------------ derive edits

EDIT_KEYS = {
    "cut_range": ({"kind", "asset_id", "start_ms", "end_ms", "cut_kind"}, set()),
    "restore_cut": ({"kind", "cut_id"}, set()),
    "speed": ({"kind", "asset_id", "start_ms", "end_ms", "speed_pct"}, {"muted"}),
    "caption_text": ({"kind", "cue_index", "text"}, set()),
    "commands": ({"kind", "mode", "commands"}, set()),
    "brand": ({"kind", "style_profile"}, set()),
}


def _bad_edit(message: str) -> ProductionError:
    return ProductionError("invalid_argument", message)


def _edit_int(value: Any, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise _bad_edit(f"{name} deve essere un intero tra {low} e {high}.")
    return value


def validate_edit(value: Any) -> dict:
    """Shape of ``derive.edit`` (API §4); raises ``invalid_argument``."""
    if not isinstance(value, dict) or value.get("kind") not in DERIVE_KINDS:
        raise _bad_edit("edit.kind deve essere uno tra " + ", ".join(DERIVE_KINDS) + ".")
    kind = value["kind"]
    required, optional = EDIT_KEYS[kind]
    if not required <= set(value) or not set(value) <= required | optional:
        raise _bad_edit(f"edit «{kind}» richiede esattamente: " + ", ".join(sorted(required - {"kind"})) + ".")
    if kind in ("cut_range", "speed"):
        if not isinstance(value["asset_id"], str) or not 0 < len(value["asset_id"]) <= 128:
            raise _bad_edit("edit.asset_id non valido.")
        start = _edit_int(value["start_ms"], "edit.start_ms", 0, MAX_MS)
        if _edit_int(value["end_ms"], "edit.end_ms", 0, MAX_MS) - start < 100:
            raise _bad_edit("L'intervallo deve durare almeno 100 ms.")
    if kind == "cut_range" and value["cut_kind"] not in ("editorial", "acoustic"):
        raise _bad_edit("edit.cut_kind deve essere editorial o acoustic.")
    if kind == "speed":
        _edit_int(value["speed_pct"], "edit.speed_pct", 50, 400)
        if type(value.get("muted", False)) is not bool:
            raise _bad_edit("edit.muted deve essere vero o falso.")
    if kind == "restore_cut" and (not isinstance(value["cut_id"], str) or not _ID.fullmatch(value["cut_id"])):
        raise _bad_edit("edit.cut_id non valido.")
    if kind == "caption_text":
        _edit_int(value["cue_index"], "edit.cue_index", 0, 10_000)
        text = value["text"]
        if (not isinstance(text, str) or not text.strip() or len(text) > 300
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in text) or any(ch in text for ch in "{}\\")):
            raise _bad_edit("edit.text: da 1 a 300 caratteri, senza { } \\ o a capo.")
    if kind == "commands":
        if value["mode"] not in ("append", "replace"):
            raise _bad_edit("edit.mode deve essere append o replace.")
        if not isinstance(value["commands"], list) or len(value["commands"]) > LIMITS["commands_per_node"]:
            raise _bad_edit(f"edit.commands: massimo {LIMITS['commands_per_node']} comandi.")
    if kind == "brand" and (not isinstance(value["style_profile"], str)
                            or not 0 < len(value["style_profile"]) <= MAX_STYLE_ID):
        raise _bad_edit("edit.style_profile non valido.")
    return value


def _seconds(ms: int) -> str:
    return f"{ms / 1000:.1f}".replace(".", ",") + " s"


def _clip_edit(node: dict, parent: dict | None, payload: dict, edit: dict, author: str) -> tuple[dict, str, str]:
    """cut_range / restore_cut / speed on a story or a cut (``cut_review`` + ``timeline_remap``)."""
    from . import proposal_metrics
    stage, kind = node["stage"], edit["kind"]
    old = payload["clips"]
    work = ({k: payload[k] for k in ("clips", "exclusions", "cut_items") if k in payload}
            if stage == "story" else {"clips": old})
    if kind == "cut_range":
        cut_review.add_cut(work, edit["asset_id"], edit["start_ms"], edit["end_ms"],
                           reason=f"Taglio {author}", kind=edit["cut_kind"],
                           cut_id=f"cut-{uuid.uuid4().hex[:10]}", audio_only=(stage == "cut"))
        short = "taglio"
        summary = f"Taglio {_seconds(edit['start_ms'])}–{_seconds(edit['end_ms'])} del take."
    elif kind == "restore_cut":
        if stage == "story":
            cut_review.restore(work, edit["cut_id"])
        else:
            try:
                work["clips"] = proposal_metrics.restore_gap(old, parent["payload"]["clips"], edit["cut_id"])
            except ValueError as exc:
                raise PayloadError("edit.cut_id", str(exc)) from exc
        short, summary = "ripristino", "Taglio ripristinato."
    else:
        # Clip split only (no recorded cut): keeps the 48-clip bound of cut_review.
        cut_review.set_speed(work, edit["asset_id"], edit["start_ms"], edit["end_ms"], edit["speed_pct"],
                             muted=edit.get("muted", False), reason="", audio_only=True)
        label = f"{edit['speed_pct'] / 100:g}x".replace(".", ",")
        short = f"velocità {label}"
        summary = (f"Velocità {label} su {_seconds(edit['start_ms'])}–{_seconds(edit['end_ms'])}"
                   + (", audio muto." if edit.get("muted") else "."))
    new = {"clips": work["clips"]}
    if stage == "story":
        new.update({k: work[k] for k in ("exclusions", "cut_items") if work.get(k)})
    else:
        if "engine" in payload:
            new["engine"] = payload["engine"]
        if payload.get("audio_commands"):
            mapper = timeline_remap.build_clip_mapper(old, work["clips"])
            new["audio_commands"] = timeline_remap.remap_commands(payload["audio_commands"], mapper)
    return new, short, summary


def apply_edit(node: dict, parent: dict | None, edit: dict, *, author: str,
               style_label: Callable[[str], str | None],
               brand: Callable[[str], tuple[str, dict, dict]]) -> dict:
    """Apply a typed ``derive`` edit to a copy of ``node`` and return a raw
    proposal for the regular stage validation (the node itself is untouched).

    ``brand(profile)`` resolves ``(base_profile_id, overrides, caption_config)``
    like v2 ``_resolve_brand_apply``. Raises ``PayloadError`` or
    ``WorkflowValidationError`` (from ``cut_review``)."""
    stage, kind = node["stage"], edit["kind"]
    payload = deepcopy(node["payload"])
    evidence_refs = payload.pop("evidence_refs", [])
    tradeoffs = "Controlla l'anteprima prima di portarla avanti."

    def wrong_stage(allowed: str) -> PayloadError:
        return PayloadError("edit", f"La modifica «{kind}» si applica solo a {allowed}.")

    if kind in ("cut_range", "restore_cut", "speed"):
        if stage not in ("story", "cut"):
            raise wrong_stage("storie e tagli: per cambiare le clip deriva il taglio")
        payload, short, summary = _clip_edit(node, parent, payload, edit, author)
        tradeoffs = "Riascolta i raccordi prima di portarla avanti."
    elif kind == "caption_text":
        if stage != "look":
            raise wrong_stage("proposte grafiche")
        commands = payload["commands"]
        sources = next((c for c in reversed(commands) if c["type"] == "caption.sources.set"), None)
        if sources is None:
            raise PayloadError("edit", "Questa grafica non ha sottotitoli espliciti (caption.sources.set): "
                                       "modificali con i comandi o chiedi una variante al Director.")
        cues = [cue for src in sources["payload"].get("sources") or [] if isinstance(src, dict)
                for cue in src.get("cues") or [] if isinstance(cue, dict)]
        if not edit["cue_index"] < len(cues) or not isinstance(cues[edit["cue_index"]].get("id"), str):
            raise PayloadError("edit.cue_index", "Sottotitolo non trovato.")
        commands.append({"type": "caption.correct", "payload": {
            "caption_id": cues[edit["cue_index"]]["id"], "text": edit["text"].strip(), "keep_word_timing": True}})
        short, summary = "sottotitoli", f"Sottotitolo {edit['cue_index'] + 1} corretto."
    elif kind == "commands":
        if stage == "story":
            raise wrong_stage("tagli, grafiche e suoni")
        key = "audio_commands" if stage == "cut" else "commands"
        payload[key] = (list(payload.get(key) or []) if edit["mode"] == "append" else []) + list(edit["commands"])
        if stage == "cut" and not payload[key]:
            payload.pop(key)
        verb = "aggiunti" if edit["mode"] == "append" else "sostituiti"
        short, summary = "comandi", f"{len(edit['commands'])} comandi {verb}."
    else:  # brand
        if stage != "look":
            raise wrong_stage("proposte grafiche")
        profile = edit["style_profile"]
        label = style_label(profile)
        if label is None:
            raise PayloadError("edit.style_profile", "Profilo di stile sconosciuto (vedi il brand kit).")
        base_id, overrides, config = brand(profile)
        # Same presentation swap as v2 ``branded``: keep cues, emphasis, cuts and direction.
        commands = [c for c in payload["commands"]
                    if c["type"] not in ("style.profile.apply", "caption.configure", "caption.style")]
        commands.append({"type": "style.profile.apply",
                         "payload": {"profile_id": base_id, "version": 1, "overrides": overrides}})
        payload.update(commands=commands, style_profile=profile, caption_settings=config)
        short, summary = label, f"Stile «{label}» applicato."
    suffix = f" · {short}"
    raw = {"title": node["title"][: LIMITS["title_chars"] - len(suffix)].rstrip() + suffix,
           "summary": summary[:240], "tradeoffs": tradeoffs,
           "rationale": f"Derivata da «{node['title']}»: {summary}"[:1000],
           "limitations": node.get("limitations", ""), **payload}
    if evidence_refs:
        raw["evidence_refs"] = evidence_refs
    return raw


def validate_coverage(value: Any, take_ids: set[str]) -> tuple[list[dict] | None, list[dict]]:
    """Story call-level coverage: every take of the project exactly once."""
    if not isinstance(value, list):
        return None, [error(None, "coverage", "coverage deve essere una lista con tutti i take.")]
    seen: set[str] = set()
    out: list[dict] = []
    errors: list[dict] = []
    keys = frozenset({"asset_id", "status", "reason"})
    for i, item in enumerate(value):
        name = f"coverage[{i}]"
        if not isinstance(item, dict) or set(item) != keys:
            errors.append(error(None, name, f"{name} richiede asset_id, status e reason."))
            continue
        asset = item["asset_id"]
        if not isinstance(asset, str) or asset not in take_ids:
            errors.append(error(None, name, f"{name}: take sconosciuto."))
            continue
        if asset in seen:
            errors.append(error(None, name, f"{name}: take ripetuto."))
            continue
        if item["status"] not in COVERAGE_STATUSES:
            errors.append(error(None, name, f"{name}: stato copertura non valido."))
            continue
        try:
            reason = _one_line(item["reason"], 240, f"{name}.reason")
        except wf.WorkflowValidationError as exc:
            errors.append(error(None, name, str(exc)))
            continue
        seen.add(asset)
        out.append({"asset_id": asset, "status": item["status"], "reason": reason})
    missing = take_ids - seen
    if missing and not errors:
        errors.append(error(None, "coverage", f"La copertura deve elencare tutti i take: ne mancano {len(missing)}."))
    return (None, errors) if errors else (out, [])
