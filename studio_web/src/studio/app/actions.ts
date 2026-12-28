// Tree actions shared by cards, detail sheet and keyboard. Every change is
// saved on the server immediately (no browser-only drafts) and offers «Annulla».
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';
import { ApiError, type StatusChange } from '../api/client';
import { useApi } from '../api/context';
import { qk, setTreeData } from '../api/queries';
import type { DirectorRequest, NodeLight, NodeStatus, RequestKind, Stage, TreeProjection } from '../api/v3';
import { useToast } from '../design/toast';
import { STAGE_NOUNS } from '../domain/copy';

export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through to the legacy path
  }
  try {
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    const ok = typeof document.execCommand === 'function' && document.execCommand('copy');
    area.remove();
    return Boolean(ok);
  } catch {
    return false;
  }
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'rate_limited') return 'Troppe richieste, riprova tra un minuto.';
    if (error.code === 'not_implemented') return `${error.message} (funzione non ancora attiva in Studio)`;
    return error.message;
  }
  if (error instanceof Error) return error.message;
  return 'Qualcosa non ha funzionato.';
}

interface StatusVars {
  changes: StatusChange[];
  /** Silent = no toast (used by «Annulla» itself). */
  silent?: boolean;
  label?: string;
}

const STATUS_TOAST: Record<NodeStatus, string> = {
  kept: 'Portata avanti',
  discarded: 'Scartata',
  proposed: 'Tolta da «portate avanti»',
};

export function useTreeActions(session: string) {
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const key = qk.tree(session);

  const statusMutation = useMutation({
    mutationFn: (vars: StatusVars) => api.setStatus(session, vars.changes),
    onMutate: async (vars) => {
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData<TreeProjection>(key);
      if (prev) {
        const byId = new Map(vars.changes.map((c) => [c.node_id, c.status]));
        qc.setQueryData<TreeProjection>(key, {
          ...prev,
          nodes: prev.nodes.map((n) => (byId.has(n.node_id) ? { ...n, status: byId.get(n.node_id) as NodeStatus } : n)),
        });
      }
      return { prev };
    },
    onError: (error, _vars, context) => {
      if (context?.prev) qc.setQueryData(key, context.prev);
      if (error instanceof ApiError && error.code === 'stale_version') {
        toast.show({ message: 'La proposta è cambiata nel frattempo: ho aggiornato la vista. Riprova.', tone: 'danger' });
      } else {
        toast.show({ message: `Non salvato: ${errorMessage(error)}`, tone: 'danger' });
      }
      void qc.invalidateQueries({ queryKey: key });
    },
    onSuccess: (tree, vars, context) => {
      setTreeData(qc, session, tree);
      if (vars.silent) return;
      const prevTree = context?.prev;
      const undoChanges: StatusChange[] = [];
      for (const change of vars.changes) {
        const before = prevTree?.nodes.find((n) => n.node_id === change.node_id);
        const after = tree.nodes.find((n) => n.node_id === change.node_id);
        if (before && after && before.status !== after.status) {
          undoChanges.push({ node_id: after.node_id, status: before.status, expected_status_version: after.status_version });
        }
      }
      const first = vars.changes[0];
      const newRequest = findNewRequest(prevTree, tree);
      const base = `${STATUS_TOAST[first.status]}${vars.label ? `: ${vars.label}` : ''}`;
      const message = newRequest ? `${base} · chiesto al Director ${STAGE_NOUNS[newRequest.stage].withArticle}` : base;
      toast.show({
        message,
        tone: first.status === 'kept' ? 'keep' : 'neutral',
        action: undoChanges.length
          ? {
              label: 'Annulla',
              onAction: () => statusMutation.mutate({ changes: undoChanges, silent: true }),
            }
          : undefined,
      });
    },
  });

  const setStatus = useCallback(
    (node: NodeLight, status: NodeStatus) => {
      const current = qc.getQueryData<TreeProjection>(key)?.nodes.find((n) => n.node_id === node.node_id) ?? node;
      if (current.status === status) return;
      statusMutation.mutate({
        changes: [{ node_id: current.node_id, status, expected_status_version: current.status_version }],
        label: current.title,
      });
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [qc, session, statusMutation.mutate],
  );

  const toggleKeep = useCallback(
    (node: NodeLight) => {
      const current = qc.getQueryData<TreeProjection>(key)?.nodes.find((n) => n.node_id === node.node_id) ?? node;
      setStatus(current, current.status === 'kept' ? 'proposed' : 'kept');
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [qc, session, setStatus],
  );

  const render = useMutation({
    mutationFn: (vars: { nodeIds: string[]; kind: 'excerpt' | 'preview' }) => api.render(session, vars.nodeIds, vars.kind),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
    onError: (error) => toast.show({ message: `Anteprima non avviata: ${errorMessage(error)}`, tone: 'danger' }),
  });

  const cancelRender = useMutation({
    mutationFn: (itemId: string) => api.cancelRender(session, itemId),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
    onError: (error) => toast.show({ message: errorMessage(error), tone: 'danger' }),
  });

  return {
    setStatus,
    toggleKeep,
    statusPending: statusMutation.isPending,
    render,
    cancelRender,
  };
}

function findNewRequest(prev: TreeProjection | undefined, next: TreeProjection): DirectorRequest | null {
  if (!prev) return null;
  const known = new Set(prev.requests.map((r) => r.request_id));
  return next.requests.find((r) => !known.has(r.request_id) && r.status === 'open') ?? null;
}

export interface CreateRequestVars {
  stage: Stage;
  targetId: string | null;
  kind: RequestKind;
  note: string;
}

export function useCreateRequest(session: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (vars: CreateRequestVars) => {
      const request = await api.createRequest(session, vars.stage, vars.targetId, vars.kind, vars.note);
      const copied = await copyText(request.chat_message);
      return { request, copied };
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.tree(session) }),
  });
}
