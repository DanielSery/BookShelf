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

// A new manifest waits under this name until the list it names is cached. Until then the previous manifest and
// its files stay, so a load that breaks off after a publish leaves a working offline copy.
const NEXT = 'data/manifest.json?next';
const LIST = 'list.json';

const pathOf = name => encodeURI('/data/' + name);
const dataPart = path => path.slice(path.lastIndexOf('/data/'));

async function takeNext(cache) {
  const next = await cache.match(NEXT);
  if (!next) return;
  const names = await next.clone().json();
  if (!await cache.match('data/' + names[LIST])) return;
  await cache.put('data/manifest.json', next);
  await cache.delete(NEXT);
  const kept = new Set(Object.values(names).map(pathOf));
  const isOld = path => HASHED.test(path) ? !kept.has(dataPart(path)) : OLD_DATA.test(path);
  const old = (await cache.keys()).filter(req => isOld(new URL(req.url).pathname));
  await Promise.all(old.map(req => cache.delete(req)));
}

// The previous version of a file that the new manifest names but the network did not deliver.
async function previous(cache, pathname) {
  const [next, last] = await Promise.all([cache.match(NEXT), cache.match('data/manifest.json')]);
  if (!next || !last) return undefined;
  const [names, before] = await Promise.all([next.json(), last.json()]);
  const name = Object.keys(names).find(n => pathOf(names[n]) === dataPart(pathname));
  return name && before[name] ? cache.match('data/' + before[name]) : undefined;
}

self.addEventListener('fetch', e => {
  const req = e.request, { origin, pathname } = new URL(req.url);
  if (req.method !== 'GET' || origin !== self.location.origin) return;
  const hashed = HASHED.test(pathname), manifest = MANIFEST.test(pathname);
  e.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const kept = hashed && await cache.match(req);
    if (kept) return kept;
    try {
      const res = await fetch(req);
      // A connection can break after the headers, so a data file counts only once all of it is here.
      if (hashed) await res.clone().arrayBuffer();
      if (res.ok) {
        const stored = cache.put(manifest ? NEXT : req, res.clone());
        e.waitUntil(hashed || manifest ? stored.then(() => takeNext(cache)) : stored);
      }
      return res;
    } catch (err) {
      const hit = await cache.match(req) || hashed && await previous(cache, pathname);
      if (hit) return hit;
      throw err;
    }
  })());
});
