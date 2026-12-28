"""Exercise the production drawer against an isolated synthetic Studio project."""
import tempfile
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Playwright required")
class ProductionBrowser(unittest.TestCase):
    def test_mobile_plan_review(self):
        from tests import test_production_service
        from production_style import exercise

        fixture = test_production_service.ProductionParity()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        before = fixture.http.frozen()
        with tempfile.TemporaryDirectory() as output, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto(f"http://{fixture.http.host}/library?session=shoot&variant=angle-a")
                exercise(page, Path(output))
                self.assertEqual(errors, [])
            finally:
                browser.close()
        self.assertEqual(before, fixture.http.frozen())
