"""Face geometry over OUTPUT time for layout QC, recipes and caption placement (W2-C).

Pure (except ``load_tracks``): per-take ``face_track`` documents (source time,
normalized display-frame boxes) are projected through the v11 timeline:

* clip mapping source -> output (``multi_output_clips``);
* the renderer's normalisation: fit (letterbox/pillarbox) on the 1080x1920
  canvas, exactly ``scale=...:force_original_aspect_ratio=decrease,pad``;
* ``video.transform`` zoompan (``(iw-iw/zoom)*anchor`` crop, then scale back),
  mirrored per kind (punch, slow_push, ease_push, ratchet, pulse, sweep);
* full-frame scenes / full-frame B-roll hide the speaker (``hidden``) and an
  intentional ``dashboard_split`` moves it (``unknown``: not modelled).

Regions derived from a Haar box (brows..upper lip): ``face`` = box widened
10 % per side, 10 % above and 25 % below (chin); ``mouth_chin`` = central
70 % of the width from 60 % of the box height to the chin line. Geometry is
an estimate on the libass canvas; face identity is never involved.
"""
from __future__ import annotations

import math

from .face_track import validate_track

CANVAS = (1080, 1920)
FACE_PAD_X, FACE_PAD_TOP, CHIN_EXTENT = 0.10, 0.10, 0.25
MOUTH_TOP, MOUTH_HALF_WIDTH = 0.60, 0.35
CAPTION_BAND_PCT = (60, 66)       # target band for the caption centre (y_pct)
CAPTION_CLEAR_PCT = 90            # mouth/chin must be clear this share of face-visible time
CAPTION_ASSUMED_LINES = 2
CAPTION_MARGIN_X = 105            # ass_document Style MarginL/MarginR (= montage_layout)
CAPTION_LINE_HEIGHT = 1.25
MAX_REGIONS = 240
MAX_FACE_ISSUES = 12
REGION_MERGE_PX = 22              # consecutive boxes closer than this merge into one region


# --------------------------------------------------------------- loading

def load_tracks(lib, session, tape) -> dict:
    """{source sha256: validated track | None}; never runs detection."""
    from .face_track import VERSION
    out = {}
    for clip in tape.view.clips:
        sha = clip["source"]["sha256"]
        if sha in out:
            continue
        out[sha] = None
        try:
            rows = list(lib.db.execute("SELECT cache_key, metadata FROM derived WHERE asset_id=? AND kind='face-track' "
                                       "ORDER BY cache_key", (sha,)))
        except Exception:  # noqa: BLE001 - absent table/library: unknown, never an error
            continue
        for row in rows:
            try:
                import json
                if json.loads(row["metadata"]).get("version") != VERSION:
                    continue
                out[sha] = lib.face_track(session, sha, row["cache_key"])
                break
            except Exception:  # noqa: BLE001 - missing/corrupt cache: treat as absent
                continue
    return out


# ------------------------------------------------------------ projection

def _smooth(p):
    return p * p * (3 - 2 * p)


def transform_at(fx: dict, t_ms: float) -> tuple[float, float, float]:
    """(zoom, anchor_x, anchor_y) of a video.transform at SOURCE time (mirrors visual_fx)."""
    a, b = fx["start_ms"], fx["end_ms"]
    s0, s1 = fx["start_scale_pct"] / 100, fx["end_scale_pct"] / 100
    span = max(1.0, (b - a) - 1000 / 30)
    phase = min(1.0, max(0.0, (t_ms - a) / span))
    kind = fx["kind"]
    ax, ay = fx["anchor_x_pct"] / 100, fx["anchor_y_pct"] / 100
    if kind == "punch":
        return s0, ax, ay
    if kind in ("ease_push", "sweep"):
        progress = _smooth(phase)
    elif kind == "ratchet":
        progress = math.floor(3 * phase) / 3
    elif kind == "pulse":
        if phase < 0.25:
            progress = _smooth(min(1.0, phase / 0.25))
        elif phase < 0.65:
            progress = 1.0
        else:
            progress = 1 - _smooth(min(1.0, (phase - 0.65) / 0.35))
    else:
        progress = phase
    zoom = s0 + (s1 - s0) * progress
    if kind == "sweep":
        pan = _smooth(phase)
        return zoom, 0.5 + (ax - 0.5) * pan, 0.5 + (ay - 0.5) * pan
    return zoom, ax, ay


def _letterbox(aspect: float) -> tuple[float, float, float, float]:
    W, H = CANVAS
    if aspect <= W / H:
        h = H
        w = H * aspect
    else:
        w = W
        h = W / aspect
    return (W - w) / 2, (H - h) / 2, w, h


def _to_canvas(box, aspect, fx, t_ms):
    """Normalized (cx,cy,w,h) -> canvas rect (x0,y0,x1,y1) after fit + transform."""
    W, H = CANVAS
    ox, oy, cw, ch = _letterbox(aspect)
    cx, cy, bw, bh = box
    x0, x1 = ox + (cx - bw / 2) * cw, ox + (cx + bw / 2) * cw
    y0, y1 = oy + (cy - bh / 2) * ch, oy + (cy + bh / 2) * ch
    if fx is not None:
        z, ax, ay = transform_at(fx, t_ms)
        dx, dy = (W - W / z) * ax, (H - H / z) * ay
        x0, x1 = (x0 - dx) * z, (x1 - dx) * z
        y0, y1 = (y0 - dy) * z, (y1 - dy) * z
    return x0, y0, x1, y1


def regions(rect):
    """(face rect, mouth/chin rect) on the canvas from a projected Haar box."""
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    cx = (x0 + x1) / 2
    face = (x0 - FACE_PAD_X * w, y0 - FACE_PAD_TOP * h, x1 + FACE_PAD_X * w, y1 + CHIN_EXTENT * h)
    mouth = (cx - MOUTH_HALF_WIDTH * w, y0 + MOUTH_TOP * h, cx + MOUTH_HALF_WIDTH * w, y1 + CHIN_EXTENT * h)
    return tuple(_clip_rect(face)), tuple(_clip_rect(mouth))


def _clip_rect(r):
    W, H = CANVAS
    return (max(0.0, min(W, r[0])), max(0.0, min(H, r[1])), max(0.0, min(W, r[2])), max(0.0, min(H, r[3])))


def _covers(intervals, t):
    return any(a <= t < b for a, b in intervals)


def project(tape, tracks: dict) -> dict:
    """Output-time face samples for the current tape.

    Each sample: {start_ms, end_ms, clip_id, state, face?, mouth?} with state
    ``face`` | ``no_face`` | ``hidden`` | ``unknown`` | ``untracked``."""
    from .project_commands import multi_output_clips
    clips = multi_output_clips(tape)
    view = tape.view
    hidden, moved = [], []
    for s in view.scene_templates:
        span = (s["start_ms"], s["start_ms"] + s["duration_ms"])
        if s["template"] == "dashboard_split":
            moved.append(span)
        elif s["template"] in ("metric_spotlight", "stat_reveal", "permission_dialog", "code_highlight"):
            hidden.append(span)
    for row in view.video_overlays:
        if row.get("full_frame"):
            hidden.append((row["start_ms"], row["start_ms"] + row["duration_ms"]))
    fx_by_clip = {}
    for fx in view.video_fx:
        fx_by_clip.setdefault(fx["segment_id"], []).append(fx)
    samples = []
    methods = set()
    for clip in clips:
        o0, o1 = clip["output_start_ms"], clip["output_end_ms"]
        track = tracks.get(clip["source"]["sha256"])
        if not track or track["summary"]["status"] not in ("ready", "no_face"):
            samples.append({"start_ms": o0, "end_ms": o1, "clip_id": clip["clip_id"], "state": "untracked"})
            continue
        methods.add((track["method"], track["version"], track["detector"]))
        half = track["sample_interval_ms"] / 2
        aspect = track["frame"]["aspect"]
        effects = fx_by_clip.get(clip["clip_id"], [])
        for row in track["samples"]:
            t = row[0]
            if not clip["start_ms"] - half <= t < clip["end_ms"] + half:
                continue
            o = t - clip["start_ms"] + o0
            a, b = max(o0, round(o - half)), min(o1, round(o + half))
            if b <= a:
                continue
            mid = (a + b) / 2
            item = {"start_ms": a, "end_ms": b, "clip_id": clip["clip_id"]}
            if _covers(hidden, mid):
                item["state"] = "hidden"
            elif _covers(moved, mid):
                item["state"] = "unknown"
            elif len(row) == 1:
                item["state"] = "no_face"
            else:
                fx = next((e for e in effects if e["start_ms"] <= t < e["end_ms"]), None)
                face, mouth = regions(_to_canvas(row[1:5], aspect, fx, t))
                item.update(state="face", face=face, mouth=mouth, interpolated=bool(row[6]),
                            transformed=fx is not None)
            samples.append(item)
    samples.sort(key=lambda r: (r["start_ms"], r["end_ms"]))
    totals = {k: 0 for k in ("face", "no_face", "hidden", "unknown", "untracked")}
    for s in samples:
        totals[s["state"]] += s["end_ms"] - s["start_ms"]
    duration = clips[-1]["output_end_ms"] if clips else 0
    tracked = totals["face"] + totals["no_face"] + totals["hidden"] + totals["unknown"]
    if not clips or tracked == 0:
        status, reason = "unknown", ("empty_timeline" if not clips else "no_face_track")
    elif totals["untracked"] or totals["unknown"]:
        status, reason = "partial", ("untracked_clips" if totals["untracked"] else "speaker_moved_by_split")
    else:
        status, reason = "computed", None
    visible = duration - totals["hidden"]
    summary = {"status": status, "reason": reason, "duration_ms": duration,
               "face_visible_ms": totals["face"], "no_face_ms": totals["no_face"], "hidden_ms": totals["hidden"],
               "unknown_ms": totals["unknown"], "untracked_ms": totals["untracked"],
               "coverage_pct": round(100 * totals["face"] / visible, 1) if visible > 0 and tracked else None,
               "untracked_clips": sum(1 for s in samples if s["state"] == "untracked"),
               "transformed_ms": sum(s["end_ms"] - s["start_ms"] for s in samples if s.get("transformed")),
               "method": sorted({m[0] for m in methods})[0] if methods else None,
               "track_version": sorted({m[1] for m in methods})[0] if methods else None,
               "geometry": "estimated", "canvas": "1080x1920"}
    if status == "unknown" and clips:
        summary["hint"] = ("Optional local face track: pausio_prepare_takes {kind:'face-track'} "
                           "(Studio: Rileva volto; needs the opencv 'face' extra).")
    return {"samples": samples, "summary": summary}


# --------------------------------------------------------------- overlap

def _hit(r, s, min_px=1, min_ratio=0.0):
    w, h = min(r[2], s[2]) - max(r[0], s[0]), min(r[3], s[3]) - max(r[1], s[1])
    if w < min_px or h < min_px:
        return None
    smaller = min((r[2] - r[0]) * (r[3] - r[1]), (s[2] - s[0]) * (s[3] - s[1]))
    ratio = w * h / smaller if smaller > 0 else 0
    return (round(w), round(h), round(ratio, 3)) if ratio >= min_ratio else None


def overlaps(rows, projection, *, min_px=24, min_ratio=0.01, min_ms=34):
    """layout_face_overlap issue kwargs for caption/graphic/PIP rows over the face."""
    faces = [s for s in projection["samples"] if s["state"] == "face"]
    issues = []
    for row in rows:
        if row["kind"] not in ("caption", "graphic", "pip_image", "pip_video"):
            continue
        inside = [s for s in faces if s["start_ms"] < row["end"] and s["end_ms"] > row["start"]]
        groups, current = [], None
        for s in inside:
            face = _hit(row["rect"], s["face"], min_px, min_ratio)
            if face is None:
                current = None
                continue
            mouth = _hit(row["rect"], s["mouth"], min_px, 0.0)
            a, b = max(s["start_ms"], row["start"]), min(s["end_ms"], row["end"])
            if current is not None and a <= current["end"] + 1:
                current.update(end=b, samples=current["samples"] + 1, mouth=current["mouth"] or bool(mouth),
                               px=max(current["px"], face[:2]), ratio=max(current["ratio"], face[2]))
            else:
                current = {"start": a, "end": b, "samples": 1, "mouth": bool(mouth), "px": face[:2], "ratio": face[2]}
                groups.append(current)
        for g in groups:
            if g["end"] - g["start"] < min_ms:
                continue
            visible = sum(min(s["end_ms"], g["end"]) - max(s["start_ms"], g["start"]) for s in inside
                          if s["start_ms"] < g["end"] and s["end_ms"] > g["start"])
            issues.append({"row": row, "start": g["start"], "end": g["end"],
                           "region": "mouth_chin" if g["mouth"] else "face",
                           "overlap_px": list(g["px"]), "overlap_ratio": g["ratio"],
                           "face_samples": g["samples"], "visible_ms": visible})
    issues.sort(key=lambda r: (r["start"], r["row"]["id"]))
    return issues


def clearance(projection, issues):
    status = projection["summary"]["status"]
    if status == "unknown":
        return "unknown"
    if issues:
        return "overlap"
    return "clear" if status == "computed" else "partial"


# -------------------------------------------------- caption placement

def caption_rect(config: dict, y_pct: int, lines: int = CAPTION_ASSUMED_LINES):
    """Conservative caption block on the canvas.

    SINGLE swap point for W2-A's ``caption_box`` helper: full usable width
    (MarginL/R), ``lines`` lines at the configured size + outline (+ box pad)."""
    W, H = CANVAS
    pad = 12 if config.get("background") else 0
    h = lines * config["font_size"] * CAPTION_LINE_HEIGHT + 2 * config["outline_size"] + 2 * pad
    cy = H * y_pct / 100
    return (CAPTION_MARGIN_X, cy - h / 2, W - CAPTION_MARGIN_X, cy + h / 2)


def _clear_share(samples, rect):
    total = clear = 0
    for s in samples:
        d = s["end_ms"] - s["start_ms"]
        total += d
        if _hit(rect, s["mouth"]) is None:
            clear += d
    return (100 * clear / total) if total else None


def caption_placement(tape, projection, cues=None, config=None):
    """Highest caption centre in CAPTION_BAND_PCT that clears the mouth/chin
    for >= CAPTION_CLEAR_PCT of the face-visible captioned time.

    Returns a candidate ``caption.configure`` (current config, new y_pct) for
    the Director/Studio to dry-run; never applied automatically."""
    from .captions import default_caption_config, validate_caption_config
    from .project_commands import multi_output_captions
    base = {"target_band_pct": list(CAPTION_BAND_PCT), "min_clear_pct": CAPTION_CLEAR_PCT,
            "assumed_lines": CAPTION_ASSUMED_LINES, "basis": "face_track_mouth_chin",
            "candidate_command": None, "auto_applied": False}
    if projection["summary"]["status"] == "unknown":
        return {**base, "status": "unknown", "reason": projection["summary"]["reason"]}
    cues = multi_output_captions(tape) if cues is None else cues
    if config is None:
        try:
            config = validate_caption_config(tape.view.caption_config or default_caption_config(tape.view.caption_style))
        except ValueError:
            return {**base, "status": "unknown", "reason": "caption_config_invalid"}
    faces = [s for s in projection["samples"] if s["state"] == "face"]
    if cues:
        spans = [(c["start_ms"], c["end_ms"]) for c in cues]
        timed = []
        for s in faces:
            for a, b in spans:
                lo, hi = max(a, s["start_ms"]), min(b, s["end_ms"])
                if hi > lo:
                    timed.append({**s, "start_ms": lo, "end_ms": hi})
        faces = timed
    if not faces:
        return {**base, "status": "no_face_visible", "current_y_pct": config["y_pct"]}
    evaluated = sum(s["end_ms"] - s["start_ms"] for s in faces)
    current = _clear_share(faces, caption_rect(config, config["y_pct"]))
    chosen, best = None, None
    for y in range(CAPTION_BAND_PCT[0], CAPTION_BAND_PCT[1] + 1):
        share = _clear_share(faces, caption_rect(config, y))
        if best is None or share > best[1]:
            best = (y, share)
        if share >= CAPTION_CLEAR_PCT:
            chosen = (y, share)
            break
    per_clip = []
    if chosen:
        by_clip = {}
        for s in faces:
            by_clip.setdefault(s["clip_id"], []).append(s)
        rect = caption_rect(config, chosen[0])
        per_clip = [{"clip_id": k, "clear_pct": round(_clear_share(v, rect), 1)} for k, v in by_clip.items()]
    result = {**base, "current_y_pct": config["y_pct"], "current_clear_pct": round(current, 1),
              "evaluated_ms": evaluated, "per_clip": per_clip[:40],
              "partial_data": projection["summary"]["status"] != "computed"}
    if chosen is None:
        return {**result, "status": "no_position_in_band", "best_y_pct": best[0], "best_clear_pct": round(best[1], 1)}
    result.update(y_pct=chosen[0], clear_pct=round(chosen[1], 1))
    if chosen[0] == config["y_pct"]:
        return {**result, "status": "current_position_clear"}
    result["status"] = "suggested"
    if cues:
        # A changed position is a custom caption configuration (validate_caption_config rule).
        result["candidate_command"] = {"type": "caption.configure",
                                       "payload": {"config": {**config, "preset": "custom", "y_pct": chosen[0]}}}
    else:
        result["status"] = "no_captions"
    return result


# ------------------------------------------------------- public views

def public_regions(projection, limit=MAX_REGIONS):
    """Merged output-time face regions (canvas px). Only under frame consent."""
    out = []
    for s in projection["samples"]:
        if s["state"] != "face":
            continue
        rect = [round(v) for v in s["face"]]
        mouth = [round(v) for v in s["mouth"]]
        last = out[-1] if out else None
        if (last and last["end_ms"] >= s["start_ms"] - 1 and last["clip_id"] == s["clip_id"]
                and max(abs(p - q) for p, q in zip(last["face"], rect)) <= REGION_MERGE_PX):
            last["end_ms"] = s["end_ms"]
            continue
        out.append({"start_ms": s["start_ms"], "end_ms": s["end_ms"], "clip_id": s["clip_id"],
                    "face": rect, "mouth_chin": mouth})
    return out[:limit], max(0, len(out) - limit)


def report(tape, projection, face_clearance, face_overlaps, *, include_regions: bool):
    """``measurements.face`` for readiness (Studio and MCP share it)."""
    summary = dict(projection["summary"])
    summary["face_clearance"] = face_clearance
    summary["face_overlaps"] = face_overlaps
    summary["caption_placement"] = caption_placement(tape, projection)
    if include_regions:
        rows, omitted = public_regions(projection)
        summary.update(regions=rows, regions_omitted=omitted, regions_included=True)
    else:
        summary.update(regions=None, regions_included=False,
                       regions_require="frames consent (same grant as preview/take frames)")
    return summary


def recipe_facts(projection) -> dict:
    """Compact facts for scene recipes (output time, canvas px)."""
    if projection is None:
        return {"status": "unknown", "reason": "no_face_data", "samples": []}
    s = projection["summary"]
    return {"status": s["status"], "reason": s["reason"],
            "samples": [(r["start_ms"], r["end_ms"], r["face"], r["mouth"]) for r in projection["samples"]
                        if r["state"] == "face"]}
