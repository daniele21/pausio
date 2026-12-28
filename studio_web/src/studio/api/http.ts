// HTTP adapter for the v3 contract (docs/PRODUCTION_TREE_API.md §2).
// Every failure surfaces as ApiError with the server's body; nothing is ever
// faked here (a 501 from an unimplemented service is shown as such).
import { ApiError, type ProductionApi, type ProposeOptions, type StatusChange } from './client';
import type { DirectorAccessApi, StudioApi, TakesApi } from './extras';
import type {
  ApiErrorBody,
  Brief,
  Comparison,
  DeriveEdit,
  DirectorRequest,
  ErrorCode,
  EvidenceKind,
  FinalVideo,
  NodeDetail,
  NodeSection,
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
import { ERROR_CODES } from './v3';

const BASE = '/api/v3/';
const CLIENT_HEADER = { 'X-Pausio-Client': 'studio' } as const;

type Fetch = typeof fetch;

function errorBody(status: number, payload: unknown): ApiErrorBody {
  if (payload && typeof payload === 'object' && typeof (payload as { error?: unknown }).error === 'string') {
    const raw = payload as Partial<ApiErrorBody> & { error: string };
    const code: ErrorCode = (ERROR_CODES as readonly string[]).includes(raw.code as string)
      ? (raw.code as ErrorCode)
      : status >= 500
        ? 'internal'
        : 'invalid_argument';
    return { error: raw.error, code, details: raw.details, latest: raw.latest };
  }
  if (status === 429) return { error: 'Troppe richieste, riprova tra un minuto.', code: 'rate_limited' };
  return {
    error: status === 501 ? 'Funzione non ancora disponibile in questa versione di Pausio.' : `Errore HTTP ${status}.`,
    code: status === 501 ? 'not_implemented' : status >= 500 ? 'internal' : 'invalid_argument',
  };
}

async function parse<T>(response: Response): Promise<T> {
  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) throw new ApiError(response.status, errorBody(response.status, payload));
  if (payload === null) throw new ApiError(response.status, { error: 'Risposta vuota da Studio.', code: 'internal' });
  return payload as T;
}

function networkError(): ApiError {
  return new ApiError(0, {
    error: 'Studio non raggiungibile. Controlla che Pausio sia in esecuzione e ricarica la pagina.',
    code: 'internal',
  });
}

export function queryString(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue;
    search.set(key, String(value));
  }
  const qs = search.toString();
  return qs ? `?${qs}` : '';
}

export class HttpProductionApi implements ProductionApi {
  readonly mode = 'http' as const;
  private readonly fetchImpl: Fetch;

  constructor(fetchImpl?: Fetch) {
    this.fetchImpl = fetchImpl ?? ((input, init) => fetch(input, init));
  }

  private async get<T>(path: string, params: Record<string, string | number | undefined | null>): Promise<T> {
    let response: Response;
    try {
      response = await this.fetchImpl(`${BASE}${path}${queryString(params)}`, {
        method: 'GET',
        headers: { ...CLIENT_HEADER },
        credentials: 'same-origin',
      });
    } catch {
      throw networkError();
    }
    return parse<T>(response);
  }

  private async post<T>(path: string, body: Record<string, unknown>): Promise<T> {
    let response: Response;
    try {
      response = await this.fetchImpl(`${BASE}${path}`, {
        method: 'POST',
        headers: { ...CLIENT_HEADER, 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify(body),
      });
    } catch {
      throw networkError();
    }
    return parse<T>(response);
  }

  listProjects(): Promise<{ projects: ProjectSummary[] }> {
    return this.get('projects', {});
  }

  createProject(title: string): Promise<ProjectSummary> {
    return this.post('projects', { title });
  }

  getTree(session: string): Promise<TreeProjection>;
  getTree(session: string, sinceVersion: number | undefined): Promise<TreeProjection | UnchangedTree>;
  getTree(session: string, sinceVersion?: number): Promise<TreeProjection | UnchangedTree> {
    return this.get('tree', { session, since_version: sinceVersion });
  }

  getNode(session: string, nodeId: string, sections?: NodeSection[]): Promise<NodeDetail> {
    return this.get('node', { session, node_id: nodeId, sections: sections && sections.length ? sections.join(',') : undefined });
  }

  saveBrief(session: string, expectedTreeVersion: number, brief: Brief): Promise<TreeProjection> {
    return this.post('brief', { session, expected_tree_version: expectedTreeVersion, brief });
  }

  propose(session: string, stage: Stage, parentId: string | null, proposals: ProposalDraft[], opts: ProposeOptions = {}): Promise<ProposeResult> {
    const body: Record<string, unknown> = { session, stage, parent_id: parentId, proposals };
    if (opts.coverage !== undefined) body.coverage = opts.coverage;
    if (opts.answersRequestId !== undefined) body.answers_request_id = opts.answersRequestId;
    if (opts.dryRun !== undefined) body.dry_run = opts.dryRun;
    return this.post('propose', body);
  }

  saveSettings(session: string, expectedTreeVersion: number, settings: Partial<Settings>): Promise<TreeProjection> {
    return this.post('settings', { session, expected_tree_version: expectedTreeVersion, settings });
  }

  prepareTakes(session: string, assetIds?: string[], kinds?: PrepareKind[]): Promise<PrepareResult> {
    const body: Record<string, unknown> = { session };
    if (assetIds !== undefined) body.asset_ids = assetIds;
    if (kinds !== undefined) body.kinds = kinds;
    return this.post('takes/prepare', body);
  }

  derive(session: string, nodeIds: string[], edit: DeriveEdit, title?: string, dryRun?: boolean): Promise<ProposeResult> {
    const body: Record<string, unknown> = { session, node_ids: nodeIds, edit };
    if (title !== undefined) body.title = title;
    if (dryRun !== undefined) body.dry_run = dryRun;
    return this.post('derive', body);
  }

  setStatus(session: string, changes: StatusChange[], reason?: string): Promise<TreeProjection> {
    const body: Record<string, unknown> = { session, changes };
    if (reason) body.reason = reason;
    return this.post('status', body);
  }

  undo(session: string, expectedEventSeq: number): Promise<TreeProjection> {
    return this.post('undo', { session, expected_event_seq: expectedEventSeq });
  }

  compare(session: string, a: string, b: string): Promise<Comparison> {
    return this.post('compare', { session, a, b });
  }

  render(session: string, nodeIds: string[], kind: RenderKind, excerpt?: { start_ms: number; duration_ms: number }): Promise<{ items: RenderItem[] }> {
    const body: Record<string, unknown> = { session, node_ids: nodeIds, kind };
    if (excerpt) body.excerpt = excerpt;
    return this.post('render', body);
  }

  getQueue(session: string): Promise<Queue> {
    return this.get('queue', { session });
  }

  cancelRender(session: string, itemId: string): Promise<Queue> {
    return this.post('queue/cancel', { session, item_id: itemId });
  }

  getEvidence(session: string, nodeId: string, kind: EvidenceKind): Promise<Record<string, unknown>> {
    return this.post('evidence', { session, node_id: nodeId, kind });
  }

  getReadiness(session: string, nodeId: string): Promise<Record<string, unknown>> {
    return this.post('readiness', { session, node_id: nodeId });
  }

  listRequests(session: string): Promise<{ requests: DirectorRequest[] }> {
    return this.get('requests', { session });
  }

  createRequest(session: string, stage: Stage, targetNodeId: string | null, kind: RequestKind, note: string): Promise<DirectorRequest> {
    return this.post('requests', { session, stage, target_node_id: targetNodeId, kind, note });
  }

  cancelRequest(session: string, requestId: string): Promise<DirectorRequest> {
    return this.post('requests/cancel', { session, request_id: requestId });
  }

  approveFinals(session: string, items: { leaf_node_id: string; composed_digest: string }[]): Promise<{ finals: FinalVideo[] }> {
    return this.post('finals/approve', { session, items });
  }

  exportFinals(session: string, leafNodeIds: string[]): Promise<{ finals: FinalVideo[] }> {
    return this.post('finals/export', { session, leaf_node_ids: leafNodeIds });
  }

  mediaUrl(session: string, target: { node_id?: string; leaf_node_id?: string; kind: string }): string {
    return `${BASE}media${queryString({ session, node_id: target.node_id, leaf_node_id: target.leaf_node_id, kind: target.kind })}`;
  }
}

/** Library upload reused by the v3 contract for takes (§1 «Takes»); preparation is prepareTakes. */
export class HttpTakesApi implements TakesApi {
  uploadTake(session: string, file: File, onProgress?: (percent: number) => void): Promise<void> {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/library/upload');
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');
      xhr.setRequestHeader('X-Pausio-Client', 'studio');
      xhr.setRequestHeader('X-Pausio-Session', session);
      xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && onProgress) onProgress(Math.round((event.loaded / event.total) * 100));
      };
      xhr.onload = () => {
        let payload: unknown = null;
        try {
          payload = JSON.parse(xhr.responseText || 'null');
        } catch {
          payload = null;
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve();
        else reject(new ApiError(xhr.status, errorBody(xhr.status, payload)));
      };
      xhr.onerror = () => reject(networkError());
      xhr.onabort = () => reject(new ApiError(0, { error: 'Caricamento annullato.', code: 'invalid_argument' }));
      xhr.send(file);
    });
  }
}

export class HttpDirectorAccessApi implements DirectorAccessApi {
  private readonly fetchImpl: Fetch;

  constructor(fetchImpl?: Fetch) {
    this.fetchImpl = fetchImpl ?? ((input, init) => fetch(input, init));
  }

  private async post(path: string, body: Record<string, unknown>): Promise<void> {
    let response: Response;
    try {
      response = await this.fetchImpl(path, {
        method: 'POST',
        headers: { ...CLIENT_HEADER, 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify(body),
      });
    } catch {
      throw networkError();
    }
    await parse<unknown>(response);
  }

  revokeDirector(): Promise<void> {
    return this.post('/api/library/revoke-session', {});
  }

  grantDirector(session: string, assetIds: string[]): Promise<void> {
    return this.post('/api/library/grant-session', {
      session,
      assets: assetIds,
      text: true,
      prepare: true,
      director: 'full',
      project: true,
    });
  }
}

export function createHttpApi(fetchImpl?: Fetch): StudioApi {
  const api = new HttpProductionApi(fetchImpl) as HttpProductionApi & StudioApi;
  api.takes = new HttpTakesApi();
  api.directorAccess = new HttpDirectorAccessApi(fetchImpl);
  return api;
}
