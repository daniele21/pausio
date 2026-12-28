"""Pure domain rules of the v3 proposal tree: stage chain, staleness, projections,
requests, next actions, undo planning, payload validation and server metrics.

No SQLite, no HTTP, no FFmpeg: inputs are plain dicts like the store returns.
"""
from __future__ import annotations

import unittest

from pausio import production_tree as tree
from pausio import proposal_metrics as pm
from pausio import proposal_payloads as pp
from pausio.production_contract import LIMITS, ProductionError

A = "a" * 64
B = "b" * 64
DURATIONS = {A: 4000, B: 3000}


def node(node_id, stage, parent_id=None, status="proposed", **extra):
    base = {"node_id": node_id, "stage": stage, "parent_id": parent_id, "derived_from": None,
            "origin": "director", "actor": "mcp", "title": f"Titolo {node_id}", "summary": "Motivo.",
            "rank": 1, "recommended": False, "status": status, "status_version": 0, "created_at": 1,
            "metrics": {"duration_ms": 1000}, "warnings": [], "answers_request_id": None,
            "brief_fp": "brief-1", "takes_fp": "takes-1", "assets": [A]}
    base.update(extra)
    return base


def take(asset_id, *, transcript=True, has_audio=True, preparing=False):
    return {"asset_id": asset_id, "label": "x.mp4", "duration_ms": 1000, "has_audio": has_audio,
            "prepared": {"proxy": True, "transcript": transcript, "audio_qc": True},
            "preparing": preparing, "error": None}


def story_raw(**extra):
    raw = {"title": "Storia", "summary": "Apre forte.", "rationale": "Perché funziona.", "tradeoffs": "",
           "clips": [{"asset_id": A, "start_ms": 0, "end_ms": 1500, "reason": "Apertura"},
                     {"asset_id": B, "start_ms": 0, "end_ms": 2000, "reason": "Chiusura"}]}
    raw.update(extra)
    return raw


def ctx(stage="story", parent=None, duration=0, styles=("clean_tech",)):
    return pp.StageContext(stage=stage, durations=dict(DURATIONS), parent=parent, path_duration_ms=duration,
                           style_label=lambda ident: ident.title() if ident in styles else None)


class StageChain(unittest.TestCase):
    def test_story_has_no_parent_and_children_need_a_kept_parent_of_previous_stage(self):
        tree.check_parent("story", None, None)
        cases = [
            ("story", node("p", "story", status="kept"), "p"),
            ("cut", None, None),
            ("cut", None, "missing"),
            ("cut", node("p", "cut", "s", status="kept"), "p"),
            ("look", node("p", "story", status="kept"), "p"),
            ("cut", node("p", "story", status="proposed"), "p"),
            ("cut", node("p", "story", status="discarded"), "p"),
        ]
        for stage, parent, parent_id in cases:
            with self.subTest(stage=stage, parent=parent and parent["status"]), self.assertRaises(ProductionError) as ctx_:
                tree.check_parent(stage, parent, parent_id)
            self.assertEqual(ctx_.exception.code, "stage_order")
        tree.check_parent("cut", node("p", "story", status="kept"), "p")
        tree.check_parent("sound", node("p", "look", "c", status="kept"), "p")

    def test_ancestry_kept_requires_every_ancestor(self):
        nodes = {n["node_id"]: n for n in (node("s", "story", status="kept"), node("c", "cut", "s", status="kept"),
                                            node("l", "look", "c"), node("x", "cut", "gone"))}
        self.assertTrue(tree.ancestry_kept(nodes["l"], nodes))
        nodes["s"]["status"] = "discarded"
        self.assertFalse(tree.ancestry_kept(nodes["l"], nodes))
        self.assertFalse(tree.ancestry_kept(nodes["x"], nodes))


class Staleness(unittest.TestCase):
    def test_brief_staleness_only_for_story_nodes(self):
        for stage in ("story", "cut", "look", "sound"):
            flags = tree.stale_flags(node("n", stage, None if stage == "story" else "p"),
                                     brief_fp="brief-2", takes_fp="takes-1")
            self.assertEqual(flags, {"brief": stage == "story", "takes": False})

    def test_takes_staleness_when_fingerprint_changes_or_take_is_gone(self):
        self.assertTrue(tree.stale_flags(node("n", "cut", "p"), brief_fp="x", takes_fp="takes-2")["takes"])
        self.assertTrue(tree.stale_flags(node("n", "cut", "p"), brief_fp="x", takes_fp=None)["takes"])

    def test_takes_fingerprint_tracks_transcript_cache_key_and_presence(self):
        def lib_take(key, present=True):
            derived = [{"kind": "transcript", "cache_key": key, "present": present}] if key else []
            return {"asset_id": A, "present": True, "metadata": {"duration_ms": 4000, "has_audio": True},
                    "derived": derived}
        first = pm.takes_fingerprint({A: lib_take("k1")}, [A])
        self.assertEqual(first, pm.takes_fingerprint({A: lib_take("k1")}, [A]))
        self.assertNotEqual(first, pm.takes_fingerprint({A: lib_take("k2")}, [A]))
        self.assertNotEqual(first, pm.takes_fingerprint({A: lib_take("k1", present=False)}, [A]))
        self.assertIsNone(pm.takes_fingerprint({}, [A]))
        self.assertIsNone(pm.takes_fingerprint({A: dict(lib_take("k1"), present=False)}, [A]))


class Projections(unittest.TestCase):
    NODE_LIGHT_KEYS = {"node_id", "stage", "parent_id", "derived_from", "origin", "actor", "title", "summary",
                       "rank", "recommended", "status", "status_version", "created_at", "metrics", "warnings",
                       "stale", "preview", "answers_request_id"}

    def test_node_light_has_exactly_the_frozen_keys(self):
        stored = node("n", "story", payload={"clips": []}, rationale="secret", extra="x",
                      warnings=[{"code": "c", "severity": "warning", "message": "m"}] * 12)
        light = tree.node_light(stored, stale={"brief": True, "takes": False},
                                preview={"status": "ready", "url": "/u", "internal": "/private/path"})
        self.assertEqual(set(light), self.NODE_LIGHT_KEYS)
        self.assertEqual(light["preview"], {"status": "ready", "url": "/u"})
        self.assertEqual(len(light["warnings"]), 8)
        self.assertEqual(tree.node_light(stored, stale={"brief": False, "takes": False}, preview=None)["preview"],
                         {"status": "none"})

    def test_story_letters_and_path_labels(self):
        nodes = [node("s1", "story"), node("s2", "story"), node("c1", "cut", "s2", title="Naturale"),
                 node("l1", "look", "c1", title="  Minimale\n")]
        letters = tree.story_letters(nodes)
        self.assertEqual(letters, {"s1": "A", "s2": "B"})
        by_id = {n["node_id"]: n for n in nodes}
        self.assertEqual(tree.path_label("l1", by_id, letters), "Storia B › Naturale › Minimale")
        many = tree.story_letters([node(f"s{i}", "story") for i in range(30)])
        self.assertEqual(many["s25"], "Z")
        self.assertEqual(many["s26"], "27")


class Requests(unittest.TestCase):
    def test_chat_message_is_concise_italian_and_quotes_the_note(self):
        message = tree.chat_message(project_title="Password manager", stage="look", kind="proposals",
                                    target_label="Storia A › Naturale", note="  più sobrio,\n niente zoom ",
                                    request_id="rq-1")
        self.assertIn("«Password manager»", message)
        self.assertIn("proponi la grafica per «Storia A › Naturale»", message)
        self.assertIn("Indicazioni dell'autore: «più sobrio, niente zoom».", message)
        self.assertIn("pausio_get_overview", message)
        self.assertIn("rq-1", message)
        self.assertNotIn("\n", message)
        variant = tree.chat_message(project_title="P", stage="cut", kind="variant",
                                    target_label="Storia A › Serrato", note="", request_id="rq-2")
        self.assertIn("proponi una nuova versione di «Storia A › Serrato»", variant)
        self.assertNotIn("Indicazioni", variant)
        stories = tree.chat_message(project_title="P", stage="story", kind="proposals", target_label=None,
                                    note="x" * 1000, request_id="rq-3")
        self.assertIn("proponi nuove storie", stories)
        self.assertLessEqual(len(stories), 4000)

    def test_request_view_shape(self):
        nodes = [node("s", "story", status="kept")]
        view = tree.request_view({"request_id": "rq", "stage": "cut", "target_node_id": "s", "kind": "proposals",
                                  "note": "", "status": "open", "answered_by": [], "auto": True,
                                  "created_at": 1, "updated_at": 2, "created_seq": 3},
                                 project_title="P", nodes_by_id={"s": nodes[0]}, letters=tree.story_letters(nodes))
        self.assertEqual(set(view), {"request_id", "stage", "target_node_id", "kind", "note", "status",
                                     "answered_by", "created_at", "updated_at", "chat_message"})
        self.assertIn("«Storia A»", view["chat_message"])

    def test_request_targets(self):
        kept_story, proposed_story = node("s", "story", status="kept"), node("t", "story")
        tree.check_request_target("story", "proposals", None, None)
        tree.check_request_target("cut", "proposals", None, None)
        tree.check_request_target("cut", "proposals", kept_story, "s")
        tree.check_request_target("story", "variant", proposed_story, "t")
        for args, code in ((("cut", "variant", None, None), "validation"),
                           (("cut", "variant", None, "x"), "not_found"),
                           (("cut", "variant", kept_story, "s"), "validation"),
                           (("story", "proposals", kept_story, "s"), "validation"),
                           (("look", "proposals", kept_story, "s"), "stage_order"),
                           (("cut", "proposals", proposed_story, "t"), "stage_order")):
            with self.subTest(args=args[:2]), self.assertRaises(ProductionError) as ctx_:
                tree.check_request_target(*args)
            self.assertEqual(ctx_.exception.code, code)

    def test_answer_matches(self):
        base = {"request_id": "rq", "stage": "cut", "target_node_id": "s", "kind": "proposals",
                "status": "open", "answered_by": []}
        self.assertIsNone(tree.answer_matches(base, stage="cut", parent_id="s", target=None))
        self.assertIsNone(tree.answer_matches(dict(base, status="answered"), stage="cut", parent_id="s", target=None))
        self.assertIsNotNone(tree.answer_matches(dict(base, status="cancelled"), stage="cut", parent_id="s", target=None))
        self.assertIsNotNone(tree.answer_matches(base, stage="look", parent_id="s", target=None))
        self.assertIsNotNone(tree.answer_matches(base, stage="cut", parent_id="other", target=None))
        self.assertIsNone(tree.answer_matches(dict(base, target_node_id=None), stage="cut", parent_id="x", target=None))
        variant = dict(base, kind="variant", target_node_id="c1")
        self.assertIsNone(tree.answer_matches(variant, stage="cut", parent_id="s", target=node("c1", "cut", "s")))
        self.assertIsNotNone(tree.answer_matches(variant, stage="cut", parent_id="s2", target=node("c1", "cut", "s")))

    def test_auto_request_rule(self):
        story = node("s", "story", status="kept")
        cut = node("c", "cut", "s", status="kept")
        sound = node("so", "sound", "l", status="kept")
        by_id = {"s": story, "c": cut}
        self.assertTrue(tree.needs_auto_request(cut, by_id, has_children=False, open_request=False))
        self.assertFalse(tree.needs_auto_request(cut, by_id, has_children=True, open_request=False))
        self.assertFalse(tree.needs_auto_request(cut, by_id, has_children=False, open_request=True))
        self.assertFalse(tree.needs_auto_request(sound, by_id, has_children=False, open_request=False))
        story["status"] = "discarded"
        self.assertFalse(tree.needs_auto_request(cut, by_id, has_children=False, open_request=False))


class NextActions(unittest.TestCase):
    def actions(self, nodes, *, takes=None, brief=None, requests=(), finals=()):
        return tree.next_actions(takes=[take(A)] if takes is None else takes, brief=brief or {"thesis": "x"},
                                 nodes=nodes, requests=list(requests), finals=list(finals),
                                 letters=tree.story_letters(nodes))

    def test_empty_project_asks_the_author_for_takes_and_brief(self):
        actions = tree.next_actions(takes=[], brief=None, nodes=[], requests=[], finals=[], letters={})
        self.assertEqual([(a["actor"], a["step"]) for a in actions], [("author", "takes"), ("author", "takes")])
        missing = self.actions([], takes=[take(A, transcript=False)])
        self.assertIn(("author", "takes"), [(a["actor"], a["step"]) for a in missing])
        preparing = self.actions([], takes=[take(A, transcript=False, preparing=True)])
        self.assertNotIn(("author", "takes"), [(a["actor"], a["step"]) for a in preparing])

    def test_who_acts_on_each_open_path(self):
        self.assertEqual(self.actions([])[0]["actor"], "director")
        self.assertEqual(self.actions([node("s", "story")])[0]["actor"], "author")
        nodes = [node("s", "story", status="kept"), node("s2", "story", status="discarded"),
                 node("x", "cut", "s2")]
        actions = self.actions(nodes, requests=[{"stage": "cut", "target_node_id": "s", "kind": "proposals",
                                                 "status": "open"}])
        self.assertEqual(actions, [{"actor": "director", "step": "cut", "parent_id": "s",
                                    "message": "Proponi i tagli per «Storia A» (richiesta dell'autore aperta)."}])
        nodes.append(node("c", "cut", "s"))
        self.assertEqual([(a["actor"], a["step"], a["parent_id"]) for a in self.actions(nodes)],
                         [("author", "cut", "s")])
        nodes[-1]["status"] = "kept"
        nodes += [node("l", "look", "c", status="kept"), node("so", "sound", "l", status="kept", title="Sobrio")]
        actions = self.actions(nodes)
        self.assertEqual([(a["actor"], a["step"]) for a in actions], [("author", "export")])
        self.assertIn("Conferma", actions[0]["message"])
        final = {"leaf_node_id": "so", "approved_digest": "d", "composed_digest": "d", "export": {"status": "none"}}
        self.assertIn("Esporta", self.actions(nodes, finals=[final])[0]["message"])
        self.assertEqual(self.actions(nodes, finals=[dict(final, export={"status": "ready"})]), [])

    def test_actions_are_bounded(self):
        nodes = [node(f"s{i}", "story", status="kept") for i in range(200)]
        actions = self.actions(nodes)
        self.assertEqual(len(actions), tree.MAX_NEXT_ACTIONS)
        self.assertTrue(all(len(a["message"]) <= 240 for a in actions))


class UndoPlanning(unittest.TestCase):
    def event(self, event_id, seq, kind, actor="studio", node_id=None, request_id=None, **data):
        return {"event_id": event_id, "seq": seq, "kind": kind, "actor": actor, "node_id": node_id,
                "request_id": request_id, "data": data}

    def test_targets_newest_author_batch_not_undone(self):
        events = [
            self.event(1, 2, "status", node_id="s", before="proposed", after="kept"),
            self.event(2, 2, "request", request_id="rq", auto=True),
            self.event(3, 3, "status", actor="mcp", node_id="x", before="proposed", after="kept"),
            self.event(4, 4, "derive", node_id="d", derived_from="s"),
        ]
        plan = tree.plan_undo(events)
        self.assertEqual((plan["seq"], plan["kind"], plan["discard"], plan["revert"]), (4, "derive", ["d"], []))
        events.append(self.event(5, 5, "undo", undoes=4))
        plan = tree.plan_undo(events)
        self.assertEqual(plan["seq"], 2)
        self.assertEqual(plan["revert"], [{"node_id": "s", "before": "proposed", "after": "kept"}])
        self.assertEqual(plan["cancel_requests"], ["rq"])
        events.append(self.event(6, 6, "undo", undoes=2))
        self.assertIsNone(tree.plan_undo(events))
        self.assertIsNone(tree.plan_undo([self.event(1, 1, "status", actor="mcp", node_id="x",
                                                     before="proposed", after="kept")]))

    def test_author_proposals_are_undoable_and_reopen_the_request_they_answered(self):
        events = [
            self.event(1, 3, "propose", node_id="n1", stage="sound", parent_id="lk"),
            self.event(2, 3, "request_answer", request_id="rq", nodes=["n1"]),
            self.event(3, 4, "propose", actor="mcp", node_id="n2", stage="sound", parent_id="lk"),
            self.event(4, 4, "request_answer", actor="mcp", request_id="rq2", nodes=["n2"]),
        ]
        plan = tree.plan_undo(events)
        self.assertEqual((plan["seq"], plan["kind"], plan["discard"], plan["revert"]), (3, "propose", ["n1"], []))
        self.assertEqual(plan["reopen_requests"], [{"request_id": "rq", "nodes": ["n1"]}])
        # Director proposals are never the author's undo target.
        self.assertIsNone(tree.plan_undo(events[2:]))

    def test_undo_labels_are_short_italian_and_quote_titles(self):
        nodes = {"st": {"node_id": "st", "stage": "story", "title": "Una storia molto lunga", "parent_id": None},
                 "cu": {"node_id": "cu", "stage": "cut", "title": "Naturale", "parent_id": "st"},
                 "cu2": {"node_id": "cu2", "stage": "cut", "title": "Naturale · senza pausa", "parent_id": "st",
                         "derived_from": "cu"},
                 "so": {"node_id": "so", "stage": "sound", "title": "Senza suoni aggiunti", "parent_id": "lk"}}
        letters = {"st": "A"}

        def status(*rows):
            return {"kind": "status", "discard": [], "revert": [
                {"node_id": n, "before": b, "after": a} for n, b, a in rows]}
        cases = [
            (status(("cu", "proposed", "kept")), "Porta avanti “Naturale”"),
            (status(("st", "proposed", "kept")), "Porta avanti “Storia A”"),
            (status(("cu", "proposed", "discarded")), "Scarta “Naturale”"),
            (status(("cu", "discarded", "proposed")), "Ripristina “Naturale”"),
            (status(("cu", "kept", "proposed")), "Non portare avanti “Naturale”"),
            (status(("cu", "proposed", "kept"), ("st", "proposed", "kept")), "Porta avanti 2 proposte"),
            (status(("cu", "proposed", "kept"), ("st", "kept", "discarded")), "Cambia lo stato di 2 proposte"),
            ({"kind": "derive", "discard": ["cu2"], "revert": []}, "Modifica “Naturale”"),
            ({"kind": "derive", "discard": ["cu2", "x"], "revert": []}, "Modifica 2 proposte"),
            ({"kind": "propose", "discard": ["so"], "revert": []}, "Aggiungi “Senza suoni aggiunti”"),
            ({"kind": "propose", "discard": ["gone"], "revert": []}, "Aggiungi una proposta"),
        ]
        for plan, label in cases:
            self.assertEqual(tree.undo_label(plan, nodes, letters), label)
        long = {"cu": dict(nodes["cu"], title="x" * 120)}
        self.assertLessEqual(len(tree.undo_label(status(("cu", "proposed", "kept")), long, {})), 240)


class Payloads(unittest.TestCase):
    def fields(self, errors):
        return [e["field"] for e in errors]

    def test_valid_story_is_normalized(self):
        result, errors = pp.validate_proposal("story", story_raw(rank=2, recommended=True, evidence_refs=["t1"]),
                                              ctx(), index=0)
        self.assertEqual(errors, [])
        self.assertEqual(result["common"]["rank"], 2)
        self.assertEqual(result["payload"]["evidence_refs"], ["t1"])
        self.assertEqual(len(result["payload"]["clips"]), 2)

    def test_client_claims_and_metrics_are_rejected(self):
        for field in ("origin", "actor", "metrics", "status", "node_id", "duration_ms"):
            with self.subTest(field=field):
                result, errors = pp.validate_proposal("story", story_raw(**{field: "director"}), ctx(), index=3)
                self.assertIsNone(result)
                self.assertEqual(errors[0]["index"], 3)
                self.assertIn(field, errors[0]["message"])

    def test_common_text_limits(self):
        cases = {
            "title": ["", "x" * (LIMITS["title_chars"] + 1), "due\nrighe", 5],
            "summary": ["", "x" * (LIMITS["summary_chars"] + 1), "a\nb"],
            "rationale": ["", "x" * (LIMITS["rationale_chars"] + 1), "nul\x00"],
            "tradeoffs": ["x" * 601],
            "rank": [0, True, "1", LIMITS["nodes_per_project"] + 1],
            "recommended": ["yes", 1],
            "evidence_refs": [["x"] * 25, ["x" * 161], "x"],
        }
        for field, values in cases.items():
            for value in values:
                with self.subTest(field=field, value=str(value)[:20]):
                    _, errors = pp.validate_proposal("story", story_raw(**{field: value}), ctx(), index=0)
                    self.assertIn(field, self.fields(errors))
        ok, _ = pp.validate_proposal("story", story_raw(title="x" * LIMITS["title_chars"]), ctx(), index=0)
        self.assertIsNotNone(ok)

    def test_story_clip_rules(self):
        too_many = [{"asset_id": A, "start_ms": 0, "end_ms": 100, "reason": "r"}] * (LIMITS["clips_per_node"] + 1)
        bad = {
            "empty": [],
            "too_many": too_many,
            "unknown_take": [{"asset_id": "c" * 64, "start_ms": 0, "end_ms": 500, "reason": "r"}],
            "short": [{"asset_id": A, "start_ms": 0, "end_ms": 99, "reason": "r"}],
            "beyond": [{"asset_id": A, "start_ms": 0, "end_ms": 4001, "reason": "r"}],
            "float": [{"asset_id": A, "start_ms": 0.0, "end_ms": 500, "reason": "r"}],
            "hour": [{"asset_id": A, "start_ms": 3_600_001, "end_ms": 3_600_500, "reason": "r"}],
            "speed": [{"asset_id": A, "start_ms": 0, "end_ms": 500, "reason": "r", "speed_pct": 401}],
            "extra": [{"asset_id": A, "start_ms": 0, "end_ms": 500, "reason": "r", "x": 1}],
        }
        for name, clips in bad.items():
            with self.subTest(name=name):
                _, errors = pp.validate_proposal("story", story_raw(clips=clips), ctx(), index=0)
                self.assertTrue(any(f.startswith("clips") for f in self.fields(errors)), errors)
        exactly = [{"asset_id": A, "start_ms": 0, "end_ms": 100, "reason": "r"}] * LIMITS["clips_per_node"]
        self.assertEqual(pp.validate_proposal("story", story_raw(clips=exactly), ctx(), index=0)[1], [])

    def test_story_cut_items_must_be_consistent(self):
        raw = story_raw(clips=[{"asset_id": A, "start_ms": 0, "end_ms": 1000, "reason": "r"},
                               {"asset_id": A, "start_ms": 1500, "end_ms": 2500, "reason": "r"}],
                        cut_items=[{"cut_id": "c1", "kind": "acoustic", "asset_id": A, "start_ms": 1000,
                                    "end_ms": 1500, "reason": "pausa"}])
        # Clients cannot send cut_items: only derive writes them.
        self.assertIn("cut_items", pp.validate_proposal("story", raw, ctx(), index=0)[1][0]["message"])
        self.assertEqual(pp.validate_proposal("story", raw, ctx(), index=0, server_fields=True)[1], [])
        raw["cut_items"][0]["end_ms"] = 1800   # overlaps a kept clip
        errors = pp.validate_proposal("story", raw, ctx(), index=0, server_fields=True)[1]
        self.assertIn("cut_items", self.fields(errors))

    def test_cut_clips_are_an_ordered_subset_of_the_parent_story(self):
        story = node("s", "story", status="kept", payload={"clips": [
            {"asset_id": A, "start_ms": 0, "end_ms": 2000, "reason": "r"},
            {"asset_id": B, "start_ms": 0, "end_ms": 2000, "reason": "r"}]})
        cut = {"title": "Naturale", "summary": "Toglie pause.", "rationale": "x", "tradeoffs": "",
               "clips": [{"asset_id": A, "start_ms": 0, "end_ms": 900, "reason": "r"},
                         {"asset_id": A, "start_ms": 1200, "end_ms": 2000, "reason": "r"},
                         {"asset_id": B, "start_ms": 0, "end_ms": 2000, "reason": "r"}]}
        self.assertEqual(pp.validate_proposal("cut", cut, ctx("cut", story), index=0)[1], [])
        for clips in ([cut["clips"][2], cut["clips"][0]],
                      [{"asset_id": A, "start_ms": 0, "end_ms": 2500, "reason": "r"}],
                      [cut["clips"][1], cut["clips"][0]]):
            _, errors = pp.validate_proposal("cut", dict(cut, clips=clips), ctx("cut", story), index=1)
            self.assertTrue(errors and errors[0]["field"].startswith("clips"), errors)
            self.assertNotIn("bloccat", errors[0]["message"])
        for good in ({"vad": "silero", "threshold": 50, "padding_ms": 240}, {"vad": "webrtc"},
                     {"threshold": 0.5}, {}):
            self.assertEqual(pp.validate_proposal("cut", dict(cut, engine=good), ctx("cut", story), index=0)[1], [])
        for bad in ({"vad": "x" * 25}, {"threshold": 101}, {"threshold": True}, {"threshold": float("nan")},
                    {"padding_ms": 5001}, {"padding_ms": 1.5}, {"other": 1}, "silero"):
            with self.subTest(engine=bad):
                self.assertTrue(pp.validate_proposal("cut", dict(cut, engine=bad), ctx("cut", story), index=0)[1])

    def test_command_rules_per_stage(self):
        audio = {"type": "audio.mixer.configure", "payload": {}}
        caption = {"type": "caption.sources.generate", "payload": {}}
        for stage, cmd, ok in (("cut", audio, True), ("cut", caption, False),
                               ("sound", audio, True), ("sound", caption, False),
                               ("sound", {"type": "clip.audio.gain", "payload": {}}, False),
                               ("look", caption, True), ("look", audio, False),
                               ("look", {"type": "clip.replace", "payload": {}}, False),
                               ("look", {"type": "style.outro.set", "payload": {"template": "off"}}, True),
                               ("look", {"type": "history.undo", "payload": {}}, False),
                               ("look", {"type": "timeline.approve", "payload": {}}, False),
                               ("look", {"type": "graphic.unknown.add", "payload": {}}, False),
                               ("look", {"type": "Caption.X", "payload": {}}, False),
                               ("look", {"type": "caption.clear"}, False)):
            with self.subTest(stage=stage, cmd=cmd.get("type")):
                if ok:
                    pp.validate_commands([cmd], stage=stage, field_name="commands")
                else:
                    with self.assertRaises(pp.PayloadError):
                        pp.validate_commands([cmd], stage=stage, field_name="commands")
        with self.assertRaises(pp.PayloadError) as ctx_:
            pp.validate_commands([audio] * (LIMITS["commands_per_node"] + 1), stage="sound", field_name="commands")
        self.assertIn(str(LIMITS["commands_per_node"]), ctx_.exception.message)
        pp.validate_commands([audio] * LIMITS["commands_per_node"], stage="sound", field_name="commands")
        outro = {"type": "style.outro.set", "payload": {"template": "off"}}
        with self.assertRaises(pp.PayloadError):
            pp.validate_commands([outro, outro], stage="look", field_name="commands")
        late = {"type": "audio.add", "payload": {"clip": {"start_ms": 5000, "duration_ms": 100}}}
        with self.assertRaises(pp.PayloadError):
            pp.validate_commands([late], stage="sound", field_name="commands", path_duration_ms=5000)
        with self.assertRaises(pp.PayloadError):
            pp.validate_commands([{"type": "caption.style", "payload": {"x": "y" * 9000}}], stage="look",
                                 field_name="commands")

    def test_look_payload(self):
        cut = node("c", "cut", "s", status="kept", metrics={"duration_ms": 4000})
        look = {"title": "Minimale", "summary": "Pochi elementi.", "rationale": "x", "tradeoffs": "",
                "direction": {"id": "minimale", "label": "Minimale"}, "style_profile": "clean_tech", "commands": [],
                "visual_beats": [{"output_start_ms": 0, "duration_ms": 500, "kind": "titolo", "label": "Hook",
                                  "reason": "Apre."}]}
        self.assertEqual(pp.validate_proposal("look", look, ctx("look", cut, 4000), index=0)[1], [])
        bad = {"direction": {"id": "Bad Id", "label": "x"}, "style_profile": "unknown_style",
               "visual_beats": [{"output_start_ms": 4000, "duration_ms": 500, "kind": "k", "label": "l", "reason": "r"}],
               "caption_settings": {str(i): i for i in range(17)}, "commands": None}
        for field, value in bad.items():
            with self.subTest(field=field):
                _, errors = pp.validate_proposal("look", dict(look, **{field: value}), ctx("look", cut, 4000), index=0)
                self.assertTrue(any(f.startswith(field) for f in self.fields(errors)), errors)

    def test_sound_payload(self):
        look = node("l", "look", "c", status="kept", metrics={"duration_ms": 4000})
        sound = {"title": "Sobrio", "summary": "Solo sottofondo.", "rationale": "x", "tradeoffs": "",
                 "settings": {"music": "01", "intensity": "minimal"}, "commands": []}
        self.assertEqual(pp.validate_proposal("sound", sound, ctx("sound", look, 4000), index=0)[1], [])
        none = dict(sound, settings={"music": None, "intensity": "off"})
        self.assertEqual(pp.validate_proposal("sound", none, ctx("sound", look, 4000), index=0)[1], [])
        for settings in ({"music": "zz", "intensity": "minimal"}, {"music": "off", "intensity": "minimal"},
                         {"music": None, "intensity": "loud"}, {"music": None},
                         {"music": None, "intensity": "off", "slots": {"music": {"sound": "01"}}},
                         {"music": None, "intensity": "off", "smart_mix": {"mode": "on"}},
                         {"music": None, "intensity": "off", "extra": 1}):
            with self.subTest(settings=settings):
                _, errors = pp.validate_proposal("sound", dict(sound, settings=settings), ctx("sound", look, 4000), index=0)
                self.assertTrue(any(f.startswith("settings") for f in self.fields(errors)), errors)

    def test_coverage_lists_every_take_once(self):
        good = [{"asset_id": A, "status": "included", "reason": "ok"},
                {"asset_id": B, "status": "missing_transcript", "reason": "manca"}]
        self.assertEqual(pp.validate_coverage(good, {A, B})[1], [])
        for value in (good[:1], good + good[:1], [dict(good[0], asset_id="c" * 64), good[1]],
                      [dict(good[0], status="maybe"), good[1]], "x", [dict(good[0], extra=1), good[1]]):
            self.assertTrue(pp.validate_coverage(value, {A, B})[1])


class DeriveEdits(unittest.TestCase):
    def apply(self, node_, edit, parent=None):
        return pp.apply_edit(node_, parent, pp.validate_edit(edit), author="dell'autore",
                             style_label=lambda ident: {"clean_tech": "Clean Tech"}.get(ident),
                             brand=lambda profile: (profile, {}, {"behavior": "static"}))

    def test_edit_shapes(self):
        good = [{"kind": "cut_range", "asset_id": A, "start_ms": 0, "end_ms": 500, "cut_kind": "editorial"},
                {"kind": "restore_cut", "cut_id": "cut-1"},
                {"kind": "speed", "asset_id": A, "start_ms": 0, "end_ms": 500, "speed_pct": 150, "muted": True},
                {"kind": "caption_text", "cue_index": 0, "text": "Ciao"},
                {"kind": "commands", "mode": "append", "commands": []},
                {"kind": "brand", "style_profile": "clean_tech"}]
        for edit in good:
            self.assertIs(pp.validate_edit(edit), edit)
        bad = [{"kind": "zoom"}, "x", {"kind": "restore_cut"},
               {"kind": "restore_cut", "cut_id": "c", "extra": 1},
               {"kind": "cut_range", "asset_id": A, "start_ms": 0, "end_ms": 50, "cut_kind": "editorial"},
               {"kind": "cut_range", "asset_id": A, "start_ms": 0, "end_ms": 500, "cut_kind": "both"},
               {"kind": "speed", "asset_id": A, "start_ms": 0, "end_ms": 500, "speed_pct": 401},
               {"kind": "speed", "asset_id": A, "start_ms": 0.0, "end_ms": 500, "speed_pct": 100},
               {"kind": "speed", "asset_id": A, "start_ms": 0, "end_ms": 500, "speed_pct": 100, "muted": "yes"},
               {"kind": "caption_text", "cue_index": -1, "text": "x"},
               {"kind": "caption_text", "cue_index": 0, "text": "a\nb"},
               {"kind": "caption_text", "cue_index": 0, "text": "{x}"},
               {"kind": "commands", "mode": "merge", "commands": []},
               {"kind": "commands", "mode": "append", "commands": [{}] * (LIMITS["commands_per_node"] + 1)},
               {"kind": "brand", "style_profile": ""},
               {"kind": "brand", "style_profile": "x" * 61},
               {"kind": "restore_cut", "cut_id": "a b"},
               {"kind": "cut_range", "asset_id": A, "start_ms": 0, "end_ms": 3_600_001, "cut_kind": "editorial"}]
        for edit in bad:
            with self.subTest(edit=str(edit)[:60]), self.assertRaises(ProductionError) as ctx_:
                pp.validate_edit(edit)
            self.assertEqual(ctx_.exception.code, "invalid_argument")

    def test_story_cut_is_restorable_and_original_untouched(self):
        story = node("s", "story", payload={"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 3000, "reason": "r"}],
                                            "evidence_refs": ["t1"]}, limitations="Limite.")
        before = repr(story)
        raw = self.apply(story, {"kind": "cut_range", "asset_id": A, "start_ms": 1000, "end_ms": 1500,
                                 "cut_kind": "editorial"})
        self.assertEqual(repr(story), before)
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in raw["clips"]], [(0, 1000), (1500, 3000)])
        self.assertEqual([(c["start_ms"], c["end_ms"], c["restorable"]) for c in raw["cut_items"]], [(1000, 1500, True)])
        self.assertEqual((raw["evidence_refs"], raw["limitations"]), (["t1"], "Limite."))
        self.assertTrue(raw["title"].endswith(" · taglio"))
        result, errors = pp.validate_proposal("story", raw, ctx(), index=0, server_fields=True)
        self.assertEqual(errors, [])
        restored = self.apply(dict(story, payload=result["payload"]),
                              {"kind": "restore_cut", "cut_id": raw["cut_items"][0]["cut_id"]})
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in restored["clips"]], [(0, 3000)])
        long_title = self.apply(dict(story, title="x" * LIMITS["title_chars"]), {"kind": "speed", "asset_id": A,
                                                                                "start_ms": 0, "end_ms": 1000,
                                                                                "speed_pct": 150})
        self.assertLessEqual(len(long_title["title"]), LIMITS["title_chars"])

    def test_cut_edits_ripple_audio_commands(self):
        story = node("s", "story", status="kept",
                     payload={"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 3000, "reason": "r"}]})
        sfx = {"type": "audio.add", "payload": {"clip": {"id": "s1", "asset_sha256": B, "filename": "fx.wav",
                                                         "start_ms": 2000, "duration_ms": 500, "gain_db": 0}}}
        cut = node("c", "cut", "s", payload={"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 3000, "reason": "r"}],
                                             "audio_commands": [sfx]})
        raw = self.apply(cut, {"kind": "cut_range", "asset_id": A, "start_ms": 1000, "end_ms": 1500,
                               "cut_kind": "acoustic"}, parent=story)
        self.assertEqual(raw["audio_commands"][0]["payload"]["clip"]["start_ms"], 1500)
        self.assertNotIn("cut_items", raw)
        self.assertEqual(cut["payload"]["audio_commands"][0], sfx)

    def test_stage_rules_and_brand(self):
        look = node("l", "look", "c", payload={"direction": {"id": "m", "label": "M"}, "style_profile": "x",
                                               "commands": [{"type": "caption.style", "payload": {}},
                                                            {"type": "graphic.overlay.add", "payload": {}}]})
        story = node("s", "story", payload={"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 3000, "reason": "r"}]})
        for target, edit in ((look, {"kind": "cut_range", "asset_id": A, "start_ms": 0, "end_ms": 500,
                                     "cut_kind": "editorial"}),
                             (story, {"kind": "caption_text", "cue_index": 0, "text": "x"}),
                             (story, {"kind": "commands", "mode": "append", "commands": []}),
                             (story, {"kind": "brand", "style_profile": "clean_tech"}),
                             (look, {"kind": "brand", "style_profile": "unknown"}),
                             (look, {"kind": "caption_text", "cue_index": 0, "text": "x"})):
            with self.subTest(stage=target["stage"], kind=edit["kind"]), self.assertRaises(pp.PayloadError):
                self.apply(target, edit)
        raw = self.apply(look, {"kind": "brand", "style_profile": "clean_tech"})
        self.assertEqual([c["type"] for c in raw["commands"]], ["graphic.overlay.add", "style.profile.apply"])
        self.assertEqual((raw["style_profile"], raw["caption_settings"]), ("clean_tech", {"behavior": "static"}))


def evidence(words, asset=A):
    return {asset: {"transcript": {"segments": [
        {"start_ms": words[0][0], "end_ms": words[-1][1], "text": " ".join(w[2] for w in words),
         "words": [{"start_ms": a, "end_ms": b, "text": t} for a, b, t in words]}]}}}


WORDS = [(100, 600, "Ciao"), (700, 1400, "mondo"), (2000, 2600, "oggi"), (3000, 3500, "basta.")]


class Metrics(unittest.TestCase):
    def judge(self, ev=None, has_audio=None):
        return pm.EdgeJudge(evidence(WORDS) if ev is None else ev, DURATIONS, has_audio or {A: True, B: True})

    def test_edge_classification_uses_verified_word_clocks(self):
        judge = self.judge()
        self.assertEqual(judge(A, 1000)[0], "clipped")
        self.assertEqual(judge(A, 1430)[0], "tight")
        self.assertEqual(judge(A, 1700)[0], "ok")
        self.assertIsNone(judge(A, 0))
        self.assertIsNone(judge(A, 4000))
        self.assertEqual(judge(B, 500), ("unknown", pm.NO_TRANSCRIPT))
        self.assertEqual(self.judge(has_audio={A: True, B: False})(B, 500)[0], "ok")

    def test_joins_skip_seamless_continuations_and_follow_speed(self):
        clips = [{"asset_id": A, "start_ms": 0, "end_ms": 1000, "speed_pct": 200},
                 {"asset_id": A, "start_ms": 1000, "end_ms": 1700},
                 {"asset_id": A, "start_ms": 1800, "end_ms": 2700},
                 {"asset_id": B, "start_ms": 500, "end_ms": 1000}]
        joins = pm.joins(clips, self.judge())
        self.assertEqual([j["output_ms"] for j in joins], [1200, 2100])
        self.assertEqual([j["status"] for j in joins], ["ok", "unknown"])
        touching = pm.joins([clips[1], {"asset_id": A, "start_ms": 2000, "end_ms": 2700}], self.judge())
        self.assertEqual(touching[0]["status"], "tight")   # worst edge wins: 2000 is a word start

    def test_cut_metrics_block_only_new_cuts_inside_words(self):
        parent = {"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 2700, "reason": "r"}]}
        good = {"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 1430, "reason": "r"},
                          {"asset_id": A, "start_ms": 1800, "end_ms": 2700, "reason": "r"}]}
        metrics, warnings, errors = pm.cut_metrics(good, parent, self.judge())
        self.assertEqual(errors, [])
        self.assertEqual(metrics, {"duration_ms": 2330, "pause_removed_ms": 370, "joins_count": 1, "risky_joins": 1})
        self.assertEqual(warnings[0]["code"], "risky_joins")
        inside = {"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 1000, "reason": "r"}]}
        self.assertEqual(pm.cut_metrics(inside, parent, self.judge())[2][0][0], "clips[0]")
        # An edge inherited from the parent story is not a *new* cut, even inside a word.
        parent_inside = {"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 1000, "reason": "r"}]}
        self.assertEqual(pm.cut_metrics(inside, parent_inside, self.judge())[2], [])

    def test_story_metrics_and_warnings(self):
        payload = {"clips": [{"asset_id": A, "start_ms": 900, "end_ms": 2700, "reason": "r"},
                             {"asset_id": B, "start_ms": 0, "end_ms": 1000, "reason": "r"}]}
        metrics, warnings = pm.story_metrics(payload, self.judge())
        self.assertEqual(metrics, {"duration_ms": 2800, "takes_used": 2})
        self.assertEqual(warnings[0]["code"], "word_clipped")

    def test_gap_cuts_restore_round_trip(self):
        parent = [{"asset_id": A, "start_ms": 0, "end_ms": 3000, "reason": "r"},
                  {"asset_id": B, "start_ms": 0, "end_ms": 2000, "reason": "r", "speed_pct": 150}]
        clips = [{"asset_id": A, "start_ms": 0, "end_ms": 1000, "reason": "r"},
                 {"asset_id": A, "start_ms": 1500, "end_ms": 2500, "reason": "r"},
                 {"asset_id": B, "start_ms": 500, "end_ms": 2000, "reason": "r", "speed_pct": 150}]
        gaps = pm.gap_cuts(clips, parent)
        self.assertEqual([(g["asset_id"], g["start_ms"], g["end_ms"]) for g in gaps],
                         [(A, 1000, 1500), (A, 2500, 3000), (B, 0, 500)])
        self.assertEqual(len({g["cut_id"] for g in gaps}), 3)
        restored = clips
        for gap in gaps:
            restored = pm.restore_gap(restored, parent, gap["cut_id"])
        self.assertEqual([(c["asset_id"], c["start_ms"], c["end_ms"], c.get("speed_pct", 100)) for c in restored],
                         [(A, 0, 3000, 100), (B, 0, 2000, 150)])
        with self.assertRaises(ValueError):
            pm.restore_gap(clips, parent, "gap-unknown")

    def test_look_and_sound_metrics(self):
        look = {"commands": [{"type": "graphic.overlay.add", "payload": {}}, {"type": "caption.style", "payload": {}},
                             {"type": "style.outro.set", "payload": {"template": "A", "text": "x"}}]}
        self.assertEqual(pm.look_metrics(look, 5000, "Clean Tech")[0],
                         {"duration_ms": 5000, "element_count": 2, "style_label": "Clean Tech"})
        sound = {"settings": {"music": "01", "intensity": "off"}, "commands": []}
        self.assertFalse(pm.sound_metrics(sound, 5000)[0]["has_music"])
        sound["commands"] = [{"type": "audio.add", "payload": {"clip": {"bus": "music", "start_ms": 0, "duration_ms": 9}}}]
        self.assertEqual(pm.sound_metrics(sound, 5000)[0], {"duration_ms": 5000, "intensity": "off", "has_music": True})


if __name__ == "__main__":
    unittest.main()
