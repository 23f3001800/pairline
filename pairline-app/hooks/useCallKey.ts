'use client';

import { useCallback, useMemo, useSyncExternalStore } from 'react';

// Your call key lives only on this device (localStorage). The call server
// keeps just its SHA-256.
const STORAGE_KEY = 'pairline.callKey';
const listeners = new Set<() => void>();

function read(): string | null {
  return typeof window === 'undefined' ? null : window.localStorage.getItem(STORAGE_KEY);
}

function write(value: string | null) {
  if (value) window.localStorage.setItem(STORAGE_KEY, value);
  else window.localStorage.removeItem(STORAGE_KEY);
  listeners.forEach((notify) => notify());
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

export interface CallKey {
  value: string | null;
  get: () => string | null;
  save: (key: string) => void;
  forget: () => void;
}

export function useCallKey(): CallKey {
  const value = useSyncExternalStore(subscribe, read, () => null);
  const save = useCallback((key: string) => write(key.trim()), []);
  const forget = useCallback(() => write(null), []);
  return useMemo(() => ({ value, get: read, save, forget }), [value, save, forget]);
}
