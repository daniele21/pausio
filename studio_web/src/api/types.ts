export type PhaseKey = 'content' | 'audio' | 'video' | 'review';
export type EditablePhaseKey = 'content' | 'audio' | 'video';

export type PhaseStatus =
  | 'blocked'
  | 'ready'
  | 'analyzing'
  | 'review'
  | 'selected'
  | 'stale'
  | 'failed';

export type TakeCoverageStatus =
  | 'included'
  | 'excluded'
  | 'missing_transcript'
  | 'unusable';

export type UncertainEdgeStatus = 'ok' | 'tight' | 'clipped' | 'unknown';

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

export interface TakeCoverage {
  asset_id: string;
  status: TakeCoverageStatus;
  reason: string;
}

export interface ClipRange {
  asset_id: string;
  start_ms: number;
  end_ms: number;
  reason: string;
  speed_pct?: number;
  muted?: boolean;
}

export interface BrandProfileTokens {
  palette: {
    primary: string;
    secondary: string;
    accent: string;
    text: string;
    background: string;
  };
  type: {
    primary_family: string;
    primary_weight: number;
    secondary_family: string;
    secondary_weight: number;
  };
  caption: {
    behavior: string;
    treatment: 'outline' | 'box';
    font_size: number;
    outline_size: number;
    outline_color: string;
    y_pct: number;
  };
  safe_area: { top_pct: number; bottom_pct: number; side_pct: number };
  graphics: { anchor: 'upper_left' | 'upper_center' | 'upper_right' | 'center'; font_size: number };
  layout: { spacing_px: number; corner_radius_px: number };
  motion: { easing: string; duration_ms: number };
  density: { max_graphics_per_minute: number; max_emphasis_per_cue: number };
  audio: { target_lufs: number; true_peak_tenths: number };
}

export interface BrandProfileItem {
  profile_id: string;
  version: number;
  label: string;
  intent: string;
  base_profile_id?: string | null;
  custom?: boolean;
  updated_at?: number;
  tokens: BrandProfileTokens;
}

export interface BrandCatalogResponse {
  profiles: BrandProfileItem[];
  fonts: string[];
  behaviors: string[];
  weights: number[];
  treatments: Array<'outline' | 'box'>;
  anchors: Array<'upper_left' | 'upper_center' | 'upper_right' | 'center'>;
  easings: string[];
}

export interface UncertainEdge {
  output_ms: number;
  status: UncertainEdgeStatus;
  reason: string;
}

export interface VisualBeat {
  output_start_ms: number;
  duration_ms: number;
  kind: string;
  label: string;
  reason: string;
}

export interface TypedCommand {
  type: string;
  payload: Record<string, unknown>;
}

export interface BaseAlternative {
  alternative_id: string;
  rank: number;
  title: string;
  rationale: string;
  tradeoffs: string;
  limitations: string;
  evidence_refs: string[];
  identical_to: string | null;
  duration_ms?: number;
  clip_count?: number;
}

export interface CutItem {
  cut_id: string;
  kind: 'editorial' | 'acoustic';
  asset_id: string;
  start_ms: number;
  end_ms: number;
  reason: string;
  text?: string;
  restorable?: boolean;
}

export interface ContentAlternative extends BaseAlternative {
  clips: ClipRange[];
  assembled_text: string;
  exclusions: ClipRange[];
  is_reference?: boolean;
  editorial_removed_ms?: number;
  acoustic_removed_ms?: number;
  joins_count?: number;
  protected_words_ok?: boolean;
  cut_items?: CutItem[];
  uncertain_edges?: UncertainEdge[];
}

export interface AudioAlternative extends BaseAlternative {
  clips: ClipRange[];
  vad_profile: string;
  pause_removed_ms: number;
  joins_count: number;
  protected_words_ok: boolean;
  uncertain_edges: UncertainEdge[];
  audio_settings?: Record<string, unknown> | null;
  commands?: TypedCommand[];
}

export interface VideoAlternative extends BaseAlternative {
  clips?: ClipRange[];
  direction_label: string;
  style_profile: string;
  visual_beats: VisualBeat[];
  caption_settings?: Record<string, unknown> | null;
  commands?: TypedCommand[];
}

export type AnyAlternative =
  | ContentAlternative
  | AudioAlternative
  | VideoAlternative;

export interface BaseAnalysis<TAlt extends BaseAlternative> {
  analysis_id: string;
  phase?: EditablePhaseKey;
  created_at?: number | string;
  actor?: string;
  summary?: string;
  notes?: string;
  take_coverage?: TakeCoverage[];
  alternatives: TAlt[];
  limitations?: string;
  parent_selection_id?: string | null;
}

export type ContentAnalysis = BaseAnalysis<ContentAlternative> & {
  take_coverage: TakeCoverage[];
};

export type AudioAnalysis = BaseAnalysis<AudioAlternative>;

export type VideoAnalysis = BaseAnalysis<VideoAlternative>;

export type AudioChoice = {analysis_id:string; alternative_id:string};
export type VideoChoice = {analysis_id:string; alternative_id:string};
export type LockedVideoChoice = VideoChoice & {
  content_alternative_id?: string | null;
  title: string;
  direction_label?: string;
  style_profile?: string;
  duration_ms?: number;
};
export type VideoSource = AudioChoice & {content_alternative_id:string; title:string; clip_count:number; duration_ms:number};

export interface Selection {
  video_sources?: VideoSource[];
  video_choices?: LockedVideoChoice[];
  audio_sources?: Array<{alternative_id:string;title:string;duration_ms:number}>;
  content_alternative_id?:string;
  selection_id?: string;
  phase: EditablePhaseKey;
  analysis_id: string;
  alternative_id: string;
  reason: string;
  decision_mode: 'human' | 'delegated';
  created_at?: number | string;
  title?: string;
  duration_ms?: number;
  clip_count?: number;
}

export interface PhaseState<TAnalysis, TSelection> {
  by_source?: Record<string,TAnalysis>;
  status: PhaseStatus;
  analysis: TAnalysis | null;
  selection: TSelection | null;
  stale_reason?: string | null;
  error?: string | null;
  applied?: boolean;
}

export interface ReviewPhaseState {
  status: PhaseStatus;
  preview_ready: boolean;
  approved: boolean;
  export_ready: boolean;
  stale_reason: string | null;
}

export interface LegacyV1Info {
  present: boolean;
  version: number;
  steps: string[];
  resume: string;
}

export interface ArchivedAlternativeSummary {
  alternative_id: string;
  rank: number;
  title: string;
  duration_ms?: number | null;
}

export interface ArchivedRecord {
  phase?: EditablePhaseKey;
  analysis_id?: string;
  selection_id?: string;
  alternative_id?: string;
  version?: number;
  actor?: string;
  summary?: string;
  alternatives?: ArchivedAlternativeSummary[];
  alternatives_count?: number;
  stale?: boolean;
  stale_reasons?: string[];
  created_at?: number | string;
  reason?: string;
  title?: string;
  [key: string]: unknown;
}

export interface WorkflowState {
  sound_profile?: { version: number; settings: { director: { automatic: boolean }; intensity: string } };
  previous_video_sources?: Array<{source: VideoSource; analysis: VideoAnalysis}>;
  brand_default?: string;
  director_outro?: {template:string; instruction:string};
  brand_outros?: Record<string, string>;
  brand_profile?: string | null;
  brand_catalog?: BrandProfileItem[];
  schema_version: 2;
  session: string;
  variant: string;
  workflow_version: number;
  revision: number;
  tape_digest: string;
  takes_fingerprint: string;
  brief: Brief | null;
  brief_fingerprint: string | null;
  active_phase: PhaseKey;
  next_action: string;
  phases: {
    content: PhaseState<ContentAnalysis, Selection>;
    audio: PhaseState<AudioAnalysis, Selection>;
    video: PhaseState<VideoAnalysis, Selection>;
    review: ReviewPhaseState;
  };
  archived_analyses: ArchivedRecord[];
  archived_selections: ArchivedRecord[];
  legacy_v1: LegacyV1Info | null;
}

export interface WordSpan {
  text: string;
  start_ms: number;
  end_ms: number;
}

export interface WaveformResponse {
  asset_id: string;
  duration_ms: number;
  has_audio: boolean;
  peaks: number[];
}

export interface AudioSourceRef {
  analysis_id: string;
  alternative_id: string;
  content_alternative_id?: string | null;
}

export interface AlternativeDetail {
  review?: {clip_texts:string[]; clip_words?:WordSpan[][]; cuts:(CutItem & {insert_at:number | null})[]; edges:UncertainEdge[]; verified_timing:boolean};
  clip_words?: WordSpan[][];
  source_clips?: ClipRange[] | null;
  audio_source?: AudioSourceRef | null;
  preview_token?: string | null;
  rendered_visuals?: VisualBeat[];
  analysis_id: string;
  alternative_id: string;
  phase: EditablePhaseKey;
  alternative: AnyAlternative;
}

export interface WorkflowApplyResult {
  workflow: WorkflowState;
  revision: number;
  applied_commands: TypedCommand[];
}

export interface WorkflowBriefPayload {
  session: string;
  variant: string;
  workflow_version: number;
  revision: number;
  brief: Brief;
}

export interface WorkflowAnalysisPayload {
  create_outro?: {analysis_id:string; alternative_id:string; outro:{template:string; text?:string; topic?:string}};
  content_alternative_id?:string;
  restore_cut?: {analysis_id:string; alternative_id:string; cut_id:string};
  create_cut?: {
    analysis_id: string;
    alternative_id: string;
    asset_id: string;
    start_ms: number;
    end_ms: number;
    reason?: string;
    kind?: 'editorial' | 'acoustic';
    title?: string;
    replace_alternative_id?: string;
    overwrite?: boolean;
  };
  create_speed?: {
    analysis_id: string;
    alternative_id: string;
    asset_id: string;
    start_ms: number;
    end_ms: number;
    speed_pct: number;
    muted?: boolean;
    reason?: string;
    title?: string;
    replace_alternative_id?: string;
    overwrite?: boolean;
  };
  session: string;
  variant: string;
  workflow_version: number;
  revision: number;
  phase: EditablePhaseKey;
  summary?: string;
  take_coverage?: TakeCoverage[];
  alternatives: Array<Record<string, unknown>>;
}

export interface WorkflowSelectPayload {
  audio_choices?:AudioChoice[];
  video_choices?:VideoChoice[];
  alternative_ids?:string[];
  session: string;
  variant: string;
  workflow_version: number;
  revision: number;
  phase: EditablePhaseKey;
  analysis_id: string;
  alternative_id: string;
  reason: string;
  decision_mode: 'human';
}

export interface WorkflowApplyPayload {
  session: string;
  variant: string;
  workflow_version: number;
  revision: number;
  phase: EditablePhaseKey;
  analysis_id?: string;
  alternative_id?: string;
}

export interface WorkflowBranchChoicesResult {
  source_variant: string;
  created: Array<{
    variant: string;
    title: string;
    analysis_id: string;
    alternative_id: string;
    revision: number;
  }>;
}

export interface WorkflowRestorePayload {
  session: string;
  variant: string;
  workflow_version: number;
  revision: number;
  analysis_id: string;
  target_variant?: string;
}

export interface WorkflowRestoreResult {
  workflow: WorkflowState;
  variant: string;
  phase: EditablePhaseKey;
  restored_analysis_id: string;
  created_variant: boolean;
}

export interface SessionItem {
  id: string;
  title: string;
  created_at: string;
  take_count: number;
}

export interface TakeDerivedRecord {
  kind: string;
  cache_key: string;
  size_bytes: number;
  present: boolean;
  metadata: Record<string, unknown>;
}

export interface TakeItem {
  asset_id: string;
  label: string;
  size_bytes: number;
  provenance: string;
  present: boolean;
  metadata: {
    duration_ms?: number;
    has_audio?: boolean;
    width?: number;
    height?: number;
    [key: string]: unknown;
  };
  derived: TakeDerivedRecord[];
}

export interface AudioClipPlacement {
  outro_music?: boolean;
  id: string;
  asset_sha256: string;
  filename: string;
  start_ms: number;
  duration_ms: number;
  gain_db: number;
  muted?: boolean;
  bus?: 'fx' | 'music' | 'riser' | 'sfx' | 'voiceover';
  source_start_ms?: number;
  fade_in_ms?: number;
  fade_out_ms?: number;
}

export interface TitleGraphic {
  id: string;
  segment_id: string;
  start_ms: number;
  end_ms: number;
  text: string;
  x_pct: number;
  y_pct: number;
  kind: string;
  animation: string;
  color: string;
  font_size: number;
}

export interface ProjectSummary {
  graphic_overlays?: TitleGraphic[];
  revision: number;
  clips: Array<{
    clip_id?: string;
    id?: string;
    source: { sha256: string; filename: string; duration_ms: number; has_audio: boolean };
    start_ms: number;
    end_ms: number;
    output_start_ms: number;
    output_end_ms: number;
    speed_pct?: number;
    muted?: boolean;
  }>;
  audio_clips?: AudioClipPlacement[];
  approved: boolean;
  can_undo: boolean;
  can_redo: boolean;
  duration_ms: number;
  preview_ready: boolean;
  export_ready: boolean;
  review_ready?: boolean;
  caption_count?: number;
  style_profile?: {profile_id?: string; outro?: {template?: string}} | null;
  audio_mix?: { voice_muted?: boolean; fx_muted?: boolean };
  monitor_key?: string;
}

export interface JobState {
  session?: string;
  variant?: string;
  revision?: number;
  status: 'idle' | 'running' | 'queued' | 'done' | 'error';
  kind: string | null;
  done: number;
  total: number;
  error: string | null;
  failed?: number;
  token?: string;
  reused?: boolean;
  position?: number;
}

export interface PreviewQueueEntry {
  token: string;
  phase: EditablePhaseKey;
  analysis_id: string;
  alternative_id: string;
  revision: number;
  label?: string | null;
  status: 'queued' | 'running' | 'done' | 'error';
  position?: number;
  error?: string | null;
}

export interface PreviewQueueState {
  active: PreviewQueueEntry | null;
  queued: PreviewQueueEntry[];
  recent: PreviewQueueEntry[];
}

export interface McpAccessSummary {
  active: boolean;
  session?: string;
  variant?: string;
  count?: number;
  text?: boolean;
  prepare?: boolean;
  edit?: boolean;
  seconds?: number | null;
  full_director?: boolean;
  until_revoked?: boolean;
  director?: { frames: boolean; audio: boolean };
  director_batches?: number;
  director_reads?: Record<string, number>;
}

export interface LibraryState {
  director_ui_version?: number;
  mcp_access?: McpAccessSummary | null;
  sessions: SessionItem[];
  takes: TakeItem[];
  variants: string[];
  project: ProjectSummary | null;
  max_asset_bytes?: number;
  job: JobState;
  preview_queue?: PreviewQueueState;
}
