"""SP-02: editable caption grouping, readability estimates and grouping proposals.

Synthetic fixtures only (no recordings, no network, no model). Covers
caption.split / caption.merge on timed and untimed cues, emphasis re-map,
undo/redo/re-import, cuts after a split, Italian/English technical terms and
emoji, readiness readability codes (text-free) and proposal determinism.
"""
from __future__ import annotations

import copy
import json
import unittest

from pausio import caption_grouping as cg
from pausio import montage_readiness as mr
from pausio.captions import merge_captions, remap_captions, split_caption
from pausio.domain import Interval
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape, multi_output_captions

A = {"sha256": "a"*64, "filename": "a.mp4", "duration_ms": 120000, "has_audio": True}
B = {**A, "sha256": "b"*64, "filename": "b.mp4"}
C1, C2, C3, NEW, NEW2 = "c"*32, "d"*32, "e"*32, "f"*32, "9"*32
OK = {"clips": {}, "composition": {}}
ABSENT = {"kind": None, "status": "absent", "revision": None, "report": None}


def w(text, start, end):
    return {"text": text, "start_ms": start, "end_ms": end}


# Italian/English technical terms, attached punctuation and an emoji.
WORDS = [w("Configura", 100, 600), w("Kubernetes", 700, 1300), w(",", 1300, 1310),
         w("l'API", 1400, 1800), w("e", 1850, 1900), w("il", 1950, 2000), w("machine-learning", 2050, 2700),
         w("🚀", 2750, 2900)]
TEXT = "Configura Kubernetes, l'API e il machine-learning 🚀"


def timed(ident=C1, **extra):
    return {"id": ident, "start_ms": 100, "end_ms": 2900, "text": TEXT, "words": copy.deepcopy(WORDS), **extra}


def montage(*cues, end=10000, other=None):
    p = ProjectTape(MULTI_SOURCE_MEDIA).append(
        "clip.add", {"clip_id": "1"*32, "source": A, "start_ms": 0, "end_ms": end})
    sources = [{"sha256": A["sha256"], "cues": list(cues)}]
    if other:
        p = p.append("clip.add", {"clip_id": "2"*32, "source": B, "start_ms": 0, "end_ms": 5000})
        sources.append({"sha256": B["sha256"], "cues": other})
    return p.append("caption.sources.set", {"style": "kinetic", "sources": sources})


def cues(p, index=0):
    return p.view.source_captions[index]["cues"]


class SplitCommand(unittest.TestCase):
    def test_timed_split_keeps_verified_clocks_on_both_sides(self):
        p = montage(timed(emphasis=[1, 6])).append(
            "caption.split", {"caption_id": C1, "at_word": 2, "new_caption_id": NEW})
        head, tail = cues(p)
        self.assertEqual((head["id"], head["text"], head["start_ms"], head["end_ms"]),
                         (C1, "Configura Kubernetes,", 100, 1400))
        self.assertEqual((tail["id"], tail["text"], tail["start_ms"], tail["end_ms"]),
                         (NEW, "l'API e il machine-learning 🚀", 1400, 2900))
        # Exact original word clocks, no clock invented or moved.
        self.assertEqual(head["words"] + tail["words"], WORDS)
        self.assertEqual((head["emphasis"], tail["emphasis"]), ([1], [4]))

    def test_explicit_split_ms_must_sit_in_the_verified_silence(self):
        base = montage(timed())
        p = base.append("caption.split", {"caption_id": C1, "at_word": 2, "new_caption_id": NEW, "split_ms": 1350})
        self.assertEqual(cues(p)[0]["end_ms"], 1350)
        for bad in (1305, 1500, 100, 2900):
            with self.subTest(split_ms=bad), self.assertRaises(ProjectFormatError):
                base.append("caption.split", {"caption_id": C1, "at_word": 2, "new_caption_id": NEW, "split_ms": bad})

    def test_untimed_split_needs_split_ms_and_stays_untimed(self):
        plain = {"id": C1, "start_ms": 1000, "end_ms": 3000, "text": "Ciao a tutti quanti", "emphasis": [3]}
        base = montage(plain)
        with self.assertRaises(ProjectFormatError) as ctx:
            base.append("caption.split", {"caption_id": C1, "at_word": 2, "new_caption_id": NEW})
        self.assertIn("nessun tempo", str(ctx.exception))
        p = base.append("caption.split", {"caption_id": C1, "at_word": 2, "new_caption_id": NEW, "split_ms": 1800})
        self.assertEqual(cues(p), [{"id": C1, "start_ms": 1000, "end_ms": 1800, "text": "Ciao a"},
                                   {"id": NEW, "start_ms": 1800, "end_ms": 3000, "text": "tutti quanti", "emphasis": [1]}])
        for bad in (1000, 1099, 2901, 3000, True, "1800"):
            with self.subTest(split_ms=bad), self.assertRaises(ProjectFormatError):
                base.append("caption.split", {"caption_id": C1, "at_word": 2, "new_caption_id": NEW, "split_ms": bad})

    def test_payload_is_strict_and_ids_stay_unique(self):
        base = montage(timed(), other=[{"id": C3, "start_ms": 0, "end_ms": 900, "text": "Altro take"}])
        good = {"caption_id": C1, "at_word": 2, "new_caption_id": NEW}
        for bad in ({**good, "at_word": 0}, {**good, "at_word": 7}, {**good, "at_word": True}, {**good, "at_word": -1},
                    {**good, "new_caption_id": C1}, {**good, "new_caption_id": C3}, {**good, "new_caption_id": "X"},
                    {**good, "caption_id": "0"*32}, {**good, "extra": 1}, {"caption_id": C1, "at_word": 2}):
            with self.subTest(payload=bad), self.assertRaises(ProjectFormatError):
                base.append("caption.split", bad)

    def test_single_source_v10_keeps_the_documented_legacy_gap(self):
        media = {"filename": "clip.mp4", "sha256": "a"*64, "duration_ms": 3000, "has_audio": True}
        p = ProjectTape(media).append("timeline.keep_all", {}).append(
            "caption.set", {"cues": [{"id": C1, "start_ms": 0, "end_ms": 2000, "text": "Due parole"}], "style": "social"})
        for kind, payload in (("caption.split", {"caption_id": C1, "at_word": 1, "new_caption_id": NEW, "split_ms": 900}),
                              ("caption.merge", {"caption_id": C1, "next_caption_id": NEW})):
            with self.subTest(kind=kind), self.assertRaises(ProjectFormatError):
                p.append(kind, payload)


class MergeCommand(unittest.TestCase):
    def test_merge_of_two_timed_cues_keeps_words_and_remaps_emphasis(self):
        first = {"id": C1, "start_ms": 100, "end_ms": 900, "text": "Usa Node.js",
                 "words": [w("Usa", 100, 300), w("Node.js", 350, 850)], "emphasis": [1]}
        second = {"id": C2, "start_ms": 1000, "end_ms": 1800, "text": "con TypeScript!",
                  "words": [w("con", 1000, 1200), w("TypeScript", 1250, 1700), w("!", 1700, 1710)], "emphasis": [1]}
        p = montage(first, second).append("caption.merge", {"caption_id": C1, "next_caption_id": C2})
        self.assertEqual(cues(p), [{"id": C1, "start_ms": 100, "end_ms": 1800, "text": "Usa Node.js con TypeScript!",
                                    "words": first["words"] + second["words"], "emphasis": [1, 3]}])

    def test_timed_plus_untimed_merge_is_untimed(self):
        first = {"id": C1, "start_ms": 100, "end_ms": 900, "text": "Ciao a", "words": [w("Ciao", 100, 400), w("a", 450, 600)]}
        second = {"id": C2, "start_ms": 900, "end_ms": 1600, "text": "tutti voi"}
        merged = cues(montage(first, second).append("caption.merge", {"caption_id": C1, "next_caption_id": C2}))
        self.assertEqual(merged, [{"id": C1, "start_ms": 100, "end_ms": 1600, "text": "Ciao a tutti voi"}])

    def test_merge_rejects_non_adjacent_other_source_and_overlong_results(self):
        a = {"id": C1, "start_ms": 0, "end_ms": 500, "text": "uno"}
        b = {"id": C2, "start_ms": 600, "end_ms": 900, "text": "due"}
        c = {"id": C3, "start_ms": 1000, "end_ms": 1500, "text": "tre"}
        other = [{"id": NEW, "start_ms": 0, "end_ms": 400, "text": "altro"}]
        p = montage(a, b, c, other=other)
        for bad in ({"caption_id": C1, "next_caption_id": C3}, {"caption_id": C2, "next_caption_id": C1},
                    {"caption_id": C3, "next_caption_id": NEW}, {"caption_id": C1, "next_caption_id": C1},
                    {"caption_id": C1}, {"caption_id": C1, "next_caption_id": C2, "x": 1}):
            with self.subTest(payload=bad), self.assertRaises(ProjectFormatError):
                p.append("caption.merge", bad)
        long_a = {"id": C1, "start_ms": 0, "end_ms": 2000, "text": "uno due tre quattro cinque sei sette"}
        long_b = {"id": C2, "start_ms": 2000, "end_ms": 4000, "text": "otto nove dieci undici dodici tredici"}
        with self.assertRaises(ProjectFormatError):
            montage(long_a, long_b).append("caption.merge", {"caption_id": C1, "next_caption_id": C2})
        dense_a = {"id": C1, "start_ms": 0, "end_ms": 900, "text": "a b c", "emphasis": [0, 1, 2]}
        dense_b = {"id": C2, "start_ms": 900, "end_ms": 1800, "text": "d e", "emphasis": [0, 1]}
        with self.assertRaises(ProjectFormatError):
            montage(dense_a, dense_b).append("caption.merge", {"caption_id": C1, "next_caption_id": C2})

    def test_split_then_merge_restores_the_original_cue(self):
        original = timed(emphasis=[0, 6])
        p = montage(original)
        for at in range(1, 7):
            with self.subTest(at_word=at):
                head, tail = split_caption(original, at, NEW)
                self.assertEqual(merge_captions(head, tail), original)
                split = p.append("caption.split", {"caption_id": C1, "at_word": at, "new_caption_id": NEW})
                back = split.append("caption.merge", {"caption_id": C1, "next_caption_id": NEW})
                self.assertEqual(cues(back), [original])


class HistoryAndCuts(unittest.TestCase):
    def test_undo_redo_and_reimport_replay_identically(self):
        p = montage(timed(emphasis=[1]))
        p = p.append("caption.split", {"caption_id": C1, "at_word": 3, "new_caption_id": NEW})
        p = p.append("caption.merge", {"caption_id": C1, "next_caption_id": NEW})
        p = p.append("caption.split", {"caption_id": C1, "at_word": 2, "new_caption_id": NEW2})
        replayed = ProjectTape.from_dict(json.loads(json.dumps(p.as_dict())))
        self.assertEqual(replayed.view, p.view)
        undone = p.undo()
        self.assertEqual(cues(undone), [timed(emphasis=[1])])
        self.assertEqual(undone.redo().view, p.view)
        self.assertEqual(ProjectTape.from_dict(undone.as_dict()).view, undone.view)

    def test_cut_after_split_keeps_each_part_readable(self):
        p = montage(timed()).append("caption.split", {"caption_id": C1, "at_word": 2, "new_caption_id": NEW})
        # Remove 1300–1900 ms: the comma clock and "l'API"/"e" disappear with the audio.
        p = p.append("clip.split", {"clip_id": "1"*32, "parts": [
            {"clip_id": "3"*32, "start_ms": 0, "end_ms": 1300}, {"clip_id": "4"*32, "start_ms": 1900, "end_ms": 10000}]})
        out = multi_output_captions(p)
        self.assertEqual([(c["id"], c["text"]) for c in out],
                         [(C1, "Configura Kubernetes"), (NEW, "il machine-learning 🚀")])
        self.assertEqual(out[1]["words"][0], w("il", 1350, 1400))  # 1950 - 600 removed ms

    def test_punctuation_only_fragment_is_not_shown_after_a_trim(self):
        cue = {"id": C1, "start_ms": 0, "end_ms": 2000, "text": "Ciao, mondo",
               "words": [w("Ciao", 0, 500), w(",", 600, 900), w("mondo", 1200, 1800)]}
        kept = remap_captions([cue], (Interval(550, 1000), Interval(1100, 2000)))
        self.assertEqual([c["text"] for c in kept], ["mondo"])

    def test_untimed_cue_across_a_cut_is_not_reflowed_by_guessing(self):
        plain = {"id": C1, "start_ms": 0, "end_ms": 2000, "text": "Senza tempi parola"}
        out = remap_captions([plain], (Interval(0, 800), Interval(1200, 2000)))
        self.assertEqual([c["text"] for c in out], [plain["text"], plain["text"]])


class LineEstimates(unittest.TestCase):
    CONFIG = {"font_size": 64, "font_family": "Arial", "outline_size": 4}

    def test_conservative_estimate_and_unknown_glyphs(self):
        short = cg.line_layout("Usa Kubernetes davvero", self.CONFIG)
        self.assertEqual((short["status"], short["lines"], short["line_limit"]), ("estimated", 1, 862))
        long = cg.line_layout("Oggi configuriamo Kubernetes, poi passiamo alle API REST del backend Node.js", self.CONFIG)
        self.assertGreater(long["lines"], 2)
        # Italian accents (precomposed or combining, NFC-normalized) are Latin and estimable.
        self.assertEqual(cg.line_layout("perché così è", self.CONFIG)["status"], "estimated")
        self.assertEqual(cg.line_layout("perché", self.CONFIG)["status"], "estimated")
        for text in ("Lancio 🚀", "東京で会おう", "مرحبا بكم", "a̲b"):
            with self.subTest(text=text):
                self.assertEqual(cg.line_layout(text, self.CONFIG)["status"], "unknown")
        # Wider fonts and bigger sizes never estimate narrower.
        base = cg.token_width_px("Kubernetes", 64, "Arial")
        self.assertLess(base, cg.token_width_px("Kubernetes", 64, "Verdana"))
        self.assertLess(base, cg.token_width_px("Kubernetes", 72, "Arial"))
        chars = cg.line_layout("uno due tre quattro", self.CONFIG, max_chars_per_line=8)
        self.assertEqual((chars["basis"], chars["lines"], chars["unit"]), ("chars", 3, "chars"))

    def test_limits_are_strict(self):
        self.assertEqual(cg.validate_limits(None), cg.DEFAULT_LIMITS)
        self.assertEqual(cg.validate_limits({"max_lines": 1})["max_lines"], 1)
        for bad in ({"max_lines": 3}, {"max_words": True}, {"x": 1}, [], {"min_duration_ms": 1500, "max_duration_ms": 1000},
                    {"max_chars_per_line": 11}):
            with self.subTest(limits=bad), self.assertRaises(ValueError):
                cg.validate_limits(bad)


def assess(p, limits=None):
    return mr.assess(p, sources=OK, render=ABSENT, limits=limits)


def caption_issues(result):
    return {i["code"]: i for i in result["issues"] if i["code"].startswith("caption")}


class ReadabilityChecks(unittest.TestCase):
    def test_lines_word_width_and_unknown_glyph_codes_are_text_free(self):
        lines = {"id": C1, "start_ms": 0, "end_ms": 6000,
                 "text": "Oggi configuriamo Kubernetes, poi passiamo alle API REST del backend"}
        wide = {"id": C2, "start_ms": 6000, "end_ms": 8000, "text": "Supercalifragilistichespiralidoso"}
        emoji = {"id": C3, "start_ms": 8000, "end_ms": 9500, "text": "Lancio 🚀"}
        p = montage(lines, wide, emoji).append("caption.configure", {"config": {
            "preset": "custom", "x_pct": 50, "y_pct": 78, "font_size": 72, "font_family": "Arial",
            "text_color": "#FFFFFF", "outline_color": "#000000", "outline_size": 4,
            "background": False, "background_color": "#000000"}})
        result = assess(p)
        found = caption_issues(result)
        self.assertEqual(found["caption_too_many_lines"]["measured"]["caption_id"], C1)
        self.assertGreater(found["caption_too_many_lines"]["measured"]["estimated_lines"], 2)
        self.assertEqual(found["caption_too_many_lines"]["candidate_command"]["type"], "caption.split")
        self.assertEqual(found["caption_word_too_wide"]["measured"]["caption_id"], C2)
        self.assertEqual(found["caption_width_unknown"]["severity"], "unknown")
        self.assertEqual(found["caption_width_unknown"]["measured"]["caption_ids"], [C3])
        dumped = json.dumps(result)
        for text in (lines["text"], wide["text"], "Kubernetes", "🚀", "Lancio"):
            self.assertNotIn(text, dumped)
        self.assertFalse(result["text_included"])

    def test_reading_speed_and_dwell_thresholds_follow_limits(self):
        fast = {"id": C1, "start_ms": 0, "end_ms": 1000, "text": "Ventidue caratteri qui"}
        brief = {"id": C2, "start_ms": 2000, "end_ms": 2500, "text": "Ok"}
        p = montage(fast, brief)
        self.assertTrue({"caption_reading_speed_high", "caption_too_short"} <= set(caption_issues(assess(p))))
        relaxed = cg.validate_limits({"max_chars_per_second": 25, "min_duration_ms": 400})
        found = caption_issues(assess(p, relaxed))
        self.assertNotIn("caption_reading_speed_high", found)
        self.assertNotIn("caption_too_short", found)
        strict = caption_issues(assess(p, cg.validate_limits({"max_lines": 1, "max_chars_per_line": 12})))
        self.assertEqual(strict["caption_too_many_lines"]["measured"]["basis"], "chars")


def long_timed(ident, start, text, gap_after=()):
    words, t = [], start
    for i, token in enumerate(text.split()):
        words.append(w(token, t, t + 300))
        t += 350 + (300 if i in gap_after else 0)
    return {"id": ident, "start_ms": start, "end_ms": t, "text": text, "words": words}


class GroupingProposal(unittest.TestCase):
    TEXT = "Oggi configuriamo Kubernetes, poi passiamo alle API REST del nostro backend Node.js"

    def fixture(self):
        long = long_timed(C1, 100, self.TEXT, gap_after=(2,))
        untimed = {"id": C2, "start_ms": long["end_ms"] + 200, "end_ms": long["end_ms"] + 5200,
                   "text": "Questa frase lunga non ha tempi parola verificati e supera i limiti"}
        e1 = {"id": C3, "start_ms": untimed["end_ms"] + 100, "end_ms": untimed["end_ms"] + 500, "text": "e poi",
              "words": [w("e", untimed["end_ms"] + 100, untimed["end_ms"] + 200),
                        w("poi", untimed["end_ms"] + 250, untimed["end_ms"] + 450)]}
        nxt = {"id": NEW, "start_ms": e1["end_ms"] + 100, "end_ms": e1["end_ms"] + 1100, "text": "proviamo tutto",
               "words": [w("proviamo", e1["end_ms"] + 100, e1["end_ms"] + 600),
                         w("tutto", e1["end_ms"] + 650, e1["end_ms"] + 1000)]}
        return montage(long, untimed, e1, nxt, end=20000)

    def test_deterministic_text_free_commands_that_apply_cleanly(self):
        p = self.fixture()
        first, second = assess(p)["caption_grouping"], assess(p)["caption_grouping"]
        self.assertEqual(first, second)
        self.assertFalse(first["text_included"] or first["auto_applied"])
        actions = [(s["action"], s["caption_id"]) for s in first["suggestions"]]
        self.assertEqual(actions, [("split", C1), ("merge", C3)])
        # Breaks at the comma + verified pause, never inside a technical term.
        splits = [c["payload"]["at_word"] for c in first["commands"] if c["type"] == "caption.split"]
        self.assertIn(3, splits)
        self.assertEqual(splits, sorted(splits, reverse=True))
        self.assertEqual(first["manual"], [{"caption_id": C2, "reasons": ["too_many_words", "too_long_on_screen",
                                                                          "too_many_lines"], "needs": "split_ms"}])
        for text in (self.TEXT, "Kubernetes", "Questa frase"):
            self.assertNotIn(text, json.dumps(first))
        applied = p
        for command in first["commands"]:
            applied = applied.append(command["type"], command["payload"])
        parts = [c for c in cues(applied) if c["id"] not in (C2,)]
        self.assertTrue(all("words" in c for c in parts))
        joined = " ".join(c["text"] for c in cues(applied) if c["start_ms"] < cues(p)[1]["start_ms"])
        self.assertEqual(joined, self.TEXT)  # no word lost or invented
        # Applying the proposal reaches a fixpoint for the cues it touched.
        again = assess(applied)["caption_grouping"]
        self.assertEqual([s["caption_id"] for s in again["suggestions"]], [])
        self.assertEqual([m["caption_id"] for m in again["manual"]], [C2])

    def test_limits_change_the_proposal_and_commands_are_capped(self):
        p = self.fixture()
        def parts(limits):
            grouping = assess(p, limits)["caption_grouping"]
            return next(s["parts"] for s in grouping["suggestions"] if s["caption_id"] == C1)
        self.assertGreater(parts(cg.validate_limits({"max_words": 3, "min_duration_ms": 300})), parts(None))
        many = [long_timed(f"{i:032x}", 100 + i * 5000, self.TEXT, gap_after=(2,)) for i in range(1, 16)]
        crowded = assess(montage(*many, end=20000))
        grouping = crowded["caption_grouping"]
        self.assertLessEqual(len(grouping["commands"]), cg.MAX_PROPOSED_COMMANDS)
        self.assertGreater(grouping["omitted_commands"], 0)
        self.assertTrue(any(not s["included"] for s in grouping["suggestions"]))

    def test_no_captions_means_no_proposal(self):
        p = ProjectTape(MULTI_SOURCE_MEDIA).append(
            "clip.add", {"clip_id": "1"*32, "source": A, "start_ms": 0, "end_ms": 4000})
        self.assertIsNone(assess(p)["caption_grouping"])


if __name__ == "__main__":
    unittest.main()
