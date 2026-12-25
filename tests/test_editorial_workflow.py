"""Unit tests for sequential editorial workflow v2 domain, store, and schema."""
from __future__ import annotations

import ast
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from pausio import editorial_workflow as ew
from pausio import editorial_workflow_store as store
from pausio.media_library import LibraryError

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_IMPORTS = {
    "media",
    "ffmpeg",
    "sqlite3",
    "studio",
    "ml",
    "torch",
    "mlx",
    "silero",
    "media_library",
}


def _sample_brief(**overrides):
    data = {
        "audience": "Developer italiani su Instagram Reels",
        "thesis": "Un workflow sequenziale evita errori costosi nel montaggio.",
        "context": "Video educativo girato con smartphone.",
        "takeaway": "Blocca prima il contenuto, poi audio e grafica.",
        "format": "vertical-9x16",
        "tone": "chiaro e diretto",
        "target_duration_s": 45,
        "constraints": ["Niente musiche invadenti"],
        "required_claims": ["Ogni fase conserva le selezioni a monte"],
    }
    data.update(overrides)
    return data


def _sample_takes():
    return [
        {
            "asset_id": "take_a",
            "duration_ms": 10000,
            "has_audio": True,
            "transcript_key": "tr_a_1",
        },
        {
            "asset_id": "take_b",
            "duration_ms": 8000,
            "has_audio": True,
            "transcript_key": "tr_b_1",
        },
    ]


def _sample_durations():
    return {"take_a": 10000, "take_b": 8000}


def _sample_content_payload():
    return {
        "summary": "Due proposte narrative con copertura completa di entrambi i take.",
        "take_coverage": [
            {"asset_id": "take_a", "status": "included", "reason": "Hook e tesi principale"},
            {"asset_id": "take_b", "status": "included", "reason": "Esempio pratico finale"},
        ],
        "alternatives": [
            {
                "alternative_id": "nar-diretta",
                "rank": 1,
                "title": "Apertura diretta",
                "rationale": "Va subito alla tesi senza preamboli.",
                "tradeoffs": "Meno contesto iniziale.",
                "limitations": "Richiede sottotitoli chiari.",
                "evidence_refs": ["take_a:0-4000"],
                "clips": [
                    {"asset_id": "take_a", "start_ms": 1000, "end_ms": 5000, "reason": "Tesi"},
                    {"asset_id": "take_b", "start_ms": 500, "end_ms": 4500, "reason": "Esempio"},
                ],
                "assembled_text": "Prima parte. Seconda parte.",
                "exclusions": [
                    {"asset_id": "take_a", "start_ms": 0, "end_ms": 1000, "reason": "Silenzio"}
                ],
            },
            {
                "alternative_id": "nar-estesa",
                "rank": 2,
                "title": "Versione estesa",
                "rationale": "Include il contesto completo.",
                "tradeoffs": "Durata maggiore.",
                "clips": [
                    {"asset_id": "take_a", "start_ms": 500, "end_ms": 7000, "reason": "Contesto + tesi"},
                    {"asset_id": "take_b", "start_ms": 500, "end_ms": 6000, "reason": "Chiusura"},
                ],
            },
        ],
    }


def _sample_audio_payload(clips=None, commands=None):
    return {
        "summary": "Taglio naturale delle pause interne senza uscire dal contenuto bloccato.",
        "alternatives": [
            {
                "alternative_id": "aud-naturale",
                "rank": 1,
                "title": "Pacing naturale",
                "rationale": "Mantiene respiro intorno ai punti chiave.",
                "tradeoffs": "Leggermente più lungo di Tight.",
                "clips": clips
                if clips is not None
                else [
                    {"asset_id": "take_a", "start_ms": 1000, "end_ms": 2800, "reason": "Hook"},
                    {"asset_id": "take_a", "start_ms": 3100, "end_ms": 5000, "reason": "Tesi"},
                    {"asset_id": "take_b", "start_ms": 600, "end_ms": 4400, "reason": "Esempio"},
                ],
                "vad_profile": "silero-energy",
                "pause_removed_ms": 500,
                "joins_count": 2,
                "protected_words_ok": True,
                "uncertain_edges": [
                    {"output_ms": 1800, "status": "tight", "reason": "Attacco vicino a cons."}
                ],
                "audio_settings": {"loudness_lufs": -16, "denoise": False},
                "commands": commands if commands is not None else [
                    {"type": "audio.master.configure", "payload": {"enabled": True}}
                ],
            }
        ],
    }


def _sample_video_payload(commands=None):
    return {
        "summary": "Direzione essenziale con card nel terzo superiore.",
        "alternatives": [
            {
                "alternative_id": "vid-clean",
                "rank": 1,
                "title": "Clean Tech",
                "rationale": "Lascia spazio al volto e chiarisce i punti chiave.",
                "tradeoffs": "Pochi effetti grafici.",
                "direction_label": "Clean Tech",
                "style_profile": "clean_tech",
                "visual_beats": [
                    {
                        "output_start_ms": 0,
                        "duration_ms": 2200,
                        "kind": "hook",
                        "label": "Titolo apertura",
                        "reason": "Ancora l'attenzione nei primi secondi",
                    }
                ],
                "caption_settings": {"preset": "social", "max_lines": 2},
                "commands": commands if commands is not None else [
                    {"type": "scene.template.add", "payload": {"template": "floating_insight"}}
                ],
            }
        ],
    }


def _make_memory_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL)")
    db.execute(
        """CREATE TABLE assemblies (
            session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
            variant TEXT NOT NULL,
            document TEXT NOT NULL,
            PRIMARY KEY(session_id, variant)
        )"""
    )
    db.execute("INSERT INTO sessions VALUES ('s1', 'Sessione 1')")
    db.execute("INSERT INTO assemblies VALUES ('s1', 'draft-1', '{}')")
    return db


class PureDomainImportTests(unittest.TestCase):
    def test_editorial_workflow_has_no_forbidden_imports(self):
        source = (REPO_ROOT / "src" / "pausio" / "editorial_workflow.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.update(alias.name.split("."))
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.update(node.module.split("."))
        overlap = imported & FORBIDDEN_IMPORTS
        self.assertEqual(overlap, set(), f"Forbidden imports detected: {sorted(overlap)}")


class FingerprintAndSchemaTests(unittest.TestCase):
    def test_fingerprints_are_deterministic(self):
        self.assertIsNone(ew.brief_fingerprint(None))
        b1 = _sample_brief()
        b2 = _sample_brief(constraints=["Niente musiche invadenti"])
        self.assertEqual(ew.brief_fingerprint(b1), ew.brief_fingerprint(b2))
        b3 = _sample_brief(thesis="Una tesi completamente diversa.")
        self.assertNotEqual(ew.brief_fingerprint(b1), ew.brief_fingerprint(b3))

        takes = _sample_takes()
        self.assertEqual(ew.takes_fingerprint(takes), ew.takes_fingerprint(list(reversed(takes))))
        changed = [dict(takes[0], transcript_key="tr_a_2"), takes[1]]
        self.assertNotEqual(ew.takes_fingerprint(takes), ew.takes_fingerprint(changed))

    def test_json_schema_is_valid_draft_2020_12(self):
        schema_path = REPO_ROOT / "schemas" / "pausio-editorial-workflow-v2.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(schema["properties"]["schema_version"]["const"], ew.WORKFLOW_SCHEMA_VERSION)
        self.assertEqual(schema["properties"]["timeline_changed"]["const"], False)


class BriefValidationTests(unittest.TestCase):
    def test_valid_brief_defaults(self):
        out = ew.validate_brief({"audience": "Creator", "thesis": "Vai al punto."})
        self.assertEqual(out["format"], "vertical-9x16")
        self.assertEqual(out["context"], "")
        self.assertEqual(out["takeaway"], "")
        self.assertIsNone(out["target_duration_s"])
        self.assertEqual(out["constraints"], [])
        self.assertEqual(out["required_claims"], [])

    def test_rejects_invalid_briefs(self):
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_brief({"audience": "Creator"})
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_brief({"audience": "Creator", "thesis": "x" * 501})
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_brief({"audience": "Creator", "thesis": "ok", "target_duration_s": 4})
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_brief({"audience": "Creator", "thesis": "ok", "target_duration_s": 1801})
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_brief({"audience": "Creator", "thesis": "ok", "target_duration_s": True})
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_brief({"audience": "Creator", "thesis": "bad\ud800text"})
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_brief({"audience": "Creator", "thesis": "bad\x00text"})
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_brief({"audience": "Creator", "thesis": "ok", "unknown": 1})


class AnalysisValidationTests(unittest.TestCase):
    def test_valid_content_analysis_computes_duration(self):
        out = ew.validate_analysis(
            "content",
            _sample_content_payload(),
            durations=_sample_durations(),
            take_ids={"take_a", "take_b"},
        )
        self.assertEqual(out["phase"], "content")
        self.assertEqual(out["alternatives"][0]["duration_ms"], 8000)
        self.assertEqual(out["alternatives"][1]["duration_ms"], 12000)

    def test_content_enforces_full_take_coverage(self):
        # Missing take_b
        bad = _sample_content_payload()
        bad["take_coverage"] = [bad["take_coverage"][0]]
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", bad, durations=_sample_durations(), take_ids={"take_a", "take_b"})

        # Duplicate take_a
        bad = _sample_content_payload()
        bad["take_coverage"] = [bad["take_coverage"][0], bad["take_coverage"][0]]
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", bad, durations=_sample_durations(), take_ids={"take_a", "take_b"})

        # Extra unknown take
        bad = _sample_content_payload()
        bad["take_coverage"].append({"asset_id": "take_z", "status": "excluded", "reason": "extra"})
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", bad, durations=_sample_durations(), take_ids={"take_a", "take_b"})

    def test_content_rejects_bad_intervals_and_ranks(self):
        bad = _sample_content_payload()
        bad["alternatives"][0]["clips"][0]["end_ms"] = 1050
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", bad, durations=_sample_durations())

        bad = _sample_content_payload()
        bad["alternatives"][0]["clips"][0]["end_ms"] = 10001
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", bad, durations=_sample_durations())

        bad = _sample_content_payload()
        bad["alternatives"][1]["rank"] = 3
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", bad, durations=_sample_durations())

        bad = _sample_content_payload()
        bad["alternatives"][0]["identical_to"] = "nar-diretta"
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", bad, durations=_sample_durations())

    def test_audio_valid_ordered_subset(self):
        content_sel = {"selection_id": "sel_c1", "phase": "content"}
        parent_clips = [
            {"asset_id": "take_a", "start_ms": 1000, "end_ms": 5000, "reason": "Tesi"},
            {"asset_id": "take_b", "start_ms": 500, "end_ms": 4500, "reason": "Esempio"},
        ]
        out = ew.validate_analysis(
            "audio",
            _sample_audio_payload(),
            durations=_sample_durations(),
            parent_selection=content_sel,
            parent_clips=parent_clips,
        )
        self.assertEqual(out["alternatives"][0]["duration_ms"], 7500)

    def test_audio_rejects_out_of_range_reordered_missing_lock_and_forbidden_cmds(self):
        content_sel = {"selection_id": "sel_c1", "phase": "content"}
        parent_clips = [
            {"asset_id": "take_a", "start_ms": 1000, "end_ms": 5000, "reason": "Tesi"},
            {"asset_id": "take_b", "start_ms": 500, "end_ms": 4500, "reason": "Esempio"},
        ]

        # Out-of-range clip (starts at 800 < 1000)
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis(
                "audio",
                _sample_audio_payload(
                    clips=[{"asset_id": "take_a", "start_ms": 800, "end_ms": 2000, "reason": "Fuori"}]
                ),
                durations=_sample_durations(),
                parent_selection=content_sel,
                parent_clips=parent_clips,
            )

        # Reordered clips (take_b before take_a)
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis(
                "audio",
                _sample_audio_payload(
                    clips=[
                        {"asset_id": "take_b", "start_ms": 600, "end_ms": 2000, "reason": "Prima B"},
                        {"asset_id": "take_a", "start_ms": 1200, "end_ms": 3000, "reason": "Poi A"},
                    ]
                ),
                durations=_sample_durations(),
                parent_selection=content_sel,
                parent_clips=parent_clips,
            )

        # Overlapping clips inside same parent
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis(
                "audio",
                _sample_audio_payload(
                    clips=[
                        {"asset_id": "take_a", "start_ms": 1000, "end_ms": 3000, "reason": "Uno"},
                        {"asset_id": "take_a", "start_ms": 2500, "end_ms": 4500, "reason": "Due"},
                    ]
                ),
                durations=_sample_durations(),
                parent_selection=content_sel,
                parent_clips=parent_clips,
            )

        # Missing content lock
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis(
                "audio",
                _sample_audio_payload(),
                durations=_sample_durations(),
                parent_selection=None,
                parent_clips=parent_clips,
            )

        # Reject timeline.approve
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis(
                "audio",
                _sample_audio_payload(commands=[{"type": "timeline.approve", "payload": {}}]),
                durations=_sample_durations(),
                parent_selection=content_sel,
                parent_clips=parent_clips,
            )

        # Reject video/caption commands in audio phase
        for forbidden in ("scene.template.add", "caption.set", "style.profile.apply"):
            with self.assertRaises(ew.WorkflowValidationError):
                ew.validate_analysis(
                    "audio",
                    _sample_audio_payload(commands=[{"type": forbidden, "payload": {}}]),
                    durations=_sample_durations(),
                    parent_selection=content_sel,
                    parent_clips=parent_clips,
                )

    def test_video_valid_and_rejects_locked_mutations(self):
        audio_sel = {"selection_id": "sel_a1", "phase": "audio"}
        out = ew.validate_analysis(
            "video",
            _sample_video_payload(),
            durations=_sample_durations(),
            parent_selection=audio_sel,
        )
        self.assertEqual(out["alternatives"][0]["direction_label"], "Clean Tech")

        # Missing audio lock
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis(
                "video",
                _sample_video_payload(),
                durations=_sample_durations(),
                parent_selection={"selection_id": "sel_c1", "phase": "content"},
            )

        # Reject clip.*, audio.*, timeline.approve
        for forbidden in ("clip.add", "clip.split", "audio.master", "audio.add", "timeline.approve"):
            with self.assertRaises(ew.WorkflowValidationError):
                ew.validate_analysis(
                    "video",
                    _sample_video_payload(commands=[{"type": forbidden, "payload": {}}]),
                    durations=_sample_durations(),
                    parent_selection=audio_sel,
                )


class SelectionAndInvalidationTests(unittest.TestCase):
    def test_selection_validation(self):
        ana = ew.validate_analysis("content", _sample_content_payload(), durations=_sample_durations())
        ana["analysis_id"] = "ana_c1"
        ana["brief_fingerprint"] = "b" * 64
        ana["takes_fingerprint"] = "t" * 64

        sel_h = ew.validate_selection("content", ana, "nar-diretta", "Più incisiva per Reels.", "human")
        self.assertEqual(sel_h["decision_mode"], "human")
        self.assertEqual(sel_h["duration_ms"], 8000)

        sel_d = ew.validate_selection("content", ana, "nar-estesa", "Delega approvata.", "delegated")
        self.assertEqual(sel_d["decision_mode"], "delegated")

        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_selection("content", ana, "inesistente", "Motivazione", "human")
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_selection("content", ana, "nar-diretta", "Motivazione", "auto")

    def test_selective_invalidation_matrix(self):
        brief = ew.validate_brief(_sample_brief())
        bfp = ew.brief_fingerprint(brief)
        tfp = ew.takes_fingerprint(_sample_takes())

        # Empty workflow -> blocked
        st0 = ew.compute_workflow_state(
            session="s1",
            variant="draft-1",
            workflow_version=0,
            brief=None,
            brief_fp=None,
            takes_fp=tfp,
            analyses=[],
            selections=[],
            tape_revision=1,
            tape_digest="d1",
            preview_ready=False,
        )
        self.assertEqual(st0["active_phase"], "content")
        self.assertEqual(st0["phases"]["content"]["status"], "blocked")
        self.assertFalse(st0["timeline_changed"])

        c_sel_1 = {
            "selection_id": "sel_c1",
            "phase": "content",
            "version": 2,
            "alternative_id": "nar-diretta",
            "decision_mode": "human",
            "brief_fingerprint": bfp,
            "takes_fingerprint": tfp,
            "parent_selection_id": None,
        }
        a_sel_1 = {
            "selection_id": "sel_a1",
            "phase": "audio",
            "version": 4,
            "alternative_id": "aud-naturale",
            "decision_mode": "human",
            "brief_fingerprint": bfp,
            "takes_fingerprint": tfp,
            "parent_selection_id": "sel_c1",
        }
        v_sel_1 = {
            "selection_id": "sel_v1",
            "phase": "video",
            "version": 6,
            "alternative_id": "vid-clean",
            "decision_mode": "human",
            "brief_fingerprint": bfp,
            "takes_fingerprint": tfp,
            "parent_selection_id": "sel_a1",
        }

        # All selected, preview not ready -> review status "review"
        st_rev = ew.compute_workflow_state(
            session="s1",
            variant="draft-1",
            workflow_version=6,
            brief=brief,
            brief_fp=bfp,
            takes_fp=tfp,
            analyses=[],
            selections=[v_sel_1, a_sel_1, c_sel_1],
            tape_revision=3,
            tape_digest="d3",
            preview_ready=False,
            approved=False,
        )
        self.assertEqual(st_rev["active_phase"], "review")
        self.assertEqual(st_rev["phases"]["review"]["status"], "review")

        # Preview ready -> "ready"; approved -> "selected"
        st_rdy = ew.compute_workflow_state(
            session="s1",
            variant="draft-1",
            workflow_version=6,
            brief=brief,
            brief_fp=bfp,
            takes_fp=tfp,
            analyses=[],
            selections=[v_sel_1, a_sel_1, c_sel_1],
            tape_revision=3,
            tape_digest="d3",
            preview_ready=True,
            approved=False,
        )
        self.assertEqual(st_rdy["phases"]["review"]["status"], "ready")

        st_app = ew.compute_workflow_state(
            session="s1",
            variant="draft-1",
            workflow_version=6,
            brief=brief,
            brief_fp=bfp,
            takes_fp=tfp,
            analyses=[],
            selections=[v_sel_1, a_sel_1, c_sel_1],
            tape_revision=3,
            tape_digest="d3",
            preview_ready=True,
            approved=True,
            export_ready=True,
        )
        self.assertEqual(st_app["phases"]["review"]["status"], "selected")

        # 1. Brief change invalidates ALL phases
        new_bfp = ew.brief_fingerprint(_sample_brief(thesis="Tesi aggiornata"))
        st_brief_chg = ew.compute_workflow_state(
            session="s1",
            variant="draft-1",
            workflow_version=7,
            brief=_sample_brief(thesis="Tesi aggiornata"),
            brief_fp=new_bfp,
            takes_fp=tfp,
            analyses=[],
            selections=[v_sel_1, a_sel_1, c_sel_1],
            tape_revision=3,
            tape_digest="d3",
            preview_ready=True,
        )
        for p in ew.ALL_PHASES:
            self.assertEqual(st_brief_chg["phases"][p]["status"], "stale")
        self.assertEqual(st_brief_chg["active_phase"], "content")
        self.assertEqual(len(st_brief_chg["archived_selections"]), 3)

        # 2. Content change invalidates audio, video, review; content stays selected
        c_sel_2 = dict(c_sel_1, selection_id="sel_c2", version=7, alternative_id="nar-estesa")
        st_c_chg = ew.compute_workflow_state(
            session="s1",
            variant="draft-1",
            workflow_version=7,
            brief=brief,
            brief_fp=bfp,
            takes_fp=tfp,
            analyses=[],
            selections=[c_sel_2, v_sel_1, a_sel_1, c_sel_1],
            tape_revision=3,
            tape_digest="d3",
            preview_ready=True,
        )
        self.assertEqual(st_c_chg["phases"]["content"]["status"], "selected")
        self.assertEqual(st_c_chg["phases"]["audio"]["status"], "stale")
        self.assertEqual(st_c_chg["phases"]["video"]["status"], "stale")
        self.assertEqual(st_c_chg["phases"]["review"]["status"], "stale")
        self.assertEqual(st_c_chg["active_phase"], "audio")

        # 3. Audio change preserves content, invalidates video & review
        a_sel_2 = dict(a_sel_1, selection_id="sel_a2", version=7, alternative_id="aud-tight")
        st_a_chg = ew.compute_workflow_state(
            session="s1",
            variant="draft-1",
            workflow_version=7,
            brief=brief,
            brief_fp=bfp,
            takes_fp=tfp,
            analyses=[],
            selections=[a_sel_2, v_sel_1, a_sel_1, c_sel_1],
            tape_revision=3,
            tape_digest="d3",
            preview_ready=True,
        )
        self.assertEqual(st_a_chg["phases"]["content"]["status"], "selected")
        self.assertEqual(st_a_chg["phases"]["audio"]["status"], "selected")
        self.assertEqual(st_a_chg["phases"]["video"]["status"], "stale")
        self.assertEqual(st_a_chg["phases"]["review"]["status"], "stale")
        self.assertEqual(st_a_chg["active_phase"], "video")

        # 4. Video change preserves content & audio
        v_sel_2 = dict(v_sel_1, selection_id="sel_v2", version=7, alternative_id="vid-bold")
        st_v_chg = ew.compute_workflow_state(
            session="s1",
            variant="draft-1",
            workflow_version=7,
            brief=brief,
            brief_fp=bfp,
            takes_fp=tfp,
            analyses=[],
            selections=[v_sel_2, v_sel_1, a_sel_1, c_sel_1],
            tape_revision=3,
            tape_digest="d3",
            preview_ready=True,
        )
        self.assertEqual(st_v_chg["phases"]["content"]["status"], "selected")
        self.assertEqual(st_v_chg["phases"]["audio"]["status"], "selected")
        self.assertEqual(st_v_chg["phases"]["video"]["status"], "selected")
        self.assertEqual(st_v_chg["phases"]["review"]["status"], "ready")
        self.assertEqual(st_v_chg["active_phase"], "review")


class StorePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.db = _make_memory_db()

    def tearDown(self):
        self.db.close()

    def test_crud_and_optimistic_concurrency(self):
        brief = ew.validate_brief(_sample_brief())
        bfp = ew.brief_fingerprint(brief)
        tfp = ew.takes_fingerprint(_sample_takes())

        raw0 = store.load_raw(self.db, "s1", "draft-1")
        self.assertEqual(raw0["workflow_version"], 0)
        self.assertIsNone(raw0["brief"])

        v1 = store.save_brief(self.db, "s1", "draft-1", expected_version=0, brief=brief, brief_fp=bfp, now=100)
        self.assertEqual(v1, 1)

        with self.assertRaises(store.ConflictError) as ctx:
            store.save_brief(self.db, "s1", "draft-1", expected_version=0, brief=brief, brief_fp=bfp, now=101)
        self.assertIsInstance(ctx.exception, LibraryError)

        ana_payload = ew.validate_analysis("content", _sample_content_payload(), durations=_sample_durations())
        ana_rec = store.save_analysis(
            self.db,
            "s1",
            "draft-1",
            expected_version=1,
            analysis_id="ana_c1",
            phase="content",
            payload=ana_payload,
            actor="mcp",
            brief_fp=bfp,
            takes_fp=tfp,
            now=102,
        )
        self.assertEqual(ana_rec["version"], 2)

        sel_payload = ew.validate_selection("content", ana_rec, "nar-diretta", "Scelta iniziale.", "human")
        sel_rec = store.save_selection(
            self.db,
            "s1",
            "draft-1",
            expected_version=2,
            selection_id="sel_c1",
            phase="content",
            payload=sel_payload,
            actor="studio",
            analysis_id="ana_c1",
            brief_fp=bfp,
            takes_fp=tfp,
            now=103,
        )
        self.assertEqual(sel_rec["version"], 3)

        loaded = store.load_raw(self.db, "s1", "draft-1")
        self.assertEqual(loaded["workflow_version"], 3)
        self.assertEqual(loaded["brief_fp"], bfp)
        self.assertEqual(len(loaded["analyses"]), 1)
        self.assertEqual(len(loaded["selections"]), 1)
        self.assertEqual(store.get_analysis(self.db, "s1", "draft-1", "ana_c1")["analysis_id"], "ana_c1")
        self.assertEqual(store.get_selection(self.db, "s1", "draft-1", "sel_c1")["selection_id"], "sel_c1")
        self.assertIsNone(store.get_analysis(self.db, "s1", "draft-1", "missing"))

    def test_cascade_delete_on_variant_removal(self):
        brief = ew.validate_brief(_sample_brief())
        bfp = ew.brief_fingerprint(brief)
        tfp = ew.takes_fingerprint(_sample_takes())
        store.save_brief(self.db, "s1", "draft-1", expected_version=0, brief=brief, brief_fp=bfp, now=1)
        ana = ew.validate_analysis("content", _sample_content_payload(), durations=_sample_durations())
        store.save_analysis(
            self.db,
            "s1",
            "draft-1",
            expected_version=1,
            analysis_id="ana_del",
            phase="content",
            payload=ana,
            actor="mcp",
            brief_fp=bfp,
            takes_fp=tfp,
            now=2,
        )
        self.db.execute("DELETE FROM assemblies WHERE session_id='s1' AND variant='draft-1'")
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM editorial_workflow_v2").fetchone()[0],
            0,
        )
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM editorial_analyses_v2").fetchone()[0],
            0,
        )
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM editorial_selections_v2").fetchone()[0],
            0,
        )

    def test_read_legacy_v1_is_non_destructive(self):
        # Table absent
        self.assertEqual(
            store.read_legacy_v1(self.db, "s1", "draft-1"),
            {"present": False, "version": 0, "steps": [], "resume": ""},
        )
        # Table exists with entries
        self.db.execute(
            """CREATE TABLE editorial_v1 (
                session TEXT, variant TEXT, version INTEGER, entry TEXT NOT NULL,
                PRIMARY KEY(session, variant, version),
                FOREIGN KEY(session, variant) REFERENCES assemblies(session_id, variant) ON DELETE CASCADE
            )"""
        )
        self.db.execute(
            "INSERT INTO editorial_v1 VALUES ('s1', 'draft-1', 1, ?)",
            (json.dumps({"version": 1, "step": "brief", "note": "vecchia nota"}),),
        )
        self.db.execute(
            "INSERT INTO editorial_v1 VALUES ('s1', 'draft-1', 2, ?)",
            (json.dumps({"version": 2, "step": "paper", "note": "bozza carta"}),),
        )
        summary = store.read_legacy_v1(self.db, "s1", "draft-1")
        self.assertEqual(
            summary,
            {"present": True, "version": 2, "steps": ["paper", "brief"], "resume": "paper"},
        )
        # Verify editorial_v1 untouched and no v2 rows created
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM editorial_v1").fetchone()[0],
            2,
        )
        loaded = store.load_raw(self.db, "s1", "draft-1")
        self.assertEqual(loaded["workflow_version"], 0)
        self.assertEqual(loaded["selections"], [])


class UnifiedMontaggioTests(unittest.TestCase):
    def test_supports_four_alternatives_with_cut_items_and_rejects_five(self):
        durations = {"t1": 100_000}
        base_alt = lambda aid, rank, ref=False: {
            "alternative_id": aid,
            "rank": rank,
            "title": aid,
            "rationale": "r",
            "tradeoffs": "t",
            "is_reference": ref,
            "clips": [{"asset_id": "t1", "start_ms": 0, "end_ms": 50_000, "reason": "clip"}],
        }
        payload = {
            "summary": "Originale + 3 alternative",
            "take_coverage": [{"asset_id": "t1", "status": "included", "reason": "ok"}],
            "alternatives": [
                base_alt("originale", 1, True),
                {
                    **base_alt("naturale", 2),
                    "editorial_removed_ms": 0,
                    "acoustic_removed_ms": 6000,
                    "joins_count": 2,
                    "protected_words_ok": True,
                    "cut_items": [
                        {
                            "cut_id": "c1",
                            "kind": "acoustic",
                            "asset_id": "t1",
                            "start_ms": 5000,
                            "end_ms": 6200,
                            "reason": "Pausa lunga",
                            "text": "",
                            "restorable": True,
                        }
                    ],
                    "uncertain_edges": [
                        {"output_ms": 5000, "status": "tight", "reason": "Margine stretto"}
                    ],
                },
                {
                    **base_alt("editoriale", 3),
                    "editorial_removed_ms": 20000,
                    "acoustic_removed_ms": 4000,
                },
                base_alt("social", 4),
            ],
        }
        out = ew.validate_analysis("content", payload, durations=durations, take_ids={"t1"})
        self.assertEqual(len(out["alternatives"]), 4)
        self.assertTrue(out["alternatives"][0]["is_reference"])
        self.assertEqual(out["alternatives"][1]["cut_items"][0]["kind"], "acoustic")

        # 5 alternatives must fail
        payload["alternatives"].append(base_alt("extra", 5))
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", payload, durations=durations, take_ids={"t1"})

        # Bad cut kind must fail
        payload["alternatives"].pop()
        payload["alternatives"][1]["cut_items"][0]["kind"] = "unknown"
        with self.assertRaises(ew.WorkflowValidationError):
            ew.validate_analysis("content", payload, durations=durations, take_ids={"t1"})


if __name__ == "__main__":
    unittest.main()
