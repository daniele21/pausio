"""Review proposals without touching the project tape."""
from . import editorial_workflow as wf
from .speech_integrity import classify
from .word_alignment import complete_words


def span(row):
    return row["asset_id"], row["start_ms"], row["end_ms"]


def position(clips, cut):
    asset, a, b = span(cut)
    anchors = set()
    for i, clip in enumerate(clips):
        key, start, end = span(clip)
        if key != asset:
            continue
        if start < b and end > a:
            raise wf.WorkflowValidationError("Taglio sovrapposto a una clip mantenuta.")
        if end == a:
            anchors.add(i + 1)
        if start == b:
            anchors.add(i)
    return next(iter(anchors)) if len(anchors) == 1 else None


def cuts_for(alt):
    if "cut_items" in alt:
        return alt["cut_items"]
    # Old analyses also exclude entire unused takes. Never insert those.
    return [dict(row, kind="editorial", cut_id=f"legacy-{i}", restorable=True)
            for i, row in enumerate(alt.get("exclusions", []))
            if any(c["asset_id"] == row["asset_id"] and
                   c["end_ms"] <= row["start_ms"] and
                   any(d["asset_id"] == row["asset_id"] and d["start_ms"] >= row["end_ms"]
                       for d in alt["clips"]) for c in alt["clips"])]


def metrics(alt):
    clips = alt["clips"]
    cuts = cuts_for(alt)
    seen = set()
    totals = {"editorial": 0, "acoustic": 0}
    prev = None
    for cut in sorted(cuts, key=span):
        asset, a, b = span(cut)
        if cut["cut_id"] in seen or (prev and prev[0] == asset and a < prev[2]):
            raise wf.WorkflowValidationError("ID duplicato o tagli sovrapposti.")
        seen.add(cut["cut_id"])
        prev = span(cut)
        position(clips, cut)
        totals[cut["kind"]] += b - a
    alt.update(editorial_removed_ms=totals["editorial"], acoustic_removed_ms=totals["acoustic"],
               joins_count=sum(x["asset_id"] != y["asset_id"] or x["end_ms"] != y["start_ms"]
                               for x, y in zip(clips, clips[1:])))


def restore(alt, cut_id):
    cuts = cuts_for(alt)
    matches = [c for c in cuts if c["cut_id"] == cut_id]
    if len(matches) != 1 or not matches[0].get("restorable", True) or alt.get("is_reference"):
        raise wf.WorkflowValidationError("Taglio non ripristinabile.")
    cut = matches[0]
    clips = list(alt["clips"])
    index = position(clips, cut)
    if index is None:
        raise wf.WorkflowValidationError("Posizione di ripristino ambigua.")
    clips.insert(index, {k: cut[k] for k in ("asset_id", "start_ms", "end_ms", "reason")})
    joined = []
    for clip in clips:
        if joined and joined[-1]["asset_id"] == clip["asset_id"] and joined[-1]["end_ms"] == clip["start_ms"]:
            joined[-1] = dict(joined[-1], end_ms=clip["end_ms"], reason="Intervallo ripristinato")
        else:
            joined.append(clip)
    alt.update(clips=joined, cut_items=[c for c in cuts if c != cut],
               exclusions=[c for c in alt.get("exclusions", []) if span(c) != span(cut)],
               identical_to=None, uncertain_edges=[], assembled_text="")
    metrics(alt)


def inspect(alt, evidence, durations):
    clocks = {}
    for clip in alt["clips"]:
        key = clip["asset_id"]
        if key in clocks:
            continue
        rows = (evidence.get(key, {}).get("transcript") or {}).get("segments", [])
        phrases, words = [], []
        for row in rows:
            verified = complete_words(row, durations[key])
            phrases.append((row["start_ms"], row["end_ms"], "asr_transcript", bool(verified)))
            words.extend(verified)
        clocks[key] = (words, [(w["start_ms"], w["end_ms"], "asr_transcript") for w in words], phrases)
    issues, texts = [], []
    offset = 0
    for clip in alt["clips"]:
        key, a, b = span(clip)
        words, times, phrases = clocks[key]
        texts.append(" ".join(w["text"].strip() for w in words if a <= w["start_ms"] < b))
        for t in (a, b):
            if t in (0, durations[key]):
                continue
            status = classify(t, times, phrases)[0]
            if status != "ok":
                issues.append(dict(output_ms=offset+t-a, status=status,
                                   reason=f"Confine ASR a {t} ms sorgente. Verificare in ascolto."))
        offset += b-a
    protected = not issues and all(times and all(p[3] for p in phrases)
                                   for _, times, phrases in clocks.values())
    for cut in alt.get("cut_items", []):
        key, a, b = span(cut)
        if cut["kind"] == "acoustic" and (key not in clocks or any(
                x < b and y > a for x, y, _ in clocks[key][1])):
            protected = False
    return texts, issues, protected


def audio_metrics(alt, parent, evidence, durations):
    """Check that the child kept each parent word, even if a whole word disappeared."""
    alt["pause_removed_ms"] = sum(c["end_ms"] - c["start_ms"] for c in parent) - alt["duration_ms"]
    clips = alt["clips"]
    alt["joins_count"] = sum(x["asset_id"] != y["asset_id"] or x["end_ms"] != y["start_ms"]
                             for x, y in zip(clips, clips[1:]))
    before, _, _ = inspect({"clips": parent}, evidence, durations)
    after, _, _ = inspect(alt, evidence, durations)
    return all(before) and " ".join(" ".join(before).split()) == " ".join(" ".join(after).split())
