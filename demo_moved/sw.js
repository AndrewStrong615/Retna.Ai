// Replaces the old demo's service worker: throws away what the old address had stored (95 MB of speech files) and removes itself.
// The new address is on the same origin and shares the caches, so only entries of the old address go.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const name of await caches.keys()) {
    const c = await caches.open(name);
    for (const r of await c.keys()) if (new URL(r.url).pathname.startsWith("/Retna.Ai/")) await c.delete(r);
  }
  await self.registration.unregister();
})()));
