# Atomic editorial graphics: design lab v0.2

**Status: design prototype, not a released Pausio feature.** This is a reviewable
visual grammar for motion graphics, not a released template library, a second production
renderer, a Studio editing surface or an MCP tool. It never writes projects,
downloads fonts/assets, uses AI inference, requests permissions or exports a
video. No private source footage or real benchmark data is included.

Open [Pausio-Atomic-Graphics.html](Pausio-Atomic-Graphics.html) as a local file.
The specimen uses the same atom factory for all samples; dark/light switching
and motion replay operate on these real components. The optional board generator
draws separate review sheets; they are not screenshots of a browser.

## Editorial design system

The **Modern Tech Editorial** social colorways replace the provisional
cyan/cream Ink/Paper specimen. The public website's canonical
[`src/styles/tokens.css`](https://github.com/daniele21/daniele21.github.io/blob/master/src/styles/tokens.css)
(reviewed blob `9bfbd6590db64c823079989cb57791c1af1edd45`) owns the palette and type families. No private source documents, media or
personal wordmarks are copied into this repository. This design lab is a
candidate profile, not a change to the editor's existing runtime styles.

| Role | Light | Dark |
|---|---|---|
| Canvas | Off White `#F8FAFC` | Dark Canvas `#07101F` |
| Heading / primary | Deep Navy `#081333` | `#F4F7FB` |
| Body | `#1F2D48` | `#DCE5F2` |
| Secondary | `#4A5B78` | `#AEBBD0` |
| Accent | Signal Blue `#145BFF` | Light Blue `#6F9CFF` |
| Secondary panel | Ice Blue `#F0F5FF` | Dark Panel `#0B1628` |
| Divider / track | `#D5DEEF` | `#20314A` |

No strong Signal Blue small text on dark backgrounds; use Light Blue.
Use one accent and explicit labels, not color alone. Data bars and numeric
values support only the named `accent` and `neutral` tones, allowing a single
result to stand out without creating a second color palette. Use a zero
baseline for comparable bars, consistent units and direct labels; the demo
values are illustrative, never a factual result.

The frozen `profile` contains 1080 x 1920 reference dimensions, an 8 px
spacing grid and editorial typography: Plus Jakarta Sans 700–800 for
headlines, Inter 500–600 for prose, captions and data (700 for a prominent
number). Atom reference sizes: label 32, headline 88, body 44, emphasis 72,
number 144, unit 44, reference 32, tag 36 px. The social caption target is
66 px (58–72), 2 lines maximum, 3–7 words per block. The working safe-area
baseline is 230 px top, 162 right, 422 bottom and 72 left. Caption and
safe-area values are profile metadata for later composition validation, not
an implemented subtitle or layout engine. Validate in actual platform
previews, with face and caption clearance, before publication.

The board generator can register locally available Plus Jakarta Sans TTFs
through `PAUSIO_DISPLAY_FONT_700` and `PAUSIO_DISPLAY_FONT_800`. It reports the
actual selected display family; the HTML uses a local Inter fallback if the
display font is unavailable. Pin a redistributable font and verify actual
font/weight on Mac and FFmpeg before production; this lab does not bundle
fonts. No glass, artificial gradients, glows, bouncing, loops or ornamental
labels. Preserve authentic footage; do not use synthetic graphics as
documentary proof. Use a real local approved wordmark only in a future
composition where it is useful, not as a mandatory watermark.

| Family | Atom ID | Dynamic content |
|---|---|---|
| Typography | label | context text, max 28 chars |
| Typography | heading | main text, max 44 chars |
| Typography | body | explanatory text, max 90 chars |
| Typography | emphasis | text + one exact highlighted substring, max 48 chars |
| Data/metadata | number | signed/unsigned numeric display text, max 12 chars, unit separate; accent or neutral tone |
| Data/metadata | unit | unit or denominator, max 24 chars |
| Data/metadata | reference | source label, max 70 chars |
| Data/metadata | tag | meaningful status/category, max 22 chars |
| Geometry | surface | neutral panel |
| Geometry | rule | neutral separator |
| Geometry | accent | short accent line |
| Information marks | connector | directional arrow |
| Information marks | bar | fraction 0..1, accent or neutral tone; never invented as a fact |
| Information marks | marker | point marker |

Motion modifiers: `reveal` (150 ms opacity), `rise` (280 ms opacity + 24 ref px),
`focus` (280 ms 0.97→1 scale). All use a clamped, deterministic time argument
and cubic ease-out. Plain/static is always allowed. The demo plays only on
request and honors reduced motion. Do not equate elapsed time with spoken word
alignment.

## Composition prototypes\n\nSee [the HyperFrames composition lab](templates/README.md) for the first three typed compositions, source compiler, reference renderer and parity acceptance gates. It is still a design lab: native CLI and Studio/MCP generation are not released.\n\n## Composition direction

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
range boundaries, text-as-data, motion clamping and 22 contrast checks (text on canvas/panel, tag fill and chart track) with
DOM test doubles. It is not a browser or FFmpeg test.

`python test_specimen.py` is the proposed real Playwright check (requires
Playwright and installed Chromium, or CHROMIUM executable path). It checks
1440/1024/390/320 px, theme changes, motion, no external requests and bounds.
**Not executed successfully in the authoring environment**: its Chromium
executable was unavailable. The two separately drawn boards were inspected
visually with Plus Jakarta Sans and Inter loaded locally. They are illustrative, not proof of browser pixels, real footage,
render continuity or final export.

Optional board generation from the specimen registry:
`npm install --no-save @napi-rs/canvas` in an isolated design-lab directory,
then optionally set the local display font environment variables and run
`node draw-board.cjs`. Nothing in Pausio runtime depends on Canvas or Node.
