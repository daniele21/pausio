# Multi-take media foundation (increment 1)

> **Archiviato (2026-12-28, switch a v3).** Questo documento descrive il banco multi-take `/library` (varianti, grant per variante, comandi, evidence pack) e `pausio library open --variant`, rimosso quando Studio v3 è diventato l'unica UI su `/` (ADR «Switch to v3 at `/`» in [DECISIONS.md](DECISIONS.md)). Resta come storico delle decisioni e del formato dei dati; per il comportamento attuale vedi [PRODUCTION_TREE_PLAN.md](PRODUCTION_TREE_PLAN.md), [PRODUCTION_TREE_API.md](PRODUCTION_TREE_API.md) e [PRODUCTION_TREE_PARITY_CHECKLIST.md](PRODUCTION_TREE_PARITY_CHECKLIST.md). La libreria media privata (`media_library.py`, `pausio library create|add|prepare|clear-proxies`) resta ed è la base dei progetti v3; i montaggi v11 si convertono con `pausio migrate-v3`.

## Increment 1 — initial scope (historical)

Implements the first local CLI vertical slice of the Social production workflow: sessions, multi-take import, original identity, explicit proxy/ASR preparation, reusable local caches and isolated **single-source** Studio workspaces. This is not yet a multi-source editor, a new timeline format, automatic A/B assembly or a background-job system. The existing v10 project format, typed edits, approval, render pipeline and MCP permissions stay unchanged.

## Usage on the Mac

From an installed development checkout:

```sh
pausio library create rattle --title "Rattle - social"
pausio library add rattle ~/Movies/Rattle/*.mp4
pausio library show rattle
pausio library prepare rattle --profile 720p
# Apple Silicon, optional mlx-whisper installed and selected model already cached:
pausio library prepare rattle --transcribe --language it
# Full asset_id is in show output. Use the same asset in independent workspaces:
pausio library open rattle ASSET_SHA256 --variant angle-a
pausio library open rattle ASSET_SHA256 --variant angle-b
# Attach an explicitly chosen cached transcript to a workspace that has no transcript:
pausio library open rattle ASSET_SHA256 --variant angle-a --transcript-key CACHE_KEY
```

All commands are explicit local user actions; no new HTTP or MCP upload tool. To use a dedicated APFS SSD directory, add `--data-dir /Volumes/YourSSD/PausioLibrary` immediately after `library`. The chosen directory must be private (0700 on POSIX). Defaults: macOS `~/Library/Application Support/Pausio/media-library`; other systems `$XDG_DATA_HOME/pausio/media-library` (or `~/.local/share/pausio/media-library`).

`library add` streams a 1 MiB-at-a-time private staging file. Default maximum is 8 GiB **per take**, configurable via `--max-gib 1..64`. 256 MiB free-space reserve, up to 32 files per command, explicit partial batch results. No source path scanning. A failed/interrupted copy does not commit its take. Reissue the command to retry; partial byte-offset resume is **not implemented**. Files can be MP4/MOV/M4V/MKV/WebM with supported codecs, one video, up to one audio track, 4K pixel ceiling, rate <=120fps and duration <=2h; malformed/unsupported formats are rejected. Browser WebM without trustworthy duration may need user-controlled remux before import.

The registry uses SHA-256 identity globally across sessions. Originals remain private, immutable by Pausio and separately stored from derived assets. The source copy is verified before proxy/ASR/open operations. Duplicate imports share one stored original, although each ingestion streams its own staging file before its digest is known. Backups and originals are never evicted automatically.

Proxy profiles: 720p (up to 720 short / 1280 long side) and 360p, no upscaling or cropping, H.264/AAC MP4, autorotate display orientation, FFmpeg software encoding, no forced constant frame rate. The encoder/profile version is part of the cache key; actual media dimensions, streams and duration are probed on completion. Proxy integrity is verified on hit. Derived proxies are **browsing assets**, not a frame-accurate edit clock or inputs to final render. Studio playback and rendering still use the original until proxy timebase parity is validated and integrated.

`library path rattle ASSET_SHA256` returns the verified local original path. With `--proxy-key CACHE_KEY` or `--transcript-key CACHE_KEY`, it returns a verified derived path. No paths or transcript text are sent to any chat provider. `library clear-proxies` previews shared proxy cache count/bytes. Add `--confirm` to remove only proxies for *all* sessions; originals, edit projects and transcripts are untouched. They will be regenerated when requested.

ASR is optional, cached-weight-only on supported Apple Silicon, up to 30 minutes per take. Missing model or unavailable MLX returns a per-item error; proxy results stay committed. Transcript hash/cache key includes source SHA (in the namespace), model, language, local snapshot identifier, backend version and cache contract version. Existing local ASR engine produces real source-time segments/words, validated through Studio's existing private checkpoint validator; raw source paths stripped. No dependency added, no automatic downloads.

`library open` preloads a take into a dedicated private v10 Studio workspace using a same-filesystem hardlink (no extra media copy); it will fail on filesystems without hardlink support rather than silently copy. Use APFS on Mac. A workspace already bound to another source or reporting recovery failure is not replaced. One take can have multiple independent variant workspaces. Studio's delete-local-data button in such a workspace only removes that workspace's local link and state, **not the original managed by the library**. The user must approve an edited timeline before every final export as before.

## Data and trust boundaries

- SQLite schema v1: sessions, assets, takes (session membership), derived (asset, kind, cache key, size, SHA-256, metadata). Local only; separate from portable v10 edit commands. No absolute input paths persisted.
- Private root, 0700 directories, 0600 media/DB files, no root/child symlinks, fixed allowlisted file names and extensions, safe staging files, streaming hash, immutable originals. User-selected parent paths are the local OS-user trust boundary; not a sandbox against another same-user process.
- Explicit local CLI -> media library -> bounded FFprobe / FFmpeg or local MLX. No new HTTP route, remote tool, network or file-sharing capability. Studio remains loopback-only.
- SQLite immediate write transactions serialize ingestion/preparation. Media published atomically before row commit; after interrupted publish, an identical orphan original may be adopted on reimport (hash comparison). Stale staging files are removed under writer lock; unknown or original files never deleted automatically. Cache entries missing after crash regenerate. A batch publishes per-file, not all-or-nothing; failed items are reported.
- Fixed media input demuxer/protocol allowlist and subprocess timeouts, max dimensions/duration/tracks, bounded proxy output size, preflight space checks. Native decoders are not OS-sandboxed; use updated FFmpeg. Resource budget is local and serial, not Internet abuse protection.

## Milestones identified after increment 1 (see current status below)

1. Native Studio session browser and selectable proxy playback with original/derived clock mapping; validate rotated, VFR, offsets, HDR/color, seek alignment on real Samsung footage. Background queue with persisted state, cancellation/progress and resource throttling.
2. Versioned multi-source edit model (proposed v11): ordered output clips reference asset IDs and integer half-open source intervals; same canonical reducer, preserved v10 migration/history, clip-anchored captions and source/output mapping. Existing renderer normalized per clip before concat, final from verified originals.
3. Session-wide editorial comparison and independent multi-source A/B project timelines. Bounded and revision-checked atomic command batches; scoped MCP observation only after real client compatibility proof, explicit media/ASR consent and manual approval.
4. Audio loudness/denoise, local cache quota and safe reference-aware archival/removal, mobile durable capture and resumable transfer. Keep the existing roadmap's audio and agentic deliverables aligned.

## Increment 1 validation

Automated tests: generated distinct clips, actual FFmpeg proxy, rotate/no-audio, dedup across sessions, cache hit/corruption/failure, empty/unsupported/symlink/oversize/disk-full import, writer contention, CLI partial batch, source hash immutability, separate v10 workspaces + real commands/approval/recovery, mocked ASR cache and attach. Apple Silicon real MLX inference, audio listening, full VFR/seek parity, long real high-bitrate >2 GiB footage and Studio UI proxy integration remain to be tested. A synthetic valid MP4 padded with a free box above 2 GiB was imported successfully in a local Linux stress test; this exercises byte streaming, not long-recording decoder performance. No personal media or transcripts in Git.

## Increment 2/3 — session workbench and v11 montage

Launch `pausio studio`, then **Sessioni multi-take** from the editor, or open
`http://127.0.0.1:<studio-port>/library` on the same computer. `--library-dir`
selects the same dedicated private library root used by the CLI. Existing v10
workspaces are not changed. SQLite v1 registries migrate in place to v2 by
adding an `assemblies` table in one transaction.

1. Create/select a recording session and select the files to import (sequential, no file count limit).
   Browser uploads are streamed directly to the private registry, 1 MiB chunks,
   default **8 GiB per file**; duplicate originals share content-addressed storage.
   File progress is real transferred bytes; a failed take does not undo successful
   takes. Retry from the beginning after interruption (no resumable offsets yet).
2. Generate 360p or 720p proxies for individual takes or the next 32 missing
   takes. Jobs run off the HTTP thread, one costly library writer per SQLite
   registry; state polling remains available during encoding. Cached proxies are
   reusable across sessions and can be cleared with explicit library-wide consent.
3. Create independent variants (e.g. `angle-a`, `angle-b`), play a take, mark its
   source in/out (seconds displayed, integer ms stored) and add a clip. Proxy
   cursor marks are approximate; use original playback where browser codecs allow,
   and verify cuts visually/acoustically in the rendered preview. Repeated source
   intervals across clips and arbitrary clip order are supported.
4. Trim, move, remove, undo/redo; SQLite saves every accepted command before
   returning a snapshot. A separate revisioned project import/export retains
   redo history and validates all original source references, including inactive
   commands. Existing v10 JSON still opens only in the single-source editor.
5. Generate a 540×960 FFmpeg preview directly from originals. Confirm the
   montage explicitly, then export 1080×1920 MP4. Render output is staged,
   probed and published atomically; files are revision/fingerprint bound. A new
   edit invalidates approval and stale render access. Previous derived renders of
   the same kind/variant are reclaimed only after a successful new render.

### v11 scope and bounds

The existing `ProjectTape` history/cursor/revision code now dispatches a pure
multi-source reducer for `media.kind=multi-source`, with `clip.add` (stable ID,
validated source fingerprint, label/duration/audio clock), `clip.trim`,
`clip.move`, `clip.remove`, and `timeline.approve`. A clip's exact output-time
interval is derived by summing its predecessors. The shared `media.render`
compiler accepts a validated ordered original input/interval mapping: accurate
per-clip input seek, normalized portrait geometry with padding, 30 fps,
48 kHz stereo audio, silence for clips without audio when other clips have it,
then the same concat and output encoder. Maximum 24 clips, 10 minutes output,
100 ms minimum clip. No VFR frame-exact or HDR tone-mapping guarantee; cuts are
quantized to output frames; real phone A/V offset quality still needs review.
Proxy jobs are in-memory (derived cache is durable); after interruption retry.
At initial v11 delivery captions, graphics, music, v10 FX and MCP mutation endpoints were absent; see the parity increment below for current support.
Take evidence and explicit proposal import are described below. No raw file paths or media bytes in portable projects.
Studio is loopback-only, uses existing Host/Origin checks and bounded request
workers, and uses validated IDs for every media request. Original bytes are
hashed on initial playback/stat change and before/after final rendering.
The current native decoder is not sandboxed. The old editor's local-delete
button does not delete media library originals; cache cleanup only removes proxies.

## Increment 4 — take comparison and human-reviewed editorial handoff

In the session workbench, **Confronto delle registrazioni** measures the first
audio stream of each original, using FFmpeg EBU R128 integrated loudness (LUFS),
loudness range (LU), true peak (dBTP), RMS and intervals below −35 dB for at
least 450 ms. The latter is a signal-level heuristic, not VAD, speech-pause,
hesitation, background-noise or intelligibility detection. Peaks at or above
−1 dBTP indicate limited headroom, not proof of clipping. Unavailable
measurements are null. No normalization or time edits occur during analysis.
Source/video duration is the denominator of quiet percentage; a missing or
shorter audio stream is not automatically classified as silence.

Use **Trascrivi take** for timestamped local MLX Whisper segments (the default
large-v3-turbo model, selectable language, cached weights only). Apple Silicon
and locally installed model weights are required for new transcripts. Open an
individual transcript, jump to the original/proxy timestamp, and add a segment
to the active variant. ASR timestamps may be inaccurate and must be reviewed.
The jobs are sequential, asynchronous and bounded to 32 assets, 30 min each;
individual failures do not discard prior successes. Derived QC/transcripts
are content-hashed and retained across restarts and proxy cleanup. A running
job is not persistent; retry after interruption.

### Manual agent handoff

1. Select the takes in the comparison panel and optionally enable **Includi
   trascrizioni private**. Download the private local evidence JSON (up to
   32 assets, ~3 MiB compact JSON). With multiple cached records, the dossier
   uses the first present record per kind in cache-key order and identifies
   it by exact cache key; model and language are included for transcripts.
   Original video/audio binaries and absolute paths are not included.
2. Attach the JSON manually to your existing ChatGPT or Claude chat only if
   you intend to share that information. Ask for two editorial angles from
   evidence; do not treat signal-level measurements as speech-quality scores.
3. Create two variants, e.g. `angle-a` and `angle-b`, before exporting
   evidence, so the dossier includes their current revision. Ask the agent
   for a separate JSON file for each variant, in this format:

   ```json
   {
     "format": "pausio.montage-proposal",
     "schema_version": 1,
     "session": "example-session",
     "variant": "angle-a",
     "expected_revision": 0,
     "clips": [
       {"asset_id": "<64-character original SHA-256 from the dossier>", "start_ms": 200, "end_ms": 1800}
     ]
   }
   ```

4. Select the matching variant and import its proposal. The server validates
   session membership, revision, exact keys, integer source bounds and limits
   (1–24 clips, 100 ms each, max 10 min); preview does not edit anything.
   Apply only after inspecting the clip list. Application rechecks revision
   and verifies the referenced originals, then saves a single `clip.replace`
   event. Undo restores the previous clip list; redo restores the proposal.
   This does not auto-approve, render, export or publish.
5. Check the real FFmpeg preview, refine edits, and explicitly approve export.

No direct ChatGPT/Claude MCP integration, remote inference, or video semantics
has been added. See increment 5 below for opt-in audio mastering. The
agentic workflow is local-file-based and intentionally manual at the trust
boundary. ASR is integration-tested with a mock backend on Linux, not with
real MLX inference in hosted CI. Review real Apple Silicon results and listen
to cuts before relying on them for publication.

## Increment 5 — multi-take audio mastering

Select one variant, use **Mastering audio della variante**, enable mastering
and save settings. The default proposed social target is **−16 LUFS integrated
and −1.5 dBTP**, configurable, not a platform-mandated rule. Clip leveling is
enabled within the master; denoise is off unless explicitly selected.
Previously saved v11 edits remain unprocessed. Each variant has independent
settings. Gain on an audio clip (−18 to +12 whole dB) is a separate manual edit
and works even with mastering disabled. It is an offset relative to the
automatic clip correction, before the final mix normalization. No gain control
is applied to a video-only clip.

- A new master event is `audio.master.configure` with
  `enabled`, `level_clips`, `denoise` (`off` or `light`),
  `target_lufs` (integer −24 to −12), `true_peak_tenths`
  (integer −30 to −10; −15 means −1.5 dBTP).
  `clip.audio.gain` carries `clip_id`, `gain_db`.
  Both use optimistic revision, preserve history, invalidate prior approval,
  and are undoable/replayable. Clip gain follows trim/reorder by ID; replacing
  clips creates new IDs and resets their manual gain.
- Audio-only measurement decodes each selected original interval using the
  same seek/resampling chain as the final A/V renderer. It measures the
  selected clip after optional denoise, not the entire source take. Automatic
  correction is limited to ±12 dB; clips below −45 LUFS, unmeasurable audio
  and intervals shorter than 400 ms are not boosted by the clip-level rule.
  The original selection mix is also measured before corrections when they
  change it.
- Optional lightweight FFmpeg `afftdn` reduces stationary noise (6 dB
  reduction, fixed −45 dB noise floor); it cannot isolate competing speech,
  eliminate reverberation, or reconstruct clipped recordings. At 48 kHz,
  the measured 25 ms filter delay is compensated, with padded tail and
  source-bounded trimming, to avoid moving sound relative to picture.
  Recheck real speech/cut boundaries on Mac; no automatic fades.
- The mix after clip gains and denoise is measured with audio-only loudnorm
  pass 1 and rendered with measured pass 2 (linear requested, FFmpeg may
  use dynamic processing if needed). Global target boost also capped at
  12 dB, with internal 0.7 dB true-peak headroom for AAC overshoot.
  Very low/short unmeasurable mixes receive a conservative sample limiter
  without global boost, as does manual gain alone when mastering is off.
  Video is encoded only once; analysis does not allocate full-resolution
  video intermediates. Each analysis subprocess ≤180 s with shared 900 s
  audio-analysis budget; the existing renderer and decoded verification
  retain their separate timeouts. Original input hashes are verified.
- Preview (540×960) and export (1080×1920) use the same validated profile
  and per-clip source-time processing. The final AAC is decoded again for
  actual integrated loudness, true peak and range; status **target met**
  requires ±1 LU and actual decoded true peak at or below requested target.
  Unattainable or unmeasurable levels are warnings, not fake success.
  No audio means no audio track; video-only clips within an audible montage
  remain silent.
- Report includes original-selection audio-only mix, post-gain pre-master mix,
  per-clip automatic/manual gain, actual decoded output, processing method,
  warnings, and FFmpeg version. The report is local and revision/artifact-bound
  (atomic sidecar associated with concrete encoded file); corrupt or missing
  report is not shown and processed output is unavailable until regenerated.
  Superseded render/report pairs are cleared by successful replacement only.
  No raw media, private paths or reports are automatically shared.

Generate the real preview, listen for transitions and noise artifacts, refine
or disable processing and explicitly approve before exporting. A target
warning is not a recommendation to automatically increase gain. Audio-only
passes are rerun for export to use the exact same settings on verified sources;
a persistent mastering/job cache is a future optimization. Existing original
proxy player is deliberately unprocessed. Local FFmpeg filters are used, not
an ASR/AI voice quality classifier. No automatic MCP/mastering agent has been
added. Natural speech quality, long VFR/offset material and Safari/Apple
Silicon still require manual validation.

## Increment 6 — multimodal evidence package

In **Sessioni multi-take → Confronto delle registrazioni → Estratti per
l'analisi visiva e vocale**, choose a take and an original-time interval
(0.5–6 seconds). Add up to six distinct intervals, or use the beginning,
middle and end sampler (short takes collapse to distinct windows). The
monitor's selected source interval can prefill the form. There is no
automatic assumption that separate takes are synchronized or equivalent.

Choose each modality independently; all are unchecked by default:

- **Frames:** three real JPEGs per window at interior 1/6, 1/2, 5/6 source
  positions, max 540×960 bounding box / 256 KiB each, original framing.
- **Audio:** original (not mastered) 16 kHz mono PCM WAV, at most six seconds.
  The decoded sample count is explicitly bounded, including AAC seek rounding.
  A take without audio is reported as such, not replaced with synthetic silence.
- **Motion:** muted fast-start standard H.264 MP4, max 360×640 bounding box, 12 fps, ≤512 KiB
  per window. Reduced motion is useful for gestures, not frame-accurate
  motion/pacing measurements. Audio is never included in these videos.
- **Transcripts:** separately opt in to include the full cached transcription
  of each selected take. No ASR model download or new inference takes place.

After **Prepara estratti locali**, open individual images/audio/video to
review; then download the ZIP or the JSON and selected individual files.
The ZIP contains generated safe filenames, asset SHA-256, requested source
milliseconds, actual byte/digest and decoded audio duration/video frame
count, explicit component failures, existing QC, optional ASR, and the
variant revisions captured at preparation. It does not contain originals,
local paths or a new edit plan. A partially successful extraction is
identified; all-failed or corrupted originals fail closed. For ChatGPT/
Claude Chat, manually extract ZIP if needed and attach the JSON plus
only relevant media to a client that supports them. Ask for the existing
`pausio.montage-proposal` v1 format for each variant. Pausio validates
source identity and revision on proposal import; regenerate if revisions
have changed. Review, apply, preview and approve separately.

Security: a single in-memory package per Studio process (≤12 MiB archive;
individual bounded files plus the manifest, no durable cache; muted MP4
uses a short-lived private staging directory removed on success/failure), generated
as one existing serialized local job with at most six windows, source
membership and original hash before/after, local-only demuxer/protocol
whitelist, fixed flags, individual subprocess deadlines and a 240-second
cooperative preparation deadline checked between operations (large file
hash or in-flight subprocess may overrun). Only the owning session and
opaque package token can retrieve exact generated members; same-origin
guards and Studio header required. No arbitrary path/URL, no extraction
of untrusted ZIPs, no MCP read/write scope change, no network requests by
Pausio. Discard explicitly, replace with a new package or let it expire
after 15 minutes; downloaded files remain under the user's control.
This is sampling, not whole-video understanding, semantic scoring,
audio isolation, speaker tracking or proof of chat-client compatibility.

## Increment 7 and early review tools

Proxy, audio QC and transcription batches retain the latest ordered
request, progress and cache counts per session. Stop after the current
take, reopen the session and resume to verify and reuse completed work.
Removing the queue entry keeps files intact. One batch per session and
one active worker per Studio. Renders, uploads and evidence packages
remain outside durable recovery. No mid-file resume.

Generate a lightweight full review from the montage with the same cuts
and audio settings. Download the 360x640 MP4 locally before approval.
Use the separate Studio MCP controls to authorize selected evidence
frames and/or audio. See CHATGPT_EDITOR_TRIAL.md for scope and limits.

## Creator-first session workspace

The common route is now at the top of the session: import recordings, click
**Autorizza analisi · N video**, then return to the connected chat. One explicit
click authorizes only the current session's available recordings (1–32) for
15 minutes, including transcript reads, technical observations and bounded local
preparation. This is disclosed beside the action; merely opening the page,
choosing a session, playing a recording or selecting files grants nothing.
For larger or partial selections, use **Strumenti avanzati di analisi** and the
existing granular permissions. The same Studio grant endpoint enforces scope
and limits; no new API or remote consent path.

**Video** shows the recording list and one lightweight playback action per
recording (prefer 360p, otherwise an available proxy or original; source
identity and render semantics do not change). **Montaggio** reveals the existing
variant, source interval, proposal import, timeline and export controls.
Proxy management, detailed measurements, and manual evidence are progressively
disclosed. Any prepared evidence package appears above the workspace, with
independent, initially unchecked frame and audio sharing, local preview and
revocation. The chat needs to request preparation; this UI does not start
semantic inference, send original files or auto-approve a montage.

## Parity increment — AI Natural, subtitles and motion in Montaggio

Open a variant, add a clip, and use **Analizza pause** in its timeline row.
This uses the existing local audio-QC cache (-35 dB) and conservative AI
Natural pause policy, not semantic detection. The proposal shows excluded
and retained source ranges; listen first, then **Applica tagli**, or keep the
original. No change happens during analysis; Undo restores the original
clip and gain. Up to 24 clips; no-audio and >30-minute take analysis is
disabled. Start with one clip per take before splitting.

Expand **Sottotitoli** in the montage timeline. Transcribe missing audio
takes with local MLX Whisper (cached weights only), select the desired
verified transcript per take, then generate editable subtitle drafts.
Correct text/source timing, choose the built-in styles including Kinetic
and Word Focus, or customize font/size/position. Repeated takes share the
source caption text; trim/reorder remaps the display. Adding untranscribed
material requires generating again, explicitly replacing previous drafts.
Fonts depend on installed system fonts, and FFmpeg must support libass.

Expand **Video FX** for the six manual motion styles and dip-black
transitions between adjacent clips (>=1.2 s each). Edits or removal of
affected FX are required before incompatible timeline changes. Real
preview, 360p review and final render use the existing FFmpeg compiler;
captions are composed after camera motion. Audio mastering remains intact.

Not yet at full parity: automatic visual-effect suggestions, image/graphic
overlays, editorial scene templates, imported music/riser mixing and
multi-take MCP mutation tools. The single-source editor stays available.
No private media or model download is needed for synthetic QA; real
Apple Silicon transcription, phone footage and human audio/visual review
are separate acceptance gates.
