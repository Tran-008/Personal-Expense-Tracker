/* Makes the installed app open instantly. Pages you have seen are shown straight away from this phone
   and refreshed quietly in the background; any change you make (add, edit, delete, sign out) clears them. */
const V = "__V__";
const PAGES = "pages-" + V, FILES = "files-" + V;
const TABS = ["/", "/expenses", "/insights", "/budget", "/more"];
const OK = /^\/(expenses|insights|budget|more|plan|add|settings|ledger|income|recurring|categories)?$/;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== PAGES && k !== FILES) await caches.delete(k);
  await self.clients.claim();
})()));

function cacheable(url) {
  return url.origin === self.location.origin && OK.test(url.pathname) && !url.searchParams.has("msg") && !url.searchParams.has("imported");
}
async function trim(cache) {
  const keys = await cache.keys();
  for (let i = 0; i < keys.length - 40; i++) await cache.delete(keys[i]);
}
async function refresh(req, cache) {
  try {
    const res = await fetch(req.url, { credentials: "same-origin", redirect: "manual", headers: { "X-SW": "1" } });
    if (res.ok && res.status === 200) { await cache.put(req.url, res.clone()); await trim(cache); }
    else await cache.delete(req.url);          // signed out, moved, or an error: never keep a stale copy
  } catch (err) { /* offline: keep what we have */ }
}

self.addEventListener("fetch", (e) => {
  const req = e.request, url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.method !== "GET") {                  // something is changing: forget saved pages, go to the network
    e.waitUntil(caches.delete(PAGES));
    return;
  }
  if (/^\/(s\/|icon-)/.test(url.pathname)) {   // hashed files never change: no network at all after the first time
    e.respondWith(caches.open(FILES).then(async (c) => {
      const hit = await c.match(req);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) c.put(req, res.clone());
      return res;
    }));
    return;
  }
  if (req.mode === "navigate" && cacheable(url)) {
    e.respondWith(caches.open(PAGES).then(async (c) => {
      const hit = await c.match(req.url);
      if (hit) { e.waitUntil(refresh(req, c)); return hit; }
      const res = await fetch(req);
      if (res.ok && !res.redirected && res.status === 200) { c.put(req.url, res.clone()); }
      return res;
    }));
  }
});

self.addEventListener("message", (e) => {
  if (e.data !== "warm") return;               // load the main tabs in the background so the first tap is instant too
  e.waitUntil(caches.open(PAGES).then(async (c) => {
    for (const p of TABS) if (!(await c.match(p))) await refresh({ url: new URL(p, self.location.origin).href }, c);
  }));
});
