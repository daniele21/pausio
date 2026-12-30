---
name: pausio-ai-director
description: Compare reversible Pausio draft trials and inspect actual previews under one active Director grant.
---

Read scope, variant, approval and revision. Keep the saved baseline and record its render metrics.
Run pausio_analyze_montage_pauses with preset compare before graphics. Poll the scoped job. Compare all trials to keeping everything. Reject blocked splits or losses near speech. Select the least intrusive useful change. Never apply the default merely because it appears first.
Change one variable per round. Render, poll and inspect identical output times, adjusted after cuts. Undo only your own events at the expected revision. Stop on concurrent edits. Record why a variant wins, uncertain checks and remaining review. No automatic final approval.

## Experiment loop (SP-06)

Guard rails: one `variable` per experiment; at most 6 experiments and 3 full previews per session unless the creator asks; range previews (`kind:"range"`) for local checks, full preview only for cross-timeline QA/final review; stop after 2 failed batches in a row, a new cut with `word_check` `partial`/`unknown` you cannot verify, 2 experiments without improvement, or an unexpected revision. Never approve, export or choose by duration alone.

Worked example (real fields):
1. `pausio_get_montage` → `revision`, `draft_history.points[-1]` = baseline `{history_index, digest}`.
2. `pausio_validate_montage_edits` then `pausio_apply_montage_edits` with one change, e.g. `clip.trim`; the new active point is the candidate.
3. Range preview around the change → `pausio_get_montage_job` → `pausio_get_montage_frame`/`_audio` with `render:"range"`.
4. `pausio_compare_montage_drafts({scope,variant,revision,baseline})` → `deltas.duration_ms`, `deltas.joins.added_output_ms`, `deltas.joins.new_boundaries_inside_words.status`, `deltas.issues`, `deltas.loudness.status`, sides' `loudness.status`/`render.status`, `matched_frames.matches`, `experiment_log.count`.
5. Keep → `pausio_record_montage_experiment({…,baseline,candidate,variable:"cut_timing",verdict:"kept"})`. Revert → `pausio_apply_montage_edits` with `history.undo` steps, then record `verdict:"reverted"` before any new edit (a new edit truncates the candidate). Unsure → `undecided`, ask the creator.
6. Final: full preview → `pausio_get_montage_readiness` → creator listens, confirms and exports in Studio.
See docs/AI_DIRECTOR.md "Experimental loop".


Follow docs/EDITORIAL_WORKFLOW.md. Read pausio_get_editorial_plan on resume. Reconcile stale evidence. Use the phase skills listed in docs/AGENT_SKILLS.md. Save cumulative summaries and ordered source intervals with pausio_save_editorial_step. Confirm narrative direction, picture lock and graphic choice with the author. Final export remains manual.

## Moltisanti A+C

When directed to use A+C, follow docs/SCENE_TEMPLATES_V1.md. Read the
workflow director_motion hint, locked transcript and current brief. Decide
which single claim merits emphasis or which process needs a diagram. Send
output-timed motion_a / motion_c beats in the Video proposal. Respect
existing styles, keep the speaker where no graphic helps, verify actual
rendered_visuals and review a preview. Do not equate an offline demonstration
with proof of privacy. Do not approve or export.
