# Atomic editorial graphics — design lab v0.1

**Status: design prototype, not a released Pausio feature.** This is a reviewable
visual grammar for motion graphics, not a template library, a second production
renderer, a Studio editing surface or an MCP tool. It never writes projects,
downloads fonts/assets, uses AI inference, requests permissions or exports a
video. No private source footage or real benchmark data is included.

Open [Pausio-Atomic-Graphics.html](Pausio-Atomic-Graphics.html) as a local file.
The specimen uses the same atom factory for all samples; dark/light switching
and motion replay operate on these real components. The optional board generator
draws separate review sheets; they are not screenshots of a browser.

## Editorial design system

Two related colorways: **Ink** (deep ink, near-white text, restrained cyan)
and **Paper** (warm off-white, dark ink, muted teal). Ink is the first candidate
for Rattle; Paper is an alternative for future formats, not a random
per-scene color choice. Preserve the existing `editorial_tech` profile until a
production migration is reviewed.

All specimen dimensions are referenced to a 1080 px content width. Type:
Inter first, Avenir Next and Arial as offline fallbacks. Pin a redistributable
font and verify exact font/weight on Mac and FFmpeg before production; this lab
does not bundle fonts. Text roles: label 35 px, headline 92 px, body 52 px,
emphasis specimen 71 px, number 154 px, unit 54 px, reference 34 px.
No glass, artificial gradients, glows, bouncing, loops or ornamental labels.
One accent color and one meaningful hierarchy per scene. No status or source
claim without evidence. Invented examples are labeled as examples by the
composition layer.

| Family | Atom ID | Dynamic content |
|---|---|---|
| Typography | label | context text, max 28 chars |
| Typography | heading | main text, max 44 chars |
| Typography | body | explanatory text, max 90 chars |
| Typography | emphasis | text + one exact highlighted substring, max 48 chars |
| Data/metadata | number | signed/unsigned numeric display text, max 12 chars, unit separate |
| Data/metadata | unit | unit or denominator, max 24 chars |
| Data/metadata | reference | source label, max 70 chars |
| Data/metadata | tag | meaningful status/category, max 22 chars |
| Geometry | surface | neutral panel |
| Geometry | rule | neutral separator |
| Geometry | accent | short accent line |
| Information marks | connector | directional arrow |
| Information marks | bar | fraction 0..1, never invented as a fact |
| Information marks | marker | point marker |

Motion modifiers: `reveal` (220 ms opacity), `rise` (300 ms opacity + 24 ref px),
`focus` (260 ms 0.97→1 scale). All use a clamped, deterministic time argument
and cubic ease-out. Plain/static is always allowed. The demo plays only on
request and honors reduced motion. Do not equate elapsed time with spoken word
alignment.

## Composition direction

An atom is not an editorial beat. A future composition can combine a heading,
an accent line and a background surface for a hook; a value, unit, reference and
bar for evidence; labels, connectors and markers for a workflow. Never present
all atoms at once in real footage.

Keep per-atom role, text and values distinct from scene layout, safe-area
placement, timing and layer priority. A composition builder must bound the
number of atoms, text fit, actual glyph widths, contrast against the real frame,
caption and face clearance, minimum dwell, entry/exit windows and motion density.
Character limits here are not a proof of pixel fit. Preserve breathing space,
caption legibility and the source face. A label, numeric value, or tag needs
context in a real composition; a standalone specimen is not ready to publish.

## Proposed production path (not implemented)

1. Review the isolated graphic atoms and choose the visual direction.
2. Extract a versioned atom registry (strict schemas, typed content, bounded
   geometry, checked font identity) shared by a local authoring/validation
   service. Freeze visual tokens; the user/AI chooses content and roles.
3. Build only a few layouts after atom review. Validate real phone-size frames
   over varied source footage, both overlay and full frame, including long
   Italian strings. Do not add a competing authoritative timeline or silent
   style changes.
4. Evaluate deterministic HyperFrames generation as a local asset producer with
   an allowlisted template/atom registry, no arbitrary HTML, shell, URL or JS
   payloads. Version parameters, renderer/font identity and output hash. Keep
   current Pausio asset placement, FFmpeg composition, audio, project history,
   and final approval canonical. No protected music or third-party assets.
5. Studio and MCP must use the same local catalog, validation, render and
   placement path. Proposed capabilities (not current tool names): list and
   inspect atoms, validate a composition, prepare a bounded preview/asset.
   Existing asset import/placement, montage validation, previews and A/B
   comparison remain sufficient for imported assets. No per-atom approval
   inside an active Director grant; human final approval/export unchanged.
6. Only after visual approval and real-client QA, run hosted checks and the
   exact reviewed commit through the private self-hosted Mac gate. No production
   release based solely on a specimen or a green unit test.

## Tests

`node test-model.cjs` exercises the registry, allowed arguments, numeric and
range boundaries, text-as-data, motion clamping and six contrast ratios with
DOM test doubles. It is not a browser or FFmpeg test.

`python test_specimen.py` is the proposed real Playwright check (requires
Playwright and installed Chromium, or CHROMIUM executable path). It checks
1440/1024/390/320 px, theme changes, motion, no external requests and bounds.
**Not executed successfully in the authoring environment**: its Chromium
executable was unavailable. The two separately drawn boards were inspected
visually. They are illustrative, not proof of browser pixels, real footage,
render continuity or final export.

Optional board generation from the specimen registry:
`npm install --no-save @napi-rs/canvas` in an isolated design-lab directory,
then `node draw-board.cjs`. Nothing in Pausio runtime depends on Canvas or Node.
