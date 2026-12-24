# Preset hypotheses

Every entry below is an **unvalidated hypothesis**. None of them is a finding drawn
from the catalog, because the catalog has only metadata-level evidence so far. Each
seed's source is listed. A hypothesis becomes a Pausio default only after it passes
its acceptance test on two different Pausio-owned or synthetic sources, as the plan
requires. Presets must stay original and adjustable. No fixed zoom schedules. No
copying of another creator's branding.

## Template

```markdown
### H<n> · <short name>

Status: unvalidated | in A/B | accepted as adjustable default | rejected
Source of the idea: <plan section, skill, public guidance URL, or catalog ref_ids with evidence code>

- Observation: <pattern, with ref_ids and evidence level (M/F/P/L); "none yet" is allowed>
- Counterexample: <ref_id(s) or condition where the pattern fails or would hurt>
- Proposed adjustable default: <parameter, initial value, allowed range, where it lives (typed command / preset field)>
- A/B (single variable): <the one variable changed; everything else fixed>
  - Source 1: <Pausio-owned or synthetic source, format>
  - Source 2: <different source and format>
- Acceptance test: <measurable check on the rendered output + human review step; what counts as fail>
- Result: <date, Studio build, revision IDs, reviewer, outcome; retention only from real analytics>
```

## Seed hypotheses (unvalidated)

### H1 · First useful answer early in the opening

Status: unvalidated
Source: `pausio-social-retention` skill ("State the question in the opening beat …
count … time to first useful answer"). Plan Phase 1 Editorial slice ("First useful
answer timed").

- Observation: none yet. Catalog chapter markers (`M`) only show where creators *say*
  the first section ends: from 0:17 (DS-05) to 5:05 (TU-04). That is not the first
  answer.
- Counterexample to look for: long-form data stories and personal essays (DS-03,
  DS-04, PS-04), whose openings may be built to delay the answer on purpose.
- Proposed adjustable default: a readiness warning (not an automatic cut) when the
  first useful answer comes after N seconds of output. N is a per-format setting with
  no default value until playback evidence exists.
- A/B: change only the opening take order (question first or context first). Source 1
  is the Rattle multi-take opinion. Source 2 is the security explainer (plan
  Validation §4).
- Acceptance test: the reviewer marks question and answer timecodes on both renders.
  No words are dropped at the joins (listen around each join). Breaths that were kept
  on purpose survive. It fails if the reordered draft contradicts the source meaning.

### H2 · Two-line meaning-grouped captions

Status: unvalidated
Source: plan Phase 1 Captions slice (trial two lines, 60–72 px at 1080×1920,
adjustable safe area). Public guidance: Netflix English Timed Text Style Guide,
"Maximum two lines", "42 characters per line", adult reading speed "up to 20
characters per second" —
<https://partnerhelp.netflixstudios.com/hc/en-us/articles/217350977-English-Timed-Text-Style-Guide>.
That guide is written for long-form subtitles, not vertical social captions.

- Observation: none yet (caption group size needs `P` evidence).
- Counterexample to look for: word-by-word karaoke styles, and short videos whose
  captions sit as single words over the face.
- Proposed adjustable default: Minimal and Editorial styles with max_lines = 2,
  font size inside the 60–72 px trial range, and grouping by meaning before character
  count. All of these stay editable per project.
- A/B: change only the grouping policy (meaning-first or fixed word count), with the
  same font, size and position. Source 1 is an Italian/English technical explainer.
  Source 2 is the outdoor speech.
- Acceptance test: no caption crosses a cut without being split or flagged. No
  one-frame flashes. Reading speed is computed per card. Phone review at 390 px finds
  no collision with the face or platform UI.

### H3 · Gentle push only where the face is stable

Status: unvalidated
Source: `pausio-social-motion-design` ("Leave motion off on tight moving faces.
Compare the same shot with and without a gentle push."). Plan Phase 0 ("Avoid fixed
zoom schedules").

- Observation: none yet (movement needs `P` evidence).
- Counterexample to look for: walk-and-talk personal stories (PS-02, PS-05), where
  the camera is already moving.
- Proposed adjustable default: push is off by default. It is offered as a suggestion
  only on shots where face analysis reports a stable, well-framed face, with a bounded
  scale ceiling and an ease of at least the brand motion duration. It is never placed
  on a timer.
- A/B: on the same shot, change only push on or off. Source 1 is the studio portrait.
  Source 2 is the multi-take opinion.
- Acceptance test: matched frames at entry, midpoint and exit keep the eyes and chin
  in frame. No added jitter on playback. The reviewer prefers the push version or is
  indifferent on both sources, otherwise the push stays off.

### H4 · Voice master trial at -14 LUFS / -1 dBTP

Status: unvalidated
Source: plan Phase 1 Voice slice ("Trial target -14 LUFS integrated, ceiling -1
dBTP, configurable"). Counter-reference: EBU R 128 recommends an average programme
loudness of -23 LUFS for broadcast (<https://tech.ebu.ch/publications/r128>), so no
single target suits every destination.

- Observation: none (needs `L` evidence and measurement of Pausio renders, not of
  catalog videos).
- Counterexample to look for: quiet personal monologues, where strong compression to
  reach the target could produce audible pumping.
- Proposed adjustable default: target_lufs = -14 and true_peak_ceiling = -1 dBTP
  as a configurable preset, measured on the rendered output with FFmpeg `loudnorm` or
  `ebur128`.
- A/B: change only the mastering on or off, with denoise, EQ and compression
  unchanged. Source 1 is the outdoor speech. Source 2 is the studio portrait.
- Acceptance test: the measured integrated loudness and true peak are within
  tolerance on the rendered file. Listening finds no pumping, clipping or breath
  exaggeration. It fails on any audible artifact even if the numbers pass.

### H5 · One worked-example card per explainer beat

Status: unvalidated
Source: `pausio-social-motion-design` ("Use an existing graphic.overlay for a short
hook and one scene.template for a worked example"). Plan format table (Explainer:
"One worked example with readable source").

- Observation: none yet (graphics dwell needs `P` evidence).
- Counterexample to look for: tech news (TN-*), where several dated screenshots may
  be needed instead of a single card.
- Proposed adjustable default: at most one full-screen scene.template per explainer
  beat. Dwell is derived from the narration span it covers, not from a fixed number
  of seconds.
- A/B: change only the card form (full-screen card or upper-field floating insight)
  for the same beat. Source 1 is the security explainer. Source 2 is the model
  benchmark chart.
- Acceptance test: the source attribution can be read on a phone. Narration is
  preserved. No invented metrics. The card does not collide with captions, which is
  checked on the entry, midpoint and exit frames.
