"""Offline WebRTC voice trials. No media or transcript leaves this process."""
import subprocess
import uuid
from dataclasses import replace

from pausio.domain import Interval
from pausio.media import require_binary
from pausio.planner import CUT_PRESETS, policy_from_cut_settings, propose_segments
from pausio.project_commands import ProjectFormatError


def voice_gaps(path, start, end):
    import webrtcvad
    if not 0 <= start < end or end-start > 600_000:
        raise ValueError("Invalid voice window")
    args = [require_binary("ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist",
            "file", "-format_whitelist", "mov,matroska,webm", "-ss", f"{start/1000:.3f}",
            "-i", str(path), "-t", f"{(end-start)/1000:.3f}", "-map", "0:a:0",
            "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]
    pcm = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         timeout=180, check=True).stdout
    detector = webrtcvad.Vad(1)
    # 20 ms frames. Only gaps bounded by voice can be shortened.
    previous = None
    gaps = []
    for pos in range(0, len(pcm)-639, 640):
        if detector.is_speech(pcm[pos:pos+640], 16000):
            now = pos // 32
            if previous is not None and now-previous >= 350:
                gaps.append(Interval(previous, now))
            previous = now+20
    return gaps


def compare(tape, clip, gaps):
    a, b = clip["start_ms"], clip["end_ms"]
    protected = [(c["start_ms"], c["end_ms"]) for src in tape.view.source_captions
                 if src["sha256"] == clip["source"]["sha256"] for c in src["cues"]]
    safe = [g for g in gaps if not any(a+g.start_ms < y and x < a+g.end_ms
                                      for x, y in protected)]
    results = []
    for preset, fields in CUT_PRESETS.items():
        policy = policy_from_cut_settings(dict(preset=preset, **fields))
        policy = replace(policy, speech_padding_before_ms=max(200,policy.speech_padding_before_ms),
                         speech_padding_after_ms=max(150,policy.speech_padding_after_ms),
                         edge_tolerance_ms=0)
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
                            blocked=blocked, protected_count=len(gaps)-len(safe)))
    return results
