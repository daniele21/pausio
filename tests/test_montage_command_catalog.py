"""D1 discovery: multi-take command descriptors replay through the real staging path.

Every example is staged with MontageAccess.handle -> SessionStudio.edit_tape ->
ProjectTape reducer on a synthetic tape (no FFmpeg, no library files). Schema
mutations (missing/unknown fields, out-of-range integers, bad enums) must be
rejected by that same path, so a descriptor cannot drift from the validators.
"""
from __future__ import annotations

import copy
import json
import re
import unittest
from collections import deque
from contextlib import contextmanager
from unittest.mock import Mock, patch

from pausio.local_mcp import MCPToolError, TOOLS, call_tool
from pausio.mcp_tool_catalog import (PAUSE_ANALYSIS_BRANCHES, capabilities_report, pause_analysis_branch,
                                     tools_fingerprint)
from pausio.media_library import LibraryError
from pausio.montage_access import MONTAGE_EDIT_TYPES, MontageAccess
from pausio.montage_command_catalog import (CAPABILITIES_PROTOCOL, COMMAND_TYPES, CONSENTS, DESCRIPTOR_PAGE_SIZE,
                                            EXAMPLE, REQUIREMENTS, CommandLookupError, descriptor, lookup)
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape
from pausio.studio_library import SessionStudio

A, B = EXAMPLE["take_a"], EXAMPLE["take_b"]
TAKES = {A: 10_000, B: 10_000}
REJECTED = (LibraryError, ProjectFormatError, ValueError, KeyError, TypeError)


class _Lib:
    @contextmanager
    def _write(self):
        yield

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @staticmethod
    def list_media(session):
        return []  # no cached transcript/audio-qc: speech integrity stays "unknown"

    @staticmethod
    def transcript(session, sha, key):
        if key != EXAMPLE["transcript"] or sha not in TAKES:
            raise LibraryError("Derived asset not found.")
        return {"segments": [{"start_ms": 1200, "end_ms": 3000, "text": "Ciao a tutti"}]}


class SyntheticStudio(SessionStudio):
    """Real edit_tape/start_job with in-memory sources instead of a MediaLibrary."""

    def __init__(self, base):
        super().__init__(None)
        self.base = base
        self.saved = []

    def library(self):
        return _Lib()

    def _tape(self, lib, session, variant):
        return self.base

    def _save(self, *args):
        self.saved.append(args)

    @staticmethod
    def _source(lib, session, asset):
        if asset not in TAKES:
            raise LibraryError("Asset not found.")
        return {"sha256": asset, "filename": "take.mp4", "duration_ms": TAKES[asset], "has_audio": True}

    @staticmethod
    def _check_sources(lib, session, tape, **kwargs):
        return None


class _Access:
    def __init__(self, *, text=True, composition=None, takes=frozenset(TAKES)):
        self.edit = self.prepare = True
        self.variant, self.session, self.scope = "angle-a", "shoot", "0" * 32
        self.text, self.director, self.asset_upload = text, None, False
        self.composition = frozenset({EXAMPLE["audio_asset"], EXAMPLE["image_asset"], EXAMPLE["video_asset"]}
                                     if composition is None else composition)
        self.takes = takes
        self.stages, self.starts = deque(), deque()

    def check(self, asset):
        if asset not in self.takes:
            raise LibraryError("Take non autorizzato.")

    def limit(self, queue, count):
        return None

    def summary(self):
        return {"active": True}


# The add example of each object kind builds the matching precondition.
_FIXTURE_FROM = {"captions": "caption.sources.set", "audio_clip": "audio.add", "image_overlay": "image.overlay.add",
                 "video_overlay": "video.overlay.add", "graphic_overlay": "graphic.overlay.add",
                 "scene_template": "scene.template.add", "video_transform": "video.transform.add",
                 "video_transition": "video.transition.add"}


def fixture(requires):
    studio = SyntheticStudio(None)
    tape = ProjectTape(MULTI_SOURCE_MEDIA)
    for clip_id, asset, start, end in ((EXAMPLE["clip_1"], A, 0, 4000), (EXAMPLE["clip_2"], B, 1000, 5000)):
        tape = studio.edit_tape(None, "shoot", tape, "clip.add",
                                {"asset_id": asset, "start_ms": start, "end_ms": end, "clip_id": clip_id})
    for need in requires:
        if need in _FIXTURE_FROM:
            kind = _FIXTURE_FROM[need]
            tape = studio.edit_tape(None, "shoot", tape, kind, descriptor(kind)["example"])
        elif need == "redo_available":
            tape = tape.undo()
    return tape


def stage(kind, payload, *, requires=None, access=None):
    base = fixture(descriptor(kind)["requires"] if requires is None else requires)
    studio = SyntheticStudio(base)
    montage = MontageAccess()
    # Staging also attaches the D2 validation report; its on-disk file presence
    # check needs a real MediaLibrary, which this in-memory stub does not model.
    with patch("pausio.montage_batch.missing_assets",
               return_value={"status": "checked", "check": "stub", "hash_verified": False, "assets": []}):
        result = montage.handle(access or _Access(), studio, "pausio_stage_montage_edits",
                                {"scope": "0" * 32, "variant": "angle-a", "revision": base.revision,
                                 "commands": [{"type": kind, "payload": copy.deepcopy(payload)}]})
    assert studio.saved == [] and result["applied"] is False
    return montage.pending["candidate"]


def schema_errors(schema, value, path="$"):
    """Small JSON-Schema subset used by the descriptors (no third-party dependency)."""
    kind = schema.get("type")
    checks = {"object": dict, "array": list, "string": str, "boolean": bool}
    if kind == "integer":
        if type(value) is not int:
            return [path + ": integer"]
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            return [path + ": bounds"]
        return []
    if kind in checks and not isinstance(value, checks[kind]):
        return [path + ": " + kind]
    if "enum" in schema and value not in schema["enum"]:
        return [path + ": enum"]
    errors = []
    if kind == "string":
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", len(value)):
            errors.append(path + ": length")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(path + ": pattern")
    if kind == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            errors.append(path + ": items")
        for i, item in enumerate(value):
            errors += schema_errors(schema["items"], item, f"{path}[{i}]")
    if kind == "object":
        props = schema.get("properties", {})
        errors += [f"{path}.{k}: required" for k in schema.get("required", []) if k not in value]
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in props:
                errors += schema_errors(props[key], item, f"{path}.{key}")
            elif extra is False:
                errors.append(f"{path}.{key}: unknown")
            elif isinstance(extra, dict):
                errors += schema_errors(extra, item, f"{path}.{key}")
    return errors


def _mutations(schema, example):
    """(label, payload, should_pass) derived from the declared schema."""
    def at(path, value):
        payload = copy.deepcopy(example)
        target = payload
        for key in path[:-1]:
            target = target[key]
        if value is _DROP:
            del target[path[-1]]
        else:
            target[path[-1]] = value
        return payload

    def walk(node, sample, path):
        if node.get("type") != "object" or not isinstance(sample, dict):
            return
        if node.get("additionalProperties") is False:
            yield ".".join(path) + "+unknown", at((*path, "unexpected_field"), 1), False
        for key, prop in node.get("properties", {}).items():
            if key not in sample:
                continue
            label = ".".join((*path, key))
            yield label + " dropped", at((*path, key), _DROP), key not in node["required"]
            if prop.get("type") == "integer":
                if "minimum" in prop:
                    yield label + " < min", at((*path, key), prop["minimum"] - 1), False
                if "maximum" in prop:
                    yield label + " > max", at((*path, key), prop["maximum"] + 1), False
                yield label + " as bool", at((*path, key), True), False
                # Non-time ranges (dB, percent, LUFS, px) are context-free:
                # both declared limits must be accepted, so bounds are not too loose.
                if prop.get("x-unit") != "ms" and "minimum" in prop and "maximum" in prop:
                    yield label + " = min", at((*path, key), prop["minimum"]), True
                    yield label + " = max", at((*path, key), prop["maximum"]), True
            if "enum" in prop and prop.get("type") == "string":
                yield label + " bad enum", at((*path, key), "__invalid__"), False
            if "pattern" in prop:
                yield label + " bad pattern", at((*path, key), "ZZ"), False
            if path == ():
                yield from walk(prop, sample[key], (key,))
    return list(walk(schema, example, ()))


_DROP = object()


class DescriptorCoverage(unittest.TestCase):
    def test_every_allowlisted_type_has_exactly_one_descriptor(self):
        self.assertEqual(len(MONTAGE_EDIT_TYPES), 45)
        self.assertSetEqual(set(COMMAND_TYPES), set(MONTAGE_EDIT_TYPES))
        for kind in COMMAND_TYPES:
            d = descriptor(kind)
            self.assertEqual(d["type"], kind)
            self.assertIn(d["clock"], {"source", "output", "asset", "none"})
            self.assertTrue(set(d["requires"]) <= set(REQUIREMENTS), kind)
            self.assertTrue(set(d["consent"]) <= set(CONSENTS), kind)
            self.assertEqual(d["payload"]["type"], "object")
            self.assertFalse(d["payload"]["additionalProperties"], kind)
            self.assertEqual(schema_errors(d["payload"], d["example"]), [], kind)

    def test_timestamp_fields_declare_unit_and_clock(self):
        def walk(node, kind, path):
            if node.get("type") == "integer" and path.endswith("_ms"):
                self.assertEqual(node.get("x-unit"), "ms", f"{kind} {path}")
                self.assertIn(node.get("x-clock"), {"source", "output", "asset", "none"}, f"{kind} {path}")
            for key, child in node.get("properties", {}).items():
                walk(child, kind, key)
            if "items" in node:
                walk(node["items"], kind, path)
        for kind in COMMAND_TYPES:
            walk(descriptor(kind)["payload"], kind, "")

    def test_descriptor_is_a_copy(self):
        descriptor("clip.add")["payload"]["properties"].clear()
        self.assertIn("asset_id", descriptor("clip.add")["payload"]["properties"])


class ExamplesReplayThroughRealStaging(unittest.TestCase):
    def test_c2_studio_and_mcp_resolve_the_same_profile(self):
        params = {"profile_id": "moltisanti_signature", "version": 1, "overrides": {}}
        agent = stage("style.profile.apply", params)
        human = SyntheticStudio(None).edit_tape(None, "shoot", fixture([]),
                                               "style.profile.apply", params)
        self.assertEqual(agent.view.caption_config, human.view.caption_config)
        self.assertEqual(agent.view.caption_config["behavior"], "compact_vivo")
        payload = descriptor("caption.sources.generate")["example"]
        payload.pop("style")
        self.assertEqual(stage("caption.sources.generate", payload).view.caption_style,
                         "compact_vivo")

    def test_each_example_stages_on_a_synthetic_tape(self):
        for kind in COMMAND_TYPES:
            with self.subTest(kind=kind):
                base = fixture(descriptor(kind)["requires"])
                candidate = stage(kind, descriptor(kind)["example"])
                self.assertGreater(candidate.revision, base.revision)
                # The candidate is a portable, replayable project.
                self.assertEqual(ProjectTape.from_dict(candidate.as_dict()).view, candidate.view)

    def test_schema_mutations_agree_with_reducer(self):
        checked = 0
        for kind in COMMAND_TYPES:
            d = descriptor(kind)
            for label, payload, should_pass in _mutations(d["payload"], d["example"]):
                with self.subTest(kind=kind, mutation=label):
                    if should_pass:
                        stage(kind, payload)
                    else:
                        with self.assertRaises(REJECTED):
                            stage(kind, payload)
                    checked += 1
        self.assertGreater(checked, 300)

    # Valid values for optional fields that minimal examples omit. A newly
    # declared optional field without an entry here fails, so descriptors
    # cannot advertise fields the reducer does not accept.
    OPTIONAL_SAMPLES = {
        ("audio.mixer.configure", "smart_mix"): dict(music_duck_db=9, effect_duck_db=3, accent_duck_db=4, threshold_db=-34, attack_ms=15, release_ms=350, level_match_db=4, ceiling_db=-2),
        ("clip.add", "clip_id"): EXAMPLE["new_clip"],
        ("audio.add", "clip.muted"): True, ("audio.add", "clip.fade_in_ms"): 200,
        ("audio.add", "clip.fade_out_ms"): 300, ("audio.add", "clip.source_start_ms"): 1000,
        ("audio.update", "bus"): "sfx", ("audio.update", "source_start_ms"): 500,
        ("audio.update", "fade_in_ms"): 100, ("audio.update", "fade_out_ms"): 100,
        ("audio.mixer.configure", "buses"): {b: {"gain_db": -3, "muted": False} for b in ("music", "riser", "sfx")},
        # Inside the verified silence between "Ciao" (ends 800) and "a" (starts 850).
        ("caption.split", "split_ms"): 820,
        # SP-03 opt-in caption keys (preset custom) and bounded style overrides.
        ("caption.configure", "config.behavior"): "kinetic", ("caption.configure", "config.emphasis_color"): "#FFCD65",
        ("caption.configure", "config.font_weight"): 600,
        **{("style.profile.apply", "overrides." + key): value for key, value in {
            "palette.primary": "#223344", "palette.secondary": "#556677", "palette.accent": "#FFCD65",
            "palette.text": "#F5F5F5", "palette.background": "#101010", "type.primary_family": "Avenir Next",
            "type.primary_weight": 700, "type.secondary_family": "Georgia", "type.secondary_weight": 400,
            "caption.behavior": "word_focus", "caption.treatment": "box", "caption.y_pct": 78,
            "graphics.anchor": "upper_left", "motion.duration_ms": 300,
            "density.max_graphics_per_minute": 1}.items()},
        # SP-04: explicit request for the SP-03 v1 token mapping (2 is the default).
        ("style.profile.apply", "graphics_mapping"): 1,
    }

    def test_every_optional_field_is_accepted_by_the_reducer(self):
        covered = 0
        for kind in COMMAND_TYPES:
            d = descriptor(kind)
            nodes = [((), d["payload"], d["example"])]
            nodes += [((key,), prop, d["example"][key]) for key, prop in d["payload"]["properties"].items()
                      if prop.get("type") == "object" and isinstance(d["example"].get(key), dict)]
            for path, node, sample in nodes:
                for key in set(node.get("properties", {})) - set(node.get("required", [])):
                    if key in sample:
                        continue
                    label = ".".join((*path, key))
                    with self.subTest(kind=kind, field=label):
                        self.assertIn((kind, label), self.OPTIONAL_SAMPLES, "undocumented optional field")
                        payload = copy.deepcopy(d["example"])
                        (payload[path[0]] if path else payload)[key] = self.OPTIONAL_SAMPLES[(kind, label)]
                        self.assertEqual(schema_errors(d["payload"], payload), [])
                        stage(kind, payload)
                        covered += 1
        self.assertEqual(covered, len(self.OPTIONAL_SAMPLES))

    def test_consent_requirements_are_enforced_exactly_as_declared(self):
        for kind in COMMAND_TYPES:
            d = descriptor(kind)
            with self.subTest(kind=kind, consent="text"):
                if "text" in d["consent"]:
                    with self.assertRaises(LibraryError):
                        stage(kind, d["example"], access=_Access(text=False))
                else:
                    stage(kind, d["example"], access=_Access(text=False))
            with self.subTest(kind=kind, consent="composition"):
                if "composition_asset" in d["consent"]:
                    with self.assertRaises(LibraryError):
                        stage(kind, d["example"], access=_Access(composition=frozenset()))
                elif kind != "audio.mixer.configure":
                    stage(kind, d["example"], access=_Access(composition=frozenset()))
            with self.subTest(kind=kind, consent="take"):
                if "take_in_grant" in d["consent"]:
                    with self.assertRaises(LibraryError):
                        stage(kind, d["example"], access=_Access(takes=frozenset({B})))
        mixer = descriptor("audio.mixer.configure")["example"]
        with self.assertRaises(LibraryError):
            stage("audio.mixer.configure", mixer, requires=("timeline_clips", "audio_clip"),
                  access=_Access(composition=frozenset()))
        # history_scope: undoing a graphic without text access is refused.
        with self.assertRaises(LibraryError):
            stage("history.undo", {}, requires=("timeline_clips", "graphic_overlay"), access=_Access(text=False))


class CapabilityDiscovery(unittest.TestCase):
    def test_default_report_is_bounded_versioned_and_private(self):
        report = call_tool("pausio_get_capabilities", {}, None)
        raw = json.dumps(report)
        self.assertLess(len(raw), 24 * 1024)
        self.assertEqual(report["protocol_version"], CAPABILITIES_PROTOCOL)
        self.assertEqual(report["tools_fingerprint"], tools_fingerprint())
        self.assertEqual(report["tool_count"], len(TOOLS))
        self.assertNotIn("command_descriptors", report)
        index = report["multi_take"]["command_discovery"]["index"]
        self.assertEqual([row["type"] for row in index], list(COMMAND_TYPES))
        self.assertTrue(all("caption" not in r["type"] or "text" in r["consent"] for r in index))
        # Flags are requirements, never claimed grant state.
        for flag in report["feature_flags"].values():
            self.assertEqual(set(flag), {"available", "requires"})
        self.assertIn("studio_grant.text", report["feature_flags"]["caption_edits"]["requires"])
        # Tool-backed flags must agree with the declared catalog.
        names = set(report["tool_names"])
        for flag, tool in (("dry_run_validation", "pausio_validate_montage_edits"),
                           ("publication_readiness", "pausio_get_montage_readiness"),
                           ("draft_comparison", "pausio_compare_montage_drafts"),
                           ("experiment_log", "pausio_record_montage_experiment")):
            self.assertEqual(report["feature_flags"][flag]["available"], tool in names, flag)
        self.assertFalse(report["feature_flags"]["final_approval_export"]["available"])
        for forbidden in ("/Users/", "granted\"", "session_id", "transcript\":"):
            self.assertNotIn(forbidden, raw)

    def test_fingerprint_tracks_declared_tools(self):
        before = tools_fingerprint()
        TOOLS.append({"name": "pausio_probe", "description": "", "inputSchema": {}})
        try:
            self.assertNotEqual(tools_fingerprint(), before)
        finally:
            TOOLS.pop()
        self.assertEqual(tools_fingerprint(), before)

    def test_paged_lookup_covers_each_type_once(self):
        seen, cursor, pages = [], "0", 0
        while cursor is not None:
            page = call_tool("pausio_get_capabilities", {"cursor": cursor}, None)
            self.assertLess(len(json.dumps(page)), 16 * 1024)
            self.assertLessEqual(len(page["command_descriptors"]), DESCRIPTOR_PAGE_SIZE)
            self.assertEqual(page["protocol_version"], CAPABILITIES_PROTOCOL)
            seen += [d["type"] for d in page["command_descriptors"]]
            cursor, pages = page["next_cursor"], pages + 1
        self.assertEqual(seen, list(COMMAND_TYPES))
        self.assertEqual(pages, (len(COMMAND_TYPES) + DESCRIPTOR_PAGE_SIZE - 1) // DESCRIPTOR_PAGE_SIZE)

    def test_lookup_by_type_and_fail_closed_errors(self):
        page = call_tool("pausio_get_capabilities", {"command_types": ["caption.correct", "clip.split"]}, None)
        self.assertEqual([d["type"] for d in page["command_descriptors"]], ["caption.correct", "clip.split"])
        self.assertIsNone(page["next_cursor"])
        self.assertIn("text", page["command_descriptors"][0]["consent"])
        for bad in ({"command_types": ["timeline.approve"]}, {"command_types": ["clip.add", "<script>"]},
                    {"command_types": []}, {"command_types": list(COMMAND_TYPES[:9])},
                    {"command_types": ["clip.add", "clip.add"]}, {"command_types": "clip.add"},
                    {"cursor": "3"}, {"cursor": "48"}, {"cursor": "-8"}, {"cursor": 0},
                    {"cursor": "0", "command_types": ["clip.add"]}, {"page": 1}):
            with self.subTest(bad=bad), self.assertRaises(MCPToolError) as ctx:
                call_tool("pausio_get_capabilities", bad, None)
            self.assertNotIn("<script>", str(ctx.exception))
        with self.assertRaises(CommandLookupError):
            descriptor("timeline.approve")
        with self.assertRaises(CommandLookupError):
            lookup({})

    def test_declared_lookup_schema_matches_handler(self):
        schema = next(t for t in TOOLS if t["name"] == "pausio_get_capabilities")["inputSchema"]
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["properties"]), {"command_types", "cursor"})
        self.assertSetEqual(set(schema["properties"]["command_types"]["items"]["enum"]), set(MONTAGE_EDIT_TYPES))
        self.assertEqual(schema["properties"]["command_types"]["maxItems"], 8)


class PauseAnalysisBranches(unittest.TestCase):
    CLIP = "2" * 32
    BASE = {"scope": "0" * 32, "variant": "angle-a", "revision": None}
    CASES = [
        ({"assets": [A]}, "benchmark"),
        ({"assets": [A, B]}, "benchmark"),
        ({"clip_id": CLIP}, "clip"),
        ({"clip_id": CLIP, "preset": "balanced"}, "clip"),
        ({"clip_id": CLIP, "preset": "compare", "engine": "webrtc", "level": 2}, "clip"),
        ({"clip_id": CLIP, "preset": "compare", "engine": "silero", "level": 50}, "clip"),
        ({}, None),
        ({"assets": [A], "clip_id": CLIP}, None),
        ({"assets": [A], "preset": "compare"}, None),
        ({"clip_id": CLIP, "engine": "webrtc"}, None),
        ({"clip_id": CLIP, "level": 1, "preset": "compare"}, None),
        ({"clip_id": CLIP, "engine": "webrtc", "level": 1}, None),
        ({"clip_id": CLIP, "preset": "natural", "engine": "webrtc", "level": 1}, None),
    ]

    def test_declared_flat_schema_lists_both_branches(self):
        schema = next(t for t in TOOLS if t["name"] == "pausio_analyze_montage_pauses")["inputSchema"]
        # Only scope is common to every branch: the v3 project grant's
        # project_benchmark takes no variant/revision (track D2).
        self.assertEqual(schema["required"], ["scope"])
        self.assertEqual(PAUSE_ANALYSIS_BRANCHES["project_benchmark"]["required"], ["scope", "assets"])
        for branch in PAUSE_ANALYSIS_BRANCHES.values():
            self.assertTrue(set(branch["properties"]) <= set(schema["properties"]))
            self.assertTrue(set(branch["required"]) <= set(schema["properties"]))
        self.assertNotIn("oneOf", schema)  # client compatibility; exclusivity is enforced server-side
        self.assertEqual(capabilities_report()["tool_argument_branches"]["pausio_analyze_montage_pauses"],
                         PAUSE_ANALYSIS_BRANCHES)

    def _handler_accepts(self, args):
        """Run the real MontageAccess handler and the real SessionStudio.start_job validation."""
        base = fixture(("timeline_clips",))
        studio = SyntheticStudio(base)
        args = {**args, "revision": base.revision}
        with patch("pausio.studio_library.threading.Thread", Mock()):
            try:
                result = MontageAccess().handle(_Access(), studio, "pausio_analyze_montage_pauses", args)
            except REJECTED:
                return None
        return "benchmark" if result["kind"] == "vad-benchmark" else "clip"

    def test_declaration_local_check_and_handler_agree(self):
        for extra, expected in self.CASES:
            args = {**self.BASE, "revision": 1, **extra}
            with self.subTest(args=extra):
                # Branch schema declaration
                declared = [name for name, s in PAUSE_ANALYSIS_BRANCHES.items()
                            if not schema_errors(s, args)
                            and all(k not in args or set(v) <= set(args) for k, v in s.get("dependentRequired", {}).items())
                            and ("engine" not in args or args.get("preset") == "compare")]
                self.assertEqual(declared, [expected] if expected else [])
                # Local MCP pre-check
                if expected:
                    self.assertEqual(pause_analysis_branch(args), expected)
                    studio = Mock()
                    call_tool("pausio_analyze_montage_pauses", args, studio)
                    self.assertEqual(studio.request.call_args.args[2]["arguments"], args)
                else:
                    with self.assertRaises(MCPToolError):
                        call_tool("pausio_analyze_montage_pauses", args, Mock())
                # Real Studio handler
                self.assertEqual(self._handler_accepts(args), expected)


if __name__ == "__main__":
    unittest.main()
