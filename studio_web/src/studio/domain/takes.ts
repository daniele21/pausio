// Readiness of the Girato step, derived from the server's takes and
// preparation. Nothing here is stored except the author's explicit «continue
// as is», kept per browser tab (sessionStorage) and bound to the exact takes.
import { PREPARE_KINDS, type PrepareKind, type Take, type TreeProjection } from '../api/v3';

/** Preparations a take still needs (audio kinds only when the take has audio). */
export function missingKinds(take: Take): PrepareKind[] {
  return PREPARE_KINDS.filter((kind) => (kind === 'proxy' || take.has_audio) && !take.prepared[kind]);
}

/** True when a preparation kind does not apply to this take (no audio track). */
export function notApplicable(take: Take, kind: PrepareKind): boolean {
  return kind !== 'proxy' && !take.has_audio;
}

export function isTakeReady(take: Take): boolean {
  return !take.error && missingKinds(take).length === 0;
}

export type TakesState = 'empty' | 'preparing' | 'todo' | 'done';

export interface TakesSummary {
  state: TakesState;
  ready: number;
  total: number;
  /** Takes needing a preparation (not running). */
  toPrepare: number;
  errors: number;
  /** Done because the author chose to continue with what is ready. */
  acceptedAsIs: boolean;
}

/**
 * «Il materiale è pronto?»: done (✓) only when every take is prepared or the
 * author explicitly accepted the takes as they are; in progress while
 * preparing; otherwise it is the author's turn.
 */
export function takesSummary(tree: Pick<TreeProjection, 'takes' | 'preparation'>, accepted: boolean): TakesSummary {
  const takes = tree.takes;
  const ready = takes.filter(isTakeReady).length;
  const errors = takes.filter((t) => t.error).length;
  const preparing = tree.preparation.running || takes.some((t) => t.preparing);
  const toPrepare = takes.filter((t) => !t.preparing && (t.error || missingKinds(t).length > 0)).length;
  let state: TakesState;
  if (takes.length === 0) state = 'empty';
  else if (preparing) state = 'preparing';
  else if (ready === takes.length || accepted) state = 'done';
  else state = 'todo';
  return { state, ready, total: takes.length, toPrepare, errors, acceptedAsIs: state === 'done' && ready < takes.length };
}

/** Stable identity of a set of takes (adding or removing one changes it). */
export function takesKey(takes: Pick<Take, 'asset_id'>[]): string {
  return takes
    .map((t) => t.asset_id)
    .sort()
    .join(',');
}
