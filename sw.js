// Files under data/ carry a hash of their content in the name, so a cached one is always right and is never
// asked for again. Everything else is network first, so the installed app always shows what main serves when
// it is online; the cached copy is only the offline fallback. Other origins (covers, fonts, the GitHub API) pass through.
const CACHE = 'bookshelf-v1';
const HASHED = /\/data\/.+\.[0-9a-f]{10}\.\w+$/;
const MANIFEST = /\/data\/manifest\.json$/;
// Published until the page got data/. Can go once no reader has a cache from 2026.
const OLD_DATA = /\/book-(?!reviews\.)[\w-]+\.jsonl?$/;

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

async function dropOld(cache, manifest) {
  const kept = new Set(Object.values(await manifest.json()).map(name => encodeURI('/data/' + name)));
  const isOld = path => HASHED.test(path) ? !kept.has(path.slice(path.lastIndexOf('/data/'))) : OLD_DATA.test(path);
  const old = (await cache.keys()).filter(req => isOld(new URL(req.url).pathname));
  await Promise.all(old.map(req => cache.delete(req)));
}

self.addEventListener('fetch', e => {
  const req = e.request, { origin, pathname } = new URL(req.url);
  if (req.method !== 'GET' || origin !== self.location.origin) return;
  e.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const kept = HASHED.test(pathname) && await cache.match(req);
    if (kept) return kept;
    try {
      const res = await fetch(req);
      if (res.ok) {
        const copy = res.clone(), names = MANIFEST.test(pathname) ? res.clone() : null;
        e.waitUntil(cache.put(req, copy).then(() => names && dropOld(cache, names)));
      }
      return res;
    } catch (err) {
      const hit = await cache.match(req);
      if (hit) return hit;
      throw err;
    }
  })());
});
