// Test helper: renders the whole Studio on the demo adapter (no timers, no
// latency) at a given URL, with spies available on every adapter method.
import { QueryClient } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { StudioApp } from '../App';
import { createDemoApi } from '../api/demo';
import type { StudioApi } from '../api/extras';

export function testDemoApi() {
  return createDemoApi({ directorDelayMs: Infinity, renderStepMs: Infinity, latencyMs: 0, now: () => Date.now() });
}

export function renderStudio(url: string, api: StudioApi = testDemoApi()) {
  window.history.replaceState(null, '', url);
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false }, mutations: { retry: false } },
  });
  const user = userEvent.setup();
  const view = render(<StudioApp api={api} queryClient={queryClient} />);
  return { api, user, queryClient, ...view };
}

export function mockClipboard() {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  return writeText;
}
