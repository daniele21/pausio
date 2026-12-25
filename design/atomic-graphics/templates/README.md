# HyperFrames composition lab v0.1

Three reusable compositions built from the atomic catalog and Modern Tech
Editorial v2 palette. This draft is not a new Studio/MCP production feature.
No private media, captions, personal brand assets or fonts are committed.

| Template | Atoms | Output | Editorial use |
|---|---|---|---|
| editorial-hook | surface, heading, emphasis | compact 604×184 title layer | first 1.2–4s; two short lines |
| worked-example | surface, label, heading, rule, body, tag | 1080×1920 silent scene | 3–8s; one concrete example |
| evidence-metric | surface, label, number, unit, rule, heading, reference | 1080×1920 silent scene | 3–8s; one sourced value |

One expressive accent, no filler badges. The title is static by design; the
full-frame worked example uses two 280ms rise reveals, for the expression and result; the metric uses one. The title occupies the
upper-left safe area and leaves the portrait and captions available.
Full-frame scenes reserve the lower caption area and retain original speech
when used as Pausio video overlays. The example inputs must come from the
content, and any metric needs verified provenance. Do not invent claims.

## Generate a composition

Input is JSON with exactly template, theme, duration_ms and template-specific
values, optionally beats for a worked-example with bounded expression_ms and result_ms offsets. Tie these to actual spoken cues, leaving enough reading time. See the synthetic fixtures in the test. Generate a standalone native
HyperFrames index.html with the bounded compiler:

```sh
node templates/compositions.cjs recipe.json /path/to/scene/index.html
node templates/test-compositions.cjs
```

The generated project uses the HyperFrames HTML composition contract and a
seekable GSAP timeline. Provision reviewed, pinned GSAP, Plus Jakarta Sans
800 and Inter 700/400 files locally as gsap.min.js, display-800.ttf,
inter-700.ttf and inter-400.ttf beside index.html. No network URLs are emitted.
Check the licensed versions and fonts; do not download on behalf of MCP.
With the already installed, reviewed HyperFrames CLI, run its check and
render commands from that isolated project directory. For the title use a
PNG sequence and select a frame, or a separately validated alpha format;
for scenes use a silent MP4. Inspect text fit and real render frames.
Reference: [HyperFrames developer guide](https://github.com/heygen-com/hyperframes/blob/main/docs/developers/index.mdx)
and [rendering guide](https://github.com/heygen-com/hyperframes/blob/main/docs/guides/rendering.mdx).

Optional reference-render.cjs draws the exact same scene model using
@napi-rs/canvas and local font paths (see environment variables in the
script), outputting PNG frames. This is a design reference and **not**
the HyperFrames engine; no engine parity is implied. The reference renderer
rejects measured horizontal text overflow; the actual native renderer and
browser must also validate actual font load, clipping, vertical glyph
clearance and screenshot similarity before release.

## Pausio UI / MCP boundary

Both client paths already consume the same validated immutable asset SHA-256,
output-clock placement, revision and canonical project commands:
- Studio: import the generated PNG/MP4 into the session assets and place an
  image or full-frame video in the montage.
- AI Director: get current revision, import bytes with the authorized
  asset-import tool, validate and apply image.overlay.add/update or
  video.overlay.add/update, render the same revision, inspect frames, undo
  if necessary. Remove any superseded textual overlay with
  graphic.overlay.remove in the same validated batch.
- Title placement for the compact asset: x_pct=15, y_pct=13, width_pct=56.
  These percentages are of remaining free space in Pausio's renderer
  for x/y, not the overlay center. Other templates are full_frame=true.
  Limits and permissions stay the same; final approval/export stay human.

This is asset **placement** parity, not yet native template generation parity.
Next product slice: put a versioned recipe catalog and bounded renderer
behind a single application service, expose equivalent Studio controls and
MCP list/validate/render tools, use explicit per-template fields,
font/asset hashes, variant + revision, queue quotas, timeouts, isolated
worker with blocked egress, no arbitrary HTML, shell, CSS or file paths.
Generated output is a normal immutable composition asset, never a new
edit tape or parallel renderer. Validate text fit before import and check
face, platform safe area, caption overlap, timebase and audio unchanged
on the real proxy afterward. Keep asset import under existing Director
authorization and do not widen it. Add exact UI/MCP execution tests (same
recipe/asset/commands, invalid, stale revision, grant revoked, undo/redo,
native render/browser and actual FFmpeg), update parity and tool catalog
before release, and use reviewed exact-head local-ci/mac in
local-runner-infra before merge.

## Current verification

The Node contract tests are local design-lab tests, not browser/native
HyperFrames or live UI end-to-end tests. Real Rattle visual test uses
locally generated reference assets through the existing MCP asset and
timeline path. Native HyperFrames check/render, browser comparison,
UI authoring, Mac CI and production merge are still pending.
