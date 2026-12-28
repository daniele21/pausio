import type {
  AlternativeDetail,
  BrandCatalogResponse,
  BrandProfileItem,
  BrandProfileTokens,
  EditablePhaseKey,
  JobState,
  LibraryState,
  WaveformResponse,
  WorkflowAnalysisPayload,
  WorkflowApplyPayload,
  WorkflowApplyResult,
  WorkflowBranchChoicesResult,
  WorkflowBriefPayload,
  WorkflowRestorePayload,
  WorkflowRestoreResult,
  WorkflowSelectPayload,
  WorkflowState,
} from './types';

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

const GET_HEADERS: Record<string, string> = {
  'X-Pausio-Client': 'studio',
};

const POST_HEADERS: Record<string, string> = {
  'X-Pausio-Client': 'studio',
  'Content-Type': 'application/json',
};

function buildUrl(path: string, params?: Record<string, string>): string {
  if (!params) return path;
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v) search.set(k, v);
  }
  const qs = search.toString();
  return qs ? `${path}?${qs}` : path;
}

async function parseJsonResponse<T>(response: Response): Promise<T> {
  let payload: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) {
    const errMessage =
      payload &&
      typeof payload === 'object' &&
      'error' in payload &&
      typeof (payload as { error: unknown }).error === 'string'
        ? (payload as { error: string }).error
        : `Errore HTTP ${response.status}`;
    throw new ApiError(errMessage, response.status);
  }
  return payload as T;
}

async function apiGet<T>(
  path: string,
  params?: Record<string, string>,
): Promise<T> {
  const response = await fetch(buildUrl(path, params), {
    method: 'GET',
    headers: GET_HEADERS,
  });
  return parseJsonResponse<T>(response);
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(path, {
    method: 'POST',
    headers: POST_HEADERS,
    body: JSON.stringify(body),
  });
  return parseJsonResponse<T>(response);
}

export function fetchLibraryState(
  session: string,
  variant: string,
): Promise<LibraryState> {
  const params: Record<string, string> = {};
  if (session) params.session = session;
  if (session && variant) params.variant = variant;
  return apiGet<LibraryState>('/api/library/state', params);
}

export function createSession(
  session: string,
  title: string,
): Promise<unknown> {
  return apiPost('/api/library/create', { session, title });
}

export function createVariant(
  session: string,
  variant: string,
): Promise<unknown> {
  return apiPost('/api/library/variant', { session, variant });
}

export function grantFullDirector(
  session: string,
  variant: string,
  assets: string[],
): Promise<unknown> {
  return apiPost('/api/library/grant-session', {
    session,
    assets,
    text: true,
    prepare: true,
    variant,
    edit: true,
    director: 'full',
  });
}

export function revokeSessionGrant(): Promise<unknown> {
  return apiPost('/api/library/revoke-session', {});
}

export function startMediaJob(
  kind: 'preview' | 'export',
  session: string,
  variant: string,
  revision: number,
): Promise<unknown> {
  return apiPost('/api/library/job', {
    kind,
    session,
    variant,
    revision,
  });
}

export function sendProjectCommand(
  session: string,
  variant: string,
  revision: number,
  type: string,
  payload: Record<string, unknown> = {},
): Promise<unknown> {
  return apiPost('/api/library/command', {
    session,
    variant,
    revision,
    type,
    payload,
  });
}

export function sendCommandBatch(
  session: string,
  variant: string,
  revision: number,
  commands: Array<{ type: string; payload: Record<string, unknown> }>,
): Promise<unknown> {
  return apiPost('/api/library/command-batch', {
    session,
    variant,
    revision,
    commands,
  });
}

export async function fetchTakeWaveform(
  session: string,
  asset: string,
): Promise<WaveformResponse> {
  const qs = new URLSearchParams({ session, asset }).toString();
  const res = await fetch(`/api/library/waveform?${qs}`, {
    method: 'GET',
    headers: GET_HEADERS,
  });
  return parseJsonResponse<WaveformResponse>(res);
}

export function fetchWorkflowState(
  session: string,
  variant: string,
): Promise<WorkflowState> {
  return apiPost<WorkflowState>('/api/library/workflow-state', {
    session,
    variant,
  });
}

export function saveWorkflowBrief(
  payload: WorkflowBriefPayload,
): Promise<WorkflowState> {
  return apiPost<WorkflowState>('/api/library/workflow-brief', payload);
}

export function saveWorkflowAnalysis(
  payload: WorkflowAnalysisPayload,
): Promise<WorkflowState> {
  return apiPost<WorkflowState>('/api/library/workflow-analysis', payload);
}

export function fetchWorkflowAlternative(
  session: string,
  variant: string,
  analysis_id: string,
  alternative_id: string,
): Promise<AlternativeDetail> {
  return apiPost<AlternativeDetail>('/api/library/workflow-alternative', {
    session,
    variant,
    analysis_id,
    alternative_id,
  });
}

export function selectWorkflowAlternative(
  payload: WorkflowSelectPayload,
): Promise<WorkflowState> {
  return apiPost<WorkflowState>('/api/library/workflow-select', payload);
}

export function applyWorkflowPhase(
  payload: WorkflowApplyPayload,
): Promise<WorkflowApplyResult> {
  return apiPost<WorkflowApplyResult>('/api/library/workflow-apply', payload);
}

export function branchWorkflowChoices(payload: {
  session: string;
  variant: string;
  workflow_version: number;
  revision: number;
  prefix?: string;
}): Promise<WorkflowBranchChoicesResult> {
  return apiPost<WorkflowBranchChoicesResult>(
    '/api/library/workflow-branch-choices',
    payload,
  );
}

export function restoreWorkflowAnalysis(
  payload: WorkflowRestorePayload,
): Promise<WorkflowRestoreResult> {
  return apiPost<WorkflowRestoreResult>('/api/library/workflow-restore', payload);
}

export function uploadTakeFile(
  session: string,
  file: File,
  onProgress?: (percent: number) => void,
): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/library/upload');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('X-Pausio-Client', 'studio');
    xhr.setRequestHeader('X-Pausio-Session', session);
    xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };

    xhr.onload = () => {
      let payload: unknown = null;
      try {
        payload = JSON.parse(xhr.responseText || 'null');
      } catch {
        payload = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(payload);
      } else {
        const message =
          payload &&
          typeof payload === 'object' &&
          'error' in payload &&
          typeof (payload as { error: unknown }).error === 'string'
            ? (payload as { error: string }).error
            : `Upload non riuscito (HTTP ${xhr.status}).`;
        reject(new ApiError(message, xhr.status));
      }
    };

    xhr.onerror = () => {
      reject(new ApiError('Errore di rete durante il caricamento.', 0));
    };

    xhr.onabort = () => {
      reject(new ApiError('Caricamento annullato.', 0));
    };

    xhr.send(file);
  });
}

export function startWorkflowPreviewJob(
  session: string,
  variant: string,
  revision: number,
  phase: EditablePhaseKey,
  analysisId: string,
  alternativeId: string,
): Promise<JobState> {
  return apiPost<JobState>('/api/library/job', {
    kind: 'workflow-preview',
    session,
    variant,
    revision,
    phase,
    analysis_id: analysisId,
    alternative_id: alternativeId,
  });
}

export function cancelWorkflowPreviewJobs(
  session: string,
  variant: string,
  token?: string,
): Promise<{ status: string; kind: string; removed: number }> {
  return apiPost<{ status: string; kind: string; removed: number }>(
    '/api/library/job',
    token
      ? { kind: 'workflow-preview-cancel', session, variant, token }
      : { kind: 'workflow-preview-cancel', session, variant },
  );
}

export function workflowPreviewMediaUrl(
  session: string,
  variant: string,
  revision: number,
  token: string,
): string {
  const search = new URLSearchParams({
    session,
    variant,
    kind: 'workflow-preview',
    revision: String(revision),
    token,
  });
  return `/api/library/media?${search.toString()}`;
}

export function workflowPreviewFrameUrl(
  session: string,
  variant: string,
  revision: number,
  token: string,
  ms: number,
): string {
  const search = new URLSearchParams({
    session,
    variant,
    kind: 'workflow-preview-frame',
    revision: String(revision),
    token,
    ms: String(Math.max(0, Math.min(180000, Math.round(ms)))),
  });
  return `/api/library/media?${search.toString()}`;
}

export function mediaStreamUrl(
  session: string,
  variant: string,
  kind: 'preview' | 'export',
  revision: number,
): string {
  const search = new URLSearchParams({
    session,
    variant,
    kind,
    revision: String(revision),
  });
  return `/api/library/media?${search.toString()}`;
}

export function advancedEditorUrl(session: string, variant: string): string {
  const search = new URLSearchParams();
  if (session) search.set('session', session);
  if (variant) search.set('variant', variant);
  search.set('mode', 'edit');
  const qs = search.toString();
  return qs ? `/library?${qs}` : '/library?mode=edit';
}

export function applyBrand(w: WorkflowState, profile_id: string, outro?: string) {
  const { session, variant, revision, workflow_version } = w;
  return apiPost<JobState>('/api/library/workflow-brand', {
    session, variant, revision, workflow_version, profile_id, outro,
  });
}

export function fetchBrandProfiles(): Promise<BrandCatalogResponse> {
  return apiPost<BrandCatalogResponse>('/api/library/brand-profiles', {});
}

export function saveBrandProfile(payload: {
  profile_id?: string;
  label: string;
  intent: string;
  base_profile_id?: string | null;
  tokens: BrandProfileTokens;
}): Promise<BrandCatalogResponse & { profile: BrandProfileItem }> {
  return apiPost<BrandCatalogResponse & { profile: BrandProfileItem }>(
    '/api/library/brand-profile-save',
    payload,
  );
}

export function deleteBrandProfile(
  profile_id: string,
): Promise<BrandCatalogResponse & { deleted: string }> {
  return apiPost<BrandCatalogResponse & { deleted: string }>(
    '/api/library/brand-profile-delete',
    { profile_id },
  );
}
