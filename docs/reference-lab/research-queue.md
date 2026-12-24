# Research queue — desk verification

Checked 2026-12-24 against the GitHub repository API (`license` field), the
repository READMEs and licence files, PyPI JSON metadata and the linked docs pages.
This is desk research only. Nothing was installed, benchmarked or run on Apple Silicon
as part of this pass, so latency is **unverified** for every entry. Footprint is given
only where a release or wheel size was published. Download size is not installed size.

AGENTS.md constraints that apply to every item: no vendoring of third-party
media/editor code and no distributing binaries or weights without documented licensing
approval. No implicit network, telemetry or auto-downloaded weights. One FFmpeg/libass
renderer. No mandatory Node/Remotion (see
[SOCIAL_COMPOSITION_COMPONENTS.md](../SOCIAL_COMPOSITION_COMPONENTS.md)).

## Summary

| Project | Licence (verified source) | Offline | Apple Silicon | Footprint stated | Fit for Pausio |
| --- | --- | --- | --- | --- | --- |
| Remotion skills | **No licence declared** (GitHub API returns none; repo root has no LICENSE file) | n/a (guidance text) | n/a | repo ~0.8 MB | Read for ideas only. Do not copy text |
| Remotion `@remotion/captions` | **Remotion License**: source-available, free for individuals, ≤3-employee companies and non-profits; company licence required above that; reselling derivatives disallowed | Runs in browser/Node/Bun | Unverified | Unverified | Concept reference only. Licence and Node runtime both conflict with constraints |
| libass | **ISC** (GitHub API) | Yes (local C library) | Already used via the FFmpeg/libass renderer; no new check done | Unverified | Already in the stack |
| FFmpeg filters | **LGPL-2.1+**, GPL-2+ if GPL parts are enabled (ffmpeg.org/legal.html) | Yes | Already used. A local Homebrew FFmpeg 9.1 lists `loudnorm`, `afftdn`, `arnndn`, `deesser`, `sidechaincompress`, `speechnorm`, `alimiter` | n/a | Already in the stack. Check the build flags of any shipped binary |
| DeepFilterNet | **MIT OR Apache-2.0**, code and model weights (README §License) | Yes after obtaining weights | Release `deep-filter-0.5.6-aarch64-apple-darwin` binary exists | binary 27.9 MB (v0.5.6) | Candidate. Latest release is 2023-08-31; PyPI pins numpy<2 |
| MediaPipe | **Apache-2.0** | Inference on device, **but Tasks APIs send usage metrics to Google** (README Privacy Notice) | macOS arm64 wheel (`mediapipe-1.5.0-…macosx_11_0_arm64.whl`) | wheel 18.0 MB, plus `.task` model files | Candidate only if metrics can be confirmed off. Otherwise conflicts with "no telemetry" |
| Auto-Editor | **Unlicense** (repo). README: release binaries "may be under various open source licenses" | Yes (CLI) | macOS 14+ arm64 wheel (`auto_editor-31.13.0-…macosx_14_0_arm64.whl`) | wheel 12.7 MB | Reference for audio/motion thresholds. Check the bundled binary licences first |
| WhisperX | **BSD-2-Clause** (repo). Depends on pyannote models with separate terms | Partial. Alignment models are fetched from torchaudio/Hugging Face. Diarization needs an HF token and model agreement | README: on macOS run with `--device cpu --compute_type int8` (no GPU path documented) | pure wheel 16.5 MB plus torch ~2.8 stack | Comparison benchmark only. Pausio already owns MLX Whisper ASR |
| Motion Canvas | **MIT** | Yes (local editor) | Unverified | Unverified. npm/TypeScript, renders frames in the browser | Concept reference. Node/browser runtime is not acceptable inside Pausio |
| Manim Community | **MIT** | Yes | No specific notes in docs. macOS needs `cairo` and `pkg-config` via Homebrew; LaTeX optional | wheel 0.7 MB plus dependencies (av, moderngl, manimpango…) | Concept reference for animation primitives |
| OpenTimelineIO | **Apache-2.0** | Yes | macOS arm64 wheels (e.g. `opentimelineio-0.18.1-cp310-…macosx_11_0_arm64.whl`) | wheel 1.3 MB | Candidate for optional interchange export. Never a second timeline source of truth |

## Per-project notes and open questions

### Remotion skills, caption grouping and libass

Plan question: *Can timed word groups and selective emphasis survive render and replay?*

- Remotion skills: <https://github.com/remotion-dev/skills>. The README describes
  Agent Skills installed with `npx remotion skills add` or `npx skills add`. Without a
  licence there is no right to copy or adapt the text. Summarise concepts in original
  words only.
- Caption grouping: <https://www.remotion.dev/docs/captions/create-tiktok-style-captions>.
  `createTikTokStyleCaptions()` in `@remotion/captions` (since v4.0.216) takes
  `captions` and `combineTokensWithinMilliseconds`, plus the optional
  `breakOnSilenceAfterMilliseconds` (since v4.0.514). It returns `pages`, each with
  `text`, `startMs`, `durationMs` and `tokens` (`text`, `fromMs`, `toMs`). The idea
  of time-windowed pages carrying absolute per-token times maps onto Pausio's
  integer-ms caption events. Re-implement it from the description, not from the code.
  Remotion licence: <https://github.com/remotion-dev/remotion/blob/main/LICENSE.md>.
- libass: <https://github.com/libass/libass>. The ISC licence applies; the README
  lists release 0.17.5 (2026-06-24) and says it is "mostly compatible with VSFilter".
  Per-word emphasis in ASS uses override tags. Whether Pausio's existing word-focus
  captions survive trim, remap and replay is a Pausio test question, **not verified
  here**.
- Still open: a pure segmentation function in the shape above, tested through
  `caption.*` replay after trims, with libass pixel checks. That is native CI work.

### FFmpeg filters and DeepFilterNet

Plan question: *Does processing improve intelligibility without pumping or clipped peaks?*

- FFmpeg: <https://ffmpeg.org/ffmpeg-filters.html>. The documentation has anchors for
  `loudnorm`, `afftdn`, `arnndn`, `deesser`, `sidechaincompress`, `speechnorm`,
  `alimiter`, `ass` and `subtitles`. Licence: <https://ffmpeg.org/legal.html> (LGPL
  unless built with `--enable-gpl` or `--enable-nonfree`). `arnndn` needs an external
  RNNoise model file, so its provenance would need review.
- Observed on the developer workstation's Homebrew `ffmpeg 9.1`: the filter list did
  **not** include `ass`/`subtitles`, so that build has no libass. This only matters
  for local experiments. The renderer requirement is covered by native CI.
- DeepFilterNet: <https://github.com/Rikorose/DeepFilterNet>. Dual MIT/Apache-2.0
  for code and model weights. The README says Linux, macOS and Windows are supported
  and training is tested only on Linux. A LADSPA plugin is available. Latest GitHub
  release: v0.5.6 (2023-08-31), with an `aarch64-apple-darwin` binary of 27.9 MB.
  The PyPI `deepfilternet` 0.5.6 also dates from 2023 and requires `numpy<2` and a
  separate torch install.
- Still open: whether denoise improves intelligibility without artifacts. That needs
  `L`-level A/B on Pausio-owned sources against FFmpeg `afftdn` and an untouched
  baseline. Loudness is measured after mastering.

### MediaPipe, Auto-Editor and WhisperX

Plan question: *Which crop or timing failures remain after native analysis?*

- MediaPipe: <https://github.com/google-ai-edge/mediapipe>. Apache-2.0. The setup
  page (<https://developers.google.com/edge/mediapipe/solutions/setup_python>) lists
  macOS arm64 only, Python 3.9–3.14. Models load as `.task` files that must be
  provided. **The README Privacy Notice says Tasks APIs send performance and usage
  metrics to Google.** That is a blocker for Pausio's no-telemetry rule until an
  opt-out is verified.
- Auto-Editor: <https://github.com/WyattBlue/auto-editor>. Repository under
  Unlicense. It cuts by audio loudness and by motion thresholds
  (`--edit audio:threshold=…`, `--edit motion:threshold=…`). This is the kind of
  speech-derived cutting Pausio refuses to apply without review, so its role is
  reference and comparison only.
- WhisperX: <https://github.com/m-bain/whisperX>. BSD-2-Clause. It uses wav2vec2
  forced alignment for word timestamps and pyannote diarization, which needs a
  Hugging Face token and agreement to the model's terms. Default alignment models
  cover en, fr, de, es and it. PyPI 3.8.6 requires Python <3.14 and torch~=2.8.0.
  Pausio policy forbids implicit weight downloads, so any comparison must use
  pre-cached models with explicit opt-in.
- Still open: compare word-boundary error and crop failures with the existing MLX
  Whisper word timestamps and the face analysis, on synthetic or owned media.

### Motion Canvas, Manim and OpenTimelineIO

Plan question: *Which animation and timeline concepts fit existing typed commands?*

- Motion Canvas: <https://github.com/motion-canvas/motion-canvas>. MIT. TypeScript
  monorepo with an editor that previews in real time. The rendering docs
  (<https://motioncanvas.io/docs/rendering>) say it saves each frame as an image and
  "depends on the capabilities of your browser". FFmpeg conversion is up to the user.
  Last push 2026-07-02, which suggests slower maintenance than the other projects
  (not assessed further).
- Manim Community: <https://github.com/ManimCommunity/manim>. MIT. PyPI 0.22.1
  requires Python ≥3.11. Install docs
  (<https://docs.manim.community/en/stable/installation/uv.html>) list
  `cairo` + `pkg-config` on macOS, with LaTeX optional.
- OpenTimelineIO: <https://github.com/AcademySoftwareFoundation/OpenTimelineIO>.
  Apache-2.0. C++ core with Python bindings (3.9–3.15 per README) and macOS arm64
  wheels. Adapters for other formats are separate plugins.
- Still open: map concepts such as eased keyframes, holds, clips, gaps and rational
  time onto existing `video.transform.*`, `scene.template.*` and integer-ms
  half-open intervals. Any OTIO export must be lossy-documented and one-way unless an
  ADR says otherwise.

## Licence compatibility summary

- **Permissive and usable as a dependency after normal approval:** libass (ISC),
  DeepFilterNet (MIT/Apache-2.0, including weights), MediaPipe (Apache-2.0, but see
  telemetry), Auto-Editor (Unlicense source; check its binaries), WhisperX
  (BSD-2-Clause; pyannote model terms are separate), Motion Canvas (MIT), Manim
  (MIT), OpenTimelineIO (Apache-2.0).
- **Conditional:** FFmpeg is LGPL or GPL depending on build flags. Distributing a
  binary needs compliance steps.
- **Not reusable as code or text:** Remotion (Remotion License, source-available with
  company tiers) and Remotion skills (no licence declared).
- Approval is still required under AGENTS.md before vendoring any of these or
  shipping their binaries or weights.
