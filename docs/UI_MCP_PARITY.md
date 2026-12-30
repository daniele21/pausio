# AI-native Pausio — capability and parity contract

Pausio provides deterministic local editing; ChatGPT/Claude provide editorial
reasoning through MCP. The creator and agent operate on the same saved project,
not two versions of the timeline. UI/MCP parity means the action has equivalent
effects and validation, not that remote clients can bypass user consent.

## Sound timeline monitor (v11)

In Review, open Suoni and press Play. The local browser loads a temporary 360×640 video
with original speech and visual layers, then mixes the placed audio on the output clock.
Select a placement by time for Solo clip. Use the ruler and Inizio A / Fine B to set a loop.
The waveform represents the placed effects. Monitoring Solo, Mute and loop points are
temporary playback controls. Approved assemblies allow listening only. No transport
operation approves, exports, or saves edits.

Only saved placements and mixer changes are authoritative. Both Studio and an
authorized Director use the same revision-checked audio commands. The local transport
is a human playback aid, not a new remote media permission. MCP uses existing scoped
preview preparation, audio observation and sound quality checks. It cannot hear an
unsaved slider change. The temporary monitor is not an M5 measurement and does not
replicate Smart Mix ducking, loudness correction or final limiting. Regenerate a
preview after edits and verify the actual encoded result before approval.

The local monitor is bounded to ten minutes, 64 MiB per response, and 256 MiB of
decoded audio. It reads only assets on the named revision and serializes preparation.
It reuses the speech base within the open drawer across placement-only edits.
Closing the drawer releases playback resources.

## Current development surface (v11 multi-take)

| Capability | Studio /library | Local MCP | Shared service / status |
|---|---|---|---|
| Source import, session/variant creation, cache deletion | UI | Human-only | Private media ingestion and destructive management; no arbitrary agent paths |
| Take analysis / proxies / transcript cache | Prepare controls, language/quality | `pausio_prepare_takes`, `pausio_prepare_take_proxies`, `pausio_prepare_take_transcripts`, `pausio_get_take_evidence` | SessionStudio.start_job; offline, scoped; transcript read separately consented; real word clocks in both clients |
| Timeline/add/replace/trim/reorder/split/remove | Timeline, proposal import, pause review | `pausio_get_montage`, `pausio_stage_montage_edits` | SessionStudio.edit_tape → ProjectTape v11 |
| AI Natural pause analysis | Analyze pause button | `pausio_analyze_montage_pauses`, `pausio_get_montage_job` | Same revision-bound audio-QC job and clip.split proposal; quiet interval, not semantic speech detection. `vad-benchmark` now also attaches read-only `evidence` (`pause_evidence.py`: adaptive energy floor, independent ASR inter-word gaps including <350 ms, sentence-end cues, detector anomalies, `safe`/`uncertain`/`risky` classification, compact waveform and `listen` window) without weakening word protection |
| Caption generation, correction, timing, style | Caption panel | `pausio_stage_montage_edits` | Source SHA cues, cached transcript selection; text permission |
| Caption key-term emphasis (#64) | Caption panel → **Parole chiave** toggles per word (`aria-pressed`), plus timing status ("tempi parola verificati" / "senza tempi parola") | `caption.emphasis.set` via validate/stage/apply (text consent) | Same v11 reducer, `remap_captions` and ASS renderer; see contract below |
| Caption grouping (SP-02) | Caption panel → per cue collapsed **Dividi o unisci** (timing status, *Dividi qui* per word, split instant field only for untimed cues, *Unisci al successivo*); **Raggruppamento automatico** (*Proponi raggruppamento* → *Verifica* → *Applica proposta*) | `caption.split` / `caption.merge` via validate/stage/apply (text consent); proposal in `pausio_get_montage_readiness` → `caption_grouping` | Same v11 reducer (`project_commands._group_captions`), `caption_grouping.propose`, readiness service and `command-dry-run`/`command-batch`; see contract below |
| Brand/style profile (SP-03) | Collapsed **Stile** above *Genera anteprima* (`library_style_ui.js`): one profile choice, collapsed **Personalizza** (parole chiave/testo/riquadro colours, font, weight, caption size, contorno/riquadro), **Mostra modifiche** (dry run) then **Applica stile**; shared ↶ Annulla | `pausio_get_capabilities` (`feature_flags.style_profiles`, `multi_take.command_discovery.style_profiles`, descriptor `style.profile.apply` with `x-profiles` tokens) → `pausio_validate_montage_edits` (`style_changes`) → stage/apply | `style_profiles.request_payload` in `SessionStudio.edit_tape` → v11 reducer → `caption_config` + `graphic_style` in `_render_inputs` (preview/export/range); see contract below |
| Manual video FX / dips | FX panel | `pausio_stage_montage_edits` | Shared source-time transform/transition validators |
| Suggested motion | Naturale / Educativo / Dinamico | `pausio_suggest_montage_visual_fx` then stage | Same deterministic cut/caption-boundary engine; no semantic/face/energy claims |
| Editorial scenes | Catalog-driven scene controls | `pausio_get_scene_templates` then stage | All thirteen templates (including `comparison_card`, `process_flow`, `takeaway_card`); same libass/FFmpeg output-time composition |
| Scene recipes (SP-04) | Collapsed **Ricette scena** inside *Scene grafiche* (`library_recipe_ui.js`): layout + momento, typed slots, **Anteprima (verifica)** (dry run) then **Applica ricetta**; result edited/removed in the existing scene/graphic/image panels; shared ↶ Annulla | `pausio_get_scene_templates` (`recipes`) → `pausio_validate_montage_edits {recipe}` (`recipe.commands`, geometry, issues) → stage/apply those commands unchanged | `scene_recipes.expand` (pure) via `montage_batch.plan_recipe` in both dry runs; output is existing `graphic.overlay.add` / `scene.template.add` / `image.overlay.add`; see contract below |
| Voice mastering / voice polish / clip gain | Audio panel (`Miglioramento voce`: `Originale`/`Voce pulita`/`Broadcast`, `Riduzione rumore`: `Disattivata`/`Leggera`/`Media`) | `pausio_stage_montage_edits` (`audio.master.configure` with optional `voice_profile` and `denoise: off\|light\|medium`) | Same typed v11 audio events, deterministic FFmpeg HPF/EQ/compressor/micro-fades + existing real loudness reports |
| Undo / redo | UI | Stage history operation | Same history cursor; agent may not restore final approval |
| Preview / lightweight review | Render controls | `pausio_prepare_montage_preview`, `pausio_get_montage_job` | Same render; no full media transfer |
| Range preview (#65) | Collapsed **Anteprima intervallo** under *Genera anteprima* (`library_range_ui.js`): centre (s) or **Usa posizione del player**, 2/5/8 s, plays the range; undo/edit unloads it with an explicit message | `pausio_prepare_montage_preview({…,kind:"range",start_ms,duration_ms})`, `pausio_get_montage_job` | `SessionStudio.start_job("range")` → `montage_range.run` → `media.render(range_window=…)`, same compiler and render arguments as the full preview; fingerprint cache, current revision only, never measured. See [Range preview](#range-preview-65) |
| Evaluate rendered output | Watch local preview | `pausio_get_montage_frame`, `pausio_get_montage_audio` (optional `render:"range"`) | Real JPEG/WAV from exact current preview; Director grant modality or legacy per-revision consent |
| Contact sheet / keyframe review (SP-05) | Collapsed **Foglio provini** under *Pronto per pubblicare?* (`library_contact_ui.js`), `POST /api/library/montage-contact-sheet {session,variant,revision}`; a thumbnail click seeks the rendered preview | `pausio_get_montage_frame({scope,variant,revision,contact_sheet:true})` | `montage_contact.sheet`; ≤12 JPEG 270×480 of the current full preview (exact digest) with reasons and source provenance; one frame-quota/Director unit per thumbnail. See [Visual QC](#visual-qc-sp-05) |
| Observe source take samples | Evidence UI | `pausio_prepare_samples`, `pausio_list_shared_samples`, `pausio_read_shared_sample` | Director: direct source frame/audio tools; legacy: evidence-pack review/consent; motion clips local/file handoff |
| Validate a batch before writing (D2) | Staged AI proposal panel shows the same report; **Comandi avanzati → Verifica** dry-runs a human-authored batch (`POST /api/library/command-dry-run`) with the same renderer and highlights the failing row | `pausio_validate_montage_edits` (proposal or Director grant, read-only, 20/min) | `montage_batch.validate_batch`/`build_candidate` + `report` shared by MCP stage/apply/validate and Studio `command-batch`/`command-dry-run` (`studio_command_editor.py`); nothing saved, staged, rendered or added to history. Gap: the human dry run has no per-minute limiter (local CSRF-guarded Studio only) |
| Apply draft edits | Manual edit or accept staged batch | `pausio_apply_montage_edits` (Director only) | Identical canonical atomic edit service; proposal-only acceptance stays human
| Final approval/export | Human Studio UI | Human-only | Explicit final confirmation revokes Director; export stays local |
| JSON project import/export | UI | Agent reads scoped projection and submits typed edits | File-level transfer remains human-controlled |
| Music/riser/SFX/voiceover buses, fades, source trims, PIP images, source graphics, silent B-roll video | Composition inspector (voiceover up to 64 MiB / 600 s, optional atomic "Silenzia audio originale della camera") | `pausio_stage_montage_edits` (see contract below) | Separate asset consent; shared renderer; `voiceover` bypasses `fx_gain_db`/`fx_muted` and receives voice polish/denoise |
| Bounded composition import | Local file picker; full Director start includes AI uploads | `pausio_import_montage_asset` | Same catalog validator; included in full Director, separate opt-in only for restricted/proposal grants; 512 KiB MCP |
| Stable face-aware crop recommendation | Video FX proposal | `pausio_analyze_montage_face` → job → stage validated transform | Optional local OpenCV; no dynamic tracking or identity analysis |
| Discover command payloads (D1) | **Comandi avanzati** (collapsed, timeline panel) generates forms from the same descriptors via `POST /api/library/command-descriptors`; the existing specialised panels still hard-code their own forms | `pausio_get_capabilities` with optional `command_types` or `cursor` | `montage_command_catalog.py` descriptors replayed through the real stage handler in tests; protocol version + tools fingerprint for stale-cache detection |
| Speech integrity per cut (SP-01) | Same readiness panel (Italian labels for `speech_*`, `duplicate_source_span`, `repeated_join`) and D2 *Verifica*/staged report list | `speech_integrity` in `pausio_validate_montage_edits` and `pausio_get_montage_readiness`; counts in `pausio_compare_montage_drafts` | `speech_integrity.analyze/collect`; identical JSON for the same text consent (tested with a cached ASR transcript). Word timing only under the text grant; no text returned; audio processing not included |
| Publication readiness (D3) | Collapsed **Pronto per pubblicare?** section under *Genera anteprima* in the montage review flow (`library_readiness_ui.js`), backed by `POST /api/library/montage-readiness {session,variant,revision[,caption_limits]}`; issues with a range seek the current rendered preview (output ms) or, without one, the source take at the projected source time, and highlight the timeline clips | `pausio_get_montage_readiness({scope,variant,revision[,caption_limits]})` | `montage_readiness.collect`; identical JSON in both clients for the same text consent (tested). Read-only, revision-bound, 12/min on MCP, never returns text, renders, approves or applies |
| Compare drafts (D4) | Collapsed **Confronta bozze** section under *Pronto per pubblicare?* (`library_compare_ui.js`), backed by `POST /api/library/montage-compare {session,variant,revision,baseline?,candidate?}`; history selections, deltas, loudness evidence, matched instants, «Torna a questa bozza» (confirmed undo/redo batch) — see [SP-06](#compare-ui-and-experiment-log-sp-06) | `pausio_compare_montage_drafts({scope,variant,revision,baseline?,candidate?})` | `montage_compare.compare` over two positions of the variant's existing undo/redo history; identical JSON in both clients with the same text consent (tested). Read-only, single variant, 12/min on MCP, never returns text or pixels, never stores snapshots or touches history |
| Experiment log (SP-06) | «Mantieni» / «Registra senza decidere» / «Torna a questa bozza» in **Confronta bozze** record via `POST /api/library/montage-experiment`; local list with notes via `POST /api/library/montage-experiments {session,variant}` | `pausio_record_montage_experiment(...)`; recent entries (no notes) in compare `experiment_log` | `montage_experiments.record` recomputes the D4 compare and appends to the variant's private `experiments.json` (newest 100, atomic, 0600); same grant as compare, never touches the tape |
| Sequential editorial workflow v2 (`/workflow`) | React/TypeScript/Vite Studio at `/workflow` (`workflow-state`, `workflow-brief`, `workflow-analysis`, `workflow-alternative`, `workflow-select`, `workflow-apply`) | `pausio_get_editorial_workflow`, `pausio_save_editorial_brief`, `pausio_save_editorial_analysis`, `pausio_get_editorial_alternative`, `pausio_select_editorial_alternative`, `pausio_apply_editorial_selection` | `editorial_workflow.py` + `editorial_workflow_store.py` + `editorial_workflow_service.py`; full Director with all takes for MCP; server forces `actor="mcp"` and `decision_mode="delegated"` on MCP; selective invalidation; undoable `ProjectTape` apply; final approval/export remains human-only in Studio |
| List, create and duplicate montages | Montage picker; **Crea** (empty) and **Duplica corrente** (copies the open montage with full history, editorial notebook and brand) in the Director settings (`POST /api/library/variant`, `POST /api/library/duplicate-variant {session,source,variant,history,editorial_notebook,brand}`) | `pausio_list_variants({scope})`; full Director only: `pausio_create_variant({scope,variant})`, `pausio_duplicate_variant({scope,source_variant,variant[,history full|active][,editorial_notebook][,brand]})` (6 writes/min) | `montage_variants.py` shared by both clients. A copy keeps the visible timeline and is always unapproved (`timeline.approve` dropped); renders, range previews, experiment log and workflow v2 analyses are not copied. Variants created by the agent join the active full Director grant (the grant follows the `variant` argument of montage tools); human-created montages, including Studio copies, still need a Studio grant. Max 100 montages per session. Gap: Studio has no history/notebook/brand options and no rename or delete |
| Semantic auto-editing and dynamic face tracking | Not implemented | Not implemented | External AI is the semantic director; do not advertise dynamic tracking |

The original v10 Studio at / retains legacy MCP operations documented in
[TOOL_CATALOG.md](TOOL_CATALOG.md). Some legacy tooling and security contracts
differ; do not conflate `pausio_get_project` / `pausio_apply_command` with
the scoped v11 tools. This is **not complete v10 → v11 feature parity**: remaining gaps below.

## Caption timing and key-term emphasis (#64)

Contract (v11 multi-take; single-source v10 projects get the correction rule
only):

- **Word timing is only ever verified ASR timing.** For replay compatibility
  the legacy payload `caption.correct {caption_id, text}` still drops the
  cue's word timing; Studio sends `keep_word_timing: true` (strict boolean,
  documented in the D1 descriptor) and agents should too. With the flag,
  `caption.correct` aligns
  old/new whitespace tokens with a deterministic `difflib.SequenceMatcher` on
  case/punctuation-normalized tokens. A new token keeps the exact clock of its
  old token in `equal` blocks and equal-length `replace` blocks (spelling fix,
  same-count rewrite); attached punctuation words (`Kubernetes` + `,`) form one
  token whose clock is the union of their verified clocks. Deleted tokens just
  disappear. Any inserted token or unequal replace leaves the **whole cue
  untimed** (no partial `words`), so `word_intersections` counts cuts inside it
  in `boundaries_without_word_timing` and the renderer animates nothing there.
  `caption.retime` drops the cue's words (display window moved, speech did
  not) and keeps emphasis. Emphasis re-maps through corrections in both
  modes. Rule recorded in DECISIONS.md.
- **`caption.emphasis.set`** payload `{caption_id, word_indexes}`:
  `word_indexes` = 0–4 distinct integers, each a 0-based index into the
  whitespace-split cue text; it replaces the cue's key-term set, `[]` clears
  it. Stored canonically as sorted `emphasis` on the source cue (absent when
  empty; also accepted in `caption.sources.set` cues). Clock `none`; consent
  `text` like every caption command; resets approval; undo/redo/re-import via
  the same tape. Emphasis is re-mapped through corrections (dropped for
  removed/unmapped tokens) and through cuts (follows kept verified words; an
  untimed cue keeps its text and emphasis on every kept fragment).
- **Rendering** (same ASS for preview/export, fixed allowlisted tags, tokens
  escaped): emphasized tokens use the key colour `#4DE3FF` (fallback `#FFCD65`
  when the custom text colour equals it) in every preset — static, no timing
  needed. `word_focus` keeps the emphasis colours on its verified-word
  overlays (active emphasized word = focus colour + key outline). `kinetic`
  adds a layer-1 pulse (key-coloured `\3c` glow, `\blur2`) only while an
  emphasized token's verified clock runs, clipped to after the phrase entrance
  and before the fade. Malformed words (overlapping, negative, outside the cue,
  not rebuilding the text) or emphasis indexes render as plain text.
- **Readability guard:** validation caps 4 per cue; readiness warns
  `caption_emphasis_dense` above 2 per output cue or when every word of a 2+
  word cue is emphasized (candidate command `caption.emphasis.set`).
- Tests: `tests/test_caption_emphasis.py` (synthetic fixtures, exact ASS, FFmpeg
  libass colour burn), `tests/browser/test_caption_emphasis_playwright.py`
  (toggle, undo/redo, correction, 1440/390/320 px). Gaps: no human A56 phone QA
  yet; emoji glyphs depend on the local libass font fallback; per-word style
  choices beyond one "key" style are not implemented; the legacy single-take
  Studio (`app.js`) has no emphasis control.

## Caption grouping and readability (SP-02)

Contract (v11 multi-take only; see the v10 gap at the end):

- **`caption.split`** `{caption_id, at_word, new_caption_id[, split_ms]}`.
  `at_word` (1 … tokens−1) is the whitespace token that starts the new cue;
  `new_caption_id` must be unused by every cue of the montage (≤ 500 cues).
  A cue whose `words` rebuild its text keeps the exact verified clocks on both
  sides; the split instant is the next word's start, or `split_ms` if given
  and inside the silence between the two words. An untimed cue requires
  `split_ms` with `start+100 ≤ split_ms ≤ end−100` and both parts stay
  untimed — Pausio never invents or distributes word clocks.
- **`caption.merge`** `{caption_id, next_caption_id}`: `next_caption_id` must
  be the immediately following cue of the same take. Result keeps
  `caption_id`, spans first start → second end, concatenates tokens. Words
  survive only if both cues are verified and the concatenation rebuilds the
  text (else static untimed text). Rejected above 12 tokens or 12 timed words
  and above 4 emphasized words (no silent emphasis loss).
- Emphasis indexes follow their tokens through split and merge (split →
  merge restores the original cue exactly). Clock `source`, consent `text`,
  approval reset, undo/redo/re-import through the same tape. Cuts after a
  split use the unchanged `remap_captions`; a timed fragment left with only
  punctuation words after a trim is no longer shown (safe reflow). An untimed
  cue across a cut still repeats its text in each fragment (no clocks to
  reflow by); readiness flags `caption_cut_at_join`, the fix is an explicit
  `caption.split` with `split_ms` at the cut.
- **Readability checks** (readiness, per output cue, IDs/numbers only):
  `caption_too_short` (dwell < `min_duration_ms`, default 700),
  `caption_reading_speed_high` (> `max_chars_per_second`, default 20),
  `caption_too_many_lines` (estimated wrap > `max_lines`, default 2),
  `caption_word_too_wide` (a word wider than the safe width, cannot wrap) and
  one aggregated `caption_width_unknown` (`unknown`: emoji, CJK, combining
  marks or other scripts whose advance is not estimated). Width estimate:
  safe width = 1080 − 2×105 ASS margins − 2×outline (862 px at outline 4);
  generous bold-sans advances (upper 0.74 em, lower 0.58, digit 0.62, space
  0.30, narrow punctuation 0.34) × per-font factor (Arial 1.0 … Verdana 1.2,
  Impact 0.92) × configured `font_size`; greedy wrap (libass smart wrap keeps
  the line count). It errs towards "too wide" and is never a pixel
  measurement. `caption_too_long` (> 46 chars) is unchanged.
- **Limits** default to `caption_grouping.DEFAULT_LIMITS` and may be overridden
  for one read with the optional strict `caption_limits` object
  (`max_lines` 1–2, `max_words` 2–12, `max_duration_ms` 1000–8000,
  `min_duration_ms` 300–1500, `max_chars_per_second` 10–30,
  `max_chars_per_line` 12–42 — switches the wrap to a character count) on
  both `pausio_get_montage_readiness` and `POST /api/library/montage-readiness`.
  They are deliberately **not** added to `caption_config` (strictly validated,
  replayed style state shared with the SP-03 style profiles); a later style
  profile can pass them per read.
- **Grouping proposal**: readiness returns `caption_grouping` (null without
  captions) = `{version, limits, suggestions[{action, caption_id,
  [next_caption_id], reasons, parts, commands, included}], commands,
  omitted_commands, manual[{caption_id, reasons, needs:"split_ms"}],
  manual_omitted, text_included:false, auto_applied:false}`. Splits only
  verified cues of active takes, chosen by exhaustive dynamic programming over
  word boundaries: each part must fit the limits and stay ≥ `min_duration_ms`;
  cost = 3 per part − boundary gain (sentence punctuation 3, soft 2, verified
  pause up to 3) + 1.5 for a line ending on an IT/EN article/preposition + 2
  per one-word part + 1 per part above the reading speed. Merges a cue below
  `min_duration_ms` with its neighbour when the gap ≤ 400 ms, the first does
  not end a sentence, both share timing status and the result fits. New IDs
  are derived from SHA-256 of (cue id, word index), so the same tape and limits
  always give identical commands; `commands` (≤ 24, one atomic batch, splits
  of one cue in descending `at_word`) can be passed unchanged to
  `pausio_validate_montage_edits`/apply or Studio `command-dry-run`/
  `command-batch`; re-reading after applying returns no new suggestion for
  the touched cues. Untimed over-limit cues are listed in `manual` only.
- **Studio** (`library_caption_group_ui.js` + `.css`): collapsed per cue, so
  technical controls stay hidden by default; Italian strings; 320/390 px
  without horizontal scroll. The automatic section only reads the readiness
  service until *Applica proposta*; the proposal is dropped when the
  revision/scope changes.
- **v10 legacy gap (explicit):** the single-take v10 reducer and `app.js`
  editor do not accept `caption.split`/`caption.merge` (unknown command, fail
  closed) and have no grouping proposal; regrouping a v10 project means
  replacing cues with `caption.set`. No parity is claimed for v10.
- Tests: `tests/test_caption_grouping.py` (timed/untimed split, merge, strict
  payloads, emphasis re-map, undo/redo/re-import, cut after split,
  punctuation-only fragment, IT/EN technical terms and emoji, readability
  codes text-free, proposal determinism/fixpoint/cap),
  `tests/test_montage_readiness.py` (Studio/MCP parity with `caption_limits`,
  text consent on validate, dry-run + batch apply),
  `tests/browser/test_caption_grouping_playwright.py`. Gaps: width is an
  estimate (no font metrics); real phone QA at actual size, listening and
  frame-by-frame preview/export comparison of split cues are human tasks.

## Brand/style profile contract (SP-03)

- **Request** (Studio `command` / dry run, MCP validate/stage/apply):
  `style.profile.apply {profile_id, version, overrides}`; `overrides` is a flat
  object of at most 15 allowlisted `group.field` keys (palette ×5, primary and
  secondary font family/weight, `caption.behavior|treatment|font_size|y_pct`,
  `graphics.anchor`, `motion.duration_ms`, `density.max_graphics_per_minute`),
  each bounded exactly as in the descriptor. A client never sends `resolved`
  (rejected). No text consent: the command reads/writes no text.
- **Canonical event** adds `resolved` (complete token set) computed by
  `style_profiles.resolve`; the reducer re-validates it and its agreement with
  the overrides but never re-reads the built-in registry, so replay/import is
  independent of later built-in edits. v11 only (v10 fails closed).
- **Effect**: `caption_config` becomes a `custom` config with the profile's
  primary type/weight, size, position, palette text/box colour, outline and the
  opt-in keys `behavior` (static/kinetic/word_focus), `emphasis_color` (key
  terms = palette accent) and `font_weight`; the renderer uses the secondary
  type/weight, a palette-background card backdrop and fade timing from
  `motion.duration_ms` for every graphic card (code cards keep Courier New).
  Last writer wins: a later `caption.style/configure/sources.set` replaces the
  caption part (Studio shows "riapplica"); graphic tokens stay until undo.
  No profile = byte-identical legacy ASS.
- **Preview**: the D2 report has `style_changes` = `{profile:{before,after},
  fields:[{field,before,after}], fallbacks, density, audio_hints,
  graphic_defaults}` (IDs/numbers/enums only, never caption text). Fallback
  codes: `no_captions_tokens_stored`, `untimed_cues_render_static`,
  `no_graphics_defaults_for_new_cards`. Studio enables **Applica stile** only
  for the exact previewed draft and revision.
- **Not applied** (stored tokens, hints only): audio LUFS/true peak (use
  `audio.master.configure`) and density (reported, not enforced). Since SP-04,
  easing, corner radius, spacing and the accent render under
  `graphics_mapping: 2`, and safe area/anchors/graphic defaults drive scene
  recipes (see the scene recipe contract). Tests: `tests/test_style_profiles.py`,
  `tests/browser/test_style_profiles_playwright.py`. Gaps: real-phone 9:16 QA,
  installed-font weight fallback per Mac, the legacy single-take Studio.

## Scene recipe contract (SP-04)

- **Discovery**: `pausio_get_scene_templates` → `recipes` (format
  `pausio.scene_recipe`, `recipe_version` 1, layouts with allowed beats and
  duration bounds, beats with typed slots, `motions`, an example request);
  Studio reads the same catalog from `project.recipe_catalog`.
- **Request** (exactly one of `commands`/`recipe` in
  `pausio_validate_montage_edits` and Studio `command-dry-run`):
  `{recipe_version:1, layout, beat, start_ms (output), duration_ms, slots,
  motion?: "standard"|"static"}`. Slots are one-line bounded text, dates
  `AAAA[-MM[-GG]]` and an optional existing image asset SHA (only assets in
  the MCP composition grant are visible). Evidence/stat/comparison require
  source and date. Unknown fields fail closed (400 / MCP error).
- **Result**: the normal D2 report for the expanded commands plus
  `recipe = {request, ok, commands, layer_order, layers[{command_index, layer,
  z, anchor, box_px, start_ms, end_ms}], geometry{safe_area_px,
  safe_area_source, captions{status, band_px, overlapping_command_indexes},
  face{status:"unknown"}, text_fit[], motion_overlaps, density, timing{entrance,
  hold, exit, dwell_needed}}, fallbacks, issues[{code, severity, message}],
  style, static_fallback}`. Error issues are also in `errors` as
  `recipe_<code>` (index = command index or null). No caption text is read.
- **Apply**: `recipe.commands` unchanged via `command-batch` (Studio) or
  stage/apply (MCP; text consent needed for graphic/scene rows, composition
  consent for images). No recipe state is stored: replay/undo/import are
  those of the commands; IDs are deterministic, a second apply fails closed.
- **Profile tokens**: with an SP-04 profile event (`graphics_mapping: 2`,
  default for new applications) cards render a rounded profile panel, eased
  fades and scene accent `profile`; v1 events and no profile are
  byte-identical to before.
- **Editorial Tech increment (SP-03/SP-04):** added `editorial_tech` v1
  (`#111827`/`#F8FAFC`/`#67E8F9`/`#94A3B8`, natively installed `Avenir Next`
  600 — `Inter`/`Geist` are not bundled/installed yet) and three modular
  overlay templates (`comparison_card`, `process_flow`, `takeaway_card`) with
  `speaker_only` recipes `concept_comparison`, `process` and structured
  `takeaway` (`kicker`/`subline`). The three overlays expose optional
  integer `y_offset_pct` (0–45 percent of full output height) and `scale_pct`
  (80–100 percent, centred horizontally). Defaults 0/100 preserve placement
  when absent; optional takeaway detail is omitted instead of copying its
  headline. Both Studio editors and the recipe form read catalog fields;
  MCP discovers the same typed content and validates through the existing
  scene commands. The renderer, recipe geometry (including each text field)
  and D3 outer scene rectangle share `modular_scene_layout`; width estimates
  use measured font classes, <=2 lines with bounded font reduction. D2
  recipes block readable-minimum overflow; D3 reports `layout_text_overflow`
  for direct/manual commands, no private text in diagnostics. Real-footage,
  actual font fallback, safe platform zones and face clearance remain to verify.
  Tests: `tests/test_scene_recipes.py`,
  `tests/browser/test_scene_recipes_playwright.py`. Gaps: face clearance
  (no face data), real-footage/phone review, live ChatGPT/Claude client run,
  legacy single-take Studio (recipes are multi-take only).

## Command discovery (D1, server-side)

`pausio_get_capabilities` (no arguments) returns `protocol_version`
(`pausio.capabilities/2`), `tools_fingerprint` (SHA-256 of the declared
tools; compare with the client's cached tools/list to detect a stale
connector), `tool_count`, scoped `feature_flags`, `tool_argument_branches`
and `multi_take.command_discovery` (batch limits, clock definitions,
precondition/consent glossary, a compact index of the 44 v11 edit types and the
`style_profiles` summary).
Full descriptors are paged: pass exactly one of
`command_types` (1–8 distinct allowlisted types) or `cursor` (`"0"`, then
`next_cursor`; 8 per page, 6 pages). Each descriptor gives the JSON-Schema
payload (`additionalProperties:false`, required/optional fields, integer
bounds, `x-unit`, `x-clock` = source | output | asset | none), `requires`
(preconditions), `consent` (server-enforced grant requirements such as
`text` for caption.*/graphic.*/scene.template.*), textual `bounds` for
contextual rules and one minimal `example` with placeholder IDs.

Feature flags state what this build implements and which grant each needs;
they never report the active grant (read `pausio_list_sessions` /
`pausio_get_montage`). Unknown types, duplicate types, invalid cursors or
both arguments together fail closed with a bounded error that does not echo
input. Descriptors carry no session data. `tests/test_montage_command_catalog.py`
replays each example through `MontageAccess.handle` → `SessionStudio.edit_tape`
→ `ProjectTape`, and checks that missing/unknown fields, out-of-range integers,
bad enums and patterns are rejected while declared optional fields and
non-time limits are accepted, and that declared consent flags match enforcement.

`pausio_analyze_montage_pauses` keeps a flat inputSchema (top-level `oneOf`
is not portable across chat clients) whose property descriptions and the
`tool_argument_branches` entry state two exclusive branches: **benchmark**
`{scope,variant,revision,assets}` and **clip** `{scope,variant,revision,clip_id}`
with optional `preset`, and `engine`+`level` together only with
`preset:"compare"`. The local MCP bridge rejects mixed or empty branches
before contacting Studio; Studio enforces the same rules. A regression test
checks declaration, bridge and the real handler agree on 13 cases.

Unverified: a real ChatGPT/Claude client's tools/list after connector refresh
(new description, lookup arguments and fingerprint) and end-to-end client use
of paged descriptors.

### Studio advanced command editor (D1 + D2, human side)

`studio_static/library_command_editor_ui.js` is a collapsed **Comandi
avanzati** section inside the montage timeline panel (not a primary panel;
the Director card stays the main path). It loads
`POST /api/library/command-descriptors {}` → `{protocol_version, batch,
clocks, descriptors}`, where `descriptors` is exactly the concatenated
`pausio_get_capabilities` cursor pages (tested equal). Commands are grouped
by family; each payload form is generated from the JSON Schema: integers
with `x-unit`/bounds as number inputs (labels name the source/output/asset
clock), enums as selects, booleans as checkboxes, patterned strings as text
inputs, optional fields behind an explicit "Includi" checkbox, nested
objects as fieldsets and arrays / free-form objects (`clip.split` parts,
`caption.sources.set`, scene `content`, transcript maps) as JSON textareas
that must parse. Examples are prefilled with real IDs from the current
project (clips, takes, composition assets, captions, overlay/effect/scene
rows; fresh IDs for new rows). Out-of-range integers are deliberately sent so
the server, the only validator, reports them on the row.

A batch holds up to 24 commands. **Verifica** posts
`POST /api/library/command-dry-run {session, variant, revision, commands}`
(same CSRF/Origin/`X-Pausio-Client` guards as every Studio POST; 409 on a
stale revision) and receives the MCP validate shape with
`mode:"human"`, `persisted:false`, indexed `errors`, `error_collection`,
`before_duration_ms`, `write_blockers` (`job_running`), `resets_approval`
and the shared `montage_batch.report` (projected duration, changed ranges,
word intersections, missing assets, caption collisions), rendered by
`library_validation_ui.js`. **Applica** is enabled only for an `ok` report
whose batch and revision are unchanged, and posts the same commands to the
existing `command-batch` mutation at that revision. `command-batch` now runs
`studio_command_editor.build` → `montage_batch.build_candidate` (previously it
accepted only ≤18 `video.transform.add`), so dry run and apply cannot drift.
The write is atomic (all or nothing); each command remains one undo step.

Human authority: the creator's batch uses the same v11 allowlist as agents
(`MONTAGE_EDIT_TYPES`) with all session takes, composition assets and text;
`timeline.approve` is not batchable and a batch may not end by restoring
final approval (explicit "Conferma montaggio" only). Unchanged: the
single-command `command` path for the specialised panels. Not done: a dry
run for the specialised panels' single edits, a rate limit on the human
dry run, and real-footage usability testing of the generated forms.

## AI Director workflow (single initial authorization)

In the primary **Monta con AI** panel select an unapproved variant (or leave **Nuovo montaggio** to create a fresh draft), review the disclosed scope, and click **Avvia AI Director** once. The v3 same-origin action uses `director: "full"` and includes all bounded workflow permissions, including asset uploads. No separate choices, new approvals or renewals within that grant. Verify `full_director: true, asset_upload: true, director: {frames: true, audio: true}, until_revoked: true, seconds: null` in `pausio_list_sessions({})`. The selection remains bound to one variant and selected take IDs, includes the selected session's current/future composition catalog, is volatile and ends at revocation, replacement, final confirmation or shutdown. Legacy restricted/proposal grants retain their original semantics. Full Director hourly quotas replenish automatically, while per-minute, catalog, request and job limits still apply. UI/backend negotiate `director_ui_version: 3`. No MCP tool can grant or widen access; final approval/export remain human-only. See [AI Director](AI_DIRECTOR.md).

- Direct draft apply: `pausio_apply_montage_edits({scope,variant,revision,commands})`; same 1–24 command validation and reducer as stage, max 60 batches/rolling hour in full Director (per grant in legacy mode). Illegal commands, stale revisions and unauthorized assets fail atomically.
- Source observation: `pausio_get_take_frame({scope,variant,revision,asset_id,at_ms})`, `pausio_get_take_audio({scope,variant,revision,asset_id,start_ms,duration_ms})`; source time and verified hash, real bounded JPEG/WAV. Source and preview share rate limits and grant totals.
- Preview observation: existing montage frame/audio tools reuse the selected Director modality permissions across draft revisions, not a stale artifact.
- Dry run: `pausio_validate_montage_edits({scope,variant,revision,commands})`: read-only dry run of the same 1–24 command/192 KiB checks, permissions and shared candidate builder (`montage_batch.build_candidate`) as stage/apply, under a proposal or Director grant. Nothing is saved, staged, rendered or added to undo history; it does not use the 12/min stage/apply attempts or the 60-batch Director budget (rolling hour in full mode), but has its own 20/min limiter (plus the shared 60/min read limiter). Stale revisions, wrong variant/scope and malformed batch size are rejected exactly like apply. Returns `ok`, indexed `errors` (`index`, `type`, `code`, `message`; all state-independent errors such as disallowed command, missing text consent or unauthorized take, otherwise stops at the first failing index), `projected_duration_ms`, `changed_ranges` (output timeline before/after, layer rows, settings), `word_intersections` (new cut boundaries inside caption-aligned words, text consent only; otherwise `unknown`. Coverage is judged at each cut: a boundary on a take without word timing, or inside a cue whose word timing was dropped by `caption.correct` (legacy payload, or insert/merge/split of words with `keep_word_timing`)/`caption.retime`, counts in `boundaries_without_word_timing` and makes the status `partial`), `missing_assets` (presence/size, not re-hashed), `caption_collisions` (output cue overlaps and cues during scene templates; geometry `unknown`) and `write_blockers`. Report fields are `null` when the batch fails.
- Proposal-only mode below remains supported, without any implicit upgrade.

## Multi-take proposal-only workflow and exact contract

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
5. Creator reviews exact typed edits, before/after duration and the shared
   validation report (identical to `pausio_validate_montage_edits`) in Studio and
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

## Range preview (#65)

Render 0.5–8 s of the edited output without re-rendering the whole montage.

- **Shared service:** Studio `POST /api/library/job {kind:"range",session,variant,revision,start_ms,duration_ms}`
  and MCP `pausio_prepare_montage_preview({scope,variant,revision,kind:"range",start_ms,duration_ms})`
  both call `SessionStudio.start_job`. `start_ms`/`duration_ms` are only valid with
  `kind:"range"`. The window is on the **rendered preview clock** (what the
  player and the frame/audio tools show; it differs from the integer-ms editor
  clock by under one frame per cut), floored/rounded to 100 ms, clamped to the
  timeline end (start shifted back) and must keep 500–8000 ms. The effective
  window is returned (`window`) and reported by `pausio_get_montage_job`
  (`window`, then `range` once published and still current).
- **Renderer:** `media.render(range_window=(start,duration))` with exactly the
  arguments of the full preview (`SessionStudio._render_inputs`). Only the KEEP
  pieces intersecting the window (plus a 500 ms pre-roll / 300 ms post-roll for
  stateful audio) are decoded; piece heads are 100 ms aligned so motion frame
  indices, dip fades and the 30 fps grid are unchanged; pieces are placed at the
  exact frame/sample offsets the full render's concat uses
  (`preview_window.plan_range`); captions, graphics, scene templates, PIP,
  B-roll and the music/SFX mix run on the absolute output clock; the result is
  cut by absolute PTS and 48 kHz sample index. Tests compare decoded frames and
  audio of range vs full renders.
- **Audio/mastering:** with mastering enabled the range applies the plan that
  `audio_master.prepare_master` computes over the **whole** montage (audio-only
  analysis, same numbers as the full render, so loudnorm's linear gain is
  identical). Range audio is never measured: `loudness_measured:false`,
  `audio_master` = `full_timeline_plan` | `not_requested` | `no_audio`. A range
  never writes the measurement ledger and never counts as a preview for
  readiness, compare or legacy consent measurement.
- **Cache:** `assemblies/<session>/<variant>/ranges/range-<fp>.{json,mp4}` (a
  subfolder, invisible to the `preview-*`/`review-*` globs), `fp` = SHA-256 of
  tape document digest (all source SHA-256s, revision, commands) + window +
  renderer profile + FFmpeg identity. Sidecar then video are published
  atomically under the library writer lease, after re-reading the saved tape;
  newest 6 per variant. The same fingerprint returns `status:"done"`,
  `range.reused:true` without rendering.
- **Staleness:** `preview_ranges` (Studio state, `pausio_get_montage`) lists only
  ranges of the current tape digest; media URLs, frames and audio require the
  current revision and digest. One job at a time per Studio: edits wait for a
  running range (seconds) and a new request while busy is rejected, never queued.
- **Observation:** `pausio_get_montage_frame/audio` accept `render:"range"`; the
  newest current range containing `at_ms` (or the whole excerpt) is used, with
  the same grants/consents, quotas and Director budget as the full preview;
  structured content reports `render` and `range`. Legacy per-revision consent
  can be enabled when a full preview or a current range exists.
- **Permissions:** `studio_grant.prepare` (feature flag `range_preview`).
- **Gaps:** if FFmpeg's loudnorm falls back to dynamic mode (linear gain would
  exceed the true-peak ceiling) range loudness is approximate; the mastering
  analysis still reads the whole montage's audio; no "go to effect" shortcut yet
  (use the player position or a time); one window per request.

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

Local raw import in Studio: select music, riser, SFX (32 MiB/180 s maximum)
PNG/JPEG/WebP (12 MiB, max 12 MP), or silent B-roll MP4/MOV (32 MiB/60 s, max 1080p/60 fps), declaring that you can use the media.
Private session registry, no asset count cap, content SHA-256, canonical digest filename,
provenance `user_supplied`. No paths/URLs or original bytes shared over MCP.
Select the separate asset consent when granting AI proposals; only already imported
IDs, role, duration/dimensions, digest filename and declared provenance are
visible, not original labels. Restricted/proposal grants must be renewed after manually importing new assets; full Director includes them immediately. The single full Director start includes asset upload; a separate opt-in is available only in the advanced proposal mode. This permits `pausio_import_montage_asset({scope,variant,revision,role,filename,origin,data_base64})`
for at most 512 KiB decoded bytes per call, four attempts/minute, within the same
active proposal or Director grant, local disk quota. Role is music/riser/sfx/voiceover/image/video.
Origin is user_supplied/created_for_user/licensed_by_user; not independent license verification.
Upload adds metadata and immutable bytes to the private catalog, not a timeline edit.
Returned hash is granted to the calling scope. Full Director includes the evolving composition catalog of its session; legacy restricted grants require renewal for previously ungranted hashes.
Placement is a separate typed edit: direct in an authorized Director draft, staged and reviewed in proposal-only mode. No URL, path, source-take import or remote retrieval.

| Operation | UI and canonical MCP stage payload |
|---|---|
| Mixer | `audio.mixer.configure {voice_gain_db,voice_muted,fx_gain_db,fx_muted,buses?}`; `buses` requires music/riser/sfx and accepts optional `voiceover`, each {gain_db,muted} |
| Audio placement | `audio.add {clip:{id,asset_sha256,filename,start_ms,duration_ms,gain_db,muted,bus?,source_start_ms?,fade_in_ms?,fade_out_ms?}}` (up to 180 s, 600 s for `bus:"voiceover"`) |
| Move/trim audio | `audio.update {clip_id,start_ms,duration_ms,gain_db,bus?,source_start_ms?,fade_in_ms?,fade_out_ms?}` |
| Per-placement mix/remove | `audio.clip.mix {clip_id,gain_db,muted}`, `audio.remove {clip_id}` |
| PIP add/update/remove | `image.overlay.add/update {image:{id,asset_sha256,filename,start_ms,duration_ms,x_pct,y_pct,width_pct}}`; `image.overlay.remove {image_id}` |
| Silent video B-roll | `video.overlay.add/update {video:{id,asset_sha256,filename,start_ms,duration_ms,source_start_ms,x_pct,y_pct,width_pct,full_frame}}`; `video.overlay.remove {video_id}` |
| Source graphic add/update/remove | `graphic.overlay.add/update {graphic:{id,segment_id,start_ms,end_ms,text,kind,animation,x_pct,y_pct,font_size,color}}`; `graphic.overlay.remove {graphic_id}` (text consent) |

Audio/PIP use edited-output time, graphics use the specific clip occurrence's
source time. Image/audio placement uses the same canonical tape, private registry
and render for both clients; out-of-bounds trims fail closed rather than silently
remove overlays. Mastering measures the actual final mix before final encoding.
The FX master controls music/riser/SFX/generic FX assets; the optional `voiceover`
sub-bus is treated as speech (independent of `fx_gain_db`/`fx_muted`, routed
through active voice polish/denoise, up to 600 s placements and 64 MiB local
Studio imports; MCP upload stays capped at 512 KiB). Readiness suppresses the
`voice_muted` warning when an unmuted `voiceover` placement is active on an
unmuted `voiceover` bus. Optional independent music/riser/SFX/voiceover
sub-buses and per-placement gain/mute, source offsets and nonoverlapping fades
are persisted in v11 events. Old events default to the generic FX bus, zero
offset/fades, and `voice_profile: "off"`; no migration silently reassigns them. Both mastering passes share
the identical mix chain. B-roll uses edited output time and source offset,
0.4–12 s per placement, up to 4, PIP or center-cropped full-frame, with
original narration unchanged; its own audio is ignored by design. New events
fail closed in older readers that do not support them.

Face suggestion: `pausio_analyze_montage_face({scope,variant,revision,clip_id,start_ms,end_ms,zoom_pct})`
starts the shared bounded job (500–60000 ms within the clip, 105–130%).
With optional `pip install '.[face]'`, five local frames are evaluated for one
stable face. Poll `pausio_get_montage_job` for face_proposal. A ready result
contains a validated constant `video.transform.add`; otherwise it skips.
No face images/identity leave the local tool. UI applies or MCP stages the same
command. This is static reframing, not dynamic face tracking. Real chat client
compatibility and actual smartphone footage quality remain separate tests.

### Multi-take pause trials
Timeline “Ritmo dei tagli” and optional MCP preset on
pausio_analyze_montage_pauses share natural (default), balanced and dynamic.
Each run returns one revision-bound proposal. blocked means the split failed
timeline validation. protected_count counts raw quiet intervals intersected by
local ASR/caption protection. Individual presets retain energy detection;
Compare uses VAD. Both use the same validated source-time protection. Compare
before adding effects.

### Compare voice gaps
The multi-take selector defaults to Confronta con VAD. MCP requests preset
compare explicitly for compatibility. One local WebRTC mode 1 pass over the
selected clip feeds three policies. Inspect pause_proposal.trials, measured
against zero removal, before applying one unblocked clip.split. The top-level
parts mirror Natural for compatibility. Voice gaps must be bounded by speech.
Complete, ordered real word alignments protect each word. Incomplete or unaligned phrases and manually corrected/retimed cues protect their entire spans. Subtract the union of protected spans from acoustic gaps before planning. Minimum retained margins are 200/150 ms for VAD and speech-guarded energy proposals.
No raw audio is returned. Existing effects can block splitting. Run trials
before adding graphics and verify output-time scene timing after any edit.
The job flags existing clip boundaries inside known protected spans; this is a warning, not automatic trim repair or phoneme-level verification.

### Detector configuration and source comparison
In Montaggio expand Rilevamento voce e confronto. Run the seven-profile
benchmark on audio originals (1–32 sources, 10 minutes total). Via MCP use
pausio_analyze_montage_pauses with scope, variant, revision and assets only.
Poll pausio_get_montage_job for benchmark.takes. Per take, alignment reports
word/segment coverage. potential_ms is acoustic-only; protected_potential_ms
is estimated after the cached ASR guard (null when no usable timed transcript
exists). It does not include variant-specific caption or effect constraints.
Per-clip trials include the existing caption guard. No timeline change or
remote audio.
For a timeline clip use clip_id, preset compare and engine plus integer level.
WebRTC accepts modes 0–3, Silero thresholds 35/50/65 percent. Default stays
WebRTC 1. Both report internal gaps of at least 350 ms. Higher settings can
reject quiet speech. Never infer accuracy from potential savings alone.


### Word timing and speech protection
Studio > Strumenti avanzati di analisi > Testo displays source millisecond
timestamps; expand a phrase to inspect and seek to each real word. The same
private, source-hash-verified cache is returned by
`pausio_get_take_evidence({scope,asset_id,include_transcript:true})`.
The existing text grant is required, and the 3 MiB evidence bound still applies.
No extra consent or new tool is necessary. `segments[].words[]` contains
`start_ms,end_ms,text` when emitted by ASR; `word_timestamps_available`
only indicates that some word clocks exist. `alignment` records complete
ordered text coverage (word, mixed, segment or unavailable), not confidence.
Source benchmark and clip protection reuse the first available verified cache
in canonical key order, as does the evidence tool; the caption generator
continues to accept an explicit cache key. Unknown/corrupt alignment fails
conservatively to the whole timed phrase; no manufactured word times.
Without any timed evidence, the legacy acoustic-only clip proposal remains
available and explicitly marked unavailable for speech protection. Require
auditory review before an AI-selected trim. No changes to the v11 command
schema; the final split is the identical existing typed `clip.split`.

### Silero / Whisper disagreement review

The existing seven-profile benchmark and per-clip Silero compare job expose
`reconciliation` for each Silero threshold, without new tool arguments or a
second audio inference pass. Studio expands the conflict rows under the
benchmark or clip proposal; "Vai al contesto" seeks to an exact source time.
MCP receives the same bounded summary under `benchmark.takes[].results[]`
or `pause_proposal`. To listen, use the existing scoped
`pausio_get_take_audio` with the provided `listen.start_ms` and
`listen.duration_ms` (when at least 500 ms) and the take's asset ID/current
revision. Audio consent and existing excerpt quotas still apply.

Only raw VAD gaps intersecting the strict speech guard are investigated.
The report includes the overlap duration, mean/peak Silero score (rounded
percent, not calibrated confidence), longest contiguous <=15% score core,
reason counts, and at most eight source-time details per profile. Candidate
ranges are prioritized, followed by the longest conflicts; omitted details
are counted. The experimental listening target requires a contiguous low
score core, 200 ms leading and 150 ms trailing acoustic margins, a genuine
ordered adjacent ASR word boundary, an interval of at least 100 ms and at
most 160 ms / 25% intrusion into each adjacent word clock. Existing
caption words, manual/unaligned cues and incomplete ASR phrases remain hard
guards. Ambiguous overlapping word clocks cannot yield a target.

`review_only:true` is intentional: `candidate` describes a potential
boundary adjustment to listen to, not a split or a promise of silence.
`review_ms` sums those candidate durations, not additional realizable
savings. The standard guarded potential and revision-bound proposals are
unchanged. AI Director can inspect a bounded sample and use existing typed
draft edit tools if editorial evidence supports a change; never automatically
translate a low score to a word trim. If a candidate touches a caption
clock, the review report abstains rather than silently dropping a caption.
No new consent, raw score trace, text, media or project schema.

## Publication readiness (D3)

`pausio_get_montage_readiness({scope,variant,revision})` and the Studio
endpoint `POST /api/library/montage-readiness {session,variant,revision}` call
the same `montage_readiness.collect` service and return identical JSON for the
same text consent (Studio is the local creator and reads word timing; an MCP
grant without text gets `speech_evidence_not_authorized` instead of per-edge
speech issues, see [Speech integrity](#speech-integrity-sp-01)). MCP
uses the same grant checks as `pausio_get_montage` (edit grant, exact variant,
every timeline/caption take authorized) plus the exact revision, and is limited
to 12 calls/min per grant on top of the shared 60 reads/min. Stale revisions
fail closed. The call never mutates the project, never clears a pending
proposal, never starts a render and never returns caption, transcript, graphic
or scene text (only random caption/clip IDs and numeric measures), with or
without text consent.

Response: `revision`, `timebase:"edited_output"`, `duration_ms`, `approved`,
`render {kind, status: current|stale|absent, revision (null unless current),
stale, job}`, `targets {integrated_lufs, true_peak_dbtp, tolerance_lu, source:
project_master|plan_default}`, `measurements {measured_on, integrated_lufs,
true_peak_dbtp, loudness_range_lu, master_target_status, black_frames,
frozen_frames, silence, signal_thresholds, layout, listening:null}` (SP-05
fields: see [Visual QC](#visual-qc-sp-05)), `summary {error, warning, unknown, info, status:
blocked|needs_review, publication_ready_claimed:false}`, `issues[]` (max 120,
`issues_omitted`), `text_included:false`, `auto_applied:false`.

Each issue: `code`, `severity` (error/warning/unknown/info), `output_range
{start_ms,end_ms}` half-open in edited-output ms or null, `measured` (real
value and threshold, or null), `evidence` (timeline, library_metadata,
preview_report, stale_render, not_available, report_unavailable,
not_measured, signal_measured, layout_geometry), `suggestion` text, `candidate_command {type,target}` or null
(a hint to stage/apply yourself; never auto-applied) and optional
`suggested_tool`.

Response also carries `speech_integrity` (SP-01 report, below). Codes.
Errors: `speech_word_clipped` (only for a proven cut inside a verified word),
`timeline_empty`, `source_missing`, `source_file_missing`
(stored original absent or size changed; hash is not recomputed — render
re-verifies), `source_metadata_mismatch`, `composition_asset_mismatch`.
Warnings: `clip_very_short` (<600 ms), `audio_absent`, `voice_muted`,
`caption_cut_at_join`, `caption_too_short` (<700 ms), `caption_too_long`
(>46 chars, Pausio's own cue grouping limit), `caption_reading_speed_high`
(>20 chars/s), `caption_emphasis_dense` (more than 2 emphasized words in an
output cue, or every word of a cue of 2+ words; counts only), `caption_too_many_lines`, `caption_word_too_wide` (SP-02 line estimates; dwell/speed/line thresholds follow optional `caption_limits`), `loudness_off_target` (±1 LU), `true_peak_over_ceiling`,
`speech_edge_tight`, `duplicate_source_span`, `repeated_join`,
SP-05 `black_frames`/`frozen_frames` (error when engineering, warning when
editorial), `audio_silence_long`, `layout_overlap`, `layout_occluded`,
`layout_safe_area`.
Unknown: `render_absent`, `render_stale`, `loudness_unmeasured`,
`black_frames_not_measured` (no current full preview, or its signal record is
missing/invalid; SP-05), `layout_geometry_unknown` (SP-05),
`listening_not_performed` (always), `caption_width_unknown` (glyphs without a width estimate, aggregated), `speech_edge_unverified`,
`speech_timing_coverage_partial`, `speech_evidence_not_authorized`. Info: `caption_flicker_gap` (<120 ms),
`caption_font_outside_trial` (outside 60–72 px at 1080×1920),
`captions_absent`, `caption_source_orphaned`, `final_approval_pending`.

Loudness/true peak come only from the measured EBU R128 sidecar
(`audio_master.measure_render`, decoded AAC) of a preview/review render of the
exact current tape; renders are content-addressed by tape digest, so an older
render is reported `stale` with revision null and never reused. Targets default
to the plan's −14 LUFS / −1 dBTP (named constants in `montage_readiness.py`);
when mastering is enabled the project's configured target and ceiling apply.

Not implemented as codes because the v11 reducer already rejects them on every
replay: zero-length or <100 ms clips, overlapping captions within a source,
and image/video/audio overlays or scenes past the output end. Output caption
overlaps across clips are impossible by construction.

**Studio UI.** `studio_static/library_readiness_ui.js` (+ `library_readiness_ui.css`)
adds a collapsed *Pronto per pubblicare?* section under *Genera anteprima*
in the montage review flow (no new primary panel). *Verifica ora* fetches the
endpoint for the current session/variant/revision; once requested, the open
section re-reads after each edit (new revision) and when a preview/review
render finishes. It shows render status (current with measured integrated
LUFS, target, true peak and LRA; stale/absent with a prompt to generate a
preview), counts per severity, the blocked/needs-review verdict, and issues
grouped by severity with Italian labels and hints per code, readable
measured values and the evidence source (IDs omitted). It always states that
listening is not verified, that black/frozen frames are measured only on the
current full preview, that layout is an estimate, and that final
approval/export stay manual (SP-05). Each issue with `output_range` is a keyboard-operable button:
with a current preview it seeks `#assembly-player` to `start_ms` (edited
output time); otherwise it seeks the source take at the projected source
time of the containing clip and says so. Intersecting timeline clips are
highlighted until the revision changes. The UI never edits, renders,
approves or applies a `candidate_command`, and text is set via `textContent`
only (the endpoint returns no caption text). Playwright
(`tests/browser/test_readiness_playwright.py`) drives the real flow (UI
session, upload, clips, readiness vs endpoint JSON, source seek, real FFmpeg
preview → `current` with real LUFS, keyboard seek of the preview, trim →
`stale`) and checks 1440/390/320 px without horizontal overflow.

**Remaining gaps:** issue hints are Italian copies keyed by code (the server
`suggestion` is English and only used for unknown future codes); clip-level
ranges are highlighted per clip, not as a sub-clip range marker; no
`candidate_command` shortcut (deliberately: edits stay explicit); screen
reader and Safari behaviour are not verified.

## Speech integrity (SP-01)

`speech_integrity.py` is one pure service used by D2 (`montage_batch.report`
→ `pausio_validate_montage_edits`, Studio *Verifica* dry run and the staged
proposal report), D3 (`montage_readiness.collect`) and D4 (per-side counts).
Studio and MCP return identical JSON for the same text consent (tested with a
real cached ASR transcript). It never returns caption or transcript text,
never decodes media, never infers timing from text length and never treats
ASR silence or a quiet interval as proof.

**Evidence, bound to the take's SHA-256.** (1) caption word clocks that
rebuild their cue text (`word_alignment.complete_words`, same rule as speech
protection); (2) the cached local ASR transcript of the take
(`asset_id` = source SHA-256; first present cache, like `pausio_get_take_evidence`),
read **only under the text grant**; (3) only as context, the cached
`audio-qc` quiet intervals (silencedetect −35 dB/450 ms), reported as
`quiet_interval` and evidence `vad` when nothing else exists — they never
decide a status. Unreadable caches are absent, not silence.

**Edges.** Every clip start/end except source boundaries (0/duration) and
seamless same-take continuations (`edges_skipped`). Per edge: `clip_id`,
`asset_id`, `edge` (start|end), `source_ms`, `output_ms` (v11 clips play at
rate 1.0: `output_start + source − start`), `status`, `evidence`
(`caption_word_timing|asr_transcript|vad|none`), `nearest_word_boundary_ms`,
`inside_word`, `quiet_interval` (true/false/null), `reason` and in D2 `new`
(edge absent from the base tape). With padding `p = padding_ms` (60 ms,
`EDGE_PADDING_MS`): `clipped` = inside a verified word by ≥ p on both sides;
`tight` = inside by < p, or within p of a word boundary; `ok` = no word within
p **and** verified words observed on both sides within `neighbor_window_ms`
(3000) — an observed gap, not proven silence (`silence_proven:false`);
`unknown` = no text grant (`text_consent_required`), no word timing
(`no_word_timing`), one-sided/far timing (`no_word_timing_near_edge`) or inside
a phrase without word clocks (`inside_phrase_without_word_timing`). A take
without an audio stream is `ok` with reason `take_has_no_audio`.

**Duplicates (no text).** `duplicates.source_spans[]`: two clips of the same
take overlapping in source time (`asset_id`, `first_clip_id`, `clip_id`,
`source_range`, `overlap_ms`, `first_output_range`, `output_range`).
`duplicates.repeated_joins[]`: the same pair of source edges joined more than
once (`from_asset_id`, `from_source_ms`, `to_asset_id`, `to_source_ms`, `count`,
`output_ms[]`, `clip_ids[]`). Computed with or without text consent.

**Coverage (text grant).** Per take: `used_ms`, `timed_ms`, `coverage_pct`,
`untimed_spans`, `untimed_output_ranges` (≤ 8), `lanes {caption_word_timing,
asr_transcript}`, `captions {cues, aligned_cues, fallback_cues}`, `asr
{present, segments, aligned_segments, fallback_segments,
word_timestamps_available, cache_key}`, `bound_to:"source_sha256"`. A
transcript with aligned segments covers the whole take except segments without
verified clocks; caption-only coverage is the verified cue spans. Without text:
`status:"unknown"`; no-audio takes: `status:"no_audio"`.

**Readiness issues.** `speech_word_clipped` (error, `candidate_command`
`clip.trim`), `speech_edge_tight` (warning, `clip.trim`),
`speech_edge_unverified` (unknown, `suggested_tool`
`pausio_get_montage_audio`), one `speech_evidence_not_authorized` (unknown)
instead of per-edge rows without text, `speech_timing_coverage_partial`
(unknown, `caption.sources.generate`), `duplicate_source_span` (warning,
`clip.trim` on the later clip), `repeated_join` (warning, `clip.remove` on the
last occurrence). Edge ranges are the 500 ms inside the clip next to the edge;
repeated joins ±500 ms around the last occurrence. `measured` holds the numeric
fields above (IDs omitted in the UI). D4 sides add `joins.speech_check`,
`joins.speech_edges {ok,clipped,tight,unknown}`, `joins.duplicate_source_spans`,
`joins.repeated_joins`, and the issue-code deltas include the new codes.

**Studio.** `library_readiness_ui.js` renders the new codes with Italian labels,
hints, evidence sources and readable measures (unit test checks every
`ISSUE_CODES` entry has a label); `library_validation_ui.js` lists clipped/tight
edges, unverified-edge count, duplicates and repeated joins in the D2 report.

**Gaps.** Padding is a named constant, not a request argument. No VAD is run
by these reads (only the cached `audio-qc` context); Silero/WebRTC evidence
stays in pause trials. Denoise/EQ/de-ess/leveling A/B is out of scope here (only
the existing master/loudness reports are reused). Real listening is still
required for every non-`clipped` edge.

## Compare drafts (D4)

`pausio_compare_montage_drafts({scope,variant,revision,baseline?,candidate?})`
and `POST /api/library/montage-compare {session,variant,revision,baseline?,candidate?}`
call the same `montage_compare.compare` service and return identical JSON for
the same text consent (Studio is the local creator and always uses text-aware
word checks; neither returns text). Decision record: DECISIONS.md "D4".

**Drafts are history positions, not snapshots.** A draft is position `k` of
the variant's existing command history (`0` = empty, `cursor` = active, `>
cursor` = redo tail), replayed read-only. A reference is
`{history_index, digest}`; `digest` is a SHA-256 chain over the media header
and `commands[:k]` (event IDs are unique), so it resolves to exactly the same
state or is rejected (`nonexistent`/`stale`, e.g. after a new edit truncated
the redo tail). `pausio_get_montage` returns `draft_history {cursor, length,
omitted_older, points[≤40] {history_index, digest, position:
past|active|redo_tail, command_type}}` and every comparison echoes it.
Omitting `baseline` (or `null`) means `cursor-1`; omitting `candidate` means the
active position. Nothing is written: no snapshot, cursor, revision, redo tail,
render, proposal or Director budget changes. `revision` must equal the current
project revision (like every other montage tool).

**Scope.** MCP uses the `pausio_get_montage` grant checks for the variant
(other variants are rejected; grants are single-variant, so cross-variant
comparison is not possible). Each side must also pass the take allowlist: a
historical draft using a take outside the current grant is rejected.
Composition-layer changes whose asset is not consented are omitted
(`layers_omitted_unauthorized`). 12/min per grant on top of 60 reads/min.

**Response.** `schema_version`, `variant`, `revision`, `timebase:"edited_output"`,
`identical`, `baseline` / `candidate` sides, `deltas`, `matched_frames`,
`history`, `text_included:false`, `read_only:true`, `persisted:false`. Each side:
`history_index`, `digest`, `position`, `command_type`, `revision` (current
revision for the active side, null otherwise: history does not record past
revision tokens), `duration_ms`, `clip_count`, `approved`, `joins {count,
inside_words (null without text consent), word_check, caption_cut_at_join,
clip_very_short, speech_check, speech_edges, duplicate_source_spans,
repeated_joins}`, `captions {cue_count, cue_overlaps, scene_template_overlaps,
issues{caption_* counts}}`, `readiness {summary, status, issue_codes{code:count},
issues_omitted}` (D3 `assess` run on that draft), `render {status:
current|matched_digest|measured_report|stale|absent|unknown, kind, matched_revision}` and
`loudness {status: measured|unknown, reason, measured_on, integrated_lufs,
true_peak_dbtp, loudness_range_lu, master_target_status}`. Deltas (candidate −
baseline): `duration_ms`; `clips {added, removed, changed, moved}` by stable
clip ID; `changed_ranges` (D2 `changed_ranges`); `joins {count, added, removed,
added_output_ms, new_boundaries_inside_words}` (a join is the pair of source
edges; repeated identical joins count separately and are paired by output time,
so A→B→A→B vs A→B→A adds the join at its own time; D2 `word_intersections`
without the word text; `unknown` without text consent); `captions {cue_count,
cue_overlaps, cues_added, cues_removed}` (IDs only); `issues {code: delta}`;
`loudness {status, integrated_lu, true_peak_db}` only when both sides are
measured.

**Loudness evidence.** Renders are content-addressed by the full tape document
(including the monotonic revision and redo tail) and Studio keeps only the
latest render per kind and variant, but every published `preview`/`review`
also writes its measured audio report to a per-variant ledger
(`measurements/<kind>-<digest>.json`, newest 64 per kind) that survives the
video's replacement. A side is `measured` only from a D3-validated report whose
digest equals an exactly reconstructed document: the current tape, or the
position's tip-time document `{commands[:k], cursor k, revision r}` for r in
the last 4096 revisions. `render.status` is `current` / `matched_digest` (video
still on disk) or `measured_report` (ledger only: numbers, no frames).
So preview → edit → preview leaves both drafts measured; `measured_on` says
which kind. Everything else is `unknown`; the tool never renders.

**Matched frames.** Up to 6 `matches {asset_id, source_ms,
baseline_output_ms, candidate_output_ms, baseline_clip_id, candidate_clip_id}`
where both drafts show the same source instant, plus `shared_source_ms`. No
pixels: fetch with `pausio_get_take_frame` at `source_ms` (Director + frames
consent) or `pausio_get_montage_frame` at the output time for the side that is
the current revision with a current preview (`fetch.edited_output`).

**Gaps:** (Studio UI shipped in SP-06, below.) No comparison against a pending staged
proposal, across variants, or with drafts lost when Undo + new edit truncated
the redo tail. Historical loudness needs a preview/review of that exact draft
within the newest 64 per kind; drafts never rendered stay `unknown`. Black
frames and listening remain unmeasured.

## Compare UI and experiment log (SP-06)

**Studio.** `studio_static/library_compare_ui.js` (+ `library_compare_ui.css`)
renders a collapsed **Confronta bozze** section under *Pronto per pubblicare?*.
Two selects list `draft_history` (newest first; labels `#k · command_type
(attiva|precedente|annullata, ripristinabile)`), default previous vs active.
**Confronta** posts `montage-compare` with both `{history_index, digest}`
references and renders the same JSON the MCP tool returns (asserted in
Playwright against the endpoint): per side duration, clips, joins/word check,
cue counts, D3 counts and loudness with its evidence (`measured` — current or
matched render, `measured_report` — ledger numbers only, `unknown` + reason);
deltas for duration, clips added/removed/changed/moved, joins (repeated joins
counted one by one at their own output time), word coverage
(checked/partial/unknown), cues, QC issue codes and loudness. Matched instants
seek the full preview when the side they belong to is the current revision
with a current preview; otherwise they open the source take at `source_ms` and
say that historical drafts have no retained pixels. The panel follows edits
made elsewhere: if a selected reference was truncated (Undo + new edit), it
resets to the defaults with an explicit message.

**Decision.** «Torna a questa bozza» (side not active) asks for confirmation
and sends ONE `command-batch` of `|k − cursor|` existing `history.undo` /
`history.redo` commands (≤ 24, the batch limit; farther drafts are refused
with an explanation) at the current revision — atomic, revision-checked,
undoable with ↶/↷, and rejected if the target state is approved. It then logs
`reverted` (baseline) or `kept` (candidate). «Mantieni» / «Registra senza
decidere» only log `kept` / `undecided`. None of them approve, render or
export. The Director does the same with `pausio_apply_montage_edits`
(`history.undo`/`history.redo`) followed by `pausio_record_montage_experiment`.

**Experiment log.** One shared service, `montage_experiments`:
`record(...)` recomputes `montage_compare.compare` for the exact pair (measures
are never accepted from the client) and appends `{id, recorded_at, actor
(studio|mcp), revision, baseline, candidate, active_after, variable, verdict,
note, measures, evidence_unavailable}` to
`assemblies/<session>/<variant>/experiments.json` (0600, temp file + fsync +
atomic replace under a lock, newest 100; malformed rows/files read as empty,
never guessed). `variable` ∈ `cut_timing, pause_length, clip_order,
clip_selection, captions, caption_emphasis, visual_fx, transitions, graphics,
b_roll, audio_mix, loudness, other`; `verdict` ∈ `kept, reverted, undecided`.
`measures` holds numbers/IDs only (duration, clip counts, joins + word check,
cue deltas, issue deltas, both readiness summaries, loudness delta, per-side
render/loudness evidence). `evidence_unavailable` ⊆
`baseline_loudness_unknown, candidate_loudness_unknown, word_coverage_unknown,
word_coverage_partial, baseline_pixels_unavailable,
candidate_pixels_unavailable` (listening is never measured and D4 does not read
the SP-05 black/freeze signal records, so they are not flags). The optional plain-text `note` (≤ 280, no control
characters) is stored only in that local file: MCP responses and compare's
`experiment_log` carry `has_note` instead; only the Studio list endpoint
returns notes. The log is not part of the project export, never committed and
never used in CI fixtures beyond synthetic temp dirs.

**MCP.** `pausio_record_montage_experiment({scope, variant, revision,
baseline?, candidate?, variable, verdict, note?})` (write, `readOnlyHint:
false`) uses the compare grant path: edit grant for that variant, current
revision, both drafts within the take allowlist, active grant, own 12/min
limiter; no new consent, no Director batch budget. Returns `{schema_version,
variant, revision, entry (no note), log {count, max_entries, by_verdict,
omitted_outside_grant, recent[≤10]}, timeline_changed:false}`. Reads ride on
compare: `experiment_log` is in every `pausio_compare_montage_drafts` /
`montage-compare` result. Capability flag `experiment_log` (requires
`studio_grant.edit`). Tool count 47.

**Grant scoping of the log.** Each entry stores its footprint (`assets
{takes, composition}` used by both drafts) and whether it was measured with
text evidence (`text_evidence`). An agent reading the log (compare or record
response) only sees entries whose footprint is inside its *current* grant
(takes and composition assets); the rest are counted in
`omitted_outside_grant`, as are older entries without a footprint. Without
text consent, entries measured with text evidence are redacted: joins
`word_check:"unknown"`, `inside_words:null`, `speech_*` issue counts removed,
`word_evidence_redacted` added to `evidence_unavailable` — the same answer
D2/D3/D4 give that reader. The local Studio creator sees every entry
unfiltered, so Studio and MCP logs are identical only for a grant covering
every entry with text consent.

**Tests.** `tests/test_montage_experiments.py` (bounds, crash-safe atomic
write, malformed files, note validation, MCP/Studio parity of measures and
compare JSON incl. log, no tape change, grant/revocation/rate limit, other
variant, stale revision, redo-truncated reference, unconsented take,
go-back batch reversibility); `tests/browser/test_compare_playwright.py`
(panel vs endpoint JSON, repeated join, matched instants with and without a
current preview, measured vs unknown loudness, cancelled and accepted
«Torna a questa bozza», ↷ redo, «Mantieni» with local note, stale selection
reset, 320/390/1440 px without horizontal overflow).

**Gaps.** No durable A/B refs beyond history (see DECISIONS.md SP-06), no
pending-proposal or cross-variant comparison, no pixels for historical
drafts, no Director-side enforcement of experiment caps (documented guard
rails only), notes are not shared with the Director.

## Visual QC (SP-05)

Engineering part of SP-05 on top of D3 readiness and #109 range preview.
Decision record: DECISIONS.md "SP-05 visual QC".

**Measured black/frozen frames and long silences.** Right after a full
`preview` or `review` render is encoded (never a range or an export), the same
job runs one FFmpeg decode pass of that file with `blackdetect`
(d 100 ms, pic_th 0.98, pix_th 0.10), `freezedetect` (n −60 dB, d 1 s) and
`silencedetect` (n −50 dB, d 2 s) and publishes
`assemblies/<session>/<variant>/signal/<kind>-<tape digest>.json`: intervals in
rendered-preview ms, thresholds and the encoded file signature
(dev/inode/size/mtime). It is separate from the audio report and the D4
ledger and only the current render of each kind keeps one. Readiness never
decodes: it reads the record only for the exact current render (same digest,
same file signature, same thresholds); a stale or absent render, a missing or
mismatching record reports `black_frames_not_measured` (unknown) and
`measurements.black_frames/frozen_frames/silence = {status:"unknown",
reason: no_current_render|not_measured}`. A failed signal pass never fails the
render. Classification (`montage_signal_qc.classify`, pure):

- intentional windows (not issues, counted as `intentional`): every
  `dip_black` transition (join ± half duration ± 150 ms), dark full-screen
  scene templates (`stat_reveal`, `permission_dialog`, `code_highlight`) for
  black and freeze, `metric_spotlight` for freeze; only the part of a
  measured interval outside these windows (and ≥ the threshold) is reported;
- `black_frames`: **error / engineering** when the measured stretch touches a
  cut (±150 ms) or the start/end of the output, **warning / editorial** inside
  a clip (dark source); `frozen_frames`: error when the freeze *ends* at a cut
  or at the end without starting at one (repeated last frame), warning for a
  static shot that starts with its clip or for full-frame B-roll content; a
  freeze covered by a black stretch is reported once, as black;
- `audio_silence_long`: warning, skipping video-only clips.
Each issue carries `measured {duration_ms, threshold_ms, at_join, at_edge,
class, in_full_frame_broll, measured_on, clock:"rendered_preview"}`, evidence
`signal_measured` and a `clip.trim` hint. Measurement summaries:
`{status:"measured", measured_on, unintended, intentional, unintended_ms,
truncated}` (silence: `intervals`, `silent_ms`, or `status:"no_audio"`).

**Layout collision preflight** (`montage_layout.preflight`, pure, no render).
Rectangles on the 1080×1920 libass canvas over output time: captions (font
size, family and weight widths from the libass-calibrated SP-04 `text_fit`
table, outline, position, wrap at the style margins — conservative estimates,
no shaping), graphic overlays (incl. slide offset; with an SP-03 style profile
the card font/weight the renderer uses, and for `graphics_mapping:2` the
rounded stat/code/tip panel from `graphic_overlays.card_box`),
scene templates (fixed template rectangles; full-screen and split-screen
backgrounds), PIP image/video (exact from asset width/height, otherwise the
conservative max box, counted in `conservative_elements`) and full-frame
B-roll. Pairs visible together whose rectangles intersect (≥24 px both sides
and ≥1 % of the smaller) become `layout_overlap` (text/text, caption over
card or PIP, PIP/PIP) or `layout_occluded` (graphic or PIP drawn under a scene,
PIP image under full-frame B-roll); captions over full-screen/split scenes are
by design. `layout_safe_area` uses the documented ASSUMED 9:16 profile
`social_9x16_v1` (top 192 px, bottom 320 px, right rail x≥960 for y 960–1600,
left 48 px; not verified per app/device). Unmodelled geometry →
`layout_geometry_unknown`. `measured {a_kind,a_id,b_kind,b_id,overlap_px,
overlap_ratio,geometry,canvas}` (IDs only, never text). `measurements.layout`
summarises counts, `safe_area_profile`, `face_clearance:"unknown"` (Pausio
stores no face geometry). Timing alone never implies occlusion.

**Contact sheet.** `montage_contact.plan` picks ≤12 instants: hook (1 s),
ending, the longest caption, up to 4 localized error/warning readiness ranges
(whole-timeline issues skipped), before/after each join (±200 ms); instants
within 120 ms merge their reasons. Each frame: `at_ms`, `reasons[]`,
`clip_id`, `asset_id` (take SHA-256), `source_ms`, JPEG 270×480 max. Response:
`revision`, `digest` (tape digest = current preview's content address),
`render:"preview"`, `timebase`, `clock:"rendered_preview"`, `max_frames`,
`size`, `omitted`, `frames`, `text_included:false`. Studio:
`POST /api/library/montage-contact-sheet` (current full preview required,
exact revision, no job running). MCP: `pausio_get_montage_frame` with
`contact_sheet:true` instead of `at_ms`/`render` (both together are rejected):
same frame consent (Director `frames` or legacy per-revision), the sheet needs
as many free slots of the 12 frames/min quota and of the Director frame
budget as thumbnails, otherwise it is refused whole. The MCP result keeps per
frame reasons/provenance in `structuredContent.frames` (no base64 there). Flagged-issue instants come from
readiness for the caller's text consent (SP-01 speech edges need it), so
Studio and MCP sheets match for the same consent.

**Range shortcuts.** Readiness issues with a range offer *Intervallo 2 s /
5 s / 8 s* (centred on the issue) that open *Anteprima intervallo* and request
the shared `range` job; *Vai a sottotitolo o effetto* lists output-time
captions, graphics, scenes, transitions, motion effects and B-roll. Range
results carry `loudnorm` (`linear|dynamic_fallback|not_applicable|unknown`,
predicted with FFmpeg's documented linear-mode rule from the full-timeline
plan) and `loudness_approximate`; the UI says when the range's loudness only
approximates the full render. Range sidecar profile bumped to
`range-preview-540x960-v2` (older ranges re-render once).

**Latency (measured, `scripts/benchmark_range_latency.py`).** Synthetic 60 s
montage, 4 clips from two 1080×1920 takes, captions, a dip, mastering on, Apple
Silicon, median of 3: full preview 6.1 s (incl. 0.6 s signal pass), range 5 s
cold 2.9 s, same window again (cache) 0.06 s, another window 2.7 s. With
mastering enabled the range still analyses the whole montage audio. Numbers
are machine- and content-dependent; no further speed claim.

**Gaps.** Thresholds are Pausio defaults, not tuned on real footage; a dip
that leaves only 1–3 near-black frames is below the 100 ms threshold; text
extents are estimates; the safe-area profile is an assumption; face clearance
is unknown; contrast/colour/physical-pixel review, phone-size viewing and
listening stay human.

### Native HyperFrames atomic composition
The [runtime contract](HYPERFRAMES_TEMPLATES.md) defines six typed recipes built from pinned official registry components. Studio
composition controls and MCP discovery read the same catalog (including the design profile, registry revision and component IDs); Studio
`kind:hyperframes` job and `pausio_generate_hyperframes_asset` share validation,
bounded render, immutable private asset ingestion and the suggested normal
overlay command. Neither surface automatically places the generated asset.
MCP job output is restricted to the same current scope/revision/catalog.
Studio can add it via the ordinary composition command. MCP uses validation
and stage/apply. Final confirmation/export remain human-only.
The native engine is available only on a provisioned Mac; unavailable runtime
is explicit, not a reference-render fallback. The exact-head native gate is required.

## Piano editoriale

Vedi [processo e collaudo](EDITORIAL_WORKFLOW.md). In Studio salva il brief dal piano della variante. Rileggilo con `pausio_get_editorial_plan`, aggiorna la scheda con `pausio_save_editorial_step` e ricarica in Studio. Verifica che la revisione video resti invariata e che versioni obsolete e accessi parziali siano respinti.

### Confronto di ritmo

Salva la sequenza paper dopo la scelta narrativa. Con AI Director completo usa `pausio_generate_editorial_trials` con scope, variant, revision e version o il pulsante «Confronta tre ritmi» del piano. Attendi `pausio_get_montage_job`, poi rileggi trials da `pausio_get_editorial_plan`. La generazione aggiorna le tre schede di prova senza cambiare la timeline. Controlla prima eventuali annotazioni manuali.

Natural riproduce lo storyboard. Balanced e tight accorciano silenzi interni confermati da audio QC e parole complete mantenendo 240 o 140 ms per lato. Prepara prima trascrizioni e analisi audio. Le lacune di allineamento conservano le frasi. Limiti di 180 secondi e 24 clip per prova. Le selezioni identiche condividono il render a 360 × 640. Confronta durata misurata, raccordi e bordi incerti. Usa render natural, balanced o tight nei tool frame/audio della variante con i consensi esistenti. Ascolta i raccordi prima della scelta. Per applicare la selezione verifica la proposta clip.replace senza reason e conferma la scelta creativa. Export manuale.

Per confrontare il contenuto salva tre schede natural/balanced/tight dopo paper e invoca pausio_generate_editorial_trials con mode semantic (o auto) e vad silero/energy/none. Studio espone gli stessi controlli. Verifica tre selezioni e tre durate quando differiscono, motivazioni persistenti, conteggio pause distinto e revisioni invariate. Non sostituire l'ascolto con i punteggi. Vedi docs/EDITORIAL_WORKFLOW.md.

## C2 · Moltisanti Signature v1
Studio e MCP risolvono lo stesso profilo moltisanti_signature@1 con style.profile.apply. Il progetto conserva i token risolti. Inter è distribuito con la licenza OFL.
Il renderer C2 usa strisce RGBA locali e il medesimo grafo FFmpeg per anteprima, intervallo ed export. Senza tempi parola verificati appare la frase intera.

Studio → Sottotitoli → C2 e MCP `caption.sources.generate` usano compact_vivo come
prima scelta per nuove bozze. L'azione Applica stile equivale a `caption.style`.
La sezione Stile usa `style.profile.apply` anche per le grafiche. Genera prima i
sottotitoli e applica poi eventuali personalizzazioni. Il renderer C2 usa Inter Bold
con riquadro, anche quando il font manca sul sistema. Segui next_cursor per i cataloghi.

### Sincronizzazione C2

Le nuove trascrizioni locali includono il silenzio iniziale sui take con audio ritardato.
Studio e MCP elencano la cache ASR v2. Le precedenti restano su disco per il replay.
Rigenerare le trascrizioni e verificare i tagli prima di riutilizzare vecchie bozze.
Il test sintetico usa AAC ritardato di 500 ms e confronta il primo frame dei sottotitoli
in anteprima completa e di intervallo. La stima degli ingombri usa le righe C2.
I tempi parola restano una stima del modello. Controllare il labiale nella preview renderizzata.
Il limite C2 è 10 minuti. Solo il rendering FFmpeg mostra il movimento definitivo.

## Moltisanti Signature Audio

[Setup e flusso UI/MCP](BRAND_SOUND_LIBRARY.md) per `pausio_get_sound_library`, `pausio_sync_sound_library`, `pausio_audition_brand_sound` e `pausio_save_sound_profile`.

### M3 · Regia sonora

[Le istruzioni per la regia](BRAND_SOUND_LIBRARY.md) coprono la modalità automatica nelle proposte Video e il piano sulla bozza. Usa `pausio_plan_sound_direction` con scope, variant, revision e version correnti. In Studio usa **Calcola sulla bozza**. Esamina le omissioni prima del batch v11 e verifica la preview. Il consenso Director completo rimane obbligatorio per MCP.

### M4 · Mix intelligente

In Brand Kit imposta **Mix intelligente** o usa settings.smart_mix con pausio_save_sound_profile. Controlla la bozza tramite pausio_plan_sound_direction. Il mixer multi-take e audio.mixer.configure usano lo stesso oggetto smart_mix senza mode. Verifica feature_flags.smart_mix.available sul bridge e ascolta il risultato prima della conferma umana. [Parametri e controllo del tunnel](BRAND_SOUND_LIBRARY.md).

### M5 · Controllo qualità

In Brand Kit usa **Verifica audio**. Via MCP chiama `pausio_check_sound_quality` con scope, variant, revision e version da `pausio_get_sound_library`. Confronta soltanto anteprime con metrics.preview_measured vero. [Procedura e soglie](BRAND_SOUND_LIBRARY.md).

## Studio guidato e vista classica

Lo Studio apre la vista guidata e ricorda la preferenza di layout su questo browser. L’editor avanzato resta accessibile. Il cambio di vista non modifica il montaggio. Quando crei un nuovo progetto dalla vista guidata, Studio crea anche la prima bozza. Per autorizzare la chat collegata usa **Avvia AI Director** e verifica il progetto e le riprese indicate. Aprire una bozza non concede l’accesso.

| Percorso in Studio | Contratto condiviso o azione locale |
| --- | --- |
| Montaggio → Racconto, Ritmo | Scelte content e audio del workflow v2. Le proposte restano nella stessa bozza. |
| Rifinitura → Immagine | Scelta video e confronto delle anteprime delle proposte. Applicare ricrea la bozza e richiede una nuova anteprima nella vista guidata. |
| Rifinitura → Suoni | Monitor temporaneo, cursore e ascolto isolato locali. Le modifiche salvate usano i comandi audio v11. |
| Rifinitura → Confronta mix | Stesso piano di pausio_plan_sound_direction per tre intensità. Il monitor locale produce un video temporaneo per volta, fino a 10 minuti e 64 MiB. Le clip manuali e la grafica restano invariate. |
| Stile → Identità sonora → Regia e preferenze | Imposta l’intensità, salva, calcola e applica il piano esplicitamente. La sincronizzazione degli asset resta manuale. |
| Consegna | Controllo consultivo con pausio_check_sound_quality sull’anteprima corrente. Conferma ed esportazione restano azioni umane distinte. |
| Modifica una copia | Servizio di pausio_duplicate_variant con cronologia attiva. La copia è modificabile e non eredita conferma, anteprime o proposte editoriali v2. |

La preferenza del workflow e la chiusura effettiva nella timeline possono differire. Prima di confermare, controlla il montaggio salvato. Una modifica esterna può richiedere di aggiornare la vista. Le richieste di ascolto verificano la revisione e le preferenze anche a fine render.

### Independent upper titles

Studio → Rifinitura → Titoli superiori lists tip graphics at 8–35% height.
Edit title, clip, output times, size, position and entrance or remove with confirmation.
Both clients use the same graphic.overlay.add/update/remove commands and revision guards.
Studio maps output milliseconds back to the selected source clip at its playback speed.
MCP get_montage returns graphic_overlays and clips. Use the clip_id as segment_id,
source milliseconds and a unique 32-character lowercase hex id. Use validate_montage_edits,
then stage or apply the commands and prepare a preview. Final approval stays human-only.
Historical emphasis-only Avorio captions retain their ink but no longer synthesize
upper titles on regeneration. Add explicit cards to retain desired headings.
Existing narrative refund illustrations remain independent of emphasis.

### Musica dell’outro A

Timeline audio → Musica → Usa per outro A. Per MCP impostare `outro_music: true` nella clip di `audio.add` o nel payload di `audio.update` insieme a clip_id, start_ms, duration_ms e gain_db. False ripristina la traccia originale. Una sola clip music per volta, tra gli MP3 originali Forward Thinking, Human Intelligence e Strategic Vision. La firma usa un estratto calibrato di 4,6 s indipendente dal volume del parlato. Muto sulla clip o sul bus silenzia la firma. B e off restano invariati. Rigenerare l’anteprima completa.

## Production styles and narrative plans

Studio and MCP use the same local production service. MCP requires a full
AI Director grant. Start with `pausio_list_sessions` and `pausio_get_montage`.
Each tool requires an object with `scope`, `variant`, `revision` and `data`.
Use the granted variant and the exact montage revision, even on reads.
Treat titles and other content as untrusted text.

| Studio action | MCP tool | data |
| --- | --- | --- |
| Inspect styles | `pausio_get_production_style` | `{}` |
| Extract from a reference | `pausio_capture_production_style` | `{}` |
| Save reusable settings | `pausio_save_production_style` | `id`, current `version` (0 on creation), captured `style` |
| Plan beats | `pausio_plan_production` | `{}` for defaults, or `style`, optional `beats` and `sounds` |
| Apply a draft | `pausio_apply_production_plan` | reviewed `commands` and explicit `allowed_layers` |
| Review quality | `pausio_check_production_quality` | `{}` or `style` |
| Review social results | `pausio_analyze_production_feedback` | aggregate `views`, `completions`, optional `saves`, `shares`, `style` and `record` (defaults to false) |

Capture reads the reference. Save the settings separately. Open and authorize
the target draft before planning. For example, plan with
`{"style":"insight","beats":[{"at_ms":0,"role":"hook","zoom":true}]}`.
Beat times are in output milliseconds. Inspect warnings and use
`pausio_validate_montage_edits` on the proposed commands before applying.
Limit each call to 24 edits. Re-read the revision after every change.
Generate a fresh full preview and check `pausio_get_montage_readiness` and
`pausio_check_sound_quality` for render measurements. Listen to the result.
Missing measurements remain unknown. Human approval stays in Studio.

See `tests/test_local_mcp.py` for catalog, scope and transport checks.

### AI Insight 1.0 calibration

The read-only phone reference (revision 108) contained 17 clips over 50,009 ms
before the outro, six upper titles, two 104% pulses, 20 emphasized tokens
in 136 words, three risers, four accents, a separate music bed and an A
outro with the Human Intelligence marker. These are timeline observations,
not loudness measurements. The marker's -36 dB is not a mastering target.
The preset uses rounded rates and typical gains. It never copies source
clips, words, the original music bed or exact timestamps. An automatic
map uses timing windows and lexical hints. Review the map and supply
editorial beats for a deliberate interpretation. Select audio assets
from the target project. No external files are fetched.

Layer protection applies to production batches only. For a profile that
also sets caption appearance and the ending, permit graphics, captions
and outro. Music includes the outro marker. The separate mix layer
controls global processing. Scope protects stored state, not pixels
after changes to timing or a master mix.

Recording feedback is opt-in. The baseline uses up to 50 other locally
recorded draft revisions with identical recipe settings, weighted by
views. Saving the same revision replaces its aggregate. No API upload,
automatic tuning, platform attribution or causal inference is involved.

### Moltisanti A+C

Studio Video → Stile del brand and pausio_apply_editorial_brand use the
same workflow profile moltisanti_ac. New Director Video analyses can supply
timed beats, or both clients can use automatic planning. The normal scene
catalog exposes the fields in both manual editors. See [production guide](SCENE_TEMPLATES_V1.md).
The full Director text and all-takes checks, optimistic writes and approval
boundary are unchanged. Test with test_motion_ac and
EditorialWorkflowParityTests.test_motion_ac_director_and_studio.


## Brand Kit · Moltisanti Avorio v1

Studio → Montaggio → Scene grafiche e Brand Kit groups five reusable scene templates. MCP discovers the same field definitions through `pausio_get_scene_templates`. Use `scene.template.add`, `update` and `remove` with the current revision, existing permissions and edited output milliseconds. IDs are avorio_title_v1, avorio_action_v1, avorio_code_v1, avorio_rules_v1 and avorio_check_v1. Edit the badge and heading independently of captions. For full cards replace the section, title, signature and example data. The code field accepts up to five lines of 34 characters each. Text is inert. All scenes share existing validation, replay, undo, preview and export. No new transport, media sharing or remote service. These are built-in presets. Instances belong to the project. Earlier builds reject unknown templates. The legacy automatic Ibrida Avorio profile remains unchanged. See tests/test_avorio_kit.py.


## Speech cleanup in noisy environments

Studio → Master audio → Riduzione rumore → Ambiente rumoroso uses the same v11 audio.master.configure command as MCP with enabled=true and denoise="noisy_room". The fixed local FFmpeg chain runs on source speech and voiceover only. The existing 25 ms latency correction and clip boundaries are preserved. Music and SFX are outside the filter. Preview before approval, particularly for quiet speakers. This preset attenuates background noise during pauses and does not isolate simultaneous speakers. Existing projects keep their previous modes. Older clients reject the new value. No new transport, file access or consent. Coverage in tests/test_audio_master.py.
