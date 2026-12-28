"""SQLite persistence of the v3 proposal tree on the private MediaLibrary DB.

Covers idempotent DDL, cascade from sessions, DB-enforced immutability of node
payloads, append-only events, bounded JSON, version bumps and request CAS.
"""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from pausio import production_tree_store as store
from pausio.media_library import MediaLibrary
from pausio.production_contract import LIMITS, ProductionError

A = "a" * 64


def node_row(node_id, stage="story", parent_id=None, *, seq=1, payload=None, **extra):
    row = {"node_id": node_id, "stage": stage, "parent_id": parent_id, "derived_from": None,
           "origin": "director", "actor": "mcp", "answers_request_id": None, "title": "T", "summary": "S",
           "rationale": "R", "tradeoffs": "", "limitations": "", "rank": 1, "recommended": False,
           "payload": payload if payload is not None else {"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 500,
                                                                     "reason": "r"}]},
           "metrics": {"duration_ms": 500}, "warnings": [], "assets": [A], "brief_fp": None, "takes_fp": "fp",
           "status": "proposed", "status_version": 0, "created_seq": seq, "created_at": 10}
    row.update(extra)
    return row


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = MediaLibrary(Path(self.tmp.name) / "library")
        self.lib.create_session("shoot", "Shoot")
        self.lib.create_session("other", "Other")
        self.db = self.lib.db
        with self.lib._write():
            store.ensure_tables(self.db)

    def tearDown(self) -> None:
        self.lib.close()
        self.tmp.cleanup()

    def write(self):
        return self.lib._write()

    def test_ensure_tables_is_idempotent(self):
        with self.write():
            store.ensure_tables(self.db)
            store.ensure_tables(self.db)
        names = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master")}
        self.assertTrue({"production_v3", "proposal_nodes_v3", "proposal_events_v3", "director_requests_v3",
                         "proposal_nodes_v3_immutable", "proposal_events_v3_append_only"} <= names)

    def test_bump_advances_tree_version_and_brief_version_once(self):
        self.assertEqual(store.load_project(self.db, "shoot")["tree_version"], 0)
        with self.write():
            self.assertEqual(store.bump(self.db, "shoot"), 1)
            self.assertEqual(store.bump(self.db, "shoot", brief={"thesis": "x"}, brief_fp="fp1"), 2)
            self.assertEqual(store.bump(self.db, "shoot", coverage=[{"asset_id": A, "status": "included",
                                                                     "reason": "ok"}]), 3)
        project = store.load_project(self.db, "shoot")
        self.assertEqual((project["tree_version"], project["brief_version"], project["brief_fp"]), (3, 1, "fp1"))
        self.assertEqual(project["brief"], {"thesis": "x"})
        self.assertEqual(project["coverage"][0]["asset_id"], A)
        self.assertEqual(store.load_project(self.db, "other")["tree_version"], 0)

    def test_nodes_round_trip_and_paths(self):
        with self.write():
            store.insert_node(self.db, "shoot", node_row("s"))
            store.insert_node(self.db, "shoot", node_row("c", "cut", "s", seq=2))
            store.insert_node(self.db, "shoot", node_row("l", "look", "c", seq=3, payload={"commands": []}))
        loaded = store.load_node(self.db, "shoot", "c")
        for key in ("node_id", "stage", "parent_id", "derived_from", "origin", "actor", "title", "summary", "rank",
                    "recommended", "status", "status_version", "created_at", "payload", "payload_digest",
                    "brief_fp", "takes_fp", "answers_request_id", "rationale", "tradeoffs", "limitations", "metrics"):
            self.assertIn(key, loaded)
        self.assertIs(loaded["recommended"], False)
        self.assertEqual([n["node_id"] for n in store.load_path(self.db, "shoot", "l")], ["s", "c", "l"])
        self.assertIsNone(store.load_node(self.db, "other", "c"))
        with self.assertRaises(ProductionError) as ctx:
            store.load_path(self.db, "other", "l")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual([n["node_id"] for n in store.load_nodes(self.db, "shoot")], ["s", "c", "l"])
        self.assertEqual(store.child_stats(self.db, "shoot", "s", "cut"), (1, 1))
        self.assertEqual(store.child_stats(self.db, "shoot", None, "story"), (1, 1))
        self.assertTrue(store.has_children(self.db, "shoot", "s"))
        self.assertEqual([n["node_id"] for n in store.load_index(self.db, "shoot")], ["s", "c", "l"])

    def test_payload_and_identity_are_immutable_in_sqlite(self):
        with self.write():
            store.insert_node(self.db, "shoot", node_row("s"))
        for column, value in (("payload_json", "{}"), ("payload_digest", "x"), ("title", "x"), ("parent_id", "y"),
                              ("origin", "author"), ("actor", "studio"), ("metrics_json", "{}"), ("rank", 9)):
            with self.subTest(column=column), self.assertRaises(sqlite3.DatabaseError):
                self.db.execute(f"UPDATE proposal_nodes_v3 SET {column}=? WHERE node_id='s'", (value,))
        with self.write():
            self.assertEqual(store.set_status(self.db, "shoot", "s", "kept", 0), 1)
        with self.write(), self.assertRaises(ProductionError) as ctx:
            store.set_status(self.db, "shoot", "s", "discarded", 0)
        self.assertEqual(ctx.exception.code, "conflict")
        node = store.load_node(self.db, "shoot", "s")
        self.assertEqual((node["status"], node["status_version"]), ("kept", 1))

    def test_stage_parent_shape_is_checked_by_sqlite(self):
        for row in (node_row("x", "story", "p"), node_row("y", "cut", None), node_row("z", "nope"),
                    node_row("w", status="maybe"), node_row("v", origin="pausio")):
            with self.subTest(node=row["node_id"]), self.assertRaises(sqlite3.IntegrityError), self.write():
                store.insert_node(self.db, "shoot", row)

    def test_payload_is_bounded(self):
        big = {"clips": [{"asset_id": A, "start_ms": 0, "end_ms": 500, "reason": "x" * 240}] * 300}
        with self.assertRaises(ProductionError) as ctx, self.write():
            store.insert_node(self.db, "shoot", node_row("s", payload=big))
        self.assertEqual(ctx.exception.code, "validation")
        self.assertGreater(store.payload_size(big), LIMITS["node_payload_bytes"])
        self.assertIsNone(store.load_node(self.db, "shoot", "s"))

    def test_events_are_append_only(self):
        with self.write():
            store.append_event(self.db, "shoot", 1, "status", "studio", node_id="s",
                               data={"before": "proposed", "after": "kept"})
            store.append_event(self.db, "shoot", 2, "undo", "studio", data={"undoes": 1})
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("UPDATE proposal_events_v3 SET kind='x'")
        events = store.load_events(self.db, "shoot")
        self.assertEqual([(e["seq"], e["kind"]) for e in events], [(2, "undo"), (1, "status")])
        self.assertEqual(store.load_events(self.db, "shoot", kinds=("status",))[0]["data"]["after"], "kept")
        with self.assertRaises(ProductionError), self.write():
            store.append_event(self.db, "shoot", 3, "x", "studio", data={"x": "y" * 9000})

    def test_requests_and_cas(self):
        with self.write():
            for i, status in enumerate(("open", "open", "answered", "cancelled")):
                store.insert_request(self.db, "shoot", {
                    "request_id": f"rq{i}", "stage": "cut", "target_node_id": None if i else "s",
                    "kind": "proposals", "note": "n", "status": status, "answered_by": [], "auto": i == 0,
                    "created_at": i, "updated_at": 10 - i, "created_seq": i + 1})
        rows = store.load_requests(self.db, "shoot")
        self.assertEqual([r["request_id"] for r in rows], ["rq0", "rq1", "rq2", "rq3"])
        self.assertEqual([r["request_id"] for r in store.load_requests(self.db, "shoot", status="answered")], ["rq2"])
        self.assertEqual(store.count_open_requests(self.db, "shoot"), 2)
        self.assertEqual(store.find_open_request(self.db, "shoot", "cut", "s")["request_id"], "rq0")
        self.assertEqual(store.find_open_request(self.db, "shoot", "cut", None)["request_id"], "rq1")
        self.assertTrue(store.load_request(self.db, "shoot", "rq0")["auto"])
        with self.write():
            store.update_request(self.db, "shoot", "rq0", status="answered", answered_by=["n1"],
                                 expected_status="open")
        with self.assertRaises(ProductionError) as ctx, self.write():
            store.update_request(self.db, "shoot", "rq0", status="cancelled", answered_by=[], expected_status="open")
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertEqual(store.load_request(self.db, "shoot", "rq0")["answered_by"], ["n1"])
        self.assertIsNone(store.load_request(self.db, "other", "rq0"))

    def test_deleting_a_session_cascades_to_every_v3_table(self):
        with self.write():
            store.bump(self.db, "other")
            store.insert_node(self.db, "other", node_row("s"))
            store.append_event(self.db, "other", 1, "propose", "mcp", node_id="s")
            store.insert_request(self.db, "other", {
                "request_id": "rq", "stage": "cut", "target_node_id": "s", "kind": "proposals", "note": "",
                "status": "open", "answered_by": [], "auto": False, "created_at": 1, "updated_at": 1,
                "created_seq": 1})
            store.insert_node(self.db, "shoot", node_row("keep"))
        with self.write():
            self.db.execute("DELETE FROM sessions WHERE id='other'")
        for table in ("production_v3", "proposal_nodes_v3", "proposal_events_v3", "director_requests_v3"):
            with self.subTest(table=table):
                self.assertEqual(self.db.execute(f"SELECT COUNT(*) FROM {table} WHERE session='other'").fetchone()[0], 0)
        self.assertIsNotNone(store.load_node(self.db, "shoot", "keep"))

    def test_session_foreign_key_is_enforced(self):
        with self.assertRaises(sqlite3.IntegrityError), self.write():
            store.insert_node(self.db, "missing", node_row("s"))


if __name__ == "__main__":
    unittest.main()
