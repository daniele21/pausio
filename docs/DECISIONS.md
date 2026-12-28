# Engineering decisions / ADRs

## ADR 001 — One repo, modular adapters

**Decision:** build an original, small Python codebase that orchestrates FFmpeg and optional later engines. Do not merge or copy multiple upstream repositories. This reduces GPL/AGPL contamination risk, upgrade costs and coupling.

## ADR 002 — Plans before destructive automation

**Decision:** machine proposes segments (what to keep); user inspects/edits JSON and separately invokes render. The source remains immutable. Next UI can visualize the same schema.

## ADR 003 — Silence is not speech

**Decision:** initial signal-level silence detection offers conservative suggestions only. Never claim to cut mistakes, filler words or repeated sentences without ASR/VAD and human review.

## ADR 004 — FFmpeg as external binary

**Decision:** invoke FFmpeg and FFprobe through subprocess with argument arrays (never shell=True). Do not bundle a binary in v0.1. End users install their own build. Distribution packaging and FFmpeg compile flags/licenses need separate analysis before any release.

## ADR 005 — Keep dependencies thin

**Decision:** Python standard library for runtime; FFmpeg executables are optional until a media command is invoked. Limit dependency management complexities and allow fast tests.

## ADR 006 — Vendor-neutral project format

**Decision:** versioned JSON in integer milliseconds, source references relative to plan directory or absolute. Future CapCut export will be a translator layer, not the primary storage format.

## ADR 007 — Pausio-owned standalone transcription (supersedes ClosedRoom API adapter)

**Decision:** Pausio directly implements an **independent** optional MLX Whisper ASR adapter in `src/pausio/local_asr.py`, using ClosedRoom `dev` as a design/reference, not an operational dependency. Users never need to open ClosedRoom, launch its HTTP service, or install it alongside Pausio. The local pipeline uses FFmpeg to extract temporary 16 kHz mono WAV, MLX Whisper to transcribe, and strict source-time timestamp normalization to produce a separate reviewable transcript.

**Security/runtime:** No model download by default. Resolve installed/cached local weight snapshots and pass only a local model path into MLX; allow a Hugging Face model download only after explicit consent in Studio or `--allow-model-download` on CLI. Audio is never uploaded. The core install stays dependency-light; use `pip install -e '.[asr]'` for optional Apple Silicon MLX packages.

**Limitations:** This first migration implements local Whisper, not full feature parity with ClosedRoom (Nemotron, diarization, VAD optimizations and persistent ASR jobs are out of scope). Model quality, A56 timing and Python 3.15 need validation on actual hardware. See [local ASR](LOCAL_ASR.md).

## ADR 008 — Typed edit commands are Pausio's canonical project format

**Decision:** all output-affecting Studio changes are represented as validated, deterministic, ordered operations in `src/pausio/project_commands.py`. The UI sends specific commands; Python replays them to derive the FFmpeg `EditPlan`. The portable `.pausio.json` document contains schema version, SHA-256 media binding and the command history without raw media or absolute paths. Import validates atomically and rejects unknown operations, versions and source mismatches.

**Consequences:** stable segment IDs; `timeline.replace` bridge for legacy clients; approval as an event, invalidated by subsequent editing. Reopening a project reconstructs cuts without rerunning ASR or silence analysis. Future prompt edits, subtitles, crop, gain and export settings must use new typed/versioned instructions. See [project format](PROJECT_FORMAT.md).

**Not delivered yet:** subtitle or audio effect commands, CapCut/OTIO importers, video embedding or byte-identical output across FFmpeg versions.

## ADR 009 — History cursor and recoverable private session

**Decision:** portable `.pausio.json` schema v2 adds `history_cursor` and monotonic `revision`. Undo/Redo are validated structured API operations that move the cursor over replayable events without adding synthetic inverses. Editing after Undo forks by dropping the redo tail. Import supports v1 and upgrades in memory while preserving event IDs. Rendering uses only the active prefix.

**Decision:** Studio's default runtime maintains one private, local, autosaved session on disk (including imported media) separately from the portable project. It commits a validated JSON snapshot atomically before exposing a UI change; retains one previous checkpoint for corruption fallback; verifies original-media SHA-256; and uses a single-process lock. On recoverability failure, do not silently delete the user's stored media. A deliberate UI action deletes managed local media and checkpoints. Users can select `--data-dir` for storage location.

**Limitations:** autosave covers active project, media and history; it does not restore in-memory Pausio transcript, unfinished renders, or multiple project workspaces. The exported portable file remains media-free.

## Unresolved

- Choose Pausio repository license intentionally before inviting source reuse.
- Validate Pausio MLX runtime and model/weight licensing, download UX and memory requirements with real Apple Silicon footage.
- Determine UI technology (web local vs packaged desktop), safe-area templates and subtitles format.
- Quantify performance on real Samsung video, VFR, rotation and audio drift.

## ADR 010 — Captions are portable source-time edit commands

**Decision:** `caption.set` records reviewed source-time subtitle cues (stable IDs, exact text, timestamps, style) as bounded v2 project events, not an entire raw ASR transcript. `caption.correct`, `caption.style`, and `caption.clear` are replayable/undoable. Subtitle edits invalidate approval and stale previews/exports.

**Render:** Pure code segments actual word-aligned transcripts into short captions; absent word alignments, it retains real phrase timings without inventing words. Intersect with KEEP intervals and map to output time, splitting cues crossing removed gaps. FFmpeg ASS/libass burns captions into both preview and final 9:16 MP4. HTML preview is only approximate; confirm quality using rendered preview. Font fallback and social safe areas remain real-device QA.

## ADR 011 — Private persisted transcript and portable subtitle appearance

**Local recovery:** A completed Pausio ASR result is validated, stripped of its absolute source path, and atomically saved in the private `pausio.local-session` schema v2 together with a SHA-256 binding to the retained media. Existing schema v1 sessions are recovered and upgraded by the next successful save. Errors never silently commit an unsaved transcript to memory. Clearing the session removes the transcript and media; new video import resets the transcript. Raw speech and word timestamps never enter the portable `.pausio.json` or Git.

**Styling:** Three built-in presets (Social, Minimal, Riquadro) and validated custom typography choices are represented by the typed `caption.configure` command. The config includes normalized percent coordinates bounded to a safe region (15–85% both axes), font size, colors, outline and optional background. The browser shows approximate preview and supports drag/keyboard adjustments; the exact configuration is converted into libass style colors and absolute positioning in the final 1080×1920 coordinate system, scaling for 540×960 preview. Changes invalidate old approvals and renders. No reliance on DOM state alone.

## ADR 012 — Safe, portable caption font family choice

**Decision:** Subtitle typography can select an allowlisted system font family, stored as `caption.configure.config.font_family` and applied to both the source-time browser overlay and FFmpeg ASS `Style: Caption,Fontname,...`. This is a *font family name*, not an uploaded font asset. No font binaries or remote font CDN are required or bundled. Reject arbitrary family strings to prevent ASS delimiter or control-sequence injection.

**Backward compatibility:** Old project v2 `caption.configure` events omit `font_family`; the replay validator accepts only that known omission and defaults to `Arial`. The JSON schema therefore permits the new key but does not require it, preserving historical project imports. New UI edits include it, and every font change invalidates approval and cached preview/render via existing typed-event semantics.

**Limits:** The operating system/libass must have the requested font installed; substitution can differ between the HTML canvas and exported MP4 on another machine. Display a warning and require real FFmpeg preview before delivery. Supporting user-supplied font uploads will need separate validated asset packaging and licensing policy.

## ADR 013 — Audio FX importato e local-first

**Decisione:** traccia FX opzionale per audio personale (riser, whoosh, impact). I comandi versionati `audio.add/update/remove` sono la sola fonte per il rendering, con undo/redo e riferimento al SHA-256 dell'asset privato; nessun percorso assoluto entra nel progetto portabile. Il video sorgente resta immutato. L'anteprima FFmpeg e l'export condividono il mix; la simulazione browser non è un'anteprima audio finale. Nessuna libreria di audio terzi viene vendorizzata senza verifica della licenza.


## ADR 014 — Mobile capture is a separate static, local-first recording surface

**Decision:** mobile teleprompter capture runs in the browser, not through Studio's loopback Python API. `getUserMedia` + `MediaRecorder` record the raw camera/microphone tracks; a DOM overlay scrolls the script strictly in preview, without burning the gobbo into the video. The final mobile action is an explicit download or system share of the recorded take (format depends on browser); users transfer and import it on desktop manually. No implicit networking, cloud processing or local Studio exposure. Source assets are shared between the local Studio `/capture` route and an isolated GitHub Pages static deployment.

**Boundaries:** this is acquisition, not a timeline edit; adjustable script/scroll settings do not alter exported pixels. Local storage contains only script/preferences; completed take blobs are not durable until downloaded. The full editor's command-led import/replay remains unchanged. Native/mobile MP4 transcoding, background recovery, LAN pairing, voice-follow and persistent take library are separate future ADRs. GitHub Pages availability and real Safari/Galaxy verification are deployment gates.

## ADR 015 — Chat-driven, provider-neutral agentic editor (proposed)

**Decision:** Treat ChatGPT and Claude Chat as external, user-operated creative/video-analysis agents reached through their normal chat products, not through inference API keys embedded in Pausio. Pausio's own responsibilities remain technical observation (real frames, timestamped storyboard, transcript, audio QC) and deterministic application of versioned, validated editing instructions. The browser UI, CLI/import and future MCP tools must invoke the exact same command/reducer and FFmpeg renderer. Agent-initiated operations require scoped access, revision/source/asset validation, local-first data handling and human approval before the final export.

**Transport boundary:** local Studio stays on loopback; an MCP connector may use client-supported local integration or a separately authenticated, scoped remote HTTPS gateway. The available tool/file/video capabilities depend on the actual ChatGPT/Claude product/account and must be verified by a proof-of-connectivity prior to implementation. No silent cloud upload or assumed direct access to chat-hosted generated images. Use GitHub Actions only as an optional preapproved remote executor of Pausio's own ASR, not as a general purpose agent shell.

**Consequences and pending decisions:** project schema v3 / atomic batch design, private content-addressed asset manifest, observation endpoints, runner transport, chat compatibility matrix, exact role of user confirmation. See [detailed plan](AGENTIC_EDITING_PLAN.md). This ADR documents intended direction, not shipped behavior.


## ADR 016 — Layered social composition over the existing FFmpeg engine (proposed)

**Decision:** Extend Pausio's existing typed `ProjectTape` and FFmpeg renderer
with small, bounded video B-roll, visual overlay, motion, audio and observation
adapters. Do **not** adopt EffectCraft/Rust, Remotion/Node or an arbitrary
filter expression system as a required runtime. Scriptable edit proposal and
UI edit operations must compile to the exact same canonical events.

**Timeline:** Keep source-bound speech/camera anchors distinct from
output-timed media inserts. New layer events declare their timebase; pure
projection maps them to the rendered output after KEEP. Compose images/video
B-roll beneath captions. Imported footage never overwrites the source; its
audio is muted by default while narration continues.

**Security:** source hash + revision checks; imported content-addressed media
with bounded probe; no path/URL/shell surface exposed to MCP; private frames
or audio shared only with explicit consent; user approves final output.

**Implementation:** See [SOCIAL_COMPOSITION_COMPONENTS.md](SOCIAL_COMPOSITION_COMPONENTS.md).
This ADR defines direction only, not a shipped media-layer schema or renderer.

## ADR 017 — Recording sessions and content-addressed media foundation

**Decision:** Implement a separate private, versioned SQLite recording-session and media registry for local acquisition and derivative caching. SHA-256 identifies originals globally; session membership is many-to-many; no base64 source media or user paths enter portable project files. Immutable original assets and disposable derived proxies are separated. Store validated source metadata plus cache settings/versions, verify digests before reuse, and stage/publish files before committing references. Serialize local writers, preflight storage, and never automatically evict originals.

**Compatibility:** v10 ProjectTape remains canonical for every output-affecting edit. Expose a local CLI library/open command that creates independent, persistent **single-source** Studio workspaces sharing verified original bytes by hardlink. Cached ASR can be explicitly attached; final render uses original media. No new MCP surface or alternate editing engine. Proxy playback integration, multi-source v11 migration, background jobs and reference-aware deletion are later slices. See [multi-take workflow](MULTI_TAKE_MEDIA_WORKFLOW.md) for precise contracts and QA limits.

## ADR-018 — Multi-source montage mode without reinterpreting v10 (implemented)

- Keep `pausio.project` v10 for existing single-source features and use v11
  `media.kind=multi-source` for ordered clip assembly. Do not silently migrate
  source-anchored captions/effects into another timebase.
- Share `ProjectTape` history, revision, validation and the FFmpeg renderer;
  use source fingerprints per clip and derive output ranges deterministically.
- Save variants in the same private registry transaction (schema v2);
  source references must belong to the selected recording session.
- Browser proxies are approximate viewing assets, not final render inputs.
  Explicit final approval and revision-bound output remain mandatory.
- Jobs are local, bounded and asynchronous; no remote/agent exposure or raw
  media transfer beyond the local browser. Persistent job/cancellation support
  and v11 caption/effect time mapping remain follow-up gates.


## ADR-019 — Local evidence and file-based editorial proposal

Separate deterministic source observations from editorial decisions. Store
bounded FFmpeg audio QC and MLX source-clock ASR in verified private derived
sidecars; neither changes the project. Job failures are per take. Dossier
export is explicitly local, selective, and excludes transcripts by default.
No automatic chat transfer, API keys, remote inference or new MCP tools.

A strict `pausio.montage-proposal` v1 is scoped to one session, variant and
expected revision with source SHA-256 intervals only. Preview is read-only;
Apply revalidates the original hash and revision, commits one deterministic
`clip.replace` command, invalidates approval and supports undo/redo.
Export remains a distinct human-approved step. Additive event compatibility:
new Studio reads all previous v11 projects; old Studio rejects unknown
events. No audio normalization or semantic assessment in QC. Persisted
cache is independent of the still-in-memory job runner.


## ADR-020 — Opt-in v11 audio mastering, single A/V renderer

Keep source QC separate from output-affecting audio decisions. Additive
`audio.master.configure` and `clip.audio.gain` events preserve v11 and
retain old audio behavior by default. No freeform filter strings, automatic
agent application or changes to v10. Automatic gains derive from trimmed
source measurements, not cached whole-take QC. The same chain is compiled
for audio-only measurement and the existing A/V concat, with bounded gain,
stationary-noise denoise explicitly opt-in and measured latency compensation,
two-pass loudnorm with AAC headroom and decoded final verification. No video
intermediate pass or new renderer.

Render diagnostics are derived local sidecars, not project edits; publish
a report bound to the exact staged file identity before atomic video rename.
Validate the report and revision on read; processed media needs a valid
report. Retain the prior rendered file until generation succeeds and clean
only superseded render artifacts. A failed master never overwrites originals.
No model/license dependency or remote transfer. Target shortfalls produce
warnings and never silently grant approval. Real speech and Mac clock/
naturalness validation remain acceptance gates.

## ADR-021 — Selective file-based multimodal observations

Reuse source-clock frame and audio extraction with local library input
whitelist and an additional fixed-profile muted motion sample; no second
editor, semantic model or remote API. Separate modalities require explicit
selection; observations and cached transcript are read-only and proposals
retain the existing typed v11/revision/approval contract. Bounds: six
distinct 0.5–6 s windows, three interior frames each, mono 16 kHz audio
capped to requested sample count, silent 12 fps H.264, archive ≤12 MiB,
one local job and one process-memory package expires in 15 minutes.
Generated names and SHA-256 manifest, no original media, absolute source
paths, automatic uploads, network protocols, arbitrary filters or archive
ingestion. Verify original membership/hash before and after preparation;
report component omissions instead of fabricating observations. Review
and manually attach compatible individual files or ZIP. The sampled
timestamps are approximate source seeks, not multicam synchronization;
actual client and Apple Silicon media review remain gates.

## ADR-022 — Recoverable preparation batches and scoped review

Persist one ordered batch per recording session in the private SQLite
registry. A session file lock covers the full attempt and releases on
process exit. Checkpoint after each take. Resume requires a user action,
new attempt ID, revalidation and cache verification for every item.
Cancel at take boundaries. Keep generation of private samples and approval-
bound exports transient. No automatic replay after a crash. A new batch
can replace completed, partial or cancelled records. Interrupted records
require explicit resume or removal. Removal preserves original and cache.

Expose preparation counters and opt-in reviewed sample reads over local
MCP. Separate volatile audio/frame grants bind an immutable source package
to a random scope. The server expires or revokes the grant with the pack.
Limit JPEGs to 12 and WAVs to four per rolling minute per Studio process.
No bridge permission to grant access, change a batch, or export media.
Review copies use the v11 renderer and existing master profile with a
separate revision-bound 360x640 H.264 preset (550 kb/s maxrate, AAC
80 kb/s when present, 64 MiB publication ceiling). Full review download
is manual. Range review and MCP video delivery are deferred.

## Temporary selection for multi-take MCP

Studio owns a single volatile 15-minute grant bound to session and selected asset digests. Replacement rotates the scope. Discovery excludes unselected sessions and filenames. Local jobs reuse SessionStudio validation, cache and worker paths. Preparation permission conveys neither transcript read permission nor sample delivery permission. Existing independent package grants survive session revocation. MCP cannot replace a pending package or unfinished batch. The Studio grant endpoint requires same-origin interaction and stays outside the MCP endpoint list.

## ADR-023 — Tunnel supervision belongs to macOS Micro-Tools

Keep macOS tunnel supervision outside Studio/Python in
[macOS Micro-Tools / TunnelPulse](https://github.com/daniele21/macos-microtools/pull/57).
The initial independent native prototype was superseded by a PulseHub-discoverable
tool with the shared menu renderer, appearance preferences, standard
install/update/login and popover contracts. Do not retain a second implementation
in Pausio. Reuse the official preconfigured stdio tunnel profile (default
`pausio`), opt-in local controls, loopback-only health and scoped runtime key.
The guard remains separate from the GUI so PulseHub stop releases the owned
tunnel. No new network ingress, agent authority, media/editor control, or
automatic remote connection. Pausio owns only its deterministic local services
and MCP interface. Real user-host connectivity remains a separate acceptance gate.

## Local service discovery v1

Studio atomically publishes `service.json` in its locked private session directory after binding, with only integer `version`, `pid`, and actual `port`. Graceful shutdown removes it before releasing the workspace lock; stale files are rejected using process liveness. `pausio mcp` resolves the selected workspace on each request; an explicit `--studio-port` remains fixed and `--data-dir` selects a non-default workspace. Missing/invalid discovery never falls back to another project or scans ports. No remote URL, credentials, project data, or tool-controlled file paths are accepted. HTTP stays on loopback with redirects disabled. The descriptor is a local coordination mechanism, not authentication.

The same dynamically resolved Studio server serves v10 and v11 library endpoints. The port descriptor does not grant library access: temporary selection, transcript consent, preparation consent and sample grants remain enforced independently.

Operator SIGINT/SIGTERM set a stop flag instead of raising inside a request-thread dispatch; the bounded accept loop exits and removes the descriptor before closing the session. This avoids interrupting the connection semaphore handoff.

## Creator-facing progressive disclosure (session workspace)

Keep the session library on one state/controller and expose the common human
flow before technical controls: select/import recordings, explicitly authorize
analysis for the current 1–32 available videos, continue in the connected
chat, then switch to montage when needed. The prominent consent performs
the existing same-origin grant with both read-text and local-preparation
flags, disclosed adjacent to the button. A custom grant remains available
under advanced controls. Opening Studio is never consent. Actual frame/audio
delivery remains a separate opt-in on a visible review card; no original
video is sent, and final approval/renderer semantics are unchanged.

## ADR — Incremental parity instead of a separate rendering pipeline

Extend the v11 command reducer additively, retaining old project documents
and using existing AI Natural, ASR/caption, motion and dip validators.
A pause proposal is not an edit; accepting it splits one clip atomically,
preserving gain. Captions are bound to original asset SHA and mapped through
each occurrence, while zooms are bound to clip IDs and dip transitions to
adjacent clip IDs. Invalidating timeline edits are rejected instead of
silently deleting visual FX. All preview sizes and final export use the
same FFmpeg compiler with output captions after per-clip motion.
No new remote scope, model or media upload is introduced. Assets, automated
FX and scoped multi-take mutation parity remain separate increments.

## ADR — AI-native multi-take authoring and review (implemented increment)

Every new editor capability is designed for both clients. v11 multi-take
MCP uses a temporary take+variant grant, explicit allowlist, optimistic revision
and one bounded staged candidate. Human Studio action accepts an atomic batch;
final approval and export are separate. Existing v10 tools stay compatible.
The same SessionStudio candidate builder handles UI and MCP edits. Independent
revision-bound preview JPEG/WAV sharing closes the feedback loop without
granting arbitrary file reads. Scene templates use the existing shared
FFmpeg/libass compiler, and movement suggestions use cut/caption evidence,
not a new model API. See [UI/MCP capability matrix](UI_MCP_PARITY.md).


## v11: session-owned composition media and native CI

Composition assets use a bounded, private session catalog (SQLite migration 3);
canonical placements reference the digest filename and verified SHA-256, not
user paths. Audio/PIP placement uses output time; source graphics bind to one
clip occurrence. Both clients use the same replay and FFmpeg graph. Separate
Studio consent grants the existing asset metadata only, not bytes or filesystem
access. For native validation use the private owner-gated central-direct
local-runner-infra workflow, never public source dispatch or self-hosted PRs.


## v11: explicit agent asset upload, advanced audio and silent B-roll

Separate upload consent (in addition to composition metadata consent) grants
bounded 512 KiB byte imports through the same session-owned importer; no
timeline mutation until a reviewed proposal. Preserve declared provenance,
verify actual codec/size/duration/hash, prohibit paths/URLs and existing
ungranted hashes. B-roll MP4/MOV has bounded duration/resolution/frame rate,
explicit source/output timing, silent PIP or center-cropped full frame; one
canonical compositor before text and captions. Optional audio bus configuration,
per-placement source offset and fades preserve old v11 playback defaults; the
same mix chain feeds measurement and final encoding. The optional local face
job proposes a stable static crop or abstains, not dynamic tracking, and emits
the existing transform event. Native CI includes optional face dependency
inside the isolated environment and checks a real abstention on synthetic media;
no global Homebrew installation. Actual connector exposure is a separate gate.

## AI Director: one scoped working grant

Adopt the explicit time-limited director mode defined in [AI_DIRECTOR.md](AI_DIRECTOR.md). It authorizes reversible draft operations and selected bounded observations upfront, rather than asking for each edit or preview. Proposal-only mode and human final approval/export remain available and unchanged. One deterministic reducer, revision checks, atomic writes and source/asset allowlists govern both modes. No private media or permissions are persisted in the portable project.

## Studio: Director-first progressive disclosure

The common multi-take journey has one primary card, one draft selector and one explicitly scoped start action. An explicit new-draft choice creates a unique variant without replacing existing work. The standard consent summary exposes the exact selected modalities and permits narrowing before approval; uploads stay off by default. Legacy and technical controls remain functional under collapsed settings. Negotiate the running backend UI compatibility via state so a mixed-version install fails closed with a restart instruction. See [AI_DIRECTOR.md](AI_DIRECTOR.md).


## Word-aware pause protection on existing ASR cache
- Reuse the local hash-verified Whisper sidecar and preserve actual source
  millisecond word clocks in authorized evidence. No new model or schema.
- Coverage is complete only when nonempty ordered word clocks cover the
  normalized phrase text and fall within its source bounds. Otherwise protect
  the whole phrase including outlying reported words; preserve manual cues.
- Subtract protected source spans before applying the existing pause policy;
  report acoustic and ASR-guarded full-source potential separately, and flag
  existing clip boundaries intersecting protected speech.
- Final edits stay revision-bound clip.split commands. Real ASR clocks are
  approximate, and a VAD gap does not prove speech is absent. Listen before
  recommending or applying uncertain trims. No timed transcript means
  legacy acoustic-only proposals, explicitly labeled as unprotected.

## Reconcile Silero scores with local ASR word clocks

Retain the strict speech guard for standard proposals and expose discrepancies
as separate listening evidence. Reuse the one Silero pass for threshold
comparison and a fixed <=15% low-score core. Consider only adjacent, fully
aligned words with original ordered timestamps, bounded boundary adjustment,
acoustic margins, no existing caption or uncertain phrase overlap. A low
score is not calibrated proof of silence; do not generate or apply a split
from this experimental evidence. This avoids turning a model disagreement
into disappearing words or captions. Both clients use the same bounded
source-time report, and existing Director audio consent/quotas for listening.

## D4: compare drafts from the existing history, no snapshot store

A v11 tape already stores every command, the active cursor and the inactive
redo tail, and `_replay(commands[:k])` deterministically rebuilds the state at
any position. Draft comparison therefore addresses history positions instead
of adding a snapshot tool, table or bounded per-variant store. A reference is
`{history_index, digest}` with a SHA-256 chain over the media header and the
command prefix (event IDs are unique UUIDs): prefixes are never rewritten, so
a reference resolves to exactly the same state or is rejected as stale (for
example after Undo + new edit truncated the redo tail). Comparison is a pure
read: no write, no cursor/revision change, no undo entry, no proposal or
Director budget use. One service (`montage_compare.compare`) serves MCP and
Studio; it reuses D2 `changed_ranges`/`word_intersections`/`caption_collisions`
and D3 `assess` per side and never returns text or pixels.

Scope is the single granted variant; each side must also pass the current take
allowlist. Monotonic revision tokens of past positions are not recorded, so
sides report `history_index`/`digest` and a revision only for the active side.
Render artifacts are content-addressed by the full tape document (including
revision and redo tail) and Studio keeps one render per kind; loudness is
therefore taken only from the D3-validated sidecar of a render whose digest
equals an exactly reconstructed document (current tape, or the tip-time
document of that position probed over the last 4096 revisions), otherwise
`unknown`. Trade-off accepted: drafts lost to redo-tail truncation are not
comparable.

*Amendment (measurement ledger):* the live Rattle trial showed that preview →
edit → preview lost the first draft's loudness, because publishing a render
deletes the previous video and its sidecar. Each published `preview`/`review`
now also writes its validated audio report to
`assemblies/<session>/<variant>/measurements/<kind>-<tape digest>.json`
(private 0600, newest 64 per kind, best effort: a failed write never fails the
render). D4 accepts a ledger record only for the exact reconstructed digest and
only if it re-validates against that draft's audio settings and clip IDs; it
reports `render.status = measured_report` and never offers frames for it.
Videos are still not retained; no snapshot or history semantics changed. If those
become important, add explicit immutable snapshots in a later ADR rather than
changing undo semantics.

## Range preview: piecewise compile of the same graph (#65)

Reviewing one join or effect re-rendered the whole montage. The legacy
single-source range trims the output of the full graph (`output_window`), which
still decodes and filters the entire timeline. Multi-take range previews instead
add `range_window` to the one compiler, `media.render`, fed by the same
argument set as preview/review/export (`SessionStudio._render_inputs`). Only the
KEEP pieces intersecting the window (plus pre/post roll) are decoded; everything
else in the graph is unchanged. Extending `pausio_prepare_montage_preview` with
`kind:"range"` and the frame/audio tools with an optional `render:"range"` keeps
one review workflow and the 46-tool catalog instead of adding a parallel tool.

Exactness comes from modelling the rendered clock, not the editor clock: each
clip keeps `round(span·30)` frames (`trim=duration` rounds) and `concat`
restarts video and audio after the longer of the two streams, in microseconds.
`preview_window.plan_range` reproduces that clock, aligns piece heads to 100 ms
(3 frames, 4800 samples) and places each piece at the exact absolute frame and
sample offset with `interleave` and `adelay`+`amix` (normalize=0) instead of a
second `concat`, whose own rounding could move a cut by a frame. Output-time
layers (ASS captions/graphics/scenes, split scenes, PIP, B-roll, music/SFX) see
absolute timestamps; the result is cut by PTS and sample index. FFmpeg E2E tests
compare decoded range frames/audio against the full preview.

Mastering is not re-measured on a short window (two-pass loudnorm over 5 s would
disagree with the full render). The range applies the plan `prepare_master`
computes over the whole montage (audio-only analysis), so the linear loudnorm
gain is identical; if FFmpeg falls back to dynamic loudnorm the range is
approximate. Range audio is reported `loudness_measured:false`, never written
to the measurement ledger and never counted by readiness, compare or consent.

Artifacts live in a `ranges/` subfolder (outside the D3/D4 globs) named by a
fingerprint of tape digest + window + renderer profile + FFmpeg identity; the
sidecar and video are published atomically under the writer lease after
re-reading the saved tape, newest 6 per variant. Listings, media URLs and
observations require the current tape digest, so a range from an old revision is
never served. Trade-offs accepted: windows are quantized to 100 ms; the single
Studio job slot means edits wait for a running range; mastering analysis still
reads the full montage audio.

## Captions: keep only verified word timing through corrections (#64)

Word clocks in captions come exclusively from local ASR timestamps. A text
correction used to drop all of a cue's words. **Replay compatibility:** project
commands carry no per-command version, so changing what the existing
`caption.correct {caption_id, text}` payload means would silently change the
replayed view of every saved history (an approved project could gain kinetic
highlights on cues that were untimed when it was approved). That payload
therefore keeps its legacy meaning (always drop the cue's words, v10 and v11).
The new behaviour is opt-in with a strict boolean
`caption.correct {caption_id, text, keep_word_timing: true}` (`false` = legacy);
older binaries reject the unknown field and fail closed. Studio (library and
single-take editor) sends `true`. Emphasis is re-mapped through the token
alignment in both modes: it is new in #64, so no legacy document carries it.
With the flag, `captions.correct_caption`
aligns old and new whitespace tokens with `difflib.SequenceMatcher`
(`autojunk=False`, NFC + casefold + punctuation-stripped keys, so the result is
deterministic and replayable). A new token inherits its old token's exact clock
only in `equal` or equal-length `replace` blocks; deleted tokens vanish.
Inserted tokens and unequal replacements have no verified clock, and the
**whole cue then becomes untimed** rather than storing partial `words` with
untimed entries. Reasons: one invariant for every consumer (`_captions`
validation, `remap_captions`, `word_intersections`, speech protection, the
renderer and the Studio/MCP projections) — a cue's `words` either rebuild its
text completely with verified clocks or are absent; a cut inside an untimed cue
is already reported as `boundaries_without_word_timing`; no new schema state.
Trade-off: adding one word to a long cue loses its karaoke/pulse until the cue
is regenerated from ASR. Known limitation: after deleting a word, a cut inside
that word's former span is not a caption-word intersection (the remaining
words are still verified); source-take speech protection continues to use the
ASR transcript, not caption words.

`caption.retime` still drops words: moving the display window is not evidence
that the speech moved, so shifting clocks would invent timing. Emphasis
(`caption.emphasis.set`, token indexes on the source cue) follows the same
token alignment and survives retime, cuts (via kept verified words) and
undo/redo. It renders as a static colour in all presets and is animated only
from verified clocks (kinetic pulse, word_focus overlay).

## SP-01: honest per-edge speech integrity in D2/D3/D4

Cuts are judged per output clip edge by one pure service,
`speech_integrity.py`, shared by the D2 dry run, D3 readiness and D4 compare
(Studio and MCP, identical JSON for the same text consent). Decisions:

- **Evidence lanes, never inference.** Only verified word clocks count:
  caption words that rebuild their cue (`complete_words`, the speech-protection
  rule) and the cached local ASR transcript of the take, which is bound to the
  source by construction (derived records are keyed by the take's SHA-256).
  Cue/segment text length is never turned into timing. Cached `audio-qc` quiet
  intervals are exposed as context (`quiet_interval`, evidence `vad` only when
  nothing else exists) and never decide a status.
- **Four statuses with an explicit padding.** `clipped` requires the cut to be
  inside a verified word by at least `EDGE_PADDING_MS` (60 ms) on both sides,
  so ASR clock jitter alone cannot raise the only *error*; shallower or
  near-boundary cuts are `tight` (warning). `ok` needs verified words observed
  on both sides within 3 s and is documented as an observed gap, not proven
  silence (`silence_proven:false`); everything else is `unknown`. Trailing
  cuts after the last word therefore stay `unknown` — honest, at the price of
  more "listen here" items.
- **Text grant gates word timing.** Word clocks and transcripts are text
  derivatives, so MCP reads them only with text consent (as D2
  `word_intersections` already did). Without it readiness emits one aggregate
  `speech_evidence_not_authorized` instead of per-edge rows, which means D3 is
  now identical across clients *for the same text consent* (previously
  identical regardless). Duplicate spans/repeated joins are pure timeline
  numbers and are always computed.
- **No new tool, command or schema.** New report key `speech_integrity`, new
  readiness codes, D4 counts. Padding is a named constant, not a request field
  (no MCP schema change). Audio processing (denoise/EQ/de-ess/leveling A/B) is
  deliberately not part of this slice.

## SP-06: experiment log beside history; durable A/B refs deferred

**Experiment log.** Director/human trials are recorded per variant in a
private `experiments.json` next to the D4 measurement ledger (newest 100,
atomic replace, 0600). Each entry stores the two history references, one
tested variable (enum), the verdict and the *server-recomputed* D4 measures
and evidence gaps, so a log row can never claim numbers the compare service
did not produce. Writing it is not an edit: no command, cursor, revision,
render or Director budget changes, and it needs exactly the compare grant (no
new consent). Free notes are private local text: stored only on the Mac and
never returned over MCP. One write tool (`pausio_record_montage_experiment`)
was added instead of a pair; reads ride on compare's `experiment_log`, which
the loop already calls before every decision. Extending compare itself was
rejected because it would turn a read-only tool into a write tool for every
client. «Torna a questa bozza» uses the existing history commands in one
atomic batch instead of a new "jump" command, so saved histories replay
unchanged and the move stays undoable.

**Durable A/B refs — evaluated, not implemented.** Today a draft is a history
position; Undo + new edit truncates the redo tail and its references become
stale (by design: D4). Options considered:

1. *History only (current).* Zero storage, exact replay, no new consent or
   eviction semantics. Loses truncated candidates; the Director must compare
   before branching (compare → decide → only then new edit), which the skill
   now requires.
2. *Capped immutable refs inside the variant.* Store up to N (e.g. 8) pinned
   `{media, commands[:k]}` prefixes per variant (≤ 4 MiB each, the project
   import cap), addressed by the same chain digest, with explicit LRU eviction
   reported as `evicted`. Compare would resolve a digest from history first,
   then from pins. Cost: a second source of replayable state that must pass the
   same take/composition/text checks as history on every read (a pinned
   prefix can reference takes later removed from the grant), project export
   would need to decide whether pins travel, and the UI needs a pin/unpin
   lifecycle. Undo semantics stay unchanged.
3. *Private preview cache.* Keep rendered videos of pinned drafts for pixel
   A/B. Highest disk cost (hundreds of MB per pilot) and a new eviction policy
   for media; only worth it after option 2.

Decision: keep (1) now; it covers the SP-06 loop (baseline → candidate →
measure → compare → keep/undo) without new state. Revisit (2) only when real
pilots show truncated candidates being needed; it must ship with its own ADR,
consent review (no grant widening across variants) and replay tests. Not
trivial and not risk-free, so not implemented here.

*Amendment (grant scoping):* review found that `experiment_log` returned every entry of the
variant to any agent. Entries recorded by Studio (always text evidence) or under a wider grant
could expose word-evidence counts and measures of drafts using takes the current grant does not
cover. Entries now record their asset footprint and `text_evidence`; agent reads are filtered to
the current take/composition grant (`omitted_outside_grant`) and redacted without text consent.
Pre-amendment entries have no footprint and are hidden from agents (Studio still shows them).

## Captions: editable grouping and deterministic proposals (SP-02)

Grouping is two new typed v11 commands, not a new meaning of an existing
payload: `caption.split {caption_id, at_word, new_caption_id[, split_ms]}` and
`caption.merge {caption_id, next_caption_id}`. Saved histories replay
unchanged; older binaries reject the new types (fail closed). The client
supplies `new_caption_id` (as `clip.split` does) so replay never depends on
randomness. Timing follows the #64 invariant — a cue's `words` either rebuild
its text with verified clocks or are absent: a split of a verified cue keeps
the exact clocks on both sides and takes its instant from them (next word
start, or an explicit `split_ms` inside the verified silence); a split of an
untimed cue needs an explicit `split_ms` and both parts stay untimed; a merge
keeps words only when both cues are verified. Merges that would exceed 12
tokens/timed words or 4 emphasized words are rejected instead of silently
dropping timing or emphasis.

Readability limits (`max_lines`, `max_words`, `max_duration_ms`,
`min_duration_ms`, `max_chars_per_second`, optional `max_chars_per_line`) are a
per-read option of the readiness service, not new `caption_config` fields:
`caption_config` is strictly validated replayed style state (and the SP-03
style-profile work writes it through `caption.style`/`caption.configure`);
adding fields would change its validation for every saved project. Line width
is a conservative estimate from font size, family factor and character
classes; glyph-heavy text is `unknown`. Trade-off: no font metrics, so a
narrow font may be flagged early; real frames remain the authority.

The grouping proposal is part of the readiness report (text-free, revision
bound, rate limited) instead of a new MCP tool; its `commands` go through the
unchanged validate/stage/apply and Studio dry-run/batch paths. It is a
deterministic DP over verified word boundaries with fixed costs, derived IDs
(SHA-256 of cue id + word index) and a 24-command cap, and it never proposes a
split of an untimed cue (listed as `manual`). The v10 single-take editor keeps
an explicit legacy gap (no split/merge; `caption.set` replaces cues).

## SP-03: brand/style profiles are their own typed event with persisted resolved tokens

**Decision.** A reusable style profile is applied with one new v11 command,
`style.profile.apply {profile_id, version, overrides, resolved}`, that keeps
its own reducer state (`ProjectView.style_profile`) and *also* sets the
existing `caption_config`. It does not expand into a batch of existing
`caption.style`/`caption.configure` commands.

Why not a macro expansion: (1) `caption.configure` cannot carry the profile
id/version, the overrides or the graphic/motion/density tokens, so the
"which profile, which version, what did the creator change" record would be
lost and Studio/MCP could not show or re-apply it; (2) graphic card
typography/backdrop/timing has no existing command to expand into, and
rewriting every existing graphic row would turn one brand choice into N
unrelated row edits that later graphics would not follow; (3) `caption.*`
commands require captions and text consent, while a profile is meaningful
before captions exist (voice-only/static-visual fallback) and writes no text.

**Replay stability.** The client sends `{profile_id, version, overrides}`;
`SessionStudio.edit_tape` (the single Studio/MCP service, like `clip.add`
resolving a take) expands it with `resolved` from the built-in registry. The
reducer validates `resolved` as a complete strict token set and its agreement
with every override, but never consults the registry, so a future change or
removal of a built-in version cannot change an old history. Clients cannot
send `resolved` themselves. The token-to-renderer mappings
(`style_profiles.caption_config`, `graphic_style`) are fixed v1 format
semantics; changing them requires a new field/version, not an edit.

**Preset vs overrides.** The built-in preset (id + version) and the flat,
allowlisted `group.field` overrides are stored separately; the resolved set is
derived and stored for replay only. Bounds: colours `#RRGGBB`, fonts only from
`CAPTION_FONTS` (resolved by libass from installed fonts, nearest weight;
never paths/URLs/files), weights 400–800, caption size 60–72 px (the SP-02
trial), caption inside the profile's bottom safe area, WCAG contrast ≥ 4.5:1
for text and ≥ 3:1 for the key-term accent against the outline or box colour.

**Captions.** `caption_config` gains three opt-in keys accepted only with
preset `custom`: `behavior` (static/kinetic/word_focus, so a branded config can
keep kinetic/word_focus behaviour), `emphasis_color` and `font_weight`. Absent
keys reproduce the previous ASS byte-for-byte, so saved histories are
unchanged. Caption state is last-writer-wins: a later `caption.style`,
`caption.configure` or `caption.sources.set` replaces the caption part (its
explicit payload is honoured), the profile stays for graphics and Studio shows
"riapplica" (`style_caption_matches:false`). Rejected alternative: making
`caption.sources.set` silently follow an active profile would ignore that
command's explicit `style` field.

**Graphics.** `_render_inputs` passes `graphic_style` (secondary family/weight,
palette background backdrop, fade/pop/slide timing from `motion.duration_ms`)
to the one ASS composer for preview, review, export and range; code cards keep
Courier New. Per-card `color`, size and position stay the card's own values.
Easing, corner radius, spacing, anchors (new-card defaults), density and
audio targets are stored tokens and hints only until SP-04 recipes consume
them; nothing is applied implicitly (no auto loudness change, no density
enforcement). Preview is the existing D2 dry run, extended with a text-free
`style_changes` diff; no new MCP tool, one capability flag (`style_profiles`).

## SP-05 visual QC: measure on the render, preflight the layout, sample a sheet

**Context.** D3 readiness reported black frames as always unknown and had no
layout check; reviewers had to scrub the whole preview. SP-05 asks for
measured technical QC and a fast visual pass without a second renderer.

**Decision.**
- *Measure where the pixels are.* Black/frozen frames and long silences are
  measured with FFmpeg `blackdetect`/`freezedetect`/`silencedetect` in one
  decode pass of the just-encoded full preview/review, inside the render job,
  and stored as a small sidecar keyed by tape digest and bound to the encoded
  file signature and the threshold profile. Readiness only reads it for the
  exact current render, so a readiness call never decodes and a stale render
  can never feed it. Range renders and exports are never measured. A failed
  signal pass leaves the render published and the check `unknown`.
- *Intent comes from typed commands.* `dip_black` transitions and dark/static
  full-screen scene templates define intentional windows; only measured time
  outside them is an issue. Engineering vs editorial is decided by position:
  black touching a cut or the output edge, or a freeze that ends at a cut/end
  without starting at one, is an engineering error; the rest is an editorial
  warning about source content.
- *Layout is geometry, not timing.* Rectangles are derived from the typed
  caption config, graphic, scene, PIP/B-roll fields and asset dimensions on the
  1080×1920 libass canvas, with conservative text extents and an explicitly
  assumed 9:16 safe-area profile; an overlap needs both time and rectangle
  intersection. What Pausio cannot model (unknown templates, faces) is
  `unknown`, never a pass.
- *Contact sheet extends the frame tool.* `pausio_get_montage_frame` gains
  `contact_sheet:true` (no new tool, still 47): ≤12 small thumbnails of the
  current full preview, picked deterministically (hook, ending, longest
  caption, flagged regions, around cuts) under the existing frame consent,
  quota and Director budget, one unit per thumbnail.
- *Range honesty.* Range results predict whether FFmpeg's loudnorm would run
  linear or fall back to dynamic for the full-timeline plan and say when the
  range loudness is approximate; latency is measured by
  `scripts/benchmark_range_latency.py`, not asserted.

**Trade-offs.** The signal pass adds ~10 % to a full preview (measured 0.6 s of
6.1 s on a 60 s synthetic montage). Thresholds are defaults, not tuned on real
footage; very short dips (<100 ms of near-black) are below the black threshold;
text extents and the safe-area profile are estimates; face clearance stays
unknown; a sidecar is integrity-bound to the file signature, not signed.

## SP-04: editorial recipes are read-only expansions into existing commands; profile tokens render via graphics_mapping 2

**Audit first (synthetic 1080×1920 fixture, entry/mid/exit frames of all eight
scene templates and four graphic kinds, captions at the social preset).**
Findings that shaped the package:

1. *Cards on the face.* `graphic.overlay` suggestions from the editorial
   planner were placed at `y_pct` 20–24 (≈ 385–460 px), i.e. on the forehead/
   eyes of a centred talking head; `floating_insight` is a 948 px wide card at
   168–568 px that covers the top of the head. → planner suggestions now use
   `y_pct` 12 (suggestions only, no replay impact); recipes place cards in the
   upper safe band with source/date as an eyebrow above the main line.
2. *Generic cards.* Legacy cards are an opaque black rectangle (libass
   BorderStyle 3), Impact for stats, a fixed peach/mint palette and a fixed
   "INSIGHT"/"EVIDENZA" badge regardless of brand.
3. *SP-03 tokens partly not rendered.* Verified with a red
   `palette.background` override: the v1 `panel_color` reaches only the ASS
   BackColour, but a BorderStyle-3 box is painted with OutlineColour, so cards
   stayed black (0 red pixels). Easing, corner radius, spacing, anchors and the
   accent were stored only. Scene templates ignore the profile entirely
   (`mint`/`orange` only).
4. *Takeovers and late reveals.* Classic `permission_dialog`/`code_highlight`
   cover the speaker for the whole scene and reveal their last line at
   +1.5–2 s; `stat_reveal` shows its verified detail only at +2 s, so a 3 s
   scene shows it for ~1 s. `metric_spotlight` puts its source note at
   y = 1638, just under the caption band (captions are drawn on top).
5. *No always-on split in automatic suggestions.* Neither `visual_fx_auto`
   nor `editorial_planner` emits `dashboard_split` or any scene; the split is
   only reachable explicitly. Kept as is; recipes expose it only as
   `intentional_split` (percentage + three points, 5–7 s, reported as
   `split_crops_speaker`).
6. *No geometry facts.* Nothing measured text width, safe area or caption
   clearance; the D2 report had `caption_collisions.geometry: "unknown"`.

**Decision: recipes.** `scene_recipes.py` is a pure, versioned
(`recipe_version: 1`) expansion `request -> [existing typed commands] +
report`. Layouts `speaker_only`, `speaker_corner_evidence`,
`fullframe_evidence_then_speaker` (≤ 3.5 s), `intentional_split`; beats hook,
keyword, lower_third, takeaway, evidence (source + date required, optional
existing image asset; without it a text source card, never labelled or styled
as a screenshot), stat, comparison (source + date required). Every slot is
typed and bounded; unknown fields fail closed. The output is only
`graphic.overlay.add`, `scene.template.add` (`metric_spotlight`,
`dashboard_split`) and `image.overlay.add`; IDs are a hash of the normalized
request, so the same request yields the same commands and a double apply fails
closed in the reducer. **No new command and no new tool**: a recipe is not
stored; replay, undo, import and rendering are exactly those of the expanded
commands, and Studio/MCP edit or delete the result in the existing panels.
`video.transform.add` is deliberately not emitted (one motion at a time;
existing zooms in the window are reported as `motion_overlap`).

Discovery reuses `pausio_get_scene_templates` (`recipes`) and Studio state
(`project.recipe_catalog`). Preview reuses the D2 dry run:
`pausio_validate_montage_edits` / Studio `command-dry-run` accept exactly one
of `commands` or `recipe`; the result adds `recipe` (commands, explicit layer
order, layers with anchors and boxes, timing entrance/hold/exit, geometry,
fallbacks, issues) and recipe issues with severity `error` join `errors`
(`recipe_<code>`), so `ok` stays one verdict. Applying sends `recipe.commands`
unchanged through `command-batch` / stage / apply. MCP sees only composition
assets in its grant. Rejected: a `scene.recipe.apply` command (would duplicate
reducer/renderer semantics and freeze layout decisions in histories), a
separate recipe tool (tool proliferation).

**Geometry first.** Single-line text fit at the real font size from a
per-family glyph-class table measured from libass itself (`text_fit.py`,
+8 % safety; a test re-measures real libass output and requires
estimate ≥ actual ≤ 1.3×); cards shrink to ≥ 40 px, then `text_overflow`.
Safe area from the active profile (else the clean_tech defaults), anchors slid
inside the side margins, caption clearance against a 2-line band at the active
`caption_config` position (cue timing only, never text; `no_captions` /
`no_cues_in_window` / `checked`), overlap between the recipe's own boxes,
scene overlap, cut crossing for source-anchored cards, dwell (500 ms +
50 ms/char), entrance+exit ≤ half the beat, profile density against at least
one minute. Face clearance is `unknown` (no face data; the optional static
face crop stays in Video FX).

**Decision: profile tokens.** A new canonical field
`style.profile.apply.graphics_mapping: 2` (server-set; clients may request 1)
selects the v2 token→renderer mapping; a stored event without it keeps the
SP-03 v1 mapping, so SP-03 histories render as before. v2 adds to
`graphic_style` the easing, corner radius, spacing, palette accent and text:
boxed cards (stat/code/tip) get a rounded vector panel in the profile backdrop
(sized from the calibrated estimate, padding from spacing, radius token) and
eased `\t` opacity/scale; editorial-card panels use the radius token
(large 2×, chips 1×), the secondary family and `motion.duration_ms`; scene
rows may use the new accent value `profile` (v11 multi-take only; v10 keeps
mint/orange) which renders the palette accent, or mint without a v2 profile.
Recipes emit `accent: "profile"` only under a v2 profile. Oracle: a SHA-256 of
the ASS for every template × accent and graphic kind without a profile and
with each built-in profile at v1, computed on the SP-03 base commit, is
asserted unchanged.

*Platform note (integration):* `text_fit` widths are calibrated on the macOS system fonts that
Pausio renders with. Hosted Linux CI lacks Avenir Next, Helvetica Neue and Impact, so libass
substitutes wider glyphs there; the calibration test checks only families libass actually
resolves (detected by comparing against a nonexistent family) and requires at least one.
Rendering on a machine without those fonts is outside the supported setup; geometry there
may under-estimate width.

## AI Director: opt-in process-lifetime working access

Supersedes only the mandatory 60-minute expiry of the earlier Director decision. The default remains a 60-minute volatile grant, and legacy analysis/proposal grants remain 15 minutes. A local same-origin Studio user may explicitly choose **Mantieni attivo fino a revoca o chiusura di Studio** for the selected unapproved variant before starting AI Director. The service uses no clock deadline for that opt-in grant; it is not saved to disk, not restored on startup, not automatically renewed and does not change any separate tunnel/gateway authentication or expiry. The fixed take/asset allowlist, modality choices, revision checks, 120 frame/40 audio/60 batch caps, rate limits and job limits are unchanged. Final confirmation, replacement, revocation or service shutdown invalidate it immediately; the agent cannot grant itself access or extend a timed grant. The increased exposure duration while Studio is open is intentional and explicitly disclosed. Default timed mode remains available for shorter sessions. The existing session discovery exports `until_revoked: true` and `seconds: null` for the opt-in lifetime; no new MCP mutation is allowed. UI compatibility version 2 prevents mixed-version grant negotiation. Regression checks cover timed expiry, clock passage beyond 60 minutes, independent permissions, invalid/remote lifetime requests, stale scope replacement, final confirmation, revoke, shutdown and real browser selection/reload. No new public listener or remote authentication policy.


## AI Director v3: complete working access, one start

The primary Studio action explicitly grants the bounded editing workflow (selected takes and draft, session composition catalog including later imports, text, preparation, frames/audio, direct edits and review renders) until revoke, replacement, final confirmation or process shutdown. No separate import/media/lifetime checkboxes and no per-operation consent. Keep legacy restricted/proposal grants for compatibility. A new exact `director: "full"` selection and `director_ui_version: 3` prevent silent reinterpretation of older restricted grants. Limits of 120 frames, 40 audio excerpts and 60 direct batches become rolling-hour caps in full mode so exhaustion does not require renewal. The same-origin grant, existing per-minute limits, file/job caps, scoped revision checks, authenticated tunnel and human-only final approval/export remain. No remote grant tool, new filesystem access or permission persistence.


## Agent-created montages join the full AI Director grant

**Context.** Editorial work often needs independent, comparable versions of a
montage (an original and a tightened «Clean» cut). The full Director grant was
bound to the single variant chosen in Studio, and neither Studio nor MCP could
duplicate a montage, so a chat agent could not keep versions apart.

**Decision.** `montage_variants.py` is the one service for listing, creating
and duplicating montages, used by Studio (`variant`, `duplicate-variant`) and
MCP (`pausio_list_variants`, `pausio_create_variant`,
`pausio_duplicate_variant`). Under a full AI Director grant only, a variant the
agent creates or duplicates during that grant is added to the grant's variant
set; montage tools move the grant to any variant in that set via their existing
`variant` argument. This is a deliberate, owner-approved widening of the
variant binding: it adds no take, asset, text, media, network or path access
(a duplicate source must use only granted takes), and every copy is an
unapproved draft because `timeline.approve` events are dropped. Final approval
and export stay human-only. Human-created montages, including Studio copies,
still require a Studio grant. The set is volatile and is cleared by a new
grant, revocation, final confirmation or shutdown. Writes are limited to
6/min and 100 montages per session. The agent chooses what a duplicate copies
(`history` full/active, editorial notebook, brand); renders, range previews,
experiment log and workflow v2 analyses are never copied.

### Native HyperFrames: typed graphics assets, not a second editor
Use the canonical versioned atomic recipe compiler to produce trusted local
HyperFrames compositions. Retain the existing FFmpeg timeline compiler and
immutable private composition catalog; generation returns a normal placement
command, not a new edit format. UI and MCP discover the same recipe metadata
and invoke the same job. No network downloads or agent-supplied executable
source; preprovision a reviewed runtime and fonts and fail closed on missing
dependencies, browser validation, consent expiry or stale revision. Exact-head
native CI and actual visual observation are separate release gates.

## Sequential Editorial Workflow v2 and `/workflow` React surface

**Context.** The legacy `editorial_v1` notebook tracked freeform notes by step
without enforcing phase order, full take coverage, locked upstream selections,
or selective invalidation. Creators and external AI directors need a strict
`Brief → Content → Audio → Video → Review` flow where upstream locks cannot be
silently violated by downstream suggestions.

**Decision.**
- **Pure domain and SQLite store.** Introduce `src/pausio/editorial_workflow.py`
  (pure stdlib domain: `WORKFLOW_SCHEMA_VERSION = 2`, brief/analysis/selection
  validators, ordered-subset audio enforcement, command scoping per phase, and
  deterministic selective invalidation) paired with
  `src/pausio/editorial_workflow_store.py` reusing the existing private
  `MediaLibrary` SQLite connection with optimistic concurrency
  (`workflow_version`), size bounds, `ON DELETE CASCADE` from `assemblies`,
  and a non-destructive read-only `read_legacy_v1` summary (never auto-promoting
  v1 notes into locked v2 selections).
- **Schema contract.** Publish `schemas/pausio-editorial-workflow-v2.schema.json`
  (draft 2020-12) covering state, brief, phase analyses, and selections.
- **UI packaging.** Build the new sequential workflow interface with React,
  TypeScript, and Vite and package the compiled static assets directly under
  `src/pausio/studio_static/workflow/`, served by Studio at `/workflow`
  alongside legacy `/library` and `/`. Running `pausio studio` therefore keeps
  zero Node.js runtime dependency; Studio HTTP and MCP share the same workflow
  application service, while final approval and export remain human-only.

**Trade-offs.** Workflow v2 stores editorial decisions and alternatives beside
the v11 `ProjectTape` without modifying the timeline reducer; applying commands
to the montage continues through the existing typed batch/review/approve flow.
The v1 notebook remains intact and read-only from v2 so existing sessions can
be inspected without losing history.

## ADR — Albero delle proposte v3, accesso di progetto e rimozione degli editor legacy

**Status.** Accepted 2026-12-28 by the owner; implementation pending on
`feature/production-tree`. Plan: [PRODUCTION_TREE_PLAN.md](PRODUCTION_TREE_PLAN.md).

**Context.** Workflow v2 models one selection lock per phase inside one
`(session, variant)`. Multi-selection was added later (`audio_sources`,
`video_sources`, `video_choices`): only one rhythm per content cut can move
forward, re-selecting a set invalidates every downstream branch, one global
`workflow_version` serialises unrelated branches, branches become variants only
at Review, and approval/export is one variant at a time. Three process
generations (v10 `/`, `/library` with notebook v1, `/workflow` v2) and 69 MCP
tools expose overlapping paths.

**Decision.**
1. Model production as an immutable **proposal tree** per session: stages
   story → cut → look → sound, nodes with `parent_id`, `derived_from` and a
   `kept/discarded/proposed` status. Editing creates a derived node; there is no
   cross-branch invalidation. Output still comes only from typed commands
   replayed by the v11 reducer on a composed path.
2. No product cap on how many proposals are created or kept; only documented
   technical abuse bounds (payload size, MCP quotas, render queue).
3. Sound (effects and background) is a stage with proposals, after look.
4. Final approval can be given per final video or to an explicit list of
   videos; it stays human-only, same-origin, bound to the composed digest.
5. The full AI Director grant is **project-scoped** (all nodes and final videos
   of a session). Approving a final video makes it read-only for the agent and
   no longer terminates the grant. The agent still cannot approve, revoke or
   widen its grant. It may start the export of final videos the author has
   already approved, only at the approved digest; output stays local and no
   video bytes are returned to the client (owner decision, 2026-12-28).
6. The legacy v10 editor (`/`) and `/library` are removed after the parity
   checklist in the plan is green; `/workflow` becomes `/`. `/capture` stays.
7. **Proposals are authored only by the AI Director** (e.g. ChatGPT over MCP)
   at every stage. Pausio never generates proposals: it serves read-only
   evidence (transcripts, word timing, VAD pauses, frames, audio), validates
   and measures proposals server-side, renders, stores the tree and records the
   author's requests to the Director. The author chooses, refines (derived
   proposals) and asks for new proposals; automatic suggesters and rhythm
   trials are retired.

**Superseded rules (effective for v3 work now, for all code at the switch).**
AGENTS.md rules on variant-bound grants, "final approval terminates" the grant,
"one variant selector", classic deferred scripts in `studio_static`
(`app.js`, `*_ui.js`), legacy restricted/proposal grants, and the
`pausio-mcp-trust-boundary` variant-bound wording. Until the switch, legacy
code keeps its current rules.

**Consequences.** New schema `pausio-production-tree-v3`, `/api/v3` routes and a
reduced MCP catalog; idempotent non-destructive migration from v2; the
trust-boundary change needs adversarial tests before merge to `main`.

## ADR — Switch to v3 at `/` (traccia I, M6)

**Status:** accepted (owner decision, 2026-12-28). Supersedes point 6 of the
ADR above where it required a fully green checklist before removal.

**Decision.** Studio v3 (the proposal tree app built from
`studio_web/studio.html`) is the only UI and is served at `/`, with `/studio`
kept as an alias; its hashed bundles are served from `/assets/` out of
`src/pausio/studio_static/app/`. `/capture` stays. Removed at once:
- the v10 single-source editor (`index.html`, `app.js`, `styles.css`, its
  `*_ui.js/css`) and its HTTP surface (`/api/state`, `/api/command`,
  `/api/jobs`, `/api/import`, `/api/audio/*`, `/api/image/*`,
  `/api/project/*`, `/api/observation/*`, `/api/media|preview|export`, …);
  `StudioWorkspace` now only owns the Studio data folder, the single-process
  lock and the MCP service descriptor;
- the `/library` workbench and the `/api/library/*` actions used only by it or
  by workflow v2 (variants, commands, jobs, batches, proposals, packs,
  readiness/compare/experiments, notebook v1, `workflow-*`, media reads);
- the React workflow v2 app at `/workflow`;
- 49 MCP tools (v10, workflow v1/v2 and variant-bound montage tools), each
  mapped to its v3 destination in `LEGACY_TOOL_DESTINATIONS` (Appendix A);
  the 20 tools that stay accept only the project-grant branch;
- variant-bound AI Director grants: `grant-session` accepts only the project
  grant;
- CLI `pausio library open --variant`.

`/workflow`, `/library` and `/index.html` redirect (308) to `/`. Data are
not deleted: `pausio migrate-legacy` converts v10 folders and `pausio
migrate-v3` converts v11 montages and workflow v2.

**Kept on purpose** (used by v3, `/capture`, MCP or the migrations): library
`upload`, `composition-upload` (for the pending v3 «Inserti»),
`clear-proxies` (pending «Dati locali»), `brand-profiles(-save/-delete)`
(pending «Risorse › Brand kit»), `grant-session`/`revoke-session`,
`session-tools`; `studio_persistence.py` (lock and the v10 reader of
`migrate-legacy`); the v11 tape, reducer, renderer and the service modules v3
composes with (`montage_access` limiters and command validation,
`editorial_workflow` validators, `editorial_workflow_service` brand and video
helpers, `sound_*`, `montage_readiness`, `montage_compare`, …). Their variant
handlers are no longer reachable from HTTP or MCP and are left for a
follow-up dead-code cleanup.

**Consequences.** Parity gaps are recorded in
[PRODUCTION_TREE_PARITY_CHECKLIST.md](PRODUCTION_TREE_PARITY_CHECKLIST.md)
(◐/☐ rows: missing Playwright on `tests/browser/v3/`, no portable project
import/export, no recipe expansion tool, no «Dati locali», «Brand kit»,
«Inserti», «Inquadratura» screens yet); the editor-command UI is a proposed
waiver (A22) that still needs explicit owner confirmation. AGENTS.md rules
about `app.js`, classic `studio_static` scripts, variant-bound grants,
`/library`, the variant selector and workflow v2 were replaced by v3 rules.

