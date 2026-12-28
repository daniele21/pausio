"""Explicit, idempotent and non-destructive migration of legacy data into the v3 tree.

Owned by track M. Run only on an explicit request (``pausio migrate-v3``); Studio
never migrates by itself. Sources are read, never modified:

* workflow v2 (``editorial_workflow_v2`` / ``editorial_analyses_v2`` /
  ``editorial_selections_v2``) of every variant of the session;
* the v11 variant tapes (``assemblies``), the variant sound profile
  (``sound_profile_v1``) and brand/outro rows;
* the notebook v1 (``editorial_v1``), archived read-only as JSON.

Mapping (docs/PRODUCTION_TREE_PLAN.md §6 «Migrazione dati»):

* every v2 alternative becomes one node with ``origin="migrated"`` and
  ``actor="studio"``: content → story, audio → cut (under the story of the
  content alternative it was made from), video → look (under the cut of its
  audio choice; a Video-phase recut becomes a cut ``derived_from`` that cut);
* identical payloads under the same parent are one node (digest), so the copies
  ``branch_video_choices`` makes in branched variants map to the same path;
* the newest selection of each phase of each variant (with its multi-choices
  ``audio_sources``/``video_sources``/``video_choices``) is ``kept``, together
  with the ancestors of a kept node; everything else stays ``proposed``;
* v2 has no Sound stage: every look chosen in a variant gets a kept sound node,
  «Suono attuale» (the variant sound profile and, when its automatic sound
  direction can be reproduced, its commands) or «Senza suoni aggiunti»;
* every non-empty variant tape not reproduced exactly by a migrated path (a
  manual montage, or a workflow tape edited after it was applied) becomes a
  kept «Video importato» path story → cut → look → sound rebuilt from the tape.
  Pausio composes that path on the v11 reducer and compares the render inputs
  with the original tape: a tape that cannot be expressed within the v3 limits
  or is not reproduced exactly is reported as «non migrabile», never faked;
* the most recent v2 brief becomes the project brief (an existing v3 brief is
  never replaced).

Every candidate goes through the v3 stage validators (``proposal_payloads``),
the server metrics (``proposal_metrics``) and the composition of its path
(``production_render.compose``). A candidate that fails is skipped with its
reason and so are its descendants: no node is half-written. All writes of one
session run in one SQLite transaction (a dry run rolls it back) and record a
marker so a second run changes nothing.

Coupling (documented for track A/B owners): nodes are written with the public
``production_tree_store`` functions; the marker lives in this module's own
table ``production_migrations_v3``; composition uses the public
``production_render.compose`` with a lock-free stand-in of
``SessionStudio.edit_tape`` (the one v11 reducer).
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

from . import editorial_workflow as wf
from . import production_render
from . import production_tree as tree
from . import production_tree_store as store
from . import proposal_metrics as pm
from . import proposal_payloads as pp
from . import style_profiles
from . import timeline_remap
from .brand_outro import tail_ms
from .media_library import LibraryError, _private_directory
from .production_contract import LIMITS, ProductionError
from .production_finals import ASSEMBLY_PREFIX
from .project_commands import (ProjectFormatError, ProjectTape, default_audio_mix, default_multi_audio,
                               multi_output_captions)
from .studio_library import SessionStudio

TOOL_VERSION = 1
MARKER_TABLE = "production_migrations_v3"
ARCHIVE_FOLDER = ("archive", "notebook-v1")
MAX_REPORT_ITEMS = 200
_DIRECTION_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_V2_TABLES = ("editorial_workflow_v2", "editorial_analyses_v2", "editorial_selections_v2")
IMPORTED_DIRECTION = {"id": "montaggio-importato", "label": "Montaggio importato"}
FALLBACK_STYLE = "clean_tech"   # neutral built-in, used only when the tape has no style profile


class _DryRun(Exception):
    """Raised inside the transaction to roll back a dry run."""


class _Reducer(SessionStudio):
    """``SessionStudio.edit_tape`` (the one v11 reducer) without a running Studio.

    Composition only needs the reducer and the library; no lock, worker,
    sound sync or grant state is created here."""

    def __init__(self) -> None:  # pylint: disable=super-init-not-called
        pass


# ======================================================================= text

def _line(value: Any, limit: int, fallback: str) -> str:
    text = " ".join(str(value or "").split())
    text = "".join(ch for ch in text if ord(ch) >= 32 and ord(ch) != 127 and not 0xD800 <= ord(ch) <= 0xDFFF)
    if not text:
        text = fallback
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _prose(value: Any, limit: int, fallback: str = "") -> str:
    text = str(value or "").strip()
    text = "".join(ch for ch in text if ch in "\n\t" or (ord(ch) >= 32 and ord(ch) != 127
                                                         and not 0xD800 <= ord(ch) <= 0xDFFF))
    if not text:
        text = fallback
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _summary(rationale: str, fallback: str) -> str:
    first = re.split(r"(?<=[.!?])\s|\n", rationale.strip(), maxsplit=1)[0] if rationale else ""
    return _line(first, LIMITS["summary_chars"], fallback)


def _slug(text: str) -> str:
    raw = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", raw).strip("-")[:48].strip("-")


def _digest(obj: Any) -> str:
    return wf.canonical_digest(obj)


# ===================================================================== report

class _Report:
    def __init__(self, session: str, dry_run: bool) -> None:
        self.data: dict[str, Any] = {
            "session": session, "project_title": "", "status": "pending", "dry_run": dry_run,
            "migrated_at": None, "tree_version": None,
            "created": {"story": 0, "cut": 0, "look": 0, "sound": 0},
            "reused": 0, "kept": 0, "brief": "none",
            "variants": [], "imported_finals": [], "skipped": [], "not_migrable": [], "notes": [],
            "notebook_v1": {"entries": 0, "archive": None},
        }

    def add(self, key: str, item: Any) -> None:
        items = self.data[key]
        if len(items) < MAX_REPORT_ITEMS:
            items.append(item)
        elif len(items) == MAX_REPORT_ITEMS and key == "notes":
            items.append("Altri messaggi omessi.")

    def note(self, message: str) -> None:
        if message not in self.data["notes"]:
            self.add("notes", message)


# ==================================================================== context

class _Takes:
    def __init__(self, lib: Any, session: str) -> None:
        self.raw = lib.list_media(session)
        self.by_id = {t["asset_id"]: t for t in self.raw}
        self.durations = {t["asset_id"]: int(t["metadata"]["duration_ms"]) for t in self.raw if t["present"]}
        self.has_audio = {t["asset_id"]: bool(t["metadata"].get("has_audio", False)) for t in self.raw}

    def fingerprint(self, assets: set[str] | list[str]) -> str | None:
        return pm.takes_fingerprint(self.by_id, assets)


def _style_resolver(db: Any):
    builtin = {p["profile_id"]: p["label"] for p in style_profiles.catalog()["profiles"]}
    custom: dict[str, str] = {}
    if _table_exists(db, "custom_brand_profiles"):
        custom = {row[0]: row[1] for row in db.execute("SELECT profile_id, label FROM custom_brand_profiles")}

    def resolve(ident: Any) -> str | None:
        if not isinstance(ident, str):
            return None
        return builtin.get(ident) or custom.get(ident)
    return resolve


def _table_exists(db: Any, name: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


class _Node:
    """A built (validated) node not necessarily stored yet; ``load_node`` shape."""

    def __init__(self, data: dict) -> None:
        self.data = data

    @property
    def node_id(self) -> str | None:
        return self.data.get("node_id")


class _Session:
    """State of one session's migration (inside one write transaction)."""

    def __init__(self, lib: Any, session: str, report: _Report, studio: Any) -> None:
        self.lib, self.db, self.session, self.report = lib, lib.db, session, report
        self.studio = studio if studio is not None else _Reducer()
        self.takes = _Takes(lib, session)
        self.style_label = _style_resolver(lib.db)
        self.evidence: dict = {}
        self.seq = 0
        self.now = store.now_s()
        self.brief_fp: str | None = None
        # (stage, parent_id, payload_digest) -> node_id, existing and created in this run.
        self.index: dict[tuple, str] = {}
        self.created_ids: set[str] = set()
        self.count = store.count_nodes(lib.db, session)
        for node in store.load_nodes(lib.db, session):
            self.index[(node["stage"], node["parent_id"], node["payload_digest"])] = node["node_id"]

    # ----------------------------------------------------------- building

    def _evidence_for(self, assets: set[str]) -> dict:
        missing = (assets & set(self.takes.durations)) - set(self.evidence)
        if missing:
            self.evidence.update(pm.load(self.lib, self.session, missing))
        return self.evidence

    def build(self, stage: str, raw: dict, path: list[dict], *, status: str,
              created_at: int | None = None, derived_from: str | None = None,
              brief_fp: str | None = None) -> tuple[dict | None, list[dict]]:
        """Validate ``raw`` under ``path`` (root→parent node dicts) exactly as
        ``propose`` does and return an unsaved ``load_node``-shaped dict."""
        parent = path[-1] if path else None
        ctx = pp.StageContext(stage=stage, durations=self.takes.durations, parent=parent,
                              path_duration_ms=int(parent["metrics"]["duration_ms"]) if parent else 0,
                              style_label=self.style_label)
        normalized, errors = pp.validate_proposal(stage, raw, ctx, index=None, server_fields=True)
        if errors:
            return None, errors
        payload = normalized["payload"]
        if stage in ("story", "cut"):
            assets = {c["asset_id"] for c in payload["clips"]}
            if stage == "cut":
                assets |= {c["asset_id"] for c in parent["payload"]["clips"]}
            judge = pm.EdgeJudge(self._evidence_for(assets | {c["asset_id"] for c in payload.get("exclusions") or []}),
                                 self.takes.durations, self.takes.has_audio)
            assets = {c["asset_id"] for c in payload["clips"]}
        if stage == "story":
            metrics, warnings = pm.story_metrics(payload, judge)
        elif stage == "cut":
            metrics, warnings, blocking = pm.cut_metrics(payload, parent["payload"], judge)
            if blocking:
                return None, [pp.error(None, field, message) for field, message in blocking]
        elif stage == "look":
            metrics, warnings = pm.look_metrics(payload, ctx.path_duration_ms,
                                                self.style_label(payload["style_profile"]) or "")
            assets = set(parent["assets"])
        else:
            metrics, warnings = pm.sound_metrics(payload, ctx.path_duration_ms)
            assets = set(parent["assets"])
        if store.payload_size(payload) > LIMITS["node_payload_bytes"]:
            return None, [pp.error(None, "proposal", f"La proposta supera {LIMITS['node_payload_bytes']} byte.")]
        common = normalized["common"]
        node = {
            "node_id": None, "stage": stage, "parent_id": parent["node_id"] if parent else None,
            "derived_from": derived_from, "origin": "migrated", "actor": "studio", "answers_request_id": None,
            "title": common["title"], "summary": common["summary"], "rationale": common["rationale"],
            "tradeoffs": common["tradeoffs"], "limitations": common["limitations"],
            "rank": common["rank"] or 1, "recommended": False, "payload": payload,
            "payload_digest": _digest(payload), "metrics": metrics, "warnings": warnings[:8],
            "assets": sorted(assets), "brief_fp": brief_fp if stage == "story" else self.brief_fp,
            "takes_fp": self.takes.fingerprint(assets), "status": status, "status_version": 0,
            "created_seq": self.seq, "created_at": created_at if created_at else self.now,
        }
        problem = self.compose_error(path + [node])
        if problem:
            return None, [pp.error(None, problem[0], problem[1])]
        return node, []

    def compose(self, path: list[dict]) -> production_render.Composition:
        return production_render.compose(self.studio, self.lib, self.session, path)

    def compose_error(self, path: list[dict]) -> tuple[str, str] | None:
        try:
            self.compose(path)
        except ProductionError as exc:
            field = str((exc.details[0] if exc.details else {}).get("field") or "")
            return (field or path[-1]["stage"])[:120], exc.message[:300]
        except (LibraryError, ProjectFormatError, ValueError, KeyError, TypeError) as exc:
            return path[-1]["stage"], str(exc)[:300] or "composizione non valida"
        return None

    # ----------------------------------------------------------- storing

    def store_node(self, node: dict, *, source: dict) -> tuple[str, bool]:
        """Insert ``node`` (or reuse an identical one) and return ``(node_id, created)``."""
        key = (node["stage"], node["parent_id"], node["payload_digest"])
        existing = self.index.get(key)
        if existing is not None:
            node["node_id"] = existing
            self.report.data["reused"] += 1
            if existing not in self.created_ids:
                self.report.note("Alcune proposte erano già presenti nell'albero v3: riusate senza cambiarne lo stato.")
            return existing, False
        if self.count + 1 > LIMITS["nodes_per_project"]:
            raise ProductionError("validation", f"Limite tecnico di {LIMITS['nodes_per_project']} proposte per progetto.")
        node["node_id"] = tree.new_node_id(node["stage"])
        node["created_seq"] = self.seq
        store.insert_node(self.db, self.session, node)
        store.append_event(self.db, self.session, self.seq, "migrate", "studio", node_id=node["node_id"],
                           data={"stage": node["stage"], "parent_id": node["parent_id"],
                                 "status": node["status"], **source}, now=self.now)
        self.index[key] = node["node_id"]
        self.created_ids.add(node["node_id"])
        self.count += 1
        self.report.data["created"][node["stage"]] += 1
        if node["status"] == "kept":
            self.report.data["kept"] += 1
        return node["node_id"], True

    def load(self, node_id: str) -> dict:
        node = store.load_node(self.db, self.session, node_id)
        assert node is not None
        return node

    def path_of(self, node_id: str) -> list[dict]:
        return store.load_path(self.db, self.session, node_id)


def _errors_text(errors: list[dict]) -> str:
    parts = []
    for item in errors[:3]:
        field = item.get("field") or ""
        parts.append(f"{field}: {item['message']}" if field and field not in item["message"] else item["message"])
    text = " · ".join(parts)
    if len(errors) > 3:
        text += f" (+{len(errors) - 3} altri problemi)"
    return text[:600]


# ================================================================== signature

def render_signature(tape: ProjectTape) -> dict:
    """Render inputs of a v11 tape that do not depend on clip identifiers.

    Two tapes with the same signature render the same video: clips, captions
    and their configuration, motion, transitions, graphics, scenes, overlays,
    audio, mixer, master and the parts of the style profile the renderer reads
    (outro, ivory brand, graphic style; the graphic style only matters when
    graphics or scenes exist)."""
    view = tape.view
    index = {c["clip_id"]: i for i, c in enumerate(view.clips)}

    def remap(row: dict, *keys: str) -> dict:
        out = dict(row)
        for key in keys:
            if key in out:
                out[key] = index.get(out[key], out[key])
        return out
    style = view.style_profile or {}
    # Cue IDs never reach the render (a generated caption source gets fresh IDs).
    captions = [{k: v for k, v in cue.items() if k != "id"} for cue in multi_output_captions(tape)] \
        if view.clips else []
    visual = bool(view.graphic_overlays or view.scene_templates)
    return {
        "clips": [[c["source"]["sha256"], c["start_ms"], c["end_ms"], c.get("speed_pct", 100),
                   bool(c.get("muted", False)), c.get("gain_db", 0)] for c in view.clips],
        "captions": captions,
        "caption_style": [view.caption_style, view.caption_config] if captions else None,
        "video_fx": [remap(fx, "segment_id") for fx in view.video_fx],
        "video_transitions": [remap(t, "left_segment_id", "right_segment_id") for t in view.video_transitions],
        "graphic_overlays": [remap(g, "segment_id") for g in view.graphic_overlays],
        "scene_templates": list(view.scene_templates),
        "image_overlays": list(view.image_overlays),
        "video_overlays": list(view.video_overlays),
        "audio_clips": list(view.audio_clips),
        "audio_mix": view.audio_mix,
        "audio_master": view.multi_audio,
        "brand_outro": style.get("outro"),
        "ivory_brand": style.get("profile_id") == "ibrida_avorio" and style.get("version") == 1,
        "graphic_style": style_profiles.graphic_style(view.style_profile) if visual else None,
        "tail_ms": tail_ms(tape),
    }


_SIGNATURE_LABELS = {
    "clips": "clip", "captions": "sottotitoli", "caption_style": "stile dei sottotitoli",
    "video_fx": "effetti video", "video_transitions": "transizioni", "graphic_overlays": "grafiche",
    "scene_templates": "scene", "image_overlays": "immagini", "video_overlays": "video B-roll",
    "audio_clips": "suoni", "audio_mix": "mixer", "audio_master": "master audio",
    "brand_outro": "chiusura del brand", "ivory_brand": "profilo di stile", "graphic_style": "stile grafico",
    "tail_ms": "chiusura",
}


def _signature_diff(a: dict, b: dict) -> list[str]:
    return [_SIGNATURE_LABELS.get(k, k) for k in a if _digest(a[k]) != _digest(b.get(k))]


# =================================================================== v2 rows

def _v2_rows(db: Any, session: str, variant: str) -> dict:
    """Workflow v2 rows of one variant (read-only; no DDL)."""
    out = {"brief": None, "updated_at": None, "analyses": [], "selections": []}
    if not all(_table_exists(db, t) for t in _V2_TABLES):
        return out
    row = db.execute("SELECT brief_json, updated_at FROM editorial_workflow_v2 WHERE session=? AND variant=?",
                     (session, variant)).fetchone()
    if row is not None:
        out["brief"] = json.loads(row[0]) if row[0] else None
        out["updated_at"] = int(row[1])
    for table, key in (("editorial_analyses_v2", "analyses"), ("editorial_selections_v2", "selections")):
        ident = "analysis_id" if key == "analyses" else "selection_id"
        rows = db.execute(f"SELECT {ident}, phase, version, payload_json, created_at FROM {table} "
                          "WHERE session=? AND variant=? ORDER BY version, created_at", (session, variant))
        for rid, phase, version, raw, created in rows:
            try:
                record = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(record, dict):
                continue
            record.update({ident: rid, "phase": phase, "version": int(version), "created_at": int(created)})
            out[key].append(record)
    return out


def _latest(selections: list[dict], phase: str) -> dict | None:
    rows = [s for s in selections if s.get("phase") == phase]
    return max(rows, key=lambda s: (s["version"], s["created_at"])) if rows else None


# ============================================================ v2 conversion

def _common(alt: dict, *, title_fallback: str) -> dict:
    rationale = _prose(alt.get("rationale"), LIMITS["rationale_chars"], "Proposta migrata dal workflow v2.")
    out = {
        "title": _line(alt.get("title"), LIMITS["title_chars"], title_fallback),
        "summary": _summary(rationale, title_fallback),
        "rationale": rationale,
        "tradeoffs": _prose(alt.get("tradeoffs"), 600),
        "limitations": _prose(alt.get("limitations"), 600),
    }
    if type(alt.get("rank")) is int and 1 <= alt["rank"] <= LIMITS["nodes_per_project"]:
        out["rank"] = alt["rank"]
    refs = [r for r in alt.get("evidence_refs") or [] if isinstance(r, str) and r.strip()]
    if refs:
        out["evidence_refs"] = refs[:24]
    return out


def _clip(row: dict) -> dict:
    clip = {k: row.get(k) for k in ("asset_id", "start_ms", "end_ms")}
    clip["reason"] = _line(row.get("reason"), 240, "Clip migrata.")
    if row.get("speed_pct", 100) != 100:
        clip["speed_pct"] = row["speed_pct"]
    if row.get("muted"):
        clip["muted"] = True
    return clip


def _story_raw(alt: dict) -> dict:
    raw = {**_common(alt, title_fallback="Storia migrata"),
           "clips": [_clip(c) for c in alt.get("clips") or []]}
    if alt.get("assembled_text"):
        raw["assembled_text"] = _prose(alt["assembled_text"], 8000)
    if alt.get("exclusions"):
        raw["exclusions"] = [_clip(c) for c in alt["exclusions"]]
    if alt.get("cut_items"):
        raw["cut_items"] = copy.deepcopy(alt["cut_items"])
    return raw


def _cut_raw(alt: dict) -> dict:
    raw = {**_common(alt, title_fallback="Taglio migrato"), "clips": [_clip(c) for c in alt.get("clips") or []]}
    vad = alt.get("vad_profile")
    if isinstance(vad, str) and vad.strip() and len(vad.strip()) <= pp.MAX_VAD_NAME and "\n" not in vad:
        raw["engine"] = {"vad": vad.strip()}
    if alt.get("commands"):
        raw["audio_commands"] = copy.deepcopy(alt["commands"])
    return raw


def _look_raw(alt: dict, style_label) -> tuple[dict | None, str | None]:
    commands = copy.deepcopy(alt.get("commands") or [])
    style = alt.get("style_profile")
    explicit = next((c["payload"].get("profile_id") for c in commands if isinstance(c, dict)
                     and c.get("type") == "style.profile.apply" and isinstance(c.get("payload"), dict)), None)
    if style_label(style) is None:
        if explicit is not None and style_label(explicit) is not None:
            style = explicit
        else:
            return None, (f"profilo di stile «{_line(style, 60, '?')}» sconosciuto nel v3 e nessun "
                          "style.profile.apply esplicito: la grafica cambierebbe aspetto")
    label = _line(alt.get("direction_label"), 80, "Direzione migrata")
    ident = _slug(label)
    if not _DIRECTION_ID.fullmatch(ident or ""):
        ident = alt.get("alternative_id") if _DIRECTION_ID.fullmatch(str(alt.get("alternative_id") or "")) else "migrata"
    raw = {**_common(alt, title_fallback="Grafica migrata"),
           "direction": {"id": ident, "label": label}, "style_profile": style, "commands": commands}
    if isinstance(alt.get("caption_settings"), dict):
        raw["caption_settings"] = copy.deepcopy(alt["caption_settings"])
    if alt.get("visual_beats"):
        raw["visual_beats"] = copy.deepcopy(alt["visual_beats"])
    return raw, None


def _same_clips(a: list[dict], b: list[dict]) -> bool:
    def key(rows):
        return [(c["asset_id"], c["start_ms"], c["end_ms"], c.get("speed_pct", 100), bool(c.get("muted")))
                for c in rows]
    return key(a) == key(b)


# =========================================================== sound (variant)

def _variant_sound(db: Any, session: str, variant: str) -> dict:
    """What the v2 Video materialization added as sound for this variant."""
    from . import sound_profile
    out = {"present": False, "profile": None, "brand": None, "error": None}
    if not _table_exists(db, "sound_profile_v1"):
        return out
    row = db.execute("SELECT 1 FROM sound_profile_v1 WHERE session=? AND variant=?", (session, variant)).fetchone()
    if row is None:
        return out
    brand_row = (db.execute("SELECT profile_id FROM editorial_brand_v2 WHERE session=? AND variant=?",
                            (session, variant)).fetchone() if _table_exists(db, "editorial_brand_v2") else None)
    brand = brand_row[0] if brand_row else "moltisanti_signature"
    outro = "A"
    if _table_exists(db, "editorial_outro_v1"):
        orow = db.execute("SELECT template FROM editorial_outro_v1 WHERE session=? AND variant=? AND profile_id=?",
                          (session, variant, brand)).fetchone()
        outro = orow[0] if orow else "A"
    out.update(present=True, brand=brand)
    try:
        out["profile"] = sound_profile.read(db, session, variant, outro)
    except (LibraryError, ValueError, KeyError, TypeError) as exc:
        out["error"] = str(exc)[:200] or "profilo sonoro non valido"
    return out


def _sound_settings(profile: dict) -> dict:
    from . import sound_profile
    settings = profile["settings"]
    music = profile.get("resolved", {}).get("music")
    if not isinstance(music, str) or music == "off" or music not in sound_profile.options("music"):
        music = None
    out: dict[str, Any] = {"music": music, "intensity": settings.get("intensity", "balanced")}
    if isinstance(settings.get("slots"), dict):
        out["slots"] = copy.deepcopy(settings["slots"])
    if isinstance(settings.get("smart_mix"), dict):
        out["smart_mix"] = copy.deepcopy(settings["smart_mix"])
    return out


# ======================================================== tape → v3 payloads

def _style_request(style: dict) -> dict:
    payload = {"profile_id": style["profile_id"], "version": style["version"],
               "overrides": copy.deepcopy(style.get("overrides") or {}),
               "graphics_mapping": 2 if style.get("graphics_mapping") == 2 else 1}
    if style.get("outro") is not None:
        payload["outro"] = copy.deepcopy(style["outro"])
    return payload


def tape_payloads(tape: ProjectTape, clip_ids: list[str]) -> tuple[dict | None, str | None]:
    """Express a v11 tape view as v3 stage payloads (story clips, look and sound commands).

    ``clip_ids`` are the deterministic clip IDs of the composed cut (same order
    as the tape clips); graphics, motion and transitions are re-anchored on
    them. Returns ``(parts, None)`` or ``(None, reason)``."""
    view = tape.view
    clips = list(view.clips)
    if not clips:
        return None, "montaggio vuoto"
    if len(clips) > LIMITS["clips_per_node"]:
        return None, f"{len(clips)} clip: il v3 ne ammette al massimo {LIMITS['clips_per_node']}"
    gains = [c for c in clips if c.get("gain_db", 0) != 0]
    if gains:
        return None, ("guadagno per clip (clip.audio.gain) su "
                      f"{len(gains)} clip: non esprimibile in una proposta v3")
    rows = []
    for c in clips:
        row = {"asset_id": c["source"]["sha256"], "start_ms": c["start_ms"], "end_ms": c["end_ms"]}
        if c.get("speed_pct", 100) != 100:
            row["speed_pct"] = c["speed_pct"]
        if c.get("muted"):
            row["muted"] = True
        rows.append(row)
    if len(clip_ids) != len(clips):
        return {"clips": rows}, None
    ident = {c["clip_id"]: new for c, new in zip(clips, clip_ids)}

    def anchored(row: dict, *keys: str) -> dict:
        out = copy.deepcopy(row)
        for key in keys:
            out[key] = ident[out[key]]
        return out
    look: list[dict] = []
    if view.style_profile:
        look.append({"type": "style.profile.apply", "payload": _style_request(view.style_profile)})
    if view.source_captions:
        look.append({"type": "caption.sources.set", "payload": {
            "sources": [copy.deepcopy(dict(s)) for s in view.source_captions], "style": view.caption_style}})
        if view.caption_config is not None:
            look.append({"type": "caption.configure", "payload": {"config": copy.deepcopy(view.caption_config)}})
    look += [{"type": "graphic.overlay.add", "payload": {"graphic": anchored(g, "segment_id")}}
             for g in view.graphic_overlays]
    look += [{"type": "video.transform.add", "payload": {"effect": anchored(fx, "segment_id")}}
             for fx in view.video_fx]
    look += [{"type": "video.transition.add",
              "payload": {"transition": anchored(t, "left_segment_id", "right_segment_id")}}
             for t in view.video_transitions]
    look += [{"type": "scene.template.add", "payload": {"scene": copy.deepcopy(s)}} for s in view.scene_templates]
    look += [{"type": "image.overlay.add", "payload": {"image": copy.deepcopy(i)}} for i in view.image_overlays]
    look += [{"type": "video.overlay.add", "payload": {"video": copy.deepcopy(v)}} for v in view.video_overlays]
    sound: list[dict] = []
    if view.multi_audio and view.multi_audio != default_multi_audio():
        sound.append({"type": "audio.master.configure", "payload": copy.deepcopy(view.multi_audio)})
    if view.audio_mix and view.audio_mix != default_audio_mix():
        sound.append({"type": "audio.mixer.configure", "payload": copy.deepcopy(view.audio_mix)})
    sound += [{"type": "audio.add", "payload": {"clip": copy.deepcopy(a)}} for a in view.audio_clips]
    if len(look) > LIMITS["commands_per_node"]:
        return None, f"{len(look)} comandi grafici: il v3 ne ammette al massimo {LIMITS['commands_per_node']}"
    if len(sound) > LIMITS["commands_per_node"]:
        return None, f"{len(sound)} comandi audio: il v3 ne ammette al massimo {LIMITS['commands_per_node']}"
    style = (view.style_profile or {}).get("profile_id") or FALLBACK_STYLE
    return {"clips": rows, "look": look, "sound": sound, "style_profile": style}, None


# ================================================================ migration

class _Migration:
    def __init__(self, ctx: _Session) -> None:
        self.ctx = ctx
        self.report = ctx.report
        # (variant, analysis_id, alternative_id) -> node dict (stored) per phase.
        self.story: dict[tuple, dict] = {}
        self.cut: dict[tuple, dict] = {}
        self.look: dict[tuple, dict] = {}
        self.kept: set[str] = set()

    # ------------------------------------------------------------ helpers

    def _skip(self, variant: str, stage: str, source: str, reason: str) -> None:
        self.report.add("skipped", {"variant": variant, "stage": stage, "source": source[:160],
                                    "reason": reason[:600]})

    def _store(self, stage: str, raw: dict, path: list[dict], *, variant: str, source: str,
               kept: bool, created_at: int | None = None, derived_from: str | None = None,
               brief_fp: str | None = None) -> dict | None:
        node, errors = self.ctx.build(stage, raw, path, status="kept" if kept else "proposed",
                                      created_at=created_at, derived_from=derived_from, brief_fp=brief_fp)
        if node is None and stage == "story" and "cut_items" in raw:
            # Restorable cuts are auxiliary: keep the story, report the loss.
            retry = {k: v for k, v in raw.items() if k != "cut_items"}
            node, errors2 = self.ctx.build(stage, retry, path, status="kept" if kept else "proposed",
                                           created_at=created_at, derived_from=derived_from, brief_fp=brief_fp)
            if node is not None:
                self.report.note(f"{variant}: tagli ripristinabili di «{raw.get('title')}» non migrati "
                                 f"({_errors_text(errors)}).")
            else:
                errors = errors2
        if node is None:
            self._skip(variant, stage, source, _errors_text(errors))
            return None
        node_id, _ = self.ctx.store_node(node, source={"source": source[:160], "variant": variant})
        stored = self.ctx.load(node_id)
        return self._keep_chain(stored) if kept else stored

    # ----------------------------------------------------------- workflow

    def workflow(self, variant: str, v2: dict) -> dict:
        """Map one variant's workflow v2 onto the tree; returns kept sound leaves."""
        analyses = v2["analyses"]
        selections = {s["selection_id"]: s for s in v2["selections"]}
        latest = {p: _latest(v2["selections"], p) for p in wf.PHASES}
        kept_pairs = self._kept_pairs(latest)
        summary = {"variant": variant, "kind": "workflow", "analyses": len(analyses),
                   "selections": len(v2["selections"]), "finals": 0}
        for analysis in [a for a in analyses if a.get("phase") == "content"]:
            for alt in analysis.get("alternatives") or []:
                key = (analysis["analysis_id"], alt.get("alternative_id"))
                source = f"contenuti {analysis['analysis_id']}:{alt.get('alternative_id')}"
                node = self._store("story", _story_raw(alt), [], variant=variant, source=source,
                                   kept=("content",) + key in kept_pairs, created_at=analysis["created_at"],
                                   brief_fp=analysis.get("brief_fingerprint"))
                if node is not None:
                    self.story[(variant,) + key] = node
        for analysis in [a for a in analyses if a.get("phase") == "audio"]:
            parent_sel = selections.get(analysis.get("parent_selection_id"))
            origin = analysis.get("content_alternative_id") or (parent_sel or {}).get("alternative_id")
            story = self.story.get((variant, (parent_sel or {}).get("analysis_id"), origin))
            for alt in analysis.get("alternatives") or []:
                source = f"audio {analysis['analysis_id']}:{alt.get('alternative_id')}"
                if story is None:
                    self._skip(variant, "cut", source, "La storia di partenza non è stata migrata.")
                    continue
                key = (analysis["analysis_id"], alt.get("alternative_id"))
                node = self._store("cut", _cut_raw(alt), [story], variant=variant, source=source,
                                   kept=("audio",) + key in kept_pairs, created_at=analysis["created_at"])
                if node is not None:
                    self.cut[(variant,) + key] = node
        leaves: list[dict] = []
        sound = None
        for analysis in [a for a in analyses if a.get("phase") == "video"]:
            audio_key = self._audio_choice(selections.get(analysis.get("parent_selection_id")),
                                           analysis.get("content_alternative_id"))
            cut = self.cut.get((variant,) + audio_key) if audio_key else None
            audio_alt = self._alt(analyses, audio_key) if audio_key else None
            for alt in analysis.get("alternatives") or []:
                key = (analysis["analysis_id"], alt.get("alternative_id"))
                source = f"video {analysis['analysis_id']}:{alt.get('alternative_id')}"
                selected = ("video",) + key in kept_pairs
                if cut is None or audio_alt is None:
                    self._skip(variant, "look", source, "Il taglio di partenza non è stato migrato.")
                    continue
                parent = cut
                if alt.get("clips") and not _same_clips(alt["clips"], audio_alt.get("clips") or []):
                    parent = self._recut(variant, analysis, alt, audio_alt, cut, kept=selected)
                    if parent is None:
                        continue
                raw, reason = _look_raw(alt, self.ctx.style_label)
                if raw is None:
                    self._skip(variant, "look", source, reason)
                    continue
                path = self.ctx.path_of(parent["node_id"])
                look = self._store("look", raw, path, variant=variant, source=source, kept=selected,
                                   created_at=analysis["created_at"])
                if look is None:
                    continue
                self.look[(variant,) + key] = look
                if selected:
                    if sound is None:
                        sound = _variant_sound(self.ctx.db, self.ctx.session, variant)
                    leaf = self._sound(variant, look, sound)
                    if leaf is not None:
                        leaves.append(leaf)
        summary["finals"] = len(leaves)
        self.report.add("variants", summary)
        return {"leaves": leaves}

    @staticmethod
    def _alt(analyses: list[dict], key: tuple) -> dict | None:
        analysis = next((a for a in analyses if a["analysis_id"] == key[0]), None)
        return next((x for x in (analysis or {}).get("alternatives") or [] if x.get("alternative_id") == key[1]), None)

    @staticmethod
    def _audio_choice(selection: dict | None, origin: str | None) -> tuple | None:
        if not selection:
            return None
        sources = selection.get("video_sources") or []
        if sources:
            match = next((s for s in sources if s.get("content_alternative_id") == origin), None)
            if match is None:
                return None
            return (match.get("analysis_id"), match.get("alternative_id"))
        return (selection.get("analysis_id"), selection.get("alternative_id"))

    @staticmethod
    def _kept_pairs(latest: dict) -> set[tuple]:
        pairs: set[tuple] = set()
        content = latest.get("content")
        if content:
            ids = [content.get("alternative_id")] + [s.get("alternative_id") for s in content.get("audio_sources") or []]
            pairs |= {("content", content.get("analysis_id"), i) for i in ids}
        audio = latest.get("audio")
        if audio:
            pairs.add(("audio", audio.get("analysis_id"), audio.get("alternative_id")))
            pairs |= {("audio", s.get("analysis_id"), s.get("alternative_id")) for s in audio.get("video_sources") or []}
        video = latest.get("video")
        if video:
            pairs.add(("video", video.get("analysis_id"), video.get("alternative_id")))
            pairs |= {("video", c.get("analysis_id"), c.get("alternative_id")) for c in video.get("video_choices") or []}
        return pairs

    def _keep_chain(self, node: dict) -> dict:
        """A chosen node keeps its whole path: nodes created as proposed in this
        run (e.g. a story first met in a variant that did not choose it) become
        kept; nodes that existed before the migration are never changed."""
        for item in self.ctx.path_of(node["node_id"]):
            if item["status"] != "kept" and item["node_id"] in self.ctx.created_ids:
                store.set_status(self.ctx.db, self.ctx.session, item["node_id"], "kept", item["status_version"])
                self.report.data["kept"] += 1
        return self.ctx.load(node["node_id"])

    def _recut(self, variant: str, analysis: dict, alt: dict, audio_alt: dict, cut: dict, *,
               kept: bool) -> dict | None:
        """A Video-phase recut (v2 video alternative with its own clips) becomes a
        cut derived from the audio cut, with the audio commands rippled like v2."""
        story = self.ctx.load(cut["parent_id"])
        commands = list(audio_alt.get("commands") or [])
        if commands:
            mapper = timeline_remap.build_clip_mapper(audio_alt["clips"], alt["clips"])
            commands = timeline_remap.remap_commands(commands, mapper)
        title = _line(f"{cut['title']} · {_line(alt.get('title'), 60, 'ritocco Video')}", LIMITS["title_chars"],
                      "Taglio migrato")
        raw = {"title": title, "summary": "Taglio ritoccato nella fase Video del workflow v2.",
               "rationale": _prose(alt.get("rationale"), LIMITS["rationale_chars"],
                                   "Taglio ritoccato nella fase Video del workflow v2."),
               "tradeoffs": _prose(alt.get("tradeoffs"), 600), "limitations": "",
               "clips": [_clip(c) for c in alt["clips"]]}
        if cut["payload"].get("engine"):
            raw["engine"] = copy.deepcopy(cut["payload"]["engine"])
        if commands:
            raw["audio_commands"] = commands
        return self._store("cut", raw, [story], variant=variant,
                           source=f"video {analysis['analysis_id']}:{alt.get('alternative_id')} (taglio)",
                           kept=kept, created_at=analysis["created_at"], derived_from=cut["node_id"])

    def _sound(self, variant: str, look: dict, sound: dict) -> dict | None:
        from . import sound_director, sound_profile
        path = self.ctx.path_of(look["node_id"])
        profile = sound["profile"]
        reproduced = False
        if sound["present"] and profile is not None and sound["brand"] == sound_profile.BRAND:
            settings = _sound_settings(profile)
            commands: list[dict] = []
            limitations = ""
            if profile["settings"].get("director", {}).get("automatic"):
                try:
                    plan = sound_director.for_variant(self.ctx.lib, self.ctx.compose(path).tape, profile, sound["brand"])
                except (LibraryError, ProductionError, ProjectFormatError) as exc:
                    plan = {"missing": [], "commands": [], "error": str(exc)}
                if plan.get("error") or plan["missing"]:
                    detail = plan.get("error") or "suoni da sincronizzare: " + ", ".join(plan["missing"][:8])
                    limitations = _prose(f"Regia sonora automatica non ricostruita ({detail}). "
                                         "Chiedi al Director una proposta di suono.", 600)
                    self.report.note(f"{variant}: regia sonora automatica non ricostruita ({detail[:160]}).")
                else:
                    commands = plan["commands"]
                    reproduced = True
            raw = {"title": "Suono attuale",
                   "summary": _line(f"Suoni della variante «{variant}» dell'editor precedente.", 240, "Suono attuale"),
                   "rationale": ("Profilo sonoro della variante nel workflow v2"
                                 + (", con la regia sonora automatica ricostruita." if reproduced else ".")),
                   "tradeoffs": "", "limitations": limitations, "settings": settings, "commands": commands}
        else:
            if sound["present"] and sound["error"]:
                self.report.note(f"{variant}: profilo sonoro non leggibile ({sound['error']}).")
            elif sound["present"] and sound["brand"] != sound_profile.BRAND:
                self.report.note(f"{variant}: il profilo sonoro non era attivo con lo stile «{sound['brand']}».")
            raw = {"title": "Senza suoni aggiunti",
                   "summary": _line(f"Nessun suono aggiunto nella variante «{variant}».", 240, "Senza suoni aggiunti"),
                   "rationale": "Nel workflow v2 la variante non aggiungeva suoni al video.",
                   "tradeoffs": "", "settings": {"music": None, "intensity": "off"}, "commands": []}
        return self._store("sound", raw, path, variant=variant, source=f"suono {variant}", kept=True)

    # --------------------------------------------------------------- tapes

    def tape(self, variant: str, tape: ProjectTape, *, workflow_leaves: list[dict]) -> None:
        """Import a variant tape as a kept «Video importato» path unless a
        migrated path of the same variant already reproduces it exactly."""
        original = render_signature(tape)
        if tape.view.approved:
            self.report.note(f"{variant}: era confermato nell'editor precedente; nel v3 la conferma va ridata "
                             "in Esporta (la conferma è sempre e solo umana).")
        for leaf in workflow_leaves:
            try:
                composed = self.ctx.compose(self.ctx.path_of(leaf["node_id"]))
            except (ProductionError, LibraryError, ProjectFormatError):
                continue
            if _digest(render_signature(composed.tape)) == _digest(original):
                title = " · ".join(n["title"] for n in self.ctx.path_of(leaf["node_id"]))
                self.report.add("imported_finals", {"variant": variant, "leaf_node_id": leaf["node_id"],
                                                    "title": _line(title, 240, leaf["title"]), "kind": "workflow"})
                return
        label = _line(variant, 60, "variante")
        title = _line(f"Video importato · {label}", LIMITS["title_chars"], "Video importato")
        summary = _line(f"Importato dal montaggio «{label}» dell'editor precedente.", 240, "Video importato")
        rationale = (f"Riproduce il montaggio «{label}» salvato nell'editor precedente: "
                     "clip, grafica e suoni sono gli stessi.")
        base = {"summary": summary, "rationale": rationale, "tradeoffs": ""}
        if tape.view.approved:
            base["limitations"] = "Era confermato nell'editor precedente: riconfermalo in Esporta."
        parts, reason = tape_payloads(tape, [])
        if parts is None:
            self.report.add("not_migrable", {"variant": variant, "reason": reason})
            return
        missing = {r["asset_id"] for r in parts["clips"]} - set(self.ctx.takes.durations)
        if missing:
            self.report.add("not_migrable", {"variant": variant,
                                             "reason": "take originale mancante o modificato nel progetto"})
            return
        clips = [{**row, "reason": f"Dal montaggio «{label}»"[:240]} for row in parts["clips"]]
        story, errors = self.ctx.build("story", {**base, "title": title, "clips": clips}, [], status="kept",
                                       brief_fp=self.ctx.brief_fp)
        cut = look = sound = None
        if story is not None:
            story["node_id"] = "candidate-story"
            cut, errors = self.ctx.build("cut", {**base, "title": "Montaggio originale", "clips": clips},
                                         [story], status="kept")
        if cut is not None:
            cut["node_id"] = "candidate-cut"
            composed_cut = self.ctx.compose([story, cut])
            parts, reason = tape_payloads(tape, [c["clip_id"] for c in composed_cut.clips])
            if parts is None:
                self.report.add("not_migrable", {"variant": variant, "reason": reason})
                return
            look, errors = self.ctx.build("look", {**base, "title": "Grafica originale",
                                                   "direction": dict(IMPORTED_DIRECTION),
                                                   "style_profile": parts["style_profile"],
                                                   "commands": parts["look"]}, [story, cut], status="kept")
        if look is not None:
            look["node_id"] = "candidate-look"
            sound_settings = {"music": None, "intensity": "balanced" if parts["sound"] else "off"}
            sound, errors = self.ctx.build("sound", {**base, "title": "Suono originale", "settings": sound_settings,
                                                     "commands": parts["sound"]}, [story, cut, look], status="kept")
        if sound is None:
            self.report.add("not_migrable", {"variant": variant, "reason": _errors_text(errors)})
            return
        composed = self.ctx.compose([story, cut, look, sound])
        differences = _signature_diff(original, render_signature(composed.tape))
        if differences:
            reason = "la ricostruzione non coincide con il montaggio originale (" + ", ".join(differences[:6]) + ")"
            if not tape.view.style_profile and {"stile grafico", "profilo di stile"} & set(differences):
                reason += ": il montaggio non ha un profilo di stile, richiesto da ogni grafica v3"
            self.report.add("not_migrable", {"variant": variant, "reason": reason})
            return
        ids: dict[str, str] = {}
        node_id = ""
        for node in (story, cut, look, sound):
            alias = node["node_id"]
            node["parent_id"] = ids[node["parent_id"]] if node["parent_id"] else None
            node["node_id"] = None
            node_id, _ = self.ctx.store_node(node, source={"source": f"montaggio {variant}"[:160], "variant": variant})
            ids[alias or "candidate-sound"] = node_id
        self.report.add("imported_finals", {"variant": variant, "leaf_node_id": node_id,
                                            "title": title, "kind": "tape"})


# ============================================================ brief/coverage

def _brief(db: Any, session: str, variants: list[str]) -> tuple[dict | None, int | None]:
    best: tuple[int, dict] | None = None
    if not _table_exists(db, "editorial_workflow_v2"):
        return None, None
    for row in db.execute("SELECT variant, brief_json, updated_at FROM editorial_workflow_v2 "
                          "WHERE session=? AND brief_json IS NOT NULL", (session,)):
        if row[0] not in variants:
            continue
        try:
            brief = wf.validate_brief(json.loads(row[1]))
        except (TypeError, ValueError, wf.WorkflowValidationError):
            continue
        if best is None or int(row[2]) > best[0]:
            best = (int(row[2]), brief)
    return (best[1], best[0]) if best else (None, None)


def _coverage(analyses: list[dict], take_ids: set[str]) -> list[dict] | None:
    content = [a for a in analyses if a.get("phase") == "content" and isinstance(a.get("take_coverage"), list)]
    if not content:
        return None
    latest = max(content, key=lambda a: (a["created_at"], a["version"]))
    coverage, errors = pp.validate_coverage(latest["take_coverage"], take_ids)
    return coverage if not errors else None


# ================================================================== notebook

def _notebook_entries(db: Any, session: str) -> list[dict]:
    if not _table_exists(db, "editorial_v1"):
        return []
    out = []
    for variant, version, raw in db.execute(
            "SELECT variant, version, entry FROM editorial_v1 WHERE session=? ORDER BY variant, version", (session,)):
        try:
            entry = json.loads(raw)
        except (TypeError, ValueError):
            entry = {"unreadable": True}
        out.append({"variant": variant, "version": int(version), "entry": entry})
    return out


def _archive_path(lib: Any, session: str) -> Path:
    folder = _private_directory(_private_directory(lib.root / ARCHIVE_FOLDER[0]) / ARCHIVE_FOLDER[1])
    return folder / f"{session}.json"


def _write_archive(lib: Any, session: str, entries: list[dict]) -> str:
    """Atomic private (0600) read-only archive of the notebook v1 entries; no UI reads it."""
    target = _archive_path(lib, session)
    document = {"format": "pausio.notebook-v1-archive", "schema_version": 1, "session": session,
                "archived_at": store.now_s(), "entries": entries}
    raw = (json.dumps(document, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
    fd, name = tempfile.mkstemp(prefix=".archive-", suffix=".json", dir=target.parent)
    temp = Path(name)
    try:
        if os.name == "posix":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if target.is_symlink():
            raise LibraryError("Percorso dell'archivio non sicuro.")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return "/".join((*ARCHIVE_FOLDER, target.name))


# ==================================================================== marker

def _ensure_marker(db: Any) -> None:
    db.execute(f"""CREATE TABLE IF NOT EXISTS {MARKER_TABLE} (
        session TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
        tool_version INTEGER NOT NULL,
        migrated_at INTEGER NOT NULL,
        source_digest TEXT NOT NULL,
        report_json TEXT NOT NULL
    )""")


def _marker(db: Any, session: str) -> dict | None:
    if not _table_exists(db, MARKER_TABLE):
        return None
    row = db.execute(f"SELECT tool_version, migrated_at, source_digest, report_json FROM {MARKER_TABLE} "
                     "WHERE session=?", (session,)).fetchone()
    if row is None:
        return None
    return {"tool_version": int(row[0]), "migrated_at": int(row[1]), "source_digest": row[2],
            "report": json.loads(row[3])}


def _source_digest(db: Any, session: str, variants: list[tuple[str, str]]) -> str:
    """Fingerprint of the legacy sources (to tell the author when they changed later)."""
    parts: list[Any] = [[v, hashlib.sha256(doc.encode("utf-8")).hexdigest()] for v, doc in variants]
    if all(_table_exists(db, t) for t in _V2_TABLES):
        for table, ident in (("editorial_analyses_v2", "analysis_id"), ("editorial_selections_v2", "selection_id")):
            parts.append(sorted(r[0] for r in db.execute(f"SELECT {ident} FROM {table} WHERE session=?", (session,))))
        parts.append(sorted([r[0], r[1]] for r in db.execute(
            "SELECT variant, workflow_version FROM editorial_workflow_v2 WHERE session=?", (session,))))
    if _table_exists(db, "editorial_v1"):
        parts.append(db.execute("SELECT COUNT(*) FROM editorial_v1 WHERE session=?", (session,)).fetchone()[0])
    if _table_exists(db, "sound_profile_v1"):
        parts.append(sorted([r[0], r[1]] for r in db.execute(
            "SELECT variant, version FROM sound_profile_v1 WHERE session=?", (session,))))
    return _digest(parts)


def _compact(report: dict) -> dict:
    keep = ("session", "status", "migrated_at", "tree_version", "created", "reused", "kept", "brief",
            "imported_finals", "not_migrable", "notebook_v1")
    out = {k: report[k] for k in keep}
    out["imported_finals"] = report["imported_finals"][:50]
    out["not_migrable"] = report["not_migrable"][:50]
    out["skipped"] = len(report["skipped"])
    return out


# ====================================================================== API

def _variants(db: Any, session: str) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in db.execute(
        "SELECT variant, document FROM assemblies WHERE session_id=? ORDER BY variant", (session,))
        if not str(r[0]).startswith(ASSEMBLY_PREFIX)]


def migrate_session(lib: Any, session: str, *, dry_run: bool = False, studio: Any = None) -> dict:
    """Migrate one session's legacy data into its v3 tree and return the report.

    Explicit and idempotent: a second call returns ``status="already_migrated"``
    and writes nothing. ``dry_run`` validates everything in a rolled-back
    transaction. v2 rows, tapes, sound profiles and notebook entries are only
    read. ``studio`` (optional) is the running ``SessionStudio``; without it a
    lock-free stand-in of its reducer composes the paths."""
    report = _Report(session, dry_run)
    row = lib.db.execute("SELECT title FROM sessions WHERE id=?", (session,)).fetchone()
    if row is None:
        raise LibraryError("Progetto non trovato.")
    report.data["project_title"] = str(row[0])[:120]
    marker = _marker(lib.db, session)
    variants = _variants(lib.db, session)
    if marker is not None:
        report.data.update(status="already_migrated", migrated_at=marker["migrated_at"],
                           previous=marker["report"])
        if marker["source_digest"] != _source_digest(lib.db, session, variants):
            report.note("I dati dell'editor precedente sono cambiati dopo la migrazione: "
                        "non vengono rimigrati automaticamente.")
        return report.data
    notebook = _notebook_entries(lib.db, session)
    report.data["notebook_v1"]["entries"] = len(notebook)
    try:
        with lib._write():
            store.ensure_tables(lib.db)
            _ensure_marker(lib.db)
            ctx = _Session(lib, session, report, studio)
            project = store.load_project(lib.db, session)
            names = [v for v, _ in variants]
            brief, _ = _brief(lib.db, session, names)
            rows = {v: _v2_rows(lib.db, session, v) for v in names}
            tapes: dict[str, ProjectTape] = {}
            for variant, document in variants:
                try:
                    tape = ProjectTape.from_dict(json.loads(document))
                except (ProjectFormatError, ValueError, TypeError) as exc:
                    report.add("not_migrable", {"variant": variant, "reason": f"montaggio illeggibile: {str(exc)[:200]}"})
                    continue
                if tape.is_multi_source:
                    tapes[variant] = tape
            has_work = (any(r["analyses"] for r in rows.values()) or any(t.view.clips for t in tapes.values())
                        or bool(notebook) or (brief is not None and project["brief"] is None))
            if not has_work:
                report.data["status"] = "nothing_to_migrate"
                raise _DryRun()
            # One write: every node and event of the migration shares one tree_version.
            coverage = None
            if not project["coverage"]:
                analyses = [a for r in rows.values() for a in r["analyses"]]
                coverage = _coverage(analyses, set(ctx.takes.by_id))
            if brief is not None and project["brief"] is None:
                ctx.seq = store.bump(lib.db, session, brief=brief, brief_fp=wf.canonical_digest(brief),
                                     coverage=coverage, now=ctx.now)
                report.data["brief"] = "migrated"
            else:
                ctx.seq = store.bump(lib.db, session, coverage=coverage, now=ctx.now)
                if brief is not None:
                    report.data["brief"] = "kept_existing"
            ctx.brief_fp = store.load_project(lib.db, session)["brief_fp"]
            migration = _Migration(ctx)
            for variant in names:
                v2 = rows[variant]
                leaves: list[dict] = []
                if v2["analyses"]:
                    leaves = migration.workflow(variant, v2)["leaves"]
                tape = tapes.get(variant)
                if tape is not None and tape.view.clips:
                    if not v2["analyses"]:
                        report.add("variants", {"variant": variant, "kind": "manual", "analyses": 0,
                                                "selections": 0, "finals": 0})
                    migration.tape(variant, tape, workflow_leaves=leaves)
                elif not v2["analyses"]:
                    report.add("variants", {"variant": variant, "kind": "empty", "analyses": 0,
                                            "selections": 0, "finals": 0})
            store.append_event(lib.db, session, ctx.seq, "migrate", "studio",
                               data={"tool_version": TOOL_VERSION, "created": dict(report.data["created"]),
                                     "reused": report.data["reused"]}, now=ctx.now)
            report.data["tree_version"] = ctx.seq
            if dry_run:
                report.data["status"] = "dry_run"
                raise _DryRun()
            if notebook:
                report.data["notebook_v1"]["archive"] = _write_archive(lib, session, notebook)
            report.data["status"] = "migrated"
            report.data["migrated_at"] = ctx.now
            lib.db.execute(f"INSERT INTO {MARKER_TABLE}(session, tool_version, migrated_at, source_digest, report_json) "
                           "VALUES(?, ?, ?, ?, ?)",
                           (session, TOOL_VERSION, ctx.now, _source_digest(lib.db, session, variants),
                            store.encode(_compact(report.data), 64 * 1024, "Il resoconto")))
    except _DryRun:
        pass
    except sqlite3.Error as exc:
        raise LibraryError("Archivio occupato o non scrivibile: chiudi Studio e riprova.") from exc
    return report.data


def migrate_all(lib: Any, *, dry_run: bool = False, studio: Any = None) -> dict:
    """``migrate_session`` for every session of the library (each in its own transaction)."""
    sessions = []
    failed = 0
    for row in lib.list_sessions():
        try:
            sessions.append(migrate_session(lib, row["id"], dry_run=dry_run, studio=studio))
        except (LibraryError, ProductionError) as exc:
            failed += 1
            sessions.append({"session": row["id"], "status": "failed", "dry_run": dry_run,
                             "error": str(exc)[:300]})
    totals = {"story": 0, "cut": 0, "look": 0, "sound": 0}
    for item in sessions:
        for stage, count in (item.get("created") or {}).items():
            totals[stage] += count
    statuses: dict[str, int] = {}
    for item in sessions:
        statuses[item["status"]] = statuses.get(item["status"], 0) + 1
    return {"dry_run": dry_run, "sessions": sessions, "created": totals, "statuses": statuses, "failed": failed}


# ============================================================== text report

_STAGE_IT = {"story": "storie", "cut": "tagli", "look": "grafiche", "sound": "suoni"}
_STATUS_IT = {"migrated": "migrato", "already_migrated": "già migrato (nessuna modifica)",
              "nothing_to_migrate": "niente da migrare", "dry_run": "prova (nessuna modifica)",
              "failed": "non riuscito"}


def format_report(report: dict) -> str:
    """Readable Italian text of a ``migrate_session``/``migrate_all`` report."""
    sessions = report["sessions"] if "sessions" in report else [report]
    lines: list[str] = []
    for item in sessions:
        lines.append(f"Progetto «{item.get('project_title') or item['session']}» ({item['session']}): "
                     f"{_STATUS_IT.get(item['status'], item['status'])}")
        if item["status"] == "failed":
            lines.append(f"  Errore: {item.get('error')}")
            continue
        if item["status"] == "already_migrated":
            lines.append(f"  Migrato il {time.strftime('%Y-%m-%d %H:%M', time.localtime(item['migrated_at']))}.")
        created = item.get("created") or {}
        if any(created.values()):
            lines.append("  Proposte create: " + ", ".join(f"{created[s]} {_STAGE_IT[s]}" for s in _STAGE_IT)
                         + f" · portate avanti {item.get('kept', 0)} · riusate {item.get('reused', 0)}")
        if item.get("brief") == "migrated":
            lines.append("  Brief: importato dal workflow v2 più recente.")
        elif item.get("brief") == "kept_existing":
            lines.append("  Brief: mantenuto quello già presente nel v3.")
        for final in item.get("imported_finals") or []:
            what = "percorso del workflow" if final.get("kind") == "workflow" else "video importato"
            lines.append(f"  Variante «{final['variant']}»: {what} «{final['title']}».")
        for bad in item.get("not_migrable") or []:
            lines.append(f"  Non migrabile «{bad['variant']}»: {bad['reason']}")
        for skip in item.get("skipped") or []:
            lines.append(f"  Saltata ({_STAGE_IT.get(skip['stage'], skip['stage'])}, {skip['variant']}, "
                         f"{skip['source']}): {skip['reason']}")
        notebook = item.get("notebook_v1") or {}
        if notebook.get("entries"):
            where = notebook.get("archive") or "non scritto in prova"
            lines.append(f"  Note v1: {notebook['entries']} voci archiviate in sola lettura ({where}).")
        for note in item.get("notes") or []:
            lines.append(f"  Nota: {note}")
    if "sessions" in report:
        totals = report["created"]
        lines.append("Totale proposte create: " + ", ".join(f"{totals[s]} {_STAGE_IT[s]}" for s in _STAGE_IT)
                     + (" (prova: nessuna modifica salvata)" if report["dry_run"] else ""))
    return "\n".join(lines) + "\n"


def run_cli(args: Any) -> int:
    """``pausio migrate-v3``: explicit, idempotent migration with a printed report."""
    from .media_library import MediaLibrary
    with MediaLibrary(args.library_dir) as lib:
        if args.all:
            report = migrate_all(lib, dry_run=args.dry_run)
            failed = report["failed"]
        else:
            report = migrate_session(lib, args.session, dry_run=args.dry_run)
            failed = 0
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else format_report(report),
          end="\n" if args.json else "")
    return 2 if failed else 0
