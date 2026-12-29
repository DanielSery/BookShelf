// Files under data/ carry a hash of their content in the name, so a cached one is always right and is never
// asked for again. data/manifest.json and book-reviews.json are network first, with the cached copy for offline.
// The page files are kept as one set per version, see takePage. Other origins (covers, the GitHub API) pass through.
const CACHE = 'bookshelf-v1';
const REVIEWS = /\/book-reviews\.json$/;
const HASHED = /\/data\/.+\.[0-9a-f]{10}\.\w+$/;
const MANIFEST = /\/data\/manifest\.json$/;
// Published until the page got data/. Can go once no reader has a cache from 2026.
const OLD_DATA = /\/book-(?!reviews\.)[\w-]+\.jsonl?$/;

self.addEventListener('install', e => e.waitUntil(takePage().then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(dropLoosePages().then(() => self.clients.claim()).then(adoptTabs)));

// A set is a cache of its own with every page file under `path?v=hash`, and index.html, whose list of the files
// makes the version. The entry CURRENT in CACHE names the set in use and changes only once a new set is whole.
const SET = 'page-';
const CURRENT = 'page-set';
const INDEX = 'index.html';
const HOME = new URL('./', self.location).pathname;
const FILE_LIST = /<script type="application\/json" id="page-files">(.*?)<\/script>/s;
// How long an opening page waits for a new set before it opens from the last one.
const PATIENCE_MS = 3000;
// Ends a request that hangs, and leaves a slow one time to finish.
const REQUEST_LIMIT_MS = 60000;
const ask = (path, cache) => fetch(path, { cache, signal: AbortSignal.timeout(REQUEST_LIMIT_MS) });
// Held shared while a set is filled and exclusive while old ones are deleted, as a worker that is being installed
// fills one beside the active worker.
const LOCK = 'page-sets';

async function hashOf(res) {
  const digest = await crypto.subtle.digest('SHA-256', await res.clone().arrayBuffer());
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 10);
}

const pageSets = async () => (await caches.keys()).filter(name => name.startsWith(SET));

async function currentSet() {
  const name = await (await (await caches.open(CACHE)).match(CURRENT))?.text();
  return name && await caches.has(name) ? name : undefined;
}

async function inAnySet(req) {
  for (const name of await pageSets()) {
    const hit = await (await caches.open(name)).match(req);
    if (hit) return hit;
  }
}

// The published index.html, and with it the set it names. Rejects when a file is missing or is not the one the
// list means; what has arrived stays, so the next try goes on from there.
// Async, so that in a browser without navigator.locks it rejects, which stops the install, and does not throw.
const takePage = async () => navigator.locks.request(LOCK, { mode: 'shared' }, fillSet);

// A try that hung can end after a later one, and must not bring its older version back.
let started = 0, finished = 0;

async function fillSet() {
  const turn = ++started;
  // Chrome lets a request wait for a hanging one to the same address, unless it stays out of the browser's cache.
  const caching = turn > finished + 1 ? 'no-store' : 'no-cache';
  const index = await ask('./', caching);
  if (!index.ok) throw new Error(`index.html: ${index.status}`);
  const name = SET + await hashOf(index);
  if (name === await currentSet()) {
    finished = Math.max(finished, turn);
    return;
  }
  const files = JSON.parse(FILE_LIST.exec(await index.clone().text())[1]);
  const set = await caches.open(name);
  await Promise.all(Object.entries(files).map(async ([path, hash]) => {
    const key = `${path}?v=${hash}`;
    if (await set.match(key)) return;
    let res = await inAnySet(key);
    if (!res) {
      res = await ask(key, caching);
      if (!res.ok || await hashOf(res) !== hash) throw new Error(`${path} is not of this version`);
    }
    await set.put(key, res);
  }));
  await set.put(INDEX, index);
  const cache = await caches.open(CACHE);
  if (turn < finished) return;
  finished = turn;
  await cache.put(CURRENT, new Response(name));
}

// Tabs that open together share one try. A later one starts its own, as the first may hang on a lost connection.
let taking = null;
function takePageOnce() {
  if (!taking) {
    const mine = taking = takePage();
    const forget = () => { if (taking === mine) taking = null; };
    mine.then(forget, forget);
    setTimeout(forget, PATIENCE_MS);
  }
  return taking;
}

// Each set also holds an entry per tab opened from it, so that a tab gets its later files from the same set
// however often the page is published meanwhile.
const tabEntry = id => 'tab?id=' + id;
// A full disk must not stop the page from opening.
const keepTab = (set, id) => set.put(tabEntry(id), new Response()).catch(() => {});

async function setOfTab(id) {
  for (const name of await pageSets()) {
    if (await (await caches.open(name)).match(tabEntry(id))) return name;
  }
}

// A tab that was loaded from the network, as on a first visit, most likely has the version that was then stored.
async function adoptTabs() {
  const name = await currentSet();
  if (!name) return;
  const set = await caches.open(name);
  for (const { id } of await self.clients.matchAll()) {
    if (!await setOfTab(id)) await keepTab(set, id);
  }
}

async function dropOldSets(opening) {
  // Resolves when the new page has replaced the one that was in its tab.
  await self.clients.get(opening);
  await adoptTabs();
  // While a set is being filled nothing is deleted; the next page that opens does it.
  await navigator.locks.request(LOCK, { ifAvailable: true }, lock => lock && deleteUnused(opening));
}

async function deleteUnused(opening) {
  const current = await currentSet();
  for (const name of await pageSets()) {
    const set = await caches.open(name);
    let used = name === current;
    for (const req of await set.keys()) {
      const { pathname, searchParams } = new URL(req.url);
      if (pathname !== HOME + 'tab') continue;
      const id = searchParams.get('id');
      if (id === opening || await self.clients.get(id)) used = true;
      else await set.delete(req);
    }
    if (!used) await caches.delete(name);
  }
}

// Until the sets came, page files were in CACHE one by one.
async function dropLoosePages() {
  const cache = await caches.open(CACHE);
  const loose = (await cache.keys()).filter(req => !/\/(data\/|book-|page-set$)/.test(new URL(req.url).pathname));
  await Promise.all(loose.map(req => cache.delete(req)));
}

async function openPage(e, pathname) {
  const taken = takePageOnce();
  e.waitUntil(taken.then(() => dropOldSets(e.resultingClientId), () => {}));
  if (await currentSet()) await Promise.race([taken.catch(() => {}), new Promise(done => setTimeout(done, PATIENCE_MS))]);
  const name = await currentSet(), set = name && await caches.open(name);
  const page = set && await set.match(pathname === HOME ? INDEX : pathname, { ignoreSearch: true });
  if (!page) return fetch(e.request, { cache: 'no-cache' });
  if (e.resultingClientId) await keepTab(set, e.resultingClientId);
  return page;
}

async function pageFile(e, { searchParams }) {
  if (searchParams.has('v')) return await inAnySet(e.request) || fetch(e.request);
  const name = await setOfTab(e.clientId) || await currentSet();
  return name && await (await caches.open(name)).match(e.request, { ignoreSearch: true }) || fetch(e.request);
}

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
  const req = e.request, url = new URL(req.url), { origin, pathname } = url;
  if (req.method !== 'GET' || origin !== self.location.origin) return;
  const hashed = HASHED.test(pathname), manifest = MANIFEST.test(pathname);
  if (!hashed && !manifest && !REVIEWS.test(pathname)) {
    e.respondWith(req.mode === 'navigate' ? openPage(e, pathname) : pageFile(e, url));
    return;
  }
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
