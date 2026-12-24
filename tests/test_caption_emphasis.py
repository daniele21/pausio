"""Issue #64: verified word timing through corrections and selective key-term emphasis.

Synthetic timing fixtures only (no recordings, no network). Covers cut-crossing
words, Italian/English technical terms, emojis, bad timestamps, correction that
keeps or loses timing, undo/redo/re-import, emphasis surviving cuts and
corrections, readiness density guard and exact ASS output.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from pausio import montage_readiness as mr
from pausio.captions import (KEY_EMPHASIS_COLOR, MAX_EMPHASIS_PER_CUE, ass_document, correct_caption,
                             remap_captions, word_token_groups)
from pausio.domain import Interval
from pausio.montage_batch import word_intersections
from pausio.project_commands import (MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape,
                                     multi_output_captions)

A = {"sha256": "a"*64, "filename": "a.mp4", "duration_ms": 10000, "has_audio": True}
CUE_ID = "c"*32


def w(text, start, end):
    return {"text": text, "start_ms": start, "end_ms": end}


# Italian/English technical terms, attached punctuation and an emoji.
WORDS = [w("Configura", 100, 600), w("Kubernetes", 700, 1300), w(",", 1300, 1310),
         w("l'API", 1400, 1800), w("e", 1850, 1900), w("il", 1950, 2000), w("machine-learning", 2050, 2700),
         w("🚀", 2750, 2900)]
TEXT = "Configura Kubernetes, l'API e il machine-learning 🚀"


def timed_cue(**extra):
    return {"id": CUE_ID, "start_ms": 100, "end_ms": 2900, "text": TEXT, "words": [dict(x) for x in WORDS], **extra}


def montage(*cues, end=4000):
    p = ProjectTape(MULTI_SOURCE_MEDIA).append(
        "clip.add", {"clip_id": "1"*32, "source": A, "start_ms": 0, "end_ms": end})
    return p.append("caption.sources.set", {"style": "kinetic", "sources": [
        {"sha256": A["sha256"], "cues": list(cues) or [timed_cue()]}]})


def source_cue(p):
    return p.view.source_captions[0]["cues"][0]


class CorrectionKeepsOnlyVerifiedTiming(unittest.TestCase):
    def test_token_groups_follow_the_asr_join_rule(self):
        self.assertEqual(word_token_groups(TEXT, WORDS), [[0], [1, 2], [3], [4], [5], [6], [7]])
        self.assertIsNone(word_token_groups("Configura Kubernetes", WORDS))  # does not rebuild text
        self.assertIsNone(word_token_groups("a b", [w("a b", 0, 10)]))        # whitespace inside a word

    def test_spelling_fix_keeps_every_slot(self):
        fixed = correct_caption(timed_cue(), "Configura Kubernets, l'API e il machine-learning 🚀")
        self.assertEqual([x["text"] for x in fixed["words"]],
                         ["Configura", "Kubernets,", "l'API", "e", "il", "machine-learning", "🚀"])
        # The rewritten token keeps the exact union of its own verified clocks.
        self.assertEqual((fixed["words"][1]["start_ms"], fixed["words"][1]["end_ms"]), (700, 1310))
        # Case / punctuation-only edits are "equal" tokens.
        recased = correct_caption(timed_cue(), "configura Kubernetes l'api e il machine-learning 🚀")
        self.assertEqual(len(recased["words"]), 7)

    def test_equal_length_rewrite_keeps_slots_but_insert_or_merge_drops_timing(self):
        two_for_two = correct_caption(timed_cue(), "Configura Kubernetes, l'API o un machine-learning 🚀")
        self.assertEqual([(x["text"], x["start_ms"]) for x in two_for_two["words"][3:5]], [("o", 1850), ("un", 1950)])
        for text in ("Configura bene Kubernetes, l'API e il machine-learning 🚀",   # insert
                     "Configura Kubernetes, l'API col machine-learning 🚀",          # 2 -> 1 merge
                     "Configura Kubernetes, l'API e il machine learning 🚀"):        # 1 -> 2 split
            with self.subTest(text=text):
                self.assertNotIn("words", correct_caption(timed_cue(), text))

    def test_deleting_a_filler_keeps_remaining_verified_words(self):
        cue = {"id": CUE_ID, "start_ms": 0, "end_ms": 1500, "text": "Ehm allora partiamo",
               "words": [w("Ehm", 0, 300), w("allora", 500, 900), w("partiamo", 1000, 1400)]}
        trimmed = correct_caption(cue, "Allora partiamo")
        self.assertEqual(trimmed["words"], [w("Allora", 500, 900), w("partiamo", 1000, 1400)])

    def test_untimed_cue_stays_untimed_and_inconsistent_text_never_gains_words(self):
        plain = {"id": CUE_ID, "start_ms": 0, "end_ms": 900, "text": "Senza tempi"}
        self.assertNotIn("words", correct_caption(plain, "Senza tempo"))
        # A new token beginning with punctuation would not rebuild: no timing.
        cue = {"id": CUE_ID, "start_ms": 0, "end_ms": 900, "text": "ciao mondo",
               "words": [w("ciao", 0, 300), w("mondo", 400, 800)]}
        self.assertNotIn("words", correct_caption(cue, "ciao ,mondo"))

    def test_single_source_project_uses_the_same_rule(self):
        media = {"filename": "clip.mp4", "sha256": "a"*64, "duration_ms": 3000, "has_audio": True}
        cue = {"id": CUE_ID, "start_ms": 0, "end_ms": 2100, "text": "Due parole",
               "words": [w("Due", 0, 450), w("parole", 700, 1300)]}
        p = ProjectTape(media).append("timeline.keep_all", {}).append(
            "caption.set", {"cues": [cue], "style": "word_focus"})
        fixed = p.append("caption.correct", {"caption_id": CUE_ID, "keep_word_timing": True, "text": "Due paròle"})
        self.assertEqual(fixed.view.captions[0]["words"][1], w("paròle", 700, 1300))
        self.assertEqual(ProjectTape.from_dict(fixed.as_dict()).view, fixed.view)
        # Legacy payload (no flag) keeps the pre-#64 meaning: words dropped.
        legacy = p.append("caption.correct", {"caption_id": CUE_ID, "text": "Due paròle"})
        self.assertEqual(legacy.view.captions[0], {k: v for k, v in cue.items() if k != "words"} | {"text": "Due paròle"})
        self.assertEqual(p.append("caption.correct", {"caption_id": CUE_ID, "text": "Due paròle",
                                                      "keep_word_timing": False}).view.captions, legacy.view.captions)
        with self.assertRaises(ProjectFormatError):  # emphasis is a v11 feature
            ProjectTape(media).append("timeline.keep_all", {}).append(
                "caption.set", {"cues": [{**cue, "emphasis": [0]}], "style": "social"})


class LegacyReplayCompatibility(unittest.TestCase):
    """Saved histories with the original caption.correct payload replay unchanged."""

    def test_saved_v11_history_without_flag_drops_words_exactly_as_before(self):
        import json
        p = montage()
        saved = p.append("caption.correct", {"caption_id": CUE_ID,
                                             "text": "Configura Kubernets, l'API e il machine-learning 🚀"}).as_dict()
        replayed = ProjectTape.from_dict(json.loads(json.dumps(saved)))
        expected = {k: v for k, v in timed_cue().items() if k != "words"}
        expected["text"] = "Configura Kubernets, l'API e il machine-learning 🚀"
        self.assertEqual(json.dumps(source_cue(replayed), sort_keys=True), json.dumps(expected, sort_keys=True))
        self.assertEqual(json.dumps(replayed.as_dict(), sort_keys=True), json.dumps(saved, sort_keys=True))
        flagged = p.append("caption.correct", {"caption_id": CUE_ID, "keep_word_timing": True,
                                               "text": "Configura Kubernets, l'API e il machine-learning 🚀"})
        self.assertEqual(len(source_cue(ProjectTape.from_dict(flagged.as_dict()))["words"]), 7)
        # Emphasis (new in #64, absent from legacy documents) re-maps in both modes.
        emphasized = p.append("caption.emphasis.set", {"caption_id": CUE_ID, "word_indexes": [1]})
        legacy = emphasized.append("caption.correct", {"caption_id": CUE_ID, "text": "Ora " + TEXT})
        self.assertEqual(source_cue(legacy)["emphasis"], [2])
        self.assertNotIn("words", source_cue(legacy))

    def test_flag_is_strict(self):
        p = montage()
        for flag in ("true", 1, None):
            with self.subTest(flag=flag), self.assertRaises(ProjectFormatError):
                p.append("caption.correct", {"caption_id": CUE_ID, "text": TEXT, "keep_word_timing": flag})
        with self.assertRaises(ProjectFormatError):
            p.append("caption.correct", {"caption_id": CUE_ID, "text": TEXT, "keep_words": True})


class EmphasisCommand(unittest.TestCase):
    def test_set_clear_undo_redo_and_reimport(self):
        p = montage()
        q = p.append("caption.emphasis.set", {"caption_id": CUE_ID, "word_indexes": [6, 1]})
        self.assertEqual(source_cue(q)["emphasis"], [1, 6])
        self.assertEqual(source_cue(q)["words"], WORDS)  # emphasis never touches timing
        self.assertFalse(q.view.approved)
        restored = ProjectTape.from_dict(q.as_dict())
        self.assertEqual(restored.view, q.view)
        self.assertNotIn("emphasis", source_cue(restored.undo()))
        self.assertEqual(restored.undo().redo().view, q.view)
        cleared = q.append("caption.emphasis.set", {"caption_id": CUE_ID, "word_indexes": []})
        self.assertNotIn("emphasis", source_cue(cleared))

    def test_strict_bounded_validation(self):
        p = montage()
        too_many = list(range(MAX_EMPHASIS_PER_CUE + 1))
        for payload in ({"caption_id": CUE_ID, "word_indexes": [7 + 1]},     # beyond the 7 tokens
                        {"caption_id": CUE_ID, "word_indexes": [-1]},
                        {"caption_id": CUE_ID, "word_indexes": [True]},
                        {"caption_id": CUE_ID, "word_indexes": [1, 1]},
                        {"caption_id": CUE_ID, "word_indexes": too_many},
                        {"caption_id": CUE_ID, "word_indexes": "1"},
                        {"caption_id": "f"*32, "word_indexes": [0]},
                        {"caption_id": CUE_ID, "word_indexes": [0], "emphasis": "key"},
                        {"caption_id": CUE_ID}):
            with self.subTest(payload=payload), self.assertRaises(ProjectFormatError):
                p.append("caption.emphasis.set", payload)
        with self.assertRaises(ProjectFormatError):  # imported cues must be canonical
            montage(timed_cue(emphasis=[3, 1]))
        with self.assertRaises(ProjectFormatError):
            montage(timed_cue(emphasis=[]))

    def test_emphasis_follows_corrections_and_retime(self):
        p = montage().append("caption.emphasis.set", {"caption_id": CUE_ID, "word_indexes": [1, 2]})
        moved = p.append("caption.correct", {"caption_id": CUE_ID, "keep_word_timing": True,
                                             "text": "Ora configura Kubernetes, l'API e il machine-learning 🚀"})
        self.assertEqual(source_cue(moved)["emphasis"], [2, 3])  # re-mapped through the insert
        self.assertNotIn("words", source_cue(moved))             # insert -> untimed cue
        removed = p.append("caption.correct", {"caption_id": CUE_ID, "keep_word_timing": True,
                                               "text": "Configura e il machine-learning 🚀"})
        self.assertNotIn("emphasis", source_cue(removed))         # emphasized tokens deleted
        self.assertEqual(len(source_cue(removed)["words"]), 5)    # deletion keeps the rest timed
        respelled = p.append("caption.correct", {"caption_id": CUE_ID, "keep_word_timing": True,
                                                 "text": "Configura Kubernets, l'API e il machine-learning 🚀"})
        self.assertEqual(source_cue(respelled)["emphasis"], [1, 2])  # 1:1 rewrite keeps its emphasis
        retimed = p.append("caption.retime", {"caption_id": CUE_ID, "start_ms": 50, "end_ms": 3000})
        self.assertEqual(source_cue(retimed)["emphasis"], [1, 2])
        self.assertNotIn("words", source_cue(retimed))
        self.assertEqual(moved.undo().view, p.view)

    def test_emphasis_survives_cut_crossing_words(self):
        p = montage().append("caption.emphasis.set", {"caption_id": CUE_ID, "word_indexes": [1, 5]})
        # Cut 1000-2100 removes the inside of "Kubernetes" and cuts through
        # "machine-learning" (2050-2700): neither partial word may reappear.
        cut = p.append("clip.split", {"clip_id": "1"*32, "parts": [
            {"clip_id": "2"*32, "start_ms": 0, "end_ms": 1000}, {"clip_id": "3"*32, "start_ms": 2100, "end_ms": 4000}]})
        out = multi_output_captions(cut)
        self.assertEqual([c["text"] for c in out], ["Configura", "🚀"])
        self.assertTrue(all("emphasis" not in c for c in out))
        keep = p.append("clip.split", {"clip_id": "1"*32, "parts": [
            {"clip_id": "2"*32, "start_ms": 0, "end_ms": 1350}, {"clip_id": "3"*32, "start_ms": 1900, "end_ms": 4000}]})
        out = multi_output_captions(keep)
        self.assertEqual([(c["text"], c.get("emphasis")) for c in out],
                         [("Configura Kubernetes,", [1]), ("il machine-learning 🚀", [1])])
        # Untimed cue: whole text kept on each side with its emphasis.
        plain = montage({"id": CUE_ID, "start_ms": 100, "end_ms": 2900, "text": "Solo testo"}).append(
            "caption.emphasis.set", {"caption_id": CUE_ID, "word_indexes": [0]})
        mapped = remap_captions(plain.view.source_captions[0]["cues"], (Interval(0, 1000), Interval(2000, 4000)))
        self.assertEqual([c["emphasis"] for c in mapped], [[0], [0]])

    def test_word_intersections_stay_honest_after_corrections(self):
        p = montage()
        cut_inside = lambda base: base.append("clip.trim", {"clip_id": "1"*32, "start_ms": 0, "end_ms": 1000})
        fixed = p.append("caption.correct", {"caption_id": CUE_ID, "keep_word_timing": True,
                                             "text": "Configura Kubernets, l'API e il machine-learning 🚀"})
        checked = word_intersections(fixed, cut_inside(fixed), text=True)
        self.assertEqual((checked["status"], [h["word"] for h in checked["intersections"]]), ("checked", ["Kubernets,"]))
        inserted = p.append("caption.correct", {"caption_id": CUE_ID, "keep_word_timing": True,
                                                "text": "Configura bene Kubernetes, l'API e il machine-learning 🚀"})
        partial = word_intersections(inserted, cut_inside(inserted), text=True)
        self.assertEqual((partial["status"], partial["boundaries_without_word_timing"], partial["intersections"]),
                         ("partial", 1, []))


class AgentConsent(unittest.TestCase):
    def test_emphasis_requires_text_consent_like_other_caption_commands(self):
        from types import SimpleNamespace
        from pausio.montage_access import MONTAGE_EDIT_TYPES
        from pausio.montage_batch import BatchCommandError, authorize_command
        from pausio.montage_command_catalog import descriptor
        self.assertIn("caption.emphasis.set", MONTAGE_EDIT_TYPES)
        self.assertEqual(descriptor("caption.emphasis.set")["consent"], ["text"])
        studio = SimpleNamespace(_keys=lambda body, keys: None)
        command = {"type": "caption.emphasis.set", "payload": {"caption_id": CUE_ID, "word_indexes": [0]}}
        with self.assertRaises(BatchCommandError) as ctx:
            authorize_command(SimpleNamespace(text=False), studio, 0, command, MONTAGE_EDIT_TYPES)
        self.assertEqual(ctx.exception.code, "text_consent_required")
        self.assertEqual(authorize_command(SimpleNamespace(text=True), studio, 0, command, MONTAGE_EDIT_TYPES)[0],
                         "caption.emphasis.set")


class BadTimestampsAreRejectedOrIgnored(unittest.TestCase):
    def test_project_rejects_overlapping_negative_and_out_of_cue_words(self):
        for words in ([w("Configura", 100, 800), w("Kubernetes", 700, 1300)],   # overlap
                      [w("Configura", -5, 600), w("Kubernetes", 700, 1300)],    # negative
                      [w("Configura", 100, 600), w("Kubernetes", 700, 3500)],   # past cue end
                      [w("Configura", 600, 600), w("Kubernetes", 700, 1300)]):  # empty
            with self.subTest(words=words), self.assertRaises(ProjectFormatError):
                montage({"id": CUE_ID, "start_ms": 100, "end_ms": 2900, "text": "Configura Kubernetes",
                         "words": words})

    def test_renderer_never_highlights_malformed_or_untimed_words(self):
        overlapping = {"id": CUE_ID, "start_ms": 0, "end_ms": 2000, "text": "Due parole",
                       "words": [w("Due", 0, 900), w("parole", 800, 1500)], "emphasis": [1]}
        out_of_cue = {**overlapping, "words": [w("Due", 0, 400), w("parole", 500, 2500)]}
        untimed = {k: v for k, v in overlapping.items() if k != "words"}
        for cue in (overlapping, out_of_cue, untimed):
            for style in ("word_focus", "kinetic"):
                with self.subTest(cue=cue["words"] if "words" in cue else None, style=style):
                    self.assertNotIn("Dialogue: 1,", ass_document([cue], style=style))
        bad_index = {**untimed, "emphasis": [9]}
        self.assertNotIn(r"\c&H", ass_document([bad_index], style="social"))


class DeterministicAss(unittest.TestCase):
    CUE = {"id": CUE_ID, "start_ms": 0, "end_ms": 2000, "text": "Usa Kubernetes, davvero 🚀",
           "words": [w("Usa", 0, 300), w("Kubernetes", 400, 1000), w(",", 1000, 1010),
                     w("davvero", 1100, 1500), w("🚀", 1500, 1900)],
           "emphasis": [1]}
    KEY = r"{\c&H00FFE34D}Kubernetes,{\c&H00FFFFFF\3c&H00000000\blur0}"

    def events(self, style, cue=None, settings=None):
        document = ass_document([cue or self.CUE], style=style, settings=settings)
        self.assertEqual(document, ass_document([cue or self.CUE], style=style, settings=settings))
        return document.split("MarginV, Effect, Text\n", 1)[1]

    def test_static_emphasis_in_every_preset(self):
        self.assertEqual(KEY_EMPHASIS_COLOR, "#4DE3FF")
        self.assertEqual(self.events("social"),
                         r"Dialogue: 0,0:00:00.00,0:00:02.00,Caption,,0,0,0,,{\an5\pos(540,1536)}Usa "
                         + self.KEY + " davvero 🚀\n")
        for style in ("minimal", "boxed"):
            self.assertIn(self.KEY, self.events(style))
        untimed = {k: v for k, v in self.CUE.items() if k != "words"}
        self.assertEqual(self.events("kinetic", untimed).count("Dialogue:"), 1)  # static: no timing needed

    def test_word_focus_overlays_keep_emphasis_and_one_line_per_event(self):
        lines = self.events("word_focus").splitlines()
        self.assertEqual(len(lines), 5)
        self.assertEqual(lines[2],
                         r"Dialogue: 1,0:00:00.40,0:00:01.01,Caption,,0,0,0,,{\an5\pos(540,1498)}Usa "
                         r"{\c&H0065CDFF\3c&H00FFE34D}Kubernetes,{\c&H00FFFFFF\3c&H00000000\blur0} davvero 🚀")
        self.assertEqual(lines[4],
                         r"Dialogue: 1,0:00:01.50,0:00:01.90,Caption,,0,0,0,,{\an5\pos(540,1498)}Usa "
                         + self.KEY + r" davvero {\c&H0065CDFF}🚀{\c&H00FFFFFF\3c&H00000000\blur0}")

    def test_kinetic_pulse_only_on_verified_emphasized_word(self):
        self.assertEqual(self.events("kinetic"),
                         r"Dialogue: 0,0:00:00.00,0:00:02.00,Caption,,0,0,0,,{\an5\pos(540,1498)"
                         r"\fscx86\fscy86\fad(180,110)\t(0,180,\fscx100\fscy100)}Usa " + self.KEY + " davvero 🚀\n"
                         r"Dialogue: 1,0:00:00.40,0:00:01.01,Caption,,0,0,0,,{\an5\pos(540,1498)}Usa "
                         r"{\3c&H00FFE34D\blur2}Kubernetes,{\c&H00FFFFFF\3c&H00000000\blur0} davvero 🚀" "\n")

    def test_key_colour_stays_distinct_from_custom_text_colour(self):
        from pausio.captions import default_caption_config
        settings = {**default_caption_config("social"), "preset": "custom", "text_color": KEY_EMPHASIS_COLOR}
        self.assertIn(r"{\c&H0065CDFF}Kubernetes,", self.events("social", settings=settings))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
    def test_ffmpeg_burns_the_key_colour(self):
        from pausio.media import ffmpeg_has_filter
        if not ffmpeg_has_filter("ass"):
            self.skipTest("libass unavailable")
        cue = {"id": CUE_ID, "start_ms": 0, "end_ms": 1000, "text": "KEY WORD", "emphasis": [0]}
        with tempfile.TemporaryDirectory() as tmp:
            ass = Path(tmp) / "c.ass"
            ass.write_text(ass_document([cue], style="social"), encoding="utf-8")
            frame = subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=1080x1920:d=1", "-vf",
                 f"ass={ass.name}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                cwd=tmp, check=True, capture_output=True, timeout=60).stdout
        pixels = [frame[i:i + 3] for i in range(0, len(frame), 3)]
        cyan = sum(1 for r, g, b in pixels if r < 140 and g > 180 and b > 200)
        white = sum(1 for r, g, b in pixels if r > 230 and g > 230 and b > 230)
        self.assertGreater(cyan, 500)   # emphasized "KEY" in the key colour
        self.assertGreater(white, 500)  # "WORD" stays the base colour


class ReadabilityGuard(unittest.TestCase):
    def test_dense_or_total_emphasis_is_a_readiness_warning(self):
        render = {"kind": None, "status": "absent", "revision": None, "report": None}

        def issues(indexes, cue=None):
            p = montage(cue or timed_cue())
            if indexes:
                p = p.append("caption.emphasis.set", {"caption_id": CUE_ID, "word_indexes": indexes})
            return [i for i in mr.assess(p, sources={"clips": {}, "composition": {}}, render=render)["issues"]
                    if i["code"] == "caption_emphasis_dense"]
        self.assertEqual(issues([1, 6]), [])
        dense = issues([0, 1, 6])
        self.assertEqual(len(dense), 1)
        from pausio import montage_compare
        self.assertIn("caption_emphasis_dense", montage_compare._CAPTION_CODES)
        self.assertEqual(dense[0]["measured"]["emphasized_words"], 3)
        self.assertEqual(dense[0]["candidate_command"]["type"], "caption.emphasis.set")
        self.assertNotIn("Kubernetes", str(dense))  # counts only, never caption text
        two = {"id": CUE_ID, "start_ms": 100, "end_ms": 2900, "text": "Tutto evidenziato"}
        self.assertEqual(len(issues([0, 1], two)), 1)


if __name__ == "__main__":
    unittest.main()
