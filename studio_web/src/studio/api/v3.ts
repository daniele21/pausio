// Production tree v3 — contract v3.1 (TypeScript mirror; frozen at M0, extended by track K).
// Source of truth: src/pausio/production_contract.py + docs/PRODUCTION_TREE_API.md.
// tests/test_production_contract.py parses the `export const` arrays below and
// fails if they drift from Python. Keep them as single-line string arrays.

export const SCHEMA_VERSION = 3 as const;
export const STAGES = ['story', 'cut', 'look', 'sound'] as const;
export const STEPS = ['takes', 'story', 'cut', 'look', 'sound', 'export'] as const;
export const NODE_STATUSES = ['proposed', 'kept', 'discarded'] as const;
export const NODE_ORIGINS = ['director', 'author', 'migrated'] as const;
export const ACTORS = ['mcp', 'studio'] as const;
export const REQUEST_KINDS = ['proposals', 'variant'] as const;
export const REQUEST_STATUSES = ['open', 'answered', 'cancelled'] as const;
export const COVERAGE_STATUSES = ['included', 'excluded', 'missing_transcript', 'unusable'] as const;
export const EDGE_STATUSES = ['ok', 'tight', 'clipped', 'unknown'] as const;
export const WARNING_SEVERITIES = ['error', 'warning'] as const;
export const RENDER_KINDS = ['excerpt', 'preview'] as const;
export const QUEUE_KINDS = ['excerpt', 'preview', 'export'] as const;
export const JOB_STATUSES = ['none', 'queued', 'running', 'ready', 'failed', 'cancelled'] as const;
export const EXPORT_STARTERS = ['author', 'director'] as const;
export const DERIVE_KINDS = ['cut_range', 'restore_cut', 'speed', 'caption_text', 'commands', 'brand'] as const;
export const NODE_SECTIONS = ['text', 'words', 'clips', 'cuts', 'joins', 'beats', 'events', 'timeline', 'metrics', 'evidence', 'preview'] as const;
export const EVIDENCE_KINDS = ['cut', 'look', 'sound'] as const;
export const ERROR_CODES = ['invalid_argument', 'validation', 'stage_order', 'not_found', 'forbidden', 'stale_version', 'conflict', 'busy', 'rate_limited', 'not_implemented', 'internal'] as const;
export const PREPARE_KINDS = ['proxy', 'transcript', 'audio_qc'] as const;
/** TreeProjection fields that change without bumping tree_version (carried by UnchangedTree). */
export const VOLATILE_FIELDS = ['takes', 'queue', 'director', 'finals', 'preparation'] as const;

export const PARENT_STAGE: Record<Stage, Stage | null> = { story: null, cut: 'story', look: 'cut', sound: 'look' };
export const CHILD_STAGE: Record<Stage, Stage | null> = { story: 'cut', cut: 'look', look: 'sound', sound: null };

export type Stage = (typeof STAGES)[number];
export type Step = (typeof STEPS)[number];
export type NodeStatus = (typeof NODE_STATUSES)[number];
export type Origin = (typeof NODE_ORIGINS)[number];
export type Actor = (typeof ACTORS)[number];
export type RequestKind = (typeof REQUEST_KINDS)[number];
export type RequestStatus = (typeof REQUEST_STATUSES)[number];
export type CoverageStatus = (typeof COVERAGE_STATUSES)[number];
export type EdgeStatus = (typeof EDGE_STATUSES)[number];
export type Severity = (typeof WARNING_SEVERITIES)[number];
export type RenderKind = (typeof RENDER_KINDS)[number];
export type QueueKind = (typeof QUEUE_KINDS)[number];
export type JobStatus = (typeof JOB_STATUSES)[number];
export type ExportStarter = (typeof EXPORT_STARTERS)[number];
export type DeriveKind = (typeof DERIVE_KINDS)[number];
export type NodeSection = (typeof NODE_SECTIONS)[number];
export type EvidenceKind = (typeof EVIDENCE_KINDS)[number];
export type ErrorCode = (typeof ERROR_CODES)[number];
export type PrepareKind = (typeof PREPARE_KINDS)[number];
export type VolatileField = (typeof VOLATILE_FIELDS)[number];
export type Intensity = 'off' | 'minimal' | 'balanced' | 'expressive';

export interface Brief {
  audience: string;
  thesis: string;
  context: string;
  takeaway: string;
  format: string;
  tone: string;
  target_duration_s: number | null;
  constraints: string[];
  required_claims: string[];
}

export interface Take {
  asset_id: string;
  label: string;
  duration_ms: number;
  has_audio: boolean;
  prepared: { proxy: boolean; transcript: boolean; audio_qc: boolean };
  preparing: boolean;
  error: string | null;
}

export interface Warning {
  code: string;
  severity: Severity;
  message: string;
  output_ms?: number;
}

export interface NodeMetrics {
  duration_ms: number;
  takes_used?: number;
  pause_removed_ms?: number;
  joins_count?: number;
  risky_joins?: number;
  element_count?: number;
  style_label?: string;
  intensity?: Intensity;
  has_music?: boolean;
}

export interface PreviewState {
  status: JobStatus;
  kind?: RenderKind;
  url?: string;
  digest?: string;
}

export interface NodeLight {
  node_id: string;
  stage: Stage;
  parent_id: string | null;
  derived_from: string | null;
  origin: Origin;
  actor: Actor;
  title: string;
  summary: string;
  rank: number;
  recommended: boolean;
  status: NodeStatus;
  status_version: number;
  created_at: number;
  metrics: NodeMetrics;
  warnings: Warning[];
  stale: { brief: boolean; takes: boolean };
  preview: PreviewState;
  answers_request_id: string | null;
}

export interface DirectorRequest {
  request_id: string;
  stage: Stage;
  target_node_id: string | null;
  kind: RequestKind;
  note: string;
  status: RequestStatus;
  answered_by: string[];
  created_at: number;
  updated_at: number;
  chat_message: string;
}

export interface FinalVideo {
  leaf_node_id: string;
  path: string[];
  title: string;
  duration_ms: number;
  composed_digest: string;
  approved_digest: string | null;
  approved_at: number | null;
  export: { status: JobStatus; started_by: ExportStarter | null; url?: string };
  readiness: { errors: number; warnings: number } | null;
}

export interface RenderItem {
  item_id: string;
  node_id: string;
  kind: QueueKind;
  status: JobStatus;
  position: number;
  digest: string;
}

export interface Queue {
  active: RenderItem | null;
  queued: RenderItem[];
  recent: RenderItem[];
}

export interface NextAction {
  actor: 'author' | 'director';
  step: Step;
  parent_id: string | null;
  message: string;
}

export interface DirectorState {
  /** The project-scoped AI Director grant is active on this project. */
  active: boolean;
  last_seen_at: number | null;
  open_requests: number;
  /** False when takes were added after the grant: Studio renews it. */
  covers_all_takes: boolean;
}

/** The author's last undoable action: «Annulla» calls undo(event_seq). */
export interface UndoTarget {
  /** Equals the tree_version produced by that action. */
  event_seq: number;
  /** Italian, e.g. «Porta avanti “Naturale”». */
  label: string;
}

export interface Settings {
  /** Keeping a proposal records a request for the next step to the Director. */
  auto_requests: boolean;
}

export const DEFAULT_SETTINGS: Settings = { auto_requests: true };

/** Take preparation run by prepare_takes (one kind at a time). */
export interface Preparation {
  running: boolean;
  kind: PrepareKind | null;
  /** Takes done / total in the current kind. */
  done: number;
  total: number;
  /** Kinds still to run after the current one. */
  next: PrepareKind[];
  error: string | null;
}

export interface TreeProjection {
  schema_version: typeof SCHEMA_VERSION;
  session: string;
  project_title: string;
  tree_version: number;
  brief: Brief | null;
  brief_version: number;
  coverage: { asset_id: string; status: CoverageStatus; reason: string }[];
  takes: Take[];
  nodes: NodeLight[];
  requests: DirectorRequest[];
  finals: FinalVideo[];
  director: DirectorState;
  queue: Queue;
  next_actions: NextAction[];
  undo: UndoTarget | null;
  settings: Settings;
  preparation: Preparation;
}

/** get_tree(since_version) body when nothing in the tree changed: the volatile fields only. */
export interface UnchangedTree extends Pick<TreeProjection, VolatileField> {
  schema_version: typeof SCHEMA_VERSION;
  session: string;
  tree_version: number;
  unchanged: true;
}

export function isUnchanged(tree: TreeProjection | UnchangedTree): tree is UnchangedTree {
  return (tree as UnchangedTree).unchanged === true;
}

export interface PrepareResult {
  started: boolean;
  steps: { kind: PrepareKind; asset_ids: string[] }[];
  takes: Take[];
  preparation: Preparation;
}

/** Common fields of a proposal sent with propose() (stage fields: API §4). */
export interface ProposalDraft {
  title: string;
  summary: string;
  rationale: string;
  tradeoffs: string;
  limitations?: string;
  rank?: number;
  recommended?: boolean;
  [field: string]: unknown;
}

export interface WordRef { asset_id: string; start_ms: number; end_ms: number; output_ms: number; text: string }
export interface ClipRef { asset_id: string; start_ms: number; end_ms: number; output_start_ms: number; reason: string; speed_pct?: number }
export interface CutRef { cut_id: string; kind: 'editorial' | 'acoustic'; asset_id: string; start_ms: number; end_ms: number; text: string; restorable: boolean }
export interface JoinRef { output_ms: number; status: EdgeStatus; reason: string }
export interface BeatRef { output_start_ms: number; duration_ms: number; kind: string; label: string; reason: string }
export interface EventRef { output_start_ms: number; duration_ms: number; kind: string; label: string; gain_db?: number }

export interface NodeDetail {
  node: NodeLight;
  path: NodeLight[];
  payload: Record<string, unknown>;
  rationale: string;
  tradeoffs: string;
  limitations: string;
  sections: Partial<{
    text: string;
    words: WordRef[];
    clips: ClipRef[];
    cuts: CutRef[];
    joins: JoinRef[];
    beats: BeatRef[];
    events: EventRef[];
    timeline: Record<string, unknown>;
    metrics: NodeMetrics;
    evidence: Record<string, unknown>;
    preview: PreviewState;
  }>;
}

export interface FieldError { index: number | null; field: string; message: string }

export interface ProposeResult {
  dry_run: boolean;
  created: string[];
  errors: FieldError[];
  tree_version: number;
}

export interface Comparison {
  a: string;
  b: string;
  sides: { duration_ms: number; clips: number; joins: number; risky_joins: number; captions: number; issues: number; loudness_lufs: number | null }[];
  deltas: { duration_ms: number; joins: number; issues: number; changed_ranges: { output_start_ms: number; output_end_ms: number }[] };
  matched_instants: { a_output_ms: number; b_output_ms: number; asset_id: string; source_ms: number }[];
}

export interface ProjectSummary {
  session: string;
  project_title: string;
  takes: number;
  finals_ready: number;
  updated_at: number | null;
}

export type DeriveEdit =
  | { kind: 'cut_range'; asset_id: string; start_ms: number; end_ms: number; cut_kind: 'editorial' | 'acoustic' }
  | { kind: 'restore_cut'; cut_id: string }
  | { kind: 'speed'; asset_id: string; start_ms: number; end_ms: number; speed_pct: number; muted?: boolean }
  | { kind: 'caption_text'; cue_index: number; text: string }
  | { kind: 'commands'; mode: 'append' | 'replace'; commands: { type: string; payload: Record<string, unknown> }[] }
  | { kind: 'brand'; style_profile: string };

export interface ApiErrorBody {
  error: string;
  code: ErrorCode;
  details?: FieldError[];
  latest?: Record<string, unknown>;
}
