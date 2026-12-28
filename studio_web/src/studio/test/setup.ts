// Shared jsdom setup for Studio v3 tests.
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

if (typeof globalThis.CSS === 'undefined' || typeof globalThis.CSS.escape !== 'function') {
  const escape = (value: string) => value.replace(/[^a-zA-Z0-9_-]/g, (ch) => `\\${ch}`);
  (globalThis as unknown as { CSS: { escape: (v: string) => string } }).CSS = { ...(globalThis.CSS ?? {}), escape };
}

afterEach(() => {
  cleanup();
  document.body.className = '';
  window.history.replaceState(null, '', '/');
});
