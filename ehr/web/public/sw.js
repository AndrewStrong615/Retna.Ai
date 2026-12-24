// App-shell cache only (the speech files have a cache of their own, which an update must not throw away: 95 MB). Patient data (/api/*) is never cached on the device.
const CACHE = "aetheris-shell-v4";
self.addEventListener("install", (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(["./", "./manifest.webmanifest", "./icon.svg"]))));
self.addEventListener("activate", (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k.startsWith("aetheris-shell-") && k !== CACHE).map((k) => caches.delete(k))))));
// The page is cut off from other sites: only then may the speech engine use more than one processor core. The app's server says so itself (next.config.mjs); GitHub Pages, where the demo is, cannot.
const alone = (r) => { if (r.status !== 200 || r.type !== "basic" || r.headers.has("Cross-Origin-Embedder-Policy")) return r; const h = new Headers(r.headers); h.set("Cross-Origin-Opener-Policy", "same-origin"); h.set("Cross-Origin-Embedder-Policy", "require-corp"); return new Response(r.body, { status: 200, statusText: r.statusText, headers: h }); };
// A page itself is always asked for again: GitHub Pages lets the browser keep it for ten minutes, and an old list then led to a visit the new version does not know.
// Its parts have a new name in every version. (A navigation cannot be sent again with other settings, hence the plain address; "manual": the browser follows redirects itself.)
const ask = (r) => (r.mode === "navigate" ? fetch(r.url, { cache: "no-cache", credentials: "same-origin", redirect: "manual" }) : fetch(r));
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.includes("/api/")) return;
  e.respondWith(ask(e.request).then(alone).catch(() => caches.match(e.request)));
});
