---
name: hyperframes-cli
description: Use for offline HyperFrames native preview, browser checks, snapshot, debug and rendering of Pausio recipes on the provisioned Mac.
---
# HyperFrames CLI for Pausio

Adapted from the official [CLI skill](../../../third_party/hyperframes/skills/hyperframes-cli/SKILL.md)
at 7c09b18988346d5a7d28bf47c5b6b4b5bfd6149a (Apache-2.0).
Use the reviewed, locked local executable in
`$PAUSIO_HYPERFRAMES_HOME/node_modules/.bin/hyperframes` via the existing
`hyperframes_render.py` adapter. Never invoke npx, plugin-cli, auth, cloud,
events, feedback, upgrades or a browser download as part of this workflow.

## Commands by job
- Runtime readiness: verify the locked manifest and provisioned browser; there
  is no implicit install or alternative renderer.
- Check: `check --json --strict --no-cache --safe-zone off` inside the adapter
  (the compact card has custom placement, checked again in the final preview).
  Require a real browser, inspect runtime, layout and contrast results.
- Review: inspect snapshots or the rendered local preview at meaningful times;
  for each animated insert check entry, middle, hold and exit, then view in
  context with captions and audio. If the check or render fails, fix the
  recipe/scene rather than turning off the gate.
- Render: one local scene, PNG sequence for still card or MP4 video, bounded
  dimensions/duration, silent output, verified media and a typed placement
  command. Use Studio/MCP job APIs; never execute arbitrary caller commands.
- Repeat on the same recipe/source; record renderer version, registry revision,
  recipe hash, asset hash and edited project revision.

Read the official [check reference](../../../third_party/hyperframes/skills/hyperframes-cli/references/lint-validate-inspect.md).
The private self-hosted Mac gate is required for native acceptance. Unit or
mocked browser tests cannot establish native visual quality.
