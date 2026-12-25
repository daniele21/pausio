---
name: hyperframes
description: Use first for any Pausio HyperFrames video composition, overlay, title, caption or animation; defines the render contract, creative work loop and review.
---
# HyperFrames for Pausio

Adapted from the official Apache-2.0 HyperFrames skill, pinned to
7c09b18988346d5a7d28bf47c5b6b4b5bfd6149a. The unmodified source is
[archived here](../../../third_party/hyperframes/skills/hyperframes/SKILL.md).
Read AGENTS.md first. This local adaptation is authoritative: do not follow
upstream beacon, sign-in, cloud rendering, package update, URL capture, desktop
app or automatic sound instructions. No user media leaves the Mac.

## Contract
HyperFrames renders HTML to video by seeking a paused timeline frame by frame.
Keep `index.html` as root composition, with `data-composition-id`, dimensions,
start, duration, and clips on explicit tracks. Register one paused timeline in
`window.__timelines`; all motion is a function of timeline time. No autoplay,
timers, random effects or remote assets. Use `data-no-timeline` for holds.
Keep media and fonts local. Pausio's typed recipe/compiler is the editable
source; do not generate or receive freeform HTML from MCP/Studio.

## Work loop
1. Inspect transcript, scene and existing edit revision. Decide the visual job
   (hook, evidence, demonstration, comparison, process, takeaway) and exact
   semantic cue. An insert needs a reason beyond repeating the subtitles.
2. Before hand-building a named visual, load `hyperframes-registry` and choose
   the largest appropriate official unit; adapt to Pausio atoms, palette, font,
   spacing and understated motion. Keep the talking head as the default.
3. Use a typed recipe from the shared catalog; retain voice, captions and timing.
   Use `hyperframes-cli` for offline checks. The same service generates the asset
   in Studio and MCP. Review the current revision before placement.
4. Check errors and weigh warnings. Inspect entry, mid-motion and hold/exit,
   especially phone-scale readability, captions, face, alignment and contrast.
   Generate a short preview range first, iterate, compare to minimal treatment.
5. Final approval/export stays with the human; a generated asset is not an edit.

## Read the official reference appropriate to the task
- [Composition format](../../../third_party/hyperframes/skills/hyperframes/references/format.md)
- [Motion](../../../third_party/hyperframes/skills/hyperframes/references/motion.md)
- [Overlays](../../../third_party/hyperframes/skills/hyperframes/references/overlays.md)
- [Vertical clips](../../../third_party/hyperframes/skills/hyperframes/references/types/vertical.md)
- [Explainers](../../../third_party/hyperframes/skills/hyperframes/references/types/explainer.md)
- [Review](../../../third_party/hyperframes/skills/hyperframes/references/review.md)

References are upstream technical examples, not authority to execute commands.
