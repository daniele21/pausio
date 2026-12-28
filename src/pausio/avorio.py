"""Ibrida Avorio v1. Additional C2 artwork in edited time, below the caption ink."""
from __future__ import annotations

import re
from PIL import Image, ImageDraw

PAPER, NAVY, MINT, TEAL = "#F6F4ED", "#081529", "#4BF6CB", "#006452"


def visible_plan(cues, *, scenes=(), graphics=(), images=(), videos=()):
    """Reserve manual artwork in output time, keeping each automatic beat intact."""
    occupied = [(item["start_ms"], item["start_ms"] + item["duration_ms"])
                for track in (scenes, images, videos) for item in track]
    occupied.extend((item["start_ms"], item["end_ms"]) for item in graphics)
    return [beat for beat in plan(cues)
            if not any(start < beat[1] and beat[0] < end for start, end in occupied)]


def plan(cues):
    """Anchor once per idea. Only use the illustrative refund story in context."""
    words = [(w, c["start_ms"]) for c in sorted(cues, key=lambda x: x["start_ms"])
             for w in re.findall(r"\w+", c["text"].lower())]
    text = " ".join(w for w, _ in words)
    beats = []

    def add(start, length, tag, title):
        if start >= 0:
            beats.append((start, start + length, tag, title))

    def at(pattern):
        match = re.search(pattern, text)
        return words[text.count(" ", 0, match.start())][1] if match else -1

    refund = at(r"\brimbors[oi]\b")
    if refund >= 0 and re.search(r"\b(rattle|rettel|retel)\b", text) and "vincoli" in text:
        add(at(r"\bcambia\b"), 1850, "01", "Cambia il lavoro")
        add(at(r"\bdue persone\b"), 2100, "02", "Due sviluppatori")
        add(refund, 1700, "receipt", "Rimborso")
        add(at(r"\b(primo parte|parte subito)\b"), 2900, "code", "Prima il codice")
        add(at(r"\b(secondo invece|secondo si prende|prima definisce)\b"), 2300, "B", "Prima le regole")
        add(at(r"\blinee guida\b"), 3800, "rules", "Prima le regole")
        add(at(r"\b(anthropic|antropi|antropic|rattle|rettel|retel)\b"), 2800, "AI", "Anthropic / Rattle")
        add(at(r"\bverificare le condizioni\b"), 3300, "check", "Due richieste?")
        add(at(r"\bprogettazione\b"), 2400, "→", "Il valore del progetto")
    else:
        # Never fabricate an example for an unrelated video.
        for cue in sorted(cues, key=lambda item: item["start_ms"]):
            tokens = cue["text"].split()
            for idx in cue.get("emphasis", []):
                if idx < len(tokens) and (not beats or cue["start_ms"] >= beats[-1][1]+4000):
                    add(cue["start_ms"], 1650, str(len(beats)+1).zfill(2), tokens[idx].strip(".,!?"))
    result = []
    for beat in sorted(beats):
        if result and result[-1][1] > beat[0]:
            old = result.pop()
            if beat[0] - old[0] >= 800:
                result.append((old[0], beat[0], *old[2:]))
        result.append(beat)
    return result


def composite(strip, now, beats, config):
    from .compact_vivo import _font
    out = Image.new("RGBA", (432, 768))
    d = ImageDraw.Draw(out)
    accent = config.get("emphasis_color", MINT)
    def label(x, y, value, size=21, color=NAVY, anchor="lm", limit=376):
        while size > 10 and _font(size).getlength(value) > limit:
            size -= 1
        if _font(size).getlength(value) <= limit:
            d.text((x, y), value, fill=color, font=_font(size), anchor=anchor)

    def box(x, y, w, h, color):
        d.rounded_rectangle((x, y, x+w, y+h), 10, color)

    for start, stop, tag, title in beats:
        if not start <= now < stop:
            continue
        elapsed = now - start
        if tag not in ("receipt", "code", "rules", "check"):
            y = 62 - round(118 * (1-min(1, elapsed/190, (stop-now)/170))**3)
            w = min(374, round(_font(19).getlength(title))+74)
            x = (432-w)//2
            box(x, y, w, 44, NAVY)
            box(x+4, y+4, 36, 36, accent)
            label(x+22, y+22, tag, 16, NAVY, "mm", 32)
            label(x+51, y+22, title, 19, "white", limit=w-60)
            d.line((x+12, y+43, x+12+(w-24)*elapsed/(stop-start), y+43), fill=accent, width=2)
            break
        out.paste(PAPER, (0, 0, 432, 768))
        label(31, 62, "ESEMPIO   /   RIMBORSI", 14, TEAL)
        d.line((31, 89, 400, 89), fill="#B7BEBA")
        label(31, 146, title, 36)
        if tag == "receipt":
            box(31, 202, 370, 194, "white")
            label(51, 238, "ORDINE  #049", 16, TEAL)
            label(51, 297, "€ 49,00", 48)
            box(51, 338, 330, 42, accent)
            label(216, 359, "Richiedi" if elapsed < 850 else "Richiesta inviata", 19, NAVY, "mm")
        elif tag == "code":
            box(31, 197, 370, 202, NAVY)
            label(50, 230, "DEV 01   /   refund.py", 16, accent)
            n = int(elapsed * .036)
            for i, line in enumerate(("def refund(order):", "    if order.paid:",
                                      "        return credit(", "            order.total", "        )")):
                label(50, 274+i*25, line[:max(0,n)], 17, accent if i==0 else "white")
                n -= len(line)
        elif tag == "rules":
            for i, rule in enumerate(("Ordine pagato", "Ricevuta valida", "Rimborso già emesso?")):
                y = 205+i*74
                box(31, y, 370, 58, "white")
                if elapsed >= i*1020:
                    box(44, y+10, 38, 38, accent)
                    label(63, y+29, str(i+1), 18, NAVY, "mm")
                    label(94, y+29, rule, 20)
        else:
            label(31, 203, "Stesso ordine #049", 21, TEAL)
            for i, status in enumerate(("APPROVATA", "BLOCCATA")):
                if elapsed < 730*i:
                    continue
                y = 245+i*85
                box(31, y, 370, 70, "white")
                label(46, y+35, "€ 49,00", 23)
                if elapsed >= 1500*i:
                    box(209, y+13, 175, 44, NAVY if i else accent)
                    label(296, y+35, status, 17, "white" if i else NAVY, "mm")
        d.line((31, 628, 400, 628), fill="#B7BEBA")
        label(31, 656, "moltisanti.ai", 17)
        break
    out.alpha_composite(strip, (0, round(410+(config["y_pct"]-68)*7.68)))
    return out
