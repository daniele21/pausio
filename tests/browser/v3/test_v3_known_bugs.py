"""Product bugs found by the v3 end-to-end pass (track H), pinned as tests.

Each test describes the expected behaviour and is marked ``expectedFailure``
until the product is fixed (track H does not change product code). When a fix
lands the test reports an "unexpected success": drop the decorator then.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from v3_harness import (BROWSER_SKIP, UI_TIMEOUT_MS, LiveStudio, chromium_options, expect,  # noqa: E402
                        media_tools_missing, sync_playwright)
from pausio.local_mcp import MCPToolError  # noqa: E402


@unittest.skipIf(media_tools_missing() is not None, media_tools_missing() or "")
class DirectorExcerptObservation(LiveStudio):
    """BUG (high): the Director cannot look at or listen to a rendered excerpt.

    Playbook §3 / TOOL_CATALOG §11: render an excerpt with
    ``pausio_render_proposals(kind="excerpt", excerpt=W)`` then call
    ``pausio_get_proposal_frame`` / ``pausio_get_proposal_audio`` with the same
    ``excerpt=W``. ``production_access._rendered_media`` passes
    ``{"session", "node_id", "kind": "excerpt", "excerpt": W}`` to
    ``production_render.media_target``, which only accepts the keys
    ``session, kind, node_id, leaf_node_id, item_id`` and answers
    ``invalid_argument: Indica node_id oppure leaf_node_id.`` The unit test
    (tests/test_production_mcp.py) mocks ``media_target`` so the mismatch was
    never exercised end to end. The Director must fall back to a full preview
    render for every observation (4 renders/min budget).
    """

    def setUp(self) -> None:
        super().setUp()
        session = self.seed_project()
        d = self.director
        stories = d.propose_stories()
        self.keep(session, stories[0])
        self.cut = d.propose_cuts(stories[0])[0]
        self.window = d.excerpt_window(self.cut)
        d.render(self.cut, "excerpt", self.window)
        # The excerpt really exists and Studio serves it over HTTP.
        status, _ = self._head(f"/api/v3/media?session={session}&node_id={self.cut}&kind=excerpt")
        self.assertEqual(status, 200)

    def _head(self, path):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request("HEAD", path, headers={"Host": f"127.0.0.1:{self.port}"})
        response = conn.getresponse()
        response.read()
        conn.close()
        return response.status, response.headers

    @unittest.expectedFailure
    def test_frame_on_the_rendered_excerpt_window(self):
        at = self.window["duration_ms"] // 2
        frame = self.director.tool("pausio_get_proposal_frame", node_id=self.cut, at_ms=at, excerpt=self.window)
        self.assertEqual(frame["render"], "excerpt")
        self.assertEqual(frame["frames"][0]["mimeType"], "image/jpeg")

    @unittest.expectedFailure
    def test_audio_on_the_rendered_excerpt_window(self):
        audio = self.director.tool("pausio_get_proposal_audio", node_id=self.cut, start_ms=0,
                                   duration_ms=min(2000, self.window["duration_ms"]), excerpt=self.window)
        self.assertEqual(audio["render"], "excerpt")

    def test_the_failure_is_the_media_target_key_mismatch(self):
        """Pins the current symptom so the report stays accurate."""
        with self.assertRaisesRegex(MCPToolError, "invalid_argument: Indica node_id oppure leaf_node_id"):
            self.director.tool("pausio_get_proposal_frame", node_id=self.cut, at_ms=100, excerpt=self.window)


@unittest.skipIf(BROWSER_SKIP is not None, BROWSER_SKIP or "")
class StudioV3UiBugs(LiveStudio):
    def open(self, pw, session: str, step: str, *, node: str | None = None, size=(1440, 900)):
        """A page on /studio; the browser closes with the ``sync_playwright`` block."""
        browser = pw.chromium.launch(**chromium_options())
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        page.set_default_timeout(UI_TIMEOUT_MS)
        expect.set_options(timeout=UI_TIMEOUT_MS)
        page.goto(f"{self.base}/studio?project={session}&step={step}" + (f"&node={node}" if node else ""))
        return page

    @unittest.expectedFailure
    def test_detail_risky_join_count_matches_the_card(self):
        """BUG (low): L1 and L2 disagree on «raccordi a rischio».

        The server counts ``risky_joins`` = tight + clipped joins
        (production_render.py ~L708, proposal_metrics.py ~L178); the card shows
        no warning and the detail metric «N raccordi» has no «da ascoltare».
        The detail section header counts every join whose status is not ``ok``
        — including ``unknown`` («Tempi parola non disponibili qui») — as
        «a rischio» (studio_web/src/studio/features/detail/StageContent.tsx:43),
        while its own chip for ``unknown`` says «da verificare» in a neutral
        tone. Expected: the header uses the server's risky count (unknown joins
        shown separately as «da verificare»).
        """
        session = self.seed_project()
        d = self.director
        stories = d.propose_stories()
        self.keep(session, stories[0])
        cut = d.propose_cuts(stories[0])[0]
        detail = self.get(f"/api/v3/node?session={session}&node_id={cut}&sections=joins,metrics")
        statuses = [j["status"] for j in detail["sections"]["joins"]]
        self.assertIn("unknown", statuses, "precondition: a join without word timings")
        risky = detail["node"]["metrics"]["risky_joins"]
        with sync_playwright() as pw:
            page = self.open(pw, session, "cut", node=cut)
            sheet = page.get_by_role("dialog", name=re.compile("^Dettaglio: "))
            heading = sheet.get_by_role("heading", name=re.compile("Raccordi da ascoltare"))
            expect(heading).to_be_visible()
            text = heading.inner_text()
            page.screenshot(path=str(self.artifacts / "bug-risky-joins.png"))
        match = re.search(r"(\d+) a rischio", text)
        shown = int(match.group(1)) if match else 0
        self.assertEqual(shown, risky, f"detail says {text!r}, server risky_joins={risky}, joins={statuses}")

    @unittest.expectedFailure
    def test_toasts_never_cover_the_controls_of_an_open_dialog_on_mobile(self):
        """BUG (medium): at 320–390 px the toast stack (up to 3, 7 s each when
        they carry «Annulla») sits above modal dialogs and hides their content:
        the chips and note of «Chiedi al Director», and in Esporta the exact
        list of videos the author is confirming (see screenshots
        11-export-dialog-390x844.png / 06-ask-dialog-320x700.png). Expected: no
        toast covers a control of the open modal (e.g. toasts move above the
        dialog footer, collapse, or wait until the dialog closes).
        """
        session = self.seed_project()
        stories = self.director.propose_stories()
        with sync_playwright() as pw:
            page = self.open(pw, session, "story", size=(320, 700))
            expect(page.locator("article.ps-pcard")).to_have_count(len(stories))
            for i in range(len(stories)):
                page.locator("article.ps-pcard").nth(i).locator("button.ps-keep").click()
                expect(page.locator("article.ps-pcard").nth(i).locator("button.ps-keep")).to_have_attribute(
                    "aria-pressed", "true")
            expect(page.locator(".ps-toast").first).to_be_visible()
            toasts = page.locator(".ps-toast").count()
            page.get_by_role("button", name="Chiedi al Director…").first.click()
            dialog = page.get_by_role("dialog", name="Chiedi al Director")
            expect(dialog).to_be_visible()
            page.wait_for_timeout(400)  # let the open animation finish
            covered = dialog.evaluate("""(d) => {
                const out = [];
                for (const el of d.querySelectorAll('button, textarea, input, select')) {
                  const r = el.getBoundingClientRect();
                  if (!r.width || !r.height || r.bottom < 0 || r.top > innerHeight) continue;
                  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                  if (hit && !d.contains(hit)) out.push((el.innerText || el.getAttribute('aria-label') || el.tagName).trim());
                }
                return out;
            }""")
            page.screenshot(path=str(self.artifacts / "bug-toasts-over-dialog-320.png"))
        self.assertEqual(covered, [], f"dialog controls hidden by {toasts} toast(s): {covered}")


if __name__ == "__main__":
    unittest.main()
