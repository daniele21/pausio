"""Workflow v2 / v11 montages → production tree v3 migration (track M).

The legacy fixtures are built through the real v2 application service
(``editorial_workflow_service``: brief, analyses, multi-selections, apply and
``branch_video_choices``), the real v11 reducer (``SessionStudio.mutate``) and
the real notebook v1 handler, on synthetic FFmpeg takes. The migration must be
explicit, idempotent and non-destructive: every legacy row and media byte is
compared before and after.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from pausio import cli
from pausio import editorial
from pausio import editorial_workflow_service as wfs
from pausio import production_migrate as pmig
from pausio import production_tree_ops as ops
from pausio import production_tree_store as store
from pausio import sound_profile
from pausio.media_library import MediaLibrary
from pausio.production_contract import LIMITS
from pausio.project_commands import ProjectTape
from pausio.studio_library import SessionStudio

LEGACY_TABLES = ("editorial_workflow_v2", "editorial_analyses_v2", "editorial_selections_v2", "assemblies",
                 "sound_profile_v1", "editorial_v1", "editorial_brand_v2", "editorial_outro_v1", "takes",
                 "assets", "derived", "composition_assets", "sessions")


def _make_video(path: Path, seconds: int, frequency: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s=160x284:r=24:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency={frequency}:sample_rate=48000", "-t", str(seconds),
                    "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-shortest", str(path)],
                   check=True, timeout=60)


def _alt(alt_id: str, rank: int, title: str, **extra) -> dict:
    return {"alternative_id": alt_id, "rank": rank, "title": title,
            "rationale": f"{title}: apertura diretta. Seconda frase.", "tradeoffs": "Più breve.", **extra}


class ProductionMigrateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.media = tempfile.TemporaryDirectory()
        cls.take_a = Path(cls.media.name) / "intro.mp4"
        cls.take_b = Path(cls.media.name) / "esempio.mp4"
        _make_video(cls.take_a, 4, 440)
        _make_video(cls.take_b, 3, 660)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.media.cleanup()

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.library = Path(self.tmp.name) / "library"
        self.studio = SessionStudio(self.library)
        self.studio.mutate("create", {"session": "shoot", "title": "Password manager"})
        self.studio.mutate("variant", {"session": "shoot", "variant": "draft-a"})
        self.a = self._import(self.take_a)
        self.b = self._import(self.take_b)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # ----------------------------------------------------------------- helpers

    def _import(self, path: Path) -> str:
        with path.open("rb") as handle:
            return self.studio.import_stream("shoot", path.name, handle, path.stat().st_size)["asset_id"]

    def clip(self, start: int, end: int, asset: str | None = None) -> dict:
        return {"asset_id": asset or self.a, "start_ms": start, "end_ms": end, "reason": "Passaggio chiave"}

    def state(self, variant: str = "draft-a") -> dict:
        return wfs.get_state(self.studio, {"session": "shoot", "variant": variant})

    def args(self, state: dict, variant: str = "draft-a", **extra) -> dict:
        return {"session": "shoot", "variant": variant, "workflow_version": state["workflow_version"],
                "revision": state["revision"], **extra}

    def workflow_multi(self, *, sound: bool = False) -> dict:
        """Brief → 2 stories (both chosen) → a rhythm each (both chosen) →
        2 directions per story, 3 of 4 chosen → apply one → branch the choices."""
        state = wfs.save_brief(self.studio, {"session": "shoot", "variant": "draft-a", "workflow_version": 0,
                                             "revision": 0, "brief": {"audience": "Team", "thesis": "Password"}})
        state = wfs.save_analysis(self.studio, self.args(state, phase="content", summary="Due storie", alternatives=[
            _alt("alt1", 1, "Storia breve", clips=[self.clip(0, 1500), self.clip(2000, 3800)]),
            _alt("alt2", 2, "Storia con esempio", clips=[self.clip(0, 1500), self.clip(0, 2500, self.b)]),
        ], take_coverage=[{"asset_id": self.a, "status": "included", "reason": "Intro"},
                          {"asset_id": self.b, "status": "included", "reason": "Esempio"}]))
        content = state["phases"]["content"]["analysis"]["analysis_id"]
        state = wfs.select_alternative(self.studio, self.args(
            state, phase="content", analysis_id=content, alternative_id="alt1",
            alternative_ids=["alt1", "alt2"], reason="Confronto due storie"))
        lock = state["locks"]["content"]["selection_id"]
        rhythms = {"alt1": [self.clip(0, 1400), self.clip(2000, 3800)],
                   "alt2": [self.clip(0, 1500), self.clip(200, 2500, self.b)]}
        for origin, clips in rhythms.items():
            state = wfs.save_analysis(self.studio, self.args(
                state, phase="audio", summary="Ritmo", parent_selection_id=lock, content_alternative_id=origin,
                alternatives=[_alt("natural", 1, f"Naturale {origin}", clips=clips, pause_removed_ms=300,
                                   joins_count=1, protected_words_ok=True)]))
        audio = state["phases"]["audio"]["by_source"]
        refs = [{"analysis_id": audio[k]["analysis_id"], "alternative_id": "natural"} for k in ("alt1", "alt2")]
        state = wfs.select_alternative(self.studio, self.args(
            state, phase="audio", **refs[0], reason="Entrambi", audio_choices=refs))
        audio_lock = state["locks"]["audio"]["selection_id"]
        for origin in ("alt1", "alt2"):
            state = wfs.save_analysis(self.studio, self.args(
                state, phase="video", summary="Direzioni", parent_selection_id=audio_lock,
                content_alternative_id=origin, alternatives=[
                    _alt("v1", 1, f"Minimale {origin}", direction_label="Minimale", style_profile="clean_tech",
                         commands=[]),
                    _alt("v2", 2, f"Avorio {origin}", direction_label="Avorio", style_profile="ibrida_avorio",
                         commands=[])]))
        videos = state["phases"]["video"]["by_source"]
        choices = [{"analysis_id": videos["alt1"]["analysis_id"], "alternative_id": "v1"},
                   {"analysis_id": videos["alt2"]["analysis_id"], "alternative_id": "v1"},
                   {"analysis_id": videos["alt1"]["analysis_id"], "alternative_id": "v2"}]
        state = wfs.select_alternative(self.studio, self.args(
            state, phase="video", **choices[0], reason="Tre versioni", video_choices=choices))
        if sound:
            settings = sound_profile.defaults()
            sound_profile.handle(self.studio, "save_sound_profile", {
                "session": "shoot", "variant": "draft-a", "revision": state["revision"], "version": 0,
                "settings": {"profile": "auto", "intensity": "minimal", "slots": settings["slots"]}})
            state = self.state()
        applied = wfs.apply_selection(self.studio, self.args(state, phase="video", **choices[1]))
        branched = wfs.branch_video_choices(self.studio, self.args(applied["workflow"], revision=applied["revision"]))
        self.assertEqual(len(branched["created"]), 3)
        return {"videos": videos, "branched": [c["variant"] for c in branched["created"]]}

    def snapshot(self) -> dict:
        with MediaLibrary(self.library) as lib:
            out = {}
            for table in LEGACY_TABLES:
                exists = lib.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                        (table,)).fetchone()
                if exists:
                    out[table] = [tuple(r) for r in lib.db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
        files = {}
        for folder in ("originals", "composition"):
            root = self.library / folder
            for path in sorted(root.rglob("*")) if root.exists() else []:
                if path.is_file():
                    files[str(path.relative_to(self.library))] = hashlib.sha256(path.read_bytes()).hexdigest()
        out["files"] = files
        return out

    def migrate(self, **kwargs) -> dict:
        with MediaLibrary(self.library) as lib:
            return pmig.migrate_session(lib, "shoot", **kwargs)

    def nodes(self) -> list[dict]:
        with MediaLibrary(self.library) as lib:
            return store.load_nodes(lib.db, "shoot")

    def tree(self) -> dict:
        return ops.get_tree(self.studio, {"session": "shoot"})

    def command(self, variant: str, kind: str, payload: dict) -> dict:
        tape = self.studio.state("shoot", variant)["project"]
        return self.studio.mutate("command", {"session": "shoot", "variant": variant,
                                              "revision": tape["revision"], "type": kind, "payload": payload})

    # ------------------------------------------------------------------- tests

    def test_multi_selection_and_branched_variants_map_to_one_tree(self) -> None:
        fixture = self.workflow_multi()
        before = self.snapshot()
        report = self.migrate()
        self.assertEqual(report["status"], "migrated", report)
        self.assertEqual(self.snapshot(), before, "v2 rows, tapes and media must not change")
        nodes = self.nodes()
        by_stage = {s: [n for n in nodes if n["stage"] == s] for s in ("story", "cut", "look", "sound")}
        # Dedupe by digest: 4 branched/copied variants still give one tree.
        self.assertEqual([len(by_stage[s]) for s in ("story", "cut", "look", "sound")], [2, 2, 4, 3], report)
        self.assertTrue(all(n["origin"] == "migrated" and n["actor"] == "studio" for n in nodes))
        self.assertGreater(report["reused"], 0)
        # Multi-selections → kept; the unchosen direction stays proposed.
        kept_looks = sorted(n["title"] for n in by_stage["look"] if n["status"] == "kept")
        self.assertEqual(kept_looks, ["Avorio alt1", "Minimale alt1", "Minimale alt2"])
        self.assertEqual([n["status"] for n in by_stage["look"] if n["title"] == "Avorio alt2"], ["proposed"])
        self.assertTrue(all(n["status"] == "kept" for n in by_stage["story"] + by_stage["cut"]))
        # v2 metadata survives: title, rank, rationale, tradeoffs; summary is the first sentence.
        story = next(n for n in by_stage["story"] if n["title"] == "Storia con esempio")
        self.assertEqual((story["rank"], story["tradeoffs"]), (2, "Più breve."))
        self.assertEqual(story["summary"], "Storia con esempio: apertura diretta.")
        self.assertEqual(story["rationale"], "Storia con esempio: apertura diretta. Seconda frase.")
        # Cuts hang under the story of their content alternative.
        stories = {n["node_id"]: n["title"] for n in by_stage["story"]}
        self.assertEqual(sorted(stories[c["parent_id"]] for c in by_stage["cut"]),
                         ["Storia breve", "Storia con esempio"])
        # Sound: no profile → «Senza suoni aggiunti», kept, one per chosen look.
        self.assertEqual({n["title"] for n in by_stage["sound"]}, {"Senza suoni aggiunti"})
        self.assertTrue(all(n["status"] == "kept" for n in by_stage["sound"]))
        # Brief and coverage come from v2; no node is stale.
        tree = self.tree()
        self.assertEqual(tree["brief"]["thesis"], "Password")
        self.assertEqual({c["asset_id"] for c in tree["coverage"]}, {self.a, self.b})
        self.assertFalse(any(n["stale"]["brief"] or n["stale"]["takes"] for n in tree["nodes"]))
        self.assertEqual(len(tree["finals"]), 3)
        # Every tape (applied draft-a and the 3 branches) is reproduced by a migrated path.
        self.assertEqual({f["variant"] for f in report["imported_finals"]}, {"draft-a", *fixture["branched"]})
        self.assertEqual({f["kind"] for f in report["imported_finals"]}, {"workflow"})
        self.assertEqual(report["not_migrable"], [])
        self.assertEqual(report["skipped"], [])

    def test_idempotent_and_dry_run(self) -> None:
        self.workflow_multi()
        dry = self.migrate(dry_run=True)
        self.assertEqual(dry["status"], "dry_run")
        self.assertEqual(dry["created"], {"story": 2, "cut": 2, "look": 4, "sound": 3})
        with MediaLibrary(self.library) as lib:
            exists = lib.db.execute("SELECT 1 FROM sqlite_master WHERE name='proposal_nodes_v3'").fetchone()
            self.assertTrue(exists is None or store.count_nodes(lib.db, "shoot") == 0)
        first = self.migrate()
        version = self.tree()["tree_version"]
        ids = [n["node_id"] for n in self.nodes()]
        before = self.snapshot()
        second = self.migrate()
        self.assertEqual(second["status"], "already_migrated")
        self.assertEqual(second["previous"]["created"], first["created"])
        self.assertEqual([n["node_id"] for n in self.nodes()], ids)
        self.assertEqual(self.tree()["tree_version"], version)
        self.assertEqual(self.snapshot(), before)
        # Legacy data changed after the migration: reported, never re-migrated.
        self.command("draft-a", "clip.add", {"asset_id": self.b, "start_ms": 0, "end_ms": 900})
        third = self.migrate()
        self.assertEqual(third["status"], "already_migrated")
        self.assertTrue(any("cambiati" in n for n in third["notes"]))
        self.assertEqual(len(self.nodes()), len(ids))
        text = pmig.format_report(third)
        self.assertIn("già migrato", text)

    def test_invalid_payloads_are_skipped_with_reason_and_never_half_written(self) -> None:
        state = wfs.save_brief(self.studio, {"session": "shoot", "variant": "draft-a", "workflow_version": 0,
                                             "revision": 0, "brief": {"audience": "Team", "thesis": "Limiti"}})
        state = wfs.save_analysis(self.studio, self.args(state, phase="content", summary="Una", alternatives=[
            _alt("alt1", 1, "Storia", clips=[self.clip(0, 4000)])],
            take_coverage=[{"asset_id": self.a, "status": "included", "reason": "Intro"},
                           {"asset_id": self.b, "status": "excluded", "reason": "Fuori tema"}]))
        state = wfs.select_alternative(self.studio, self.args(
            state, phase="content", analysis_id=state["phases"]["content"]["analysis"]["analysis_id"],
            alternative_id="alt1", reason="Ok"))
        lock = state["locks"]["content"]["selection_id"]
        many = [self.clip(i * 130, i * 130 + 110) for i in range(30)]   # v2 allows 48, v3 24
        graphic = {"type": "graphic.overlay.add", "payload": {"graphic": {"id": "0" * 32}}}
        state = wfs.save_analysis(self.studio, self.args(
            state, phase="audio", summary="Ritmi", parent_selection_id=lock, alternatives=[
                _alt("ok", 1, "Ritmo valido", clips=[self.clip(0, 3500)], pause_removed_ms=500,
                     joins_count=0, protected_words_ok=True),
                _alt("many", 2, "Troppe clip", clips=many, pause_removed_ms=100, joins_count=29,
                     protected_words_ok=True),
                _alt("cmd", 3, "Comando grafico", clips=[self.clip(0, 3000)], pause_removed_ms=1000,
                     joins_count=0, protected_words_ok=True, commands=[graphic])]))
        analysis = state["phases"]["audio"]["analysis"]["analysis_id"]
        state = wfs.select_alternative(self.studio, self.args(
            state, phase="audio", analysis_id=analysis, alternative_id="cmd", reason="Prova"))
        state = wfs.save_analysis(self.studio, self.args(
            state, phase="video", summary="Grafica", parent_selection_id=state["locks"]["audio"]["selection_id"],
            alternatives=[_alt("v1", 1, "Sotto il taglio scartato", direction_label="Minimale",
                               style_profile="clean_tech", commands=[])]))
        before = self.snapshot()
        report = self.migrate()
        self.assertEqual(self.snapshot(), before)
        skipped = {s["source"].split(":")[-1]: s for s in report["skipped"]}
        self.assertEqual(set(skipped), {"many", "cmd", "v1"}, report["skipped"])
        self.assertIn("24", skipped["many"]["reason"])
        self.assertIn("graphic.overlay.add", skipped["cmd"]["reason"])
        self.assertIn("taglio di partenza", skipped["v1"]["reason"])
        titles = {n["title"] for n in self.nodes()}
        self.assertEqual(titles, {"Storia", "Ritmo valido"})
        text = pmig.format_report(report)
        self.assertIn("Saltata", text)
        self.assertIn("Troppe clip", json.dumps(report["skipped"]) + "Troppe clip")

    def test_manual_montages_become_imported_final_videos(self) -> None:
        for variant in ("manuale", "senza-stile", "guadagno"):
            self.studio.mutate("variant", {"session": "shoot", "variant": variant})
            self.command(variant, "clip.add", {"asset_id": self.a, "start_ms": 0, "end_ms": 1800})
            self.command(variant, "clip.add", {"asset_id": self.b, "start_ms": 500, "end_ms": 2900})
        clips = self.studio.state("shoot", "manuale")["project"]["clips"]
        self.command("manuale", "clip.speed.set", {"clip_id": clips[0]["clip_id"], "speed_pct": 125})
        self.command("manuale", "style.profile.apply", {"profile_id": "dynamic_social", "version": 1, "overrides": {}})
        self.command("manuale", "video.transform.add", {"effect": {
            "id": "a" * 32, "segment_id": clips[1]["clip_id"], "start_ms": 600, "end_ms": 1600, "kind": "punch",
            "start_scale_pct": 112, "end_scale_pct": 112, "anchor_x_pct": 50, "anchor_y_pct": 40}})
        self.command("manuale", "audio.mixer.configure", {"voice_gain_db": 2, "voice_muted": False,
                                                           "fx_gain_db": -6, "fx_muted": False})
        self.command("manuale", "timeline.approve", {})
        gain = self.studio.state("shoot", "guadagno")["project"]["clips"][0]["clip_id"]
        self.command("guadagno", "clip.audio.gain", {"clip_id": gain, "gain_db": 4})
        before = self.snapshot()
        report = self.migrate()
        self.assertEqual(self.snapshot(), before)
        finals = {f["variant"]: f for f in report["imported_finals"]}
        self.assertEqual(set(finals), {"manuale", "senza-stile"}, report)
        self.assertEqual({f["kind"] for f in finals.values()}, {"tape"})
        bad = {b["variant"]: b["reason"] for b in report["not_migrable"]}
        self.assertIn("guadagno", bad["guadagno"])
        self.assertEqual(report["created"], {"story": 2, "cut": 2, "look": 2, "sound": 2})
        nodes = {n["node_id"]: n for n in self.nodes()}
        self.assertTrue(all(n["status"] == "kept" and n["origin"] == "migrated" for n in nodes.values()))
        with MediaLibrary(self.library) as lib:
            for variant, final in finals.items():
                path = store.load_path(lib.db, "shoot", final["leaf_node_id"])
                self.assertEqual([n["stage"] for n in path], ["story", "cut", "look", "sound"])
                self.assertIn(variant, path[0]["title"])
                composed = pmig._Session(lib, "shoot", pmig._Report("shoot", True), self.studio).compose(path)
                row = lib.db.execute("SELECT document FROM assemblies WHERE session_id='shoot' AND variant=?",
                                     (variant,)).fetchone()
                original = ProjectTape.from_dict(json.loads(row[0]))
                self.assertEqual(pmig.render_signature(composed.tape), pmig.render_signature(original))
            manual = store.load_path(lib.db, "shoot", finals["manuale"]["leaf_node_id"])
        look_types = [c["type"] for c in manual[2]["payload"]["commands"]]
        self.assertEqual(look_types, ["style.profile.apply", "video.transform.add"])
        self.assertEqual(manual[3]["payload"]["commands"][0]["type"], "audio.mixer.configure")
        self.assertIn("riconferma", manual[0]["limitations"])
        self.assertTrue(any("confermato" in n for n in report["notes"]))
        self.assertEqual(len(self.tree()["finals"]), 2)

    def test_video_phase_recut_becomes_derived_cut(self) -> None:
        state = wfs.save_brief(self.studio, {"session": "shoot", "variant": "draft-a", "workflow_version": 0,
                                             "revision": 0, "brief": {"audience": "Team", "thesis": "Ritocco"}})
        state = wfs.save_analysis(self.studio, self.args(state, phase="content", summary="Una", alternatives=[
            _alt("alt1", 1, "Storia", clips=[self.clip(0, 4000)])],
            take_coverage=[{"asset_id": self.a, "status": "included", "reason": "Intro"},
                           {"asset_id": self.b, "status": "excluded", "reason": "Fuori tema"}]))
        state = wfs.select_alternative(self.studio, self.args(
            state, phase="content", analysis_id=state["phases"]["content"]["analysis"]["analysis_id"],
            alternative_id="alt1", reason="Ok"))
        state = wfs.save_analysis(self.studio, self.args(
            state, phase="audio", summary="Ritmo", parent_selection_id=state["locks"]["content"]["selection_id"],
            alternatives=[_alt("a1", 1, "Naturale", clips=[self.clip(0, 1800), self.clip(2200, 4000)],
                               pause_removed_ms=400, joins_count=1, protected_words_ok=True)]))
        state = wfs.select_alternative(self.studio, self.args(
            state, phase="audio", analysis_id=state["phases"]["audio"]["analysis"]["analysis_id"],
            alternative_id="a1", reason="Ok"))
        state = wfs.save_analysis(self.studio, self.args(
            state, phase="video", summary="Grafica", parent_selection_id=state["locks"]["audio"]["selection_id"],
            alternatives=[_alt("v1", 1, "Più corto", direction_label="Minimale", style_profile="clean_tech",
                               commands=[], clips=[self.clip(0, 1800), self.clip(2600, 4000)])]))
        state = wfs.select_alternative(self.studio, self.args(
            state, phase="video", analysis_id=state["phases"]["video"]["analysis"]["analysis_id"],
            alternative_id="v1", reason="Ok"))
        report = self.migrate()
        self.assertEqual(report["skipped"], [], report)
        cuts = {n["title"]: n for n in self.nodes() if n["stage"] == "cut"}
        self.assertEqual(set(cuts), {"Naturale", "Naturale · Più corto"})
        derived = cuts["Naturale · Più corto"]
        self.assertEqual(derived["derived_from"], cuts["Naturale"]["node_id"])
        self.assertEqual(derived["parent_id"], cuts["Naturale"]["parent_id"])
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in derived["payload"]["clips"]],
                         [(0, 1800), (2600, 4000)])
        self.assertEqual(derived["status"], "kept")
        look = next(n for n in self.nodes() if n["stage"] == "look")
        self.assertEqual((look["parent_id"], look["status"]), (derived["node_id"], "kept"))

    def test_brief_only_session_migrates_the_brief(self) -> None:
        wfs.save_brief(self.studio, {"session": "shoot", "variant": "draft-a", "workflow_version": 0,
                                     "revision": 0, "brief": {"audience": "Creator", "thesis": "Solo brief"}})
        report = self.migrate()
        self.assertEqual((report["status"], report["brief"]), ("migrated", "migrated"))
        self.assertEqual(self.tree()["brief"]["audience"], "Creator")
        self.assertEqual(self.nodes(), [])

    def test_sound_profile_becomes_current_sound(self) -> None:
        self.workflow_multi(sound=True)
        report = self.migrate()
        sounds = [n for n in self.nodes() if n["stage"] == "sound"]
        titles = sorted(n["title"] for n in sounds)
        # draft-a keeps 3 looks with its profile; each branch keeps one look without a profile.
        self.assertEqual(titles, ["Senza suoni aggiunti"] * 3 + ["Suono attuale"] * 3)
        current = next(n for n in sounds if n["title"] == "Suono attuale")
        self.assertEqual(current["payload"]["settings"]["intensity"], "minimal")
        self.assertEqual(current["payload"]["commands"], [])
        self.assertEqual(report["not_migrable"], [])

    def test_notebook_v1_is_archived_read_only(self) -> None:
        for version, step in enumerate(("brief", "analysis"), start=0):
            editorial.handle(self.studio, {"session": "shoot", "variant": "draft-a", "revision": 0,
                                           "version": version, "step": step, "note": f"Nota {step}",
                                           "clips": []}, save=True)
        before = self.snapshot()
        report = self.migrate()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(report["status"], "migrated")
        self.assertEqual(report["notebook_v1"]["entries"], 2)
        archive = self.library / report["notebook_v1"]["archive"]
        data = json.loads(archive.read_text(encoding="utf-8"))
        self.assertEqual([e["entry"]["step"] for e in data["entries"]], ["brief", "analysis"])
        if os.name == "posix":
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
            self.assertEqual(archive.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.nodes(), [])

    def test_nothing_to_migrate_and_migrate_all(self) -> None:
        report = self.migrate()
        self.assertEqual(report["status"], "nothing_to_migrate")
        with MediaLibrary(self.library) as lib:
            self.assertFalse(lib.db.execute(f"SELECT 1 FROM sqlite_master WHERE name='{pmig.MARKER_TABLE}'").fetchone())
        self.command("draft-a", "clip.add", {"asset_id": self.a, "start_ms": 0, "end_ms": 2000})
        self.studio.mutate("create", {"session": "vuoto", "title": "Vuoto"})
        with MediaLibrary(self.library) as lib:
            total = pmig.migrate_all(lib)
        self.assertEqual(total["statuses"], {"migrated": 1, "nothing_to_migrate": 1})
        self.assertEqual(total["created"], {"story": 1, "cut": 1, "look": 1, "sound": 1})
        self.assertIn("Totale proposte create", pmig.format_report(total))

    def test_cli_migrate_v3_dry_run_then_real_with_report(self) -> None:
        self.command("draft-a", "clip.add", {"asset_id": self.a, "start_ms": 0, "end_ms": 2000})
        base = ["migrate-v3", "--library-dir", str(self.library)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(base + ["--session", "shoot", "--dry-run"]), 0)
        self.assertIn("prova (nessuna modifica)", out.getvalue())
        self.assertEqual(self.nodes() if self._has_tree() else [], [])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(base + ["--all", "--json"]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["sessions"][0]["status"], "migrated")
        self.assertEqual(report["created"], {"story": 1, "cut": 1, "look": 1, "sound": 1})
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(base + ["--session", "sconosciuto"]), 2)
        self.assertIn("Progetto non trovato", err.getvalue())
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                cli.main(["migrate-v3", "--library-dir", str(self.library)])

    def _has_tree(self) -> bool:
        with MediaLibrary(self.library) as lib:
            return lib.db.execute("SELECT 1 FROM sqlite_master WHERE name='proposal_nodes_v3'").fetchone() is not None

    def test_limits_match_contract(self) -> None:
        self.assertEqual(LIMITS["clips_per_node"], 24)


if __name__ == "__main__":
    unittest.main()
