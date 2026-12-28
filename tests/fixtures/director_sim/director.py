"""TEST-ONLY scripted AI Director simulator for the production tree v3.

This is **not** a product feature and **not** an editorial model. It is a
deterministic stand-in for the real AI Director (ChatGPT/Claude over MCP) used
by the end-to-end tests: it talks to Pausio **only** through the real MCP
bridge (``pausio.local_mcp.call_tool`` with a ``StudioClient``), exactly like a
chat client connected to the local connector, and follows the playbook in
``.agents/skills/pausio-ai-director/SKILL.md``:

  get_overview → read take transcripts → propose ≥2 stories with coverage →
  (author keeps) get_evidence cut → 2 cuts per kept story → render an excerpt,
  look at a frame and listen to audio → 2 looks per kept cut (one minimal, one
  with a scene card and a graphic) → plan_sound_direction → sound proposal →
  answer open author requests with ``answers_request_id`` → export finals the
  author approved.

Every millisecond it sends is derived from the real evidence Pausio returns
(word timings, take durations, evidence timelines, phrase windows), never
hard-coded, so the proposals stay valid when the synthetic media changes.
"""
from __future__ import annotations

import hashlib
import time
from typing import Any, Callable

from pausio.local_mcp import MCPToolError, call_tool

SENTENCE_END = (".", "!", "?", "…")
RETRY_CODES = ("rate_limited", "busy")


class DirectorError(AssertionError):
    """The simulated Director could not do what the scripted flow expects."""


def _hex32(*parts: Any) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:32]


class DirectorSim:
    """Scripted Director over the real MCP bridge (test fixture only)."""

    def __init__(self, client, *, call: Callable[[str, dict, Any], dict] = call_tool,
                 retry_wait_s: float = 5.0, max_wait_s: float = 75.0, log: Callable[[str], None] | None = None):
        self.client = client
        self._call = call
        self.retry_wait_s = retry_wait_s
        self.max_wait_s = max_wait_s
        self.scope: str | None = None
        self.calls: list[str] = []
        self.words: dict[str, list[dict]] = {}
        self.durations: dict[str, int] = {}
        self.known_issues: list[str] = []
        self._log = log or (lambda _msg: None)

    # ------------------------------------------------------------ transport

    def tool(self, name: str, **args) -> dict:
        """One MCP tool call with the project scope; waits out rate limits."""
        if self.scope is None and name not in ("pausio_list_sessions", "pausio_get_capabilities"):
            raise DirectorError("connect() first: no project scope")
        payload = {"scope": self.scope, **args} if self.scope else dict(args)
        deadline = time.monotonic() + self.max_wait_s
        while True:
            try:
                self.calls.append(name)
                return self._call(name, payload, self.client)
            except MCPToolError as exc:
                if not str(exc).startswith(RETRY_CODES) or time.monotonic() > deadline:
                    raise
                self._log(f"{name}: {exc} — waiting {self.retry_wait_s}s")
                time.sleep(self.retry_wait_s)

    def connect(self) -> str:
        sessions = self._call("pausio_list_sessions", {}, self.client)["sessions"]
        project = [s for s in sessions if s.get("project")]
        if not project:
            raise DirectorError("no project-scoped grant: the author must start the AI Director in Studio")
        self.scope = project[0]["scope"]
        return self.scope

    def overview(self, since_version: int | None = None) -> dict:
        args = {} if since_version is None else {"since_version": since_version}
        return self.tool("pausio_get_overview", **args)

    def nodes(self, stage: str | None = None, status: str | None = None) -> list[dict]:
        out = self.overview()["nodes"]
        return [n for n in out if (stage is None or n["stage"] == stage) and (status is None or n["status"] == status)]

    # ------------------------------------------------------------ evidence

    def read_takes(self) -> dict[str, list[dict]]:
        """Word timings (SOURCE ms) of every transcribed take, in take order."""
        takes = self.overview()["takes"]
        self.durations = {t["asset_id"]: t["duration_ms"] for t in takes}
        ids = [t["asset_id"] for t in takes if t["prepared"]["transcript"]]
        if not ids:
            raise DirectorError("no transcribed take")
        self.words = {}
        for i in range(0, len(ids), 8):
            evidence = self.tool("pausio_get_take_evidence", asset_ids=ids[i:i + 8], include_transcript=True)
            for take in evidence["takes"]:
                words = []
                for seg in ((take.get("transcript") or {}).get("data") or {}).get("segments", []):
                    words.extend(w for w in seg.get("words", []) if w["end_ms"] > w["start_ms"])
                self.words[take["asset_id"]] = sorted(words, key=lambda w: w["start_ms"])
        return self.words

    def phrases(self, asset_id: str) -> list[dict]:
        """Sentences of a take from its real words: {start_ms, end_ms, text}."""
        out, current = [], []
        for word in self.words.get(asset_id, []):
            current.append(word)
            if word["text"].rstrip().endswith(SENTENCE_END):
                out.append(current)
                current = []
        if current:
            out.append(current)
        return [{"start_ms": p[0]["start_ms"], "end_ms": p[-1]["end_ms"],
                 "text": " ".join(w["text"] for w in p)} for p in out]

    def _clip(self, asset_id: str, phrase: dict, reason: str) -> dict:
        """A phrase with breathing room that never crosses a neighbouring word."""
        words = self.words[asset_id]
        before = [w["end_ms"] for w in words if w["end_ms"] <= phrase["start_ms"]]
        after = [w["start_ms"] for w in words if w["start_ms"] >= phrase["end_ms"]]
        start = max(before[-1] if before else 0, phrase["start_ms"] - 120, 0)
        end = min(after[0] if after else self.durations[asset_id], phrase["end_ms"] + 160, self.durations[asset_id])
        return {"asset_id": asset_id, "start_ms": int(start), "end_ms": int(end), "reason": reason[:240]}

    # ------------------------------------------------------------ proposals

    def _publish(self, stage: str, parent_id: str | None, proposals: list[dict], **extra) -> list[str]:
        """dry_run first (playbook §2), then publish."""
        dry = self.tool("pausio_propose", stage=stage, parent_id=parent_id, proposals=proposals, dry_run=True, **extra)
        if dry["errors"]:
            raise DirectorError(f"dry run of {stage} rejected: {dry['errors']}")
        result = self.tool("pausio_propose", stage=stage, parent_id=parent_id, proposals=proposals, **extra)
        if result["errors"] or len(result["created"]) != len(proposals):
            raise DirectorError(f"{stage} not created: {result['errors']}")
        return result["created"]

    def propose_stories(self) -> list[str]:
        """Two (or three) stories that differ in thesis, built from real phrases."""
        if not self.words:
            self.read_takes()
        takes = list(self.durations)
        transcribed = [a for a in takes if self.phrases(a)]
        if not transcribed:
            raise DirectorError("no phrases to build a story")
        first = transcribed[0]
        p_first = self.phrases(first)
        # A: the full thought of the first take, then the closing phrase of the others.
        a_clips = [self._clip(first, p, f"Frase {i + 1} del take 1") for i, p in enumerate(p_first)]
        for idx, asset in enumerate(transcribed[1:], start=2):
            a_clips.append(self._clip(asset, self.phrases(asset)[-1], f"Chiusura dal take {idx}"))
        # B: open with the last take's hook, then the first take's key phrase.
        last = transcribed[-1]
        b_clips = [self._clip(last, self.phrases(last)[0], "Aggancio dal take più diretto"),
                   self._clip(first, p_first[-1], "Tesi dal take 1")]
        # C: only the first take, as a short teaser.
        c_clips = [self._clip(first, p_first[0], "Teaser"), self._clip(first, p_first[-1], "Chiusa")]
        coverage = [{"asset_id": a, "status": "included" if a in transcribed else "missing_transcript",
                     "reason": "Frasi usate nelle storie" if a in transcribed else "Senza trascrizione"} for a in takes]
        base = {"tradeoffs": "Più lunga ma completa.", "limitations": "Trascrizione sintetica di test.",
                "evidence_refs": [f"take:{a[:12]}" for a in transcribed][:24]}
        stories = [
            {**base, "title": "Il percorso completo", "summary": "Segue il ragionamento del primo take fino alla chiusura.",
             "rationale": "Le frasi del take 1 coprono la tesi; i take successivi chiudono.", "clips": a_clips,
             "rank": 1, "recommended": True},
            {**base, "title": "Parti dal punto", "summary": "Apre con l'aggancio più diretto e va subito alla tesi.",
             "rationale": "L'ultimo take ha l'aggancio più netto.", "tradeoffs": "Meno contesto.",
             "clips": b_clips, "rank": 2},
            {**base, "title": "Teaser", "summary": "Solo apertura e chiusa del primo take.",
             "rationale": "Versione breve per il feed.", "tradeoffs": "Perde i passaggi intermedi.",
             "clips": c_clips, "rank": 3},
        ]
        return self._publish("story", None, stories, coverage=coverage)

    def _story_clips(self, story_id: str) -> list[dict]:
        detail = self.tool("pausio_get_proposal", node_id=story_id, sections=["clips"])
        return [{k: c[k] for k in ("asset_id", "start_ms", "end_ms", "reason")} for c in detail["sections"]["clips"]]

    def propose_cuts(self, story_id: str, *, answers_request_id: str | None = None, note: str = "") -> list[str]:
        """Two rhythms on a kept story, from the cut evidence (pauses outside words)."""
        evidence = self.tool("pausio_get_evidence", node_id=story_id, kind="cut")
        if evidence["kind"] != "cut" or evidence["node_id"] != story_id:
            raise DirectorError("unexpected cut evidence")
        clips = self._story_clips(story_id)
        if not self.words:
            self.read_takes()
        natural = [dict(c, reason="Respiri intatti") for c in clips]
        tight = []
        for c in clips:
            # Split each story clip at its longest silent gap between two real words.
            inner = [w for w in self.words.get(c["asset_id"], []) if w["start_ms"] >= c["start_ms"] and w["end_ms"] <= c["end_ms"]]
            gaps = [(b["start_ms"] - a["end_ms"], a["end_ms"], b["start_ms"]) for a, b in zip(inner, inner[1:])]
            gaps = [g for g in gaps if g[0] >= 400]
            if inner:
                start, end = max(c["start_ms"], inner[0]["start_ms"] - 60), min(c["end_ms"], inner[-1]["end_ms"] + 90)
            else:
                start, end = c["start_ms"], c["end_ms"]
            if gaps:
                _, left, right = max(gaps)
                tight.append({**c, "start_ms": start, "end_ms": left + 90, "reason": "Pausa lunga tolta"})
                tight.append({**c, "start_ms": right - 60, "end_ms": end, "reason": "Ripresa dopo la pausa"})
            else:
                tight.append({**c, "start_ms": start, "end_ms": end, "reason": "Bordi stretti sulle parole"})
        candidates = evidence.get("totals", {}).get("candidates", {})
        refs = [f"cut-evidence:{story_id}", f"candidates:{sum(candidates.values()) if candidates else 0}"]
        variant = f" ({note[:60]})" if note else ""
        cuts = [
            {"title": f"Naturale{variant}", "summary": "Tiene i respiri: nessun taglio dentro le frasi.",
             "rationale": "Le pause sono brevi; il ritmo naturale aiuta la credibilità.", "tradeoffs": "Più lento.",
             "clips": natural, "rank": 1, "recommended": True, "evidence_refs": refs},
            {"title": f"Serrato{variant}", "summary": "Toglie le pause lunghe tra le parole verificate.",
             "rationale": "Le pause oltre 400 ms cadono fuori dalle parole verificate.",
             "tradeoffs": "Meno respiro, raccordi da ascoltare.", "clips": tight[:24], "rank": 2, "evidence_refs": refs},
        ]
        extra = {"answers_request_id": answers_request_id} if answers_request_id else {}
        return self._publish("cut", story_id, cuts, **extra)

    def render(self, node_id: str, kind: str, excerpt: dict | None = None, *, timeout_s: float = 180.0) -> dict:
        """Queue one render and wait until it is ready (or raise)."""
        args = {"excerpt": excerpt} if excerpt else {}
        item_id = self.tool("pausio_render_proposals", node_ids=[node_id], kind=kind, **args)["items"][0]["item_id"]
        deadline = time.monotonic() + timeout_s
        while True:
            queue = self.tool("pausio_get_job")
            every = ([queue["active"]] if queue.get("active") else []) + queue.get("queued", []) + queue.get("recent", [])
            mine = next((i for i in every if i and i["item_id"] == item_id), None)
            if mine and mine["status"] in ("ready", "failed", "cancelled"):
                break
            if time.monotonic() > deadline:
                raise DirectorError(f"{kind} render did not finish")
            time.sleep(0.5)
        if mine["status"] != "ready":
            raise DirectorError(f"{kind} render {mine['status']}")
        return mine

    def excerpt_window(self, node_id: str) -> dict:
        node = next(n for n in self.overview()["nodes"] if n["node_id"] == node_id)
        return {"start_ms": 0, "duration_ms": max(500, min(3000, node["metrics"]["duration_ms"]))}

    def observe_excerpt(self, node_id: str) -> dict:
        """Playbook §3: render the opening excerpt, then a frame and audio on the SAME window."""
        window = self.excerpt_window(node_id)
        item = self.render(node_id, "excerpt", window)
        at = min(window["duration_ms"] // 2, window["duration_ms"] - 100)
        frame = self.tool("pausio_get_proposal_frame", node_id=node_id, at_ms=at, excerpt=window)
        audio = self.tool("pausio_get_proposal_audio", node_id=node_id, start_ms=0,
                          duration_ms=min(window["duration_ms"], 2000), excerpt=window)
        return {"item": item, "frame": frame, "audio": audio, "window": window}

    def observe(self, node_id: str) -> dict:
        """Excerpt first; when Pausio refuses to read the excerpt back (known bug,
        see tests/browser/v3 report), fall back to the full preview of the node."""
        try:
            return self.observe_excerpt(node_id)
        except MCPToolError as exc:
            self.known_issues.append(f"excerpt observation refused: {exc}")
        item = self.render(node_id, "preview")
        duration = next(n for n in self.overview()["nodes"] if n["node_id"] == node_id)["metrics"]["duration_ms"]
        frame = self.tool("pausio_get_proposal_frame", node_id=node_id, at_ms=min(1000, duration - 100))
        audio = self.tool("pausio_get_proposal_audio", node_id=node_id, start_ms=0, duration_ms=min(2000, duration))
        return {"item": item, "frame": frame, "audio": audio, "window": None}

    def propose_looks(self, cut_id: str, *, answers_request_id: str | None = None, note: str = "") -> list[str]:
        """One minimal look and one with a scene card and a text graphic, placed on real phrases."""
        evidence = self.tool("pausio_get_evidence", node_id=cut_id, kind="look")
        timeline = evidence.get("timeline") or {}
        duration = int(timeline.get("duration_ms") or 0)
        phrases = [p for p in (evidence.get("phrases") or {}).get("items", []) if p["output_end_ms"] > p["output_start_ms"]]
        if duration < 1200:
            raise DirectorError("cut too short for a look")
        brands = self.tool("pausio_get_brand_kit")
        profiles = [p["profile_id"] for p in brands.get("profiles", []) if p.get("profile_id")]
        if not profiles:
            raise DirectorError("no brand profile in the brand kit")
        # Deterministic choice: the first built-in profile (custom brands belong to the author).
        style = next((p["profile_id"] for p in brands["profiles"] if not p.get("custom")), profiles[0])
        # The scene sits on the longest phrase, inside the output timeline.
        anchor = max(phrases, key=lambda p: p["output_end_ms"] - p["output_start_ms"]) if phrases else \
            {"output_start_ms": 0, "output_end_ms": duration}
        scene_start = int(min(anchor["output_start_ms"], max(0, duration - 1000)))
        scene_len = int(max(900, min(1900, duration - scene_start)))
        clips = timeline.get("clips") or []
        graphic = []
        if clips:
            first = clips[0]
            seg_len = first["output_end_ms"] - first["output_start_ms"]
            if seg_len >= 600:
                graphic = [{"type": "graphic.overlay.add", "payload": {"graphic": {
                    "id": _hex32(cut_id, "graphic"), "segment_id": first.get("clip_id") or _hex32(cut_id, "seg"),
                    "start_ms": first["start_ms"], "end_ms": min(first["end_ms"], first["start_ms"] + 1500),
                    "text": "Password", "kind": "tip", "animation": "slide", "x_pct": 50, "y_pct": 14,
                    "font_size": 56, "color": "#FFFFFF"}}}] if first.get("clip_id") else []
        scene = {"type": "scene.template.add", "payload": {"scene": {
            "id": _hex32(cut_id, "scene"), "template": "floating_insight", "start_ms": scene_start,
            "duration_ms": scene_len, "accent": "mint",
            "content": {"title": "Una sola chiave", "detail": "Il resto lo ricorda il manager."}}}}
        variant = f" ({note[:60]})" if note else ""
        looks = [
            {"title": f"Minimale{variant}", "summary": "Solo il volto e il brand: nessun elemento sopra la voce.",
             "rationale": "Il messaggio è già chiaro: la grafica distrarrebbe.", "tradeoffs": "Meno ritmo visivo.",
             "direction": {"id": "minimale", "label": "Minimale"}, "style_profile": style, "commands": [],
             "rank": 1, "recommended": True},
            {"title": f"Didattico{variant}", "summary": "Una scheda sul passaggio chiave e un titolo in apertura.",
             "rationale": f"La frase più lunga ({anchor['output_start_ms']}–{anchor['output_end_ms']} ms) regge una scheda.",
             "tradeoffs": "Copre il volto per meno di 2 secondi.",
             "direction": {"id": "didattico", "label": "Didattico"}, "style_profile": style,
             "commands": [*graphic, scene],
             "visual_beats": [{"output_start_ms": scene_start, "duration_ms": scene_len, "kind": "insight",
                               "label": "Scheda", "reason": "Passaggio chiave"}],
             "rank": 2},
        ]
        extra = {"answers_request_id": answers_request_id} if answers_request_id else {}
        try:
            return self._publish("look", cut_id, looks, **extra)
        except DirectorError:
            if not graphic:
                raise
            # The overlay schema is stricter than this fixture knows: keep the scene only.
            looks[1]["commands"] = [scene]
            return self._publish("look", cut_id, looks, **extra)

    def propose_sound(self, look_id: str, *, answers_request_id: str | None = None) -> list[str]:
        settings = {"music": None, "intensity": "balanced"}
        plan = self.tool("pausio_plan_sound_direction", node_id=look_id, settings=settings)
        proposal = {"title": "Sobrio", "summary": "Pochi accenti sonori sui passaggi, nessun sottofondo.",
                    "rationale": "Il piano di Pausio colloca i suoni sui raccordi e sulle schede.",
                    "tradeoffs": "Niente musica: più asciutto.",
                    "settings": plan.get("settings_for_proposal") or settings,
                    "commands": plan.get("commands") or [], "rank": 1, "recommended": True}
        extra = {"answers_request_id": answers_request_id} if answers_request_id else {}
        return self._publish("sound", look_id, [proposal], **extra)

    # ------------------------------------------------------------ requests and export

    def open_requests(self) -> list[dict]:
        return [r for r in self.overview()["requests"] if r["status"] == "open"]

    def answer_request(self, request: dict) -> list[str]:
        """Answer one author request with linked proposals (playbook §2)."""
        target = request["target_node_id"]
        nodes = {n["node_id"]: n for n in self.overview()["nodes"]}
        note = request.get("note") or ""
        if request["kind"] == "variant":
            if target not in nodes:
                raise DirectorError("variant request without a target")
            parent = nodes[target]["parent_id"]
            stage = nodes[target]["stage"]
        else:
            parent, stage = target, request["stage"]
        if stage == "cut":
            return self.propose_cuts(parent, answers_request_id=request["request_id"], note=note or "su richiesta")
        if stage == "look":
            return self.propose_looks(parent, answers_request_id=request["request_id"], note=note or "su richiesta")
        if stage == "sound":
            return self.propose_sound(parent, answers_request_id=request["request_id"])
        raise DirectorError(f"this fixture does not answer {stage} requests")

    def approved_finals(self) -> list[dict]:
        return [f for f in self.overview()["finals"]
                if f["approved_digest"] and f["approved_digest"] == f["composed_digest"]
                and f["export"]["status"] not in ("queued", "running", "ready")]

    def export(self, leaf_node_ids: list[str]) -> dict:
        return self.tool("pausio_export_final_videos", leaf_node_ids=leaf_node_ids)
