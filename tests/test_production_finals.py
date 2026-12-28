"""Final videos: projection, human approval bound to the composed digest, export by author or Director."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from pausio import production_finals as pf
from pausio import production_render as pr
from pausio import production_tree_service as service
from pausio.media import probe
from pausio.production_contract import ProductionError

try:
    from test_production_render import SESSION, V3Fixture, drain, schema_errors
except ImportError:  # python -m unittest tests.test_production_finals
    from tests.test_production_render import SESSION, V3Fixture, drain, schema_errors


class FinalsFixture(V3Fixture):
    def tree(self):
        s = self.store
        s.add("st-b", "story", None, {"clips": [self.clip(1, 0, 2500)]}, rank=2, title="Seconda")
        s.add("st-a", "story", None, {"clips": [self.clip(0, 0, 2000), self.clip(1, 300, 2700)]}, rank=1,
              title="Prima")
        s.add("st-c", "story", None, {"clips": [self.clip(0, 0, 1000)]}, rank=3, status="discarded")
        s.add("cu-a", "cut", "st-a", {"clips": [self.clip(0, 0, 1800), self.clip(1, 300, 2700)]}, title="Naturale")
        s.add("cu-b", "cut", "st-b", {"clips": [self.clip(1, 0, 2200)]}, title="Bilanciato")
        s.add("lk-a", "look", "cu-a", {"style_profile": "clean_tech", "commands": []}, title="Minimale")
        s.add("lk-a2", "look", "cu-a", {"style_profile": "ibrida_avorio", "commands": []}, rank=2,
              title="Didattico", status="discarded")
        s.add("lk-b", "look", "cu-b", {"style_profile": "clean_tech", "commands": []}, title="Minimale")
        s.add("so-a", "sound", "lk-a", {"settings": {"music": None, "intensity": "off"}, "commands": []},
              title="Sobrio")
        s.add("so-a-x", "sound", "lk-a", {"settings": {}, "commands": []}, rank=2, title="Scartato",
              status="discarded")
        s.add("so-a2", "sound", "lk-a2", {"settings": {}, "commands": []}, title="Sotto scartata")
        s.add("so-b", "sound", "lk-b", {"settings": {}, "commands": []}, title="Senza suoni")
        s.add("so-c", "sound", "lk-b", {"settings": {}, "commands": []}, rank=2, title="Proposto",
              status="proposed")

    def finals(self):
        with self.studio.library() as lib:
            return pf.list_finals(self.studio, lib, SESSION, dict(self.store.nodes))

    def approve(self, *leaves, digest=None):
        items = [{"leaf_node_id": leaf, "composed_digest": digest or self.compose(leaf).digest} for leaf in leaves]
        return pf.approve_finals(self.studio, {"session": SESSION, "items": items})


class ListFinalsTests(FinalsFixture):
    def test_only_fully_kept_paths_with_titles_and_cached_digests(self):
        self.tree()
        calls = []
        original = pf.compose

        def counting(*args, **kwargs):
            calls.append(args[-1][-1]["node_id"])
            return original(*args, **kwargs)
        with mock.patch.object(pf, "compose", counting):
            finals = self.finals()
            again = self.finals()
        self.assertEqual([f["leaf_node_id"] for f in finals], ["so-a", "so-b"])
        for final in finals:
            self.assertEqual(schema_errors("FinalVideo", final), [])
        self.assertEqual(finals[0]["title"], "A · Naturale · Minimale · Sobrio")
        self.assertEqual(finals[1]["title"], "B · Bilanciato · Minimale · Senza suoni")
        self.assertEqual(finals[0]["path"], ["st-a", "cu-a", "lk-a", "so-a"])
        self.assertEqual(finals[0]["composed_digest"], self.compose("so-a").digest)
        self.assertEqual(finals[0]["duration_ms"], 1800 + 2400)
        self.assertEqual(finals[0]["export"], {"status": "none", "started_by": None})
        self.assertIsNone(finals[0]["readiness"])
        self.assertIsNone(finals[0]["approved_digest"])
        self.assertEqual(sorted(calls), ["so-a", "so-b"])   # composed once, then served from the cache
        self.assertEqual(again, finals)

    def test_readiness_counts_appear_once_a_preview_is_measured(self):
        self.tree()
        pr.render(self.studio, {"session": SESSION, "node_ids": ["so-a"], "kind": "preview"})
        drain(self.studio)
        final = self.finals()[0]
        self.assertEqual(set(final["readiness"]), {"errors", "warnings"})


class ApprovalTests(FinalsFixture):
    def test_approval_is_bound_to_the_composed_digest(self):
        self.tree()
        digest = self.compose("so-a").digest
        with self.assertRaises(ProductionError) as ctx:
            pf.approve_finals(self.studio, {"session": SESSION,
                                            "items": [{"leaf_node_id": "so-a", "composed_digest": "f" * 64}]})
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertEqual(ctx.exception.latest, {"items": [{"leaf_node_id": "so-a", "composed_digest": digest}]})
        for bad, code in (({"items": []}, "invalid_argument"),
                          ({"items": [{"leaf_node_id": "so-a"}]}, "invalid_argument"),
                          ({"items": [{"leaf_node_id": "so-a", "composed_digest": digest}] * 2}, "invalid_argument"),
                          ({"items": [{"leaf_node_id": "so-c", "composed_digest": digest}]}, "stage_order"),
                          ({"items": [{"leaf_node_id": "lk-a", "composed_digest": digest}]}, "stage_order"),
                          ({"items": [{"leaf_node_id": "nope", "composed_digest": digest}]}, "not_found")):
            with self.subTest(bad), self.assertRaises(ProductionError) as ctx:
                pf.approve_finals(self.studio, {"session": SESSION, **bad})
            self.assertEqual(ctx.exception.code, code)
        result = self.approve("so-a", "so-b")
        finals = {f["leaf_node_id"]: f for f in result["finals"]}
        for final in finals.values():
            self.assertEqual(schema_errors("FinalVideo", final), [])
        self.assertEqual(finals["so-a"]["approved_digest"], digest)
        self.assertEqual(finals["so-b"]["title"], "B · Bilanciato · Minimale · Senza suoni")
        self.assertEqual(finals["so-a"]["title"], "A · Naturale · Minimale · Sobrio")
        self.assertIsInstance(finals["so-a"]["approved_at"], int)
        with self.studio.library() as lib:
            row = lib.db.execute("SELECT * FROM final_videos_v3 WHERE leaf_node_id='so-a'").fetchone()
            tape = self.studio._tape(lib, SESSION, row["assembly_variant"])
        self.assertTrue(row["assembly_variant"].startswith("v3-final-"))
        self.assertTrue(tape.view.approved)
        self.assertEqual(tape.commands[-1]["type"], "timeline.approve")
        self.assertEqual(len(tape.view.clips), 2)
        # Re-approving the unchanged video keeps its approval time.
        before = finals["so-a"]["approved_at"]
        again = self.approve("so-a")["finals"][0]
        self.assertEqual(again["approved_at"], before)
        listed = {f["leaf_node_id"]: f for f in self.finals()}
        self.assertEqual(listed["so-a"]["approved_digest"], listed["so-a"]["composed_digest"])

    def test_director_cannot_approve(self):
        self.tree()
        access = SimpleNamespace(session=SESSION, text=True)
        body = {"session": SESSION, "items": [{"leaf_node_id": "so-a",
                                               "composed_digest": self.compose("so-a").digest}]}
        for fn in (pf.approve_finals, service.approve_finals):
            with self.subTest(fn.__module__), self.assertRaises(ProductionError) as ctx:
                fn(self.studio, body, access)
            self.assertEqual(ctx.exception.code, "forbidden")
        self.assertIsNone(self.finals()[0]["approved_digest"])

    def test_approval_does_not_revoke_the_director_grant(self):
        self.tree()
        self.studio.mutate("variant", {"session": SESSION, "variant": "draft"})
        granted = self.studio.access.grant(self.studio, {
            "session": SESSION, "assets": list(self.takes), "text": True, "prepare": True,
            "variant": "draft", "edit": True, "director": "full"})
        self.assertTrue(granted["active"])
        self.approve("so-a", "so-b")
        self.assertTrue(self.studio.access.summary()["active"])
        self.assertTrue(self.studio.access.summary()["full_director"])


class ExportTests(FinalsFixture):
    def test_export_refused_when_unapproved_or_changed(self):
        self.tree()
        body = {"session": SESSION, "leaf_node_ids": ["so-a"]}
        with self.assertRaises(ProductionError) as ctx:
            pf.export_finals(self.studio, body)
        self.assertEqual(ctx.exception.code, "forbidden")
        with self.assertRaises(ProductionError) as ctx:
            pf.export_finals(self.studio, body, SimpleNamespace(session=SESSION))
        self.assertEqual(ctx.exception.code, "forbidden")
        for bad in ({"leaf_node_ids": []}, {"leaf_node_ids": ["so-a", "so-a"]}, {"leaf_node_ids": "so-a"},
                    {"leaf_node_ids": ["so-a"], "x": 1}):
            with self.subTest(bad), self.assertRaises(ProductionError) as ctx:
                pf.export_finals(self.studio, {"session": SESSION, **bad})
            self.assertEqual(ctx.exception.code, "invalid_argument")
        self.approve("so-a")
        # The path changed after approval (e.g. a take metadata change): digest differs.
        self.store.nodes["so-a"]["payload"]["commands"] = [
            {"type": "audio.mixer.configure", "payload": {"voice_gain_db": -2, "voice_muted": False,
                                                          "fx_gain_db": 0, "fx_muted": False}}]
        with self.assertRaises(ProductionError) as ctx:
            pf.export_finals(self.studio, body)
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertEqual(ctx.exception.latest["approved_digest"], self.finals()[0]["approved_digest"])
        self.assertEqual(self.finals()[0]["export"]["status"], "none")
        self.store.nodes["so-a"]["payload"]["commands"] = []
        # The hidden assembly edited through the legacy editor: export refused too.
        with self.studio.library() as lib:
            name = lib.db.execute("SELECT assembly_variant FROM final_videos_v3").fetchone()[0]
            revision = self.studio._tape(lib, SESSION, name).revision
        self.studio.mutate("command", {"session": SESSION, "variant": name, "revision": revision,
                                       "type": "history.undo", "payload": {}})
        with self.assertRaises(ProductionError) as ctx:
            pf.export_finals(self.studio, body)
        self.assertEqual(ctx.exception.code, "conflict")
        # Discarding a node of the path after approval stops the export as well.
        self.approve("so-a")
        self.store.nodes["lk-a"]["status"] = "discarded"
        with self.assertRaises(ProductionError) as ctx:
            pf.export_finals(self.studio, body)
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertEqual(rcount(self), 0)

    def test_director_exports_an_approved_final_1080x1920_with_audio(self):
        self.tree()
        self.approve("so-a")
        director = SimpleNamespace(session=SESSION, text=True)
        result = service.export_finals(self.studio, {"session": SESSION, "leaf_node_ids": ["so-a"]}, director)
        final = result["finals"][0]
        self.assertIn(final["export"]["status"], ("queued", "running"))
        self.assertEqual(final["export"]["started_by"], "director")
        raw = json.dumps(result)
        self.assertNotIn(str(self.root), raw)
        self.assertNotIn("library", raw)
        # The author asking again while it runs joins the same export.
        joined = pf.export_finals(self.studio, {"session": SESSION, "leaf_node_ids": ["so-a"]})["finals"][0]
        self.assertEqual(joined["export"]["started_by"], "director")
        drain(self.studio, timeout=240)
        listed = self.finals()[0]
        self.assertEqual(schema_errors("FinalVideo", listed), [])
        self.assertEqual(schema_errors("FinalVideo", final), [])
        self.assertEqual(listed["export"]["status"], "ready")
        self.assertEqual(listed["export"]["started_by"], "director")
        self.assertEqual(listed["export"]["url"], "/api/v3/media?session=shoot&leaf_node_id=so-a&kind=export")
        target, mime, name = pr.media_target(self.studio, {"session": SESSION, "leaf_node_id": "so-a",
                                                           "kind": "export"})
        self.assertEqual((mime, name), ("video/mp4", "pausio-final.mp4"))
        info = probe(target)
        self.assertEqual((info.width, info.height), (1080, 1920))
        self.assertTrue(info.has_audio)
        self.assertLessEqual(abs(info.duration_ms - listed["duration_ms"]), 200)
        # Export queue items are not RenderKind values: they stay out of the Queue projection.
        self.assertEqual(pr.get_queue(self.studio, {"session": SESSION})["recent"], [])
        # Already exported: a new request returns ready without rendering again.
        with mock.patch.object(type(self.studio), "render_artifact", side_effect=AssertionError("no render")):
            again = pf.export_finals(self.studio, {"session": SESSION, "leaf_node_ids": ["so-a"]})
        self.assertEqual(again["finals"][0]["export"]["status"], "ready")
        # After a restart the exported file is still reported and served.
        self.reopen()
        self.assertEqual(self.finals()[0]["export"]["status"], "ready")
        readiness = pr.get_readiness(self.studio, {"session": SESSION, "node_id": "so-a"})
        self.assertTrue(readiness["approved"])
        self.assertEqual(readiness["render"]["kind"], "export")

    def test_export_media_requires_an_unchanged_approval(self):
        self.tree()
        with self.assertRaises(ProductionError) as ctx:
            pr.media_target(self.studio, {"session": SESSION, "leaf_node_id": "so-a", "kind": "export"})
        self.assertEqual(ctx.exception.code, "not_found")
        self.approve("so-a")
        with self.assertRaises(ProductionError) as ctx:   # approved but not exported yet
            pr.media_target(self.studio, {"session": SESSION, "leaf_node_id": "so-a", "kind": "export"})
        self.assertEqual(ctx.exception.code, "not_found")


def rcount(case) -> int:
    with case.studio.library() as lib:
        return lib.db.execute("SELECT COUNT(*) FROM production_renders_v3 WHERE kind='export'").fetchone()[0]


if __name__ == "__main__":
    unittest.main()
