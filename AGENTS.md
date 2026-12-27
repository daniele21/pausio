# Instructions for coding agents working on Pausio

Pausio is a local-first, reviewable editor for natural talking-head videos. Read `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` and `docs/ROADMAP.md` before architectural changes.

## Non-negotiable product contracts

- **Scene-template v8 discipline:** for full-screen explanatory cards use `scene_templates.py` and canonical `scene.template.add/update/remove` commands; keep output timestamps explicit, validate strict template fields, preserve narration, and use the same ASS path in preview/export. When editing the registry also update the Studio form, MCP tool catalog and `schemas/pausio-project-v8.schema.json`; read `docs/SCENE_TEMPLATES_V1.md`.
- **Social composition implementation:** follow `docs/SOCIAL_COMPOSITION_COMPONENTS.md` for component ownership, timebase, render ordering and first thin-slice tickets. Maintain one FFmpeg compiler and typed commands, avoid huge new files or a second editor. Components in this document are PROPOSED until implemented and tested.
- **B-roll UX follows one timeline:** images are stored in output milliseconds but source ruler marks must project over KEEP segments without duplicating the command. Use the focused `studio_static/image_overlay_ui.js` + `image_overlay_ui.css`; never simulate a rendered image falsely or create a second renderer.
- **Asset MCP is a bounded write included in full Director's explicit start (separate opt-in only for proposal/restricted grants):** use `mcp_assets.py` for <=512 KiB base64 media only and the validated Studio importer. For existing files resolve SHA/ID from the active project, never accept local paths or arbitrary URLs. License provenance is a declaration, not verification. See `docs/SOCIAL_EDITOR_RESEARCH.md`; avoid another renderer.
- **MCP parity is explicit, never assumed:** update `src/pausio/mcp_tool_catalog.py`, `docs/CHATGPT_EDITOR_TRIAL.md` and `tests/test_local_mcp.py` when exposing an existing feature. No ChatGPT client can directly reach the Studio loopback port; never silently approve/export or grant arbitrary file access. Studio remains canonical. Read `pausio-mcp-trust-boundary` and `pausio-network-abuse-defense` skills.
- **Keep frontend code focused:** new audio monitor/mixer functionality belongs in `studio_static/audio_monitor_ui.js`, not the existing `app.js`. Load classic deferred scripts in the declared HTML order; no npm, bundler, global duplicate controllers or second edit state. See `docs/STUDIO_FRONTEND_MODULES.md`.
- **UI tests must exercise real behavior:** import, analyze, edit KEEP spans, approve explicitly, render and download—never decorative mock controls. For UI changes, run `tests/browser/` via Playwright; review generated screenshots and 320px/390px layout measurements, not merely Python unit tests.
- **Undo/Redo are typed history operations with an exported active cursor and monotonic revision**; a new edit after Undo must truncate the redo tail, with v1 import compatibility. Tests must cover crash-safe disk writes and session recovery.
- **Every output-affecting UI edit MUST be a typed, deterministic, importable/exportable command** in `project_commands.py`, with stable IDs, integer millisecond units, strict schema validation and replay tests. The UI cannot own an untracked authoritative timeline; unknown command versions must fail closed. Read `docs/PROJECT_FORMAT.md`.
- **Models direct, deterministic rendering executes, humans approve final output.** In proposal-only mode require human acceptance of each staged batch. In explicitly granted AI Director mode allow reversible, validated draft editing and review previews without per-batch approval; never automate final approval or export. See [AI Director](docs/AI_DIRECTOR.md).
- Input media is immutable. Do not overwrite raw files; require explicit overwrite for outputs.
- Keep `src/pausio/domain.py` and `src/pausio/planner.py` independent of FFmpeg, ML frameworks, and UI.
- All edit-plan times are integer **milliseconds**. Intervals are half-open [start_ms, end_ms), sorted, non-overlapping, and validated. Preserve the versioned schema or write an explicit migration and tests.
- **Pausio owns its own standalone local ASR.** Use `daniele21/closedroom` (`dev`) as a *design/reference source only*, not a running service or mandatory dependency. Pausio transcribes directly on-device with its optional MLX Whisper engine (`local_asr.py`) on Apple Silicon. Models are offline-cache-only by default and network weight downloads require explicit user opt-in. Preserve real segment/word timestamps, no fake alignments or speech-derived cuts without review.
- Studio binds exclusively to loopback; browser imports are copied into a private persistent local workspace for autosave/recovery. Respect the explicit delete action, 0600/0700 permissions on POSIX, atomic checkpoints, source-hash verification, single-process lock, CSRF safeguards and keyboard accessibility.
- Local-first means no implicit upload, telemetry, remote models or auto-downloading weights. Any network-dependent feature needs user opt-in.
- Do not vendor third-party media/editor code or distribute binaries/weights without documented licensing approval.
- Reject destructive changes, unstated fallback behaviors, silent speech removal and unreviewed AI decisions.

## Production tree v3 (in progress on `feature/production-tree`)

New work on the creation process follows [docs/PRODUCTION_TREE_PLAN.md](docs/PRODUCTION_TREE_PLAN.md) and its ADR in `docs/DECISIONS.md`: one immutable proposal tree per project (Storie → Tagli → Grafica → Suono → Esporta) whose proposals are authored only by the AI Director over MCP (Pausio serves evidence, validates, measures, renders and records author requests, never generates proposals), project-scoped AI Director grant, human-only approval of one or many final videos (the Director may then start the export of already-approved, unchanged final videos), and removal of `/` (v10) and `/library` after the parity checklist. For v3 code, the ADR supersedes the variant-bound grant, the agent ban on starting export of human-approved videos, "final approval terminates the grant", "one variant selector" and `studio_static` classic-script rules below; legacy code keeps them until the switch. Respect the track file ownership and the frozen contracts in §7 of the plan.

## Relevant local agent skills

Skills follow the [Agent Skills specification](https://agentskills.io/specification). Use the narrowest matching `.agents/skills/*/SKILL.md`; read its references only when needed. Skills are **engineering guidance**, not proof that a feature is implemented.

| Task | Skill |
| --- | --- |
| Review local WebRTC voice gaps against speech and cue timing before shortening pauses. | `pausio-speech-aware-editing` |
| Plan and test a clear opening and takeaway for short social videos. | `pausio-social-retention` |
| Inspect rendered Pausio graphics, mobile captions, measured black/frozen frames, layout collisions and contact sheets before recommending a draft. | `pausio-visual-qa` |
| Design restrained graphics and motion for vertical talking-head explainers. | `pausio-social-motion-design` |
| Compare reversible Pausio draft trials and inspect actual previews under one active Director grant. | `pausio-ai-director` |
| Python modules, domain contracts, refactoring or CLI | `pausio-python-architecture` |
| FFmpeg, FFprobe, encoding, timestamps or A/V sync | `pausio-media-ffmpeg` |
| Silence policies, jump cuts, creator pacing, human approval | `pausio-natural-editing` |
| ASR, word alignment, VAD, ML inference | `pausio-speech-ai` |
| Caption segmentation, SRT/ASS, visual safe areas | `pausio-subtitles` |
| Test changes, CI, regression fixtures, benchmarks | `pausio-test-engineering` |
| Privacy, dependencies, permissions, licenses, release | `pausio-security-release` |
| Studio HTTP, MCP transport, gateway, traffic limits, DoS/DDoS, DNS rebinding | `pausio-network-abuse-defense` |
| UI/MCP feature parity, agent-native editing and review loop | `pausio-ui-mcp-parity` |
| MCP tools, authorization, chat agent permissions, prompt injection and private data | `pausio-mcp-trust-boundary` |
| untrusted media import, codecs, archives, SVG, paths and upload validation | `pausio-input-media-defense` |
| GitHub Actions, self-hosted transcription, workflow dispatch and runner secrets | `pausio-actions-runner-security` |
| Bug diagnosis, code review, PR readiness | `pausio-pr-review` |
| User journey, step flow, review and helpful empty/error states | `pausio-product-ux` |
| Tokens, hierarchy, contrast, responsive layouts | `pausio-ui-design-system` |
| Video preview, scrubbing, jump-cut timeline and keyboard | `pausio-video-interaction-ux` |
| Animated zoom, punch-in/out, reframing, transitions, cinematic motion or auto visual-effect suggestions | `pausio-visual-motion-effects` |
| Typed edits, project import/export, replay, schema changes, undo/redo | `pausio-edit-command-schema` |
| Browser QA, accessibility and regressions | `pausio-ui-quality` |

## Workflow and evidence

1. Inspect the current implementation and identify the smallest scope.
2. State expected behavior, edge cases, and the test oracle; prefer a failing regression test for bugs.
3. Make a narrowly scoped change behind stable interfaces. Do not invent a capability absent from the code.
4. Run `python -m unittest discover -s tests -v`, `python -m compileall -q src` and `python scripts/validate_skills.py` where relevant. Run FFmpeg E2E and manual listening/video inspection for media changes.
5. Report exactly what was tested and what remains unverified. No claims of perfect fidelity without real recorded footage.

Use feature branches / PRs for substantive changes. Document architectural decisions in `docs/DECISIONS.md`. No raw video or transcripts in Git.

## Agent-ready editing contract (implemented incrementally)

For any overlay, audio loudness, media-library, self-hosted runner or chat connector change, **read [docs/AGENTIC_EDITING_PLAN.md](docs/AGENTIC_EDITING_PLAN.md) before implementation**. ChatGPT and Claude Chat provide creative/editorial reasoning through users' existing chat subscriptions; Pausio provides read-only observations and validated editing tools, and MUST NOT silently add OpenAI/Anthropic API-key inference or an in-process semantic video agent. The same typed edits must work in UI, import/export and future MCP tools with identical renderer semantics.

Every agent-facing write MUST be a versioned, bounded, deterministic project command or atomic batch with source-media SHA-256, expected project revision, asset identity, provenance and testable validation. MCP handlers call the same application service as Studio. Do not expose the local Studio HTTP server directly over the internet, allow arbitrary shell commands, grant filesystem-wide access, bypass user approval, or transmit user video/transcript/asset bytes remotely without opt-in. Chat client and MCP support are capability gates: implement a minimal real-client spike before promising automated editing. See WP0/WP1/WP7 of the plan.

The existing Playwright, FFmpeg, Python, media hash, autosave and privacy requirements apply unchanged to agent-proposed edits. Any conflict with the plan must be resolved in an ADR first.

## Mandatory security skill selection (effective on every new integration)

**Before changing any HTTP/MCP/remote integration, job, upload or GitHub Action:**
- Inspect the trust boundary and load `.agents/skills/pausio-network-abuse-defense/SKILL.md` for traffic/resource and DNS-rebinding changes.
- Load `.agents/skills/pausio-mcp-trust-boundary/SKILL.md` for each agent tool/connector and sensitive data flow.
- Load `.agents/skills/pausio-input-media-defense/SKILL.md` for media import, FFmpeg ingestion, asset library, SVG and project bundles.
- Load `.agents/skills/pausio-actions-runner-security/SKILL.md` for CI, release, dispatch or self-hosted transcription.
- Apply the existing `pausio-security-release`, `pausio-edit-command-schema` and `pausio-test-engineering` as applicable.

**Threat priority:** GitHub Pages is static and hosted by GitHub; local Studio/stdio MCP must stay on loopback. No public tunnel of Studio. A future public MCP gateway requires independent authenticated HTTPS, per-user and global quotas, bounded workers/jobs, abuse/incident monitoring and edge-level DDoS mitigation **before** any deployment. Local socket/Host controls do not prevent a distributed flood against public infrastructure. Never attach an untrusted public-repo PR workflow to the user's self-hosted Mac.

All security controls must have adversarial tests; skill documents alone are not defenses. See `docs/SECURITY_THREAT_MODEL.md` for the trust matrix and acceptance gates.

## Motion effects and transitions

When changing any video zoom/crop/keyframe, jump-cut transition, automatic visual rhythm or kinetic caption feature, load `.agents/skills/pausio-visual-motion-effects/SKILL.md` and read `docs/VISUAL_MOTION_EFFECTS_PLAN.md` before implementation. Visual effects are not freeform FFmpeg commands: each effect is a versioned, bounded project event with source-accurate timestamps, preview/export parity, undo/redo and explicit acceptance of automated suggestions. Avoid noisy automatic effects on every cut. Combine with media security and command schema skills.

### Rule for auto visual-effects profiles

`configs/visual_fx_presets_v1.json` and `schemas/pausio-visual-fx-presets-v1.schema.json` are currently **configuration designs**, not working editing features. Read `docs/VISUAL_FX_AUTOMATION_RESEARCH.md` and use `pausio-visual-motion-effects` before adding/modifying profile fields or the suggestion engine; run `python scripts/validate_visual_fx_presets.py`. Default Naturale; preserve manual edits; no silent effect application, permission escalation, raw FFmpeg expression or remote model API. Stage candidate generation and review separately from project mutation and output export.

- **Frame-observation consent (v1):** before exposing video pixels via MCP, require a user-clicked, volatile Studio checkbox; bind requests to exact media ID and revision, enforce source/edited timebase and per-minute budgets, return real bounded JPEG image blocks (not guessed captions). Do not add general file/URL read, remote provider inferencing, implicit consent, or automatic full media sharing. See `docs/VISUAL_OBSERVATION_V1.md`.

- **Audio MCP observation v1:** reuse `audio_observation.py` (real FFmpeg/stdlib 16kHz mono WAV <=6s), `mcp_audio_observation.py` (typed parameters, MCP audio content, RMS/peak dBFS), and Studio separate session-only consent. The user must click a distinct local audio checkbox; frame consent is not enough. Bind media/revision and fresh preview; rate limit 4 excerpts/min, no arbitrary file/URL or PII logging. See `docs/AUDIO_OBSERVATION_V1.md`.

- **Split dashboard v9:** use `split_dashboard.py` for canonical speaker crop/overlay and ASS dashboard animations; no separate browser-only rendering or arbitrary filters. Validate scene content, source/output time, original audio, v8 migration, actual FFmpeg pixels (upper dark/lower speaker), range previews and Playwright UI. Read `docs/SPLIT_DASHBOARD_V1.md` and `schemas/pausio-project-v9.schema.json`.

- **Editorial Motion v10:** No always-on split. Short upper-field product-like
  `floating_insight`, simulated `permission_mock`, local `code_inspector`,
  rare full-frame `metric_spotlight`; default is source face. Use
  `editorial_cards.py` as pure renderer feeding the SAME ASS/FFmpeg graph.
  Output-time scenes; typed `scene.template.*` in `ProjectTape` with strict v10
  schema, catalog-driven Studio/MCP inspector, no HTML-as-renderer.
  Never silently display unverified source data as fact or fabricated mock
  as real screenshot. Follow `docs/EDITORIAL_MOTION_SYSTEM_V1.md` and
  `docs/EDITORIAL_PASSWORD_VIDEO_PLAN.md` for this creator's test scenario.

## AI-native product contract (mandatory for all new work)

Pausio is the deterministic editor operated by a creator and by an external
AI director (ChatGPT/Claude) over MCP, not an ordinary editor with optional AI.
Every feature MUST have a paired human and agent workflow from design through
acceptance. Read [docs/UI_MCP_PARITY.md](docs/UI_MCP_PARITY.md) and
`.agents/skills/pausio-ui-mcp-parity/SKILL.md` before editing UI/MCP, media
rendering, commands, observations, assets or preparation jobs.

- Maintain an explicit capability matrix for each editor version. A feature
  is not done until UI, MCP, schema/reducer, renderer (when relevant), exact
  permissions and executable tests agree. Document human-only safety gates and
  any remaining gaps, never claim an untested chat integration is operational.
- All authoring operations must share a deterministic application service.
  Agent proposals are revision- and variant-bound, validated atomically, clearly
  reviewed in Studio in proposal-only mode. An explicit, volatile AI Director
  grant authorizes direct atomic draft edits, never final approval/export.
- Agent access is granted per selected take/variant. By explicit owner policy,
  local loopback Studio (`/workflow`) auto-enables the v3 full AI Director
  grant by default for the active unapproved variant until explicitly revoked
  (`Revoca` disables auto-grant for that variant until manually restarted).
  The v3 full AI Director action includes all bounded working capabilities:
  text, preparation, source/preview frame/audio observations, composition
  catalog and imports, edits and previews. No per-feature approval or renewal.
  Full grants use process lifetime and rolling hourly resource caps, with
  unchanged per-minute limits, local revocation, replacement, final approval
  and shutdown. Legacy restricted and proposal grants retain their independent
  permissions. Never share full source media.
- An explicit agent edit allowlist and test must classify every v11 command.
  Do not auto-expose future commands or permit the agent to grant itself
  authorization, final approval, arbitrary paths or network access.
- Every PR with a feature change must update the capability matrix, exact tool
  shape, the UI/MCP end-to-end tests, and current limitations.

## Studio and MCP architecture rule

Design every feature for both human Studio use and ChatGPT/Claude MCP use.
Document the shared application service, UI actions, minimal tool contract,
permissions, data/size budgets, tests and any deliberately deferred capability
in the PR. Keep one deterministic reducer and renderer. Prefer metadata,
verified proxies, bounded source/output samples and lightweight review previews.
Never send original media implicitly. Require explicit scoped consent for
private observations and human approval for final export. Test tool denial,
stale state, UI parity and actual client compatibility separately. A catalog
entry alone does not establish client support.


## Native Mac CI and composition parity

- Public Pausio CI stays hosted. Native gates run only via the private
  `daniele21/local-runner-infra` central-direct owner-reviewed request, on an
  exact same-repo current SHA. Never add public dispatch or self-hosted labels.
  The source-owned `.github/ci/local-test.sh` exercises synthetic media,
  FFmpeg/libass, real Playwright and native cache-only ASR. A missing cached
  model fails the native gate; do not report an unrun Mac gate as successful.
- Composition files use the private bounded session catalog. Human file picker
  and explicitly opted-in MCP base64 upload (512 KiB, declared provenance,
  4 attempts/minute) use the same validated importer. Never pass filename paths, network assets or raw filter expressions
  through MCP. Separate explicit consent grants the existing hash IDs/metadata; a further
  explicit grant permits new small assets, not reads of original labels or bytes. UI and MCP placement share the v11
  reducer, asset validation and rendering/mastering pipeline. Audio buses, fades,
  source offsets and silent video B-roll have typed portable payloads. Optional
  face-aware framing proposes a static bounded transform, never identity or
  dynamic tracking. Keep the matrix in
  docs/UI_MCP_PARITY.md and the executable tests in sync.

## Director-first UX gate

- In multi-take Studio use one primary Director card and one variant selector. Prefer a new-draft choice on the primary action instead of requiring a named variant beforehand. Show exact consent scope in plain language before activation; keep the primary action free of permission switches; proposal-only and technical controls stay in collapsed settings. New advanced tools must not add another primary panel.
- Negotiate frontend/backend compatibility from the running service, not static assets or MCP bridge catalog. Mixed-version requests fail closed with an actionable restart instruction. Test first-run and upgrade paths, responsive primary CTA visibility, and preservation of legacy/manual functionality.


## Word-aware speech edits

- Use the existing source-hash-bound MLX Whisper transcript cache, including
  real word timestamps, for both UI and authorized MCP observations and pause
  proposals. Keep alignment evidence separate from caption rendering.
- Protect complete real aligned words, conservatively protect entire partial
  or unaligned phrases and manual cues, and retain acoustic padding. Report
  ASR-guarded savings separately from raw VAD potential, including missing
  alignment and existing clip-boundary warnings. Never infer phoneme safety
  from timestamp metadata: listen around joins before choosing uncertain cuts.
- Preserve all v11 typed edit/replay semantics and text consent. Exercise real
  native ASR on synthetic speech in private Mac CI; user footage stays local.

## Silero disagreement review

- Report VAD/ASR disagreements with bounded source-time listening windows
  and score summaries. Reuse the same inference pass for all thresholds.
  Keep experimental word-boundary candidates separate from strict keep
  proposals, never silently weaken speech or caption protection.
- A low model score is not a calibrated probability of speech absence.
  Listen before choosing a boundary adjustment. Preserve incomplete
  alignment, existing caption words and manual cue spans. Use the existing
  scoped audio observation and typed draft edit tools from both clients.

## Social production planning

Use [the cross-format backlog](docs/SOCIAL_PRODUCTION_PLAN.md) for social production work.
Describe the Director read, plan, validate, edit and review path alongside the Studio action.
Check actual client arguments against the server catalog. Distinguish declared, exercised
and human-reviewed capabilities. Keep private benchmark inputs out of public fixtures.


### Native HyperFrames
- Load the [official HyperFrames skill adapted for Pausio](.agents/skills/hyperframes/SKILL.md)
  first, plus [registry](.agents/skills/hyperframes-registry/SKILL.md),
  [CLI](.agents/skills/hyperframes-cli/SKILL.md) and
  [media-use](.agents/skills/media-use/SKILL.md) as relevant. Use the registry
  before implementing new motion or title components. Original pinned Apache-2.0
  sources are archived in `third_party/hyperframes/`; only the local adapted
  skills/code are active. Never execute upstream telemetry, cloud, SFX,
  automatic installs or external network calls in the editor/agent workflow. Maintain the existing Pausio
  design system, local runtime, typed recipes, and UI/MCP parity.
- One canonical typed recipe catalog/compiler and one Studio job for both UI and MCP.
  Only bounded text, durations, theme and beat timings enter the compiler; never
  accept caller HTML/CSS/JS, URLs, paths, fonts or executable source.
- Provision the reviewed locked HyperFrames runtime and browser on Mac through
  the explicit operator or private exact-head CI procedure below; render offline;
  no runtime package installation/download through Studio/MCP. Require real
  browser check and silent verified PNG/MP4 before private asset ingestion.
  No reference-render fallback. Keep generation separate from typed timeline
  placement; final confirmation/export remain human-only.
- Maintain six-template native smoke, HTTP/MCP parity, and reviewed exact-head
  private Mac CI. See docs/HYPERFRAMES_TEMPLATES.md.

### HyperFrames runtime provisioning
Only the checked-in integrity lock in `tools/hyperframes-runtime/` and
`scripts/provision_hyperframes_runtime.py` may provision the native runtime.
Private exact-head owner-reviewed Mac CI may install it in its temporary job
directory (no lifecycle scripts, credentials, global packages or service
changes); Studio/MCP must never provision it or access the network. The owner
may explicitly run the same installer for a separate persistent Studio runtime.
Never alter the central runner trust policy to bypass native failures.

For editorial work use pausio-ai-director and docs/EDITORIAL_WORKFLOW.md. Preserve Studio/MCP parity, validate source ranges and resume decisions from the current variant. Keep private media and transcripts outside the repository.
