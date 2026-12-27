"""Read-only output-clock checks and decoded preview audio measurements.

Cue alignment compares authored placements to Director anchors. It does not
infer lip sync or intelligibility from the duration or loudness of a mix.
"""

from __future__ import annotations

from itertools import combinations, pairwise

from . import sound_director, sound_library
from .audio_master import _base, _ebu
from .brand_outro import tail_ms
from .media import MediaError, _run, parse_silences, require_binary
from .media_library import LibraryError
from .project_commands import multi_output_clips
from .sound_profile import BRAND


def _check(key, status, message):
    return {"id": key, "status": status, "message": message}


def _measure(preview, duration, silence_ms, silence_db):
    """Use only the current server-selected render. No caller path in errors."""
    if preview.is_symlink() or not preview.is_file() or not 0 < duration <= 1210000:
        raise MediaError("Anteprima non valida.")
    log = _run(
        _base(require_binary("ffmpeg"))
        + [
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov",
            "-threads",
            "2",
            "-t",
            f"{duration / 1000 + 0.25:.3f}",
            "-i",
            str(preview),
            "-map",
            "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-af",
            f"silencedetect=n={silence_db}dB:d={silence_ms / 1000:.3f},ebur128=peak=true:framelog=verbose",
            "-f",
            "null",
            "-",
        ],
        timeout_s=18,
    ).stderr
    measured = _ebu(log)
    gaps = parse_silences(log, duration)
    return {
        **measured,
        "preview_measured": True,
        "longest_silence_ms": max((i.end_ms - i.start_ms for i in gaps), default=0),
    }


def _audible(row, mix):
    bus = row.get("bus", "fx")
    return not (
        row.get("muted")
        or mix.get("buses", {}).get(bus, {}).get("muted")
        or (mix["fx_muted"] and bus != "voiceover")
    )


def _timeline(view, settings, metrics):
    mix = view.audio_mix
    active = [c for c in view.audio_clips if _audible(c, mix)]
    accents = sorted(
        (c for c in active if c.get("bus") not in ("music", "voiceover")),
        key=lambda c: c["start_ms"],
    )
    overlaps = sum(
        a["start_ms"] + a["duration_ms"] > b["start_ms"] for a, b in combinations(accents, 2)
    )
    cfg = settings.get("director", {})
    spacing = cfg.get("spacing_ms") or {"dynamic": 450, "documentary": 1700, "creator": 800}.get(
        settings.get("profile"), 1000
    )
    # A rise and its landing are a single accent, even when the rise is short.
    dense = sum(
        b["start_ms"] - a["start_ms"] < spacing
        and not (a.get("bus") == "riser" and a["start_ms"] + a["duration_ms"] == b["start_ms"])
        for a, b in pairwise(accents)
    )
    metrics.update(
        accent_count=len(accents),
        overlap_count=overlaps,
        dense_pairs=dense,
        manual_count=len(view.audio_clips) - len(sound_director.managed_clips(view)),
    )
    crowded = dense or len(accents) > cfg.get("max_cues", 12)
    yield _check(
        "overlap",
        "review" if overlaps else "pass",
        f"Sovrapposizioni fra accenti attivi · {overlaps}.",
    )
    yield _check(
        "density",
        "review" if crowded else "pass",
        f"Accenti attivi · {len(accents)}. Coppie a meno di {spacing} ms · {dense}.",
    )
    camera = not mix["voice_muted"] and any(
        c["source"]["has_audio"] and not c.get("muted") for c in view.clips
    )
    speech = camera or any(c.get("bus") == "voiceover" for c in active)
    yield _check(
        "voice",
        "pass" if speech else "review",
        "Canale voce attivo. Presenza e chiarezza del parlato da verificare in ascolto."
        if speech
        else "Nessun canale voce attivo. Verifica se è intenzionale.",
    )


def _alignment(tape, profile, available, tolerance, metrics):
    if profile.get("profile_id", BRAND) != BRAND:
        yield _check(
            "sync", "pending", "Confronto con il piano saltato. Moltisanti Signature non è attivo."
        )
        return
    try:
        plan = sound_director.plan(tape, profile, available)
    except LibraryError:
        yield _check(
            "sync", "review", "Confronto non disponibile. Verifica bozza, hook e limiti del piano."
        )
        return
    # Match each authored cue at most once. Manual layers are respected by
    # plan() and excluded from excess placements, including edited Director clips.
    view = tape.view
    actual = list(sound_director.managed_clips(view).values())
    missing = 0
    for cue in plan["cues"]:
        sha = sound_library.lookup(cue["sound"])["sha256"]
        match = next(
            (
                c
                for c in actual
                if c["asset_sha256"] == sha and abs(c["start_ms"] - cue["start_ms"]) <= tolerance
            ),
            None,
        )
        if match is None:
            missing += 1
        else:
            actual.remove(match)
    metrics.update(missing_cues=missing, extra_cues=len(actual))
    stale = missing or actual or plan["missing"]
    yield _check(
        "sync",
        "review" if stale else "pass",
        f"Tolleranza ±{tolerance} ms. Eventi mancanti · {missing}. Fuori piano · {len(actual)}. Suoni da sincronizzare · {len(plan['missing'])}.",
    )
    drift = plan["smart_mix"] != view.audio_mix.get("smart_mix")
    yield _check(
        "mixer",
        "review" if drift else "pass",
        "Mix diverso dal profilo. Ricalcola la bozza."
        if drift
        else "Mix coerente con la modalità salvata.",
    )


def _audio(master, q, metrics):
    peak = metrics["true_peak_dbtp"]
    level = metrics["integrated_lufs"]
    gap = metrics["longest_silence_ms"]
    limit = (master["true_peak_tenths"] if master["enabled"] else q.get("peak_tenths", -10)) / 10
    if peak is None:
        yield _check("peak", "fail", "Nessun segnale audio misurabile nella preview.")
    else:
        status = "fail" if peak >= 0 else "review" if peak > limit else "pass"
        yield _check("peak", status, f"Picco reale {peak:g} dBTP · limite {limit:g} dBTP.")
    if level is None:
        yield _check("loudness", "review", "Livello integrato non misurabile.")
    else:
        target = master["target_lufs"]
        outside = abs(level - target) > 1 if master["enabled"] else not -24 <= level <= -12
        reference = f"target {target} ±1 LU" if master["enabled"] else "riferimento −24…−12 LUFS"
        yield _check(
            "loudness",
            "review" if outside else "pass",
            f"Livello integrato {level:g} LUFS · {reference}.",
        )
    yield _check(
        "silence",
        "review" if gap else "pass",
        f"Pausa più lunga rilevata · {gap} ms." if gap else "Nessun silenzio oltre soglia.",
    )


def report(tape, profile, available, preview=None):
    """Inspect an immutable variant snapshot and optionally its verified MP4."""
    settings = profile["settings"]
    q = settings.get("quality", {})
    metrics = {
        "preview_measured": False,
        "integrated_lufs": None,
        "true_peak_dbtp": None,
        "loudness_range_lu": None,
        "longest_silence_ms": None,
        "missing_cues": 0,
        "extra_cues": 0,
    }
    clips = multi_output_clips(tape)
    checks = list(_timeline(tape.view, settings, metrics))
    if not clips:
        checks.append(_check("timeline", "fail", "Aggiungi almeno una clip alla bozza."))
    else:
        checks.extend(_alignment(tape, profile, available, q.get("sync_tolerance_ms", 50), metrics))
        if preview is None:
            checks.append(
                _check("preview", "pending", "Genera una preview aggiornata per misurare il mix.")
            )
        else:
            try:
                duration = clips[-1]["output_end_ms"] + tail_ms(tape)
                metrics.update(
                    _measure(preview, duration, q.get("silence_ms", 1000), q.get("silence_db", -50))
                )
            except (MediaError, OSError, UnicodeError):
                checks.append(
                    _check(
                        "preview",
                        "fail",
                        "Audio non leggibile. Verifica FFmpeg e rigenera la preview.",
                    )
                )
            else:
                checks.extend(_audio(tape.view.multi_audio, q, metrics))
    statuses = {c["status"] for c in checks}
    status = "fail" if "fail" in statuses else "review" if statuses - {"pass"} else "pass"
    return {"status": status, "checks": checks, "metrics": metrics}
