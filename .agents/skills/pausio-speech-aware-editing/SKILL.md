---
name: pausio-speech-aware-editing
description: Review local WebRTC voice gaps against speech and cue timing before shortening pauses.
---

Run compare before effects. Inspect every excluded source interval against available word timestamps and listen around joins when possible. Treat quiet consonants, interjections, overlapping voices, ambient noise and incomplete captions as risks. Keep uncertain audio. A VAD gap does not authorize an arbitrary trim. Check both tails after rendering. Report when audio cannot be heard and never claim that a meter proves intelligibility.
Use full-source VAD benchmarks without temporary clip additions. Keep acoustic gap counts separate from protected cut recommendations and listening checks.
