// Project-scoped AI Director grant from Studio (POST /api/library/grant-session
// with every take; revoke with /api/library/revoke-session).
//
// Owner policy (AGENTS.md, plan §5.2): on loopback Studio the project grant is
// enabled automatically once per project and set of takes, unless the author
// revoked it in this tab (remembered only in sessionStorage). The grant must
// cover every take, so it is renewed when takes are added.
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useApi } from '../api/context';
import { qk } from '../api/queries';
import type { TreeProjection } from '../api/v3';
import { useToast } from '../design/toast';
import { takesKey } from '../domain/takes';
import { errorMessage } from './actions';
import { setDirectorRevoked, useDirectorRevoked } from './sessionMemory';

/** The grant endpoint accepts 1–32 takes (one library batch). */
export const MAX_GRANT_TAKES = 32;

// Automatic attempts already made in this page (session + takes): never loops,
// and two tabs on two projects do not keep stealing the single grant.
const attempted = new Set<string>();

export function isLoopbackHost(hostname: string = typeof window !== 'undefined' ? window.location.hostname : ''): boolean {
  return hostname === '127.0.0.1' || hostname === 'localhost' || hostname === '::1' || hostname === '[::1]';
}

/** Test hook. */
export function resetGrantAttempts() {
  attempted.clear();
}

export function useDirectorGrant(tree: TreeProjection) {
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const access = api.directorAccess;
  const session = tree.session;
  const revoked = useDirectorRevoked(session);
  const takeIds = tree.takes.map((t) => t.asset_id);
  const canGrant = Boolean(access) && takeIds.length >= 1 && takeIds.length <= MAX_GRANT_TAKES;
  const covered = tree.director.active && tree.director.covers_all_takes;

  const grant = useMutation({
    mutationFn: async (_vars: { silent?: boolean }) => {
      if (!access) throw new Error('Accesso del Director non disponibile in questa versione.');
      const current = qc.getQueryData<TreeProjection>(qk.tree(session)) ?? tree;
      await access.grantDirector(session, current.takes.map((t) => t.asset_id));
    },
    onSuccess: (_data, vars) => {
      setDirectorRevoked(session, false);
      if (!vars.silent) toast.show({ message: 'AI Director attivo su tutto il progetto.', tone: 'keep' });
    },
    onError: (error, vars) => {
      if (!vars.silent) toast.show({ message: `Attivazione non riuscita: ${errorMessage(error)}`, tone: 'danger' });
    },
    onSettled: () => qc.invalidateQueries({ queryKey: qk.tree(session) }),
  });

  const revoke = useMutation({
    mutationFn: async () => {
      if (!access) throw new Error('Accesso del Director non disponibile in questa versione.');
      await access.revokeDirector(session);
    },
    onSuccess: () => {
      setDirectorRevoked(session, true);
      toast.show({ message: 'Accesso del Director revocato. Non lo riattivo da solo in questa scheda.' });
    },
    onError: (error) => toast.show({ message: `Revoca non riuscita: ${errorMessage(error)}`, tone: 'danger' }),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.tree(session) }),
  });

  return {
    available: Boolean(access),
    canGrant,
    covered,
    revoked,
    tooManyTakes: takeIds.length > MAX_GRANT_TAKES,
    grant: () => grant.mutate({}),
    granting: grant.isPending,
    revoke: () => revoke.mutate(),
    revoking: revoke.isPending,
    /** Auto policy entry point (silent). */
    autoGrant: () => grant.mutate({ silent: true }),
  };
}

/** Loopback auto-grant: once per project and set of takes, unless revoked in this tab. */
export function useDirectorAutoGrant(tree: TreeProjection) {
  const api = useApi();
  const director = useDirectorGrant(tree);
  const key = `${tree.session}|${takesKey(tree.takes)}`;
  const wanted =
    api.mode === 'http' && isLoopbackHost() && director.canGrant && !director.revoked && !director.covered && !director.granting;
  const { autoGrant } = director;
  useEffect(() => {
    if (!wanted || attempted.has(key)) return;
    attempted.add(key);
    autoGrant();
  }, [wanted, key, autoGrant]);
}
