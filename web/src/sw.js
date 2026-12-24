/* Keeps the app itself, so that it opens without a connection. It never sees or stores /api. */
const NAME = "swift-app-__BUILD__";
const FILES = new Set(__FILES__);
const CORE = __CORE__;
const PATIENCE = 4000;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(NAME)
      .then((cache) => cache.addAll(["/", ...CORE]))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const now = await caches.open(NAME);
      for (const name of await caches.keys()) {
        if (name === NAME || !name.startsWith("swift-app-")) continue;
        // Fonts seldom change. They are taken over instead of fetched again.
        const old = await caches.open(name);
        for (const request of await old.keys()) {
          const path = new URL(request.url).pathname;
          const kept = FILES.has(path) && !(await now.match(path)) && (await old.match(request));
          if (kept) await now.put(path, kept);
        }
        await caches.delete(name);
      }
      await self.clients.claim();
    })(),
  );
});

async function page(request) {
  const cached = caches.open(NAME).then((cache) => cache.match("/"));
  const late = new Promise((resolve) => setTimeout(resolve, PATIENCE)).then(() => cached);
  const fresh = fetch(request).then((r) => (r.status < 500 ? r : cached.then((c) => c ?? r)));
  try {
    return (await Promise.race([fresh, late])) ?? (await fresh);
  } catch {
    return (await cached) ?? Response.error();
  }
}

async function asset(request, path) {
  const cache = await caches.open(NAME);
  const kept = await cache.match(path);
  if (kept) return kept;
  const reply = await fetch(request);
  if (reply.ok && FILES.has(path)) await cache.put(path, reply.clone());
  return reply;
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  if (request.mode === "navigate") event.respondWith(page(request));
  else if (FILES.has(url.pathname)) event.respondWith(asset(request, url.pathname));
});
