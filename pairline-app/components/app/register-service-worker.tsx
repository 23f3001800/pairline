'use client';

import { useEffect } from 'react';

// Makes the app installable and lets it open offline (it still needs the
// network to call). Production builds only: in dev it would cache stale code.
export function RegisterServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== 'production' || !('serviceWorker' in navigator)) return;
    navigator.serviceWorker.register('/sw.js').catch(() => {
      // An app without offline support still works; nothing to tell the user.
    });
  }, []);
  return null;
}
