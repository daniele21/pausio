# Social post-production roadmap

Planning review 2026-12-24 against main `5591a62`, including merged Wave 1,
optional process-lifetime Director access (#114), and the Editorial Tech increment.
Earlier exact-head evidence remains below. The next layout/fit slice is proposed here.
This is the canonical cross-format delivery backlog, not a feature announcement.
Consult [UI/MCP parity](UI_MCP_PARITY.md), [tool catalog](TOOL_CATALOG.md),
[Director](AI_DIRECTOR.md) and [components](SOCIAL_COMPOSITION_COMPONENTS.md)
for implemented behavior. Keep the existing Studio project, typed reducer and
FFmpeg/libass renderer authoritative. Creative reasoning lives in the connected client.

## Product outcome and priorities

A creator selects takes, grants AI Director once for the chosen variant and
modalities, gives a brief, reviews an editable preview, then approves and exports
in Studio. Manual editing stays available throughout. Rank work by cross-format
reach, cost of visible or audible defects and ability to validate via MCP.
A private pilot can expose failures. Require a second format before making a
pilot-specific choice a shared default. The first release is a polished,
intelligible, credible social video, not a maximal catalogue of effects.

| Format | Reference candidates | First acceptance example |
| --- | --- | --- |
| Opinion | Y Combinator, Simon Sinek | Natural question, answer and conclusion across takes |
| Explainer | IBM Technology, Cleo Abram | One worked example with readable source |
| Tech news | Fireship, Matt Wolfe | Dated evidence and legible screenshot |
| Data story | Vox, Johnny Harris | Chart with units, baseline and attribution |
| Tutorial | Ali Abdaal, Kevin Stratvert | Screen detail legible with face inset |
| Personal story | On-location creator monologues | Continuous voice across changing backgrounds |

## Delivery status and evidence

Status vocabulary: **main** = merged implementation; **PR** = proposed, not
released; **partial** = existing foundation with specified gaps; **planned** =
no implementation promised. Separately record server contract, connected-client
execution, synthetic render/CI and human quality review. A green Mac run is
not proof that a private production is ready to publish.

| Increment | Status and implemented scope | Remaining |
| --- | --- | --- |
| [#95](https://github.com/daniele21/pausio/pull/95)–[#97](https://github.com/daniele21/pausio/pull/97) | Main: v11 multi-take timeline, composition, one reversible Director grant and simplified primary Studio UX | Continue real-client and manual export tests; no approval per edit in Director mode |
| [#98](https://github.com/daniele21/pausio/pull/98)–[#101](https://github.com/daniele21/pausio/pull/101) | Main: configurable WebRTC/Silero analysis, seven-profile source comparison, real word clocks, protected pause cuts and disagreement review | Speech listen checks, measured quality on multiple formats; do not replace the VAD stack |
| [#102](https://github.com/daniele21/pausio/pull/102)–[#105](https://github.com/daniele21/pausio/pull/105) | Main: roadmap, reference metadata catalogue, D1 discovery, D2 dry run and D3 readiness UI, D4 comparison backend | Reference observations and real-client/phone QA; D4 UI and visual QC shipped in #111; no claim that every client schema always matches |
| [#106](https://github.com/daniele21/pausio/pull/106) | Main: bounded per-digest measured audio history, retained independently of the replaced preview | Historical pixels/audio are not retained by the numeric ledger; comparison needs exact report, otherwise unknown |
| [#107](https://github.com/daniele21/pausio/pull/107) | Main: cut-local caption timing coverage and repeated-join multiplicity | Coverage is not phoneme safety or ASR-independent proof; incomplete coverage is partial, not a mandatory structural rejection |
| [#108](https://github.com/daniele21/pausio/pull/108) / [#64](https://github.com/daniele21/pausio/issues/64) | Main: opt-in timing-preserving correction, one key-term emphasis style, static/kinetic ASS, Studio controls, D1 descriptor (41 edit types) | Phone QA, full preview/export equivalence on real footage, legacy v10 emphasis UI gap; grouping/layout/brand foundations shipped in #111 |
| [#109](https://github.com/daniele21/pausio/pull/109) / [#65](https://github.com/daniele21/pausio/issues/65) | Main: 0.5–8 s cached range preview, same compiler, shared Studio/MCP, current range observations; 46 tools unchanged | Processed-audio plan cache, VFR/29.97/denoise/video B-roll parity, job recovery/cancel; shortcuts and dynamic loudnorm caveat shipped in #111 |
| SP-01 (wave 1) | Main (#111): per-edge speech integrity in D2/D3/D4 (`clipped`/`tight`/`ok`/`unknown`, 60 ms padding, evidence lanes caption/ASR/quiet interval), duplicate source spans, repeated joins, per-take word-timing coverage under text grant | Listening of tight/unknown edges, padding calibration on real footage, audio A/B (denoise/EQ/de-ess) not implemented |
| SP-02 (wave 1) | Main (#111): `caption.split`/`caption.merge` (verified clocks only), deterministic grouping proposal in readiness, readability codes (lines, word width, dwell, speed; `caption_limits` per read), Studio split/merge + auto grouping | Width is estimated (libass-calibrated in layout); phone QA, preview/export frame equivalence, v10 legacy gap documented |
| SP-03 (wave 1) | Main (#111 and 5591a62): versioned style profiles `clean_tech`/`editorial_explainer`/`dynamic_social` (plus `editorial_tech` v1 using `#111827`/`#F8FAFC`/`#67E8F9`/`#94A3B8` and `Avenir Next` 600) via `style.profile.apply` (resolved tokens persisted, overrides bounded, contrast checks), D2 `style_changes`, Studio "Stile" | Subjective review of the profiles on two real videos, `Inter`/`Geist` font decision, font-weight rendering on the creator's Mac, readiness not yet profile-aware |
| SP-04 (wave 1) | Main (#111 and 5591a62): template audit (cards off the face, SP-03 backdrop bug fixed via opt-in `graphics_mapping:2`), three modular `overlay` templates (`comparison_card`, `process_flow`, `takeaway_card`), read-only scene recipes (4 layouts × hook/keyword/lower_third/takeaway/concept_comparison/process/evidence/stat/comparison) expanding to existing commands, libass-calibrated text fit, safe area/caption clearance, Studio "Ricette scena" | Face clearance unknown (no face data), single-line recipe cards, classic templates not restyled, real-footage review |
| SP-05 (wave 1) | Main (#111): measured black/freeze/silence sidecar on the current full preview, layout preflight (overlap/occlusion/safe area), contact sheet via `get_montage_frame`, go-to-issue/caption/effect range shortcuts, loudnorm approximation flag; measured 5 s range 2.9 s cold / 0.06 s cached vs 6.1 s full (synthetic 60 s, this Mac) | Thresholds and safe-area profile untuned on real footage/apps, phone pixel review, A/V sync listening |
| SP-06 (wave 1) | Main (#111): Studio "Confronta bozze" (history selections, deltas, evidence status, "Torna a questa bozza" via undo/redo batch), private experiment log + `pausio_record_montage_experiment` (47 tools), Director loop guard rails; durable refs ADR (not implemented) | Real ChatGPT/Claude loop, server-enforced experiment caps, durable A/B refs |
| [#112](https://github.com/daniele21/pausio/pull/112) | Main: experiment log filtered to current take/composition grant; text evidence redacted without text consent; legacy entries without asset footprint hidden from agents, retained for local Studio | Durable A/B previews and explicit retention contract remain open; no grant widening |

Native gate evidence (PR-head status recorded in PR discussion; central run
jobs for #107–#109 checked as completed/success on 2026-12-24). These are
independent heads, not a test of their eventual combined merge.

| PR | Tested head | Central Mac run | Status / reported local tests |
| --- | --- | --- | --- |
| #106 | `4f732ab` | [51555604463](https://github.com/daniele21/local-runner-infra/actions/runs/51555604463) | Success recorded; 356 unit, 40 browser |
| #107 | `d673da01df0321144c9c031619fde109e9c40a8a` | [51571917467](https://github.com/daniele21/local-runner-infra/actions/runs/51571917467) | Success; 358 OK, 1 skipped reported |
| #108 | `b44c646561fdf0c9a5596af976b6ba30ba979b65` | [51582651907](https://github.com/daniele21/local-runner-infra/actions/runs/51582651907) | Success; 380 OK, 1 skipped, 41/41 Chrome reported |
| #109 | `0b17bf56719a9716246d66036d6987737e782c11` | [51582718733](https://github.com/daniele21/local-runner-infra/actions/runs/51582718733) | Success; 366 OK, 1 skipped, 41/41 Chrome, 38/38 isolated E2E reported |

#108 and #109 were merged after re-aligning #109 on #108 (native success on
`062084c`, run 51589513388). Wave 1 (SP-01–SP-06) was developed in parallel and
integrated on one branch; its combined evidence (unit, Chrome browser, isolated
Studio+MCP E2E, exact-head native run) is recorded in its PR. Re-query PRs before implementation:
do not restart work already in flight or close #64/#65 on partial acceptance.

Wave 1 exact integrated-head native gates: [#111 head 2c39e89](https://github.com/daniele21/local-runner-infra/actions/runs/51605510789) success (hosted Python 3.11/3.12/3.13 and Playwright pass; integrated branch reported 488 unit, 47 browser, 58 Studio/MCP E2E); [#112 head 6240852](https://github.com/daniele21/local-runner-infra/actions/runs/51608820607) success (490 unit, 1 skipped and compare UI Playwright reported; hosted checks pass). These are tested PR heads, not a fresh run of the squash merge. Connected MCP discovery on main reported 47 tools, 44 typed commands; actual full and range preview, style profile, emphasis/grouping, compare and experiment-log calls exercised on an authorized private pilot. Do not equate this with a finished publishing pilot or Claude compatibility.

## Phase 0 · Reference Lab and baseline (P0, parallel with stabilization)

Working files live in [reference-lab/](reference-lab/README.md): the
[catalog](reference-lab/catalog.csv), the
[observation log template](reference-lab/observation-log-template.md), the
[preset hypotheses](reference-lab/preset-hypotheses.md) and the
[research queue check](reference-lab/research-queue.md).

- [x] Inventory server declarations and compare the connected client surface.
- [x] Catalogue 29 public reference videos across six formats (at least four
  each, five ordinary-performer controls). Metadata checked via oEmbed/public
  pages, not video playback. Record canonical URL, creator, language, date,
  format, duration, access, reason and public views at observation time.
- [ ] **RL-01:** Do the actual reference observation. Start with two accessible
  examples per format, including controls, then extend to the catalogue.
  Log timecodes of first promise, first answer, evidence, closing; shot duration,
  cut/movement frequency, graphic type/dwell, caption words/lines/contrast,
  safe margins, voice continuity and sound cues only where legitimately
  observable. Label metadata (M), sampled visual evidence, continuous viewing
  and listening separately; inaccessible data stays unknown. Use lawful public
  viewing for analysis, authorized or compatible-licensed media for local
  processing, never download protected music or redistribute reference footage.
  Do not equate public views with retention or causal success.
- [ ] **RL-02:** Translate recurring observed patterns into original, adjustable
  style profiles and modular layout recipes. Record observation + counterexample,
  hypothesis, setting, rationale and A/B result on two source formats, varying
  one variable. Existing five hypotheses are unvalidated. No imitation of
  distinctive creator branding, no forced jump-cut or zoom schedule.
- [ ] **RL-03:** Maintain reusable evidence cards (reference URL/time, visual
  pattern, applicability, constraints, rights and acceptance check), and
  extend the Director's local skills with reviewed examples, not copies of
  upstream skill text. Record unavailable evidence explicitly.

Research queue, subject to licence, offline, Apple Silicon, latency and footprint review
(desk check of licence, offline use, platform and footprint in
[research-queue.md](reference-lab/research-queue.md). Latency is unmeasured):

| Source | Question to resolve before adoption |
| --- | --- |
| [Remotion skills](https://github.com/remotion-dev/skills), [caption grouping](https://www.remotion.dev/docs/captions/create-tiktok-style-captions), [libass](https://github.com/libass/libass) | Can timed word groups and selective emphasis survive render and replay? |
| [FFmpeg](https://ffmpeg.org/ffmpeg-filters.html), [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet) | Does processing improve intelligibility without pumping or clipped peaks? |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe), [Auto-Editor](https://github.com/WyattBlue/auto-editor), [WhisperX](https://github.com/m-bain/whisperX) | Which crop or timing failures remain after native analysis? |
| [Motion Canvas](https://github.com/motion-canvas/motion-canvas), [Manim](https://github.com/ManimCommunity/manim), [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO) | Which animation and timeline concepts fit existing typed commands? |

### Additional public code and design references (candidate research)

Use these as design references; no dependency, vendoring or licence approval
is implied. Inspect the precise version, licence(s), assets, offline behavior,
Apple Silicon support and benchmarks before adopting anything. A public repo
does not grant rights to sample videos, fonts, images or music.

| Reference | Useful idea, adoption decision and target |
| --- | --- |
| [WeftCut MCP](https://github.com/WeftCut/WeftCut/blob/main/docs/mcp.md), [motifs](https://github.com/WeftCut/WeftCut/blob/main/docs/motifs.md), [captions](https://github.com/WeftCut/WeftCut/blob/main/docs/captions.md) | Style/taste guidance, reusable time-based motifs, editable annotations and word groups. Adapt the concepts in SP-02/SP-03/SP-04; not its HTML/JS renderer or runtime. |
| [MakeMyClip gallery](https://github.com/MakeMyClip/editor/blob/main/docs/gallery.md), [editor skill](https://github.com/MakeMyClip/editor/blob/main/skills/editor/SKILL.md), [agent reference](https://github.com/MakeMyClip/editor/blob/main/llms.txt) | Learn composition recipes, punch/push/pull, lower thirds, contact sheets, J/L separation. Reference existing public visual examples; use original typed equivalents (SP-03/04/05, EX-02). |
| [FableCut analyzer](https://github.com/jcpsimmons/fablecut/blob/main/analyze.js), [PySceneDetect detectors](https://www.scenedetect.com/docs/latest/api/detectors.html) | Candidate read-only shot/pacing metrics on authorized sources (EX-01). No harvesting/copying of footage, edit or soundtrack. |
| [Cutline](https://github.com/Aepzie/cutline), [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO) | Compare transaction/timebase and interchange ideas; investigate licence of Cutline before any reuse. Not a second source of truth. |
| [Vega-Lite](https://vega.github.io/vega-lite/), [vl-convert](https://github.com/vega/vl-convert) | Optional offline, bounded static chart assets from verified structured data (EX-03). Reject external data URLs and executable expressions; evaluate package footprint and attribution. No second motion renderer. |
| [Inter](https://github.com/rsms/inter), [Lucide](https://github.com/lucide-icons/lucide) | Candidate modern legible font/icons: check and ship required notices for pinned versions only after approval, verify font fallback and contrast locally (SP-03/04). |
| [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html), [Netflix VMAF](https://github.com/Netflix/vmaf) | Use existing blackdetect/freezedetect/signalstats for measured technical QC (SP-05). VMAF is optional only for reference-aligned codec experiments, never an editorial score. |

## MCP inventory and Director contracts

At reviewed main (#112) the server declares 47 tools and 44 v11 edit types.
The connected MCP client has exercised discovery and draft editing, including
#108 emphasis, #109 range preview and #111 profiles, grouping, comparison and
experiment logging. Recheck after upgrades; a matching count does not prove
every argument schema or another client is usable.
Track three independent results: server declaration, client schema visibility,
and end-to-end execution. Compare against `src/pausio/mcp_tool_catalog.py`
and `src/pausio/montage_access.py`. Do not hard-code the numbers into agents.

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

### D1–D4 status and remaining work

- **D1, discover (main):** `pausio_get_capabilities` protocol version,
  tools_fingerprint, scoped feature flags, paged typed command descriptors
  (8/page), including units, clocks, bounds, permissions and examples.
  Shared Studio advanced command editor. Flat pause tool with exclusive
  clip/assets branches. Remaining: real client fingerprint and argument smoke
  for each release, specialized panels and descriptor parity when schema evolves;
  if a client cannot express an argument branch, fix schema/adapter first.
- **D2, validate (main):** `pausio_validate_montage_edits` and Studio advanced
  dry run/staged review use the shared candidate builder, never persist or
  consume undo history. Includes indexed errors, changed ranges, duration,
  caption-clock intersections, presence/size checks and cue overlap/
  scene co-occurrence (not actual layout). #107 detects partial per-cut timing.
  Remaining: join safety also from authorized cached ASR words when captions
  absent/corrected; coverage and evidence reason; layout geometry; explicit
  unknowns. Keep source ASR evidence distinct from corrected display text.
- **D3, readiness (main):** `pausio_get_montage_readiness` and collapsed
  Studio review use revision-bound issues with timeline navigation, text-free
  response, actual LUFS/dBTP when an exact preview/review exists. Never claim
  publication readiness automatically. Missing: black/freeze, visible geometry,
  platform safe areas, source/output timing/sync evidence, actual listening and
  full-view review. Range previews do not supply full-render measurements.
- **D4, compare (main backend only):** `pausio_compare_montage_drafts`
  and Studio backend compare same-variant history positions
  `{history_index,digest}`; `get_montage.draft_history` lists up to 40.
  #106 retains newest 64 measured audio reports per kind, #107 counts duplicate
  joins correctly. Exact digest only; up to 6 matched source instants, not
  historical pixels. Remaining: Studio comparison UI (SP-06), pending proposal
  comparison, preserving A/B references across a discarded redo tail,
  bounded visual evidence for two authorized renders. Cross-variant comparison
  deliberately deferred until an explicit scope design; no implicit grant widening.

## Phase 1 · P0: baseline good enough to publish

Deliver the following slices; status is intentionally granular even where an
older umbrella issue is still open. IDs are plan work packages, not new GitHub
issue numbers. Each write is a typed replayable event; prefer extending
existing capability/command/observation tools, not adding a tool per effect.
Every slice includes shared UI/MCP execution, synthetic regression, native gate
when applicable and actual review evidence. Work in dependency order; reference
observations and independent renderer/UI improvements may proceed concurrently.

### SP-00 · Integrated wave 1 and ongoing client verification (main)

- #108 and #109 are integrated, with #111 wave 1 and #112 scope fix. Do not
  reimplement them. Reconcile future ADR, tool catalog, 44 descriptors, schemas
  and UI matrix together. Keep backwards-compatible defaults.
- Run hosted regression, native exact-head Mac CI and real ChatGPT tunnel
  discovery; test page refresh/reconnect, pause benchmark and range arguments,
  corrected word timing and emphasis using validate/apply/get/read/undo.
  Verify grant expiry, forbidden scope and stale revisions, no automatic approval,
  and manual export only. Verify Claude separately if it is available.
- Acceptance: both feature branches reviewed and integrated; exact tested SHA,
  run links and connected client evidence recorded, no untested release claim.
  Do not close the parent issues until the remaining SP-01/SP-02/SP-05 tests pass.

### SP-01 · Speech integrity, natural pacing and audio (partial; after #107)

- Reuse seven VAD profiles and the existing ASR guard. Compare untouched source,
  WebRTC/Silero potential and guarded savings, uncertain boundaries and two
  neighboring takes. Protect complete real aligned words, whole partial
  phrases/manual cues and acoustic padding; offer conservative correction only
  if bounded listening supports it. Keep breaths where editorially useful.
- Extend D2/D3 with source-hash-bound ASR coverage (under text grant), per edge
  evidence/provenance, clipped first/last word, duplicate phrase/joins and
  unknown status if not observed. Semantic repetition/technical spelling checks
  belong to Director, never an unreviewed local model. Don't treat ASR silence
  or a low VAD score as certainty.
- Reuse clip gain, two-pass master, denoise and output reports. A/B one change
  (leveling, light noise reduction, EQ/compression/de-ess if needed), compare
  original speech and adjoining noise floor. Reuse typed `audio.*` controls,
  master and layer/mixer primitives; only add bounded optional processing if
  measurable audible benefit. Target trial −14 LUFS integrated, ≤ −1 dBTP
  ceiling; adjustable according to platform/brief, judge decoded output.
- Studio: pause trials, join focus/listen, audio/master panel/readiness.
  MCP: evidence, pause compare, source/preview audio, validate and apply,
  readiness/draft comparison; no new grant between draft steps.
- Acceptance: synthetic cut-crossing and partial/absent-caption clocks,
  repeated joins, rate/offset/gain/silence/no-audio/denoise tests; identical
  UI/MCP reports; no *known* unsafe cuts; uncertain cuts marked and listened
  or kept. Real A/B across Rattle plus another format; no truncated word,
  clipped peak, audible click, pumping or unintentional silence accepted.
  Save duration/audio measures and reviewer verdict, not fabricated listening.

### SP-02 · Readable word-aware captions (#64 / #108 partial)

- Finish integration of `caption.correct` optional `keep_word_timing:true`
  and `caption.emphasis.set` (0–4 keyword indexes, one key style). The PR
  preserves clock slots on same-count replacements and drops timing on
  insertion/split/merge; old correction behavior still drops timing. A
  preserved slot is not fresh acoustic alignment of the replacement text.
  Test arbitrary substitutions versus spelling fixes, mark uncertain speech
  coverage rather than certifying an invented word clock. Untimed cues must
  remain readable static text. Never animate guessed clocks.
- Add editable grouping by semantic phrase, punctuation and verified word
  boundaries with safe reflow after trims. Start with Minimal (sentence/
  short group) and Editorial (selective color); allow restrained word focus/
  kinetic pulse when verified. Caption correction must not require new ASR.
  Keep native script/glyphs, fonts/weights, background/outline, position,
  accent and max grouping length configurable and reusable (SP-03).
- Studio caption panel: quick group split/merge, corrections, per-word emphasis,
  clear timing status, style picker; hide technical controls by default.
  MCP: existing `caption.*` descriptors and typed validate/apply; extend
  descriptor/renderer for group edits and brand tokens only when implemented.
  Maintain equivalent v11 human/agent editing; decide whether to extend v10
  or explicitly keep legacy gap documented (no silent parity claim).
- Acceptance: short 1–2 line readable chunks, trial 60–72 px at 1080×1920
  with bounded overrides; reading speed/dwell/contrast and face/safe area
  checks; Italian/English technical terms, emoji/glyph fallback, cut/retime/
  correction/undo/reimport; frame-by-frame preview/export comparison on
  representative cue states, real phone/A56 QA; no word lost or focus pulse
  outside vetted timing. Review at actual phone size including platform chrome.

### SP-03 · Reusable brand/style profile (main foundation; RL-01/02 and quality open)

- Define a portable, versioned profile of palette, primary/secondary type,
  font weights, caption treatment, margins/safe-area profile, graphic anchors,
  spacing, corner radius, motion easing/duration, density and audio preferences.
  Keep preset and overrides separate; preview before applying; old histories
  unchanged. Use tokens or typed commands, not freeform HTML, SVG or ASS input.
- Start with three hypotheses: Clean Tech (speaker-led, minimal understated
  typography), Editorial Explainer (short evidence cards + key terms, selective
  framing), Dynamic Social (stronger hook and occasional controlled emphasis).
  Voice-only/static visual falls back gracefully. Do not select by platform
  alone or apply visual noise on every cut. Defaults require two formats.
- Studio: one style choice in Director/review flow with compact customization.
  MCP: discover profiles/version and allowed overrides in capabilities;
  request a bounded recipe/dry-run resulting in normal typed events. If a
  profile changes rendering, persist its version/values in canonical project.
- Acceptance: a shared profile yields consistent typography/colors/spacing on
  two independent videos, all manual overrides survive replay, undo/import
  and renderer parity; no arbitrary font path or unlicensed bundled asset.
  Font fallback, invalid values, 320/390 px Studio and real 9:16 checks.

### SP-04 · Editorial graphics and picture composition (partial; #63/#39)

- Reuse eight scene templates, `graphic.overlay.*`, `scene.template.*`,
  image PIP/silent B-roll, `video.transform.*` and existing motion suggestions.
  Audit actual visual output before adding primitives: remove always-on split
  and generic cards from defaults. Support original hook/headline, keyword
  callout, lower-third, source/evidence screenshot, one-stat/comparison,
  takeaway/end card. Optional media where there is evidence; show realistic
  original graphic design, never claim a reconstructed mock is a screenshot.
- Add bounded reusable layout/motion recipes: speaker only, speaker + corner
  evidence, short full-frame evidence then speaker, intentional split only
  when beneficial. Versioned tokenized text/image slots, consistent typography,
  explicit layer order and anchors, hold/entrance/exit, bounded pan/scale/
  opacity if needed, static fallback. Plan a short list of editorial beats,
  with explanation and local evidence, not a periodic effect schedule.
- First solve geometry: aspect ratio, crop, safe areas, face and caption
  clearance, text fit/wrap, dwell, missing media fallback, excessive motion.
  Face-aware recommendations remain optional static crop; skip uncertain
  tracking. Source cards identify date/source and verified values. Asset
  permissions/rights and bounded existing hash IDs apply; no arbitrary URLs.
- Studio: existing graphic/FX/scene/composition panels and one scene recipe
  picker in advanced settings, timeline selection, edit/delete, preview.
  MCP: `get_scene_templates`, typed overlay/scene/asset/transform descriptors,
  suggest/validate/apply; report actionable properties and bounds. Do not
  introduce a second compositor.
- Acceptance: fixture and real examples with entry/mid/exit rendered and
  reviewed; speaker, captions and evidence never unintentionally obscure one
  another; no unsupported glyph clipping, stale timing, audio interruption,
  garbled or fabricated chart/screenshot. Check crop on portrait/landscape and
  re-edit after cuts; same output for UI/MCP. Audit #63/#39 remaining items
  individually; importing assets or rendering a static zoom alone does not close
  the larger issues.

### SP-05 · Fast iteration and visual/audio QC (#65/#109 partial, D3 partial)

- Finish #109: `kind:"range"` 500–8000 ms, effective 100 ms quantized window
  on rendered preview clock, `render:"range"` observations, cache identity
  and stale invalidation. Explicit source/editor/render time mapping, no
  confusion near cuts. Measure cold/warm latency vs full render on identical
  inputs; do not declare speed gain before measuring. Add go-to-caption/
  effect/issue range shortcut (2/5/8 s), progress and clear stale/error state.
  Full timeline mastering plan reused; cache it only by exact processing
  fingerprint. Dynamic loudnorm range approximation must be visible.
  Range is not proof of full-draft loudness, never writes the ledger.
- Implement bounded contact sheet/keyframe review from current rendered digest
  (join before/after, hook, evidence, longest caption, ending and flagged
  regions); use current frame/audio permissions and budgets, existing
  observations where possible. If batch observation added, cap frames and
  dimensions, include clock/source provenance, no full media transfer.
- Add actual local measured FFmpeg black/freeze interval and signal diagnostics
  to D3, with configured thresholds and intentional black/dip exceptions;
  distinguish an engineering error from editorial warning. Layout collision
  preflight computes bounding geometry/overlaps with caption, graphic, face
  and platform-safe rectangles, or declares unknown. Reuse layout data,
  do not infer occlusion from simultaneous timing alone. Review physical
  pixels for font, contrast, safe area and color; check A/V sync and transitions.
- Studio: range + visually focused QA in existing review, issue seeks.
  MCP: existing preview/job/observations/readiness; extend results with issue
  codes, numeric evidence, source/output times, severity and safe fix hints.
  No automatic final approval when the checker is green.
- Acceptance: full-vs-range decoded video/audio tests across cuts, VFR/29.97,
  animation, image/video B-roll, denoise, mix/mastering incl. fallback, clocks
  and cache invalidation; stale observations/permissions fail closed. Detect
  synthetic unintended black/freeze/layout violations, intentional dip not
  falsely classified, missing metrics unknown. Measure exact full render,
  integrate technical checks with human phone-size visual/listening review.

### SP-06 · Experimental Director loop and comparison UI (D4 partial)

- Use a single authorized variant: observe source, make creative brief/storyboard
  with time and evidence, capture baseline digest, dry-run, apply small batch,
  render range, inspect and compare, accept or undo/replan; repeat with one
  editorial variable at a time. Full preview only for cross-timeline QA/final
  review. Enforce current limits, cap experiment count and render budget,
  stop if repeated failures/uncertain word loss or no improvement. No second
  manual consent for authorized draft writes; no approval/export tool.
- Add collapsed D4 comparison UI with two history selections, duration,
  repeated joins, word coverage, caption and QC deltas, exact measured
  loudness/evidence status. Matched instants seek the available current
  preview/source; historical measurements are not historical images.
  For durable A/B within the variant, design capped immutable refs or private
  preview cache; preserve undo behavior, eviction explicit. Initially support
  baseline/candidate history, then assess pending proposal/durable snapshot
  equivalence without widening grant to other variants.
- MCP: existing `get_montage.draft_history`, dry run, apply, undo, compare,
  range/full review; expose any later bounded snapshots via shared catalog
  only after ADR/consent. Save local experiment results (digest, settings,
  tested variable, measures, qualitative judgment, evidence unavailable and
  selected draft); keep private text/assets out of repo and CI. Make human
  comparison equivalent, with a simple continue/revert choice.
- Acceptance: reproducible baseline → candidate → measure → compare →
  undo/new edit, identical reported deltas in real Studio/MCP; preserve
  previous measurements and mark evicted/pixel-unavailable evidence unknown.
  Test stale history, redo truncation, duplicate joins, unconsented source,
  interrupted job/retry and no hidden scope expansion. Compare two options
  for each pilot where meaningful; no auto-selection based only on duration.

### SP-07 · Controlled publishing pilot (P0 release gate)

- Prepare two end-to-end samples with suitable rights: Rattle (multi-take
  opinion) plus a different format (tech explainer or data/screen demo).
  Start with unedited/reference baseline, choose a brief, storyboard, validate
  speech, captions, visual recipes, source evidence, audio, iterative review.
  Preserve local editable project and originals. Compare unchanged and
  candidate using the same inputs/settings. Technical QA, complete local
  playback/listening and explicit creator acceptance before export.
- Capture tool schema/fingerprint, installation/FFmpeg/model/font versions,
  Mac CI runs, latency, hidden regressions and time/manual corrections.
  Validate no missing/truncated words, coherent first promise and answer,
  legible mobile captions, intelligible voice, consistent visual style, source
  factual check, ending, actual render and export properties. Record unknowns;
  creator can reject, revise or leave unpublished. Do not report audience
  success without actual platform analytics.

## Wave 2 · P0 visual quality, then P1 composition breadth

Wave 1 made the edit loop operational, not automatically good-looking. Main
`5591a62` added Editorial Tech plus comparison/process/takeaway overlays; its
hosted CI and Playwright runs failed on the ASS color token assertion and
three stale eight-template browser assertions (corrected in this proposed
slice). The connected tunnel now advertises 47 tools, four profiles and
11 templates; private media access has not been reauthorized since restart.
The proposed layout/fit slice adds bounded optional placement/scale to the
three modular overlays, shared per-field fit with recipe D2 and D3 error
diagnostics, removes redundant takeaway subtitles, and tests replay and
synthetic rendered placement. This is explicit placement, not automatic
face tracking. Installed-font and two-format real-footage/phone QA, platform
profiles, evidence graphics, variable process nodes and motion remain open.
Do not declare readiness before hosted checks and exact native Mac CI pass.

 Actual
render sampling on a private pilot found two generic failure classes to
reproduce with synthetic fixtures: a scene's internal text overlaps captions
while bounding-box readiness reports no overlap, and a higher caption band can
cover the chin/mouth on tight portraits even when safe-area checks pass. A
full-screen card or oversized floating card can be redundant or obscure the
speaker. Keep the current pipeline and solve these before increasing effects.
Do not publish private pilot frames, text, timing, identities or measurements.

| Slice | Priority / dependency | Shared Studio and MCP path | Acceptance / release gate |
| --- | --- | --- | --- |
| VQ-01 · Caption Design V2 | P0; SP-02/03 | Existing style.profile.apply, caption.configure, caption.split/merge, caption.emphasis.set; Director tests typography and semantic highlight, Studio style picker and advanced controls. Add only missing typed fields if an actual trial requires them. | Compare 60–72 px and 600–700 weight, one/two semantic lines at a stable anchor; static selective emphasis, verified word-focus only where useful. Preserve all spoken text and clocks; no guessed timing, two-line overflow judged on real font pixels, no flicker or low contrast. Test Italian/English terms, fallback fonts, actual phone size. |
| VQ-02 · Platform safe areas + smart placement | P0; VQ-01; SP-04/05 | Shared versioned safe-area presets selected in existing review/style panel; expose via capability discovery and readiness (read-only evaluation override first, persistent changes only by typed event). Director reads actual bounds/unknowns and validates bounded move or reframe; no automatic identity/tracking. | Compare profile-specific top/bottom/side/interaction bands, full multiline box not baseline only; portrait head-and-chin and wide talking-head synthetic fixtures, no eyes/mouth occlusion. If platform band and face conflict, recommend reframing, short cue or per-platform draft; do not silently obscure either. Phone review for each target, unknown evidence remains unknown. |
| VQ-03 · Pixel/geometry cross-check | P0; VQ-02; SP-05 | Extend same ASS/FFmpeg compiler's scene sub-element geometry and revision/digest-bound readiness; surface current-render issue ranges and existing range/contact-sheet tools, shared Studio/MCP. Compare measured pixel/visible glyph extent to asserted geometry; no OCR/cloud inference implied. | Failing synthetic regression: caption over internal scene footer while outer checks pass; face/scene/layout conflict when available; distinguish actual measured pixels, conservative estimates and missing evidence. Regression across entry/mid/exit, range/full, font fallbacks, intentional fullscreen, safe crop, and stale render. D3 cannot claim a green visual pass from geometry alone. |
| GS-01 · Graphic Design System primitives | P0 thin slice; VQ-02/03, SP-04 | Original versioned bounded composition (start with 2–3-node process and before/after comparison); typed text/icon/shape slots, token spacing, explicit rects and layer order, capped fade/reveal/hold/exit. Extend shared scene registry/recipe validation, canonical v11 reducer, ASS/FFmpeg compiler, Studio simple recipe controls and MCP descriptors together. Do not accept arbitrary HTML/SVG/ASS or raw filter expressions. | Each primitive communicates a concept not just a repeated caption; genuine render at entry/mid/exit, no clipping/overlap, readable 9:16 typography, speaker/audio preserved, deterministic preview/export/replay/undo. Synthetic process and comparison fixtures plus two private formats. Cap layers, dimensions, animation count and duration. |
| GS-02 · Evidence, data and B-roll | P1; GS-01 and SP-04 | Extend existing source/evidence/stat/comparison recipes with explicit verified value/unit/source/date; use only consented local assets and declared provenance. Screenshot vs illustrative graphic clearly distinguished, short cutaway or inset where useful. | Two original examples with legitimate evidence and fallback without asset; no fake screenshot, invented fact/metric, or implicit external access. Complete parity plus range/export. |
| GS-03 · Motion and brand variation | P1; GS-01 and RL-01/02 | Reuse style tokens and existing motion commands, add bounded entrance/reveal only after baseline passes. Director chooses by editorial beat; no mandatory effect interval. | A/B against static/no-graphic baseline, reject distracting/repetitive effects. Test two formats and real phone with consistent identity. |
| RL-01/02 + SP-07 · Reference and publication gate | P0 parallel; depends on VQ/GS slices | Actual lawful reference observation and original design hypotheses, then two private pilot drafts with measured output, sampled frames, audio listening and explicit final Studio review. | Views are metadata not retention; keep playback/listening separate. Require second format, human acceptance and no known critical cut, unreadable caption or visual conflict. No auto-export. |

Platform guidance is a starting point, not universal pixel truth. The [Meta
Reels video ad guide](https://www.facebook.com/business/ads-guide/update/video/instagram-reels/outcome-engagement)
recommends keeping important elements out of the top 14%, bottom 35% and side
6% for that ad placement; this is not a guarantee for organic Reels.
[TikTok's in-feed specifications](https://ads.tiktok.com/resources/help/article/tiktok-auction-in-feed-ads?lang=en)
provide format-dependent safe-zone downloads and warn that device previews vary.
[YouTube Shorts visual guides](https://support.google.com/youtube/answer/16215842?hl=en)
show potential interface overlays. Date/version each measured target and treat
LinkedIn and other surfaces separately; do not invent official margins. Test
device chrome, captions enabled/disabled, UI states and aspect ratios. No single
vertical position is optimal when the portrait and UI conflict.

For every slice keep the one initial Director grant and bounded, reversible
experiments. Reuse 47 tools where possible, add no standalone tool just for a new
template. Version/validate new payloads, update the UI/MCP matrix, catalog,
schemas, skills and tests. Run hosted and owner-reviewed exact-head native Mac
gates for implementation changes; no private footage in CI or Git. Do not
change existing defaults until a second format passes.

## Phase 2 · P1: creative breadth and faster production

Only after a baseline slice is reliable; continue with independent, small
vertical increments. Same acceptance, parity and native requirements as P0.

| ID / focus | Scope | Acceptance and MCP integration |
| --- | --- | --- |
| EX-01 · Reference analysis | Offline opt-in shot sampling, shot lengths/scene changes via existing FFmpeg or evaluate PySceneDetect; local style metrics and annotated reference cards, no music harvesting | RL methodology, human-labelled control, precision/latency/footprint on lawful fixtures; read-only evidence through bounded scope; UI same report |
| EX-02 · Natural motion / joins / B-roll | Smooth bounded keyframes, J/L audio continuity with validated handles, selective transitions, source-time screenshots/highlights, full/split/PIP clips, optional limited tracking | Explicit separate A/V time mapping, no phoneme lost or lip-sync surprise; compare hard cut and chosen alternative; shared typed transforms, layer and audio commands; resolve remaining #39/#63 |
| EX-03 · Data and technical storytelling | Original comparison, charts, counters, diagrams, code/screen zoom and callouts; units/source/date/axes, safe structured inputs, locally imported assets | Inspect readability on phone, source accuracy, same renderer; optional static chart renderer only after offline/licence review, no remote URL or executable code input; get templates and typed placements |
| EX-04 · Sound design | Improve voice isolation if SP-01 exposes need; owned/authorized audio library, balance/sidechain duck, fades and optional sparse SFX; voice-only remains first-class | Compare voice-only and mix via measured full-render reports and listening, no masking speech, clicks, clipping or rights ambiguity; use same audio.* and asset consent. Evaluate DeepFilterNet only if benefit outweighs dependency/latency |
| EX-05 · Delivery and recurring formats | Platform profiles (safe areas/export dimensions/color/fps/audio, caption file if supported), cover frame/title, portable style assets and reusable project recipes | Verify local final properties and common platform UI-safe margins on current docs/devices; user controls final export and posting; no embedding protected music/assets |
| EX-06 · Durable jobs and review | Persistent bounded job queue, cancel/retry/progress, deterministic cache/recovery and eviction, render plan reuse | Restart/backpressure tests, no partial artifact served, budgets and revision checks identical in UI/MCP; resource benchmark on Mac |
| EX-07 · Coordinated suggestions [#66](https://github.com/daniele21/pausio/issues/66) | Evidence-based recipe planning, per-candidate rationale, density/conflict checking, reuse user decisions | External AI decides semantics and uses discovered typed operations; deterministic suggestions only for available evidence. A/B on two formats, no auto approval; no embedded LLM |
| EX-08 · Legacy and interchange | Review v10/v11 feature matrix and #32 umbrella, explicit legacy gaps; assess optional OTIO/export adapters only if useful | Preserve existing projects and single canonical timeline; document unsupported effects/loss, no mandatory second renderer. |

## Phase 3 · P2: selective research, not blockers

Dynamic tracking beyond stable crop, phonetic realignment beyond current ASR,
complex multilayer animation, locally generated inserts, advanced sound/visual
effects and optional codec benchmarking only in response to repeated evidence
of user need. Assess privacy, model/data rights, compatible licensing,
offline/cached dependencies, memory, latency and maintainability first.
Do not connect a public Studio server or public runners; the independent
[#38 security gate](https://github.com/daniele21/pausio/issues/38) remains for
Internet-facing MCP or any future private-media CI/ASR workflow.
Never expand authorization just to increase automation.

## Agent skills and execution guidance

Extend existing repo guidance alongside each shipped feature, not wholesale
imported third-party skills. Use `AGENTS.md` routing and
`scripts/validate_skills.py`; keep tool examples aligned with current
descriptors, not speculative payloads.

| Guide responsibility | Needed procedural update and examples |
| --- | --- |
| AI Director and UI/MCP parity | Observe > storyboard > validate > bounded edits > range review > compare > report > human final. Include partial evidence, retries/revision, one initial grant and undo examples. |
| Speech-aware editing / subtitles | VAD comparison, ASR vs display slots, safe cuts and uncertainty, semantic grouping, correction, word emphasis/untimed fallback. |
| Social retention / reference analysis | Concrete hook, answer, evidence, close; distinguish metadata/observation/outcome; RL-01/02 recipe and abstention example. |
| Social motion design / brand system | Token profiles, evidence layouts, safe area, moderate motion and visual density; show original recipes and poor counterexamples. |
| Visual QA and publish readiness | Contact sheet and exact range/full-clock review, geometry, black/freeze, phone checks, issue triage, quality status vs final human approval. |
| Audio engineering and B-roll direction | Voice-first experiments, actual meters/listening, asset licensing/provenance, composed source/output clocks, intentional cutaway and sync. |

## Delivery sequence and definition of done

1. **Now**: wave 1 is merged. Test VQ-01 using current commands, continue RL-01
   and SP-01 listening design. Issue #64 is closed; #65 and quality gates remain.
2. **Next**: VQ-02 and VQ-03, then GS-01 as the first modular graphics slice;
   GS-02/03 follow on evidence. Do not rebuild existing styles, range preview,
   grouping or comparison UI. Run UI/MCP parity continuously; retain the
   existing measured draft ledger and scoped experiment log.
3. **First publishable baseline**: SP-01–SP-06 demonstrated, SP-07 completed
   with two private formats; creator reviews and explicitly approves. Ship
   only completed features, keep remaining experimental controls labeled.
4. **Next releases**: EX-01–EX-08 prioritized by pilot defects and measured
   usefulness; do not block P0 on P2 or mass tool proliferation.

For each slice record package/issue/PR, baseline commit, acceptance tests,
actual UI/MCP path/scopes/commands, schema/reducer/renderer changes,
native/hosted results and any human review unknowns. Open issues #64/#65/#63/
#39/#66/#32/#38 are umbrella trackers; update their remaining scope when the
corresponding slice passes, not based on feature names or a successful CI alone.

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
