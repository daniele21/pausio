# HyperFrames: atomic social graphics

One native generation service. Six templates in `modern-tech-editorial-v3-registry`:
editorial hook and takeaway (compact PNG), worked example, sourced metric,
comparison and three-step process (silent animated 9:16 MP4). Design tokens,
spacing, actual typography and simple semantic emphasis are fixed in the
compiler. Only content, light/dark theme, duration (100 ms increments for video) and semantic entry beats
are editable. Use a metric only with an actual supported value and source.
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

Choose a reviewed exact HyperFrames version compatible with its documented
`check --json --strict --no-cache --safe-zone off` and `render --format`
CLI. Provision it in a private, locked npm workspace, with a reviewed Node
installation and provisioned Chrome/headless shell. Do not fetch packages or
browser from the editor, MCP call or untrusted PR. The owner must manage the
lockfile and review dependencies and browser version. Keep private assets
outside Git. Within the runtime directory create `assets/` containing:
`gsap.min.js`, `display-800.ttf` (Plus Jakarta Sans ExtraBold),
`inter-700.ttf`, `inter-400.ttf`. Use locally licensed font files.
After reviewing those four files and the locked npm install, create manifest:

```bash
cd "$PAUSIO_HYPERFRAMES_HOME"
python3 - <<'PY'
import hashlib,json,pathlib
p=pathlib.Path(".")
version=json.loads((p/"node_modules/hyperframes/package.json").read_text())["version"]
names=("gsap.min.js","display-800.ttf","inter-700.ttf","inter-400.ttf")
(p/"manifest.json").write_text(json.dumps({"version":version,"files":{
    n:hashlib.sha256((p/"assets"/n).read_bytes()).hexdigest() for n in names
}},indent=2))
PY
```

Set absolute `PAUSIO_HYPERFRAMES_HOME` and
`PAUSIO_HYPERFRAMES_BROWSER` in the environment of **both** Studio and the
private self-hosted runner service; the latter does not inherit interactive
shell variables. Start Studio and re-discover the MCP connector. The runtime
checks package version, executable location and local asset hashes. The
renderer uses a sanitized temporary HOME, local files, a macOS seatbelt
network restriction (loopback only), bounded job runtime and output/scratch
size. Local provisioning is an operator trust boundary, not a sandbox for
arbitrary third-party executable input. Incompatible CLI/check report, missing
browser or sandbox, bad media, stale revision, or revoked grant fail closed.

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
