'use client';

import { useCallback, useEffect, useState } from 'react';

// "Let my agent ring this phone": notification permission, a Web Push
// subscription from the browser, sent to the call server with the call key.
export type RingingState =
  | 'checking'
  | 'unsupported' // no service worker or push (or a dev build)
  | 'install-first' // iPhone/iPad: push works only from the Home Screen app
  | 'off'
  | 'on'
  | 'blocked' // notifications denied in the browser settings
  | 'working';

function isIos(): boolean {
  return /iPad|iPhone|iPod/.test(navigator.userAgent);
}

function isInstalled(): boolean {
  return (
    window.matchMedia('(display-mode: standalone)').matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  );
}

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const base64 = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4))
    .replace(/-/g, '+')
    .replace(/_/g, '/');
  const raw = atob(base64);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

async function registration(): Promise<ServiceWorkerRegistration | null> {
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return null;
  return (await navigator.serviceWorker.getRegistration()) ?? null;
}

export function useRinging(apiBase: string, getKey: () => string | null) {
  const [state, setState] = useState<RingingState>('checking');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      if (isIos() && !isInstalled()) return setState('install-first');
      const reg = await registration();
      if (!reg) return setState('unsupported');
      if (Notification.permission === 'denied') return setState('blocked');
      setState((await reg.pushManager.getSubscription()) ? 'on' : 'off');
    })().catch(() => setState('unsupported'));
  }, []);

  const enable = useCallback(async () => {
    setError(null);
    setState('working');
    try {
      const key = getKey();
      if (!key) throw new Error('Enter your call key first.');
      if ((await Notification.requestPermission()) !== 'granted') {
        setState('blocked');
        return;
      }
      const reg = await registration();
      if (!reg) throw new Error('This browser cannot be rung.');
      const keyReply = await fetch(`${apiBase}/push/key`);
      if (!keyReply.ok) throw new Error("The call server isn't set up to ring phones.");
      const { public_key } = await keyReply.json();
      const subscription =
        (await reg.pushManager.getSubscription()) ??
        (await reg.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: keyBytes(public_key),
        }));
      const saved = await fetch(`${apiBase}/push/subscribe`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
        body: JSON.stringify(subscription.toJSON()),
      });
      if (saved.status === 401) throw new Error('That call key is wrong.');
      if (!saved.ok) throw new Error(`Call server error ${saved.status}`);
      setState('on');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not turn on ringing.');
      setState('off');
    }
  }, [apiBase, getKey]);

  return { state, error, enable };
}
