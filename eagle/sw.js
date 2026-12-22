// Online-only console. Do not intercept navigation, login or media requests.
// Native browser failures stay visible; no private content or credentials are cached.
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
