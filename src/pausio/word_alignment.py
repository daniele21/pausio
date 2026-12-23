"""Conservative source-time speech protection from genuine local ASR clocks.

Text is used only to detect incomplete alignment. No interpolated timestamps,
model inference, project mutation or remote observation happens here.
"""
from bisect import bisect_right
from dataclasses import dataclass
import unicodedata

from pausio.domain import Interval


def _text_key(value):
    # Allow whitespace/case differences (Whisper tokens may have leading
    # spaces), but never treat missing punctuation or words as complete.
    return "".join(unicodedata.normalize("NFC", value).casefold().split())


def complete_words(row, duration):
    """Return original word clocks only for a complete, ordered phrase."""
    words = row.get("words")
    text = row.get("text", "")
    if not isinstance(words, list) or not words or not isinstance(text, str):
        return ()
    previous = row["start_ms"]
    limit = min(duration, row["end_ms"])
    for word in words:
        if not isinstance(word, dict):
            return ()
        a, b, value = word.get("start_ms"), word.get("end_ms"), word.get("text")
        if (type(a) is not int or type(b) is not int or not previous <= a < b <= limit
                or not isinstance(value, str) or not value.strip()):
            return ()
        previous = b
    if _text_key("".join(word["text"] for word in words)) != _text_key(text):
        return ()
    return tuple(words)


def _merged(intervals):
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return tuple(merged)


@dataclass(frozen=True)
class SpeechProtection:
    intervals: tuple
    summary: dict
    words: tuple = ()
    hard_intervals: tuple = ()

    def safe_gaps(self, gaps, start=0, end=None):
        """Intersect acoustic gaps with unprotected source time, then shift
        back to clip-local time. A protected word can never bridge two gaps.
        """
        ends = [b for _, b in self.intervals]
        safe, protected_count = [], 0
        for gap in gaps:
            a = start + gap.start_ms
            b = start + gap.end_ms
            if end is not None:
                b = min(b, end)
            if a >= b:
                continue
            cursor = a
            index = bisect_right(ends, a)
            touched = False
            while index < len(self.intervals):
                x, y = self.intervals[index]
                if x >= b:
                    break
                touched = True
                if x > cursor:
                    safe.append(Interval(cursor-start, x-start))
                cursor = max(cursor, y)
                if cursor >= b:
                    break
                index += 1
            if cursor < b:
                safe.append(Interval(cursor-start, b-start))
            protected_count += touched
        return safe, protected_count


def speech_protection(duration, transcript=None, cues=()):
    """Combine ASR and authored cue protection, retaining unaligned phrases.

    Source clocks belong to the immutable take; corrected/retimed captions
    without real alignment remain fully protected, including any ASR words.
    """
    intervals, aligned_words, hard = [], [], []
    stats = dict(asr_words=0, word_segments=0, segment_fallbacks=0,
                 caption_words=0, caption_fallbacks=0)

    def protect(a, b, *, hard_guard=False):
        a, b = max(0, a), min(duration, b)
        if a < b:
            intervals.append((a, b))
            if hard_guard:
                hard.append((a, b))

    def add(row, caption):
        words = complete_words(row, duration)
        if words:
            stats["caption_words" if caption else "asr_words"] += len(words)
            if not caption:
                stats["word_segments"] += 1
            for word in words:
                protect(word["start_ms"], word["end_ms"], hard_guard=caption)
                if not caption:
                    aligned_words.append((word["start_ms"], word["end_ms"]))
        else:
            stats["caption_fallbacks" if caption else "segment_fallbacks"] += 1
            protect(row["start_ms"], row["end_ms"], hard_guard=True)
            # Preserve even valid outlying clocks from a partially aligned
            # ASR segment; the phrase itself stays protected.
            for word in row.get("words", ()):
                protect(word["start_ms"], word["end_ms"], hard_guard=True)

    for row in (transcript or {}).get("segments", ()):
        add(row, False)
    for row in cues:
        add(row, True)
    aligned = stats["asr_words"] + stats["caption_words"]
    fallback = stats["segment_fallbacks"] + stats["caption_fallbacks"]
    mode = ("mixed" if aligned and fallback else "word" if aligned
            else "segment" if fallback else "unavailable")
    return SpeechProtection(_merged(intervals), {"mode": mode, **stats},
                            tuple(sorted(aligned_words)), _merged(hard))
