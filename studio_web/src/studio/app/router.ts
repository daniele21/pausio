// URL state: ?demo=1&project=<session>&step=<step>&node=<node_id>.
// pushState for real navigation (back/forward work), replaceState otherwise.
import { useCallback, useMemo, useSyncExternalStore } from 'react';
import { STEPS, type Step } from '../api/v3';

export interface Route {
  demo: boolean;
  project: string | null;
  step: Step | null;
  node: string | null;
}

const EVENT = 'pausio:navigate';

export function parseRoute(search: string): Route {
  const params = new URLSearchParams(search);
  const step = params.get('step');
  return {
    demo: params.get('demo') === '1',
    project: params.get('project') || null,
    step: step && (STEPS as readonly string[]).includes(step) ? (step as Step) : null,
    node: params.get('node') || null,
  };
}

export function routeToSearch(route: Route): string {
  const params = new URLSearchParams();
  if (route.demo) params.set('demo', '1');
  if (route.project) params.set('project', route.project);
  if (route.project && route.step) params.set('step', route.step);
  if (route.project && route.node) params.set('node', route.node);
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

function subscribe(onChange: () => void) {
  window.addEventListener('popstate', onChange);
  window.addEventListener(EVENT, onChange);
  return () => {
    window.removeEventListener('popstate', onChange);
    window.removeEventListener(EVENT, onChange);
  };
}

function snapshot() {
  return window.location.search;
}

export interface NavigateOptions {
  replace?: boolean;
  /** Marks the entry so closing the detail sheet can go back instead of piling entries. */
  sheet?: boolean;
}

export function navigateTo(partial: Partial<Route>, options: NavigateOptions = {}) {
  const current = parseRoute(window.location.search);
  const next: Route = { ...current, ...partial };
  const search = routeToSearch(next);
  const url = `${window.location.pathname}${search}${window.location.hash}`;
  if (search === window.location.search) return;
  const state = options.sheet ? { sheet: true } : null;
  if (options.replace) window.history.replaceState(state, '', url);
  else window.history.pushState(state, '', url);
  window.dispatchEvent(new Event(EVENT));
}

export function useRoute(): [Route, (partial: Partial<Route>, options?: NavigateOptions) => void] {
  const search = useSyncExternalStore(subscribe, snapshot, () => '');
  const route = useMemo(() => parseRoute(search), [search]);
  const navigate = useCallback((partial: Partial<Route>, options?: NavigateOptions) => navigateTo(partial, options), []);
  return [route, navigate];
}

/** Closes the detail sheet: back if we opened it with a history entry, else replace. */
export function closeNode() {
  const state = window.history.state as { sheet?: boolean } | null;
  if (state?.sheet) window.history.back();
  else navigateTo({ node: null }, { replace: true });
}
