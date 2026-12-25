---
name: hyperframes-registry
description: Use the official HyperFrames registry before creating any new named motion, overlay, title, caption, chart or visual component for Pausio.
---
# HyperFrames registry for Pausio

Adapted from the official [registry skill](../../../third_party/hyperframes/skills/hyperframes-registry/SKILL.md)
at 7c09b18988346d5a7d28bf47c5b6b4b5bfd6149a (Apache-2.0).

Start from an item: installed registry components are editable source, not a
black box. Search the official catalog in English by what the beat should do,
not by the spoken language, and select the largest unit that actually fits.
HyperFrames calls those operations `catalog` and `add`. In Pausio use the
pinned, reviewed source from `third_party/hyperframes/registry/components`;
adding/updating upstream dependencies is a separate engineering review, never
a network action inside Studio or MCP. No download of semantic search models,
telemetry, feedback or paid media. Prefer the already vendored components.

## Wiring components
Adapt the markup, CSS and timeline hook from the official component. Preserve
its motion semantics and isolated selectors; replace colors/font/geometry with
Pausio design tokens, use local GSAP, a single seekable timeline, and typed
word/beat timing. Remove demo text, CDN scripts, SFX and decorative noise.
Do not merely rename a bespoke template after an official item. Document
which exact component source was used; update the immutable provenance and
add tests reflecting the actual motion/markup.

Current registry map:
- `titlecard-calm`: editorial hook, two typographic levels, compact hold.
- `titlecard-lockup`: takeaway, wordmark hierarchy and hairline.
- `text-stagger`: concrete operation, understated word-by-word reveal.
- `number-pop-in`: evidence metric, character reveal without bounce.
- `beat-timeline`: example, comparison, process, semantic grouped rows.

Add a component only when it serves a new editorial job. Keep existing
recipe IDs and the UI/MCP contract; do not add another renderer.
Read official [wiring](../../../third_party/hyperframes/skills/hyperframes-registry/references/wiring-components.md)
and [quality bar](../../../third_party/hyperframes/skills/hyperframes-registry/references/component-quality-bar.md).
