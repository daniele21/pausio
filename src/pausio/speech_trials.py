"""Offline WebRTC and Silero voice trials; no audio or transcript leaves this process."""
import subprocess
import uuid
from dataclasses import replace

from pausio.domain import Interval
from pausio.media import require_binary
from pausio.planner import CUT_PRESETS, policy_from_cut_settings, propose_segments
from pausio.project_commands import ProjectFormatError
from pausio.word_alignment import speech_protection
from pausio.word_reconciliation import reconcile, STEP_MS


def decode(path, start, end):
    if not 0 <= start < end or end-start > 600_000:
        raise ValueError("Invalid voice window")
    args = [require_binary("ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist",
            "file", "-format_whitelist", "mov,matroska,webm", "-ss", f"{start/1000:.3f}",
            "-i", str(path), "-t", f"{(end-start)/1000:.3f}", "-map", "0:a:0",
            "-af", "aresample=16000:async=1:first_pts=0", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         timeout=180, check=True).stdout


MODES = {"webrtc": (0, 1, 2, 3), "silero": (35, 50, 65)}


def gaps_from_flags(flags, step):
    previous = None
    gaps = []
    for index, speech in enumerate(flags):
        if speech:
            now = index * step
            if previous is not None and now - previous >= 350:
                gaps.append(Interval(previous, now))
            previous = now + step
    return gaps


def silero_scores(pcm):
    """One local inference pass, shared by every threshold and the review evidence."""
    import struct
    from silero_vad_lite import SileroVAD
    model = SileroVAD(16000)
    scores = []
    for i in range(0, len(pcm)-1023, 1024):
        samples = struct.unpack_from("<512h", pcm, i)
        score = model.process(struct.pack("<512f", *(x/32768 for x in samples)))
        if not 0 <= score <= 1:
            raise ValueError("Invalid VAD output")
        scores.append(score)
    return scores


def detections(pcm, engine, levels, *, scores=None):
    if engine not in MODES or any(type(v) is not int or v not in MODES[engine] for v in levels):
        raise ValueError("Invalid detection settings")
    if engine == "webrtc":
        import webrtcvad
        for level in levels:
            detector = webrtcvad.Vad(level)
            flags = (detector.is_speech(pcm[i:i+640], 16000) for i in range(0,len(pcm)-639,640))
            yield level, gaps_from_flags(flags, 20)
    else:
        if scores is None:
            scores = silero_scores(pcm)
        for level in levels:
            yield level, gaps_from_flags((x >= level/100 for x in scores), STEP_MS)


def analyze_silero(path, start, end, level, protection, source_duration):
    pcm = decode(path,start,end)
    scores = silero_scores(pcm)
    gaps = next(detections(pcm,"silero",[level],scores=scores))[1]
    return gaps, reconcile(gaps,scores,protection,start=start,end=end,source_duration=source_duration)


def voice_gaps(path, start, end, engine="webrtc", level=1):
    return next(detections(decode(path,start,end),engine,[level]))[1]


def benchmark(path, duration, protection=None):
    pcm = decode(path,0,duration)
    rows = []
    for engine, levels in MODES.items():
        scores = silero_scores(pcm) if engine == "silero" else None
        for level, gaps in detections(pcm,engine,levels,scores=scores):
            saved, protected = {}, {}
            safe, count = protection.safe_gaps(gaps, end=duration) if protection else ([], 0)
            for preset in CUT_PRESETS:
                kept = propose_segments(duration,gaps,trial_policy(preset))
                saved[preset] = duration-sum(x.duration_ms for x in kept)
                if protection and protection.intervals:
                    guarded = propose_segments(duration, safe, trial_policy(preset))
                    protected[preset] = duration-sum(x.duration_ms for x in guarded)
            row = dict(engine=engine,level=level,gaps=len(gaps),
                       longest_ms=max((g.duration_ms for g in gaps),default=0),
                       potential_ms=saved,protected_potential_ms=protected or None,
                       protected_count=count)
            if engine == "silero":
                row["reconciliation"] = reconcile(gaps,scores,protection,start=0,end=duration,
                                                   source_duration=duration)
            rows.append(row)
    return rows


def evidence_report(path, duration, *, transcript=None, cues=(), protection=None, min_asr_gap_ms=150):
    """Run one offline decode + Silero pass and return benchmark plus unified pause evidence."""
    from pausio.pause_evidence import analyze_pause_evidence

    pcm = decode(path, 0, duration)
    protection = protection or speech_protection(duration, transcript, cues)
    scores = silero_scores(pcm)
    vad_map = {
        "webrtc": next(detections(pcm, "webrtc", [1]))[1],
        "silero": next(detections(pcm, "silero", [50], scores=scores))[1],
    }
    rows = []
    for engine, levels in MODES.items():
        eng_scores = scores if engine == "silero" else None
        for level, gaps in detections(pcm, engine, levels, scores=eng_scores):
            saved, protected = {}, {}
            safe, count = protection.safe_gaps(gaps, end=duration) if protection else ([], 0)
            for preset in CUT_PRESETS:
                kept = propose_segments(duration, gaps, trial_policy(preset))
                saved[preset] = duration - sum(x.duration_ms for x in kept)
                if protection and protection.intervals:
                    guarded = propose_segments(duration, safe, trial_policy(preset))
                    protected[preset] = duration - sum(x.duration_ms for x in guarded)
            row = dict(
                engine=engine,
                level=level,
                gaps=len(gaps),
                longest_ms=max((g.duration_ms for g in gaps), default=0),
                potential_ms=saved,
                protected_potential_ms=protected or None,
                protected_count=count,
            )
            if engine == "silero":
                row["reconciliation"] = reconcile(
                    gaps, scores, protection, start=0, end=duration, source_duration=duration
                )
            rows.append(row)
    evidence = analyze_pause_evidence(
        pcm,
        duration_ms=duration,
        transcript=transcript,
        cues=cues,
        vad_gaps_by_engine=vad_map,
        silero_scores=scores,
        min_asr_gap_ms=min_asr_gap_ms,
    )
    return {"benchmark": rows, "evidence": evidence}


def trial_policy(preset):
    policy = policy_from_cut_settings(dict(preset=preset, **CUT_PRESETS[preset]))
    return replace(policy, speech_padding_before_ms=max(200,policy.speech_padding_before_ms),
                   speech_padding_after_ms=max(150,policy.speech_padding_after_ms),
                   edge_tolerance_ms=0)


def clip_protection(tape, clip, transcript=None):
    cues = [c for src in tape.view.source_captions
            if src["sha256"] == clip["source"]["sha256"] for c in src["cues"]]
    return speech_protection(clip["source"].get("duration_ms", clip["end_ms"]),
                             transcript, cues)


def compare(tape, clip, gaps, protection=None):
    a, b = clip["start_ms"], clip["end_ms"]
    protection = protection or clip_protection(tape, clip)
    safe, count = protection.safe_gaps(gaps, a, b)
    results = []
    for preset in CUT_PRESETS:
        policy = trial_policy(preset)
        kept = propose_segments(b-a, safe, policy)
        removed = b-a-sum(i.duration_ms for i in kept)
        parts = [{"clip_id":uuid.uuid4().hex,"start_ms":a+i.start_ms,"end_ms":a+i.end_ms}
                 for i in kept] if len(kept)<=24 else []
        blocked = not parts
        if removed and parts:
            try:
                tape.append("clip.split", {"clip_id":clip["clip_id"], "parts":parts})
            except ProjectFormatError:
                blocked = True
        results.append(dict(preset=preset, parts=parts, removed_ms=removed,
                            blocked=blocked, protected_count=count))
    return results
