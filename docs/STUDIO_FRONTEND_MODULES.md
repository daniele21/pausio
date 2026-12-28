# Studio frontend — boundaries and lightweight modules

> **Archiviato (2026-12-28, switch a v3).** Questo documento descrive i moduli frontend classici di `studio_static` (script differiti di `/` e `/library`), rimosso quando Studio v3 è diventato l'unica UI su `/` (ADR «Switch to v3 at `/`» in [DECISIONS.md](DECISIONS.md)). Resta come storico delle decisioni e del formato dei dati; per il comportamento attuale vedi [PRODUCTION_TREE_PLAN.md](PRODUCTION_TREE_PLAN.md), [PRODUCTION_TREE_API.md](PRODUCTION_TREE_API.md) e [PRODUCTION_TREE_PARITY_CHECKLIST.md](PRODUCTION_TREE_PARITY_CHECKLIST.md). Il frontend attuale è l'app React/TypeScript di `studio_web/` (entry `studio.html`, sorgenti in `studio_web/src/studio/`), compilata in `src/pausio/studio_static/app/`.

Pausio uses plain deferred JavaScript served by the loopback-only Studio server.
There is **no npm installation, bundler or framework dependency**.

## What goes where

- `app.js`: shared project state, editing command transport, video player and global workspace coordination. Existing legacy sections should be moved incrementally, not expanded casually.
- `audio_monitor_ui.js`: live voice/FX monitoring, per-bus gain/mute controls, mixer preview. It is loaded **before** app.js so the existing controller can call `setupAudioMixer()`. It never implements a second FFmpeg renderer or a different command history.
- `visual_fx_ui.js`, `visual_transition_ui.js`, `graphic_overlay_ui.js`, `image_overlay_ui.js`, `editorial_ui.js`: individual inspectors, all calling the same validated `/api/command` endpoint.
- `capture.js`: mobile/desktop recording and teleprompter; separate capture page.

## Rules for the next changes

1. Prefer small cohesive files. New effects belong in a focused Python processing module plus their UI inspector, not in new branches of `studio.py`/`app.js` unless wiring is unavoidable.
2. No new runtime package for behavior already supported by Python stdlib, FFmpeg and the browser.
3. Do not introduce duplicate timeline/edit state. Use the project revision and serialized command tape.
4. Move legacy code by *behavioral extraction*: no logic changes in the same PR, verify HTTP static-asset availability and full Playwright editor flows.
5. Next candidates: timeline UI/scrubbing and Studio job orchestration. Do not split purely to chase line counts; explicitly check dependencies and lifecycle first.

- `library.js`, `library.css`, `library.html`: session workbench within Studio,
  backed by `studio_library.py` and the same `ProjectTape`/`media.render` engine.
  Browsing selection is ephemeral; clip edits are typed v11 events and all
  authoritative timeline state comes from the server. No framework/dependency.


- `library_audio_ui.js`: focused inspector for the independent v11 session
  workbench (not the single-source live audio player). It receives the
  existing library command dispatcher and current canonical project;
  browser form drafts are ephemeral, actual render audio is from FFmpeg.

- `library_evidence_ui.js`: focused ephemeral interval/consent selection,
  local package review and bounded download lifecycle. No separate timeline
  state, no chat networking, no automatic action on a montage. Revoke local
  playback URLs on discard/replacement/session switch. Requests use the
  existing same-origin Studio transport.

- `library_readiness_ui.js` + `library_readiness_ui.css`: read-only D3
  publication readiness section (collapsed, under *Genera anteprima*). It
  calls `POST /api/library/montage-readiness` for the current revision, keeps
  only the last report as ephemeral view state, seeks the rendered preview or
  source take for an issue range and highlights timeline clips. It never
  edits, renders or approves. Loaded before `library.js`, which calls
  `readinessUI.draw(project,busy,key)` once per draw.
- `library_contact_ui.js` + `library_contact_ui.css` (SP-05): collapsed
  *Foglio provini* section under *Pronto per pubblicare?*. It posts
  `montage-contact-sheet` for the current revision (enabled only with a current
  full preview), shows ≤12 thumbnails with reason and edited-output time and
  seeks `#assembly-player` on click; the sheet is dropped when the revision
  changes. Loaded after `library_range_ui.js`, before `library.js`, which calls
  `contactUI.draw(project,busy,key)` once per draw.
- `library_range_ui.js` + `library_range_ui.css`: collapsed *Anteprima
  intervallo* section under *Genera anteprima*. It posts the shared `range`
  job (centre from a time field or the full-preview playhead, 2/5/8 s), plays
  only ranges the server lists in `project.preview_ranges` for the current
  revision, unloads them with an explicit message after undo/edit and shows
  request/job errors. No timeline state or client-side renderer. Loaded before
  `library.js`, which calls `rangeUI.draw(project,job,busy,key)` once per draw.
  SP-05: `rangeUI.focus(centerMs,durationMs,label)` is the one go-to shortcut
  (readiness issues receive it as `openRange` for 2/5/8 s buttons; the *Vai a
  sottotitolo o effetto* select maps captions/effects to output ms) and the
  status shows when range loudness is approximate (`loudnorm`).
- `library_compare_ui.js` + `library_compare_ui.css`: collapsed *Confronta
  bozze* section under *Pronto per pubblicare?*. Reads `montage-experiments`
  (history list + local log) and `montage-compare` (D4 JSON) for two
  history references; keeps only the last result as view state. «Torna a
  questa bozza» is a confirmed `command-batch` of existing
  `history.undo`/`history.redo` commands, «Mantieni» only posts
  `montage-experiment`. Never approves, renders or exports. Loaded before
  `library.js`, which calls `compareUI.draw(project,busy,key)` once per draw.
- `library_command_editor_ui.js` + `library_command_editor_ui.css`: collapsed
  "Comandi avanzati" batch editor in the montage timeline panel. Forms are
  generated from the MCP command descriptors (`command-descriptors`); the
  batch draft is ephemeral; "Verifica" calls the read-only `command-dry-run`
  and renders it with `library_validation_ui.js`; "Applica" uses the existing
  `command-batch` mutation. No second edit state, no client-side validator
  standing in for the server.
- `library_caption_group_ui.js` + `library_caption_group_ui.css`: SP-02
  caption grouping inside the montage caption panel. Per source cue a
  collapsed *Dividi o unisci* (timing status, *Dividi qui* per word, split
  instant only for untimed cues, *Unisci al successivo*) sending typed
  `caption.split`/`caption.merge` through the shared `command` transport, and
  a collapsed *Raggruppamento automatico* that reads `caption_grouping` from
  `montage-readiness`, verifies with `command-dry-run` and applies with
  `command-batch`. Proposal is ephemeral view state tied to the revision.
  Loaded before `library_edit_ui.js`; `library.js` passes it as `groupUI`.
- `library_style_ui.js` + `library_style_ui.css`: collapsed **Stile**
  section above *Genera anteprima* (SP-03). One radio choice per profile from
  `project.style_catalog`, collapsed bounded customization, **Mostra
  modifiche** via the read-only `command-dry-run` (`style_changes`), then
  **Applica stile** (typed `style.profile.apply`, enabled only for the exact
  previewed draft and revision). Ephemeral draft only; undo is the shared
  history. Loaded before `library.js`, which calls
  `styleUI.draw(project,busy,key)` once per draw.

- `library_recipe_ui.js` + `library_recipe_ui.css`: collapsed **Ricette scena**
  inside the *Scene grafiche* panel (SP-04). Layout/momento selects and typed
  slot fields from `project.recipe_catalog`, **Anteprima (verifica)** via the
  read-only `command-dry-run {recipe}` (commands, issues, fallbacks, geometry
  facts), then **Applica ricetta** sends exactly `recipe.commands` through
  `command-batch`, enabled only for the previewed request and revision.
  Loaded after `library_style_ui.js`; `library.js` calls
  `recipeUI.draw(project,compositionAssets,busy)` once per draw.
