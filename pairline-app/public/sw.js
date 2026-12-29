// Pairline service worker: keeps the app shell so it opens like an app.
// Calls themselves (token server, LiveKit) always go to the network and are
// never cached; only this site's own pages and build files are.
const CACHE = 'pairline-v3';
const SHELL = ['/', '/call', '/manifest.webmanifest', '/icons/icon-192.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== self.location.origin) return;

  if (url.pathname.startsWith('/_next/static/')) {
    // Build files have content hashes in their names: cache first.
    event.respondWith(
      caches.match(event.request).then(
        (hit) =>
          hit ||
          fetch(event.request).then((response) => {
            if (response.ok) {
              const copy = response.clone();
              caches.open(CACHE).then((cache) => cache.put(event.request, copy));
            }
            return response;
          })
      )
    );
    return;
  }
  if (event.request.mode === 'navigate') {
    // Pages: network first, so a new version shows up; the cache when offline.
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE).then((cache) => cache.put(url.pathname, copy));
          }
          return response;
        })
        .catch(() => caches.match(url.pathname).then((hit) => hit || caches.match('/call')))
    );
  }
});

// Your agent calls you: the call server sends a Web Push (pairline/push.py)
// with {call_id, kind: "ring" | "missed", ring, agent, reason, urgency}.
// A ring shows a notification that keeps ringing until you act on it; a
// missed call replaces it (same tag). Tapping opens the call, reason loaded.
function callUrl(message) {
  const params = new URLSearchParams({
    call: message.call_id,
    agent: message.agent,
    reason: message.reason,
  });
  if (message.kind === 'missed') params.set('missed', '1');
  return `/call?${params}`;
}

self.addEventListener('push', (event) => {
  let message;
  try {
    message = event.data.json();
  } catch {
    return;
  }
  if (!/^[a-f0-9]{12}$/.test(message.call_id || '')) return;
  const missed = message.kind === 'missed';
  const title = missed ? `Missed call from ${message.agent}` : `${message.agent} is calling`;
  event.waitUntil(
    self.registration.showNotification(title, {
      body: message.reason,
      tag: `pairline-call-${message.call_id}`,
      renotify: !missed, // ring again (sound, vibration) on the second ring
      requireInteraction: !missed,
      silent: missed,
      vibrate: missed ? undefined : [600, 300, 600, 300, 600, 300, 600],
      icon: '/icons/icon-192.png',
      badge: '/icons/icon-192.png',
      actions: [{ action: 'answer', title: missed ? 'Call back' : 'Answer' }],
      data: { url: callUrl(message) },
    })
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = event.notification.data?.url || '/call';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windows) => {
      // An open call screen takes the call in place; otherwise open it.
      const open = windows.find((w) => {
        const at = new URL(w.url);
        return at.origin === self.location.origin && at.pathname === '/call';
      });
      if (open) {
        open.postMessage({ type: 'pairline-call', url });
        return open.focus();
      }
      return self.clients.openWindow(url);
    })
  );
});
