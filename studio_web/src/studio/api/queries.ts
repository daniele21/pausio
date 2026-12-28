// TanStack Query hooks over the active adapter. The tree query is the single
// source of truth for statuses: components never keep their own copy.
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useApi } from './context';
import { VOLATILE_FIELDS, isUnchanged, type NodeSection, type Queue, type TreeProjection, type UnchangedTree } from './v3';
import { ApiError, type ProductionApi } from './client';

export const qk = {
  projects: ['v3', 'projects'] as const,
  tree: (session: string) => ['v3', 'tree', session] as const,
  node: (session: string, nodeId: string) => ['v3', 'node', session, nodeId] as const,
  compare: (session: string, a: string, b: string) => ['v3', 'compare', session, a, b] as const,
  readiness: (session: string, nodeId: string) => ['v3', 'readiness', session, nodeId] as const,
};

export const FAST_POLL_MS = 2000;

/** Retry only what can heal by itself: network errors and transient 5xx (not 501). */
export function shouldRetry(count: number, error: unknown, max = 2): boolean {
  if (count >= max) return false;
  if (!(error instanceof ApiError)) return true;
  if (error.code === 'not_implemented' || error.code === 'rate_limited') return false;
  return error.status === 0 || error.status >= 500;
}
export const SLOW_POLL_MS = 10000;

/** True when something is moving: the Director is at work or a job is running. */
export function isBusy(tree: TreeProjection, nowMs: number = Date.now()): boolean {
  const recentlySeen = tree.director.last_seen_at !== null && nowMs / 1000 - tree.director.last_seen_at < 180;
  const directorWorking = tree.director.active && (tree.director.open_requests > 0 || recentlySeen);
  const queueBusy = tree.queue.active !== null || tree.queue.queued.length > 0;
  const exporting = tree.finals.some((f) => f.export.status === 'queued' || f.export.status === 'running');
  const preparing = tree.preparation.running || tree.takes.some((t) => t.preparing);
  return directorWorking || queueBusy || exporting || preparing;
}

export function pollInterval(tree: TreeProjection | undefined): number | false {
  if (!tree) return false;
  return isBusy(tree) ? FAST_POLL_MS : SLOW_POLL_MS;
}

export function useProjects() {
  const api = useApi();
  return useQuery({ queryKey: qk.projects, queryFn: () => api.listProjects() });
}

/** The cached projection with the volatile fields of an «unchanged» answer (nothing else moves). */
export function mergeVolatile(prev: TreeProjection, next: UnchangedTree): TreeProjection {
  const merged: TreeProjection = { ...prev };
  for (const field of VOLATILE_FIELDS) {
    (merged as unknown as Record<string, unknown>)[field] = next[field];
  }
  return merged;
}

function queueKey(queue: Queue): string {
  return JSON.stringify([
    queue.active ? `${queue.active.item_id}:${queue.active.status}` : null,
    queue.queued.map((item) => `${item.item_id}:${item.status}`),
    queue.recent.map((item) => `${item.item_id}:${item.status}`),
  ]);
}

/** Node previews follow the render queue: when it moved, the full projection is needed. */
export function queueMoved(prev: Queue, next: Queue): boolean {
  return queueKey(prev) !== queueKey(next);
}

/**
 * One poll of the tree: asks only for what changed since the cached version.
 * An «unchanged» answer updates the volatile fields (takes, queue, Director,
 * finals, preparation) in place; a moved render queue refreshes the whole tree
 * because node previews depend on it.
 */
export async function fetchTree(api: ProductionApi, session: string, prev: TreeProjection | undefined): Promise<TreeProjection> {
  const next = await api.getTree(session, prev?.tree_version);
  if (!isUnchanged(next)) return next;
  if (!prev) return api.getTree(session);
  if (queueMoved(prev.queue, next.queue)) return api.getTree(session);
  return mergeVolatile(prev, next);
}

export function useTree(session: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return useQuery({
    queryKey: qk.tree(session ?? ''),
    enabled: Boolean(session),
    queryFn: () => fetchTree(api, session ?? '', qc.getQueryData<TreeProjection>(qk.tree(session ?? ''))),
    // Live updates: fast while the Director works or a job runs, slow otherwise.
    // TanStack pauses interval refetches while the tab is hidden.
    refetchInterval: (query) => pollInterval(query.state.data),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    retry: (count, error) => shouldRetry(count, error),
  });
}

export function useNodeDetail(session: string, nodeId: string | null, sections: NodeSection[]) {
  const api = useApi();
  return useQuery({
    queryKey: [...qk.node(session, nodeId ?? ''), sections.join(',')],
    enabled: Boolean(nodeId),
    queryFn: () => api.getNode(session, nodeId ?? '', sections),
    staleTime: 60_000,
  });
}

export function setTreeData(qc: QueryClient, session: string, tree: TreeProjection) {
  const key = qk.tree(session);
  const prev = qc.getQueryData<TreeProjection>(key);
  if (prev && prev.tree_version > tree.tree_version) return;
  qc.setQueryData(key, tree);
}

/** Applies the takes and preparation returned by prepareTakes to the cached tree. */
export function setPreparationData(qc: QueryClient, session: string, result: Pick<TreeProjection, 'takes' | 'preparation'>) {
  const key = qk.tree(session);
  const prev = qc.getQueryData<TreeProjection>(key);
  if (!prev) return;
  qc.setQueryData<TreeProjection>(key, { ...prev, takes: result.takes, preparation: result.preparation });
}
