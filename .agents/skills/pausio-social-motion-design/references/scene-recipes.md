# Scene recipes (SP-04) — working examples

> **Since the switch to v3** the variant-bound montage tools were removed (Appendix A of docs/PRODUCTION_TREE_PLAN.md): `pausio_validate_montage_edits` → `dry_run` of `pausio_propose`/`pausio_derive_proposal`; `pausio_get_montage_readiness` → `pausio_get_readiness` (node); `pausio_prepare_montage_preview` → `pausio_render_proposals` (kind `preview`/`excerpt`); `pausio_get_montage_frame`/`_audio` → `pausio_get_proposal_frame`/`_audio`; `pausio_get_montage_job` → `pausio_get_job`; `pausio_get_montage` → `pausio_get_proposal`/`pausio_get_overview`. Arguments are `scope` plus `node_id`(s), never `variant`/`revision`. **Gap:** no v3 tool expands a recipe any more (it was a `pausio_validate_montage_edits` option); the examples below show the exact commands and geometry to write by hand in a look proposal (`pausio_get_scene_templates` still lists the recipes). Tracked in the parity checklist (A10).

A recipe is a read-only plan, not a command: Pausio expands it into ordinary
`graphic.overlay.add`, `scene.template.add` and `image.overlay.add` rows plus a
geometry report. Source of truth: `src/pausio/scene_recipes.py`; catalog in
`pausio_get_scene_templates` → `recipes` (Studio: *Scene grafiche → Ricette
scena*).

| Layout | Beats | Use when |
|---|---|---|
| `speaker_only` | hook, keyword, lower_third, takeaway | the face carries the moment; one short card |
| `speaker_corner_evidence` | evidence, stat, comparison | a source, image or number supports what is said, face stays visible |
| `fullframe_evidence_then_speaker` | evidence, stat, comparison | a 1.5–3.5 s takeover is worth losing the face (rare) |
| `intentional_split` | stat (percentage + 3 points) | the viewer must read points while listening (5–7 s; speaker cropped) |

Plan beats from the transcript with a reason each (the hook question, the
claim that needs a source, the one number, the takeaway). Two to four beats
per minute is plenty; never one per cut.

## 1. Dry-run the recipe

```json
{"tool": "pausio_validate_montage_edits", "arguments": {"scope": "…", "variant": "…", "revision": 7,
  "recipe": {"recipe_version": 1, "layout": "speaker_corner_evidence", "beat": "stat",
             "start_ms": 4000, "duration_ms": 2800,
             "slots": {"value": "1.379", "unit": "segreti", "source": "Rapporto annuale", "date": "2024"}}}}
```

Real result under `editorial_explainer` (graphics_mapping 2) on a synthetic
10 s montage, trimmed:

```json
{"ok": true,
 "commands": [
  {"type": "graphic.overlay.add", "payload": {"graphic": {"id": "6fcf35e1eb3ad50c3a3f65596f6b840e",
    "segment_id": "1111…", "start_ms": 4000, "end_ms": 6800, "text": "Fonte: Rapporto annuale · 2024",
    "kind": "tip", "animation": "fade", "x_pct": 32, "y_pct": 13, "font_size": 36, "color": "#FFFFFF"}}},
  {"type": "graphic.overlay.add", "payload": {"graphic": {"id": "95847423615fb9f308d691d95f76d222",
    "segment_id": "1111…", "start_ms": 4000, "end_ms": 6800, "text": "1.379 segreti",
    "kind": "stat", "animation": "pop", "x_pct": 30, "y_pct": 18, "font_size": 60, "color": "#FFCD65"}}}],
 "layer_order": {"bottom_to_top": ["speaker_video", "image_overlay", "captions", "graphic_overlay"]},
 "geometry": {"safe_area_px": {"top_px": 154, "bottom_px": 1613, "side_px": 65},
   "captions": {"status": "checked", "band_px": {"y_top": 1403, "y_bottom": 1593, "assumed_lines": 2},
                "overlapping_command_indexes": []},
   "face": {"status": "unknown", "reason": "no_face_data"},
   "text_fit": [{"command_index": 1, "font_family": "Georgia", "status": "fits", "font_size": 60,
                 "width_px": 341, "max_width_px": 880}],
   "timing": {"entrance_ms": 280, "hold_ms": 2268, "exit_ms": 252, "dwell_needed_ms": 2650}},
 "fallbacks": ["anchor_adjusted_to_safe_area"],
 "issues": [{"code": "dwell_short", "severity": "warning", "message": "Il testo resta visibile troppo poco…"}]}
```

Read it: `dwell_short` → lengthen to ~3.2 s or drop the source eyebrow's extra
words. The accent `#FFCD65` and Georgia come from the profile; under
`clean_tech` the same request gives the same IDs/text/timing with `#4DE3FF`.

## 2. Fix errors, then stage the commands unchanged

Errors also appear in `errors` (`recipe_<code>`), so `ok` is false until fixed.
A lower third with captions raised to 62 %:

```json
{"errors": [{"index": 1, "type": null, "code": "recipe_caption_overlap",
             "message": "L'elemento si sovrappone alla fascia dei sottotitoli."}]}
```

Move captions back down or drop the role line. Then stage/apply
`recipe.commands` exactly as returned (do not edit IDs); a second apply of the
same commands fails closed. Render a preview or a range over the beat and look
at entry, middle and exit frames (`pausio-visual-qa`).

## Evidence without an image

```json
{"commands": ["Fonte: Rapporto annuale · 2024-03", "Segreti in repo pubblici"],
 "fallbacks": ["missing_media_text_card"],
 "issues": [{"code": "missing_media", "severity": "warning",
             "message": "Immagine non trovata o non autorizzata: uso una scheda testuale con fonte e data (non una schermata)."}]}
```

## Rules

- `source` and `date` (`AAAA`, `AAAA-MM`, `AAAA-MM-GG`) are required for
  evidence, stat and comparison. Use only values you verified; never present a
  mock or reconstruction as a screenshot (recipes never write "screenshot").
- An evidence image must be an existing project image asset (its SHA from
  `pausio_get_montage` composition assets, under composition consent, or a
  `pausio_import_montage_asset` upload); no paths or URLs.
- Cards are one line: text is shrunk to 40 px, then reported as
  `text_overflow`. Cards are anchored to one clip: `beat_crosses_cut` means move
  the beat inside a clip.
- Face position is unknown; prefer upper-band and corner layouts and check real
  frames. Recipes add no zoom: `motion_overlap` means an existing zoom already
  moves during the beat.
- `motion: "static"` replaces pop/slide with fades (scene templates keep their
  fixed motion).

## Modular Editorial Tech overlays

For concept comparisons, three-step process diagrams, or structured takeaway
recipes, inspect the available footage at the intended output time. A bounded
integer `y_offset_pct` (0–45) and `scale_pct` (80–100) can move/resize these
three primitives; leave defaults when appropriate. Keep the existing voice,
cut and subtitle timing. Review each reported text-fit field; shorten text
that cannot fit at a readable size, and use an optional takeaway subline only
if it adds information. Never treat estimated geometry as actual face or
platform clearance. Inspect entry/mid/exit of real renders before accepting.
