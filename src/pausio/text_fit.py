"""Conservative single-line text width estimates for the libass renderer (SP-04).

Per-family glyph-class advance widths, in units of the ASS font size, were
measured from libass itself (FFmpeg ``ass`` filter, PlayRes 1080x1920 coords,
the allowlisted ``CAPTION_FONTS`` installed on macOS). The estimate adds a
safety margin so a box drawn from it is never narrower than the rendered text;
``tests/test_scene_recipes.py`` re-measures real libass output against it.

Pure function: no FFmpeg, fonts, I/O or network at runtime. A family missing
from the table is ``None`` (geometry ``unknown``), never a guess.

Platform limit: the widths hold where libass resolves the requested family,
i.e. the macOS system fonts Pausio renders with. On a machine where libass
substitutes a missing family (seen on Linux CI for Avenir Next, Helvetica Neue
and Impact) the drawn glyphs belong to another font and can be wider than this
estimate; the calibration test therefore only checks resolved families.
"""
from __future__ import annotations

import unicodedata

# (regular, bold) advance per class as a fraction of the ASS font size.
_CLASSES = ("narrow", "wide", "upper", "lower", "digit", "space", "other")
_TABLE: dict[str, tuple[tuple[float, ...], tuple[float, ...]]] = {
    "Inter": ((.222, .665, .505, .391, .423, .186, .355), (.241, .675, .510, .412, .435, .195, .377)),
    "Arial": ((.230, .777, .618, .479, .496, .250, .410), (.265, .789, .627, .519, .496, .250, .430)),
    "Helvetica Neue": ((.224, .743, .578, .469, .476, .238, .395), (.236, .752, .588, .485, .469, .234, .406)),
    "Avenir Next": ((.200, .626, .487, .407, .422, .184, .349), (.231, .671, .512, .435, .473, .184, .379)),
    "Verdana": ((.303, .780, .575, .492, .523, .289, .495), (.335, .870, .634, .552, .586, .281, .571)),
    "Georgia": ((.271, .772, .602, .460, .481, .211, .450), (.318, .863, .681, .535, .547, .223, .502)),
    "Courier New": ((.531,) * 7, (.531,) * 7),
    "Impact": ((.203, .608, .423, .403, .410, .144, .368), (.203, .608, .423, .403, .410, .144, .368)),
    "Times New Roman": ((.246, .763, .614, .435, .453, .226, .409), (.273, .813, .638, .460, .453, .226, .434)),
}
_NARROW = set("iljI.,;:'!|ft")
_WIDE = set("mwMW@%")
SAFETY = 1.08
LINE_HEIGHT = 1.2


def _klass(char: str) -> int:
    base = unicodedata.normalize("NFD", char)[:1] or char
    if base in _NARROW:
        return 0
    if base in _WIDE:
        return 1
    if base == " ":
        return 5
    if base.isdigit():
        return 4
    if base.isascii() and base.isupper():
        return 2
    if base.isascii() and base.islower():
        return 3
    if base.isascii():
        return 6
    return 1  # non-Latin/emoji/symbols: assume wide (conservative)


def text_width(text: str, family: str, size: int, *, weight: int = 700) -> int | None:
    """Estimated rendered width in 1080x1920 px, rounded up; None when unknown."""
    row = _TABLE.get(family)
    if row is None or not isinstance(text, str):
        return None
    table = row[1] if weight >= 600 else row[0]
    em = sum(table[_klass(ch)] for ch in text)
    return int(em * size * SAFETY + .999)


def line_height(size: int) -> int:
    return int(size * LINE_HEIGHT + .999)


def fit_font_size(text: str, family: str, size: int, max_width: int, *, minimum: int,
                  weight: int = 700) -> dict:
    """Largest size <= ``size`` (and >= ``minimum``) whose single line fits ``max_width``."""
    width = text_width(text, family, size, weight=weight)
    if width is None:
        return {"status": "unknown", "font_size": size, "width_px": None, "max_width_px": max_width}
    current = size
    while width > max_width and current > minimum:
        current -= 2
        current = max(current, minimum)
        width = text_width(text, family, current, weight=weight)
    return {"status": "fits" if width <= max_width else "overflow", "font_size": current,
            "width_px": width, "max_width_px": max_width, "shrunk": current != size}
