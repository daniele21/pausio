// Small per-tab memory for author choices that are not project data:
// «continua così» on the Girato step and «Revoca» of the AI Director (owner
// policy: the revocation lives only in memory/sessionStorage, never on the
// server). Falls back to memory when sessionStorage is unavailable.
import { useSyncExternalStore } from 'react';

const memory = new Map<string, string>();
const listeners = new Set<() => void>();

function read(key: string): string | null {
  try {
    const value = window.sessionStorage.getItem(key);
    if (value !== null) return value;
  } catch {
    // sessionStorage blocked: memory only
  }
  return memory.get(key) ?? null;
}

function write(key: string, value: string | null) {
  if (value === null) memory.delete(key);
  else memory.set(key, value);
  try {
    if (value === null) window.sessionStorage.removeItem(key);
    else window.sessionStorage.setItem(key, value);
  } catch {
    // memory only
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function useStored(key: string): string | null {
  return useSyncExternalStore(subscribe, () => read(key), () => null);
}

const acceptedKey = (session: string) => `pausio.v3.takes-accepted.${session}`;
const revokedKey = (session: string) => `pausio.v3.director-revoked.${session}`;

/** The author continues with the takes as they are (bound to this exact set of takes). */
export function acceptTakes(session: string, takesKey: string) {
  write(acceptedKey(session), takesKey);
}

export function useTakesAccepted(session: string, takesKey: string): boolean {
  const stored = useStored(acceptedKey(session));
  return takesKey !== '' && stored === takesKey;
}

export function setDirectorRevoked(session: string, revoked: boolean) {
  write(revokedKey(session), revoked ? '1' : null);
}

export function isDirectorRevoked(session: string): boolean {
  return read(revokedKey(session)) === '1';
}

export function useDirectorRevoked(session: string): boolean {
  return useStored(revokedKey(session)) === '1';
}

/** Test hook. */
export function resetSessionMemory() {
  memory.clear();
  try {
    for (const key of Object.keys(window.sessionStorage)) if (key.startsWith('pausio.v3.')) window.sessionStorage.removeItem(key);
  } catch {
    // ignore
  }
  for (const listener of listeners) listener();
}
