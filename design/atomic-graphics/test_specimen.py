"""Offline specimen visual/DOM checks, not production Studio or MCP tests."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import os

ROOT = Path(__file__).resolve().parent
P = ROOT / "Pausio-Atomic-Graphics.html"
with sync_playwright() as pw:
    options = {"executable_path": os.environ["CHROMIUM"]} if os.environ.get("CHROMIUM") else {}
    browser = pw.chromium.launch(**options)
    for width, height in [(1440,900),(1024,768),(390,844),(320,720)]:
        page = browser.new_page(viewport={"width":width,"height":height}, device_scale_factor=1)
        requests = []
        errors = []
        page.on("request", lambda request: requests.append(request.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(P.as_uri())
        page.wait_for_function("window.PausioAtoms")
        assert page.locator(".specimen").count()==17
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        assert page.evaluate("""() => [...document.querySelectorAll('.atom')].every(el=>el.getBoundingClientRect().width <= el.parentElement.clientWidth+1 && el.scrollWidth <= el.clientWidth+2)"""), width
        assert not errors, errors
        assert all(url.startswith("file:") for url in requests), requests
        assert page.evaluate("""() => {
            const a = PausioAtoms;
            const attack = '<img src=x onerror=alert(1)>';
            const n = a.atom('body',{text:attack});
            if(n.textContent!==attack || n.querySelector('img')) return false;
            const invalid = [
              () => a.atom('bad'), () => a.atom('heading',{text:'x'.repeat(45)}),
              () => a.atom('bar',{value:1.01}), () => a.atom('bar',{value:NaN}),
              () => a.atom('tag',{text:'Ok',markup:'<script>'}),
              () => a.atom('emphasis',{text:'abc',highlight:'z'}),
              () => a.atom('emphasis',{text:'a a',highlight:'a'})
            ];
            return invalid.every(f=>{try{f();return false}catch(e){return e instanceof TypeError}});
        }""")
        page.locator("#theme-light").click()
        assert page.locator(".stage[data-theme=light]").count()==17
        assert page.evaluate("""() => [...document.querySelectorAll('.stage')].every(el=>getComputedStyle(el).getPropertyValue('--accent').trim()==='#145bff')""")
        assert page.locator("#theme-light").get_attribute("aria-pressed")=="true"
        if width==1440: page.screenshot(path=str(ROOT/"light-preview.png"),full_page=True)
        page.locator("#theme-dark").click()
        assert page.locator(".stage[data-theme=dark]").count()==17
        assert page.evaluate("""() => [...document.querySelectorAll('.stage')].every(el=>getComputedStyle(el).getPropertyValue('--accent').trim()==='#6f9cff')""")
        page.locator("#replay").click()
        page.wait_for_timeout(450)
        assert page.evaluate("""() => [...document.querySelectorAll('.motion-target')].every(el=>getComputedStyle(el).opacity==='1')""")
        if width==1440:
            page.screenshot(path=str(ROOT/"Pausio-Atomic-Graphics.png"),full_page=True)
            page.screenshot(path=str(ROOT/"desktop-viewport.png"))
        if width==390: page.screenshot(path=str(ROOT/"mobile-viewport.png"))
        page.close()
        print(f"PASS {width}×{height}: 14 atoms and 3 motion modifiers; bounds, themes, no network, safety, deterministic motion")
    browser.close()
