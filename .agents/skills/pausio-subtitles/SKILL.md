---
name: pausio-subtitles
description: Use for implementing captions, SRT or ASS subtitles, Italian text correction, word alignment, timing, line breaking, burned-in text and 9:16 safe-area design for Reels, TikTok and Shorts.
---

# Captions and subtitle engineering

## Procedure
1. Treat model transcripts as editable drafts. The creator must be able to correct technical names, punctuation and timing without rerunning ASR.
2. Build captions from normalized original-source timestamps, then explicitly remap onto the **output timeline** using approved keep segments. Words spanning cuts must be split, removed or flagged—never silently shifted.
3. Define a pure subtitle segmentation function separate from FFmpeg rendering. Keep readable phrase boundaries; avoid overfilled lines and one-frame flashes.
4. Support accessible contrast, speaker-aware changes and a configurable vertical safe area. Do not hardcode social-platform overlays as invariant: preview on target devices.
5. Keep SRT and ASS export separate from burned-in output. Caption font changes must use validated `font_family` in typed project events and ASS Style, never DOM-only CSS. Allowlist system font names, preserve Arial fallback for legacy project events, and warn when an OS font is not installed; do not bundle or download third-party font binaries without licensing/provenance review. Verify libass-rendered preview because platform font substitution can differ from browser CSS.
6. Test mixed Italian/English AI terms, abbreviations, accents, quotes, emojis, non-ASCII paths, silence and frame boundary transitions.
7. Require playback review for actual clip readability and sync.
8. Regroup cues with the typed v11 `caption.split` / `caption.merge` commands (or the deterministic readiness `caption_grouping` proposal), never by rewriting cues: verified word clocks are kept, untimed cues need an explicit `split_ms`, and readability is judged with the text-free readiness codes. See [caption grouping](references/caption-grouping.md).

## Definition of done
- Correct text and stable source-to-output time mapping, non-overlapping display windows according to stated policy.
- No unwanted subtitle clipping under expected platform UI overlays.
- ASR is optional: editor-supplied words may drive subtitles independently.

See [subtitle timeline reference](references/subtitle-spec.md).
