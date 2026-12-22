# AI-native Pausio — capability and parity contract

Pausio provides deterministic local editing; ChatGPT/Claude provide editorial
reasoning through MCP. The creator and agent operate on the same saved project,
not two versions of the timeline. UI/MCP parity means the action has equivalent
effects and validation, not that remote clients can bypass user consent.

## Current development surface (v11 multi-take)

| Capability | Studio /library | Local MCP | Shared service / status |
|---|---|---|---|
| Source import, session/variant creation, cache deletion | UI | Human-only | Private media ingestion and destructive management; no arbitrary agent paths |
| Take analysis / proxies / transcript cache | Prepare controls, language/quality | `pausio_prepare_takes`, `pausio_prepare_take_proxies`, `pausio_prepare_take_transcripts`, `pausio_get_take_evidence` | SessionStudio.start_job; offline, scoped; transcript read separately consented |
| Timeline/add/replace/trim/reorder/split/remove | Timeline, proposal import, pause review | `pausio_get_montage`, `pausio_stage_montage_edits` | SessionStudio.edit_tape → ProjectTape v11 |
| AI Natural pause analysis | Analyze pause button | `pausio_analyze_montage_pauses`, `pausio_get_montage_job` | Same revision-bound audio-QC job and clip.split proposal; quiet interval, not semantic speech detection |
| Caption generation, correction, timing, style | Caption panel | `pausio_stage_montage_edits` | Source SHA cues, cached transcript selection; text permission |
| Manual video FX / dips | FX panel | `pausio_stage_montage_edits` | Shared source-time transform/transition validators |
| Suggested motion | Naturale / Educativo / Dinamico | `pausio_suggest_montage_visual_fx` then stage | Same deterministic cut/caption-boundary engine; no semantic/face/energy claims |
| Editorial scenes | Catalog-driven scene controls | `pausio_get_scene_templates` then stage | All eight existing templates; same libass/FFmpeg output-time composition |
| Voice mastering / clip gain | Audio panel | `pausio_stage_montage_edits` | Same typed v11 audio events, existing real loudness reports |
| Undo / redo | UI | Stage history operation | Same history cursor; agent may not restore final approval |
| Preview / lightweight review | Render controls | `pausio_prepare_montage_preview`, `pausio_get_montage_job` | Same render; no full media transfer |
| Evaluate rendered output | Watch local preview | `pausio_get_montage_frame`, `pausio_get_montage_audio` | Real JPEG/WAV from exact current preview; independent per-revision consent |
| Observe source take samples | Evidence UI | `pausio_prepare_samples`, `pausio_list_shared_samples`, `pausio_read_shared_sample` | Independent evidence-pack review/consent; motion clips local/file handoff |
| Apply staged agent edits, final approval/export | Human Studio UI | Human-only | Explicit acceptance, preview review, final confirmation; export stays local |
| JSON project import/export | UI | Agent reads scoped projection and submits typed edits | File-level transfer remains human-controlled |
| Music/riser/SFX placement, voice/FX mixer, PIP images, source graphics | Composition inspector | `pausio_stage_montage_edits` (see contract below) | Raw import human-only; separate asset consent; shared renderer |
| Video B-roll MP4/MOV, semantic auto-editing, face-aware v11 reframing | Not implemented in v11 | Not implemented in v11 | Do not advertise as available |

The original v10 Studio at / retains legacy MCP operations documented in
[TOOL_CATALOG.md](TOOL_CATALOG.md). Some legacy tooling and security contracts
differ; do not conflate `pausio_get_project` / `pausio_apply_command` with
the scoped v11 tools. This is **not complete v10 → v11 feature parity**: remaining gaps below.

## Multi-take AI workflow and exact contract

1. In Montaggio, select a session/variant and click **Autorizza proposte AI**.
   This grants all currently available takes (up to 32), text and preparation
   and proposal capability for that exact variant for 15 minutes. Advanced
   access permits selected takes and separate text/preparation switches.
   All sources already in the variant and retained caption references must be
   covered. The grant is volatile; renewal replaces it, revocation clears a
   pending draft but does not stop already started preparation.
2. Agent calls `pausio_list_sessions` → `scope`, `variant` →
   `pausio_get_montage({scope,variant})`. No local filenames/paths returned;
   without text consent only caption IDs/timing and scene metadata are exposed.
   `pausio_list_takes({scope})` enumerates authorized SHA-256 IDs and transcript
   cache keys when text sharing is enabled.
3. Reason about edit state and current revision. Scene catalog and local FX
   suggestions are available. For pauses: start analysis, poll scoped job,
   stage returned `clip.split` only if a cut is proposed.
4. Submit **one bounded, atomic review batch**:
   `pausio_stage_montage_edits({scope,variant,revision,commands:[{type,payload},...]})`.
   1–24 edits; 192 KiB; 12 attempts/minute; one pending proposal. All edits pass
   through the same candidate builder as UI, including asset/source membership.
   Use `clip.add` with `{asset_id,start_ms,end_ms,clip_id?}` or `clip.replace`
   with `{clips:[...]}`. Optional caller-generated 32-hex clip IDs allow later
   FX in the same batch. Other payloads follow v11 schema (except
   `caption.sources.generate` = `{style,transcripts:{sha256:cache_key}}`).
   History commands use empty payload. No `timeline.approve`, arbitrary filters,
   export, or late-binding file paths. A staged batch leaves SQLite unchanged.
5. Creator reviews exact typed edits and before/after duration in Studio and
   applies/discards using same-origin controls. Apply rechecks the full base
   fingerprint, revision, scope and candidate; writes atomically. Stale
   proposals cannot overwrite later manual edits. Undo/redo remains per event,
   not one history entry per batch; pending proposals do not persist on restart.
6. Agent calls `pausio_prepare_montage_preview({scope,variant,revision,kind:"preview"})`
   and polls `pausio_get_montage_job({scope,variant})`. Preview is local.
   Creator separately enables frame and/or audio sharing in the montage panel.
   `pausio_get_montage_frame({scope,variant,revision,at_ms})` returns one JPEG
   (12/min), `pausio_get_montage_audio({scope,variant,revision,start_ms,duration_ms})`
   returns 500–6000 ms mono WAV (4/min). No full video; new revision or grant
   invalidates consent. The client must support MCP image/audio blocks.
7. Iterate, then creator confirms and exports manually. UI/MCP differ in
   authority intentionally, not in editing semantics.

## Required PR gate

For every new edit: design both clients, update explicit allowlists and v11
schema, implement one reducer + renderer, update this matrix, add permission,
failure, replay and live HTTP/Playwright tests. Test canonical operations using
actual connected local MCP bridge and Studio, then test actual tunnel/client
compatibility separately. The test `test_scoped_montage_proposal_atomic_parity`
ensures every v11 canonical command is explicitly classified, not auto-granted.
A green synthetic runner doesn't establish Mac ASR performance, real-world
sound/visual quality or live ChatGPT/Claude tunnel support.

## Composition assets (v11)

Human-only raw import in Studio: select music, riser, SFX (32 MiB/180 s maximum)
or PNG/JPEG/WebP (12 MiB, max 12 MP), declaring that you can use the media.
Private session registry, max 32 files, content SHA-256, canonical digest filename,
provenance `user_supplied`. No paths/URLs or original bytes shared over MCP.
Select the separate asset consent when granting AI proposals; only already imported
IDs, role, duration/dimensions, digest filename and declared provenance are
visible, not original labels. Renew the grant after importing new assets.

| Operation | UI and canonical MCP stage payload |
|---|---|
| Mixer | `audio.mixer.configure {voice_gain_db,voice_muted,fx_gain_db,fx_muted}` |
| Audio placement | `audio.add {clip:{id,asset_sha256,filename,start_ms,duration_ms,gain_db,muted}}` |
| Move/trim audio | `audio.update {clip_id,start_ms,duration_ms,gain_db}` |
| Per-placement mix/remove | `audio.clip.mix {clip_id,gain_db,muted}`, `audio.remove {clip_id}` |
| PIP add/update/remove | `image.overlay.add/update {image:{id,asset_sha256,filename,start_ms,duration_ms,x_pct,y_pct,width_pct}}`; `image.overlay.remove {image_id}` |
| Source graphic add/update/remove | `graphic.overlay.add/update {graphic:{id,segment_id,start_ms,end_ms,text,kind,animation,x_pct,y_pct,font_size,color}}`; `graphic.overlay.remove {graphic_id}` (text consent) |

Audio/PIP use edited-output time, graphics use the specific clip occurrence's
source time. Image/audio placement uses the same canonical tape, private registry
and render for both clients; out-of-bounds trims fail closed rather than silently
remove overlays. Mastering measures the actual final mix before final encoding.
Audio assets use a shared FX bus and per-placement gain/mute (not separate music,
riser and SFX buses yet). No source-offset trims, fades, imported video B-roll,
or raw MCP asset upload in v11 yet. Real client compatibility is a separate test.
