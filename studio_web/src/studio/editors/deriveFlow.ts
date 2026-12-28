// The one write path of every L3 editor: a typed `derive` edit, validated with
// `dry_run` while the author edits and then created for real. Pausio never
// mutates the proposal; the result is a new sibling «Derivata da …».
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { ApiError } from '../api/client';
import { useApi } from '../api/context';
import { qk, setTreeData } from '../api/queries';
import type { DeriveEdit, FieldError, NodeLight, ProposeResult, TreeProjection } from '../api/v3';
import { errorMessage } from '../app/actions';
import { useToast } from '../design/toast';

export type CheckState =
  | { status: 'idle' }
  | { status: 'checking' }
  | { status: 'ok' }
  | { status: 'invalid'; errors: FieldError[] }
  | { status: 'unavailable'; message: string };

export const DRY_RUN_DELAY_MS = 250;

/** Errors of a rejected derive: the server's indexed list, or its single message. */
export function deriveErrors(error: unknown): FieldError[] | null {
  if (!(error instanceof ApiError)) return null;
  if (error.body.details && error.body.details.length > 0) return error.body.details;
  if (error.code === 'validation' || error.code === 'invalid_argument' || error.code === 'stage_order' || error.code === 'not_found') {
    return [{ index: null, field: 'edit', message: error.message }];
  }
  return null;
}

/** Debounced `derive(dry_run)` of the pending edit; stale answers are dropped. */
export function useDeriveCheck(session: string, nodeId: string, edit: DeriveEdit | null, title: string | undefined): CheckState {
  const api = useApi();
  const [state, setState] = useState<CheckState>({ status: 'idle' });
  const ticket = useRef(0);
  const key = edit ? JSON.stringify([edit, title ?? null]) : '';

  useEffect(() => {
    ticket.current += 1;
    const mine = ticket.current;
    if (!edit) {
      setState({ status: 'idle' });
      return;
    }
    setState({ status: 'checking' });
    const timer = window.setTimeout(() => {
      api.derive(session, [nodeId], edit, title, true).then(
        (result) => {
          if (ticket.current !== mine) return;
          setState(result.errors.length ? { status: 'invalid', errors: result.errors } : { status: 'ok' });
        },
        (error: unknown) => {
          if (ticket.current !== mine) return;
          const errors = deriveErrors(error);
          setState(errors ? { status: 'invalid', errors } : { status: 'unavailable', message: errorMessage(error) });
        },
      );
    }, DRY_RUN_DELAY_MS);
    return () => window.clearTimeout(timer);
    // `key` captures edit + title by value.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, session, nodeId, key]);

  return state;
}

export interface CreatedDerived {
  result: ProposeResult;
  newNodeId: string;
}

/**
 * Creates the derived proposal, refreshes the tree so the board can select it,
 * and offers «Annulla» (server undo of the derivation, bound to its event).
 */
export function useCreateDerived(session: string, node: NodeLight, onCreated: (created: CreatedDerived) => void) {
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: async (vars: { edit: DeriveEdit; title?: string }) => {
      const result = await api.derive(session, [node.node_id], vars.edit, vars.title);
      let tree: TreeProjection | null = null;
      try {
        tree = await api.getTree(session);
      } catch {
        // The regular polling picks the new proposal up.
      }
      return { result, tree };
    },
    onSuccess: ({ result, tree }) => {
      if (tree && !tree.unchanged) setTreeData(qc, session, tree);
      else void qc.invalidateQueries({ queryKey: qk.tree(session) });
      const newNodeId = result.created[0];
      if (!newNodeId) return;
      const title = tree?.nodes.find((n) => n.node_id === newNodeId)?.title;
      onCreated({ result, newNodeId });
      toast.show({
        message: `Nuova proposta creata${title ? `: «${title}»` : ''}. L'originale resta com'era.`,
        tone: 'keep',
        durationMs: 9000,
        action: {
          label: 'Annulla',
          onAction: () => {
            api.undo(session, result.tree_version).then(
              (next) => {
                setTreeData(qc, session, next);
                toast.show({ message: 'Annullata: la proposta derivata è tra le scartate.' });
              },
              (error: unknown) => toast.show({ message: `Non annullata: ${errorMessage(error)}`, tone: 'danger' }),
            );
          },
        },
      });
    },
  });
}
