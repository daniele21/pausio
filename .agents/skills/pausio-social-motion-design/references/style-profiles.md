# Brand/style profiles (SP-03) — working examples

> **Since the switch to v3** the variant-bound montage tools were removed (Appendix A of docs/PRODUCTION_TREE_PLAN.md): `pausio_validate_montage_edits` → `dry_run` of `pausio_propose`/`pausio_derive_proposal`; `pausio_get_montage_readiness` → `pausio_get_readiness` (node); `pausio_prepare_montage_preview` → `pausio_render_proposals` (kind `preview`/`excerpt`); `pausio_get_montage_frame`/`_audio` → `pausio_get_proposal_frame`/`_audio`; `pausio_get_montage_job` → `pausio_get_job`; `pausio_get_montage` → `pausio_get_proposal`/`pausio_get_overview`. Arguments are `scope` plus `node_id`(s), never `variant`/`revision`. Put `style.profile.apply` in the commands of a look proposal and read `style_changes` from its dry run.

Profiles are tokens, not designs: palette, type, caption treatment, safe area,
graphic anchor, layout, motion, density and audio hints. Pick one per video
from the *content*, never from the platform alone. Source of truth:
`src/pausio/style_profiles.py`; descriptor `style.profile.apply` in
`pausio_get_capabilities` (`command_types: ["style.profile.apply"]`, full
tokens under `payload.properties.profile_id.x-profiles`).

| Profile (v1) | Use when | Captions | Cards |
|---|---|---|---|
| `clean_tech` | the speaker carries the video (tutorial, product talk) | Helvetica Neue 600, 62 px, outline, static, accent `#4DE3FF` | ≤ 2/min, top centre |
| `editorial_explainer` | short evidence: sources, numbers, key terms | Avenir Next 700, 66 px, box `#161616`, static, accent `#FFCD65` | Georgia, ≤ 3/min, top left |
| `dynamic_social` | a strong hook with occasional emphasis | Avenir Next 800, 70 px, outline 5, kinetic, accent `#FFE14D` | ≤ 4/min, never on every cut |

## 1. Validate first (read-only)

```json
{"tool": "pausio_validate_montage_edits", "arguments": {"scope": "…", "variant": "…", "revision": 7,
  "commands": [{"type": "style.profile.apply",
                "payload": {"profile_id": "editorial_explainer", "version": 1,
                            "overrides": {"caption.font_size": 64}}}]}}
```

The report's `style_changes` (real output on a 6 s synthetic montage, fields truncated):

```json
{"profile": {"before": null, "after": {"profile_id": "editorial_explainer", "version": 1,
                                       "overrides": {"caption.font_size": 64}}},
 "fields": [{"field": "caption.background", "before": false, "after": true},
            {"field": "caption.background_color", "before": "#000000", "after": "#161616"},
            {"field": "caption.emphasis_color", "before": null, "after": "#FFCD65"},
            {"field": "caption.font_family", "before": "Arial", "after": "Avenir Next"}],
 "fallbacks": [],
 "density": {"graphics": 1, "graphics_per_minute": 10.0, "max_graphics_per_minute": 3,
             "cues_over_emphasis": 0, "max_emphasis_per_cue": 2}}
```

Read it before applying: here `graphics_per_minute` 10 > 3 means remove cards
(density is reported, never enforced). `fallbacks` tells you what will not show:
`no_captions_tokens_stored` (generate captions, then re-apply),
`untimed_cues_render_static` (kinetic/word_focus need verified word timing),
`no_graphics_defaults_for_new_cards`.

## 2. Apply, then inspect a real preview

Stage or (Director) apply the same command, render a preview or a range around
a captioned key term and a card, and look at actual frames
(`pausio-visual-qa`). Undo (`history.undo`) restores the previous style.

## Rules

- Overrides are bounded `group.field` keys only (`caption.font_size` 60–72,
  `caption.y_pct` inside the profile's bottom safe area, palette `#RRGGBB` with
  text ≥ 4.5:1 and accent ≥ 3:1 against outline/box, fonts from the allowlist).
  Never send `resolved`, font files, paths, URLs, HTML/SVG/ASS.
- A later `caption.style`/`caption.configure`/caption regeneration replaces the
  caption part of the style (last writer wins); re-apply the profile after
  regenerating captions.
- Audio targets are hints: change loudness only with `audio.master.configure`
  after listening. New applications store `graphics_mapping: 2` (SP-04): easing,
  corner radius, spacing and the accent then render (rounded card panels,
  eased fades, scene accent `profile`). Re-apply an older profile to get them;
  `graphics_mapping: 1` keeps the SP-03 look. Recipes use the profile's safe
  area, anchor and card size as defaults ([scene recipes](scene-recipes.md)).
