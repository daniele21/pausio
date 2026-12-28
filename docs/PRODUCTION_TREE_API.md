# Production tree v3 — contract v3.1

Status: **frozen at M0, extended to v3.1 by track K** (undo target, volatile
polling body, project settings, author proposals from Studio, one-click take
preparation) for the parallel tracks of
[PRODUCTION_TREE_PLAN.md](PRODUCTION_TREE_PLAN.md). Any change must update, in
one PR, this file, `src/pausio/production_contract.py`,
`schemas/pausio-production-tree-v3.schema.json`,
`studio_web/src/studio/api/v3.ts` and the demo fixture
`studio_web/src/studio/mock/demoProject.json`
(`tests/test_production_contract.py` enforces parity).

Conventions:
- All times are integer milliseconds. Intervals are half-open `[start, end)`.
- Source time = position in a take; output time = position in the composed video of a path.
- IDs are opaque strings (`node_id`, `request_id`); clients never build them.
- Every write is bound to versions. The server assigns `actor` (`studio` for loopback HTTP, `mcp` for the MCP adapter) and `origin` (`director` for MCP proposals, `author` for Studio derivations/manual actions). A client claiming otherwise is ignored.
- Pausio never creates proposal nodes on its own. Nodes come from `propose`, `derive` or migration.
- Text from transcripts, notes and proposals is untrusted data: render as text, never HTML.

## 1. Application service (shared by HTTP and MCP)

Module: `src/pausio/production_tree_service.py`. Each function has the shape
`fn(studio, args: dict, access=None) -> dict` and raises
`production_contract.ProductionError`. `access=None` means local Studio
(human). With `access`, the MCP adapter (`production_access.py`) has already
validated the project-scoped Director grant and replaced the tool's `scope`
with `session = access.session` before calling the service. The service uses
`access` only to: assign `actor="mcp"`/`origin="director"`, refuse
`HUMAN_ONLY` functions, refuse writes on approved finals, and apply the
grant's rate limits (`access.limit(...)`).

| Function | Args (besides `session`/`scope`) | Returns | Human-only |
|---|---|---|---|
| `get_tree` | `since_version?` | `TreeProjection` (§3) | no |
| `get_node` | `node_id`, `sections?[]` ⊂ `NODE_SECTIONS` | `NodeDetail` | no |
| `save_brief` | `expected_tree_version`, `brief` | `TreeProjection` | no |
| `propose` | `stage`, `parent_id` (null only for story), `proposals[]`, `coverage?` (story), `answers_request_id?`, `dry_run?` | `ProposeResult` | no |
| `derive` | `node_ids[]`, `edit`, `title?`, `dry_run?` | `ProposeResult` | no |
| `set_status` | `changes[] {node_id, status, expected_status_version}`, `reason?`, `verdict?` | `TreeProjection` | no |
| `undo` | `expected_event_seq` | `TreeProjection` | **yes** |
| `compare` | `a`, `b` (node ids, same stage), `record?` | `Comparison` | no |
| `render` | `node_ids[]`, `kind` ∈ `RENDER_KINDS`, `excerpt? {start_ms, duration_ms}` | `{items: [RenderItem]}` | no |
| `get_queue` | — | `Queue` | no |
| `cancel_render` | `item_id` | `Queue` | no |
| `get_evidence` | `node_id`, `kind` ∈ `EVIDENCE_KINDS` | `Evidence` | no |
| `get_readiness` | `node_id` (rendered node or final leaf) | `Readiness` | no |
| `list_requests` | `status?` | `{requests: [Request]}` | no |
| `create_request` | `stage`, `target_node_id` (null = whole stage), `kind`, `note` | `Request` | **yes** |
| `cancel_request` | `request_id` | `Request` | **yes** |
| `approve_finals` | `items[] {leaf_node_id, composed_digest}` | `{finals: [FinalVideo]}` | **yes** (exact Origin) |
| `export_finals` | `leaf_node_ids[]` | `{finals: [FinalVideo]}` | no — only approved and unchanged leaves |
| `list_projects` | — (no session) | `{projects: [ProjectSummary]}` | no |
| `create_project` | `title` | `ProjectSummary` | **yes** |
| `save_settings` | `expected_tree_version`, `settings` (subset of `Settings`) | `TreeProjection` | **yes** (Origin required) |
| `prepare_takes` | `asset_ids?[]` (1–32, default every present take), `kinds?[]` ⊂ `PREPARE_KINDS` (default all) | `PrepareResult` | no (Director needs the grant's `prepare` consent and covered takes) |

Takes: upload reuses `/api/library/upload`. `prepare_takes`
(`production_prepare.py`) runs only the **missing** preparations, one kind
after the other (proxy → transcript → audio_qc; audio kinds only for takes
with audio) through the existing library batches (`start_job` kinds
`proxy|transcript|audio-qc`, proxy profile 720p, ASR with the default cached
model and language `it`, never a download). The first batch starts in the
request: a taken job slot (or another Studio holding the batch lease) answers
`busy`; a second call while a chain runs answers `busy`. A daemon chains the
next kind when the previous batch ends (waiting up to 10 min for the slot);
a batch record left `running` by a killed Studio is cleared first (done work
stays cached). Progress: `takes[].preparing/error` (a step's per-take error
stays until that preparation succeeds) and `TreeProjection.preparation`.
Preparation never bumps `tree_version`.

Author proposals: `propose` from Studio creates nodes with `origin=author`,
`actor=studio` (e.g. «Esporta senza suoni aggiunti»: sound node `settings
{music: null, intensity: off}`, `commands: []`). An empty sound node composes to
exactly its look's digest (same preview/render cache). Like Director proposals
it closes an open auto-request for that path; undoing it reopens the request.

Undo: every author write (`set_status`, `derive`, `propose` from Studio) is one
batch whose `seq` equals the `tree_version` it produced.
`TreeProjection.undo = {event_seq, label}` names the newest batch not yet
undone (label in Italian, e.g. «Porta avanti “Naturale”»); `undo` refuses
with `stale_version` when `expected_event_seq` is no longer that batch and
with `conflict` when a proposal moved since (or a proposal to discard was
kept by someone else). Settings writes, requests and Director writes are not
undoable.

## 2. HTTP routes (`src/pausio/studio_v3_routes.py`)

POST bodies are JSON with the existing CSRF headers (`X-Pausio-Client: studio`,
same Origin). GET args are query strings (≤ 400 chars). Errors use
`ProductionError.to_dict()` with its HTTP status:
`{"error": "messaggio", "code": "stale_version", "details"?: [...], "latest"?: {...}}`.

| Method | Path | Service |
|---|---|---|
| GET | `/api/v3/projects` | `list_projects` |
| POST | `/api/v3/projects` | `create_project` |
| GET | `/api/v3/tree` | `get_tree` |
| GET | `/api/v3/node` | `get_node` (`sections` comma-separated) |
| POST | `/api/v3/brief` | `save_brief` |
| POST | `/api/v3/propose` | `propose` |
| POST | `/api/v3/derive` | `derive` |
| POST | `/api/v3/status` | `set_status` |
| POST | `/api/v3/undo` | `undo` |
| POST | `/api/v3/compare` | `compare` |
| POST | `/api/v3/render` | `render` |
| GET | `/api/v3/queue` | `get_queue` |
| POST | `/api/v3/queue/cancel` | `cancel_render` |
| POST | `/api/v3/evidence` | `get_evidence` |
| POST | `/api/v3/readiness` | `get_readiness` |
| GET | `/api/v3/requests` | `list_requests` |
| POST | `/api/v3/requests` | `create_request` |
| POST | `/api/v3/requests/cancel` | `cancel_request` |
| POST | `/api/v3/finals/approve` | `approve_finals` (Origin header **required** and exact) |
| POST | `/api/v3/finals/export` | `export_finals` |
| POST | `/api/v3/settings` | `save_settings` (Origin header **required** and exact) |
| POST | `/api/v3/takes/prepare` | `prepare_takes` |
| GET | `/api/v3/media` | rendered media: `session` + (`node_id` with `kind` ∈ excerpt\|preview, optional `item_id` for a specific excerpt) or (`leaf_node_id` with `kind=export`); same-origin GET rules (Fetch Metadata, no cross-site `Origin`); HEAD supported |
| GET | `/`, `/studio`, `/studio/` | v3 single-page app (`studio_static/app/studio.html`, bundles under `/assets/`); `/workflow`, `/library`, `/index.html` redirect (308) to `/` |

Project-scoped Director grant (track D): `POST /api/library/grant-session`
with `{session, assets: <all takes>, text: true, prepare: true, director: "full", project: true}`
(no `variant`); revoke with the existing `POST /api/library/revoke-session`.
`SessionAccess` exposes `project` (bool), `session`, `scope` and
`last_seen_at` (unix seconds of the last authorized MCP call, or `None`);
`get_tree` reports it as `director`.

Rate limits answer `rate_limited` (HTTP 429); a full queue or an exclusive job answers `busy` (409).

Until a track implements a function it raises `not_implemented` (HTTP 501). Unexpected failures return `internal` (HTTP 500) without paths or stack traces.

## 3. Shapes

```ts
type Stage = 'story' | 'cut' | 'look' | 'sound';
type NodeStatus = 'proposed' | 'kept' | 'discarded';
type Origin = 'director' | 'author' | 'migrated';

interface Brief {            // same validation as workflow v2 validate_brief
  audience: string; thesis: string; context: string; takeaway: string;
  format: string; tone: string; target_duration_s: number | null;
  constraints: string[]; required_claims: string[];
}

interface Take {
  asset_id: string; label: string; duration_ms: number; has_audio: boolean;
  prepared: { proxy: boolean; transcript: boolean; audio_qc: boolean };
  preparing: boolean; error: string | null;
}

interface Warning { code: string; severity: 'error' | 'warning'; message: string; output_ms?: number }

interface NodeMetrics {       // computed by the server, never trusted from clients
  duration_ms: number;
  takes_used?: number;                       // story
  pause_removed_ms?: number; joins_count?: number; risky_joins?: number;  // cut
  element_count?: number; style_label?: string;                            // look
  intensity?: 'off' | 'minimal' | 'balanced' | 'expressive'; has_music?: boolean; // sound
}

interface PreviewState { status: JobStatus; kind?: 'excerpt' | 'preview'; url?: string; digest?: string }

interface NodeLight {
  node_id: string; stage: Stage; parent_id: string | null; derived_from: string | null;
  origin: Origin; actor: 'mcp' | 'studio';
  title: string; summary: string;            // summary = one-line reason (≤ 240)
  rank: number; recommended: boolean;
  status: NodeStatus; status_version: number; created_at: number;  // unix seconds
  metrics: NodeMetrics; warnings: Warning[]; // only L1-blocking warnings
  stale: { brief: boolean; takes: boolean };
  preview: PreviewState;
  answers_request_id: string | null;
}

interface DirectorRequest {
  request_id: string; stage: Stage; target_node_id: string | null;
  kind: 'proposals' | 'variant'; note: string;
  status: 'open' | 'answered' | 'cancelled'; answered_by: string[];
  created_at: number; updated_at: number;
  chat_message: string;                      // ready-to-paste Italian text for the chat
}

interface FinalVideo {
  leaf_node_id: string; path: string[];      // story → cut → look → sound node ids
  title: string;                             // e.g. "A · Naturale · Minimale · Sobrio"
  duration_ms: number; composed_digest: string;
  approved_digest: string | null; approved_at: number | null;
  export: { status: JobStatus; started_by: 'author' | 'director' | null; url?: string };
  readiness: { errors: number; warnings: number } | null;
}

interface TreeProjection {
  schema_version: 3; session: string; project_title: string;
  tree_version: number;                      // bumps on brief/nodes/status/requests/finals
  brief: Brief | null; brief_version: number;
  coverage: { asset_id: string; status: CoverageStatus; reason: string }[];
  takes: Take[];
  nodes: NodeLight[];                        // all nodes (discarded included, UI collapses them)
  requests: DirectorRequest[];               // open + last 50 closed
  finals: FinalVideo[];
  director: DirectorState;
  queue: Queue;
  next_actions: { actor: 'author' | 'director'; step: Step; parent_id: string | null; message: string }[];
  undo: { event_seq: number; label: string } | null;   // author's last undoable action
  settings: Settings;
  preparation: Preparation;
}

interface DirectorState {
  active: boolean; last_seen_at: number | null; open_requests: number;
  covers_all_takes: boolean;                // false when takes were added after the grant: Studio renews it
}

interface Settings { auto_requests: boolean }  // default true: keeping a node records the next-step request

type PrepareKind = 'proxy' | 'transcript' | 'audio_qc';
interface Preparation {
  running: boolean; kind: PrepareKind | null; done: number; total: number;  // current kind, takes done/total
  next: PrepareKind[]; error: string | null;  // kinds still to run; chain-level failure
}

// get_tree(since_version == tree_version): only the fields that change without a bump
// (VOLATILE_FIELDS). Clients merge them into the cached projection and refetch the
// full tree when the render queue moved (node previews follow the queue).
interface UnchangedTree {
  schema_version: 3; session: string; tree_version: number; unchanged: true;
  takes: Take[]; queue: Queue; director: DirectorState; finals: FinalVideo[]; preparation: Preparation;
}

interface PrepareResult {
  started: boolean;                          // false: nothing was missing
  steps: { kind: PrepareKind; asset_ids: string[] }[];
  takes: Take[]; preparation: Preparation;
}

interface NodeDetail {
  node: NodeLight; path: NodeLight[];        // ancestors, story first
  payload: object;                           // validated stage payload (§4)
  rationale: string; tradeoffs: string; limitations: string;
  sections: Partial<{
    text: string;                            // assembled from real words (story/cut)
    words: { asset_id: string; start_ms: number; end_ms: number; output_ms: number; text: string }[];
    clips: { asset_id: string; start_ms: number; end_ms: number; output_start_ms: number; reason: string; speed_pct?: number }[];
    cuts: { cut_id: string; kind: 'editorial' | 'acoustic'; asset_id: string; start_ms: number; end_ms: number; text: string; restorable: boolean }[];
    joins: { output_ms: number; status: EdgeStatus; reason: string }[];
    beats: { output_start_ms: number; duration_ms: number; kind: string; label: string; reason: string }[];
    events: { output_start_ms: number; duration_ms: number; kind: string; label: string; gain_db?: number }[];
    timeline: object;                        // composed v11 view (clips, captions, overlays, audio)
    metrics: NodeMetrics; evidence: object; preview: PreviewState;
  }>;
}

interface ProposeResult {
  dry_run: boolean; created: string[];       // node ids (empty for dry_run)
  errors: { index: number | null; field: string; message: string }[];
  tree_version: number;
}

interface Comparison {
  a: string; b: string;
  sides: { duration_ms: number; clips: number; joins: number; risky_joins: number; captions: number; issues: number; loudness_lufs: number | null }[];
  deltas: { duration_ms: number; joins: number; issues: number; changed_ranges: { output_start_ms: number; output_end_ms: number }[] };
  matched_instants: { a_output_ms: number; b_output_ms: number; asset_id: string; source_ms: number }[];
}

interface RenderItem { item_id: string; node_id: string; kind: 'excerpt' | 'preview' | 'export'; status: JobStatus; position: number; digest: string }
interface Queue { active: RenderItem | null; queued: RenderItem[]; recent: RenderItem[] }
```

## 4. Proposal payloads (`proposals[]` of `propose`)

Common fields: `title` (≤120), `summary` (≤240, one-line reason shown on the
card), `rationale` (≤1000), `tradeoffs` (≤600), `limitations?` (≤600),
`rank?` (int ≥1, defaults to arrival order), `recommended?` (bool, at most
one true per parent and stage in a call), `evidence_refs?` (≤24 × ≤160).

| Stage | Specific fields | Server-side rules |
|---|---|---|
| story | `clips[] {asset_id,start_ms,end_ms,reason,speed_pct?}` (1–24), `assembled_text?`, `exclusions[]?` same clip shape; call-level `coverage[]` | takes exist, bounds within duration, clip ≥100 ms; text re-assembled from real words; coverage must list every take when sent |
| cut | `clips[]` ordered subset of the parent story clips (1–24; the v11 renderer limit), `engine? {vad, threshold, padding_ms}`, `audio_commands[]?` (audio.* only) | ordered-subset check (v2 `_validate_ordered_subset`); no new cut inside a verified word; metrics recomputed |
| look | `direction {id,label}`, `style_profile`, `caption_settings?`, `commands[]` (caption.\*, graphic.\*, scene.\*, video.\*, image.\*, style.\*; ≤48), `visual_beats[]?` | no clip.\*/audio.\*; commands validated by composing the path on the v11 reducer |
| sound | `settings {music: string\|null, intensity, slots?, smart_mix?}`, `commands[]` (audio.\* only, output clock of the path) | composed on the path; QC music vs speech when rendered |

`derive.edit` kinds: `cut_range {asset_id,start_ms,end_ms,cut_kind}`,
`restore_cut {cut_id}`, `speed {asset_id,start_ms,end_ms,speed_pct,muted?}`,
`caption_text {cue_index,text}`, `commands {mode: 'append'|'replace', commands[]}`,
`brand {style_profile}`. A derived node keeps `parent_id`, sets
`derived_from`, gets a new id; the original is unchanged.

## 5. MCP tools (track D)

Defined in `mcp_tool_catalog.py` (v3 section) and dispatched through
`/api/library/session-tools` to `production_access.py`, which calls the same
service with the project-scoped grant. Names and the mapping from the 69
current tools are in [PRODUCTION_TREE_PLAN.md §5.2 and Appendix A](PRODUCTION_TREE_PLAN.md).
`create_request`, `cancel_request`, `undo`, `approve_finals`,
`create_project` and `save_settings` have **no** MCP tool. `prepare_takes` is
not human-only; wiring it to `pausio_prepare_takes` belongs to track D.

## 6. Invariants every track must test

1. No node is created except by `propose`, `derive` or migration.
2. A node's payload never changes; only `status` changes, with `status_version`.
3. Parent must exist, be of the previous stage and be `kept` when a child is proposed.
4. Keeping/discarding a node never changes another node's status or staleness.
5. `stale.brief` only for story nodes whose brief fingerprint differs; `stale.takes` only when a referenced take or its transcript changed.
6. Final approval is bound to `composed_digest`; export (author or Director) requires `approved_digest == composed_digest`.
7. The Director cannot approve, undo, create/cancel requests or create projects.
8. Every read response is bounded; no private paths, no media bytes in JSON.
