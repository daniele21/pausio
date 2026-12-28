"""End-to-end quality of the production tree v3 (track H).

The whole v3 process the way the owner uses it: the author in Studio
(``/studio``, the built React app) and the AI Director over **the real MCP
bridge** (``pausio.local_mcp.call_tool`` + ``StudioClient``), driven by the
TEST-ONLY scripted Director in ``tests/fixtures/director_sim``. Real loopback
Studio, a TEMPORARY private library (``library_directory``; never the user's
library), real FFmpeg takes, real preparation, renders and exports. Only the
ASR model is replaced by an injected, source-hash-bound transcript cache (like
the other Studio tests) unless ``PAUSIO_E2E_REAL_ASR=1`` and MLX are available.

Run (macOS dev machine, cached Playwright browsers)::

    (cd studio_web && npm ci --ignore-scripts && npm run build)
    uv run --with "playwright==1.57.0" python -m unittest discover -s tests/browser/v3 -v

Screenshots and layout measurements go to ``$PAUSIO_UI_ARTIFACTS/v3`` (default
``<tmp>/pausio-v3-e2e``).
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from v3_harness import (BROWSER_SKIP, UI_TIMEOUT_MS, VIEWPORTS, LiveStudio, chromium_options,  # noqa: E402
                        expect, probe, real_asr, sync_playwright)
from director_sim import DirectorSim  # noqa: E402  (test-only fixture)
from pausio.local_mcp import MCPToolError, call_tool  # noqa: E402


@unittest.skipIf(BROWSER_SKIP is not None, BROWSER_SKIP or "")
class StudioV3EndToEnd(LiveStudio):
    """Author in Studio + Director over MCP on one real project."""

    def setUp(self) -> None:
        super().setUp()
        self.layout: list[dict] = []
        self.console_errors: list[str] = []

    def tearDown(self) -> None:
        (self.artifacts / f"layout-{self._testMethodName}.json").write_text(json.dumps(self.layout, indent=2))
        super().tearDown()

    @classmethod
    def tearDownClass(cls) -> None:
        super().tearDownClass()
        print(f"\n[v3 e2e] screenshots and layout report: {cls.artifacts}", file=sys.stderr)

    # ------------------------------------------------------------ browser helpers

    def shot(self, page, name: str) -> Path:
        path = self.artifacts / f"{name}.png"
        page.screenshot(path=str(path), full_page=False)
        return path

    def assert_focus_trapped(self, page, presses: int = 14) -> None:
        """Tab / Shift+Tab never leave the open modal dialog."""
        dialog = page.locator("[role=dialog][aria-modal=true]").last
        expect(dialog).to_be_visible()
        for key in ["Tab"] * presses + ["Shift+Tab"] * presses:
            page.keyboard.press(key)
            inside = dialog.evaluate("(d) => d.contains(document.activeElement)")
            self.assertTrue(inside, f"focus escaped the dialog after {key}: "
                                    f"{page.evaluate('document.activeElement && document.activeElement.outerHTML.slice(0, 120)')}")

    def audit(self, page, name: str, *, cta: str | None = ".ps-actionbar",
              dialog: bool = False) -> None:
        """Layout at the four target viewports, then back to 1440×900."""
        for width, height in VIEWPORTS:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(250)
            page.evaluate("window.scrollTo(0, 0)")
            metrics = page.evaluate("""() => {
                const doc = document.documentElement;
                const header = document.querySelector('.ps-header');
                const hb = header ? header.getBoundingClientRect() : null;
                const wide = [];
                for (const el of document.querySelectorAll('body *')) {
                  const r = el.getBoundingClientRect();
                  if (r.width > 0 && r.right > window.innerWidth + 1 && getComputedStyle(el).position !== 'fixed') {
                    let clipped = false;
                    for (let p = el.parentElement; p; p = p.parentElement) {
                      const o = getComputedStyle(p).overflowX;
                      if (o === 'hidden' || o === 'auto' || o === 'scroll' || o === 'clip') {
                        if (p.getBoundingClientRect().right <= window.innerWidth + 1) { clipped = true; break; }
                      }
                    }
                    if (!clipped) wide.push((el.className && el.className.baseVal === undefined ? el.className : el.tagName) + '');
                  }
                }
                return {scrollWidth: doc.scrollWidth, innerWidth: window.innerWidth,
                        scrollHeight: doc.scrollHeight, header: hb && {top: hb.top, bottom: hb.bottom, height: hb.height},
                        overflowing: wide.slice(0, 8)};
            }""")
            entry = {"screen": name, "viewport": [width, height], **metrics}
            self.assertLessEqual(metrics["scrollWidth"], width + 1, f"{name} @{width}: horizontal overflow {metrics}")
            if not dialog:
                self.assertIsNotNone(metrics["header"], f"{name} @{width}: no header")
                self.assertGreaterEqual(metrics["header"]["top"], 0)
                self.assertLessEqual(metrics["header"]["bottom"], height)
            if cta and not dialog:
                bar = page.locator(cta).first
                box = bar.bounding_box()
                self.assertIsNotNone(box, f"{name} @{width}: primary CTA bar missing")
                self.assertGreaterEqual(box["y"], 0, f"{name} @{width}: CTA above viewport")
                self.assertLessEqual(box["y"] + box["height"], height + 1, f"{name} @{width}: CTA below the fold {box}")
                primary = bar.locator(".ps-btn--primary").first
                pbox = primary.bounding_box()
                self.assertIsNotNone(pbox)
                self.assertLessEqual(pbox["x"] + pbox["width"], width + 1, f"{name} @{width}: CTA clipped {pbox}")
                entry["cta"] = box
                # Long step: scroll to the middle, header and CTA stay visible (sticky).
                if metrics["scrollHeight"] > height * 1.3:
                    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight / 2)")
                    page.wait_for_timeout(100)
                    hb = page.locator(".ps-header").bounding_box()
                    box2 = bar.bounding_box()
                    entry["scrolled"] = {"header": hb, "cta": box2}
                    self.assertTrue(hb and hb["y"] >= -1 and hb["y"] < 5, f"{name} @{width}: header not sticky {hb}")
                    self.assertTrue(box2 and box2["y"] + box2["height"] <= height + 1, f"{name} @{width}: CTA not sticky {box2}")
                    page.evaluate("window.scrollTo(0, 0)")
            if dialog:
                dbox = page.locator("[role=dialog][aria-modal=true]").last.bounding_box()
                entry["dialog"] = dbox
                self.assertIsNotNone(dbox)
                self.assertLessEqual(dbox["x"] + dbox["width"], width + 1, f"{name} @{width}: dialog wider than viewport")
                self.assertGreaterEqual(dbox["x"], -1)
            self.layout.append(entry)
            self.shot(page, f"{name}-{width}x{height}")
        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(150)

    def card(self, page, title: str):
        return page.locator("article.ps-pcard", has=page.get_by_role("button", name=title, exact=True))

    def wait_cards(self, page, count: int, timeout: int = UI_TIMEOUT_MS):
        expect(page.locator("article.ps-pcard")).to_have_count(count, timeout=timeout)

    # ------------------------------------------------------------ the flow

    def test_full_v3_flow_author_in_studio_director_over_mcp(self):
        d = self.director
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**chromium_options())
            context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True,
                                          permissions=["clipboard-read", "clipboard-write"], base_url=self.base)
            page = context.new_page()
            page.set_default_timeout(UI_TIMEOUT_MS)
            expect.set_options(timeout=UI_TIMEOUT_MS)
            page.on("pageerror", lambda e: self.console_errors.append(f"pageerror: {e}"))
            page.on("console", lambda m: m.type == "error" and self.console_errors.append(f"console: {m.text}"))
            try:
                self._flow(page, d)
            except BaseException:
                self.shot(page, "FAILURE")
                raise
            finally:
                context.close()
                browser.close()
        self.assertEqual([e for e in self.console_errors if "Failed to load resource" not in e], [],
                         "browser console errors")

    def _flow(self, page, d: DirectorSim) -> None:  # noqa: C901 - one scripted story, step by step
        # ---- Home: create the project in the UI --------------------------------------------
        page.goto("/studio")
        expect(page.get_by_role("heading", name="Progetti")).to_be_visible()
        page.get_by_label("Nuovo progetto").fill("Password manager")
        page.get_by_role("button", name="Crea").click()
        page.wait_for_url("**project=*")
        session = page.evaluate("new URLSearchParams(location.search).get('project')")
        self.assertTrue(session)
        # Marker: proves later that Director proposals arrive by polling, never by reload.
        page.evaluate("window.__pausioNoReload = 'still-here'")
        expect(page.get_by_role("heading", name="Il materiale è pronto?")).to_be_visible()

        # ---- Girato: import three real FFmpeg takes through the file input ----------------
        page.locator("input[type=file]").set_input_files([str(p) for p in self.takes.values()])
        expect(page.locator("li.ps-take")).to_have_count(3, timeout=60_000)
        if not real_asr():
            self.inject_transcripts(session)
        # One click prepares what is missing (proxy → transcript → audio QC) on the real library batches.
        page.get_by_role("button", name="Prepara tutto").click()
        expect(page.get_by_text("Tutto pronto per le storie.")).to_be_visible(timeout=180_000)
        takes = self.tree(session)["takes"]
        self.assertEqual(len(takes), 3)
        for take in takes:
            self.assertEqual(take["prepared"], {"proxy": True, "transcript": True, "audio_qc": True}, take)
            self.assertIsNone(take["error"])

        # ---- Brief in the UI --------------------------------------------------------------
        page.get_by_label("A chi parli").fill("Professionisti che riciclano le password")
        page.get_by_label("Cosa deve capire").fill("Un password manager fa risparmiare tempo")
        page.get_by_label("Durata in secondi").fill("30")
        page.get_by_role("button", name="Salva il brief").click()
        expect(page.locator(".ps-brief__state")).to_have_text("Brief salvato")
        self.assertEqual(self.tree(session)["brief"]["audience"], "Professionisti che riciclano le password")

        # ---- Director grant: automatic on loopback, covers every take ----------------------
        grant = self.wait_until(lambda: (g := self.project_grant(session)) and g["count"] == 3 and g, 30,
                                "the automatic project grant")
        self.assertTrue(grant["full_director"])
        d.connect()
        self.assertTrue(self.tree(session)["director"]["covers_all_takes"])
        self.audit(page, "01-girato")

        # ---- Storie: the Director proposes, polling shows them without reload --------------
        page.get_by_role("button", name="Continua alle Storie").click()
        expect(page.get_by_role("heading", name="Quale storia raccontiamo?")).to_be_visible()
        overview = d.overview()
        self.assertEqual(overview["brief"]["thesis"], "Un password manager fa risparmiare tempo")
        self.assertTrue(any(a["actor"] == "director" and a["step"] == "story" for a in overview["next_actions"]))
        stories = d.propose_stories()
        self.assertGreaterEqual(len(stories), 2)
        toast = page.locator(".ps-toast", has_text="nuove proposte dall'AI Director")
        expect(toast).to_be_visible(timeout=25_000)
        self.wait_cards(page, len(stories))
        self.assertEqual(page.evaluate("window.__pausioNoReload"), "still-here")
        coverage = {c["asset_id"]: c["status"] for c in self.tree(session)["coverage"]}
        self.assertEqual(set(coverage.values()), {"included"}, coverage)
        self.audit(page, "02-storie")

        # Keep story 1 with the keyboard (J focuses the first card, Space keeps it).
        page.locator("body").click(position={"x": 5, "y": 300})
        page.keyboard.press("j")
        expect(page.locator("article.ps-pcard").first).to_be_focused()
        page.keyboard.press(" ")
        expect(page.locator("article.ps-pcard").first.locator("button.ps-keep")).to_have_attribute("aria-pressed", "true")
        self.wait_until(lambda: self.node(session, stories[0])["status"] == "kept", 10, "story 1 kept")
        # Keep story 2 with a click, undo it from the toast, keep it again.
        second = page.locator("article.ps-pcard").nth(1)
        second.locator("button.ps-keep").click()
        self.wait_until(lambda: self.node(session, stories[1])["status"] == "kept", 10, "story 2 kept")
        title_b = self.node(session, stories[1])["title"]
        undo = page.locator(".ps-toast", has_text=f"Portata avanti: {title_b}").get_by_role("button", name="Annulla")
        expect(undo).to_be_visible()
        undo.click()
        expect(page.locator(".ps-toast", has_text=f"Annullato: Porta avanti")).to_be_visible()
        self.wait_until(lambda: self.node(session, stories[1])["status"] == "proposed", 10, "undo of story 2")
        expect(second.locator("button.ps-keep")).to_have_attribute("aria-pressed", "false")
        second.locator("button.ps-keep").click()
        self.wait_until(lambda: self.node(session, stories[1])["status"] == "kept", 10, "story 2 kept again")
        self.assertEqual(self.node(session, stories[0])["status"], "kept")
        # Keeping recorded the next-step requests for the Director (auto requests on).
        open_cut = [r for r in d.open_requests() if r["stage"] == "cut"]
        self.assertEqual(sorted(r["target_node_id"] for r in open_cut), sorted(stories[:2]))
        # The Director can never undo or create requests (no tool exists).
        with self.assertRaises(MCPToolError):
            call_tool("pausio_undo", {"scope": d.scope, "expected_event_seq": 1}, self.client)

        # ---- Tagli: two rhythms per kept story ---------------------------------------------
        page.get_by_role("button", name="Continua ai Tagli (2)").click()
        expect(page.get_by_role("heading", name="Che ritmo diamo a ogni storia?")).to_be_visible()
        cuts_a = d.propose_cuts(stories[0])
        cuts_b = d.propose_cuts(stories[1])
        self.wait_cards(page, 4, timeout=25_000)
        self.assertEqual([r for r in d.open_requests() if r["stage"] == "cut"], [],
                         "Director proposals close the auto-requests of their path")
        obs = d.observe(cuts_a[0])
        self.assertEqual(obs["frame"]["frames"][0]["mimeType"], "image/jpeg")
        self.assertEqual(obs["audio"]["mimeType"], "audio/wav")
        self.assertLess(obs["audio"]["levels"]["peak_dbfs"], 0)
        self.audit(page, "03-tagli")

        # Detail (L2): open, play, compare.
        self.card(page, "Naturale").first.get_by_role("button", name="Naturale", exact=True).click()
        sheet = page.get_by_role("dialog", name="Dettaglio: Naturale")
        expect(sheet).to_be_visible()
        self.assertIn("node=", page.url)
        # The Director already rendered the full preview while observing (fallback): it is reused.
        video = sheet.locator("video.ps-player__video")
        fallback = sheet.get_by_role("link", name="Scarica il file per guardarlo")
        if sheet.get_by_role("button", name="Crea anteprima").count():
            sheet.get_by_role("button", name="Crea anteprima").click()
        expect(video.or_(fallback)).to_be_visible(timeout=120_000)
        can_play = page.evaluate("""document.createElement('video').canPlayType('video/mp4; codecs="avc1.42E01E, mp4a.40.2"')""")
        if can_play:
            video.evaluate("v => { v.muted = true; return v.play(); }")
            page.wait_for_function("() => document.querySelector('video.ps-player__video').currentTime > 0.2", timeout=15_000)
        else:
            # Headless Chromium without proprietary codecs: the honest fallback must show, and the
            # media URL must really serve the rendered MP4 (Range supported).
            expect(fallback).to_be_visible(timeout=15_000)
            href = fallback.get_attribute("href")
            status = page.evaluate("async (u) => (await fetch(u, {headers: {Range: 'bytes=0-15'}})).status", href)
            self.assertEqual(status, 206)
        self.shot(page, "04-detail-player")
        compare = sheet.get_by_role("combobox", name="Confronta con…")
        compare.select_option(label="Serrato")
        expect(sheet.locator("table.ps-compare__table")).to_be_visible(timeout=20_000)
        expect(sheet.locator("table.ps-compare__table")).to_contain_text("Durata")
        self.assert_focus_trapped(page)
        self.audit(page, "05-detail-compare", cta=None, dialog=True)

        # «Chiedi al Director»: a variant request + the chat message for the chat.
        sheet.get_by_role("button", name="Chiedi una nuova versione al Director").click()
        ask = page.get_by_role("dialog", name="Chiedi al Director")
        expect(ask).to_be_visible()
        expect(ask.get_by_label("Indicazioni")).to_be_focused()
        self.assert_focus_trapped(page)
        self.audit(page, "06-ask-dialog", cta=None, dialog=True)
        ask.get_by_label("Indicazioni").fill("Più corto")
        ask.get_by_role("button", name="Più sobrio").click()
        ask.get_by_role("button", name="Invia richiesta").click()
        request = self.wait_until(lambda: [r for r in d.open_requests() if r["kind"] == "variant"], 10, "variant request")[0]
        self.assertEqual(request["target_node_id"], cuts_a[0])
        self.assertIn("Più corto", request["note"])
        self.assertIn("Più sobrio", request["note"])
        self.assertTrue(request["chat_message"])
        manual = page.get_by_role("dialog", name="Richiesta inviata")
        if manual.count():
            copied = manual.locator("textarea").input_value()
            manual.get_by_role("button", name="Fatto").click()
        else:
            expect(page.locator(".ps-toast", has_text="Messaggio copiato")).to_be_visible()
            copied = page.evaluate("navigator.clipboard.readText()")
        self.assertEqual(copied, request["chat_message"])

        # «Modifica…»: derive a cut by removing one real word (the original never changes).
        before = self.node(session, cuts_a[0])
        sheet.get_by_role("button", name="Modifica…").click()
        editor = page.get_by_role("dialog", name="Modifica “Naturale”")
        expect(editor).to_be_visible()
        word = editor.get_by_role("option", name="parliamo", exact=False).first
        word.click()
        editor.get_by_role("button", name="Taglia", exact=True).click()
        create = editor.get_by_role("button", name="Crea nuova proposta")
        expect(create).to_be_enabled(timeout=20_000)
        self.shot(page, "07-editor")
        create.click()
        expect(editor).to_be_hidden(timeout=20_000)
        derived = self.wait_until(lambda: [n for n in self.tree(session)["nodes"] if n.get("derived_from") == cuts_a[0]],
                                  10, "derived cut")[0]
        self.assertEqual(derived["origin"], "author")
        self.assertEqual(derived["parent_id"], stories[0])
        self.assertLess(derived["metrics"]["duration_ms"], before["metrics"]["duration_ms"])
        after = self.node(session, cuts_a[0])
        self.assertEqual((after["status_version"], after["metrics"]), (before["status_version"], before["metrics"]))
        derived_card = page.locator(f"article[data-card-id='{derived['node_id']}']")
        expect(derived_card).to_be_visible()
        expect(derived_card).to_contain_text("Derivata")
        # Keep the derived cut (click) and story B's natural cut (detail footer).
        derived_card.locator("button.ps-keep").click()
        self.wait_until(lambda: self.node(session, derived["node_id"])["status"] == "kept", 10, "derived kept")
        page.locator(f"article[data-card-id='{cuts_b[0]}']").get_by_role("button", name="Naturale", exact=True).click()
        sheet_b = page.get_by_role("dialog", name="Dettaglio: Naturale")
        sheet_b.locator("button.ps-keep--sheet").click()
        self.wait_until(lambda: self.node(session, cuts_b[0])["status"] == "kept", 10, "cut B kept")
        page.keyboard.press("Escape")
        expect(sheet_b).to_be_hidden()

        # The Director answers the open variant request with linked proposals.
        answered = d.answer_request(request)
        self.assertEqual(len(answered), 2)
        req = next(r for r in d.overview()["requests"] if r["request_id"] == request["request_id"])
        self.assertEqual(req["status"], "answered")
        self.assertEqual(sorted(req["answered_by"]), sorted(answered))
        self.assertTrue(all(self.node(session, n)["answers_request_id"] == request["request_id"] for n in answered))
        self.wait_cards(page, 7, timeout=25_000)

        # ---- Grafica: one minimal look and one with a scene + graphic ----------------------
        page.get_by_role("button", name="Continua alla Grafica (2)").click()
        expect(page.get_by_role("heading", name="Che aspetto ha?")).to_be_visible()
        looks_a = d.propose_looks(derived["node_id"])
        looks_b = d.propose_looks(cuts_b[0])
        self.wait_cards(page, 4, timeout=25_000)
        didattico = self.node(session, looks_a[1])
        self.assertGreaterEqual(didattico["metrics"].get("element_count", 0), 1, didattico["metrics"])
        self.assertEqual(self.node(session, looks_a[0])["metrics"].get("element_count", 0), 0)
        for node_id in (looks_a[0], looks_a[1], looks_b[0]):
            page.locator(f"article[data-card-id='{node_id}'] button.ps-keep").click()
            self.wait_until(lambda nid=node_id: self.node(session, nid)["status"] == "kept", 10, f"look {node_id} kept")
        self.audit(page, "08-grafica")

        # ---- Suono: author «Esporta senza suoni aggiunti» and Director sound --------------
        page.get_by_role("button", name="Continua al Suono (3)").click()
        expect(page.get_by_role("heading", name="Come suona?")).to_be_visible()
        plan_sound = d.propose_sound(looks_a[1])
        expect(page.locator(f"article[data-card-id='{plan_sound[0]}']")).to_be_visible(timeout=25_000)
        page.locator(f"article[data-card-id='{plan_sound[0]}'] button.ps-keep").click()
        self.wait_until(lambda: self.node(session, plan_sound[0])["status"] == "kept", 10, "Director sound kept")
        for look in (looks_a[0], looks_b[0]):
            group = page.locator("section.ps-group", has=page.locator(f"#group-{look}"))
            group.get_by_role("button", name="Esporta senza suoni aggiunti").click()
            expect(page.locator(".ps-toast", has_text="Senza suoni aggiunti: il video è pronto in Esporta").last).to_be_visible()
            self.wait_until(lambda lk=look: any(n["parent_id"] == lk and n["origin"] == "author" and n["status"] == "kept"
                                                for n in self.tree(session)["nodes"]), 10, "no-sound kept")
        finals = self.tree(session)["finals"]
        self.assertEqual(len(finals), 3, [f["title"] for f in finals])
        self.audit(page, "09-suono")

        # ---- Mappa: navigation from the overlay ---------------------------------------------
        page.get_by_role("button", name="Mappa", exact=True).first.click()
        mappa = page.get_by_role("dialog", name="Mappa del progetto")
        expect(mappa).to_be_visible()
        self.assert_focus_trapped(page, presses=8)
        self.audit(page, "10-mappa", cta=None, dialog=True)
        story_node = mappa.locator("button.ps-map__node", has_text=self.node(session, stories[1])["title"]).first
        story_node.click()
        expect(mappa).to_be_hidden()
        page.wait_for_url("**step=story**")
        expect(page.locator(f"article[data-card-id='{stories[1]}']")).to_be_focused(timeout=5000)

        self.assertEqual(page.evaluate("window.__pausioNoReload"), "still-here", "no reload until here")

        # ---- Esporta -----------------------------------------------------------------------
        page.goto(f"/studio?project={session}&step=export")  # deep link, a fresh load is fine here
        expect(page.get_by_role("heading", name="Quali video esporti?")).to_be_visible()
        rows = page.locator("li.ps-final")
        expect(rows).to_have_count(3)
        page.get_by_label("Tutti (3)").check()
        page.get_by_role("button", name="Crea anteprime (3)").click()
        expect(page.locator("li.ps-final", has_text="Anteprima pronta")).to_have_count(3, timeout=300_000)
        page.get_by_label("Tutti (3)").uncheck()
        finals = {f["leaf_node_id"]: f for f in self.tree(session)["finals"]}
        by_leaf = {n["node_id"]: n for n in self.tree(session)["nodes"]}
        no_sound_b = next(l for l in finals if by_leaf[l]["parent_id"] == looks_b[0])
        a_rows = [l for l in finals if l != no_sound_b]
        # The Director cannot export a final the author has not approved.
        with self.assertRaises(MCPToolError):
            d.export([no_sound_b])
        # Author confirms B alone (row action); the Director then exports it.
        row_b = page.locator("li.ps-final", has_text=finals[no_sound_b]["title"])
        row_b.get_by_role("button", name="Conferma").click()
        expect(row_b).to_contain_text("Confermato")
        approved = d.approved_finals()
        self.assertEqual([f["leaf_node_id"] for f in approved], [no_sound_b])
        d.export([no_sound_b])
        # Live notification without reload: «avviato dal Director» while it runs, or — when the
        # export finishes between two polls — directly «Pronto da scaricare».
        started = page.locator(".ps-toast", has_text="Il Director ha avviato l'export")
        ready = page.locator(".ps-toast", has_text=f"Pronto da scaricare: {finals[no_sound_b]['title']}")
        expect(started.or_(ready)).to_be_visible(timeout=25_000)
        self.director_export_toast = "started" if started.count() else "ready-only"
        # Two videos confirmed together: the dialog lists exactly those two.
        for leaf in a_rows:
            page.get_by_label(f"Seleziona {finals[leaf]['title']}").check()
        page.get_by_role("button", name="Conferma ed esporta selezionati (2)…").click()
        dialog = page.get_by_role("dialog", name="Confermi ed esporti 2 video?")
        expect(dialog).to_be_visible()
        listed = dialog.locator("ul.ps-confirm-list .ps-confirm-list__title").all_inner_texts()
        self.assertEqual(sorted(listed), sorted(finals[l]["title"] for l in a_rows))
        self.assert_focus_trapped(page)
        self.audit(page, "11-export-dialog", cta=None, dialog=True)
        dialog.get_by_role("button", name="Conferma ed esporta (2)").click()
        expect(dialog).to_be_hidden(timeout=30_000)
        expect(page.locator("li.ps-final", has_text="Esportato")).to_have_count(3, timeout=300_000)
        expect(row_b).to_contain_text("avviato dal Director")
        exported = {f["leaf_node_id"]: f for f in self.tree(session)["finals"]}
        self.assertEqual(exported[no_sound_b]["export"]["started_by"], "director")
        self.assertTrue(all(exported[l]["export"]["started_by"] == "author" for l in a_rows))
        self.audit(page, "12-esporta")

        # ---- Download and verify the real files ---------------------------------------------
        for leaf in (no_sound_b, a_rows[0]):
            row = page.locator("li.ps-final", has_text=exported[leaf]["title"])
            with page.expect_download() as info:
                row.get_by_role("link", name="Scarica").click()
            target = self.root / f"{leaf}.mp4"
            info.value.save_as(target)
            streams = probe(target)["streams"]
            video = next(s for s in streams if s["codec_type"] == "video")
            self.assertEqual((video["width"], video["height"]), (1080, 1920))
            self.assertTrue(any(s["codec_type"] == "audio" for s in streams), streams)
        # The only observation the scripted Director could not make is the known excerpt bug
        # (tests/browser/v3/test_v3_known_bugs.py::DirectorExcerptObservation).
        self.assertTrue(all("Indica node_id oppure leaf_node_id" in i for i in d.known_issues), d.known_issues)
        (self.artifacts / "director-calls.json").write_text(json.dumps(
            {"calls": d.calls, "known_issues": d.known_issues}, indent=2))


if __name__ == "__main__":
    unittest.main()
