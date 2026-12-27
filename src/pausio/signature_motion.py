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


def compose(config):
    dark = config["template"] == "B"
    text = config["text"]
    contrast = dark and text.count("≠") == 1 and all(s.strip() for s in text.split("≠"))
    events = [HEADER]

    def line(copy, y, delay, size, color, centered=dark):
        # Width in ems is bounded even when the host substitutes a font.
        width = sum(1.05 if c.isupper() or c in 'mw' or ord(c) > 1024 else
                    .33 if c in " il.,;:!'’" else .65 for c in copy)
        size = min(size, int(816 / max(1, width)))
        x = 540 if centered else 86
        tags = (rf"\an{5 if centered else 4}\fs{size}\1c{_ass_color(color)}&"
                rf"\move({x},{y+48},{x},{y},{delay},{delay+380})"
                rf"\alpha&HFF&\t({delay},{delay+270},\alpha&H00&)")
        events.append("Dialogue: 0,0:00:00.00,0:00:05.00,Sign,,0,0,0,,"
                      + "{" + tags + "}" + _ass_text(copy) + "\n")

    if config.get("topic"):
        line(config["topic"].upper(), 350, 0, 36, "#AEBBD0" if dark else "#145BFF")
    if contrast:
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
