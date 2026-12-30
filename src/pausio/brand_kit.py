"""Moltisanti Avorio, reusable output-timed scene presets. No transcript matching."""
from .captions import _ass_color
from .editorial_cards import _rounded

NAVY, PAPER, GREEN = "#081529", "#F6F4ED", "#006452"


def field(key, label, default, limit=24):
    return dict(key=key, label=label, default=default, type="text", max_length=limit)


def card(label, title, *fields):
    return dict(label="Avorio · " + label, layout="fullscreen", min_duration_ms=1800,
                max_duration_ms=12000, recommended_duration_ms=3500, fields=[
                    field("section", "Sezione", "ESEMPIO / RIMBORSI", 32),
                    field("title", "Titolo", title),
                    *fields, field("signature", "Firma", "moltisanti.ai", 30)])


KIT = {
    "avorio_title_v1": dict(label="Avorio · Comparsa dall’alto", layout="overlay",
                            min_duration_ms=900, max_duration_ms=6000,
                            recommended_duration_ms=2100, fields=[
                                field("badge", "Sigla", "01", 3),
                                field("title", "Titolo", "Prima le regole", 26)]),
    "avorio_action_v1": card("Richiesta", "Rimborso",
                             field("reference", "Riferimento", "Ordine #049"),
                             field("value", "Valore", "€ 49,00", 16),
                             field("before", "Azione", "Richiedi"),
                             field("after", "Esito", "Richiesta inviata")),
    "avorio_code_v1": card("Codice", "Prima il codice",
                           field("file", "Intestazione", "DEV 01 / refund.py", 32),
                           dict(key="code", label="Codice (max 5 righe da 34 caratteri)",
                                type="textarea", max_length=174,
                                default="def refund(order):\n    if order.paid:\n        return credit(order.total)")),
    "avorio_rules_v1": card("Checklist", "Prima le regole",
                            field("one", "Regola 1", "Ordine pagato"),
                            field("two", "Regola 2", "Ricevuta valida"),
                            field("three", "Regola 3", "Rimborso già emesso?")),
    "avorio_check_v1": card("Confronto esiti", "Due richieste?",
                            field("reference", "Riferimento", "Stesso ordine #049"),
                            field("first", "Primo valore", "€ 49,00", 14),
                            field("result1", "Primo esito", "APPROVATA", 13),
                            field("second", "Secondo valore", "€ 49,00", 14),
                            field("result2", "Secondo esito", "BLOCCATA", 13)),
}


def compose(scene, event, safe, rect, accent):
    """Emit bounded ASS events on the 1080 × 1920 canvas below captions."""
    a, duration = scene["start_ms"], scene["duration_ms"]
    end = a + duration
    d, kind = scene["content"], scene["template"]
    out = []
    top = kind == "avorio_title_v1"
    motion = r"\move(0,-300,0,0,0,190)\fad(0,170)" if top else r"\pos(0,0)"

    def panel(x, y, w, h, color, delay=0, layer=3):
        tags = r"\an7\bord0\shad0" + motion + r"\c" + _ass_color(color) + r"\p1"
        out.append(event(layer, a+delay, end, _rounded(x, y, w, h, 22), tags))

    def text(value, x, y, size, width, color=NAVY, delay=0, stop=None, mono=False):
        pos = (fr"\move({x},{y-300},{x},{y},0,190)\fad(0,170)" if top else
               fr"\pos({x},{y})")
        font = "Courier New" if mono else "Inter"
        units = sum(1 if ord(ch) > 1023 or ch in "MW@" else .65 for ch in value)
        size = min(size, int(width / max(1, units)))
        tags = (fr"\an4{pos}\fn{font}\fs{size}\b1\bord0\shad0\q2\c" + _ass_color(color))
        out.append(event(6, a+delay, stop or end, safe(value), tags))

    if top:
        width = min(776, max(320, 162 + 26 * len(d["title"])))
        x = (1080 - width) // 2
        panel(x, 160, width, 108, NAVY)
        panel(x+10, 170, 90, 88, accent, layer=4)
        text(d["badge"], x+24, 214, 37, 68)
        text(d["title"], x+125, 214, 47, width-146, "#FFFFFF")
        return "".join(out)

    out.append(rect(a, end, 0, 0, 1080, 1920, PAPER))
    for y in (227, 1390):
        out.append(rect(a, end, 80, y, 920, 3, "#B7BEBA"))
    text(d["section"], 80, 175, 35, 900, GREEN)
    text(d["title"], 80, 355, 88, 910)
    text(d["signature"], 80, 1440, 36, 880)
    if kind == "avorio_action_v1":
        panel(80, 510, 920, 490, "#FFFFFF")
        text(d["reference"], 127, 600, 42, 800, GREEN)
        text(d["value"], 127, 740, 112, 800)
        panel(127, 840, 826, 110, accent, layer=4)
        text(d["before"], 165, 895, 50, 750, stop=a+duration//2)
        text(d["after"], 165, 895, 50, 750, delay=duration//2)
    elif kind == "avorio_code_v1":
        panel(80, 510, 920, 560, NAVY)
        text(d["file"], 124, 585, 38, 825, accent)
        for i, line in enumerate(d["code"].splitlines()):
            text(line, 124, 680+74*i, 40, 830, "#FFFFFF" if i else accent,
                 delay=duration*(i+1)//8, mono=True)
    elif kind == "avorio_rules_v1":
        for i, key in enumerate(("one", "two", "three")):
            delay, y = duration*i//4, 510+i*186
            panel(80, y, 920, 148, "#FFFFFF", delay)
            panel(110, y+24, 100, 100, accent, delay, 4)
            text(str(i+1), 143, y+74, 54, 60, delay=delay)
            text(d[key], 242, y+74, 54, 730, delay=delay)
    else:
        text(d["reference"], 80, 510, 53, 900, GREEN)
        for i, key in enumerate(("first", "second")):
            delay, y = duration*i//3, 620+i*210
            panel(80, y, 920, 176, "#FFFFFF", delay)
            text(d[key], 118, y+88, 60, 395, delay=delay)
            panel(520, y+32, 438, 112, NAVY if i else accent, delay, 4)
            text(d["result"+str(i+1)], 552, y+88, 46, 380,
                 "#FFFFFF" if i else NAVY, delay)
    return "".join(out)
