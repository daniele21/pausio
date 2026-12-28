"""Moltisanti Signature v1. Animate editorial copy above the original footer."""
from pathlib import Path
import shutil
import textwrap

from .captions import _ass_color, _ass_text

HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sign,Inter,90,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _editorial_rows(text, topic):
    """Fit the bundled Inter Bold to the 1080px canvas above the original footer."""
    from PIL import ImageFont
    font = Path(__file__).with_name("fonts") / "Inter_700Bold.ttf"
    if not font.is_file():
        return None
    face = ImageFont.truetype(str(font), 120)
    em = sum(face.getmetrics())
    # libass sizes fonts by ascender + descender. Keep 86px gutters plus ink bleed.
    def width(value):
        return face.getlength(value) / em

    topic_size = min(60, int(886 / max(1, width(topic.upper()))))
    words = text.split()
    if not words:
        return None
    for size in range(120, 31, -2):
        gap = min(144, round(size * 1.04))
        rows = []
        for word in words:
            if width(word) * size > 886:
                break
            if rows and width(rows[-1] + " " + word) * size <= 886:
                rows[-1] += " " + word
            else:
                rows.append(word)
        else:
            if len(rows) * gap <= 860:
                return rows, size, gap, topic_size
    return None


def _questions(text, topic):
    """Keep the introduction and each of two questions in separate groups."""
    if text.count("?") != 2 or not text.endswith("?"):
        return None
    intro, sep, rest = text.partition(". ")
    if not sep or "?" in intro:
        return None
    first, second, _ = rest.split("?")
    if not first.strip() or not second.strip():
        return None
    parts = [intro + ".", first.strip() + "?", second.strip() + "?"]
    groups = [_editorial_rows(part, topic) for part in parts]
    if not all(groups):
        return None
    # Avoid leaving an article at the end of a line or an isolated last word.
    for rows, _, _, _ in groups:
        for i in range(len(rows) - 1, 0, -1):
            before, _, last = rows[i-1].rpartition(" ")
            if not before or (" " in rows[i] and last.lower() not in {"i", "il", "la", "le", "gli", "un", "una"}):
                continue
            candidate = last + " " + rows[i]
            if len(_editorial_rows(candidate, topic)[0]) == 1:
                rows[i-1], rows[i] = before, candidate
    count = sum(len(group[0]) for group in groups)
    if count > 9:
        return None
    gap = min(113, 810 // count)
    size = min(gap, *(group[1] for group in groups))
    return [group[0] for group in groups], size, gap


def compose(config):
    dark = config["template"] == "B"
    text = config["text"]
    contrast = dark and text.count("≠") == 1 and all(s.strip() for s in text.split("≠"))
    events = [HEADER]
    fit = None if dark else _editorial_rows(text, config.get("topic") or "")

    def line(copy, y, delay, size, color, centered=dark):
        # Width in ems is bounded even when the host substitutes a font.
        width = sum(1.05 if c.isupper() or c in 'mw' or ord(c) > 1024 else
                    .33 if c in " il.,;:!'’" else .65 for c in copy)
        if not fit:
            size = min(size, int(816 / max(1, width)))
        x = 540 if centered else 86
        tags = (rf"\an{5 if centered else 4}\fs{size}\1c{_ass_color(color)}&"
                rf"\move({x},{y+48},{x},{y},{delay},{delay+380})"
                rf"\alpha&HFF&\t({delay},{delay+270},\alpha&H00&)")
        events.append("Dialogue: 0,0:00:00.00,0:00:05.00,Sign,,0,0,0,,"
                      + "{" + tags + "}" + _ass_text(copy) + "\n")

    if config.get("topic"):
        line(config["topic"].upper(), 290 if fit else 350, 0, fit[3] if fit else 36, "#AEBBD0" if dark else "#145BFF")
    questions = _questions(text, config.get("topic") or "") if fit else None
    if questions:
        groups, size, gap = questions
        y = 790 - (sum(map(len, groups)) - 1) * gap // 2 - 43
        for index, group in enumerate(groups):
            for row in group:
                line(row, y, (30, 240, 460)[index], size, "#145BFF" if index else "#081333")
                y += gap
            y += 43
    elif fit:
        rows, size, gap, _ = fit
        for i, row in enumerate(rows):
            line(row, round(815 + (i-(len(rows)-1)/2)*gap), 80+i*min(175, 1050//len(rows)),
                 size, "#145BFF" if i >= max(1, len(rows)//2) else "#081333")
    elif contrast:
        for i, part in enumerate(text.split("≠")):
            rows = textwrap.wrap(part.strip(), 16)
            for j, row in enumerate(rows):
                line(row, (610 if not i else 1100) + (j-(len(rows)-1)/2)*88,
                     50 + 790*i + j*80, 146 if len(rows) == 1 else 90, "#F4F7FB")
    else:
        rows = textwrap.wrap(text, 16 if dark else 19)
        gap = min(136, 730 // len(rows))
        for i, row in enumerate(rows):
            accent = i >= max(1, len(rows)//2)
            color = ("#6F9CFF" if accent else "#F4F7FB") if dark else ("#145BFF" if accent else "#081333")
            line(row, int(834 + (i-(len(rows)-1)/2)*gap), 80+i*(155 if dark else 175),
                 min(gap, 135 if dark else 104), color)
    return "".join(events), contrast


def layer(config, directory):
    script, contrast = compose(config)
    root = directory or Path("/tmp/pausio-outro-preview")
    if directory:
        (root / "outro.ass").write_text(script, encoding="utf-8")
        font = Path(__file__).with_name("fonts") / "Inter_700Bold.ttf"
        if font.is_file():
            shutil.copyfile(font, root / font.name)
    # Keep the animated signature, rule and sound. Keep the inequality
    # animation only for an actual contrast. Never interpolate copy in FFmpeg.
    color = "0x07101F" if config["template"] == "B" else "0xF8FAFC"
    masks = [(0, 750), (1010, 254)] if contrast else [(0, 1264)]
    filters = [f"drawbox=x=0:y={y}:w=iw:h={h}:color={color}:t=fill" for y,h in masks]
    filters.append(f"ass=filename={root}/outro.ass:fontsdir={root}")
    return ",".join(filters) + ","
