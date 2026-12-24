---
name: pausio-visual-qa
description: Inspect rendered Pausio graphics, mobile captions, measured black/frozen frames, layout collisions and contact sheets before recommending a draft.
---

Use current preview frames at entry, midpoint and exit. Check the longest line and narrowest margin, collisions with captions and eyes, legibility against bright backgrounds and space for platform controls. Check the first and last frame around each cut. Record time, defect and corrective edit. Compare before and after at the same speech cue. Distinguish frame sampling from continuous playback and loudness from listening.

## Measured checks first (SP-05)

1. Render the full preview of the current revision
   (`pausio_prepare_montage_preview({scope,variant,revision,kind:"preview"})`,
   poll `pausio_get_montage_job`). Black/frozen frames and long silences are
   measured only on that exact render; a range or an older render never counts.
2. Read `pausio_get_montage_readiness({scope,variant,revision})`:
   - `black_frames` / `frozen_frames` with `measured.class`:
     `engineering` (severity error: touches a cut or the start/end, or a freeze
     that ends at a cut/end) -> fix with the hinted `clip.trim` or move the cut;
     `editorial` (warning: inside a clip, dark/static source) -> decide with the
     creator. `dip_black` transitions and dark full-screen scenes are
     intentional and only counted in `measurements.black_frames.intentional`.
   - `audio_silence_long` (>= 2 s under -50 dB): confirm or tighten the pause.
   - `layout_overlap`, `layout_occluded`, `layout_safe_area` carry the two
     element IDs (`a_kind/a_id`, `b_kind/b_id`), the output range and the
     overlap in 1080x1920 px. Geometry is estimated (text width ratios,
     conservative PIP box without asset dimensions); the 9:16 safe-area
     profile `social_9x16_v1` is an assumption. Confirm on a frame before
     editing, e.g. move a graphic with `graphic.overlay.update` (`y_pct`) or
     captions with `caption.configure` (`y_pct`).
   - `black_frames_not_measured`, `layout_geometry_unknown` and
     `face_clearance: "unknown"` are not passes: look at the frames.
3. Take a contact sheet instead of guessing times:
   `pausio_get_montage_frame({scope,variant,revision,contact_sheet:true})`
   returns at most 12 thumbnails (hook, ending, longest caption, flagged
   issues, before/after each cut) with `reasons`, `clip_id`, `asset_id`,
   `source_ms` and the tape `digest`. Each thumbnail uses one frame read
   (12/min) and one Director frame; if it does not fit the call is refused.
4. Zoom in on a problem with a 2/5/8 s range (`kind:"range"`,
   `start_ms = centre - duration/2`) and read frames with `render:"range"`.
   If the range reports `loudness_approximate: true`
   (`loudnorm: "dynamic_fallback"`), do not judge loudness on it.

Example readiness issue (IDs only, never caption text):

```json
{"code": "layout_overlap", "severity": "warning",
 "output_range": {"start_ms": 2000, "end_ms": 3000},
 "measured": {"a_kind": "caption", "a_id": "<caption id>", "b_kind": "graphic", "b_id": "<graphic id>",
              "overlap_px": [612, 88], "overlap_ratio": 0.41, "geometry": "estimated", "canvas": "1080x1920"},
 "evidence": "layout_geometry",
 "candidate_command": {"type": "caption.configure", "target": {}}}
```

Never treat a green checker as approval: physical-pixel review on a phone
(font rendering, contrast, colour, real platform UI), continuous playback and
listening stay human, and final approval/export stay in Studio.
