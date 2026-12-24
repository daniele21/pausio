"""Reviewable social captions with explicit source->output timeline mapping.

Pure functions: model results are drafts, captions are typed project commands.
No model dependency, FFmpeg subprocess or I/O in this module.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from pausio.domain import Interval
from pausio.word_alignment import complete_words

CAPTION_STYLES = ("social", "minimal", "boxed", "kinetic", "word_focus")
# Explicit allowlist is shared by the Studio UI and ASS renderer. Model/ASR
# cannot inject arbitrary ASS font-name delimiters or escape sequences.
# FFmpeg/libass resolves these families from fonts installed on the device.
CAPTION_FONTS = (
    "Arial", "Helvetica Neue", "Avenir Next", "Verdana",
    "Georgia", "Courier New", "Impact", "Times New Roman",
)
DEFAULT_CAPTION_FONT = "Arial"
CAPTION_PRESETS = {
    "social": {"preset": "social", "x_pct": 50, "y_pct": 80, "font_size": 64,
               "font_family": DEFAULT_CAPTION_FONT,
               "text_color": "#FFFFFF", "outline_color": "#000000",
               "outline_size": 4, "background": False, "background_color": "#000000"},
    "minimal": {"preset": "minimal", "x_pct": 50, "y_pct": 82, "font_size": 48,
                "font_family": DEFAULT_CAPTION_FONT,
                "text_color": "#FFFFFF", "outline_color": "#000000",
                "outline_size": 3, "background": False, "background_color": "#000000"},
    "boxed": {"preset": "boxed", "x_pct": 50, "y_pct": 76, "font_size": 56,
              "font_family": DEFAULT_CAPTION_FONT,
              "text_color": "#FFFFFF", "outline_color": "#000000",
              "outline_size": 3, "background": True, "background_color": "#161616"},
    "kinetic": {"preset": "kinetic", "x_pct": 50, "y_pct": 78, "font_size": 72,
                "font_family": DEFAULT_CAPTION_FONT,
                "text_color": "#FFFFFF", "outline_color": "#000000",
                "outline_size": 4, "background": False, "background_color": "#000000"},
    "word_focus": {"preset": "word_focus", "x_pct": 50, "y_pct": 78, "font_size": 68,
                   "font_family": DEFAULT_CAPTION_FONT,
                   "text_color": "#FFFFFF", "outline_color": "#000000",
                   "outline_size": 4, "background": False, "background_color": "#000000"},
}
CAPTION_CONFIG_FIELDS = frozenset(CAPTION_PRESETS["social"])
CAPTION_CONFIG_RANGES = {
    "x_pct": (15, 85), "y_pct": (15, 85),
    "font_size": (32, 100), "outline_size": (0, 10),
}
_COLOR_RE = re.compile(r"^#[0-9A-F]{6}$")
# Opt-in keys (SP-03 style profiles), accepted only with preset "custom".
# Absent keys keep the legacy rendering exactly: behaviour from the preset,
# fixed key-term colour, bold (700) caption weight.
CAPTION_BEHAVIORS = ("static", "kinetic", "word_focus")
CAPTION_WEIGHTS = (400, 500, 600, 700, 800)
# W2-A: ``shadow_size`` (opt-in, custom only) sets the ASS drop shadow depth;
# when present a non-boxed caption gets a discreet half-transparent shadow.
# Absent = legacy fixed 1 px shadow at the background colour (alpha 0x30).
CAPTION_SHADOW_RANGE = (0, 4)
CAPTION_OPTIONAL_FIELDS = frozenset({"behavior", "emphasis_color", "font_weight", "shadow_size"})
_DISCREET_SHADOW_ALPHA = "80"

# W2-A per-cue caption mode (v11 ``caption.mode.set``). Stored on a source cue
# as ``mode``; absent = the cue follows the configured behaviour exactly as
# before (replay-compatible, byte-identical ASS).
#   static      uniform text: no key-term colour, no animation ("no highlight")
#   semantic    key-term colour from ``emphasis`` only, static timing
#   word_focus  current word highlighted ONLY from verified word clocks; a cue
#               without them renders exactly like ``semantic`` (never guessed)
CAPTION_MODES = ("static", "semantic", "word_focus")
CAPTION_MODE_INHERIT = "inherit"
MAX_MODE_IDS = 100
# Readiness: more consecutive rendered word-focus cues than this is overuse.
WORD_FOCUS_MAX_CONSECUTIVE = 3


def validate_caption_config(raw: object) -> dict[str, Any]:
    """Strictly validate normalized style data for project replay and FFmpeg."""
    # Projects created before font selection did not contain font_family.
    # Normalize only this known legacy omission. Other unknown/missing fields
    # remain rejected; replay of older .pausio.json stays deterministic.
    old_fields = CAPTION_CONFIG_FIELDS - {"font_family"}
    optional = set(raw) - CAPTION_CONFIG_FIELDS if isinstance(raw, dict) else set()
    if not isinstance(raw, dict) or (set(raw) - optional) not in (
        CAPTION_CONFIG_FIELDS, old_fields
    ) or not optional <= CAPTION_OPTIONAL_FIELDS or (optional and raw.get("preset") != "custom"):
        raise ValueError("Configurazione sottotitoli incompleta o non valida.")
    if "behavior" in raw and (not isinstance(raw["behavior"], str) or raw["behavior"] not in CAPTION_BEHAVIORS):
        raise ValueError("Animazione sottotitoli non supportata.")
    if "emphasis_color" in raw and (not isinstance(raw["emphasis_color"], str)
                                    or not _COLOR_RE.fullmatch(raw["emphasis_color"])):
        raise ValueError("emphasis_color: usa un colore esadecimale #RRGGBB.")
    if "font_weight" in raw and (type(raw["font_weight"]) is not int or raw["font_weight"] not in CAPTION_WEIGHTS):
        raise ValueError("font_weight: usa 400, 500, 600, 700 o 800.")
    low, high = CAPTION_SHADOW_RANGE
    if "shadow_size" in raw and (type(raw["shadow_size"]) is not int or not low <= raw["shadow_size"] <= high):
        raise ValueError(f"shadow_size: inserisci un intero tra {low} e {high}.")
    config = {"font_family": DEFAULT_CAPTION_FONT, **raw}
    preset = config["preset"]
    if not isinstance(preset, str) or preset not in (*CAPTION_STYLES, "custom"):
        raise ValueError("Preset sottotitoli sconosciuto.")
    for key, (minimum, maximum) in CAPTION_CONFIG_RANGES.items():
        if type(config[key]) is not int or not minimum <= config[key] <= maximum:
            raise ValueError(f"{key}: inserisci un intero tra {minimum} e {maximum}.")
    for key in ("text_color", "outline_color", "background_color"):
        if not isinstance(config[key], str) or not _COLOR_RE.fullmatch(config[key]):
            raise ValueError(f"{key}: usa un colore esadecimale #RRGGBB.")
    if type(config["background"]) is not bool:
        raise ValueError("Il valore di sfondo deve essere vero o falso.")
    if not isinstance(config["font_family"], str) or config["font_family"] not in CAPTION_FONTS:
        raise ValueError("Font sottotitoli non supportato. Scegli uno dei font disponibili.")
    if preset != "custom" and config != CAPTION_PRESETS[preset]:
        raise ValueError("Modifiche al preset richiedono Personalizzato.")
    return dict(config)


def default_caption_config(preset: str = "social") -> dict[str, Any]:
    if preset not in CAPTION_STYLES:
        raise ValueError("Preset sottotitoli sconosciuto.")
    return dict(CAPTION_PRESETS[preset])

MAX_CAPTIONS = 500
MAX_CAPTION_LENGTH = 300
MAX_CAPTION_WORDS = 12
# Selective key-term emphasis (v11 ``caption.emphasis.set``). Indexes address
# the whitespace-separated tokens of the cue text. Hard cap is a validation
# bound; readiness warns earlier (see EMPHASIS_READABLE_MAX).
MAX_EMPHASIS_PER_CUE = 4
EMPHASIS_READABLE_MAX = 2
KEY_EMPHASIS_COLOR = "#4DE3FF"
_KEY_EMPHASIS_FALLBACK = "#FFCD65"
_FOCUS_COLOR = "#FFCD65"
_ATTACHED = ",.;:!?%"


def caption_tokens(text: str) -> list[str]:
    """Display tokens addressed by emphasis indexes: whitespace-split text."""
    return text.split()


def _token_key(token: str) -> str:
    folded = unicodedata.normalize("NFC", token).casefold()
    stripped = "".join(ch for ch in folded if not unicodedata.category(ch).startswith("P"))
    return stripped or folded


def _joined_words(texts: list[str]) -> str:
    return re.sub(r"\s+([,.;:!?%])", r"\1", " ".join(texts))


def word_token_groups(text: str, words: list[dict] | None) -> list[list[int]] | None:
    """Verified word indexes composing each display token of ``text``.

    Mirrors the join rule used to build cue text from ASR words (a word that
    starts with ``,.;:!?%`` attaches to the previous token). Returns None when
    a word holds whitespace or the words do not rebuild the text exactly, so
    callers fall back to "untimed" instead of guessing.
    """
    if not words:
        return None
    groups: list[list[int]] = []
    for index, word in enumerate(words):
        value = word.get("text") if isinstance(word, dict) else None
        if not isinstance(value, str) or not value or value != value.strip() or len(value.split()) != 1:
            return None
        if groups and value[0] in _ATTACHED:
            groups[-1].append(index)
        else:
            groups.append([index])
    tokens = caption_tokens(text)
    rebuilt = ["".join(words[i]["text"] for i in group) for group in groups]
    if rebuilt != tokens or _joined_words([w["text"] for w in words]) != text:
        return None
    return groups


def correct_caption(cue: dict, text: str, *, keep_word_timing: bool = True) -> dict:
    """Apply a text correction, keeping only timing that maps one-to-one.

    Old and new display tokens are aligned with a deterministic difflib diff on
    case/punctuation-normalized tokens. A new token inherits the exact verified
    clock of its old token only inside ``equal`` blocks or equal-length
    ``replace`` blocks (a spelling fix keeps its slot). Inserted tokens and
    unequal replacements have no verified clock: the whole cue then becomes
    untimed (no partial ``words``), so cut checks and the renderer never treat
    it as aligned. Deleted tokens simply disappear. Emphasis follows the same
    mapping; emphasis on removed or re-written (unmapped) tokens is dropped.

    ``keep_word_timing=False`` is the legacy ``caption.correct`` payload: all
    word clocks are dropped (replay compatibility), emphasis is still re-mapped.
    """
    old_tokens, new_tokens = caption_tokens(cue["text"]), caption_tokens(text)
    matcher = SequenceMatcher(None, [_token_key(t) for t in old_tokens],
                              [_token_key(t) for t in new_tokens], autojunk=False)
    mapping: dict[int, int] = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for k in range(j2 - j1):
                mapping[j1 + k] = i1 + k
    result = {k: v for k, v in cue.items() if k not in ("words", "emphasis")}
    result["text"] = text
    emphasized = set(cue.get("emphasis") or ())
    kept = sorted(j for j, i in mapping.items() if i in emphasized)
    if kept:
        result["emphasis"] = kept
    groups = word_token_groups(cue["text"], cue.get("words"))
    if keep_word_timing and groups is not None and len(mapping) == len(new_tokens) and new_tokens:
        words = [{"text": new_tokens[j],
                  "start_ms": min(cue["words"][w]["start_ms"] for w in groups[mapping[j]]),
                  "end_ms": max(cue["words"][w]["end_ms"] for w in groups[mapping[j]])}
                 for j in range(len(new_tokens))]
        if len(words) <= MAX_CAPTION_WORDS and _joined_words([w["text"] for w in words]) == text:
            result["words"] = words
    return result


def validate_emphasis(raw: object, text: str) -> list[int]:
    """Canonical (sorted, unique) bounded token indexes for ``text``."""
    count = len(caption_tokens(text))
    if (not isinstance(raw, list) or len(raw) > MAX_EMPHASIS_PER_CUE
            or any(type(i) is not int or not 0 <= i < count for i in raw)
            or len(set(raw)) != len(raw)):
        raise ValueError(
            f"Enfasi: fino a {MAX_EMPHASIS_PER_CUE} indici di parola distinti del sottotitolo.")
    return sorted(raw)


def emphasis_density(cue: dict) -> tuple[int, int]:
    """(emphasized tokens, total tokens) for the readability guard."""
    return len(cue.get("emphasis") or ()), len(caption_tokens(cue["text"]))


def _text(words: list[str]) -> str:
    joined = " ".join(part.strip() for part in words if part.strip())
    return re.sub(r"\s+([,.;:!?%])", r"\1", joined).strip()


def propose_captions(
    transcript: dict[str, Any], *, source_duration_ms: int
) -> list[dict[str, Any]]:
    """Break real word alignments into readable short cues.

    If word timestamps are absent, keep the original *segment* interval;
    never fabricate word timings by distributing text across time.
    """
    if not isinstance(transcript, dict) or not isinstance(
        transcript.get("segments"), list
    ):
        raise ValueError("Trascrizione non valida per creare sottotitoli.")
    proposed: list[dict[str, Any]] = []
    for segment in transcript["segments"]:
        if not isinstance(segment, dict):
            raise ValueError("Segmento trascritto non valido.")
        start, end = segment.get("start_ms"), segment.get("end_ms")
        if type(start) is not int or type(end) is not int or not (
            0 <= start < end <= source_duration_ms + 2000
        ):
            raise ValueError("Timestamp della trascrizione non validi.")
        end = min(end, source_duration_ms)
        if end <= start:
            continue
        words = complete_words(segment, source_duration_ms)
        if words:
            chunk: list[dict] = []

            def flush() -> None:
                if not chunk:
                    return
                cue = {
                    "start_ms": chunk[0]["start_ms"],
                    "end_ms": chunk[-1]["end_ms"],
                    "text": _text([w["text"] for w in chunk]),
                    "words": [dict(w) for w in chunk],
                }
                if cue["text"] and cue["end_ms"] > cue["start_ms"]:
                    # Some ASR engines emit overlapping word clocks. Preserve
                    # the caption text but never certify ambiguous alignment.
                    previous = cue["start_ms"]
                    for word in cue["words"]:
                        if word["start_ms"] < previous or word["end_ms"] > cue["end_ms"]:
                            cue.pop("words", None)
                            break
                        previous = word["end_ms"]
                    proposed.append(cue)
                chunk.clear()

            for word in words:
                if not isinstance(word, dict):
                    raise ValueError("Parola ASR non valida.")
                a, b, value = (
                    word.get("start_ms"), word.get("end_ms"), word.get("text")
                )
                if type(a) is not int or type(b) is not int or not isinstance(value, str):
                    raise ValueError("Timestamp delle parole non validi.")
                a, b = max(start, a), min(end, b)
                if b <= a or not value.strip():
                    continue
                if chunk and (
                    len(chunk) >= 6
                    or b - chunk[0]["start_ms"] > 2800
                    or len(_text([w["text"] for w in chunk] + [value])) > 46
                ):
                    flush()
                chunk.append({"start_ms": a, "end_ms": b, "text": value})
                if re.search(r"[.!?]$", value.strip()) and len(chunk) >= 3:
                    flush()
            flush()
        else:
            value = segment.get("text", "")
            if not isinstance(value, str):
                raise ValueError("Testo trascritto non valido.")
            if value.strip():
                proposed.append({
                    "start_ms": start, "end_ms": end, "text": value.strip()
                })
        if len(proposed) > MAX_CAPTIONS:
            raise ValueError(
                "Troppi sottotitoli per un singolo progetto (massimo 500)."
            )
    # Preserve original timestamps. If ASR intervals overlap, clip the next
    # display interval, never move words beyond their documented timestamps.
    cleaned = []
    for cue in sorted(proposed, key=lambda c: (c["start_ms"], c["end_ms"])):
        begin = max(cleaned[-1]["end_ms"], cue["start_ms"]) if cleaned else cue["start_ms"]
        if begin >= cue["end_ms"]:
            continue
        if len(cue["text"]) > MAX_CAPTION_LENGTH:
            raise ValueError("Un sottotitolo è troppo lungo: correggi la trascrizione.")
        aligned = cue.get("words")
        if aligned and begin > cue["start_ms"]:
            # A clipped ASR segment has no complete verified word coverage;
            # never publish timings outside the actual display cue.
            aligned = None
        item = {**cue, "start_ms": begin}
        if aligned is None:
            item.pop("words", None)
        cleaned.append(item)
    return cleaned


def _emphasized_words(cue: dict) -> set[int]:
    groups = word_token_groups(cue["text"], cue.get("words")) or []
    emphasis = set(cue.get("emphasis") or ())
    return {w for token, group in enumerate(groups) if token in emphasis for w in group}


def remap_captions(
    cues: tuple[dict, ...] | list[dict], keep: tuple[Interval, ...],
) -> list[dict]:
    """Intersect captions with KEEP segments, then map to concatenated output ms.

    A cue crossing a removed pause is split at the output boundary.
    Discarded words entirely inside a removed interval never reappear.
    """
    output: list[dict] = []
    offset = 0
    for segment in keep:
        for cue in cues:
            start = max(segment.start_ms, cue["start_ms"])
            end = min(segment.end_ms, cue["end_ms"])
            if end <= start:
                continue
            mapped_start = offset + start - segment.start_ms
            mapped_end = offset + end - segment.start_ms
            if output and mapped_start < output[-1]["end_ms"]:
                mapped_start = output[-1]["end_ms"]
            if mapped_end - mapped_start < 80:
                continue
            aligned = cue.get("words")
            clipped_words = []
            # Emphasis rides on verified words through a cut: a kept word of an
            # emphasized token keeps its token emphasized in the output text.
            emphasized = _emphasized_words(cue) if aligned else set()
            kept_emphasis = set()
            if aligned:
                for index, word in enumerate(aligned):
                    # A clipped partial word must not become a fabricated
                    # full-word highlight in the output timeline.
                    if start <= word["start_ms"] and word["end_ms"] <= end:
                        if index in emphasized:
                            kept_emphasis.add(len(clipped_words))
                        clipped_words.append({
                            "start_ms": offset + word["start_ms"]-segment.start_ms,
                            "end_ms": offset + word["end_ms"]-segment.start_ms,
                            "text": word["text"]
                        })
            if aligned and not clipped_words:
                continue
            # Safe reflow after trims (SP-02): a timed fragment whose kept words
            # are only punctuation (e.g. an ASR "," word left between two cuts)
            # is not readable text; drop it like a fragment without words.
            if clipped_words and all(unicodedata.category(ch).startswith("P") or ch.isspace()
                                     for w in clipped_words for ch in w["text"]):
                continue
            mapped = {
                "id": cue["id"], "start_ms": mapped_start, "end_ms": mapped_end,
                "text": _text([w["text"] for w in clipped_words])
                        if aligned else cue["text"],
            }
            if clipped_words:
                mapped["words"] = clipped_words
                groups = word_token_groups(mapped["text"], clipped_words) or []
                emphasis = [t for t, group in enumerate(groups) if kept_emphasis.intersection(group)]
            else:
                emphasis = list(cue.get("emphasis") or ())
            if emphasis:
                mapped["emphasis"] = emphasis
            if "mode" in cue:
                mapped["mode"] = cue["mode"]
            output.append(mapped)
        offset += segment.end_ms - segment.start_ms
    return output


def _ass_time(ms: int) -> str:
    hundredths = max(0, ms // 10)
    return (
        f"{hundredths // 360000}:"
        f"{hundredths // 6000 % 60:02d}:"
        f"{hundredths // 100 % 60:02d}."
        f"{hundredths % 100:02d}"
    )


def _ass_text(value: str) -> str:
    # No ASS override injection: braces and backslash commands are stripped.
    clean = value.replace("\\", "").replace("{", "").replace("}", "")
    clean = re.sub(r"[\x00-\x1f\x7f]", " ", clean)
    return clean.strip()


def _ass_color(rgb: str, *, alpha: str = "00") -> str:
    """ASS requires the AABBGGRR color channel order."""
    return f"&H{alpha}{rgb[5:7]}{rgb[3:5]}{rgb[1:3]}".upper()


def _render_emphasis(cue: dict, count: int) -> set[int]:
    """Emphasis indexes the renderer trusts; malformed rows render plain."""
    raw = cue.get("emphasis")
    if (not isinstance(raw, list) or len(raw) > MAX_EMPHASIS_PER_CUE
            or any(type(i) is not int or not 0 <= i < count for i in raw)):
        return set()
    return set(raw)


def _verified_token_clocks(cue: dict, start: int, end: int) -> list[tuple[int, int, int]]:
    """(token index, start, end) from verified word clocks, clamped to the cue.

    Defense in depth: words must be integer, ordered, non-overlapping and
    rebuild the text exactly; otherwise nothing is animated (never guessed).
    """
    words = cue.get("words")
    groups = word_token_groups(cue["text"], words)
    if groups is None:
        return []
    previous = None
    for word in words:
        a, b = word.get("start_ms"), word.get("end_ms")
        if type(a) is not int or type(b) is not int or a < 0 or b <= a or (
                previous is not None and a < previous):
            return []
        previous = b
    if words[-1]["end_ms"] > end:
        return []
    clocks = []
    for token, group in enumerate(groups):
        a = max(start, words[group[0]]["start_ms"])
        b = min(end, words[group[-1]]["end_ms"])
        if b - a >= 50:
            clocks.append((token, a, b))
    return clocks


def _cue_mode(cue: dict) -> str | None:
    """Stored per-cue mode the renderer trusts; malformed values = inherit."""
    mode = cue.get("mode")
    return mode if isinstance(mode, str) and mode in CAPTION_MODES else None


def _config_behavior(config: dict | None) -> str:
    config = config or {}
    return config.get("behavior", config.get("preset", "social"))


def cue_render_mode(cue: dict, config: dict | None) -> dict[str, Any]:
    """How ``ass_document`` renders one OUTPUT cue (text-free, for readiness/UI).

    ``requested`` is the cue's own mode or, when absent, the label of the
    configured behaviour (static -> semantic, kinetic, word_focus).
    ``rendered`` is what actually draws: a requested ``word_focus`` without
    verified word clocks renders ``semantic`` (``fallback`` True).
    """
    explicit = _cue_mode(cue)
    behavior = _config_behavior(config)
    requested = explicit or ("word_focus" if behavior == "word_focus" else
                             "kinetic" if behavior == "kinetic" else "semantic")
    rendered = requested
    if requested == "word_focus" and not _verified_token_clocks(cue, cue["start_ms"], cue["end_ms"]):
        rendered = "semantic"
    return {"requested": requested, "rendered": rendered, "explicit": explicit is not None,
            "fallback": rendered != requested}


CAPTION_LINE_HEIGHT = 1.25
CAPTION_MARGIN_X = 105  # Style MarginL/MarginR below


def caption_box(source: Any, *, lines: int = 2) -> dict[str, Any]:
    """Caption band geometry on the 1080x1920 libass canvas (W2-A).

    ``source`` is a caption config dict or a ``ProjectTape`` (its current
    caption config, preset defaults when unset). Returns the rectangle the
    centred (\\an5) caption block can occupy with ``lines`` lines (1-3):
    full wrap width between the ASS margins, ``lines`` x font size x 1.25
    line height, plus outline on every side and the drop shadow offset on the
    right/bottom. It is a deterministic *estimate* of the band, not a glyph
    measurement; per-cue extents live in ``montage_layout``. Callers (platform
    safe areas, face clearance) should treat it as the caption's reserved zone.
    """
    if isinstance(source, dict):
        config = source
    else:
        view = source.view
        config = view.caption_config or default_caption_config(view.caption_style)
    config = validate_caption_config(config)
    if type(lines) is not int or not 1 <= lines <= 3:
        raise ValueError("caption_box: lines tra 1 e 3.")
    cx, cy = config["x_pct"] * 1080 / 100, config["y_pct"] * 1920 / 100
    outline, shadow = config["outline_size"], config.get("shadow_size", 1)
    half_w = (1080 - 2 * CAPTION_MARGIN_X) / 2
    half_h = lines * config["font_size"] * CAPTION_LINE_HEIGHT / 2
    x0, y0 = cx - half_w - outline, cy - half_h - outline
    x1, y1 = cx + half_w + outline + shadow, cy + half_h + outline + shadow
    rect = [max(0, int(x0)), max(0, int(y0)), min(1080, -int(-x1 // 1)), min(1920, -int(-y1 // 1))]
    return {"rect": rect, "x": rect[0], "y": rect[1], "width": rect[2] - rect[0], "height": rect[3] - rect[1],
            "anchor": {"x": round(cx), "y": round(cy), "align": "an5"}, "lines": lines,
            "font_size": config["font_size"], "outline_size": outline, "shadow_size": shadow,
            "canvas": [1080, 1920], "unit": "px@1080x1920", "geometry": "estimated_band"}


def ass_document(
    cues: list[dict], *, style: str = "social",
    settings: dict[str, Any] | None = None
) -> str:
    """Produce UTF-8 ASS cues for FFmpeg libass burning, at 1080x1920 coords."""
    config = validate_caption_config(
        settings if settings is not None else default_caption_config(style)
    )
    font_size = config["font_size"]
    font_family = config["font_family"]
    outline = config["outline_size"]
    x = round(config["x_pct"] * 1080 / 100)
    y = round(config["y_pct"] * 1920 / 100)
    border_style = 3 if config["background"] else 1
    foreground = _ass_color(config["text_color"])
    stroke = _ass_color(config["outline_color"])
    background = _ass_color(config["background_color"], alpha="30")
    # Legacy configs: behaviour = preset, bold (-1), fixed key colour.
    behavior = config.get("behavior", config["preset"])
    weight = config.get("font_weight", 700)
    bold = "-1" if weight == 700 else "0" if weight == 400 else str(weight)
    shadow = config.get("shadow_size", 1)
    if "shadow_size" in config and not config["background"]:
        background = _ass_color(config["background_color"], alpha=_DISCREET_SHADOW_ALPHA)
    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        "PlayResX: 1080\nPlayResY: 1920\nScaledBorderAndShadow: yes\n"
        "WrapStyle: 0\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Caption,{font_family},{font_size},{foreground},{foreground},"
        f"{stroke},{background},{bold},0,0,0,100,100,0,0,"
        f"{border_style},{outline},{shadow},5,105,105,0,1\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
        "MarginV, Effect, Text\n"
    )
    key = _ass_color(config["emphasis_color"] if "emphasis_color" in config else
                     KEY_EMPHASIS_COLOR if config["text_color"] != KEY_EMPHASIS_COLOR
                     else _KEY_EMPHASIS_FALLBACK)
    focus = _ass_color(_FOCUS_COLOR)
    position = f"{{\\an5\\pos({x},{y})}}"

    def line(tokens: list[str], emphasis: set[int], active: int | None = None,
             pop: int | None = None) -> str:
        # Fixed allowlisted override tags only; tokens are already escaped.
        parts = []
        for index, token in enumerate(tokens):
            if not token:
                continue
            if index == active:
                tags = "\\c" + focus + ("\\3c" + key if index in emphasis else "")
            elif index == pop:
                tags = "\\3c" + key + "\\blur2"
            elif index in emphasis:
                tags = "\\c" + key
            else:
                parts.append(token)
                continue
            parts.append("{" + tags + "}" + token +
                         "{\\c" + foreground + "\\3c" + stroke + "\\blur0}")
        return " ".join(parts)

    events = []
    for cue in cues:
        start, end = cue["start_ms"], cue["end_ms"]
        if end - start < 80:
            continue
        value = _ass_text(cue["text"])
        if not value:
            continue
        tokens = [_ass_text(token) for token in caption_tokens(cue["text"])]
        # Per-cue mode (W2-A): absent keeps the configured behaviour exactly.
        mode = _cue_mode(cue)
        cue_behavior = behavior if mode is None else "word_focus" if mode == "word_focus" else "static"
        emphasis = set() if mode == "static" else _render_emphasis(cue, len(tokens))
        timed = _verified_token_clocks(cue, start, end)
        # This is a phrase entrance, not synthesized per-word alignment.
        # Source times remain authoritative and ASS tags are allowlisted.
        up = down = 0
        if cue_behavior == "kinetic":
            up = min(180, max(50, (end - start) // 3))
            down = min(110, max(30, (end - start) // 5))
            motion = (f"\\fscx86\\fscy86\\fad({up},{down})"
                      f"\\t(0,{up},\\fscx100\\fscy100)")
        else:
            motion = ""
        # Static key-term emphasis needs no timing: colour only, all presets.
        base = line(tokens, emphasis) if emphasis else value
        events.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},"
            f"Caption,,0,0,0,,{{\\an5\\pos({x},{y}){motion}}}{base}\n"
        )
        overlays = []
        if cue_behavior == "word_focus":
            # Highlight only timed, verified words. Full-phrase base text
            # remains stable in gaps; overlays use a fixed local ASS
            # template and exact word starts/ends, never estimated timing.
            overlays = [(a, b, line(tokens, emphasis, active=token)) for token, a, b in timed]
        elif cue_behavior == "kinetic":
            # Animated emphasis pulse only for an emphasized token with a
            # verified clock, after the phrase entrance and before its fade.
            overlays = [(max(a, start + up), min(b, end - down), line(tokens, emphasis, pop=token))
                        for token, a, b in timed if token in emphasis]
        for a, b, text in overlays:
            if b - a >= 50:
                events.append(
                    f"Dialogue: 1,{_ass_time(a)},{_ass_time(b)},"
                    f"Caption,,0,0,0,,{position}{text}\n"
                )
    return header + "".join(events)


# ---------------------------------------------------------------- grouping
# v11 ``caption.split`` / ``caption.merge`` (SP-02). Pure helpers used by the
# reducer; bounds are re-validated there by ``_captions``. Word indexes are
# the whitespace tokens of the source cue text (same address as emphasis).
MIN_CAPTION_PART_MS = 100


def split_caption(cue: dict, at_word: int, new_id: str, split_ms: int | None = None) -> tuple[dict, dict]:
    """Split ``cue`` before token ``at_word`` into (head, tail with ``new_id``).

    Verified cue (words rebuild the text): both sides keep their exact word
    clocks; the split instant defaults to the first tail word's start and an
    explicit ``split_ms`` must lie in the silent gap between the two words.
    Untimed cue: ``split_ms`` is required strictly inside the cue (each part
    >= MIN_CAPTION_PART_MS); both parts stay untimed, no clock is invented.
    Emphasis follows its tokens. Raises ValueError (no partial result).
    """
    tokens = caption_tokens(cue["text"])
    if type(at_word) is not int or not 1 <= at_word < len(tokens):
        raise ValueError("Divisione: indica una parola interna del sottotitolo (non la prima).")
    if split_ms is not None and type(split_ms) is not int:
        raise ValueError("split_ms: intero in millisecondi.")
    groups = word_token_groups(cue["text"], cue.get("words"))
    head_words = tail_words = None
    if groups is not None:
        head_words = [dict(cue["words"][i]) for g in groups[:at_word] for i in g]
        tail_words = [dict(cue["words"][i]) for g in groups[at_word:] for i in g]
        low, high = head_words[-1]["end_ms"], tail_words[0]["start_ms"]
        if split_ms is None:
            split_ms = high
        elif not low <= split_ms <= high:
            raise ValueError("Divisione: con tempi parola verificati il punto deve cadere tra le due parole.")
        if not cue["start_ms"] < split_ms < cue["end_ms"]:
            raise ValueError("Divisione: punto fuori dal sottotitolo.")
    else:
        if split_ms is None:
            raise ValueError("Divisione: senza tempi parola serve split_ms (nessun tempo viene inventato).")
        if not cue["start_ms"] + MIN_CAPTION_PART_MS <= split_ms <= cue["end_ms"] - MIN_CAPTION_PART_MS:
            raise ValueError(f"Divisione: split_ms dentro il sottotitolo, parti di almeno {MIN_CAPTION_PART_MS} ms.")
    head = {"id": cue["id"], "start_ms": cue["start_ms"], "end_ms": split_ms, "text": " ".join(tokens[:at_word])}
    tail = {"id": new_id, "start_ms": split_ms, "end_ms": cue["end_ms"], "text": " ".join(tokens[at_word:])}
    if head_words is not None:
        head["words"], tail["words"] = head_words, tail_words
    emphasis = cue.get("emphasis") or ()
    if any(i < at_word for i in emphasis):
        head["emphasis"] = [i for i in emphasis if i < at_word]
    if any(i >= at_word for i in emphasis):
        tail["emphasis"] = [i - at_word for i in emphasis if i >= at_word]
    if "mode" in cue:  # both parts keep the cue's caption mode
        head["mode"] = tail["mode"] = cue["mode"]
    return head, tail


def merge_captions(first: dict, second: dict) -> dict:
    """Join two adjacent cues of one source into ``first`` (keeps its id).

    Tokens concatenate. Word clocks survive only when both cues are verified
    and the concatenated words rebuild the merged text; otherwise the result
    is untimed (static text). A merged cue longer than MAX_CAPTION_WORDS
    tokens (or timed words), or whose emphasis would exceed
    MAX_EMPHASIS_PER_CUE, is rejected.
    """
    left, right = caption_tokens(first["text"]), caption_tokens(second["text"])
    if first.get("mode") != second.get("mode"):
        # Never silently pick one of two creative choices (W2-A).
        raise ValueError("Unione: i due sottotitoli hanno modalità diverse; imposta prima la stessa modalità.")
    if len(left) + len(right) > MAX_CAPTION_WORDS:
        raise ValueError(f"Unione: massimo {MAX_CAPTION_WORDS} parole per sottotitolo leggibile.")
    emphasis = list(first.get("emphasis") or ()) + [i + len(left) for i in second.get("emphasis") or ()]
    if len(emphasis) > MAX_EMPHASIS_PER_CUE:
        raise ValueError(f"Unione: al massimo {MAX_EMPHASIS_PER_CUE} parole chiave; riducile prima di unire.")
    text = " ".join(left + right)
    merged = {"id": first["id"], "start_ms": first["start_ms"], "end_ms": second["end_ms"], "text": text}
    if (word_token_groups(first["text"], first.get("words")) is not None
            and word_token_groups(second["text"], second.get("words")) is not None):
        words = [dict(x) for x in first["words"]] + [dict(x) for x in second["words"]]
        if len(words) > MAX_CAPTION_WORDS:
            raise ValueError(f"Unione: oltre {MAX_CAPTION_WORDS} parole temporizzate; i tempi non possono restare.")
        # Rare: a tail cue starting with an attached-punctuation word does not
        # rebuild the joined text; the merged cue is then honestly untimed.
        if word_token_groups(text, words) is not None:
            merged["words"] = words
    if emphasis:
        merged["emphasis"] = emphasis
    if "mode" in first:
        merged["mode"] = first["mode"]
    return merged
