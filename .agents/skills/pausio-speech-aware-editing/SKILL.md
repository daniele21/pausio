---
name: pausio-speech-aware-editing
description: Review local WebRTC voice gaps against speech and cue timing before shortening pauses.
---

Run compare before effects. Inspect every excluded source interval against available word timestamps and listen around joins when possible. Treat quiet consonants, interjections, overlapping voices, ambient noise and incomplete captions as risks. Keep uncertain audio. A VAD gap does not authorize an arbitrary trim. Check both tails after rendering. Report when audio cannot be heard and never claim that a meter proves intelligibility.
Use full-source VAD benchmarks without temporary clip additions. Keep acoustic gap counts separate from protected cut recommendations and listening checks.

Silero/Whisper disagreements can expose review-only boundary candidates and
bounded listening ranges. Compare acoustic score cores against real adjacent
word clocks and hard caption/unaligned guards. Keep ordinary protected
proposals unchanged and never apply a candidate solely because its score is
low. Evaluate the original speech and caption remapping before any draft edit.
