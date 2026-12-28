"""C2 A. Transparent subtitle strips on the canonical 30 fps output clock."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .captions import _render_emphasis, _verified_token_clocks, caption_tokens


@lru_cache(maxsize=64)
def _font(size):
    return ImageFont.truetype(str(Path(__file__).with_name("fonts") / "Inter_700Bold.ttf"), size)


def layout(cue, config):
    words = caption_tokens(cue["text"])
    if not words:
        return []
    clocks = _verified_token_clocks({**cue, "text": " ".join(words)}, cue["start_ms"], cue["end_ms"])
    starts = ([a for _, a, _ in clocks] if len(clocks) == len(words)
              else [cue["start_ms"]] * len(words))
    emphasis = _render_emphasis(cue, len(words))
    size = round(39 * config["font_size"] / 68)
    center = round(432 * config["x_pct"] / 100)
    limit = min(371, 2 * min(center, 432-center)-26)
    # Prefer a complete short line, then a balanced break before the key term.
    lines = cue["text"].splitlines()
    explicit = (len(lines[0].split()) if len(lines) == 2 and all(x.strip() for x in lines)
                else None)
    while size >= 8:
        font = _font(size)
        widths = [font.getlength(w) for w in words]
        space = font.getlength(" ")
        def width(a, b):
            return sum(widths[a:b]) + max(0, b-a-1)*space
        splits = [i for i in range(1, len(words))
                  if max(width(0, i), width(i, len(words))) <= limit]
        if explicit and explicit in splits:
            spans = [(0, explicit), (explicit, len(words))]
            break
        if width(0, len(words)) <= limit and not (explicit and size > 24):
            spans = [(0, len(words))]
            break
        if splits and not (explicit and size > 24):
            mid = min(splits, key=lambda i: (words[i-1].lower() in {"di", "a", "da", "in", "con", "per", "un", "una", "il", "la", "lo", "gli", "le"}, i not in emphasis,
                      abs(width(0, i)-width(i, len(words)))))
            spans = [(0, mid), (mid, len(words))]
            break
        size -= 1
    else:
        raise ValueError("C2: dividi la frase troppo lunga prima del rendering.")
    rows = []
    for h, (a, b) in enumerate(spans):
        left = center-width(a, b)/2
        y = 110 + (2*h-len(spans)+1)*round(27*config["font_size"]/68)
        rows.append((left, y, size, [(words[i], starts[i], i in emphasis,
                     width(a, i+1)-widths[i], widths[i]) for i in range(a,b)]))
    return rows


def strip(rows, now, end, config):
    image = Image.new("RGBA", (432, 220))
    for left, y, size, words in rows:
        if now < words[0][1] or now >= end:
            continue
        def enter(start):
            return 1-(1-min(1, max(0, (now-start+25)/115)))**3
        width = words[0][4]
        for _, onset, _, offset, advance in words[1:]:
            width += (offset+advance-width)*enter(onset)
        layer = Image.new("RGBA", image.size)
        pad = round(25*config["font_size"]/68)
        if config["background"]:
            ImageDraw.Draw(layer).rounded_rectangle(
                (left-11, y-pad, left+width+11, y+pad), 10,
                fill=config["background_color"]+"E6")
        ink = Image.new("RGBA", image.size)
        pen = ImageDraw.Draw(ink)
        for word, onset, key, offset, advance in words:
            if now < onset:
                break
            pulse = round(1.7*max(0, 1-abs(now-onset-75)/75)) if key else 0
            color = config.get("emphasis_color", "#4BF6CB") if key else config["text_color"]
            pen.text((left+offset+advance/2, y), word, anchor="mm", font=_font(size+pulse),
                     fill=color, stroke_width=1)
        if width < words[-1][3]+words[-1][4]:
            ink.paste((0,0,0,0), (round(left+width+1), 0, 432, 220))
        layer.alpha_composite(ink)
        opacity = min(enter(words[0][1]), max(.33, min(1, (end-now)/65)))
        layer.putalpha(layer.getchannel("A").point(lambda z: z*opacity))
        image.alpha_composite(layer)
    return image


def stage(folder, cues, config, first, stop, *, ivory=False, beats=None):
    """Private image2 input. Share identical adjacent frames without copying pixels."""
    if stop-first > 18000:
        raise ValueError("C2: massimo 10 minuti per render.")
    if ivory:
        from .avorio import plan, composite
        if beats is None:
            beats = plan(cues)
    ordered = iter(sorted(cues, key=lambda c: c["start_ms"]))
    cue = next(ordered, None)
    prepared = last = previous = None
    for frame in range(first, stop):
        now = frame*1000/30
        while cue and cue["end_ms"] <= now:
            cue = next(ordered, None)
            prepared = None
        image = Image.new("RGBA", (432, 220))
        if cue and cue["start_ms"] <= now:
            if prepared is None:
                prepared = layout(cue, config)
            image = strip(prepared, now, cue["end_ms"], config)
        if ivory:
            image = composite(image, now, beats, config)
        path = folder / f"c2-{frame-first:06d}.png"
        if image == last:
            path.hardlink_to(previous)
        else:
            image.save(path, compress_level=1)
            previous, last = path, image
