"""Production tree v3 operations over the real loopback Studio (``/api/v3/*``).

Synthetic FFmpeg takes, a source-hash-bound ASR cache injected through the
library's own ``prepare_transcript`` (MLX patched out, like the other Studio
tests) and a stand-in Director grant for the MCP side (track D adds the real
project grant; the service only needs ``session``, ``text``, ``montage`` and
``limit``). Covers the invariants of docs/PRODUCTION_TREE_API.md §6 owned by
track A.
"""
from __future__ import annotations

import http.client
import importlib.util
import inspect
import json
import subprocess
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from pausio import production_tree_ops as ops
from pausio import production_tree_service as service
from pausio import production_tree_store as store
from pausio.media_library import MediaLibrary
from pausio.production_contract import LIMITS, ProductionError
from pausio.studio import StudioWorkspace, create_server


def _contract_checker():
    path = Path(__file__).with_name("test_production_contract.py")
    spec = importlib.util.spec_from_file_location("_v3_contract_checker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONTRACT = _contract_checker()
WORDS = [(100, 600, "Ciao"), (700, 1400, "mondo"), (2000, 2600, "oggi"), (3000, 3500, "basta.")]
MIXER = {"type": "audio.mixer.configure",
         "payload": {"voice_gain_db": 0, "voice_muted": False, "fx_gain_db": -3, "fx_muted": False}}


def _make_video(path: Path, seconds: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s=160x284:r=24:d={seconds}",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", str(seconds),
                    "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-shortest", str(path)],
                   check=True, timeout=60)


class FakeDirector:
    """What the service needs from the project grant when called directly
    (track D's ``production_access`` builds the real one and applies its own
    per-grant budgets before the service)."""

    def __init__(self, session: str, *, text: bool = True) -> None:
        self.session = session
        self.scope = uuid.uuid4().hex
        self.text = text
        self.project = True


class V3TreeHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.media = tempfile.TemporaryDirectory()
        cls.take_a = Path(cls.media.name) / "intro.mp4"
        cls.take_b = Path(cls.media.name) / "esempio.mp4"
        _make_video(cls.take_a, 4)
        _make_video(cls.take_b, 3)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.media.cleanup()

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.library = self.root / "library"
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace, library_directory=self.library)
        self.studio = self.server.library_studio
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        status, project = self.post("/api/v3/projects", {"title": "Password manager"})
        self.assertEqual(status, 200, project)
        self.session = project["session"]
        self.a = self.import_take(self.take_a)
        self.b = self.import_take(self.take_b)
        self.transcribe(self.a, WORDS)
        self.director = FakeDirector(self.session)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.workspace.close()
        self.tmp.cleanup()

    # ----------------------------------------------------------------- helpers

    def import_take(self, path: Path) -> str:
        with path.open("rb") as handle:
            return self.studio.import_stream(self.session, path.name, handle, path.stat().st_size)["asset_id"]

    def transcribe(self, asset: str, words: list[tuple[int, int, str]]) -> str:
        with MediaLibrary(self.library) as lib:
            duration = next(t for t in lib.list_media(self.session) if t["asset_id"] == asset)["metadata"]["duration_ms"]
            text = " ".join(w[2] for w in words)
            transcript = {"schema_version": 1, "source_duration_ms": duration, "provider": "pausio-local",
                          "backend": "mlx-whisper", "model": "mlx-community/whisper-large-v3-turbo",
                          "language": "it", "text": text,
                          "segments": [{"start_ms": words[0][0], "end_ms": words[-1][1], "text": text,
                                        "words": [{"start_ms": a, "end_ms": b, "text": t} for a, b, t in words]}],
                          "word_timestamps_available": True, "warnings": []}
            with (patch("pausio.media_library._check_local_runtime"),
                  patch("pausio.media_library._local_model_directory", return_value=self.root / "snapshot"),
                  patch("pausio.media_library.transcribe_video_local", return_value=transcript)):
                return lib.prepare_transcript(self.session, asset)["cache_key"]

    def request(self, method: str, path: str, body=None, *, origin: bool = True) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Host": f"127.0.0.1:{self.port}", "X-Pausio-Client": "studio"}
        if origin:
            headers["Origin"] = self.origin
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        self.assertNotIn(str(self.root), raw.decode("utf-8", "replace"))
        return response.status, raw

    def post(self, path: str, body: dict, **kwargs) -> tuple[int, dict]:
        status, raw = self.request("POST", path, body, **kwargs)
        return status, json.loads(raw)

    def get(self, path: str) -> tuple[int, dict]:
        status, raw = self.request("GET", path)
        return status, json.loads(raw)

    def tree(self, **query) -> dict:
        params = "&".join(f"{k}={quote(str(v))}" for k, v in {"session": self.session, **query}.items())
        status, body = self.get(f"/api/v3/tree?{params}")
        self.assertEqual(status, 200, body)
        return body

    def nodes(self) -> dict[str, dict]:
        return {n["node_id"]: n for n in self.tree()["nodes"]}

    def story(self, **extra) -> dict:
        raw = {"title": "Il password manager fa risparmiare tempo", "summary": "Apre con il saluto e chiude.",
               "rationale": "Segue il brief.", "tradeoffs": "Perde il secondo esempio.",
               "clips": [{"asset_id": self.a, "start_ms": 0, "end_ms": 2700, "reason": "Apertura"},
                         {"asset_id": self.b, "start_ms": 0, "end_ms": 2000, "reason": "Chiusura"}]}
        raw.update(extra)
        return raw

    def cut(self, **extra) -> dict:
        raw = {"title": "Naturale", "summary": "Toglie la pausa lunga.", "rationale": "Tiene i respiri.",
               "tradeoffs": "Poco più lungo.",
               "clips": [{"asset_id": self.a, "start_ms": 0, "end_ms": 1500, "reason": "Apertura"},
                         {"asset_id": self.a, "start_ms": 1900, "end_ms": 2700, "reason": "Tesi"},
                         {"asset_id": self.b, "start_ms": 0, "end_ms": 2000, "reason": "Chiusura"}]}
        raw.update(extra)
        return raw

    def look(self, **extra) -> dict:
        raw = {"title": "Minimale", "summary": "Pochi elementi.", "rationale": "Il volto resta centrale.",
               "tradeoffs": "Meno didattico.", "direction": {"id": "minimale", "label": "Minimale"},
               "style_profile": "clean_tech", "commands": []}
        raw.update(extra)
        return raw

    def sound(self, **extra) -> dict:
        raw = {"title": "Sobrio", "summary": "Solo un sottofondo leggero.", "rationale": "Non copre la voce.",
               "tradeoffs": "Poca energia.", "settings": {"music": "01", "intensity": "minimal"}, "commands": []}
        raw.update(extra)
        return raw

    def propose(self, stage: str, parent_id, proposals: list, **extra) -> tuple[int, dict]:
        return self.post("/api/v3/propose", {"session": self.session, "stage": stage, "parent_id": parent_id,
                                             "proposals": proposals, **extra})

    def created(self, stage: str, parent_id, proposals: list, **extra) -> list[str]:
        status, body = self.propose(stage, parent_id, proposals, **extra)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["errors"], [])
        return body["created"]

    def set_status(self, node_id: str, status: str) -> dict:
        version = self.nodes()[node_id]["status_version"]
        code, body = self.post("/api/v3/status", {"session": self.session, "changes": [
            {"node_id": node_id, "status": status, "expected_status_version": version}]})
        self.assertEqual(code, 200, body)
        return body

    def keep(self, node_id: str) -> dict:
        return self.set_status(node_id, "kept")

    def chain(self) -> dict[str, str]:
        """story → cut → look → sound, all kept except the sound leaf."""
        story = self.created("story", None, [self.story()])[0]
        self.keep(story)
        cut = self.created("cut", story, [self.cut()])[0]
        self.keep(cut)
        look = self.created("look", cut, [self.look()])[0]
        self.keep(look)
        sound = self.created("sound", look, [self.sound()])[0]
        return {"story": story, "cut": cut, "look": look, "sound": sound}

    def node_count(self) -> int:
        with MediaLibrary(self.library) as lib:
            return store.count_nodes(lib.db, self.session)

    def events(self) -> list[dict]:
        with MediaLibrary(self.library) as lib:
            return store.load_events(lib.db, self.session)

    # ------------------------------------------------------------------ tests

    def test_projects_are_created_and_listed_by_the_author(self):
        status, body = self.post("/api/v3/projects", {"title": "Secondo progetto"}, origin=False)
        self.assertEqual((status, body["code"]), (403, "forbidden"))
        status, first = self.post("/api/v3/projects", {"title": "Secondo progetto"})
        self.assertEqual(status, 200, first)
        self.assertEqual(set(first), {"session", "project_title", "takes", "finals_ready", "updated_at"})
        self.assertEqual((first["session"], first["takes"], first["finals_ready"]), ("secondo-progetto", 0, 0))
        status, again = self.post("/api/v3/projects", {"title": "Secondo progetto"})
        self.assertEqual(again["session"], "secondo-progetto-2")
        self.assertEqual(self.post("/api/v3/projects", {"title": ""})[1]["code"], "validation")
        self.assertEqual(self.post("/api/v3/projects", {"title": "x", "session": "y"})[1]["code"], "invalid_argument")
        status, listing = self.get("/api/v3/projects")
        self.assertEqual(status, 200)
        by_id = {p["session"]: p for p in listing["projects"]}
        self.assertEqual(by_id[self.session]["takes"], 2)
        self.assertEqual(by_id[self.session]["project_title"], "Password manager")
        with self.assertRaises(ProductionError) as ctx:
            service.create_project(self.studio, {"title": "Dal Director"}, self.director)
        self.assertEqual(ctx.exception.code, "forbidden")
        mine = service.list_projects(self.studio, {}, self.director)["projects"]
        self.assertEqual([p["session"] for p in mine], [self.session])

    def test_tree_projection_matches_the_frozen_schema(self):
        ids = self.chain()
        self.post("/api/v3/requests", {"session": self.session, "stage": "cut", "target_node_id": ids["cut"],
                                       "kind": "variant", "note": "Più corto"})
        status, raw = self.request("GET", f"/api/v3/tree?session={self.session}")
        self.assertEqual(status, 200)
        tree = json.loads(raw)
        self.assertEqual(CONTRACT.check(CONTRACT.SCHEMA, tree), [])
        takes = {t["asset_id"]: t for t in tree["takes"]}
        self.assertTrue(takes[self.a]["prepared"]["transcript"])
        self.assertFalse(takes[self.b]["prepared"]["transcript"])
        self.assertEqual((takes[self.a]["preparing"], takes[self.a]["error"]), (False, None))
        # The three auto-requests of the chain closed by themselves when proposals arrived.
        self.assertEqual(tree["director"], {"active": False, "last_seen_at": None, "open_requests": 1,
                                            "covers_all_takes": False})
        self.assertEqual(tree["settings"], {"auto_requests": True})
        self.assertEqual(tree["preparation"], {"running": False, "kind": None, "done": 0, "total": 0,
                                               "next": [], "error": None})
        self.assertEqual(tree["undo"]["label"], "Aggiungi “Sobrio”")   # the chain proposed it from Studio
        answered = {r["target_node_id"]: r for r in tree["requests"] if r["status"] == "answered"}
        self.assertEqual(set(answered), {ids["story"], ids["cut"], ids["look"]})
        self.assertEqual(answered[ids["look"]]["answered_by"], [ids["sound"]])
        sound_light = next(n for n in tree["nodes"] if n["node_id"] == ids["sound"])
        self.assertEqual(sound_light["answers_request_id"], answered[ids["look"]]["request_id"])
        self.assertEqual(tree["project_title"], "Password manager")
        self.assertEqual(tree["queue"], {"active": None, "queued": [], "recent": []})
        self.assertIn({"actor": "author", "step": "sound", "parent_id": ids["look"],
                       "message": "Valuta 1 proposta per «Storia A › Naturale › Minimale»."}, tree["next_actions"])
        actions = self.keep(ids["sound"])["next_actions"]
        self.assertIn({"actor": "author", "step": "export", "parent_id": None,
                       "message": "Conferma «Storia A › Naturale › Minimale › Sobrio» per esportarlo."}, actions)
        nodes = {n["node_id"]: n for n in tree["nodes"]}
        self.assertEqual(nodes[ids["story"]]["metrics"], {"duration_ms": 4700, "takes_used": 2})
        self.assertEqual(nodes[ids["cut"]]["metrics"],
                         {"duration_ms": 4300, "pause_removed_ms": 400, "joins_count": 2, "risky_joins": 0})
        self.assertEqual(nodes[ids["look"]]["metrics"],
                         {"duration_ms": 4300, "element_count": 0, "style_label": "Clean Tech"})
        self.assertEqual(nodes[ids["sound"]]["metrics"],
                         {"duration_ms": 4300, "intensity": "minimal", "has_music": True})
        status, detail = self.get(f"/api/v3/node?session={self.session}&node_id={ids['sound']}"
                                  "&sections=metrics,preview,events,clips")
        self.assertEqual(status, 200, detail)
        self.assertEqual(CONTRACT.check(CONTRACT.SCHEMA["$defs"]["NodeLight"], detail["node"]), [])
        self.assertEqual([n["node_id"] for n in detail["path"]], [ids["story"], ids["cut"], ids["look"]])
        self.assertEqual(detail["sections"]["events"][0]["kind"], "sottofondo")
        self.assertEqual(len(detail["sections"]["clips"]), 3)
        self.assertEqual(self.get("/api/v3/tree?session=missing")[1]["code"], "not_found")
        self.assertEqual(self.get(f"/api/v3/tree?session={self.session}&x=1")[1]["code"], "invalid_argument")

    def test_since_version_returns_the_volatile_fields_only(self):
        from pausio.production_contract import VOLATILE_FIELDS
        tree = self.tree()
        unchanged = self.tree(since_version=tree["tree_version"])
        self.assertEqual(CONTRACT.check(CONTRACT.SCHEMA["$defs"]["UnchangedTree"], unchanged), [])
        self.assertEqual(set(unchanged), {"schema_version", "session", "tree_version", "unchanged", *VOLATILE_FIELDS})
        self.assertEqual((unchanged["unchanged"], unchanged["tree_version"]), (True, tree["tree_version"]))
        for field in VOLATILE_FIELDS:
            self.assertEqual(unchanged[field], tree[field], field)
        # Preparation changes without bumping tree_version and shows in the unchanged body.
        with self.studio.lock:
            self.studio.job = {"status": "done", "kind": "transcript", "session": self.session, "done": 1,
                               "total": 1, "error": None, "id": "x" * 32,
                               "results": [{"asset_id": self.b, "status": "error", "error": "ASR non disponibile."}]}
        polled = self.tree(since_version=tree["tree_version"])
        self.assertTrue(polled["unchanged"])
        self.assertEqual({t["asset_id"]: t["error"] for t in polled["takes"]}[self.b], "ASR non disponibile.")
        self.created("story", None, [self.story()])
        changed = self.tree(since_version=tree["tree_version"])
        self.assertNotIn("unchanged", changed)
        self.assertEqual(changed["tree_version"], tree["tree_version"] + 1)
        self.assertEqual(len(changed["nodes"]), 1)
        self.assertEqual(CONTRACT.check(CONTRACT.SCHEMA, changed), [])

    def test_stage_order_requires_a_kept_parent_of_the_previous_stage(self):
        self.assertEqual(self.propose("story", "x", [self.story()])[1]["code"], "stage_order")
        story = self.created("story", None, [self.story()])[0]
        status, body = self.propose("cut", story, [self.cut()])
        self.assertEqual((status, body["code"]), (400, "stage_order"))
        status, body = self.propose("cut", story, [self.cut()], dry_run=True)
        self.assertEqual((status, body["errors"][0]["field"]), (200, "parent_id"))
        self.assertEqual(self.propose("cut", "missing", [self.cut()])[1]["code"], "stage_order")
        self.keep(story)
        cut = self.created("cut", story, [self.cut()])[0]
        self.assertEqual(self.propose("look", story, [self.look()])[1]["code"], "stage_order")
        self.assertEqual(self.propose("look", cut, [self.look()])[1]["code"], "stage_order")
        self.keep(cut)
        look = self.created("look", cut, [self.look()])[0]
        self.assertEqual(self.propose("sound", cut, [self.sound()])[1]["code"], "stage_order")
        self.assertEqual(self.propose("sound", look, [self.sound()])[1]["code"], "stage_order")
        self.keep(look)
        self.created("sound", look, [self.sound()])
        self.set_status(story, "discarded")
        self.assertEqual(self.propose("cut", story, [self.cut()])[1]["code"], "stage_order")

    def test_dry_run_reports_indexed_errors_and_writes_nothing(self):
        version = self.tree()["tree_version"]
        status, body = self.propose("story", None, [self.story(), self.story(rank=2)], dry_run=True,
                                    coverage=[{"asset_id": self.a, "status": "included", "reason": "Apertura"},
                                              {"asset_id": self.b, "status": "included", "reason": "Chiusura"}])
        self.assertEqual((status, body), (200, {"dry_run": True, "created": [], "errors": [], "tree_version": version}))
        bad_clip = self.story(clips=[{"asset_id": self.a, "start_ms": 0, "end_ms": 50, "reason": "r"}])
        status, body = self.propose("story", None, [self.story(), bad_clip, self.story(title="x" * 121)],
                                    dry_run=True, coverage=[{"asset_id": self.a, "status": "included", "reason": "ok"}])
        self.assertEqual(status, 200)
        self.assertEqual({(e["index"], e["field"]) for e in body["errors"]},
                         {(None, "coverage"), (1, "clips[0]"), (2, "title")})
        status, body = self.propose("story", None, [bad_clip])
        self.assertEqual((status, body["code"]), (400, "validation"))
        self.assertEqual(body["details"][0]["index"], 0)
        self.assertEqual((self.node_count(), self.tree()["tree_version"]), (0, version))
        self.assertEqual(self.tree()["coverage"], [])

    def test_server_assigns_actor_and_origin(self):
        for claim in ({"origin": "director"}, {"actor": "mcp"}, {"metrics": {"duration_ms": 1}}):
            status, body = self.propose("story", None, [self.story(**claim)])
            self.assertEqual((status, body["code"]), (400, "validation"), claim)
        author = self.created("story", None, [self.story()])[0]
        director = service.propose(self.studio, {"session": self.session, "stage": "story",
                                                 "proposals": [self.story(title="Dal Director")]},
                                   self.director)["created"][0]
        nodes = self.nodes()
        self.assertEqual((nodes[author]["origin"], nodes[author]["actor"]), ("author", "studio"))
        self.assertEqual((nodes[director]["origin"], nodes[director]["actor"]), ("director", "mcp"))
        service.set_status(self.studio, {"session": self.session, "changes": [
            {"node_id": director, "status": "kept", "expected_status_version": 0}]}, self.director)
        latest = [e for e in self.events() if e["kind"] == "status"][0]
        self.assertEqual((latest["actor"], latest["node_id"]), ("mcp", director))

    def test_derive_creates_a_sibling_and_never_mutates_the_original(self):
        story = self.created("story", None, [self.story()])[0]
        self.keep(story)
        before = self.get(f"/api/v3/node?session={self.session}&node_id={story}&sections=metrics")[1]
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [story], "edit": {
            "kind": "cut_range", "asset_id": self.a, "start_ms": 1500, "end_ms": 1900, "cut_kind": "editorial"}})
        self.assertEqual(status, 200, body)
        derived = body["created"][0]
        after = self.get(f"/api/v3/node?session={self.session}&node_id={story}&sections=metrics")[1]
        self.assertEqual(after["payload"], before["payload"])
        self.assertEqual(after["node"]["status_version"], before["node"]["status_version"])
        detail = self.get(f"/api/v3/node?session={self.session}&node_id={derived}&sections=cuts,metrics")[1]
        node = detail["node"]
        self.assertEqual((node["parent_id"], node["derived_from"], node["origin"], node["status"]),
                         (None, story, "author", "proposed"))
        self.assertTrue(node["title"].endswith("· taglio"))
        self.assertEqual(node["metrics"]["duration_ms"], 4300)
        self.assertEqual([(c["kind"], c["start_ms"], c["end_ms"], c["restorable"]) for c in detail["sections"]["cuts"]],
                         [("editorial", 1500, 1900, True)])
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [derived], "edit": {
            "kind": "restore_cut", "cut_id": detail["sections"]["cuts"][0]["cut_id"]}})
        self.assertEqual(status, 200, body)
        restored = self.nodes()[body["created"][0]]
        self.assertEqual((restored["derived_from"], restored["metrics"]["duration_ms"]), (derived, 4700))
        # A no-op edit and a word cut are refused; a dry run writes nothing.
        count = self.node_count()
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [story], "edit": {
            "kind": "speed", "asset_id": self.a, "start_ms": 0, "end_ms": 2700, "speed_pct": 100}})
        self.assertEqual((status, body["details"][0]["message"]), (400, "La modifica non cambia la proposta."))
        cut = self.created("cut", story, [self.cut()])[0]
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [cut], "edit": {
            "kind": "cut_range", "asset_id": self.a, "start_ms": 900, "end_ms": 1200, "cut_kind": "acoustic"}})
        self.assertEqual((status, body["code"]), (400, "validation"))
        self.assertEqual([d["field"] for d in body["details"]], ["clips[0]", "clips[1]"])
        self.assertIn("parola", body["error"])
        self.assertIn("+1 altri problemi", body["error"])
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [cut], "dry_run": True,
                                                    "edit": {"kind": "speed", "asset_id": self.a, "start_ms": 1900,
                                                             "end_ms": 2700, "speed_pct": 200}})
        self.assertEqual((status, body["dry_run"], body["errors"]), (200, True, []))
        self.assertEqual(self.node_count(), count + 1)
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [cut], "title": "Più rapido",
                                                    "edit": {"kind": "speed", "asset_id": self.a, "start_ms": 1900,
                                                             "end_ms": 2700, "speed_pct": 200}})
        sped = self.nodes()[body["created"][0]]
        self.assertEqual((sped["title"], sped["metrics"]["duration_ms"], sped["parent_id"]), ("Più rapido", 3900, story))

    def test_look_derivations_brand_commands_and_captions(self):
        ids = self.chain()
        cue = {"id": "c" * 32, "start_ms": 100, "end_ms": 1400, "text": "Ciao mondo"}
        captions = {"type": "caption.sources.set",
                    "payload": {"sources": [{"sha256": self.a, "cues": [cue]}], "style": "compact_vivo"}}
        look = self.created("look", ids["cut"], [self.look(title="Con sottotitoli", commands=[captions])])[0]
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [ids["look"], look],
                                                    "edit": {"kind": "brand", "style_profile": "editorial_tech"}})
        self.assertEqual(status, 200, body)
        for node_id in body["created"]:
            detail = self.get(f"/api/v3/node?session={self.session}&node_id={node_id}&sections=metrics")[1]
            self.assertEqual(detail["payload"]["style_profile"], "editorial_tech")
            self.assertEqual(detail["payload"]["commands"][-1]["type"], "style.profile.apply")
            self.assertEqual(detail["node"]["metrics"]["style_label"], "Editorial Tech")
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [look], "edit": {
            "kind": "caption_text", "cue_index": 0, "text": "Ciao a tutti"}})
        self.assertEqual(status, 200, body)
        payload = self.get(f"/api/v3/node?session={self.session}&node_id={body['created'][0]}")[1]["payload"]
        self.assertEqual(payload["commands"][-1], {"type": "caption.correct", "payload": {
            "caption_id": cue["id"], "text": "Ciao a tutti", "keep_word_timing": True}})
        for edit, node_id in (({"kind": "caption_text", "cue_index": 0, "text": "x"}, ids["look"]),
                              ({"kind": "caption_text", "cue_index": 5, "text": "x"}, look),
                              ({"kind": "cut_range", "asset_id": self.a, "start_ms": 0, "end_ms": 500,
                                "cut_kind": "editorial"}, look),
                              ({"kind": "brand", "style_profile": "nope"}, look),
                              ({"kind": "commands", "mode": "append",
                                "commands": [{"type": "audio.mixer.configure", "payload": {}}]}, look)):
            status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [node_id], "edit": edit})
            self.assertEqual((status, body["code"]), (400, "validation"), edit)
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [ids["sound"]], "edit": {
            "kind": "commands", "mode": "replace", "commands": [MIXER]}})
        self.assertEqual(status, 200, body)
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [ids["sound"]], "edit": {
            "kind": "commands", "mode": "append", "commands": [{"type": "audio.mixer.configure", "payload": {}}]}})
        self.assertEqual((status, body["details"][0]["field"]), (400, "commands[0]"))   # rejected by composition

    def test_status_changes_never_touch_other_nodes(self):
        first, second = self.created("story", None, [self.story(), self.story(title="Seconda")])
        self.keep(first)
        c1, c2 = self.created("cut", first, [self.cut(), self.cut(title="Bilanciato")])
        snapshot = self.nodes()
        for node_id, status in ((c1, "kept"), (c2, "discarded"), (c2, "proposed"), (second, "discarded")):
            self.set_status(node_id, status)
            current = self.nodes()
            for other, light in snapshot.items():
                if other != node_id:
                    self.assertEqual({k: current[other][k] for k in ("status", "status_version", "stale")},
                                     {k: light[k] for k in ("status", "status_version", "stale")}, other)
            self.assertEqual(current[node_id]["status"], status)
            snapshot = current

    def test_brief_change_marks_only_stories_stale(self):
        ids = self.chain()
        version = self.tree()["tree_version"]
        brief = {"audience": "Professionisti", "thesis": "Un password manager fa risparmiare tempo."}
        status, body = self.post("/api/v3/brief", {"session": self.session, "expected_tree_version": version - 1,
                                                   "brief": brief})
        self.assertEqual((status, body["code"], body["latest"]["tree_version"]), (409, "stale_version", version))
        status, body = self.post("/api/v3/brief", {"session": self.session, "expected_tree_version": version,
                                                   "brief": {"audience": "x"}})
        self.assertEqual((status, body["code"], body["details"][0]["field"]), (400, "validation", "brief"))
        status, tree = self.post("/api/v3/brief", {"session": self.session, "expected_tree_version": version,
                                                   "brief": brief})
        self.assertEqual(status, 200, tree)
        self.assertEqual((tree["brief"]["thesis"], tree["brief_version"], tree["tree_version"]),
                         (brief["thesis"], 1, version + 1))
        stale = {n["node_id"]: n["stale"] for n in tree["nodes"]}
        self.assertEqual(stale[ids["story"]], {"brief": True, "takes": False})
        for stage in ("cut", "look", "sound"):
            self.assertEqual(stale[ids[stage]], {"brief": False, "takes": False})
        fresh = self.created("story", None, [self.story(title="Dopo il brief")])[0]
        self.assertFalse(self.nodes()[fresh]["stale"]["brief"])

    def test_take_staleness_follows_the_transcript_cache_of_referenced_takes(self):
        only_a = self.created("story", None, [self.story(clips=[
            {"asset_id": self.a, "start_ms": 0, "end_ms": 2700, "reason": "Apertura"}])])[0]
        only_b = self.created("story", None, [self.story(clips=[
            {"asset_id": self.b, "start_ms": 0, "end_ms": 2000, "reason": "Chiusura"}])])[0]
        self.keep(only_a)
        cut_a = self.created("cut", only_a, [self.cut(clips=[
            {"asset_id": self.a, "start_ms": 0, "end_ms": 1500, "reason": "Apertura"}])])[0]
        self.assertFalse(any(n["stale"]["takes"] for n in self.nodes().values()))
        with MediaLibrary(self.library) as lib:
            record = next(r for t in lib.list_media(self.session) if t["asset_id"] == self.a
                          for r in t["derived"] if r["kind"] == "transcript")
            lib._derived_path(self.a, "transcript", record["cache_key"]).unlink()
        nodes = self.nodes()
        self.assertTrue(nodes[only_a]["stale"]["takes"])
        self.assertTrue(nodes[cut_a]["stale"]["takes"])
        self.assertFalse(nodes[only_b]["stale"]["takes"])
        self.assertFalse(any(n["stale"]["brief"] for n in nodes.values()))

    def test_stale_status_version_is_rejected_atomically(self):
        story = self.created("story", None, [self.story()])[0]
        self.keep(story)
        c1, c2 = self.created("cut", story, [self.cut(), self.cut(title="Bilanciato")])
        version = self.tree()["tree_version"]
        status, body = self.post("/api/v3/status", {"session": self.session, "changes": [
            {"node_id": c1, "status": "kept", "expected_status_version": 0},
            {"node_id": c2, "status": "kept", "expected_status_version": 3}]})
        self.assertEqual((status, body["code"]), (409, "stale_version"))
        self.assertEqual(body["latest"]["nodes"], [{"node_id": c2, "status": "proposed", "status_version": 0}])
        nodes = self.nodes()
        self.assertEqual((nodes[c1]["status"], self.tree()["tree_version"]), ("proposed", version))
        for changes, code in (([{"node_id": c1, "status": "kept", "expected_status_version": 0}] * 2, "invalid_argument"),
                              ([{"node_id": "missing", "status": "kept", "expected_status_version": 0}], "not_found"),
                              ([{"node_id": c1, "status": "maybe", "expected_status_version": 0}], "invalid_argument"),
                              ([{"node_id": c1, "status": "kept", "expected_status_version": True}], "invalid_argument")):
            self.assertEqual(self.post("/api/v3/status", {"session": self.session, "changes": changes})[1]["code"], code)
        status, body = self.post("/api/v3/status", {"session": self.session, "changes": [
            {"node_id": c1, "status": "proposed", "expected_status_version": 0}]})
        self.assertEqual((status, body["tree_version"]), (200, version))

    def test_status_reason_verdict_and_identifier_bounds(self):
        story = self.created("story", None, [self.story()])[0]
        status, body = self.post("/api/v3/status", {"session": self.session, "reason": "Apertura più forte",
                                                    "verdict": "kept: hook migliore",
                                                    "changes": [{"node_id": story, "status": "kept",
                                                                 "expected_status_version": 0}]})
        self.assertEqual(status, 200, body)
        event = next(e for e in self.events() if e["kind"] == "status")
        self.assertEqual((event["data"]["reason"], event["data"]["verdict"]), ("Apertura più forte", "kept: hook migliore"))
        change = [{"node_id": story, "status": "discarded", "expected_status_version": 1}]
        for extra in ({"verdict": {"x": 1}}, {"verdict": "x" * 241}, {"reason": "x" * (LIMITS["note_chars"] + 1)}):
            status, body = self.post("/api/v3/status", {"session": self.session, "changes": change, **extra})
            self.assertEqual((status, body["code"]), (400, "invalid_argument"), extra)
        for node_id in ("a.b", "-x", "x" * 81):
            status, body = self.post("/api/v3/status", {"session": self.session, "changes": [
                {"node_id": node_id, "status": "kept", "expected_status_version": 0}]})
            self.assertEqual(body["code"], "invalid_argument", node_id)
        self.assertEqual(self.get(f"/api/v3/node?session={self.session}&node_id=a.b")[1]["code"], "invalid_argument")
        cut_items = [{"cut_id": "c1", "kind": "acoustic", "asset_id": self.a, "start_ms": 2700, "end_ms": 2900,
                      "reason": "pausa"}]
        status, body = self.propose("story", None, [self.story(cut_items=cut_items)])
        self.assertEqual((status, body["code"]), (400, "validation"))
        self.assertIn("cut_items", body["error"])

    def test_director_status_comes_from_the_project_grant(self):
        grant = {"session": self.session, "assets": [self.a, self.b], "text": True, "prepare": True,
                 "director": "full", "project": True}
        status, body = self.post("/api/library/grant-session", grant)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.tree()["director"], {"active": True, "last_seen_at": None, "open_requests": 0,
                                                   "covers_all_takes": True})
        with self.studio.lock:
            self.studio.access.touch()
        self.assertIsInstance(self.tree()["director"]["last_seen_at"], int)
        # A take added after the grant is not covered until Studio renews it.
        third = Path(self.tmp.name) / "terzo.mp4"
        _make_video(third, 2)
        self.import_take(third)
        tree = self.tree()
        self.assertEqual((tree["director"]["active"], tree["director"]["covers_all_takes"]), (True, False))
        self.assertEqual(self.tree(since_version=tree["tree_version"])["director"]["covers_all_takes"], False)
        status, body = self.post("/api/library/grant-session", {**grant, "assets": [t["asset_id"] for t in tree["takes"]]})
        self.assertEqual(status, 200, body)
        self.assertTrue(self.tree()["director"]["covers_all_takes"])
        self.post("/api/library/revoke-session", {})
        self.assertEqual((self.tree()["director"]["active"], self.tree()["director"]["covers_all_takes"]), (False, False))

    def test_director_over_mcp_and_author_in_studio_share_one_tree(self):
        from pausio.local_mcp import ProductionToolError, StudioClient, call_tool
        grant = {"session": self.session, "assets": [self.a, self.b], "text": True, "prepare": True,
                 "director": "full", "project": True}
        self.assertEqual(self.post("/api/library/grant-session", grant)[0], 200)
        client = StudioClient(self.port)
        scope = next(s["scope"] for s in call_tool("pausio_list_sessions", {}, client)["sessions"])

        def tool(name, **args):
            return call_tool(name, {"scope": scope, **args}, client)
        overview = tool("pausio_get_overview")
        self.assertEqual(overview["next_actions"][-1]["actor"], "director")
        self.assertEqual([t["label"] for t in overview["takes"]], ["Take 1", "Take 2"])
        dry = tool("pausio_propose", stage="story", parent_id=None, proposals=[self.story()], dry_run=True)
        self.assertEqual((dry["dry_run"], dry["created"]), (True, []))
        story = tool("pausio_propose", stage="story", parent_id=None, proposals=[self.story(recommended=True)])["created"][0]
        with self.assertRaises(ProductionToolError) as ctx:
            tool("pausio_propose", stage="cut", parent_id=story, proposals=[self.cut()])
        self.assertEqual(ctx.exception.payload["code"], "stage_order")
        request = next(r for r in self.keep(story)["requests"] if r["status"] == "open")
        overview = tool("pausio_get_overview")
        self.assertEqual([r["request_id"] for r in overview["requests"] if r["status"] == "open"], [request["request_id"]])
        self.assertEqual(overview["director"]["active"], True)
        self.assertIsInstance(overview["director"]["last_seen_at"], int)
        cut = tool("pausio_propose", stage="cut", parent_id=story, answers_request_id=request["request_id"],
                   proposals=[self.cut()])["created"][0]
        derived = tool("pausio_derive_proposal", node_ids=[cut], edit={
            "kind": "speed", "asset_id": self.a, "start_ms": 1900, "end_ms": 2700, "speed_pct": 150})["created"][0]
        tool("pausio_set_proposal_status", changes=[{"node_id": derived, "status": "discarded",
                                                     "expected_status_version": 0}], verdict="superata")
        detail = tool("pausio_get_proposal", node_id=cut, sections=["text", "joins", "metrics"])
        self.assertEqual(detail["sections"]["text"], "Ciao mondo oggi")
        nodes = self.nodes()
        self.assertEqual({(nodes[n]["origin"], nodes[n]["actor"]) for n in (story, cut, derived)}, {("director", "mcp")})
        self.assertEqual((nodes[cut]["answers_request_id"], nodes[derived]["derived_from"], nodes[derived]["status"]),
                         (request["request_id"], cut, "discarded"))
        answered = next(r for r in self.tree()["requests"] if r["request_id"] == request["request_id"])
        self.assertEqual((answered["status"], answered["answered_by"]), ("answered", [cut]))

    def test_requests_lifecycle_auto_request_and_answers(self):
        story = self.created("story", None, [self.story()])[0]
        tree = self.keep(story)
        auto = [r for r in tree["requests"] if r["status"] == "open"]
        self.assertEqual([(r["stage"], r["target_node_id"], r["kind"], r["note"]) for r in auto],
                         [("cut", story, "proposals", "")])
        message = auto[0]["chat_message"]
        for fragment in ("«Password manager»", "«Storia A»", "pausio_get_overview", auto[0]["request_id"]):
            self.assertIn(fragment, message)
        self.set_status(story, "proposed")
        self.keep(story)
        self.assertEqual(len([r for r in self.tree()["requests"] if r["status"] == "open"]), 1)
        status, body = self.post("/api/v3/requests", {"session": self.session, "stage": "story",
                                                      "target_node_id": story, "kind": "variant",
                                                      "note": "Più corto"}, origin=False)
        self.assertEqual((status, body["code"]), (403, "forbidden"))
        status, variant = self.post("/api/v3/requests", {"session": self.session, "stage": "story",
                                                         "target_node_id": story, "kind": "variant",
                                                         "note": "Più corto"})
        self.assertEqual(status, 200, variant)
        self.assertIn("nuova versione di «Storia A»", variant["chat_message"])
        self.assertIn("«Più corto»", variant["chat_message"])
        cases = (({"stage": "look", "target_node_id": story, "kind": "proposals", "note": ""}, "stage_order"),
                 ({"stage": "cut", "target_node_id": "missing", "kind": "proposals", "note": ""}, "not_found"),
                 ({"stage": "cut", "target_node_id": None, "kind": "variant", "note": ""}, "validation"),
                 ({"stage": "cut", "target_node_id": None, "kind": "proposals", "note": "x" * 1001}, "validation"),
                 ({"stage": "cut", "target_node_id": None, "kind": "other", "note": ""}, "invalid_argument"))
        for extra, code in cases:
            self.assertEqual(self.post("/api/v3/requests", {"session": self.session, **extra})[1]["code"], code, extra)
        status, listing = self.get(f"/api/v3/requests?session={self.session}&status=open")
        self.assertEqual({r["request_id"] for r in listing["requests"]}, {auto[0]["request_id"], variant["request_id"]})
        self.assertEqual(self.get(f"/api/v3/requests?session={self.session}&status=x")[1]["code"], "invalid_argument")
        # The Director answers; Pausio links the request to the new nodes.
        answer = service.propose(self.studio, {"session": self.session, "stage": "cut", "parent_id": story,
                                               "answers_request_id": auto[0]["request_id"],
                                               "proposals": [self.cut()]}, self.director)
        alt = service.propose(self.studio, {"session": self.session, "stage": "story", "parent_id": None,
                                            "answers_request_id": variant["request_id"],
                                            "proposals": [self.story(title="Più corta")]}, self.director)
        requests = {r["request_id"]: r for r in self.tree()["requests"]}
        self.assertEqual((requests[auto[0]["request_id"]]["status"], requests[auto[0]["request_id"]]["answered_by"]),
                         ("answered", answer["created"]))
        self.assertEqual(requests[variant["request_id"]]["answered_by"], alt["created"])
        self.assertEqual(self.nodes()[answer["created"][0]]["answers_request_id"], auto[0]["request_id"])
        with self.assertRaises(ProductionError) as ctx:
            service.propose(self.studio, {"session": self.session, "stage": "story", "parent_id": None,
                                          "answers_request_id": auto[0]["request_id"],
                                          "proposals": [self.story()]}, self.director)
        self.assertEqual(ctx.exception.details[0]["field"], "answers_request_id")
        status, manual = self.post("/api/v3/requests", {"session": self.session, "stage": "cut",
                                                        "target_node_id": None, "kind": "proposals", "note": "Altri"})
        status, cancelled = self.post("/api/v3/requests/cancel", {"session": self.session,
                                                                  "request_id": manual["request_id"]})
        self.assertEqual((status, cancelled["status"]), (200, "cancelled"))
        status, body = self.post("/api/v3/requests/cancel", {"session": self.session,
                                                             "request_id": manual["request_id"]})
        self.assertEqual((status, body["code"], body["latest"]["request"]["status"]), (409, "conflict", "cancelled"))
        status, body = self.propose("cut", story, [self.cut()], answers_request_id=manual["request_id"])
        self.assertEqual((status, body["details"][0]["field"]), (400, "answers_request_id"))
        # A Director keep never records requests on its own.
        open_before = self.tree()["director"]["open_requests"]
        service.set_status(self.studio, {"session": self.session, "changes": [
            {"node_id": answer["created"][0], "status": "kept", "expected_status_version": 0}]}, self.director)
        self.assertEqual(self.tree()["director"]["open_requests"], open_before)

    def test_director_cannot_use_human_only_functions_and_is_rate_limited(self):
        for name, args in (("undo", {"session": self.session, "expected_event_seq": 1}),
                           ("create_request", {"session": self.session, "stage": "story", "target_node_id": None,
                                               "kind": "proposals", "note": ""}),
                           ("cancel_request", {"session": self.session, "request_id": "rq"}),
                           ("create_project", {"title": "x"})):
            for fn in (getattr(service, name), getattr(ops, name)):
                with self.subTest(name=name, layer=fn.__module__), self.assertRaises(ProductionError) as ctx:
                    fn(self.studio, args, self.director)
                self.assertEqual(ctx.exception.code, "forbidden")
        with self.assertRaises(ProductionError) as ctx:
            service.get_tree(self.studio, {"session": "other"}, self.director)
        self.assertEqual(ctx.exception.code, "forbidden")
        story = service.propose(self.studio, {"session": self.session, "stage": "story",
                                              "proposals": [self.story()]}, self.director)["created"][0]
        cut_story = self.created("story", None, [self.story()])[0]
        self.keep(cut_story)
        cut = self.created("cut", cut_story, [self.cut()])[0]
        blind = FakeDirector(self.session, text=False)
        sections = ["text", "words", "cuts", "clips", "metrics", "joins"]
        hidden = service.get_node(self.studio, {"session": self.session, "node_id": cut, "sections": sections}, blind)
        self.assertNotIn("text", hidden["sections"])
        self.assertNotIn("words", hidden["sections"])
        self.assertTrue(all(c["text"] == "" for c in hidden["sections"]["cuts"]))
        self.assertEqual({j["status"] for j in hidden["sections"]["joins"]}, {"unknown"})
        shown = service.get_node(self.studio, {"session": self.session, "node_id": cut, "sections": sections},
                                 self.director)
        self.assertEqual(shown["sections"]["text"], "Ciao mondo oggi")
        self.assertEqual({j["status"] for j in shown["sections"]["joins"]}, {"ok"})
        self.assertEqual([w["output_ms"] for w in shown["sections"]["words"]], [100, 700, 1600])
        args = {"session": self.session, "changes": [{"node_id": story, "status": "proposed",
                                                      "expected_status_version": 0}]}
        limited = FakeDirector(self.session)
        for _ in range(ops.GUARD_PER_MINUTE["write"]):
            service.set_status(self.studio, args, limited)
        with self.assertRaises(ProductionError) as ctx:
            service.set_status(self.studio, args, limited)
        self.assertEqual((ctx.exception.code, ctx.exception.http_status), ("rate_limited", 429))
        service.set_status(self.studio, args, FakeDirector(self.session))   # budgets are per grant

    def test_technical_limits_are_enforced(self):
        def code(path, body):
            return self.post(path, {"session": self.session, **body})[1]["code"]
        many = [self.story()] * (LIMITS["proposals_per_call"] + 1)
        self.assertEqual(code("/api/v3/propose", {"stage": "story", "proposals": many}), "invalid_argument")
        clips = [{"asset_id": self.a, "start_ms": 0, "end_ms": 100, "reason": "r"}] * (LIMITS["clips_per_node"] + 1)
        self.assertEqual(code("/api/v3/propose", {"stage": "story", "proposals": [self.story(clips=clips)]}), "validation")
        top = LIMITS["clips_per_node"]
        heavy = self.story(clips=[{"asset_id": self.a, "start_ms": 0, "end_ms": 100, "reason": "😀" * 240}] * top,
                           exclusions=[{"asset_id": self.b, "start_ms": 0, "end_ms": 100, "reason": "😀" * 240}] * top,
                           assembled_text="😀" * 8000)
        status, body = self.propose("story", None, [heavy])
        self.assertEqual((status, body["details"][0]["field"]), (400, "proposal"))
        ids = self.chain()
        commands = [{"type": "caption.clear", "payload": {}}] * (LIMITS["commands_per_node"] + 1)
        self.assertEqual(code("/api/v3/propose", {"stage": "look", "parent_id": ids["cut"],
                                                  "proposals": [self.look(commands=commands)]}), "validation")
        self.assertEqual(code("/api/v3/propose", {"stage": "story", "proposals": [self.story(summary="x" * 241)]}),
                         "validation")
        changes = [{"node_id": f"n{i}", "status": "kept", "expected_status_version": 0}
                   for i in range(LIMITS["status_changes_per_call"] + 1)]
        self.assertEqual(code("/api/v3/status", {"changes": changes}), "invalid_argument")
        node_ids = [f"n{i}" for i in range(LIMITS["derive_nodes_per_call"] + 1)]
        self.assertEqual(code("/api/v3/derive", {"node_ids": node_ids, "edit": {"kind": "brand", "style_profile": "x"}}),
                         "invalid_argument")
        self.assertEqual(code("/api/v3/derive", {"node_ids": [ids["look"]], "edit": {"kind": "zoom"}}), "invalid_argument")
        self.assertEqual(code("/api/v3/derive", {"node_ids": [ids["look"]], "edit": {
            "kind": "commands", "mode": "append", "commands": commands}}), "invalid_argument")

    def test_undo_reverts_the_last_author_batch(self):
        # Proposed by the Director: only the author's keep below is undoable.
        story = service.propose(self.studio, {"session": self.session, "stage": "story",
                                              "proposals": [self.story()]}, self.director)["created"][0]
        self.assertIsNone(self.tree()["undo"])
        kept = self.keep(story)
        seq = kept["tree_version"]
        self.assertEqual(kept["undo"], {"event_seq": seq, "label": "Porta avanti “Storia A”"})
        status, body = self.post("/api/v3/undo", {"session": self.session, "expected_event_seq": seq}, origin=False)
        self.assertEqual((status, body["code"]), (403, "forbidden"))
        status, body = self.post("/api/v3/undo", {"session": self.session, "expected_event_seq": seq - 1})
        self.assertEqual((status, body["code"], body["latest"]["event_seq"]), (409, "stale_version", seq))
        status, tree = self.post("/api/v3/undo", {"session": self.session, "expected_event_seq": seq})
        self.assertEqual(status, 200, tree)
        nodes = {n["node_id"]: n for n in tree["nodes"]}
        self.assertEqual((nodes[story]["status"], nodes[story]["status_version"]), ("proposed", 2))
        self.assertEqual([r["status"] for r in tree["requests"]], ["cancelled"])
        status, body = self.post("/api/v3/undo", {"session": self.session, "expected_event_seq": seq})
        self.assertEqual((status, body["code"]), (404, "not_found"))
        self.keep(story)
        status, derived = self.post("/api/v3/derive", {"session": self.session, "node_ids": [story], "edit": {
            "kind": "cut_range", "asset_id": self.a, "start_ms": 1500, "end_ms": 1900, "cut_kind": "editorial"}})
        self.assertEqual(self.tree()["undo"], {"event_seq": derived["tree_version"], "label": "Modifica “Storia A”"})
        status, tree = self.post("/api/v3/undo", {"session": self.session,
                                                  "expected_event_seq": derived["tree_version"]})
        nodes = {n["node_id"]: n for n in tree["nodes"]}
        self.assertEqual((nodes[derived["created"][0]]["status"], nodes[story]["status"]), ("discarded", "kept"))
        cut = self.created("cut", story, [self.cut()])[0]
        kept_cut = self.keep(cut)
        service.set_status(self.studio, {"session": self.session, "changes": [
            {"node_id": cut, "status": "discarded", "expected_status_version": 1}]}, self.director)
        status, body = self.post("/api/v3/undo", {"session": self.session,
                                                  "expected_event_seq": kept_cut["tree_version"]})
        self.assertEqual((status, body["code"], body["latest"]["nodes"][0]["status"]), (409, "conflict", "discarded"))

    def test_node_sections(self):
        ids = self.chain()
        look = self.created("look", ids["cut"], [self.look(title="Didattico", visual_beats=[
            {"output_start_ms": 0, "duration_ms": 900, "kind": "titolo", "label": "Hook", "reason": "Apre."}])])[0]
        everything = ",".join(["text", "words", "clips", "cuts", "joins", "beats", "events", "timeline", "metrics",
                               "evidence", "preview"])
        status, detail = self.get(f"/api/v3/node?session={self.session}&node_id={ids['cut']}&sections={everything}")
        self.assertEqual(status, 200, detail)
        sections = detail["sections"]
        timeline = sections["timeline"]   # composed by track B on the v11 reducer
        self.assertEqual((timeline["duration_ms"], len(timeline["clips"])), (4300, 3))
        self.assertRegex(timeline["composed_digest"], "^[0-9a-f]{64}$")
        self.assertEqual(sections["text"], "Ciao mondo oggi")
        self.assertEqual([j["status"] for j in sections["joins"]], ["ok", "ok"])
        self.assertEqual([(c["start_ms"], c["end_ms"], c["kind"]) for c in sections["cuts"]], [(1500, 1900, "acoustic")])
        self.assertEqual(sections["preview"], {"status": "none"})
        self.assertEqual(sections["evidence"]["joins"]["ok"], 2)
        self.assertEqual((sections["beats"], sections["events"]), ([], []))
        status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [ids["cut"]], "edit": {
            "kind": "restore_cut", "cut_id": sections["cuts"][0]["cut_id"]}})
        self.assertEqual(self.nodes()[body["created"][0]]["metrics"]["pause_removed_ms"], 0)
        detail = self.get(f"/api/v3/node?session={self.session}&node_id={look}&sections=beats,words,clips")[1]
        self.assertEqual(detail["sections"]["beats"][0]["label"], "Hook")
        self.assertEqual(len(detail["sections"]["words"]), 3)
        self.assertEqual(self.get(f"/api/v3/node?session={self.session}&node_id={look}&sections=nope")[1]["code"],
                         "invalid_argument")
        self.assertEqual(self.get(f"/api/v3/node?session={self.session}&node_id=missing")[1]["code"], "not_found")

    def test_stage_command_rules_and_word_cuts(self):
        story = self.created("story", None, [self.story()])[0]
        self.keep(story)
        status, body = self.propose("cut", story, [self.cut(clips=[
            {"asset_id": self.a, "start_ms": 0, "end_ms": 1000, "reason": "Dentro «mondo»"}])])
        self.assertEqual((status, body["details"][0]["field"]), (400, "clips[0]"))
        tight = self.created("cut", story, [self.cut(clips=[
            {"asset_id": self.a, "start_ms": 0, "end_ms": 1430, "reason": "r"},
            {"asset_id": self.a, "start_ms": 1800, "end_ms": 2700, "reason": "r"}])])[0]
        node = self.nodes()[tight]
        self.assertEqual((node["metrics"]["risky_joins"], node["warnings"][0]["code"]), (1, "risky_joins"))
        bad = {"audio_commands": [{"type": "caption.clear", "payload": {}}]}
        self.assertEqual(self.propose("cut", story, [self.cut(**bad)])[1]["code"], "validation")
        status, body = self.propose("cut", story, [self.cut(audio_commands=[dict(MIXER, payload={})])])
        self.assertEqual((status, body["details"][0]["field"]), (400, "audio_commands[0]"))
        cut = self.created("cut", story, [self.cut(audio_commands=[MIXER])])[0]
        self.keep(cut)
        for command, fragment in (({"type": "clip.replace", "payload": {}}, "taglio"),
                                  ({"type": "audio.add", "payload": {}}, "Suono")):
            status, body = self.propose("look", cut, [self.look(commands=[command])])
            self.assertEqual(status, 400)
            self.assertIn(fragment, body["error"])
        look = self.created("look", cut, [self.look()])[0]
        self.keep(look)
        status, body = self.propose("sound", look, [self.sound(commands=[{"type": "caption.style", "payload": {}}])])
        self.assertEqual((status, body["code"]), (400, "validation"))

    def test_director_cannot_change_status_inside_an_approved_final(self):
        ids = self.chain()
        self.keep(ids["sound"])
        final = {"leaf_node_id": ids["sound"], "path": [ids[k] for k in ("story", "cut", "look", "sound")],
                 "title": "A", "duration_ms": 4300, "composed_digest": "d" * 64, "approved_digest": "d" * 64,
                 "approved_at": 1, "export": {"status": "none", "started_by": None}, "readiness": None}
        change = {"session": self.session, "changes": [{"node_id": ids["look"], "status": "discarded",
                                                        "expected_status_version": 1}]}
        with patch("pausio.production_finals.list_finals", return_value=[final]):
            with self.assertRaises(ProductionError) as ctx:
                service.set_status(self.studio, change, self.director)
            self.assertEqual(ctx.exception.code, "forbidden")
            self.assertEqual(self.nodes()[ids["look"]]["status"], "kept")
            self.set_status(ids["look"], "discarded")   # the author still can

    def test_project_caps_are_technical_limits(self):
        with patch.dict(LIMITS, {"nodes_per_project": 1}):
            story = self.created("story", None, [self.story()])[0]
            status, body = self.propose("story", None, [self.story()])
            self.assertEqual((status, body["details"][0]["field"]), (400, "proposals"))
            status, body = self.post("/api/v3/derive", {"session": self.session, "node_ids": [story], "edit": {
                "kind": "speed", "asset_id": self.a, "start_ms": 0, "end_ms": 1000, "speed_pct": 150}})
            self.assertEqual((status, body["details"][0]["field"]), (400, "node_ids"))
        with patch.dict(LIMITS, {"open_requests_per_project": 1}):
            request = {"session": self.session, "stage": "story", "target_node_id": None, "kind": "proposals",
                       "note": ""}
            self.assertEqual(self.post("/api/v3/requests", request)[0], 200)
            self.assertEqual(self.post("/api/v3/requests", request)[1]["code"], "validation")
            tree = self.keep(story)   # the auto-request is skipped at the cap, the keep still succeeds
            self.assertEqual(len(tree["requests"]), 1)

    def test_takes_report_preparation_and_errors(self):
        from pausio import library_jobs
        with MediaLibrary(self.library) as lib:
            library_jobs.save(lib, {"id": "0" * 32, "status": "running", "done": 1, "failed": 0, "reused": 0,
                                    "request": {"kind": "transcript", "session": self.session,
                                                "assets": [self.a, self.b], "model": "m", "language": "it"}})
            with library_jobs.lease(lib, self.session):
                running = {t["asset_id"]: t for t in self.tree()["takes"]}
        self.assertEqual((running[self.a]["preparing"], running[self.b]["preparing"]), (False, True))
        self.assertFalse(any(t["preparing"] for t in self.tree()["takes"]))   # lease gone: interrupted
        with self.studio.lock:
            self.studio.job = {"status": "done", "kind": "transcript", "session": self.session, "done": 2,
                               "total": 2, "error": None,
                               "results": [{"asset_id": self.b, "status": "error", "error": "ASR non disponibile."}]}
        takes = {t["asset_id"]: t for t in self.tree()["takes"]}
        self.assertEqual((takes[self.a]["error"], takes[self.b]["error"]), (None, "ASR non disponibile."))

    def test_director_dry_runs_have_their_own_budget(self):
        limited = FakeDirector(self.session)
        args = {"session": self.session, "stage": "story", "proposals": [self.story()], "dry_run": True}
        for _ in range(ops.GUARD_PER_MINUTE["validate"]):
            self.assertEqual(service.propose(self.studio, args, limited)["errors"], [])
        with self.assertRaises(ProductionError) as ctx:
            service.propose(self.studio, args, limited)
        self.assertEqual(ctx.exception.code, "rate_limited")
        self.assertEqual(self.node_count(), 0)
        written = service.propose(self.studio, dict(args, dry_run=False), limited)   # writes have their own budget
        self.assertEqual(len(written["created"]), 1)

    def test_only_propose_and_derive_create_nodes(self):
        writers = {name for name, fn in inspect.getmembers(ops, inspect.isfunction)
                   if fn.__module__ == ops.__name__ and "store.insert_node(" in inspect.getsource(fn)}
        self.assertEqual(writers, {"propose", "derive"})
        ids = self.chain()
        count = self.node_count()
        version = self.tree()["tree_version"]
        self.post("/api/v3/brief", {"session": self.session, "expected_tree_version": version,
                                    "brief": {"audience": "Tutti", "thesis": "Tesi."}})
        self.keep(ids["sound"])
        self.set_status(ids["look"], "discarded")
        self.post("/api/v3/requests", {"session": self.session, "stage": "story", "target_node_id": None,
                                       "kind": "proposals", "note": ""})
        self.get(f"/api/v3/node?session={self.session}&node_id={ids['cut']}&sections=cuts,joins")
        self.get(f"/api/v3/requests?session={self.session}")
        self.post("/api/v3/settings", {"session": self.session, "expected_tree_version": self.tree()["tree_version"],
                                       "settings": {"auto_requests": False}})
        self.assertEqual(self.node_count(), count)

    # ------------------------------------------------------- contract v3.1

    def test_author_no_sound_proposal_keep_undo_and_shared_digest(self):
        from pausio import production_render
        ids = self.chain()
        # A second look kept by the author: its sound step gets an auto-request.
        look = service.propose(self.studio, {"session": self.session, "stage": "look", "parent_id": ids["cut"],
                                             "proposals": [self.look(title="Didattico")]}, self.director)["created"][0]
        tree = self.keep(look)
        request = next(r for r in tree["requests"] if r["target_node_id"] == look and r["status"] == "open")
        no_sound = {"title": "Senza suoni aggiunti", "summary": "Solo la voce originale.",
                    "rationale": "Scelta dell'autore: solo la voce originale.", "tradeoffs": "",
                    "settings": {"music": None, "intensity": "off"}, "commands": []}
        for claim in ({"origin": "author"}, {"actor": "studio"}):
            self.assertEqual(self.propose("sound", look, [dict(no_sound, **claim)])[1]["code"], "validation")
        created = self.created("sound", look, [no_sound])
        nodes = self.nodes()
        node = nodes[created[0]]
        self.assertEqual((node["origin"], node["actor"], node["stage"], node["parent_id"], node["status"]),
                         ("author", "studio", "sound", look, "proposed"))
        self.assertEqual(node["metrics"], {"duration_ms": nodes[look]["metrics"]["duration_ms"],
                                           "intensity": "off", "has_music": False})
        tree = self.tree()
        propose_seq = tree["tree_version"]
        self.assertEqual(tree["undo"], {"event_seq": propose_seq, "label": "Aggiungi “Senza suoni aggiunti”"})
        answered = next(r for r in tree["requests"] if r["request_id"] == request["request_id"])
        self.assertEqual((answered["status"], answered["answered_by"]), ("answered", created))
        kept = self.keep(created[0])
        keep_seq = kept["tree_version"]
        self.assertEqual(kept["undo"], {"event_seq": keep_seq, "label": "Porta avanti “Senza suoni aggiunti”"})
        final = next(f for f in kept["finals"] if f["leaf_node_id"] == created[0])
        self.assertEqual(final["title"], "A · Naturale · Didattico · Senza suoni aggiunti")
        # Empty sound: the final composes to exactly its look's path (shared preview/render cache).
        with MediaLibrary(self.library) as lib:
            look_path = store.load_path(lib.db, self.session, look)
            self.assertEqual(final["composed_digest"],
                             production_render.compose(self.studio, lib, self.session, look_path).digest)
        # «Annulla»: the keep, then the proposal; the auto-request reopens.
        status, tree = self.post("/api/v3/undo", {"session": self.session, "expected_event_seq": keep_seq})
        self.assertEqual(status, 200, tree)
        self.assertEqual(tree["undo"]["event_seq"], propose_seq)
        status, tree = self.post("/api/v3/undo", {"session": self.session, "expected_event_seq": propose_seq})
        self.assertEqual(status, 200, tree)
        nodes = {n["node_id"]: n for n in tree["nodes"]}
        self.assertEqual(nodes[created[0]]["status"], "discarded")
        reopened = next(r for r in tree["requests"] if r["request_id"] == request["request_id"])
        self.assertEqual((reopened["status"], reopened["answered_by"]), ("open", []))
        self.assertNotIn(created[0], [f["leaf_node_id"] for f in tree["finals"]])
        self.assertEqual(tree["undo"]["label"], "Porta avanti “Didattico”")
        self.assertEqual(CONTRACT.check(CONTRACT.SCHEMA, tree), [])

    def test_undo_never_discards_a_proposal_kept_by_someone_else(self):
        story = self.created("story", None, [self.story()])[0]
        seq = self.tree()["tree_version"]
        service.set_status(self.studio, {"session": self.session, "changes": [
            {"node_id": story, "status": "kept", "expected_status_version": 0}]}, self.director)
        self.assertEqual(self.tree()["undo"]["event_seq"], seq)   # the Director's keep is not undoable
        status, body = self.post("/api/v3/undo", {"session": self.session, "expected_event_seq": seq})
        self.assertEqual((status, body["code"]), (409, "conflict"))
        self.assertEqual(self.nodes()[story]["status"], "kept")

    def test_settings_are_human_only_and_turn_off_auto_requests(self):
        version = self.tree()["tree_version"]
        body = {"session": self.session, "expected_tree_version": version, "settings": {"auto_requests": False}}
        status, payload = self.post("/api/v3/settings", body, origin=False)
        self.assertEqual((status, payload["code"]), (403, "forbidden"))
        with self.assertRaises(ProductionError) as ctx:
            service.save_settings(self.studio, body, self.director)
        self.assertEqual(ctx.exception.code, "forbidden")
        for bad in ({}, {"auto_requests": "no"}, {"auto_requests": 1}, {"other": True}, None, []):
            status, payload = self.post("/api/v3/settings", dict(body, settings=bad))
            self.assertEqual((status, payload["code"]), (400, "invalid_argument"), bad)
        status, payload = self.post("/api/v3/settings", dict(body, extra=1))
        self.assertEqual(payload["code"], "invalid_argument")
        status, payload = self.post("/api/v3/settings", dict(body, expected_tree_version=version + 5))
        self.assertEqual((status, payload["code"], payload["latest"]["tree_version"]), (409, "stale_version", version))
        status, tree = self.post("/api/v3/settings", body)
        self.assertEqual(status, 200, tree)
        self.assertEqual((tree["settings"], tree["tree_version"]), ({"auto_requests": False}, version + 1))
        self.assertIsNone(tree["undo"])   # settings are not an undoable tree action
        story = self.created("story", None, [self.story()])[0]
        tree = self.keep(story)
        self.assertEqual([r for r in tree["requests"] if r["status"] == "open"], [])
        status, tree = self.post("/api/v3/settings", {"session": self.session, "settings": {"auto_requests": True},
                                                      "expected_tree_version": tree["tree_version"]})
        self.assertTrue(tree["settings"]["auto_requests"])
        self.set_status(story, "proposed")
        tree = self.keep(story)
        self.assertEqual([(r["stage"], r["target_node_id"]) for r in tree["requests"] if r["status"] == "open"],
                         [("cut", story)])

    def _fake_asr(self):
        """Patches for the cached local ASR (MLX is never loaded or downloaded in tests)."""
        from pausio.media import probe
        calls = []

        def transcribe(source, *, model, language):
            calls.append((model, language))
            duration = probe(Path(source)).duration_ms
            return {"schema_version": 1, "source_duration_ms": duration, "provider": "pausio-local",
                    "backend": "mlx-whisper", "model": model, "language": language, "text": "Ciao",
                    "segments": [{"start_ms": 100, "end_ms": 600, "text": "Ciao",
                                  "words": [{"start_ms": 100, "end_ms": 600, "text": "Ciao"}]}],
                    "word_timestamps_available": True, "warnings": []}
        snapshot = self.root / "snapshot"
        patches = [patch("pausio.media_library._check_local_runtime"),
                   patch("pausio.media_library._local_model_directory", return_value=snapshot),
                   patch("pausio.media_library.transcribe_video_local", side_effect=transcribe)]
        return patches, calls

    def _wait_prepared(self, timeout: float = 90.0) -> dict:
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            tree = self.tree()
            if not tree["preparation"]["running"] and not any(t["preparing"] for t in tree["takes"]):
                return tree
            time.sleep(0.2)
        self.fail("preparation did not finish")

    def test_prepare_takes_runs_the_missing_kinds_one_after_the_other(self):
        patches, calls = self._fake_asr()
        mocks = []
        for item in patches:
            mocks.append(item.start())
            self.addCleanup(item.stop)
        model_dir = mocks[1]
        version = self.tree()["tree_version"]
        status, result = self.post("/api/v3/takes/prepare", {"session": self.session}, origin=False)
        self.assertEqual(status, 200, result)
        self.assertEqual(CONTRACT.check(CONTRACT.SCHEMA["$defs"]["PrepareResult"], result), [])
        self.assertTrue(result["started"])
        self.assertEqual([(s["kind"], sorted(s["asset_ids"])) for s in result["steps"]],
                         [("proxy", sorted([self.a, self.b])), ("transcript", [self.b]),
                          ("audio_qc", sorted([self.a, self.b]))])
        self.assertTrue(all(t["preparing"] for t in result["takes"]))
        self.assertTrue(result["preparation"]["running"])
        self.assertEqual(result["preparation"]["next"][-1], "audio_qc")
        # One chain per project: a second click while it runs is «busy».
        status, body = self.post("/api/v3/takes/prepare", {"session": self.session})
        self.assertEqual((status, body["code"]), (409, "busy"))
        tree = self._wait_prepared()
        self.assertEqual(tree["tree_version"], version)   # preparation never bumps the tree
        for take in tree["takes"]:
            self.assertEqual((take["prepared"], take["error"], take["preparing"]),
                             ({"proxy": True, "transcript": True, "audio_qc": True}, None, False), take["asset_id"])
        # Only take B needed ASR: default model from the offline cache, never a download.
        self.assertEqual(calls, [(str((self.root / "snapshot").resolve()), "it")])
        model_dir.assert_called_once_with("mlx-community/whisper-large-v3-turbo", allow_download=False)
        self.assertEqual(tree["preparation"], {"running": False, "kind": None, "done": 0, "total": 0,
                                               "next": [], "error": None})
        status, again = self.post("/api/v3/takes/prepare", {"session": self.session, "asset_ids": [self.a]})
        self.assertEqual((status, again["started"], again["steps"]), (200, False, []))

    def test_prepare_takes_keeps_step_errors_and_clears_interrupted_batches(self):
        from pausio import library_jobs
        from pausio.local_asr import LocalASRError
        with MediaLibrary(self.library) as lib:
            # A batch left "running" by a killed Studio (no lease) would block new batches.
            library_jobs.save(lib, {"id": "0" * 32, "status": "running", "done": 0, "failed": 0, "reused": 0,
                                    "request": {"kind": "transcript", "session": self.session, "assets": [self.b],
                                                "model": "m", "language": "it"}})
        with (patch("pausio.media_library._check_local_runtime"),
              patch("pausio.media_library._local_model_directory", side_effect=LocalASRError("no weights"))):
            status, result = self.post("/api/v3/takes/prepare", {"session": self.session, "asset_ids": [self.b],
                                                                 "kinds": ["transcript", "audio_qc"]})
            self.assertEqual(status, 200, result)
            self.assertEqual([s["kind"] for s in result["steps"]], ["transcript", "audio_qc"])
            tree = self._wait_prepared()
        take = {t["asset_id"]: t for t in tree["takes"]}[self.b]
        self.assertEqual((take["prepared"]["transcript"], take["prepared"]["audio_qc"]), (False, True))
        self.assertTrue(take["error"].startswith("Trascrizione non riuscita: ASR MLX locale non disponibile"), take)
        self.assertNotIn(str(self.root), json.dumps(tree))

    def test_prepare_takes_rejects_bad_arguments_busy_slot_and_unauthorized_directors(self):
        cases = (({"kinds": ["audio-qc"]}, "invalid_argument"), ({"kinds": []}, "invalid_argument"),
                 ({"kinds": ["proxy", "proxy"]}, "invalid_argument"), ({"kinds": "proxy"}, "invalid_argument"),
                 ({"asset_ids": []}, "invalid_argument"), ({"asset_ids": [self.a, self.a]}, "invalid_argument"),
                 ({"asset_ids": ["x"] * 33}, "invalid_argument"), ({"asset_ids": [7]}, "invalid_argument"),
                 ({"asset_ids": ["f" * 64]}, "not_found"), ({"assets": [self.a]}, "invalid_argument"),
                 ({"session": "missing"}, "not_found"), ({"session": "../x"}, "invalid_argument"))
        for extra, code in cases:
            status, body = self.post("/api/v3/takes/prepare", {"session": self.session, **extra})
            self.assertEqual(body.get("code"), code, extra)
        # The single job slot is taken: «busy», nothing queued.
        with self.studio.lock:
            self.studio.job = {"status": "running", "kind": "export", "session": self.session, "done": 0,
                               "total": 1, "error": None}
        status, body = self.post("/api/v3/takes/prepare", {"session": self.session})
        self.assertEqual((status, body["code"]), (409, "busy"))
        with self.studio.lock:
            self.studio.job = {"status": "idle", "kind": None, "done": 0, "total": 0, "error": None}
        self.assertFalse(self.tree()["preparation"]["running"])
        # Director: needs the grant's preparation consent and covered takes.
        with self.assertRaises(ProductionError) as ctx:
            service.prepare_takes(self.studio, {"session": self.session}, self.director)
        self.assertEqual(ctx.exception.code, "forbidden")
        limited = FakeDirector(self.session)
        limited.prepare, limited.assets = True, frozenset({self.a})
        with self.assertRaises(ProductionError) as ctx:
            service.prepare_takes(self.studio, {"session": self.session, "asset_ids": [self.b]}, limited)
        self.assertEqual(ctx.exception.code, "forbidden")
        other = FakeDirector("altro")
        other.prepare = True
        with self.assertRaises(ProductionError) as ctx:
            service.prepare_takes(self.studio, {"session": self.session}, other)
        self.assertEqual(ctx.exception.code, "forbidden")


if __name__ == "__main__":
    unittest.main()
