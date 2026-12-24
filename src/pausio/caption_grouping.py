"""Deterministic caption readability estimates and grouping proposals (SP-02).

Pure functions, no model, no font files, no I/O. Two consumers:

* ``montage_readiness`` uses :func:`line_layout` to warn about cues that
  would wrap to more than ``max_lines`` lines, or hold a word wider than the
  safe text width, at the configured font size on the 1080x1920 canvas.
* :func:`propose` builds a read-only list of candidate ``caption.split`` /
  ``caption.merge`` commands from punctuation, *verified* word gaps and
  per-line limits. The Director/user dry-runs and applies them through the
  normal validate/apply path; nothing here mutates a project.

Width is an *estimate*, never a measurement: per-character advances are
deliberately generous averages for the allowlisted fonts in bold (the ASS
style is bold), so the estimate errs towards "too wide". Text with glyphs
whose advance cannot be estimated this way (emoji, CJK, combining marks,
non Latin/Greek/Cyrillic scripts) is reported as ``unknown``, never guessed.
Outputs carry IDs and numbers only, never caption text.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

from .captions import MAX_CAPTION_WORDS, MAX_EMPHASIS_PER_CUE, caption_tokens, word_token_groups

GROUPING_VERSION = 1
CANVAS_WIDTH_PX = 1080
# Same horizontal margins as the ASS Caption style (MarginL/MarginR).
ASS_MARGIN_PX = 105
# Generous average advances in em for bold sans text (Arial-like metrics).
_ADVANCE_EM = {"upper": 0.74, "lower": 0.58, "digit": 0.62, "space": 0.30, "narrow": 0.34, "other": 0.70}
_NARROW = set(".,;:!?'’\"()[]|-–·/")
# Relative width of each allowlisted family vs Arial (rounded up).
FONT_WIDTH_FACTOR = {
    "Arial": 1.0, "Helvetica Neue": 1.03, "Avenir Next": 1.06, "Verdana": 1.2,
    "Georgia": 1.1, "Courier New": 1.12, "Impact": 0.92, "Times New Roman": 0.96,
}
_ESTIMABLE_SCRIPTS = ("LATIN", "GREEK", "CYRILLIC", "DIGIT")
_SAFE_SYMBOLS = set("+=<>%&@#*€$£°~_")

# Readability defaults (documented in docs/UI_MCP_PARITY.md). Overridable per
# request through ``validate_limits``; never persisted in the project.
DEFAULT_LIMITS = {"max_lines": 2, "max_words": 8, "max_duration_ms": 4000,
                  "min_duration_ms": 700, "max_chars_per_second": 20}
LIMIT_RANGES = {"max_lines": (1, 2), "max_words": (2, MAX_CAPTION_WORDS),
                "max_duration_ms": (1000, 8000), "min_duration_ms": (300, 1500),
                "max_chars_per_second": (10, 30), "max_chars_per_line": (12, 42),
                # W2-A: opt-in lower bound of a readable block (absent = no bound).
                "min_words": (1, 6)}
# Named, opt-in limit presets (``caption_limits: {"preset": ...}``); explicit
# keys in the same object override the preset. "social_safe" targets blocks
# of 3-6 words for 9:16 social captions (W2-A).
LIMIT_PRESETS = {
    "social_safe": {**DEFAULT_LIMITS, "max_words": 6, "min_words": 3, "max_duration_ms": 3500},
}
MERGE_MAX_GAP_MS = 400
MAX_PROPOSED_COMMANDS = 24  # one atomic validate/apply batch
MAX_MANUAL = 64
_STRONG = re.compile(r"[.!?…]['’\")\]]*$")
_SOFT = re.compile(r"[,;:]['’\")\]]*$")
# A line should not end on a bare article/preposition/conjunction (IT/EN).
_WEAK_ENDINGS = frozenset("""
a ad al allo alla ai agli alle il lo la i gli le un uno una di da del dello della dei degli delle
in nel nello nella nei negli nelle su sul sullo sulla sui sugli sulle con per tra fra e ed o od ma che se
the an of to in on at for with by from and or but if as is
""".split())


def validate_limits(raw: object) -> dict[str, int]:
    """Strict optional overrides; unknown keys or out-of-range ints fail closed."""
    if raw is None:
        return dict(DEFAULT_LIMITS)
    if not isinstance(raw, dict) or set(raw) - set(LIMIT_RANGES) - {"preset"} or len(raw) > len(LIMIT_RANGES) + 1:
        raise ValueError("caption_limits: campi non validi.")
    preset = raw.get("preset")
    if "preset" in raw and (not isinstance(preset, str) or preset not in LIMIT_PRESETS):
        raise ValueError("caption_limits.preset: usa " + ", ".join(sorted(LIMIT_PRESETS)) + ".")
    limits = dict(LIMIT_PRESETS[preset] if preset else DEFAULT_LIMITS)
    for key, value in raw.items():
        if key == "preset":
            continue
        low, high = LIMIT_RANGES[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"caption_limits.{key}: intero tra {low} e {high}.")
        limits[key] = value
    if limits["min_duration_ms"] >= limits["max_duration_ms"]:
        raise ValueError("caption_limits: min_duration_ms deve essere minore di max_duration_ms.")
    if limits.get("min_words", 1) > limits["max_words"]:
        raise ValueError("caption_limits: min_words non può superare max_words.")
    if preset:
        limits["preset"] = preset
    return limits


def safe_width_px(config: dict | None) -> int:
    outline = (config or {}).get("outline_size", 4)
    return CANVAS_WIDTH_PX - 2 * ASS_MARGIN_PX - 2 * (outline if type(outline) is int else 4)


def _char_em(ch: str) -> float | None:
    if ch.isspace():
        return _ADVANCE_EM["space"]
    if ch in _NARROW:
        return _ADVANCE_EM["narrow"]
    if ch in _SAFE_SYMBOLS:
        return _ADVANCE_EM["other"]
    category = unicodedata.category(ch)
    if category.startswith("P"):
        return _ADVANCE_EM["narrow"]
    if not unicodedata.name(ch, "").startswith(_ESTIMABLE_SCRIPTS) or category.startswith("M"):
        return None
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return None
    if ch.isdigit():
        return _ADVANCE_EM["digit"]
    return _ADVANCE_EM["upper"] if ch.isupper() else _ADVANCE_EM["lower"]


def token_width_px(token: str, font_size: int, font_family: str) -> int | None:
    """Conservative advance of one token, or None when glyphs are not estimable."""
    total = 0.0
    for ch in unicodedata.normalize("NFC", token):
        em = _char_em(ch)
        if em is None:
            return None
        total += em
    return int(total * font_size * FONT_WIDTH_FACTOR.get(font_family, 1.2) + 0.999)


def line_layout(text: str, config: dict | None, *, max_chars_per_line: int | None = None) -> dict[str, Any]:
    """Greedy word wrap estimate: {status, basis, lines, widest_word, line_limit, unit}.

    status ``unknown`` means the text has glyphs whose width is not estimated.
    With ``max_chars_per_line`` the wrap counts characters instead of pixels
    (explicit creator limit). libass smart wrapping balances lines but keeps
    the greedy line count, so the count is the meaningful number.
    """
    config = config or {}
    size, family = config.get("font_size", 64), config.get("font_family", "Arial")
    factor = FONT_WIDTH_FACTOR.get(family, 1.2)
    width = safe_width_px(config)
    tokens = caption_tokens(text)
    basis = "chars" if max_chars_per_line is not None else "font_estimate"
    result = {"status": "unknown", "basis": basis, "lines": None, "widest_word": None,
              "line_limit": max_chars_per_line if max_chars_per_line is not None else width,
              "unit": "chars" if max_chars_per_line is not None else "px@1080x1920"}
    if max_chars_per_line is not None:
        sizes, space = [len(t) for t in tokens], 1
    else:
        measured = [token_width_px(t, size, family) for t in tokens]
        if any(m is None for m in measured):
            return result
        sizes, space = measured, int(_ADVANCE_EM["space"] * size * factor + 0.999)
    limit, lines, current = result["line_limit"], 0, None
    for item in sizes:
        if current is None or current + space + item > limit:
            lines, current = lines + 1, item
        else:
            current += space + item
    return {**result, "status": "estimated", "lines": lines, "widest_word": max(sizes, default=0)}


# ----------------------------------------------------------------- proposal

def _derived_id(cue_id: str, at_word: int, taken: set[str]) -> str:
    """Stable new caption id for a proposed split (same input -> same id)."""
    salt = 0
    while True:
        digest = hashlib.sha256(f"pausio.caption.split/1:{cue_id}:{at_word}:{salt}".encode()).hexdigest()[:32]
        if digest not in taken:
            taken.add(digest)
            return digest
        salt += 1


def _reasons(text: str, start: int, end: int, config: dict, limits: dict) -> list[str]:
    """Limit codes a (possibly hypothetical) cue violates; text never leaves."""
    out = []
    tokens = caption_tokens(text)
    if len(tokens) > limits["max_words"]:
        out.append("too_many_words")
    if end - start > limits["max_duration_ms"]:
        out.append("too_long_on_screen")
    layout = line_layout(text, config, max_chars_per_line=limits.get("max_chars_per_line"))
    if layout["status"] == "estimated" and layout["lines"] > limits["max_lines"]:
        out.append("too_many_lines")
    if end > start and len(text) * 1000 / (end - start) > limits["max_chars_per_second"]:
        out.append("reading_speed_high")
    return out


def _fits(text, start, end, config, limits):
    return not [r for r in _reasons(text, start, end, config, limits) if r != "reading_speed_high"]


SEGMENT_COST = 3.0  # each extra cue must be paid for by a good phrase boundary


def _boundary_gain(tokens, words, groups, k):
    """How natural a break before token k is: punctuation + verified pause."""
    gain = 0.0
    if _STRONG.search(tokens[k - 1]):
        gain += 3
    elif _SOFT.search(tokens[k - 1]):
        gain += 2
    elif tokens[k - 1] in ("-", "–", "—"):
        gain += 1
    gap = words[groups[k][0]]["start_ms"] - words[groups[k - 1][-1]]["end_ms"]
    gain += min(max(gap, 0), 600) / 200
    if tokens[k - 1].casefold().strip("'’") in _WEAK_ENDINGS:
        gain -= 1.5
    return gain


def _split_points(cue, config, limits):
    """Optimal boundaries (original token indexes) for a verified cue.

    Exhaustive dynamic programming over token boundaries (<= 12 tokens):
    every part must fit the limits and stay on screen >= min_duration_ms
    (part clocks come from the verified words, as the reducer will set
    them); total cost = SEGMENT_COST per part - boundary gains + 2 per
    one-word part, +1 per part above the reading speed. Ties resolve to the earliest boundary set. Returns [] when
    no partition satisfies the limits (nothing is proposed, never forced).
    """
    tokens = caption_tokens(cue["text"])
    groups = word_token_groups(cue["text"], cue.get("words"))
    words, n = cue["words"], len(tokens)

    def clock(k):
        return cue["start_ms"] if k == 0 else cue["end_ms"] if k == n else words[groups[k][0]]["start_ms"]

    best: list[tuple[float, list[int]] | None] = [None] * (n + 1)
    best[0] = (0.0, [])
    for j in range(1, n + 1):
        for i in range(j):
            if best[i] is None:
                continue
            start, end = clock(i), clock(j)
            if j - i < limits.get("min_words", 1) and n >= limits.get("min_words", 1):
                continue
            if end - start < limits["min_duration_ms"] or not _fits(" ".join(tokens[i:j]), start, end, config, limits):
                continue
            text = " ".join(tokens[i:j])
            # Splitting cannot slow speech down; prefer parts that stay readable.
            fast = len(text) * 1000 / (end - start) > limits["max_chars_per_second"]
            cost = best[i][0] + SEGMENT_COST + (2 if j - i == 1 and n > 1 else 0) + (1 if fast else 0)
            if i:
                cost -= _boundary_gain(tokens, words, groups, i)
            points = best[i][1] + ([i] if i else [])
            if best[j] is None or cost < best[j][0] - 1e-9:
                best[j] = (cost, points)
    return best[n][1] if best[n] is not None else []


def propose(tape_view, active_sources, config: dict | None, limits: dict) -> dict[str, Any]:
    """Read-only grouping suggestion for the active source captions.

    Splits only cues with verified word timing, at verified word boundaries
    (split time = next word's start; recorded by the reducer, not here).
    Untimed cues over a limit are listed under ``manual`` (a creator must
    choose ``split_ms``): Pausio never invents clocks. Merges join a short
    cue with its next cue of the same source when the gap is small, the
    first cue does not end a sentence, both have the same timing status and
    the joined cue fits every limit. Commands use only IDs and indexes.
    """
    config = config or {}
    taken = {c["id"] for entry in tape_view.source_captions for c in entry["cues"]}
    suggestions, manual = [], []
    for entry in tape_view.source_captions:
        if entry["sha256"] not in active_sources:
            continue
        cues = entry["cues"]
        split_ids = set()
        for cue in cues:
            reasons = [r for r in _reasons(cue["text"], cue["start_ms"], cue["end_ms"], config, limits)
                       if r != "reading_speed_high"]
            if not reasons or len(caption_tokens(cue["text"])) < 2:
                continue
            if word_token_groups(cue["text"], cue.get("words")) is None:
                manual.append({"caption_id": cue["id"], "reasons": reasons, "needs": "split_ms"})
                continue
            points = _split_points(cue, config, limits)
            if not points:
                continue
            split_ids.add(cue["id"])
            # Descending order keeps every at_word relative to the original cue.
            commands = [{"type": "caption.split", "payload": {
                "caption_id": cue["id"], "at_word": k, "new_caption_id": _derived_id(cue["id"], k, taken)}}
                for k in sorted(points, reverse=True)]
            suggestions.append({"action": "split", "caption_id": cue["id"], "reasons": reasons,
                                "parts": len(points) + 1, "commands": commands})
        index = 0
        while index + 1 < len(cues):
            first, second = cues[index], cues[index + 1]
            timed = [word_token_groups(c["text"], c.get("words")) is not None for c in (first, second)]
            # Only a dwell below the minimum makes a fragment "short": every part
            # proposed by a split already satisfies it, so applying a proposal
            # never triggers a merge of its own parts (the proposal is a fixpoint).
            # Opt-in min_words (W2-A "blocks" target): fewer words is also short.
            short = [c["end_ms"] - c["start_ms"] < limits["min_duration_ms"]
                     or len(caption_tokens(c["text"])) < limits.get("min_words", 1) for c in (first, second)]
            emphasis = len(first.get("emphasis") or ()) + len(second.get("emphasis") or ())
            joined = " ".join(caption_tokens(first["text"]) + caption_tokens(second["text"]))
            words = len(first.get("words") or ()) + len(second.get("words") or ())
            if (first["id"] not in split_ids and second["id"] not in split_ids and any(short)
                    and first.get("mode") == second.get("mode")
                    and timed[0] == timed[1] and 0 <= second["start_ms"] - first["end_ms"] <= MERGE_MAX_GAP_MS
                    and not _STRONG.search(caption_tokens(first["text"])[-1])
                    and emphasis <= MAX_EMPHASIS_PER_CUE and (not timed[0] or words <= MAX_CAPTION_WORDS)
                    and len(caption_tokens(joined)) <= limits["max_words"]
                    and _fits(joined, first["start_ms"], second["end_ms"], config, limits)
                    and line_layout(joined, config, max_chars_per_line=limits.get("max_chars_per_line"))["status"] == "estimated"):
                suggestions.append({"action": "merge", "caption_id": first["id"], "next_caption_id": second["id"],
                                    "reasons": ["short_fragment"], "parts": 1, "commands": [{
                                        "type": "caption.merge",
                                        "payload": {"caption_id": first["id"], "next_caption_id": second["id"]}}]})
                index += 2
            else:
                index += 1
    commands, omitted = [], 0
    for item in suggestions:
        if len(commands) + len(item["commands"]) <= MAX_PROPOSED_COMMANDS:
            commands += item["commands"]
            item["included"] = True
        else:
            omitted += len(item["commands"])
            item["included"] = False
    return {"version": GROUPING_VERSION, "limits": dict(limits), "suggestions": suggestions,
            "commands": commands, "omitted_commands": omitted, "manual": manual[:MAX_MANUAL],
            "manual_omitted": max(0, len(manual) - MAX_MANUAL), "text_included": False, "auto_applied": False}


__all__ = ["DEFAULT_LIMITS", "LIMIT_RANGES", "line_layout", "propose",
           "safe_width_px", "token_width_px", "validate_limits"]
