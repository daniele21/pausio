# Social post-production roadmap

Planning baseline 2026-12-24, main 3336def. This is a backlog. Consult
[UI/MCP parity](UI_MCP_PARITY.md), [tool catalog](TOOL_CATALOG.md),
[Director](AI_DIRECTOR.md) and [components](SOCIAL_COMPOSITION_COMPONENTS.md)
for implemented behavior. Keep the existing Studio project, typed reducer and
FFmpeg renderer authoritative. Creative reasoning lives in the connected client.

## Product outcome and priorities

A creator selects takes, grants AI Director once for the chosen variant and
modalities, gives a brief, reviews an editable preview, then approves and exports
in Studio. Manual editing stays available throughout. Rank work by cross-format
reach, cost of visible or audible defects and ability to validate via MCP.
A private pilot can expose failures. Require a second format before making a
pilot-specific choice a shared default.

| Format | Reference candidates | First acceptance example |
| --- | --- | --- |
| Opinion | Y Combinator, Simon Sinek | Natural question, answer and conclusion across takes |
| Explainer | IBM Technology, Cleo Abram | One worked example with readable source |
| Tech news | Fireship, Matt Wolfe | Dated evidence and legible screenshot |
| Data story | Vox, Johnny Harris | Chart with units, baseline and attribution |
| Tutorial | Ali Abdaal, Kevin Stratvert | Screen detail legible with face inset |
| Personal story | On-location creator monologues | Continuous voice across changing backgrounds |

## Phase 0 · Reference Lab and baseline

Working files live in [reference-lab/](reference-lab/README.md): the
[catalog](reference-lab/catalog.csv), the
[observation log template](reference-lab/observation-log-template.md), the
[preset hypotheses](reference-lab/preset-hypotheses.md) and the
[research queue check](reference-lab/research-queue.md).

- [x] Inventory server declarations and compare the connected client surface.
- [x] Sample 20–30 public videos across the six formats, at least three each.
  Start with [YC](https://www.youtube.com/watch?v=esvgwME4NyI) and
  [IBM Technology](https://www.youtube.com/playlist?list=PLOspHqNVtKAB6AzNie7BrFhbg4dv4Gfz8).
  Record canonical URL, creator, language, date, format, length, selection
  reason and access available. Record public views at observation time and
  compare within similar channel, age and format where available. Include
  ordinary performers as controls. Never infer causal retention or invent views.
  *2026-12-24: 29 videos verified via oEmbed and the public page, at least four
  per format with five ordinary-performer controls. Metadata only (`M`). Views
  dated, no playback.*
- [ ] For each accessible video log timecodes for first promise, first answer,
  evidence and close. Sample shot lengths, cuts, movement, graphics dwell,
  subtitle group size, contrast, safe area, voice continuity and sound cues.
  Distinguish metadata, sampled frames, continuous playback and actual listening.
  Link references without redistributing footage. Mark inaccessible evidence unknown.
  *Template only. Chapter markers recorded as metadata. No playback or listening
  evidence yet.*
- [ ] Turn recurring patterns into original, adjustable presets. A/B one variable
  on two different sources. Save the observation, counterexample, proposed
  default and acceptance test. Avoid fixed zoom schedules and copied branding.
  *Template and five unvalidated seed hypotheses drafted. No A/B run.*

Research queue, subject to licence, offline, Apple Silicon, latency and footprint review
(desk check of licence, offline use, platform and footprint in
[research-queue.md](reference-lab/research-queue.md). Latency is unmeasured):

| Source | Question to resolve before adoption |
| --- | --- |
| [Remotion skills](https://github.com/remotion-dev/skills), [caption grouping](https://www.remotion.dev/docs/captions/create-tiktok-style-captions), [libass](https://github.com/libass/libass) | Can timed word groups and selective emphasis survive render and replay? |
| [FFmpeg](https://ffmpeg.org/ffmpeg-filters.html), [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet) | Does processing improve intelligibility without pumping or clipped peaks? |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe), [Auto-Editor](https://github.com/WyattBlue/auto-editor), [WhisperX](https://github.com/m-bain/whisperX) | Which crop or timing failures remain after native analysis? |
| [Motion Canvas](https://github.com/motion-canvas/motion-canvas), [Manim](https://github.com/ManimCommunity/manim), [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO) | Which animation and timeline concepts fit existing typed commands? |

## MCP inventory and first engineering tickets

At baseline there are 43 server tools, including 13 montage tools. The 40
multi-take edit types are carried inside batches. The connected client listed
43 tools but described pause analysis with required clip_id alone alongside
scope, variant and revision. The server also accepts assets for a full-source
benchmark. A successful benchmark in one connection cannot establish portable
client support. Track three independent results per feature: server declaration,
client schema visibility and end-to-end execution. Compare against
src/pausio/mcp_tool_catalog.py and src/pausio/montage_access.py.

Existing calls below use the pausio_ prefix. Read permissions and active
variant first. Never send local paths, raw filters, credentials or arbitrary URLs.

| Step | Existing calls or commands | Evidence and failure handling |
| --- | --- | --- |
| Discover | get_capabilities, list_sessions, list_takes, get_montage | Match scope, variant, revision, allowed_commands, modalities and timeline. Stop on mismatch. |
| Prepare | prepare_takes, prepare_take_transcripts, get_batch_status, get_take_evidence | Check coverage and cache state per asset. Preserve missing timing as unknown. |
| Direct | get_take_frame, get_take_audio, analyze_montage_pauses, analyze_montage_face, suggest_montage_visual_fx | Compare with unchanged baseline. Log source time, speech risks and skipped analyses. Poll get_montage_job for montage jobs. |
| Plan | Client storyboard linked to asset IDs and integer half-open source ranges | For each beat store viewer question, spoken evidence, output placement, proposed commands, rationale and QA check. Recompute output timing after trims. |
| Edit | stage_montage_edits or apply_montage_edits | Proposal mode stages for review. Director applies reversible atomic batches within grant, at most 24 commands and 192 KiB. Read back revision after each write. |
| Compose | import_montage_asset, existing asset IDs, caption.*, graphic.overlay.*, scene.template.*, video.transform.*, audio.* | Respect upload consent, rights and size limits. Use command-specific source/output clocks. Validate collisions after edits. |
| Review | prepare_montage_preview, get_montage_job, get_montage_frame, get_montage_audio | Inspect the current rendered revision at output times. Check each join and longest caption. Missing audio playback stays unreviewed. |
| Recover | get_montage, history.undo, history.redo | After timeout read state before retrying. Undo only own changes at expected revision. Replan on concurrent edits. |

### Proposed contracts, in delivery order

These names are design proposals, unavailable until the catalog, Studio and
runtime tests land (D2 has landed locally; see its status note). Prefer extending discovery and reusing batch edits over
adding a separate tool for each effect.

1. [x] **D1 · Discover usable commands.** *Implemented server-side (branch feat/mcp-capabilities-discovery): protocol_version, tools_fingerprint, scoped feature flags, paged descriptors for all 40 types replayed through the real stage handler, explicit pause-analysis branches. Not yet verified: real client tools/list after refresh. Studio: the collapsed **Comandi avanzati** editor now generates its forms from the same descriptors (`POST /api/library/command-descriptors`, tested equal to the MCP pages); the specialised Studio panels still hard-code their forms.* Original scope: Extend get_capabilities with protocol
   version, per-operation argument shapes and scoped feature flags. Expose
   payload schemas, examples, units, bounds and clock for allowed commands
   via paged lookup by type. Today the batch payload is a generic object.
   Studio uses the same descriptors for advanced controls. Test stale clients,
   denied modalities and unsupported command versions. Compare actual tunnel
   tools/list after refresh. If a client cannot express the assets branch,
   evaluate a narrow benchmark alias backed by the same handler.
2. **D2 · Validate before writing.** Proposed pausio_validate_montage_edits
   accepts the same scope, variant, revision and commands as apply. Run the
   shared candidate builder without persisting, staging, rendering or consuming
   undo history. Return indexed errors, projected duration, changed ranges,
   word intersections, missing assets and caption collisions. Show identical
   issues in Studio. Reject stale revisions. Test that state and pending
   proposals are unchanged on both success and failure.
   **Status (D2 implemented, local tests
   only):** `pausio_validate_montage_edits` runs `montage_batch.build_candidate`,
   the builder stage/apply now share, under proposal or Director grants, with
   its own 20/min limiter and no Director batch budget. It reports indexed
   errors (all state-independent rejections, else the first failing index),
   projected duration, changed output ranges, word intersections from caption
   word timing (text consent only), missing files (presence/size, not
   re-hashed) and caption cue overlaps / scene co-occurrence (geometry
   unknown). Studio shows the same report on staged AI proposals and, since
   the advanced command editor, on human-authored batches via
   `POST /api/library/command-dry-run` (same builder as the widened
   `command-batch`; tests prove no state/revision/history/proposal change and
   identical errors and projection on apply). Not done: layout-geometry caption
   collisions, ASR-transcript (non-caption) word checks, and real ChatGPT/Claude
   client discovery of the 46-tool catalog.
3. **D3 · Inspect publication readiness.** Proposed pausio_get_montage_readiness
   takes scope, variant and revision. Return render revision, measured values,
   issue codes, severity, output ranges, evidence availability and suggested
   fixes. Studio links each issue to its timeline location. Reuse preview jobs
   for expensive measures. A stale render or absent listening check stays
   unknown. Never return private text without grant or auto-approve.
   *Status (D3): server, Studio backend and Studio UI implemented.* `pausio_get_montage_readiness` and
   `POST /api/library/montage-readiness` share `montage_readiness.collect` and
   return identical JSON (tested over real HTTP). It reads only, binds to the
   revision, is limited to 12/min, and never returns text. Its timeline checks
   cover empty timeline, missing/changed sources and composition assets, short
   clips, captions cut at joins, short/long/fast cues, flicker gaps, font
   outside the trial size, and muted/absent audio. Integrated LUFS and true
   peak come only from the measured sidecar of a preview of the exact current
   tape. A stale or absent render, black frames (not detected by the renderer)
   and listening stay `unknown`. Studio shows a collapsed *Pronto per
   pubblicare?* section in the review flow (`library_readiness_ui.js`): render
   status with measured LUFS, severity counts, Italian issue labels, and
   keyboard-operable issues that seek the current preview (output time) or the
   source take, with timeline highlight; covered by a real Playwright flow.
   Not done: black-frame detection, a sub-clip range marker on the timeline,
   and a real-client tools/list check after refresh. Contract: UI_MCP_PARITY.md § Publication readiness.
4. **D4 · Compare drafts.** Design scoped snapshots and comparison only after
   D1–D3. Bind baseline and candidate to immutable revisions within authorized
   scope. Compare duration, join risk, captions, loudness and matched frames.
   Disallow cross-variant access outside the grant. Keep original history intact.
   *Status (D4): server + Studio backend implemented, local tests only, Studio
   UI pending.* No snapshot store was needed: `pausio_compare_montage_drafts`
   and `POST /api/library/montage-compare` (shared `montage_compare.compare`,
   identical JSON, tested over real HTTP/MCP) compare two positions of the
   variant's existing undo/redo history, replayed read-only and referenced as
   `{history_index, digest}` (hash chain over the command prefix, so a
   reference is immutable or rejected as stale). `pausio_get_montage` lists
   the last 40 positions as `draft_history`. Scope is the single granted
   variant; other variants and drafts using takes outside the grant are
   rejected. It reports per side duration, clips, joins (word cuts with text
   consent), caption cue counts/overlaps/issue counts and D3 issue counts, plus
   deltas, and up to 6 matched source instants to fetch with the existing
   frame tools. Loudness is reported only from the existing measured sidecar
   of a render whose digest equals an exactly reconstructed draft (current
   tape or the position's tip-time document); otherwise `unknown`. Never text,
   pixels, renders or history/proposal changes; 12/min. Not done: Studio UI,
   comparing a pending proposal, cross-variant comparison (grants are
   single-variant), drafts lost to redo-tail truncation, and historical
   loudness once Studio has replaced that render (one per kind is kept).
   Contract: UI_MCP_PARITY.md § Compare drafts.

## Phase 1 · P0 publication-ready baseline

Deliver vertical slices through Studio and MCP. For each, save a baseline,
apply one change, render, inspect, undo and replay. Existing primitives
are starting points. Check actual renderer support before promising a preset.

| Slice | Work | Acceptance |
| --- | --- | --- |
| Editorial | Compare two openings, choose takes, remove duplicate claims and false starts, check technical names and primary sources | First useful answer timed, evidence traceable, intentional breaths and final words intact |
| Speech | Compare untouched audio with WebRTC and Silero, protected presets and joins | No automatic split across protected words. Inspect uncertain boundaries and preserve original on ambiguity |
| Voice | Match clip gains, test denoise, EQ, compression and de-essing individually, master and limit peaks | Measure rendered output. Trial target -14 LUFS integrated, ceiling -1 dBTP, configurable. Check intelligibility and artifacts by listening |
| Picture | Match exposure and white balance, evaluate stable crop, selective push and stabilization | Compare matched frames, preserve eyes and chin, skip ambiguous faces and excessive crop |
| Captions | Correct text without repeating ASR. Start with Minimal and Editorial. Group by meaning, remap through trims and highlight selected terms | Trial two lines, 60–72 px at 1080×1920, adjustable safe area. Verify Italian/English terms, font fallback, timing and contrast on phone |
| Brand | Reusable palette, fonts, accent, margins, motion duration and easing. Hook, keyword, lower third, callout, source card, takeaway and image | Typed placement, edit and removal. Static fallback. Inspect entry, midpoint and exit against face, captions and platform controls |
| QA | Report failures, warnings and unknowns with timecodes and remediation | Block broken media, invalid timings and stale render claims. Review sync, unintended black frames, audio, facts and ending before manual approval |

## Phases 2 and 3

**P1 creative expansion.** Contextual owned B-roll, dated screenshots,
screen highlights, picture-in-picture, comparison cards, counters, diagrams,
charts with units and progress indicators. Test music ducking, fades, selective
transitions and SFX against voice-only. Add Karaoke, Dynamic and Bold caption
variants, cover selection and comparison of alternative drafts.

**P2 selective investment.** Dynamic tracking, phonetic realignment, generated
inserts, complex typography and cinematic effects only after recording a
repeated defect or user need. For autonomous direction, compare one variable
at a time, cap iterations and resource use, stop on regressions, preserve user
preferences explicitly and leave publication under human control.

## Agent guidance backlog

Extend existing ai-director, social-retention, social-motion-design, subtitles,
speech-aware-editing and visual-qa guidance for briefs, hooks, pacing, motion,
caption layout and review. Add reference analysis, editorial review, brand
system and publish readiness where distinct procedures justify them. Fold audio
engineering, color grading and B-roll direction into focused guides as their
controls ship. Include positive and abstention examples and validate references.

## Reproducible validation

1. Hosted CI runs catalog and reducer tests, malformed and stale requests,
   permission denial, replay and browser checks at desktop, 390 and 320 px.
   Run the discovery regression locally with
   `PYTHONPATH=src python -m unittest discover -s tests -p test_local_mcp.py`.
2. Native media, model, font, rendering and release changes use the private
   local-runner-infra central request against the reviewed same-repo SHA.
   Record SHA, run ID and results. Re-run after code changes. Use synthetic
   fixtures, offline cached models, FFmpeg/libass and Playwright. Keep public
   PRs hosted. Documentation and pure catalog tests need no native media.
3. Separately run the authorized Studio tunnel on private footage. Capture
   local project version, settings, source hashes, baseline, output revision,
   missing evidence, measured results, reviewer notes and accepted changes.
   Keep footage, scopes, transcripts and private reports out of Git and CI.
4. Start with Rattle for multi-take opinion. Follow with a security explainer,
   model benchmark chart, local AI screen demo, outdoor speech and studio
   portrait. Compare identical source sets and output settings. Track dropped
   words, visible collisions, correction count, review time and render latency.
   Report viewer retention only from actual platform analytics.

Release evidence must identify the tested Studio build, MCP client and
schema, hosted checks, applicable Mac run and separate human review status.
An automated pass alone cannot certify editorial quality.
