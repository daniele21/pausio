"""Bounded serial v3 render queue: bound, dedupe, cancellation, crash-safe status, coexistence."""
from __future__ import annotations

import sqlite3
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

from pausio import render_queue as rq
from pausio.production_contract import LIMITS, ProductionError
from pausio.studio_library import SessionStudio

SESSION = "shoot"


def wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    raise AssertionError("condition not reached")


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = SessionStudio(self.root / "library")
        self.studio.mutate("create", {"session": SESSION, "title": "Coda"})
        self.gate = threading.Event()
        self.started = []

    def tearDown(self):
        self.gate.set()
        queue = rq.queue_if_any(self.studio)
        if queue is not None:
            wait_for(lambda: queue.worker is None, 20)
        self.studio.close()
        self.tmp.cleanup()

    def item(self, key, *, kind="preview", task=None, session=SESSION):
        def blocking(item, still_current):
            self.started.append(item["item_id"])
            self.gate.wait(10)
            if not still_current():
                raise rq.LibraryError("annullato")
            return {"ok": True}
        return {"key": (kind, session, key), "session": session, "node_id": f"n-{key}", "kind": kind,
                "digest": f"{key:0>64}"[:64], "start_ms": None, "duration_ms": None, "variant": None,
                "started_by": "author", "task": task or blocking}

    def rows(self):
        with self.studio.library() as lib:
            rq.ensure_tables(lib.db)
            return {r["item_id"]: dict(r) for r in lib.db.execute("SELECT * FROM production_renders_v3")}

    def test_bound_is_atomic_and_positions_are_serial(self):
        queue = rq.queue_for(self.studio)
        first = queue.submit([self.item("0")])[0]
        wait_for(lambda: self.started)
        self.assertEqual(queue.summary(SESSION)["active"]["item_id"], first["item_id"])
        batch = queue.submit([self.item(str(i)) for i in range(1, LIMITS["render_queue_length"])])
        self.assertEqual(len(queue.queued), LIMITS["render_queue_length"] - 1)
        with self.assertRaises(ProductionError) as ctx:
            queue.submit([self.item("x"), self.item("y")])
        self.assertEqual(ctx.exception.code, "busy")
        self.assertEqual(len(queue.queued), LIMITS["render_queue_length"] - 1)   # nothing partially added
        last = queue.submit([self.item("z")])[0]
        with self.assertRaises(ProductionError):
            queue.submit([self.item("w")])
        summary = queue.summary(SESSION)
        self.assertEqual([r["position"] for r in summary["queued"]], list(range(1, LIMITS["render_queue_length"] + 1)))
        self.assertEqual(summary["active"]["position"], 0)
        self.assertEqual(queue.position(last), LIMITS["render_queue_length"])
        # Joining an identical key never consumes capacity.
        joined = queue.submit([self.item("5")])[0]
        self.assertIs(joined, batch[4])
        self.assertEqual(queue.summary(SESSION, kinds=("excerpt",)), {"active": None, "queued": [], "recent": []})
        self.gate.set()
        wait_for(lambda: queue.worker is None, 30)
        statuses = {r["status"] for r in self.rows().values()}
        self.assertEqual(statuses, {"ready"})
        self.assertEqual(len(queue.summary(SESSION)["recent"]), rq.MAX_RECENT)
        self.assertEqual(self.started[0], first["item_id"])   # FIFO, one at a time

    def test_cancel_queued_and_running(self):
        queue = rq.queue_for(self.studio)
        running = queue.submit([self.item("a")])[0]
        wait_for(lambda: self.started)
        waiting = queue.submit([self.item("b")])[0]
        self.assertEqual(queue.cancel(SESSION, waiting["item_id"])["status"], "cancelled")
        self.assertEqual(self.rows()[waiting["item_id"]]["status"], "cancelled")
        self.assertEqual(queue.cancel("other", running["item_id"]), {})   # another project cannot cancel
        self.assertTrue(queue.cancel(SESSION, running["item_id"])["cancel"])
        self.gate.set()
        wait_for(lambda: queue.worker is None)
        self.assertEqual(running["status"], "cancelled")
        self.assertEqual(self.rows()[running["item_id"]]["status"], "cancelled")
        self.assertEqual(self.started, [running["item_id"]])   # the cancelled waiting item never ran
        self.assertEqual(queue.cancel(SESSION, running["item_id"]), {})

    def test_failures_are_bounded_and_never_leak_paths(self):
        queue = rq.queue_for(self.studio)

        def boom(item, still_current):
            raise OSError(f"cannot open {self.root}/library/originals/secret.mp4")
        failed = queue.submit([self.item("f", task=boom)])[0]
        wait_for(lambda: queue.worker is None)
        self.assertEqual(failed["status"], "failed")
        self.assertNotIn(str(self.root), failed["error"])
        self.assertNotIn(str(self.root), self.rows()[failed["item_id"]]["error"])
        self.assertNotIn("task", failed)   # the composed tape is released

    def test_restart_marks_interrupted_records_failed(self):
        queue = rq.queue_for(self.studio)
        old = str(uuid.uuid4().hex)

        def seed(db):
            for status in ("queued", "running", "ready"):
                db.execute("INSERT INTO production_renders_v3 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (uuid.uuid4().hex, SESSION, f"n-{status}", "preview", "d" * 64, None, None, None,
                            status, None, "author", old, time.time(), time.time()))
        rq.write(self.studio, seed)
        rows = self.rows()
        self.assertEqual({rq.effective_status(r, queue) for r in rows.values()}, {"failed", "ready"})
        # A new Studio process (new run id) recovers them durably.
        self.studio.close()
        self.studio = SessionStudio(self.root / "library")
        rq.queue_for(self.studio)
        rows = self.rows()
        by_node = {r["node_id"]: r for r in rows.values()}
        self.assertEqual(by_node["n-queued"]["status"], "failed")
        self.assertEqual(by_node["n-running"]["status"], "failed")
        self.assertIn("interrotto", by_node["n-running"]["error"].lower())
        self.assertEqual(by_node["n-ready"]["status"], "ready")

    def test_close_leaves_waiting_items_for_recovery(self):
        queue = rq.queue_for(self.studio)
        queue.submit([self.item("a")])
        wait_for(lambda: self.started)
        waiting = queue.submit([self.item("b")])[0]
        self.studio.close()
        with self.assertRaises(ProductionError) as ctx:
            queue.submit([self.item("c")])
        self.assertEqual(ctx.exception.code, "busy")
        self.gate.set()
        wait_for(lambda: queue.worker is None)
        self.assertEqual(waiting["status"], "queued")   # never started after shutdown
        self.studio = SessionStudio(self.root / "library")
        rq.queue_for(self.studio)
        self.assertEqual(self.rows()[waiting["item_id"]]["status"], "failed")

    def test_waits_for_a_running_legacy_job(self):
        self.gate.set()
        queue = rq.queue_for(self.studio)
        with self.studio.lock:
            self.studio.job = {"status": "running", "kind": "export", "done": 0, "total": 1, "error": None}
        item = queue.submit([self.item("legacy")])[0]
        time.sleep(0.6)
        self.assertEqual(item["status"], "queued")
        self.assertEqual(self.started, [])
        self.assertEqual(queue.summary(SESSION)["queued"][0]["position"], 1)
        with self.studio.lock:
            self.studio.job = {"status": "done", "kind": "export", "done": 1, "total": 1, "error": None}
        wait_for(lambda: item["status"] == "ready")

    def test_busy_library_does_not_lose_status(self):
        self.gate.set()
        queue = rq.queue_for(self.studio)
        with self.studio.library() as lib:
            rq.ensure_tables(lib.db)
        blocker = sqlite3.connect(self.root / "library" / "library.sqlite3", timeout=0.1)
        blocker.execute("BEGIN IMMEDIATE")
        try:
            item = queue.submit([self.item("busy")])[0]
            wait_for(lambda: item["status"] == "ready", 30)
            self.assertIn(item["item_id"], queue.dirty)
            self.assertEqual(queue.lookup(SESSION, item["item_id"])["status"], "ready")
        finally:
            blocker.execute("ROLLBACK")
            blocker.close()
        queue.flush()
        self.assertEqual(queue.dirty, {})
        self.assertEqual(self.rows()[item["item_id"]]["status"], "ready")

    def test_rows_are_bounded_per_project(self):
        queue = rq.queue_for(self.studio)

        def seed(db):
            for index in range(rq.MAX_ROWS_PER_SESSION + 20):
                db.execute("INSERT INTO production_renders_v3 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (uuid.uuid4().hex, SESSION, "n", "excerpt", "e" * 64, 0, 1000, None, "ready", None,
                            "author", queue.run_id, float(index), float(index)))
        rq.write(self.studio, seed)
        self.gate.set()
        done = queue.submit([self.item("last")])[0]
        wait_for(lambda: queue.worker is None)
        rows = self.rows()
        self.assertEqual(len(rows), rq.MAX_ROWS_PER_SESSION)
        self.assertIn(done["item_id"], rows)

    def test_digest_folder_rejects_bad_digests_and_symlinks(self):
        with self.studio.library() as lib:
            with self.assertRaises(ProductionError):
                rq.digest_folder(lib, SESSION, "../../etc", create=True)
            folder = rq.digest_folder(lib, SESSION, "a" * 64, create=True)
            self.assertTrue(folder.is_dir())
            self.assertEqual(rq.digest_folder(lib, SESSION, "a" * 64, create=False), folder)
            target = self.root / "elsewhere"
            target.mkdir()
            link = folder.with_name("b" * 64)
            link.symlink_to(target, target_is_directory=True)
            self.assertIsNone(rq.digest_folder(lib, SESSION, "b" * 64, create=False))
            with self.assertRaises(Exception):
                rq.digest_folder(lib, SESSION, "b" * 64, create=True)


if __name__ == "__main__":
    unittest.main()
