# Portable Pausio editing project (.pausio.json)

## Source of truth

**Every editing action is a typed instruction.** The UI never directly owns the final timeline. The pure Python reducer `src/pausio/project_commands.py` validates/replays an ordered command tape and derives the same `EditPlan` used by FFmpeg.

The current format is `pausio.project`, `schema_version: 10` and is documented by [JSON Schema v10](../schemas/pausio-project-v10.schema.json). v9 is also readable through [JSON Schema v9](../schemas/pausio-project-v9.schema.json). Previous v8 and v7 projects remain importable; their schemas are [v8](../schemas/pausio-project-v8.schema.json) and [v7](../schemas/pausio-project-v7.schema.json). v6 remains readable through [JSON Schema v6](../schemas/pausio-project-v6.schema.json). v5 remains readable through [JSON Schema v5](../schemas/pausio-project-v5.schema.json). v4 remains readable through [JSON Schema v4](../schemas/pausio-project-v4.schema.json). v3 remains readable using [JSON Schema v3](../schemas/pausio-project-v3.schema.json). v2 remains readable using [JSON Schema v2](../schemas/pausio-project-v2.schema.json). **Existing v1 files remain readable** using a strict migration (all commands preserved; history cursor placed at the end). V1 schema: [JSON Schema v1](../schemas/pausio-project-v1.schema.json). JSON Schema checks the *shape*; the reducer additionally checks ordering, interval overlap, valid IDs, existing targets, media duration bounds and command history semantics.

## Example

Below is explanatory sample data, **not a file for importing against your own video** (the SHA-256 must match the exact imported source).

```json
{
  "format": "pausio.project",
  "schema_version": 10,
  "media": {
    "filename": "ripresa.mp4",
    "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "duration_ms": 10000,
    "has_audio": true
  },
  "commands": [
    {
      "id": "11111111111111111111111111111111",
      "type": "analysis.propose",
      "payload": {
        "engine": "ffmpeg.silencedetect",
        "policy": "ai-natural",
        "noise_db": -35,
        "segments": [
          {"id": "22222222222222222222222222222222", "start_ms": 0, "end_ms": 2300},
          {"id": "33333333333333333333333333333333", "start_ms": 3900, "end_ms": 10000}
        ]
      }
    },
    {
      "id": "44444444444444444444444444444444",
      "type": "segment.update",
      "payload": {
        "segment_id": "22222222222222222222222222222222",
        "start_ms": 0,
        "end_ms": 2400
      }
    },
    {
      "id": "55555555555555555555555555555555",
      "type": "timeline.approve",
      "payload": {}
    }
  ],
  "history_cursor": 3,
  "revision": 3
}
```

This reproduces a final kept timeline of `[0,2400)` and `[3900,10000)`, with explicit human approval. The example has three total events, all applied; `history_cursor` is 3. No ASR rerun is necessary because the proposal is recorded as concrete source-time intervals.

## Command vocabulary v1

| Type | Parameters | Effect |
| --- | --- | --- |
| `analysis.propose` | exact KEEP segments with stable IDs; analysis engine/policy/threshold | stores original suggestion, initializes a new editable timeline |
| `segment.update` | `segment_id`, `start_ms`, `end_ms` | trims/extends one identified segment |
| `segment.remove` | `segment_id` | excludes an entire retained region (cannot remove the final one) |
| `segment.insert` | a stable-ID segment (created by server) | recovers a removed range |
| `timeline.restore_suggestion` | none | restores the last AI proposal |
| `timeline.keep_all` | none | retains the original video without cuts |
| `timeline.approve` | none | explicit editorial approval; required for render |
| `timeline.replace` | complete identified KEEP list | backward-compatible legacy plan replace; discouraged for new UI controls |
| `caption.set` | `style`, source-time `cues` with stable IDs, text and start/end ms | creates subtitle track from ASR |
| `caption.correct` | `caption_id`, `text` | corrects one caption without rerunning transcription |
| `caption.retime` | `caption_id`, `start_ms`, `end_ms` (integer source milliseconds) | changes one subtitle's timing; reducer rejects overlaps, inverted times and out-of-bounds changes; invalidates approval |
| `caption.style` | `style` = `social`, `minimal` or `boxed` | legacy preset change |
| `caption.configure` | exact validated `config` with preset, X/Y percentages, font family, font size, RGB colors, outline and background | persists custom or named style consistently for browser preview and FFmpeg output |
| `caption.clear` | no payload | removes subtitle track |

IDs are 32-character lowercase hex identifiers. Times are integer milliseconds on the **original source timeline**, not output timestamps. Keep regions are half-open [start_ms, end_ms), sorted, non-overlapping and within media duration. Source paths, video bytes, model weights and **raw ASR transcripts** are excluded. Reviewed caption cues (stable ID, timestamps, text) are intentionally persisted as typed v2 project commands: they affect exported video, and allow playback without rerunning transcription.

Only timeline-changing commands reset approval; an imported approved timeline stays logically approved **only after matching the exact source fingerprint**. Rendering an imported project still requires explicitly clicking Export and validating the final output.

## Undo, Redo and revisions in v2

- `commands` contains the **complete ordered history**, including any future events that can be redone. `history_cursor` is the number of currently applied events, from 0 through `len(commands)`.
- `revision` is a **monotonic concurrency token**, incremented by every accepted edit, Undo and Redo. It is not necessarily equal to the number of events. All API commands must carry the current revision; stale callers receive HTTP 409.
- The UI sends explicit `history.undo` and `history.redo` operations to `POST /api/command` with an empty payload. These **move the cursor**, while preserving the original immutable events. Undo/Redo is therefore structured and reversible, and the current position survives project export/import.
- A new editing event after Undo truncates the inactive Redo tail before appending the new event. Old event IDs stay stable; new events get new IDs. Rendering always uses the replayed **active prefix**, never the inactive tail.
- An explicit `timeline.approve` event may be undone/redone along with the edit history. Edits made after Undo invalidate prior approval as usual.
- Import validates both the active prefix **and the complete redo tail**; unknown or corrupted instructions are rejected even when currently undone.
- V1 imports are upgraded to V2 in memory; exporting always writes V2, preserving original event IDs and instructions.

## API and UI flow

1. Import the video (existing `POST /api/import`).
2. Perform analysis or edit with a specific UI action (new `POST /api/command`, shape below).
3. Save the project via **Esporta progetto**: `GET /api/project/export` returns `.pausio.json`.
4. Later import the **same video** into Pausio Studio, then choose **Importa progetto** (new `POST /api/project/import`).
5. Pausio validates format/version, SHA-256 of original media and every command. On full success it atomically replaces the derived plan; otherwise the current session remains unchanged.

```json
{
  "revision": 2,
  "type": "segment.update",
  "payload": {
    "segment_id": "22222222222222222222222222222222",
    "start_ms": 100,
    "end_ms": 2100
  }
}
```

The server assigns a unique event ID, validates the requested revision against the monotonic project revision, and responds with a fresh authoritative snapshot. Stale revisions fail with HTTP 409 (optimistic concurrency); malformed commands fail with HTTP 400. The Studio UI never sends a generic "overwrite the entire JSON" for single-range edits.

The legacy `POST /api/plan` continues to work for compatibility, but explicitly creates a `timeline.replace` instruction.

## Local autosave versus the portable project

Pausio Studio also maintains a **private, automatically saved local session** for crash/restart recovery. This is distinct from the portable document: the local workspace retains a copy of the imported video and an atomic JSON checkpoint, plus one previous checkpoint for fallback. Closing the server does not erase this directory. Default paths: macOS `~/Library/Application Support/Pausio/Studio`; Linux `~/.local/share/pausio/studio` (or XDG_DATA_HOME). Use `pausio studio --data-dir <directory>` to choose another folder.

The session is locked to a single running Studio process; file/directory permissions on POSIX are 0600/0700. If the latest checkpoint is damaged, Studio attempts to recover the previous valid one without discarding media. The UI allows **Elimina dati locali** to remove stored media and project/checkpoints. **Raw ASR transcript data is stored ONLY in the private local session checkpoint (format `pausio.local-session`, schema v2), together with a SHA-256 association to the imported media. Legacy local-session v1 files still recover without a transcript. The exported portable `.pausio.json` never includes raw ASR.** The reviewed caption instructions persist and recover without rerunning Pausio ASR. The exported `.pausio.json` never embeds the video.

## Portability and safety

- **The video is NOT embedded.** Bring the original media separately; Pausio compares its streaming-computed SHA-256. Filename alone never authorizes binding.
- **Import is data-only.** Unknown or future commands/schema versions are rejected, never executed as code.
- No absolute source paths or external URLs are stored; the same project can be reopened on a different computer when paired with the identical video bytes.
- Replay is deterministic and independent of the AI model: no rerunning ClosedRoom, Whisper or FFmpeg silence detection for existing suggestions.
- V1 contains timeline edit instructions only. Portable project V2 stores reviewed caption text/timing/styles including the allowlisted `font_family` in `caption.configure`, but no raw ASR, font assets or packaged exports. For older v2 `caption.configure` payloads where `font_family` is absent, replay deterministically inserts `Arial` without changing prior serialized commands. Private autosave V2 is a different format and additionally retains the ASR transcript. Each future *output-affecting* UI feature MUST add a typed, versioned operation with migration, import/export tests and a deterministic render/preview mapping.
- Export codec/profile in this release is still fixed by Pausio's renderer (1080x1920 H.264/AAC). Before adding export settings, record them as typed instructions rather than untracked UI-only state.
- No timeline-changing instruction can bypass explicit approval. A malformed or different-video project cannot partially mutate the active session.

## Quality gates

- Round-trip: `parse(serialize(project))` produces identical command history and derived plan.
- Replaying on the exact same media reproduces segment IDs, timing and approval without ASR or analysis.
- Invalid interval, stale revision, unknown type, unsupported version and source hash mismatch are rejected.
- Media/edit plan immutable unless a valid command is committed; no partial writes.
- CI covers pure replay and HTTP import/export. Real A56 and full browser QA remain separate acceptance gates.

## Next evolution

Extend structured effects (captions, crop, color, audio), selection tools, AI/prompt edits (as a proposal that emits the **same typed commands**), batch operations and optional interchange exporters (e.g. OpenTimelineIO / CapCut). Preserve the canonical Pausio command model as source of truth rather than making CapCut drafts the database.

## Comandi audio FX (estensione dello schema v2)

`audio.add` contiene `clip: {id, asset_sha256, filename, start_ms, duration_ms, gain_db}`; `audio.update` contiene `{clip_id, start_ms, gain_db}`; `audio.remove` contiene `{clip_id}`. Massimo 16 effetti, durata di ogni asset fino a 180000 ms, gain da -36 a +12 dB. `start_ms` è nella timeline **montata**, non nei timestamp del sorgente; effetti oltre l'output sono ignorati/troncati nel render. Il JSON conserva hash e istruzioni, non audio binario né path arbitrari.


## Mixer tracce (compatibile con schema v2)

`audio.mixer.configure` definisce in maniera atomica `voice_gain_db` (integer -36..12), `voice_muted` (boolean), `fx_gain_db` (integer -36..12), `fx_muted` (boolean). Il default implicito per i progetti vecchi è `{ "voice_gain_db": 0, "voice_muted": false, "fx_gain_db": 0, "fx_muted": false }`.

`audio.clip.mix` contiene `{ "clip_id": <id>, "gain_db": <int -36..12>, "muted": <bool> }`. I nuovi reducer preservano i vecchi `audio.add/update` privi del campo `muted`; questo attributo è opzionale e sottintende `false` finché l'utente non modifica il mute di una clip. Tutti i livelli e i mute sono event-sourced: Undo/Redo, export/import e renderer FFmpeg usano gli stessi valori. Il mix applica `voice_gain_db` alla traccia originale, `fx_gain_db + clip.gain_db` a ciascun FX e usa volume zero per i bus/FX silenziati, con limiter in uscita.

## Visual FX events — project v3

A single native event family adds bounded, source-anchored punch and progressive zoom transforms: `video.transform.add`, `video.transform.update`, `video.transform.remove`. Each effect carries a 32-character ID, KEEP segment ID, `start_ms`, `end_ms` in **original source time**, `kind` (`punch` or `slow_push`), integer percent `start_scale_pct` and `end_scale_pct` in [100,130], and `anchor_x_pct`/`anchor_y_pct` in [0,100]. Minimum duration 250 ms, maximum 60 s, total maximum 18 effects. Overlap in one KEEP segment is rejected. Trimming/removing a KEEP span that would orphan an effect fails explicitly: remove/rework the effect first rather than silently shifting it into another phrase. Undo, Redo, JSON export/reimport and media SHA verification use the canonical v3 tape. v1/v2/v3 are accepted and exported as v4 without rewriting their historical events. Renderer/GUI support is tracked separately and must be present before declaring the feature usable.

## Motion extension — project v4

\`ease_push\` smoothly interpolates the same bounded start/end zoom using a cubic smoothstep, while \`ratchet\` applies exactly three discrete scale steps with no flashing or camera shake. Both are source-anchored \`video.transform.*\` events with the existing integer source timestamps, IDs and crop anchors, restricted to the source KEEP region and 1.00–1.30× zoom. v1/v2/v3 projects import, and exports write v4 without changing historical event IDs. Independent arbitrary user-created keyframe tracks are still deferred.

## Visual cut transitions — project v4

A **dip to black** is an explicit `video.transition.add`, `video.transition.update` or `video.transition.remove` event, separate from per-segment zoom transforms. Each event requires `id`, `left_segment_id`, `right_segment_id`, `kind: dip_black`, and integer `duration_ms` 200..600. Both referenced KEEP segments must exist and be adjacent in the **same source-time project**; each is at least 1,200ms long. Duplicate boundary events, orphaned segments, overly dense adjacent ramps and unknown properties are rejected at command replay/import. FFmpeg fades picture only, half on each side, with **no overlapping frames, unchanged source-audio concat and unchanged output duration**. This is not an `xfade`/cross-dissolve. Changes to existing segment bounds that would invalidate a transition must be resolved before editing the cut (no silent retarget).

Schema [v4](../schemas/pausio-project-v4.schema.json) combines the additional transitions with bounded `ease_push` and `ratchet`; legacy v1/v2/v3 projects import and export as v4. Human-reviewed custom zoom suggestions and optional stable-face proposals become exported video changes **only** after one of the canonical typed `video.transform.*` commands is accepted.

## Source-bound animated graphic cards — project v5

`graphic.overlay.add`, `graphic.overlay.update` and `graphic.overlay.remove` are first-class commands. Add/update payloads contain a full validated `graphic` with a stable 32-hex `id`, a retained `segment_id`, source `start_ms/end_ms` (400–12,000ms, entirely inside the segment), a single-line `text` (1–100 characters), `kind` (headline/stat/code/tip), `animation` (fade/pop/slide), integer `x_pct` (15–85), `y_pct` (8–62), `font_size` (36–104), and uppercase `color` (#RRGGBB). Remove payload is `{graphic_id}`. Maximum 12 cards per project; invalid/orphaned references are rejected during replay, before project mutation. Imported v1–v4 projects remain readable; exports write v5.

The deterministic ASS composer maps source times through KEEP cuts and applies fixed effect templates **after** camera motion; user/project data never becomes arbitrary FFmpeg syntax, JS, HTML or remote URLs. Overlay text is escaped. Preview and final render share this composition. Source videos/transcripts are never embedded in portable projects. User acceptance remains required for export; overlays invalidate prior approval.

## Camera motion extensions — portable v5

`video.transform.*` now also accepts `pulse` (1x → bounded zoom peak → 1x, 25% rise, 40% hold, 35% release, >=900ms) and `sweep` (eased zoom combined with a smooth pan from center to creator-defined anchor, >=1300ms). Both retain the exact v5 shape of existing video transforms, with `start_scale_pct=100`, bounded integer source timestamps, endpoint zoom in 100..130, and anchor X/Y in 0..100. They remain KEEP-anchored, Undo/Redo-safe, and pass through the same preview/export FFmpeg graph as all other camera movement; not untracked browser animations.

## Verified word-focus captions — portable v6

`caption.set` may include `words` per cue, each with exact original-source `text`, `start_ms`, `end_ms` from a real word-aligned ASR segment. There are 1–12 ordered, non-overlapping, in-bounds word intervals per cue; the normalized joined words must equal the reviewed cue text. The `word_focus` preset displays the full cue normally and highlights the exact verified word only during its original interval. Cut remapping discards clipped/missing words rather than showing text from a removed pause. When a creator retimes a cue, or corrects it with the legacy `caption.correct {caption_id, text}` payload, its word alignment is explicitly invalidated (no invented timestamps); selecting `word_focus` then falls back to plain phrase display for that cue. With the optional `keep_word_timing: true` (sent by Studio), a correction whose tokens all map 1:1 (same word, spelling fix, deletion) keeps the verified clocks of those words; inserts/merges/splits still invalidate the cue. V1–V5 projects are readable; export writes v6.

## Local image PIP/B-roll — portable v7

Native events `image.overlay.add`, `image.overlay.update`, `image.overlay.remove` keep SHA-256 (not image bytes, paths or remote URLs), safe filename, unique ID, output-time `start_ms/duration_ms` (400–12,000ms), `x_pct/y_pct` (0–100) and `width_pct` (20–70). Maximum four simultaneous project image events, all validated against output duration. The local Studio upload accepts only PNG/JPG/WebP files up to 12MB and 12MP, restricted codecs validated by FFprobe; copied to a private hashed workspace path with mode 0600. Reimport the *identical bytes* on a new device to resolve a missing asset. Undo/Redo and the same FFmpeg composite are used for preview/final export; screenshots appear after zoom/crop but under captions and animated text. A future milestone adds video B-roll, animation/keyframe envelopes, thumbnail library and direct asset relinking UI. V1–V6 projects remain readable; exporting writes v7.

## Scene grafiche a schermo intero — progetto v8

Le istruzioni `scene.template.add/update/remove` salvano un `scene` con `id`, `template` (`stat_reveal`/`permission_dialog`/`code_highlight`), `start_ms` **del video montato**, `duration_ms` 2500..12000, `accent` (mint/orange) e un `content` strettamente validato. Un massimo di nove scene non sovrapposte. La rimozione usa `scene_id`. Le scene coprono visivamente il footage, ma mantengono la voce e il mix audio; i sottotitoli sono sul livello superiore. Nessun input di script, HTML o filtro FFmpeg.

Il progetto portabile passa a v8; v1–v7 sono importabili senza riscrivere gli eventi storici. Ogni modifica invalida l'approvazione e la preview; trasporti/import media e asset restano separati da questo documento. Implementazione e MCP [SCENE_TEMPLATES_V1.md](SCENE_TEMPLATES_V1.md).

## Dashboard split-screen — progetto v9

Il formato portabile v9 amplia gli eventi `scene.template.add/update/remove` con
`dashboard_split`: il creator resta sotto e una dashboard animata occupa la
fascia alta. `presenter_height_pct` 35–55, `presenter_anchor_pct` 20–80 e
`progress_pct` 0–100; tempo **output** e parlato originale invariato.
I progetti precedenti v1–v8 sono importati dal codice v9. [Guida](SPLIT_DASHBOARD_V1.md).


## Composizione editoriale modulare — v10

Nuovi modelli `floating_insight`, `permission_mock`, `code_inspector`,
`metric_spotlight`, con durate per-template da 900 ms a 7 s. I template precedenti
mantengono campi/durata/rendere originari. Eventi `scene.template.*` invariati;
la scena dichiara `template` e il catalogo restituisce anche `layout`,
`min_duration_ms`, `max_duration_ms` e `recommended_duration_ms`.
Restano massimo 16 eventi non sovrapposti; nelle lacune non è renderizzata
alcuna grafica: la ripresa originale è visibile. Nessuna nuova API d'inferenza
o un secondo renderer. [Contratto visual](EDITORIAL_MOTION_SYSTEM_V1.md).

## v11: ordered multi-source montage

The [v11 schema](../schemas/pausio-project-v11.schema.json) is a separate mode of
`ProjectTape` with `media: {"kind":"multi-source"}`. `clip.add` carries
`{clip_id, source:{filename,sha256,duration_ms,has_audio}, start_ms,end_ms}`;
`clip.trim` carries `{clip_id,start_ms,end_ms}`; `clip.move` carries
`{clip_id,index}` (zero-based destination); `clip.remove` carries `{clip_id}`;
`timeline.approve` carries `{}`. All intervals are half-open, on the referenced
original's clock. Clip order, not source time, controls output order; repeats
and source overlaps across different clips are allowed. IDs, bounds, limits,
revision and inactive redo tail are validated. Every output edit invalidates
approval. Source metadata and bytes are verified against the chosen session on
project import and render. v1–v10 import/export behavior is unchanged; v11 must
be opened from the session workspace. The initial v11 delivery did not interpret v10 effects/captions; additive parity events are described below. Maximum 24 clips and 10 minutes output in this first slice.

`clip.replace` (additive v11 event) carries `{"clips":[...]}` where each
entry has the same exact fields as `clip.add`, with fresh clip IDs.
It replaces the complete ordered list in a single event and invalidates
approval. Replay still checks metadata consistency against previous events,
including the inactive redo tail. A file-based `pausio.montage-proposal` v1
is not itself a ProjectTape; Studio validates its expected revision, source
IDs and intervals, previews the result read-only, then constructs this
event from registry metadata only after explicit Apply. Old v11 files remain
readable; older v11 editors reject the new event rather than misrendering it.
Raw evidence and transcripts remain outside portable projects.


### v11 audio events (additive)

`audio.master.configure` stores a complete, validated per-variant profile:
`enabled` and `level_clips` booleans, `denoise` enum `off|light`,
`target_lufs` integer −24..−12, `true_peak_tenths` integer −30..−10.
Default without events: disabled, level clips true, denoise off, −16 LUFS,
−15 tenths dBTP. `clip.audio.gain` stores `clip_id` and integer `gain_db`
−18..12; requires an active audio-bearing clip. Gain follows clip ID
on trim/move, disappears on remove/replace, and returns on undo.
Both edits invalidate approval and old revisions. Replay is pure; measured
gain/loudnorm statistics are calculated from original source intervals by
the local renderer, not from untrusted portable commands. Actual render
reports are private derived artifacts, not portable project state.
Older v11 readers reject unknown audio events; previous v11 projects remain
valid and untouched unless a mastering/gain command is explicitly applied.

### v11 parity increment: pause splits, source captions, video FX

Additive v11 events preserve old v11 and v1–v10 documents; older builds
reject unfamiliar commands rather than silently dropping edits.

- `clip.split`: `{clip_id, parts:[{clip_id,start_ms,end_ms},...]}`.
  Ordered disjoint subsets of the target clip, with fresh IDs, minimum
  100 ms and existing limits. Inherits the source reference and manual
  gain. One event replaces only the selected clip, retaining the rest
  of the montage. A local `pause-analysis` job uses verified cached
  audio-QC intervals and AI Natural; its revision-bound proposal is
  read-only until applied. Energy evidence is not speech recognition.
- `caption.sources.set`: `{style,sources:[{sha256,cues:[...]}]}`.
  Cues use the existing v10 source-millisecond caption validator and
  globally unique IDs. At most 500 across sources. Studio generates the
  concrete editable cues from explicitly selected, verified cached ASR
  records. No ASR model or cache key is required to replay the project.
  `caption.correct/retime/style/configure/clear` reuse v10 payloads.
  A cue is shared by repeated uses of the same original; per-occurrence
  output mapping intersects each KEEP independently. New trims/moves
  do not need a new transcription. Generate again (with confirmation)
  to include previously unused portions/takes. Retiming a cue drops its
  word alignment. `caption.correct {caption_id, text}` (legacy payload)
  drops it too, unchanged for replay compatibility. With the optional
  strict boolean `keep_word_timing: true` (v10 and v11) a correction keeps
  verified word clocks only when every new token maps 1:1 to an old timed
  token (equal or same-length rewrite; deletions allowed); otherwise the
  cue becomes untimed (see DECISIONS.md, #64).
- `caption.emphasis.set` `{caption_id, word_indexes}` sets the cue's
  key-term emphasis: 0–4 distinct 0-based indexes of whitespace-split
  cue words (`[]` clears). Stored as sorted `emphasis` on the source cue
  (optional in `caption.sources.set` cues, rejected in v10 `caption.set`),
  re-mapped through corrections and cuts, rendered as a fixed key colour
  (animated only from verified word clocks). See UI_MCP_PARITY.md.
- `caption.split` `{caption_id, at_word, new_caption_id[, split_ms]}` and
  `caption.merge` `{caption_id, next_caption_id}` regroup source cues
  (SP-02). Split keeps verified word clocks on both sides (instant = next
  word start, or `split_ms` within that silence); an untimed cue requires
  `split_ms` (each part >= 100 ms) and stays untimed. Merge joins the next
  cue of the same take, keeps words only if both are verified, rejects > 12
  tokens/timed words or > 4 emphasized words. Emphasis re-maps. v11 only
  (v10 rejects both). See UI_MCP_PARITY.md.
- `style.profile.apply` `{profile_id, version, overrides, resolved}`
  (SP-03, v11 only) stores a brand/style profile: id, version, the
  bounded flat overrides and the complete resolved tokens (palette, type,
  caption, safe_area, graphics, layout, motion, density, audio). Replay
  validates `resolved` and its agreement with `overrides` and never reads
  the built-in registry. It sets `caption_config` to a `custom` config
  with the opt-in keys `behavior`, `emphasis_color`, `font_weight` (also
  accepted by `caption.configure` with preset `custom`; absent = legacy
  rendering) and the card typography/backdrop/fade the renderer uses.
  Later caption commands replace the caption part (last writer wins).
  See `style_profiles.py` and DECISIONS.md (SP-03).
  Optional `graphics_mapping: 2` (SP-04; set by Pausio for new
  applications, only value accepted) selects the v2 token mapping: rounded
  profile card panels (radius/spacing/backdrop), eased fades and the
  palette accent for scenes with `accent: "profile"`. Absent = SP-03 v1.
- v11 `scene.template.*` rows also accept `accent: "profile"` (SP-04): the
  active v2 profile accent, mint without one. v10 keeps mint/orange.
  Scene recipes (SP-04) are not stored; they expand to ordinary
  `graphic.overlay.add` / `scene.template.add` / `image.overlay.add`.
- `video.transform.add/update/remove` and
  `video.transition.add/update/remove` reuse v10 shapes; segment IDs
  in this mode are **clip IDs**, not source asset IDs. Motion is on
  source milliseconds; a dip targets an adjacent pair. Trim, split,
  remove or reorder that would orphan an effect is rejected until the
  affected effect is changed/removed. All six existing motion types
  and dip-black use the same compiler, including 360p review.

All accepted edits are revisioned/undoable, invalidate approval and
render artifacts, and require a new explicit final approval. Portable
project imports validate the entire redo tail. None of these operations
adds new MCP mutation permissions for multi-take projects.

### v11 editorial scene events

`scene.template.add/update/remove` now reuse the complete v10 catalog and
strict scene schema on the edited-output clock. A scene stays at its explicit
output position across reordering; any trim that would extend a scene outside
the montage is rejected. All edits invalidate approval. The same typed event
compiles in preview, review and final MP4. The volatile MCP staged candidate,
grant and preview-sharing permissions are not serialized into the project.

### Optional Editorial Tech placement (v10/v11)

For `comparison_card`, `process_flow` and `takeaway_card`, optional integer
content fields `y_offset_pct` (0–45) and `scale_pct` (80–100) persist explicit
output-frame placement. Missing values are interpreted as 0 and 100 without
mutating older histories. `takeaway_card.subline` may be absent or empty; the
renderer omits the detail and divider. Other templates reject these fields.
The same layout and text-fit function drives rendering, recipe D2 and D3
geometry. Font estimates and face clearance are not measured pixels.
