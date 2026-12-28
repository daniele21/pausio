# Caption grouping, readability and proposals (v11, SP-02)

> **Since the switch to v3** the variant-bound montage tools were removed (Appendix A of docs/PRODUCTION_TREE_PLAN.md): `pausio_validate_montage_edits` → `dry_run` of `pausio_propose`/`pausio_derive_proposal`; `pausio_get_montage_readiness` → `pausio_get_readiness` (node); `pausio_prepare_montage_preview` → `pausio_render_proposals` (kind `preview`/`excerpt`); `pausio_get_montage_frame`/`_audio` → `pausio_get_proposal_frame`/`_audio`; `pausio_get_montage_job` → `pausio_get_job`; `pausio_get_montage` → `pausio_get_proposal`/`pausio_get_overview`. Arguments are `scope` plus `node_id`(s), never `variant`/`revision`. Check that `pausio_get_readiness` of a look proposal returns `caption_grouping` before relying on it.

Implemented in `captions.split_caption` / `merge_captions` (reducer helpers),
`project_commands._group_captions` (v11 reducer), `caption_grouping.py`
(line estimate + proposal) and `montage_readiness` (checks). Descriptors:
`pausio_get_capabilities {"command_types": ["caption.split", "caption.merge"]}`.

## Commands (text consent, clock `source`, undo/redo/re-import like any v11 edit)

```json
{"type": "caption.split", "payload": {"caption_id": "cccc…", "at_word": 1, "new_caption_id": "aaaa…"}}
{"type": "caption.split", "payload": {"caption_id": "dddd…", "at_word": 2, "new_caption_id": "9999…", "split_ms": 1800}}
{"type": "caption.merge", "payload": {"caption_id": "cccc…", "next_caption_id": "bbbb…"}}
```

- `at_word` = 0-based whitespace token of the source cue text that *starts*
  the new cue (`1 <= at_word < tokens`). The cue keeps the head; the new cue
  (`new_caption_id`, unique across the montage) follows it.
- Verified cue (words rebuild the text): both parts keep their exact word
  clocks; split instant = next word's start (or `split_ms` inside that
  silence). Untimed cue: `split_ms` is required, `start+100 <= split_ms <=
  end-100`; both parts stay untimed. Never invent or distribute clocks.
- Merge joins the *immediately following cue of the same take*. Words survive
  only if both cues are verified (else static, untimed text). Rejected above
  12 tokens / 12 timed words or above 4 emphasized words. Emphasis indexes
  shift with their tokens in both commands; split→merge restores the cue.
- v10 single-take projects do not accept these commands (documented legacy
  gap; use `caption.set` there).

## Readability (readiness, IDs/numbers only)

Per output cue, defaults overridable per read with
`caption_limits` = `{max_lines 1–2, max_words 2–12, max_duration_ms
1000–8000, min_duration_ms 300–1500, max_chars_per_second 10–30,
max_chars_per_line 12–42}` (not stored in the project):

| Code | Default | Basis |
| --- | --- | --- |
| `caption_too_short` | < 700 ms on screen | output cue |
| `caption_reading_speed_high` | > 20 chars/s | output cue |
| `caption_too_many_lines` | > 2 estimated lines | greedy wrap, 862 px safe width at outline 4 |
| `caption_word_too_wide` | one word wider than the safe width | cannot wrap |
| `caption_width_unknown` (`unknown`) | emoji, CJK, combining marks, other scripts | aggregated, inspect a frame |

The width estimate uses generous bold-sans advances (upper 0.74 em, lower
0.58 em, digit 0.62 em) × a per-font factor (Verdana 1.2 … Impact 0.92) ×
`font_size`: it errs towards "too wide". `max_chars_per_line` switches to a
character count. It is never a pixel measurement: confirm on a rendered frame
at phone size.

## Automatic proposal

`pausio_get_montage_readiness` → `caption_grouping`:
`{limits, suggestions[{action, caption_id, reasons, parts, commands, included}],
commands (<= 24, one atomic batch), omitted_commands, manual[{caption_id,
reasons, needs:"split_ms"}], text_included:false, auto_applied:false}`.
Splits only verified cues, by exhaustive DP over word boundaries (punctuation
+ verified pause gain, IT/EN weak line endings penalized, every part fits and
stays >= `min_duration_ms`). Merges a cue below `min_duration_ms` with its
neighbour when gap <= 400 ms, no sentence end, same timing status and the
result fits. Deterministic (same tape + limits → same commands and IDs);
applying it reaches a fixpoint. Flow: read readiness → dry-run
`commands` with `pausio_validate_montage_edits` → apply (Director) or stage →
render a preview / range → inspect frames. Studio: *Raggruppamento
automatico* (Proponi → Verifica → Applica proposta) and per cue *Dividi o
unisci*.

## Cuts after grouping

`remap_captions` keeps only words wholly inside a KEEP; a fragment whose kept
words are punctuation only is dropped. An untimed cue crossing a cut repeats
its whole text in each fragment (nothing to guess from): readiness reports
`caption_cut_at_join`; split it with an explicit `split_ms` at the cut.
