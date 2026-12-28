"""Run against an isolated, editable /library?session=...&variant=... test montage.

python tests/browser/production_style.py URL
Never use a reference project. Planning, quality, capture and analytics are read-only.
"""
import argparse
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


def exercise(page, screenshot_dir):
    panel = page.locator("#production-options")
    panel.locator(":scope > summary").click()
    panel.get_by_role("button", name="Carica stili").click()
    expect(panel.get_by_role("status")).to_have_text("Stili aggiornati.")
    panel.get_by_text("Stili salvati e acquisizione", exact=True).click()
    panel.get_by_role("button", name="Acquisisci stile").click()
    expect(panel.get_by_role("status")).to_contain_text("Stile acquisito")
    panel.get_by_text("Stili salvati e acquisizione", exact=True).click()
    panel.get_by_role("combobox", name="Formato", exact=True).select_option("demo")
    panel.get_by_role("button", name="Prepara piano").click()
    expect(panel.get_by_role("status")).to_contain_text("modifiche proposte")
    apply = panel.get_by_role("button", name="Applica piano")
    if apply.is_visible():
        expect(apply).to_be_disabled()
        panel.get_by_role("checkbox", name="Zoom", exact=True).check()
        expect(apply).to_be_enabled()
    for width in (320, 390, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        assert panel.evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
        panel.screenshot(path=screenshot_dir / f"production-{width}.png")
    panel.get_by_text("Mappa narrativa e suoni", exact=True).click()
    panel.get_by_label("Titolo superiore", exact=True).first.fill("Il punto")
    expect(apply).not_to_be_visible()
    panel.get_by_text("Mappa narrativa e suoni", exact=True).click()
    panel.get_by_role("combobox", name="Formato", exact=True).select_option("signal")
    expect(apply).not_to_be_visible()
    panel.get_by_role("button", name="Verifica qualità").click()
    expect(panel.get_by_role("status")).to_contain_text("Verifica della revisione")
    panel.get_by_text("Risultati dopo la pubblicazione", exact=True).click()
    panel.get_by_label("Visualizzazioni").fill("100")
    panel.get_by_label("Viste complete").fill("60")
    opt_in = panel.get_by_role("checkbox", name="Salva questi dati", exact=False)
    expect(opt_in).not_to_be_checked()
    with page.expect_request(lambda r: r.url.endswith("/api/library/production")) as request:
        panel.get_by_role("button", name="Analizza risultati").click()
    assert not request.value.post_data_json["data"].get("record")
    expect(panel.get_by_role("status")).to_contain_text("Suggerimenti")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--screenshots", type=Path, default=Path("artifacts"))
    args = parser.parse_args()
    parsed = urlparse(args.url)
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.path != "/library":
        parser.error("Use a local Studio library test montage.")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(args.url)
        exercise(page, args.screenshots)
        browser.close()
