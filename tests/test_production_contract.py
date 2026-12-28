"""Parity tests for the frozen production tree v3 contract (M0).

Python constants, JSON Schema, TypeScript mirror and the demo fixture used by
the Studio mock must agree. A drift here means one track changed the contract
without updating the others.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from pausio import production_contract as c

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas/pausio-production-tree-v3.schema.json").read_text())
TS = (ROOT / "studio_web/src/studio/api/v3.ts").read_text()
DEMO = json.loads((ROOT / "studio_web/src/studio/mock/demoProject.json").read_text())

ENUMS = {
    "STAGES": ("Stage", c.STAGES),
    "STEPS": ("Step", c.STEPS),
    "NODE_STATUSES": ("NodeStatus", c.NODE_STATUSES),
    "NODE_ORIGINS": ("Origin", c.NODE_ORIGINS),
    "ACTORS": ("Actor", c.ACTORS),
    "REQUEST_KINDS": ("RequestKind", c.REQUEST_KINDS),
    "REQUEST_STATUSES": ("RequestStatus", c.REQUEST_STATUSES),
    "COVERAGE_STATUSES": ("CoverageStatus", c.COVERAGE_STATUSES),
    "EDGE_STATUSES": ("EdgeStatus", c.EDGE_STATUSES),
    "WARNING_SEVERITIES": ("Severity", c.WARNING_SEVERITIES),
    "RENDER_KINDS": ("RenderKind", c.RENDER_KINDS),
    "QUEUE_KINDS": ("QueueKind", c.QUEUE_KINDS),
    "JOB_STATUSES": ("JobStatus", c.JOB_STATUSES),
    "EXPORT_STARTERS": ("ExportStarter", c.EXPORT_STARTERS),
    "DERIVE_KINDS": ("DeriveKind", c.DERIVE_KINDS),
    "NODE_SECTIONS": ("NodeSection", c.NODE_SECTIONS),
    "EVIDENCE_KINDS": ("EvidenceKind", c.EVIDENCE_KINDS),
    "ERROR_CODES": ("ErrorCode", c.ERROR_CODES),
    "PREPARE_KINDS": ("PrepareKind", c.PREPARE_KINDS),
}


def ts_array(name: str) -> tuple[str, ...]:
    match = re.search(rf"export const {name} = \[([^\]]*)\] as const;", TS)
    if not match:
        raise AssertionError(f"{name} missing in v3.ts")
    return tuple(re.findall(r"'([^']*)'", match.group(1)))


def check(schema: dict, value, path: str = "$") -> list[str]:
    """Validate the JSON Schema subset used by the v3 schema."""
    errors: list[str] = []
    if "$ref" in schema:
        name = schema["$ref"].removeprefix("#/$defs/")
        return check(SCHEMA["$defs"][name], value, path)
    if "anyOf" in schema:
        if all(check(option, value, path) for option in schema["anyOf"]):
            errors.append(f"{path}: no anyOf branch matches")
        return errors
    if "const" in schema and value != schema["const"]:
        return [f"{path}: expected const {schema['const']!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{path}: {value!r} not in enum"]
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{path}: expected object"]
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing {key}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    errors.append(f"{path}: unexpected {key}")
        for key, sub in props.items():
            if key in value:
                errors.extend(check(sub, value[key], f"{path}.{key}"))
    elif kind == "array":
        if not isinstance(value, list):
            return [f"{path}: expected array"]
        if len(value) > schema.get("maxItems", 10**9) or len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: array length {len(value)} out of bounds")
        for idx, item in enumerate(value):
            errors.extend(check(schema.get("items", {}), item, f"{path}[{idx}]"))
    elif kind == "string":
        if not isinstance(value, str):
            return [f"{path}: expected string"]
        if len(value) > schema.get("maxLength", 10**9):
            errors.append(f"{path}: string too long")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: pattern mismatch")
    elif kind == "integer":
        if type(value) is not int:
            return [f"{path}: expected integer"]
        if value < schema.get("minimum", -10**18) or value > schema.get("maximum", 10**18):
            errors.append(f"{path}: integer out of range")
    elif kind == "boolean" and type(value) is not bool:
        errors.append(f"{path}: expected boolean")
    elif kind == "null" and value is not None:
        errors.append(f"{path}: expected null")
    return errors


class ContractParity(unittest.TestCase):
    def test_enums_match_schema_and_typescript(self):
        for const_name, (def_name, values) in ENUMS.items():
            with self.subTest(const_name):
                self.assertEqual(tuple(SCHEMA["$defs"][def_name]["enum"]), values)
                self.assertEqual(ts_array(const_name), values)

    def test_stage_chain_is_consistent(self):
        self.assertEqual(c.PARENT_STAGE["story"], None)
        for parent, child in zip(c.STAGES, c.STAGES[1:]):
            self.assertEqual(c.PARENT_STAGE[child], parent)
            self.assertEqual(c.CHILD_STAGE[parent], child)
        self.assertEqual(c.CHILD_STAGE[c.LEAF_STAGE], None)
        self.assertIn("PARENT_STAGE: Record<Stage, Stage | null> = { story: null, cut: 'story', look: 'cut', sound: 'look' }", TS)

    def test_error_codes_have_http_status(self):
        self.assertEqual(set(c.ERROR_CODES), set(c.ERROR_HTTP_STATUS))
        err = c.ProductionError("stale_version", "Versione superata.", latest={"tree_version": 3})
        self.assertEqual(err.http_status, 409)
        self.assertEqual(err.to_dict(), {"error": "Versione superata.", "code": "stale_version", "latest": {"tree_version": 3}})
        with self.assertRaises(AssertionError):
            c.ProductionError("nope", "x")
        self.assertEqual(c.not_implemented("propose").http_status, 501)

    def test_pausio_never_authors_nodes(self):
        self.assertNotIn("pausio", c.NODE_ORIGINS)
        self.assertEqual(set(c.ACTORS), {"mcp", "studio"})

    def test_schema_limits_mirror_python(self):
        self.assertEqual(SCHEMA["limits"], c.LIMITS)

    def test_unchanged_body_carries_exactly_the_volatile_fields(self):
        unchanged = SCHEMA["$defs"]["UnchangedTree"]
        header = {"schema_version", "session", "tree_version", "unchanged"}
        self.assertEqual(set(unchanged["required"]), header | set(c.VOLATILE_FIELDS))
        self.assertEqual(set(unchanged["properties"]), header | set(c.VOLATILE_FIELDS))
        self.assertTrue(set(c.VOLATILE_FIELDS) <= set(SCHEMA["required"]))
        self.assertNotIn("unchanged", SCHEMA["properties"])
        for name in c.VOLATILE_FIELDS:
            self.assertEqual(unchanged["properties"][name], SCHEMA["properties"][name], name)
        self.assertEqual(ts_array("VOLATILE_FIELDS"), c.VOLATILE_FIELDS)

    def test_settings_mirror_python_defaults(self):
        settings = SCHEMA["$defs"]["Settings"]
        self.assertEqual(set(settings["properties"]), set(c.DEFAULT_SETTINGS))
        self.assertEqual(set(settings["required"]), set(c.DEFAULT_SETTINGS))
        self.assertEqual(check(settings, dict(c.DEFAULT_SETTINGS)), [])
        self.assertIn("export const DEFAULT_SETTINGS: Settings = { auto_requests: true };", TS)

    def test_new_shapes_validate(self):
        defs = SCHEMA["$defs"]
        self.assertEqual(check(defs["UndoTarget"], {"event_seq": 4, "label": "Porta avanti “Naturale”"}), [])
        self.assertNotEqual(check(defs["UndoTarget"], {"event_seq": 0, "label": "x"}), [])
        idle = {"running": False, "kind": None, "done": 0, "total": 0, "next": [], "error": None}
        self.assertEqual(check(defs["Preparation"], idle), [])
        self.assertNotEqual(check(defs["Preparation"], dict(idle, kind="audio-qc")), [])
        result = {"started": True, "steps": [{"kind": "transcript", "asset_ids": ["a"]}], "takes": [],
                  "preparation": dict(idle, running=True, kind="transcript", total=1)}
        self.assertEqual(check(defs["PrepareResult"], result), [])


class DemoFixture(unittest.TestCase):
    def test_demo_tree_matches_schema(self):
        self.assertEqual(check(SCHEMA, DEMO["tree"]), [])
        unchanged = {"schema_version": 3, "session": DEMO["tree"]["session"],
                     "tree_version": DEMO["tree"]["tree_version"], "unchanged": True,
                     **{k: DEMO["tree"][k] for k in c.VOLATILE_FIELDS}}
        self.assertEqual(check(SCHEMA["$defs"]["UnchangedTree"], unchanged), [])

    def test_demo_media_urls_carry_the_session(self):
        session = DEMO["tree"]["session"]
        urls = [n["preview"]["url"] for n in DEMO["tree"]["nodes"] if n["preview"].get("url")]
        urls += [d["sections"]["preview"]["url"] for d in DEMO["details"].values()
                 if (d.get("sections", {}).get("preview") or {}).get("url")]
        urls += [f["export"]["url"] for f in DEMO["tree"]["finals"] if f["export"].get("url")]
        self.assertTrue(urls)
        for url in urls:
            self.assertTrue(url.startswith("/api/v3/media?"), url)
            self.assertIn(f"session={session}", url)

    def test_demo_tree_respects_invariants(self):
        nodes = {n["node_id"]: n for n in DEMO["tree"]["nodes"]}
        for node in nodes.values():
            parent_stage = c.PARENT_STAGE[node["stage"]]
            if parent_stage is None:
                self.assertIsNone(node["parent_id"])
            else:
                parent = nodes[node["parent_id"]]
                self.assertEqual(parent["stage"], parent_stage)
                self.assertEqual(parent["status"], "kept", node["node_id"])
            self.assertIn(node["origin"], c.NODE_ORIGINS)
        for final in DEMO["tree"]["finals"]:
            chain = [nodes[x] for x in final["path"]]
            self.assertEqual([n["stage"] for n in chain], list(c.STAGES))
            self.assertEqual(final["leaf_node_id"], final["path"][-1])
            if final["export"]["status"] != "none":
                self.assertEqual(final["approved_digest"], final["composed_digest"])
        for request in DEMO["tree"]["requests"]:
            for node_id in request["answered_by"]:
                self.assertEqual(nodes[node_id]["answers_request_id"], request["request_id"])

    def test_demo_details_reference_known_nodes(self):
        nodes = {n["node_id"] for n in DEMO["tree"]["nodes"]}
        for node_id, detail in DEMO["details"].items():
            self.assertIn(node_id, nodes)
            self.assertEqual(detail["node"]["node_id"], node_id)
            self.assertEqual(check(SCHEMA["$defs"]["NodeLight"], detail["node"]), [])


if __name__ == "__main__":
    unittest.main()
