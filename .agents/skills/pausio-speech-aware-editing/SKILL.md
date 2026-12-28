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

## Per-cut speech integrity (SP-01, D2/D3/D4)

Read `speech_integrity` from the dry run of `pausio_propose`/`pausio_derive_proposal`
(and `pausio_get_evidence` kind cut) before proposing a
cut and from `pausio_get_readiness` before recommending a proposal. It is
text-free and needs the text grant for word timing. Example edge (real fields):

```json
{"clip_id": "1111…", "asset_id": "<take sha256>", "edge": "end", "source_ms": 700,
 "output_ms": 700, "new": true, "status": "clipped", "evidence": "caption_word_timing",
 "nearest_word_boundary_ms": 200, "inside_word": true, "quiet_interval": null, "reason": null}
```

- `clipped` (readiness `speech_word_clipped`, the only error): inside a
  verified word by ≥ `padding_ms` (60). Fix with `clip.trim` to the word
  boundary plus padding, re-validate, then listen.
- `tight` (`speech_edge_tight`, warning): within padding of a word or barely
  inside it. Listen around `output_ms`; widen if the tail sounds cut.
- `ok`: no verified word within padding and words observed on both sides —
  still not proof of silence (`silence_proven:false`); listening decides.
- `unknown` (`speech_edge_unverified`): read `reason`
  (`no_word_timing`, `no_word_timing_near_edge`,
  `inside_phrase_without_word_timing`, `text_consent_required`). Listen with
  `pausio_get_proposal_audio` or add word timing (local ASR / captions) instead
  of guessing. `evidence:"vad"` means only a quiet interval was seen.
- `coverage[]` shows per take `coverage_pct` and `untimed_output_ranges`;
  `speech_timing_coverage_partial` marks where evidence is missing.
- `duplicates.source_spans` / `duplicates.repeated_joins`
  (`duplicate_source_span`, `repeated_join`): the same take audio or join
  plays twice. Decide editorially; numbers only, never a semantic repetition
  judgement (that stays with the Director).
