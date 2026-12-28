'use client';

import { useCallback, useEffect, useState } from 'react';

// A ringing notification opens /?call=<id>&agent=<name>&reason=<text> (see
// public/sw.js). The reason is shown before you answer; answering sends the
// call id with the token request, so the call agent opens with that reason.
export interface IncomingCall {
  id: string;
  agent: string;
  reason: string;
  missed: boolean;
}

export function readIncomingCall(search: string): IncomingCall | null {
  const params = new URLSearchParams(search);
  const id = params.get('call') ?? '';
  if (!/^[a-f0-9]{12}$/.test(id)) return null;
  return {
    id,
    agent: (params.get('agent') ?? 'Your agent').slice(0, 64),
    reason: (params.get('reason') ?? '').slice(0, 300),
    missed: params.get('missed') === '1',
  };
}

export function useIncomingCall() {
  const [call, setCall] = useState<IncomingCall | null>(null);

  useEffect(() => {
    const read = () => setCall(readIncomingCall(window.location.search));
    read();
    // The service worker may send an already-open app to a new call.
    const onMessage = (event: MessageEvent) => {
      if (event.data?.type === 'pairline-call' && typeof event.data.url === 'string') {
        window.history.replaceState(null, '', event.data.url);
        read();
      }
    };
    navigator.serviceWorker?.addEventListener('message', onMessage);
    return () => navigator.serviceWorker?.removeEventListener('message', onMessage);
  }, []);

  const clear = useCallback(() => {
    window.history.replaceState(null, '', window.location.pathname);
    setCall(null);
  }, []);

  return { call, clear };
}
