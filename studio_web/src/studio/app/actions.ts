// Tree actions shared by cards, detail sheet and keyboard. Every change is
// saved on the server immediately (no browser-only drafts) and offers «Annulla»,
// which asks the server to undo exactly that action (TreeProjection.undo).
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';
import { ApiError, type StatusChange } from '../api/client';
import { useApi } from '../api/context';
import { qk, setTreeData } from '../api/queries';
import type { DirectorRequest, NodeLight, NodeStatus, ProposalDraft, RequestKind, Stage, TreeProjection, UndoTarget } from '../api/v3';
import { useToast } from '../design/toast';
import { NO_SOUND_TITLE, STAGE_NOUNS, UNDO_CONFLICT } from '../domain/copy';

/** «Esporta senza suoni aggiunti»: an empty sound proposal by the author (plan §4.2). */
export const NO_SOUND_PROPOSAL: ProposalDraft = {
  title: NO_SOUND_TITLE,
  summary: 'Solo la voce originale.',
  rationale: "Scelta dell'autore: esporta con la sola voce originale, senza sottofondo né effetti.",
  tradeoffs: '',
  settings: { music: null, intensity: 'off' },
  commands: [],
};

/** The undo target created by the write that returned `tree` (null when nothing changed). */
export function ownUndo(tree: TreeProjection): UndoTarget | null {
  return tree.undo && tree.undo.event_seq === tree.tree_version ? tree.undo : null;
}

/** An author «Senza suoni aggiunti» proposal still usable in this group (avoids duplicates). */
export function existingNoSound(siblings: NodeLight[]): NodeLight | undefined {
  return siblings.find((n) => n.origin === 'author' && n.title === NO_SOUND_TITLE && n.status !== 'discarded');
}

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
  /** Silent = no toast. */
  silent?: boolean;
  label?: string;
}

const STATUS_TOAST: Record<NodeStatus, string> = {
  kept: 'Portata avanti',
  discarded: 'Scartata',
  proposed: 'Tolta da «portate avanti»',
};

/** Errors meaning «the action to undo is no longer the last one or no longer applies». */
function undoRefused(error: unknown): boolean {
  return error instanceof ApiError && (error.code === 'conflict' || error.code === 'stale_version' || error.code === 'not_found');
}

export function useTreeActions(session: string) {
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const key = qk.tree(session);

  // «Annulla»: undo exactly the given server actions, newest first. A chain
  // (e.g. keep + propose of «Senza suoni aggiunti») stops as soon as the next
  // target is not the expected one: nothing else is ever undone.
  const undoMutation = useMutation({
    mutationFn: async (vars: { seqs: number[]; label?: string }) => {
      let tree = await api.undo(session, vars.seqs[0]);
      for (const seq of vars.seqs.slice(1)) {
        if (tree.undo?.event_seq !== seq) break;
        try {
          tree = await api.undo(session, seq);
        } catch {
          break; // the first part is undone; the rest changed meanwhile
        }
      }
      return tree;
    },
    onSuccess: (tree, vars) => {
      setTreeData(qc, session, tree);
      toast.show({ message: vars.label ? `Annullato: ${vars.label}` : 'Annullato.', tone: 'neutral' });
    },
    onError: (error) => {
      toast.show({ message: undoRefused(error) ? UNDO_CONFLICT : `Annullamento non riuscito: ${errorMessage(error)}`, tone: 'danger' });
      void qc.invalidateQueries({ queryKey: key });
    },
  });

  const undo = useCallback(
    (seqs: number[], label?: string) => undoMutation.mutate({ seqs, label }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [undoMutation.mutate],
  );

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
      const target = ownUndo(tree);
      const first = vars.changes[0];
      const newRequest = findNewRequest(prevTree, tree);
      const base = `${STATUS_TOAST[first.status]}${vars.label ? `: ${vars.label}` : ''}`;
      const message = newRequest ? `${base} · chiesto al Director ${STAGE_NOUNS[newRequest.stage].withArticle}` : base;
      toast.show({
        message,
        tone: first.status === 'kept' ? 'keep' : 'neutral',
        action: target ? { label: 'Annulla', onAction: () => undo([target.event_seq], target.label) } : undefined,
      });
    },
  });

  // «Esporta senza suoni aggiunti»: the author proposes an empty sound node
  // under a kept look and keeps it; one toast «Annulla» undoes both writes.
  const noSoundMutation = useMutation({
    mutationFn: async (look: NodeLight) => {
      const current = qc.getQueryData<TreeProjection>(key);
      const siblings = (current?.nodes ?? []).filter((n) => n.parent_id === look.node_id && n.stage === 'sound');
      const reuse = existingNoSound(siblings);
      let proposeSeq: number | null = null;
      let nodeId: string;
      let version = 0;
      if (reuse && reuse.status === 'kept') return { tree: current as TreeProjection, seqs: [] as number[] };
      if (reuse) {
        nodeId = reuse.node_id;
        version = reuse.status_version;
      } else {
        const result = await api.propose(session, 'sound', look.node_id, [NO_SOUND_PROPOSAL]);
        nodeId = result.created[0];
        proposeSeq = result.tree_version;
      }
      const tree = await api.setStatus(session, [{ node_id: nodeId, status: 'kept', expected_status_version: version }]);
      const keep = ownUndo(tree);
      const seqs = keep ? [keep.event_seq, ...(proposeSeq !== null ? [proposeSeq] : [])] : [];
      return { tree, seqs };
    },
    onSuccess: ({ tree, seqs }) => {
      setTreeData(qc, session, tree);
      toast.show({
        message: `${NO_SOUND_TITLE}: il video è pronto in Esporta.`,
        tone: 'keep',
        action: seqs.length ? { label: 'Annulla', onAction: () => undo(seqs, NO_SOUND_TITLE) } : undefined,
      });
    },
    onError: (error) => {
      toast.show({ message: `Non salvato: ${errorMessage(error)}`, tone: 'danger' });
      void qc.invalidateQueries({ queryKey: key });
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
    statusPending: statusMutation.isPending || undoMutation.isPending || noSoundMutation.isPending,
    undo,
    exportWithoutSound: noSoundMutation.mutate,
    exportWithoutSoundPending: noSoundMutation.isPending,
    /** Look node the pending «Esporta senza suoni aggiunti» runs for. */
    exportWithoutSoundTarget: noSoundMutation.isPending ? noSoundMutation.variables?.node_id ?? null : null,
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
