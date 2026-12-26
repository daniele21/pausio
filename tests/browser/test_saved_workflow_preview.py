"""Existing timelines without a narrative analysis must remain playable."""
import os
import unittest
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from playwright import sync_api as api


class WorkflowPreview(unittest.TestCase):
    def test_saved_cut_workflow(self):
        root = Path(__file__).resolve().parents[2] / "src/pausio/studio_static/workflow"
        with api.sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("PAUSIO_CHROMIUM_EXECUTABLE"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def serve(route):
                url = urlparse(route.request.url)
                if url.path.startswith("/workflow/"):
                    path = url.path.removeprefix("/workflow/") or "index.html"
                    return route.fulfill(path=root / path)
                if url.path == "/api/library/state":
                    name = parse_qs(url.query).get("variant", [""])[0]
                    return route.fulfill(json=dict(
                        sessions=[dict(id="demo", title="Demo", take_count=1)],
                        variants=["a", "b", "pending", "empty"], takes=[],
                        project=dict(revision=7, duration_ms=4200,
                                     style_profile=dict(profile_id='ibrida_avorio', version=1),
                                     clips=[] if name == "empty" else [{}],
                                     preview_ready=name in ("a", "b"))))
                if url.path == "/api/library/workflow-state":
                    return route.fulfill(json=dict(
                        session="demo", variant=route.request.post_data_json["variant"],
                        active_phase="content", brief={}, workflow_version=1,
                        phases={k: dict(status="locked", analysis=None, selection=None)
                                for k in ("content", "audio", "video", "review")}))
                route.fulfill(status=204)

            page.route("**/*", serve)
            page.set_default_timeout(3000)
            page.goto("http://localhost/workflow/?session=demo&variant=a")
            for name in ("a", "b"):
                if name == "b":
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.get_by_label("Variante", exact=True).select_option(name)
                video = page.get_by_label("Anteprima " + name, exact=True)
                video.wait_for()
                page.get_by_text("04 · Ibrida Avorio · C2 A", exact=True).wait_for()
                page.get_by_role("button", name="Rigenera anteprima").wait_for()
                assert video.get_attribute("controls") is not None
                assert parse_qs(urlparse(video.get_attribute("src")).query) == {
                    "session": ["demo"], "variant": [name], "kind": ["preview"],
                    "revision": ["7"]}
            page.get_by_label("Variante", exact=True).select_option("pending")
            page.get_by_role("button", name="Genera anteprima").wait_for()
            assert page.locator("video").count() == 0
            page.get_by_label("Variante", exact=True).select_option("empty")
            page.get_by_text("Nessuna proposta narrativa disponibile").wait_for()
            assert not errors
            browser.close()
