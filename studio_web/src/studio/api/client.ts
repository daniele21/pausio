// Production tree v3 — client interface shared by the HTTP adapter and the
// demo/mock adapter. Components depend on `ProductionApi` only, never on
// fetch or on the mock directly. Contract v3.1, see docs/PRODUCTION_TREE_API.md.

import type {
  ApiErrorBody,
  Brief,
  Comparison,
  DeriveEdit,
  DirectorRequest,
  EvidenceKind,
  FinalVideo,
  NodeDetail,
  NodeSection,
  NodeStatus,
  PrepareKind,
  PrepareResult,
  ProjectSummary,
  ProposalDraft,
  ProposeResult,
  Queue,
  RenderItem,
  RenderKind,
  RequestKind,
  Settings,
  Stage,
  TreeProjection,
  UnchangedTree,
} from './v3';

export interface StatusChange {
  node_id: string;
  status: NodeStatus;
  expected_status_version: number;
}

export interface ProposeOptions {
  /** Story only: take coverage of the published stories. */
  coverage?: { asset_id: string; status: string; reason: string }[];
  answersRequestId?: string;
  dryRun?: boolean;
}

export interface ProductionApi {
  /** 'http' talks to local Studio; 'demo' runs on in-memory fixtures. */
  readonly mode: 'http' | 'demo';
  listProjects(): Promise<{ projects: ProjectSummary[] }>;
  createProject(title: string): Promise<ProjectSummary>;
  /** Full projection; with `sinceVersion` equal to the current version, the volatile-only UnchangedTree. */
  getTree(session: string): Promise<TreeProjection>;
  getTree(session: string, sinceVersion: number | undefined): Promise<TreeProjection | UnchangedTree>;
  getNode(session: string, nodeId: string, sections?: NodeSection[]): Promise<NodeDetail>;
  saveBrief(session: string, expectedTreeVersion: number, brief: Brief): Promise<TreeProjection>;
  /** Author proposal from Studio (origin «author» is assigned by the server). */
  propose(session: string, stage: Stage, parentId: string | null, proposals: ProposalDraft[], opts?: ProposeOptions): Promise<ProposeResult>;
  derive(session: string, nodeIds: string[], edit: DeriveEdit, title?: string, dryRun?: boolean): Promise<ProposeResult>;
  setStatus(session: string, changes: StatusChange[], reason?: string): Promise<TreeProjection>;
  /** `expectedEventSeq` = TreeProjection.undo.event_seq. */
  undo(session: string, expectedEventSeq: number): Promise<TreeProjection>;
  /** Human only (Origin required). Partial settings keep the other values. */
  saveSettings(session: string, expectedTreeVersion: number, settings: Partial<Settings>): Promise<TreeProjection>;
  /** Runs the missing preparations one kind after the other (default: every take, every kind). */
  prepareTakes(session: string, assetIds?: string[], kinds?: PrepareKind[]): Promise<PrepareResult>;
  compare(session: string, a: string, b: string): Promise<Comparison>;
  render(session: string, nodeIds: string[], kind: RenderKind, excerpt?: { start_ms: number; duration_ms: number }): Promise<{ items: RenderItem[] }>;
  getQueue(session: string): Promise<Queue>;
  cancelRender(session: string, itemId: string): Promise<Queue>;
  getEvidence(session: string, nodeId: string, kind: EvidenceKind): Promise<Record<string, unknown>>;
  getReadiness(session: string, nodeId: string): Promise<Record<string, unknown>>;
  listRequests(session: string): Promise<{ requests: DirectorRequest[] }>;
  createRequest(session: string, stage: Stage, targetNodeId: string | null, kind: RequestKind, note: string): Promise<DirectorRequest>;
  cancelRequest(session: string, requestId: string): Promise<DirectorRequest>;
  approveFinals(session: string, items: { leaf_node_id: string; composed_digest: string }[]): Promise<{ finals: FinalVideo[] }>;
  exportFinals(session: string, leafNodeIds: string[]): Promise<{ finals: FinalVideo[] }>;
  /** URL for <video>/<audio>/download; same-origin GET. */
  mediaUrl(session: string, target: { node_id?: string; leaf_node_id?: string; kind: string }): string;
}

/** Error thrown by every adapter; mirrors the server error body. */
export class ApiError extends Error {
  readonly status: number;
  readonly body: ApiErrorBody;

  constructor(status: number, body: ApiErrorBody) {
    super(body.error);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
  }

  get code() {
    return this.body.code;
  }
}
