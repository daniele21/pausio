import unittest

from pausio.brand_kit import KIT
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectTape
from pausio.scene_templates import catalog, compose_scene_events, validate_scene


def scenes():
    for spec in catalog():
        if spec["id"] in KIT:
            yield dict(id="c"*32, template=spec["id"], start_ms=0, accent="mint",
                       duration_ms=spec["recommended_duration_ms"],
                       content={f["key"]: f["default"] for f in spec["fields"]})


class AvorioKitTest(unittest.TestCase):
    def test_roundtrip(self):
        media = dict(sha256="a"*64, filename="test.mp4", duration_ms=5000, has_audio=True)
        tape = ProjectTape(MULTI_SOURCE_MEDIA).append(
            "clip.add", dict(clip_id="b"*32, source=media, start_ms=0, end_ms=5000))
        self.assertEqual(len(list(scenes())), 5)
        for scene in scenes():
            item = tape.append("scene.template.add", {"scene": scene})
            scene["content"]["title"] = "Dati locali"
            item = item.append("scene.template.update", {"scene": scene})
            restored = ProjectTape.from_dict(item.as_dict()).undo().redo()
            self.assertEqual(item.view, restored.view)
            ass = compose_scene_events(restored.view.scene_templates, 5000)
            self.assertIn("Dati locali", ass)
            if scene["template"] == "avorio_title_v1":
                self.assertIn(r"\move(", ass)
                self.assertNotIn("RIMBORSI", ass)
            self.assertFalse(item.append("scene.template.remove",
                                         {"scene_id": scene["id"]}).view.scene_templates)

    def test_bounds_and_text(self):
        for scene in scenes():
            scene["content"]["title"] = r"{\pos(0,0)}"
            self.assertNotIn(r"{\pos(0,0)}", compose_scene_events([scene], 5000))
            with self.assertRaises(ValueError):
                validate_scene(scene, 100)
            if "code" in scene["content"]:
                scene["content"]["code"] = "a\n"*5+"b"
                with self.assertRaises(ValueError):
                    validate_scene(scene, 5000)
            scene["content"]["title"] = "a"*100
            with self.assertRaises(ValueError):
                validate_scene(scene, 5000)
