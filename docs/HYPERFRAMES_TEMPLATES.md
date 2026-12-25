# HyperFrames: atomic social graphics

One native generation service. Six templates in `modern-tech-editorial-v3-registry`:
editorial hook and takeaway (compact PNG), worked example, sourced metric,
comparison and three-step process (silent animated 9:16 MP4). Design tokens,
spacing, actual typography and simple semantic emphasis are fixed in the
compiler. Only content, light/dark theme, duration (100 ms increments for video) and semantic entry beats
are editable. The static cards hold at least 2.5 seconds; animated semantic
beats reserve at least 2.3 seconds after the final entry starts. Use a metric
only with an actual supported value and source.
Use one strong idea at a time; talking head and original voice remain the
default. Draw attention to concepts rather than repeat every caption.

## Registry-first design

The active four skills are documented in [AGENT_SKILLS.md](AGENT_SKILLS.md).
Official registry source and technical references are vendored unchanged at
`7c09b18988346d5a7d28bf47c5b6b4b5bfd6149a` (Apache-2.0, see
`third_party/hyperframes/UPSTREAM.json`). The compiler uses adapted fragments
and seekable motion in `hyperframes_registry.py`, not archived demo pages.

| Recipe | Official component(s) | Pausio adaptation |
| --- | --- | --- |
| editorial-hook | titlecard-calm | Compact static two-level title; lower visual density |
| key-takeaway | titlecard-lockup | Accent wordmark, subtle hairline, static hold |
| worked-example | text-stagger, beat-timeline | Word reveal then result on the semantic cue |
| evidence-metric | number-pop-in | Contiguous digits, restrained entry, real source |
| comparison | beat-timeline | Two semantic rows, second row revealed together |
| process-flow | beat-timeline | Three grouped steps, no fabricated progress |

The existing recipe version and IDs are unchanged. The catalog and actual
native job result report the design profile, pinned registry revision and
component IDs. Colors, spacing, Inter/Plus Jakarta Sans, local GSAP, and the
bounds stay Pausio-owned. No upstream CDN, SFX, automatic installs or remote
services. Use the title as a compact overlay, not a duplicate caption;
native browser validation and in-context phone-scale preview are required.

## Operator provisioning on Apple Silicon

The reviewed runtime is HyperFrames 0.10.70, GSAP 3.14.2, Fontsource Inter
5.3.2 and Plus Jakarta Sans 5.3.1 (OFL), with Chrome for Testing
158.0.8127.107. The exact transitive dependency lock with integrity hashes
is in `tools/hyperframes-runtime/`. Node >=22.19, FFmpeg and macOS seatbelt
are prerequisites. The installer uses `npm ci --ignore-scripts`, verifies
package identity, uses the official pinned browser, creates a manifest of
local WOFF2/GSAP assets and writes a shell environment file. No global
install, destructive overwrite, auth or service changes.

The private exact-head Mac CI creates a **disposable** runtime inside the
existing job's temporary directory, using the same installer; it removes it
with the job cleanup. This is explicitly owner-reviewed CI provisioning,
not a public PR or runtime network permission. The native test still requires
real browser check and rendering, and fails closed.

For the owner Studio process, provision a persistent separate directory once:

```bash
cd ~/Projects/pausio
git fetch origin
git switch feat/native-hyperframes-templates
git pull --ff-only
HF="$HOME/Library/Application Support/Pausio/HyperFrames/0.10.70"
.venv/bin/python scripts/provision_hyperframes_runtime.py --destination "$HF"
source "$HF/environment.sh"
.venv/bin/python -c 'from pausio.hyperframes_render import availability; print(availability())'
```

Stop the old Studio normally, then start `.venv/bin/pausio studio` in the
shell where the environment was sourced. Restart the Pausio MCP profile in
TunnelPulse from this same exact branch, then re-discover the tools. The
processes do not inherit later exports automatically. Existing preprovisioned
TTF asset manifests from earlier draft revisions must be recreated with the
new WOFF2 assets. Studio/MCP never installs packages, downloads browsers or
reads arbitrary paths. Private footage stays local. A bad runtime, incompatible
browser, failing strict check, stale revision, or revoked grant fails closed.

## Studio / MCP

Discover templates and availability from the current montage project. Studio:
Montaggio > composition > HyperFrames, choose template, fill fields, set
start/duration/beat timings, generate, and add the returned asset. MCP:
`pausio_generate_hyperframes_asset` uses identical recipe fields:

```json
{"recipe_version":1,"template":"comparison","theme":"dark","duration_ms":5800,
 "values":{"heading":"Cambia l'obiettivo","first_label":"Prima","first":"Scrivere bene il codice","second_label":"Ora","second":"Progettare soluzioni"},
 "beats":{"second_ms":2420}}
```

Poll the scoped job. The result contains renderer/version, design profile, registry revision and component IDs, recipe digest,
asset hash, and a typed overlay command for the exact revision. Validate
before stage/apply; do not generate blindly, observe the preview at entry,
motion and exit. Native renderer outputs are silent, so the existing voice
track remains intact. No new timeline schema. Preview quality is not final
publication approval. Reference renders can be imported for experimentation,
but must not be reported as native HyperFrames.

## Gates

Hosted tests check validation and actual UI HTTP/MCP parity without native
dependencies. Private exact-head Mac CI additionally requires the provisioned
runtime and renders all six on synthetic recipes. User footage remains local
and separate from CI. Missing runtime or failing real browser check is a failed
native gate, not a skip. Do not merge before the exact-head gate and visual
review. For local diagnostics:
```bash
PAUSIO_REQUIRE_HYPERFRAMES=1 python -m unittest discover -s tests -p test_hyperframes_native.py -v
```
