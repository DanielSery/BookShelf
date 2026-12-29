import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash, webcrypto } from 'node:crypto';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const AT = 'https://h/B/', REVIEWS = AT + 'book-reviews.json';
const code = readFileSync(new URL('../sw.js', import.meta.url), 'utf8');
const hash = text => createHash('sha256').update(text).digest('hex').slice(0, 10);

// What tools/build_site.py publishes, as {url: content}. Each file holds its version; same.js never changes.
const LINKED = ['base.css', 'data.js', 'same.js', 'map.js', 'app.js'], LAZY = 'vendor/lazy.js';
function build(version) {
  const files = Object.fromEntries([...LINKED, LAZY].map(f => [f, f === 'same.js' ? 'always' : `${f} ${version}`]));
  const names = Object.fromEntries(Object.entries(files).map(([f, text]) => [f, hash(text)]));
  const index = `<head><script type="application/json" id="page-files">${JSON.stringify(names)}</script></head>`
    + `${version}|` + LINKED.map(f => `"${f}?v=${names[f]}"`).join(' ');
  return Object.fromEntries([['', index], ...Object.entries(files)].map(([f, text]) => [AT + f, text]));
}

// Enough of navigator.locks for sw.js: many shared holders, or one exclusive holder that does not wait.
function lockManager() {
  let shared = 0, exclusive = null;
  return { request: async (_, { mode }, work) => {
    if (mode !== 'shared') {
      if (shared || exclusive) return work(null);
      exclusive = work({});
      try { return await exclusive; } finally { exclusive = null; }
    }
    while (exclusive) await exclusive.catch(() => {});
    shared++;
    try { return await work({}); } finally { shared--; }
  } };
}

// A browser with one service worker. site is {url: content}: a url that is missing fails as it does offline,
// one that is 'slow' never answers, and one that is a function answers when its promise does. The address counts without its query, as on GitHub Pages.
function browser(site) {
  const stores = new Map(), tabs = new Set(), asked = [], work = [], disk = { full: false };
  let on, tabCount = 0;
  const full = req => new URL(req.url || req, AT).href, bare = url => url.split('?')[0];
  const opened = kept => ({
    match: async (req, { ignoreSearch } = {}) => {
      const url = full(req);
      return (ignoreSearch ? [...kept].find(([u]) => bare(u) === bare(url))?.[1] : kept.get(url))?.clone();
    },
    put: async (req, res) => {
      const body = await res.arrayBuffer();
      if (disk.full) throw new Error('QuotaExceededError');
      kept.set(full(req), new Response(body));
    },
    keys: async () => [...kept.keys()].map(url => ({ url })),
    delete: async req => kept.delete(full(req)),
  });
  const caches = {
    open: async name => { if (!stores.has(name)) stores.set(name, new Map()); return opened(stores.get(name)); },
    has: async name => stores.has(name), keys: async () => [...stores.keys()], delete: async name => stores.delete(name),
  };
  // Time passes only while a server does not answer, so that a busy computer changes no result.
  const wait = (f, ms) => { if (Object.values(site).some(v => v === 'slow' || typeof v === 'function')) setTimeout(f, ms); };
  const fetch = async (req, options = {}) => {
    const url = full(req);
    asked.push({ url, cache: options.cache });
    if (site[bare(url)] === 'slow') return new Promise(() => {});
    if (!(bare(url) in site)) throw new TypeError('offline');
    const body = site[bare(url)];
    return new Response(typeof body === 'function' ? await body() : body);
  };
  const send = async (name, event) => {
    const waits = [];
    let res;
    // An error thrown by a handler does not fail its event in a browser either; only a rejected promise does.
    try {
      on[name]?.({ ...event, respondWith: r => { res = r; }, waitUntil: p => { waits.push(p); work.push(p); } });
    } catch {}
    const settled = () => Promise.race([Promise.all(waits), new Promise(done => wait(done, 50))]);
    return { res, settled };
  };
  // A new start of the worker keeps the caches and forgets its variables.
  const start = (navigator = { locks: lockManager() }) => {
    on = {};
    vm.runInContext(code, vm.createContext({
      URL, Response, caches, fetch, crypto: webcrypto, AbortSignal, navigator,
      setTimeout: f => wait(f, 5),
      self: {
        location: new URL(AT + 'sw.js'), addEventListener: (name, f) => { on[name] = f; }, skipWaiting() {},
        clients: { claim() {}, matchAll: async () => [...tabs].map(id => ({ id })), get: async id => tabs.has(id) ? { id } : undefined },
      },
    }));
  };
  const get = async (url, event = {}) => {
    const { res, settled } = await send('fetch', { request: { url, method: 'GET', mode: 'cors' }, ...event });
    const body = res && await (await res).text();
    await settled();
    return body;
  };
  const lazy = id => () => get(AT + LAZY, { clientId: id });
  start();
  return {
    stores, asked, work, disk, start, get,
    /** A tab that was loaded without the worker. */
    visit: () => { const id = 'tab' + ++tabCount; tabs.add(id); return { id, lazy: lazy(id) }; },
    json: async url => { const body = await get(url); return body && JSON.parse(body); },
    install: async () => { await (await send('install')).settled(); await (await send('activate')).settled(); },
    close: tab => tabs.delete(tab.id),
    /** Opens the page: its address, then each file it links. Gives the tab and the versions it runs. */
    async open(replaced) {
      const id = 'tab' + ++tabCount;
      const { res, settled } = await send('fetch', { request: { url: AT, method: 'GET', mode: 'navigate' }, clientId: '', resultingClientId: id });
      const html = await (await res).text();
      if (replaced) tabs.delete(replaced.id);
      tabs.add(id);
      await settled();
      const texts = [];
      for (const [, link] of html.matchAll(/"([^"]+\?v=\w+)"/g)) texts.push(await get(AT + link, { clientId: id }).catch(() => link + ' failed'));
      const versions = new Set([html.match(/(\w+)\|/)[1], ...texts.filter(t => t !== 'always').map(t => t.split(' ')[1])]);
      return { id, versions: [...versions], lazy: lazy(id) };
    },
  };
}

const publish = (site, version) => { for (const url in site) delete site[url]; Object.assign(site, build(version)); };
const cut = site => { for (const url in site) delete site[url]; };

test('a load that breaks off after half the files leaves the page of the version before', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  assert.deepEqual((await b.open()).versions, ['v1']);
  publish(site, 'v2');
  delete site[AT + 'map.js'];
  delete site[AT + 'app.js'];
  assert.deepEqual((await b.open()).versions, ['v1']);
  cut(site);
  b.start();
  assert.deepEqual((await b.open()).versions, ['v1']);
});

test('the next load goes on from the files that had arrived', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  publish(site, 'v2');
  delete site[AT + 'app.js'];
  await b.open();
  Object.assign(site, build('v2'));
  b.asked.length = 0;
  assert.deepEqual((await b.open()).versions, ['v2']);
  assert.deepEqual(b.asked.map(a => a.url.slice(AT.length).split('?')[0]), ['', 'app.js']);
});

test('a page that is open during an update keeps its version, also for files it loads later', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  const old = await b.open();
  publish(site, 'v2');
  const next = await b.open();
  b.start();
  assert.deepEqual([old.versions, next.versions], [['v1'], ['v2']]);
  assert.deepEqual([await old.lazy(), await next.lazy()], [LAZY + ' v1', LAZY + ' v2']);
  b.close(old);
  await b.open(next);
  assert.equal([...b.stores.keys()].filter(name => name.startsWith('page-')).length, 1);
});

test('a start offline after an update, and after one that broke off, shows the last whole version', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  publish(site, 'v2');
  await b.open();
  publish(site, 'v3');
  delete site[AT + 'data.js'];
  await b.open();
  cut(site);
  b.start();
  const tab = await b.open();
  assert.deepEqual([tab.versions, await tab.lazy()], [['v2'], LAZY + ' v2']);
});

test('a file that is not the one the list names does not get into a set', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  publish(site, 'v2');
  site[AT + 'map.js'] = 'map.js v1';
  assert.deepEqual((await b.open()).versions, ['v1']);
});

test('a server that does not answer holds the page up only for a while', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  publish(site, 'v2');
  site[AT + 'map.js'] = 'slow';
  assert.deepEqual((await b.open()).versions, ['v1']);
});

test('a reload after a connection that hung gets the new version', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  publish(site, 'v2');
  site[AT + 'map.js'] = 'slow';
  await b.open();
  publish(site, 'v2');
  assert.deepEqual((await b.open()).versions, ['v2']);
  assert.equal(b.asked.findLast(a => a.url.startsWith(AT + 'map.js')).cache, 'no-store');
});

test('a load that hung and ends after a later one does not bring its older version back', async () => {
  const site = build('v1'), b = browser(site), index = site[AT];
  await b.install();
  let answer;
  site[AT] = () => new Promise(done => { answer = () => done(index); });
  await b.open();
  publish(site, 'v2');
  assert.deepEqual((await b.open()).versions, ['v2']);
  answer();
  await Promise.allSettled(b.work);
  cut(site);
  assert.deepEqual((await b.open()).versions, ['v2']);
});

test('a set that is still being filled is not deleted', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  publish(site, 'v2');
  site[AT + 'map.js'] = 'slow';
  await b.open();
  publish(site, 'v1');
  await b.open();
  assert.equal([...b.stores.keys()].filter(name => name.startsWith('page-')).length, 2);
});

test('the page opens when the browser has no room to store anything', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  b.disk.full = true;
  assert.deepEqual((await b.open()).versions, ['v1']);
  publish(site, 'v2');
  assert.deepEqual((await b.open()).versions, ['v1']);
});

test('a first visit, loaded before the worker was there, keeps its version too', async () => {
  const site = build('v1'), b = browser(site), first = b.visit();
  await b.install();
  publish(site, 'v2');
  const next = await b.open();
  assert.deepEqual([await first.lazy(), await next.lazy()], [LAZY + ' v1', LAZY + ' v2']);
});

test('publishing an earlier version again brings it back', async () => {
  const site = build('v1'), b = browser(site);
  await b.install();
  await b.open();
  publish(site, 'v2');
  await b.open();
  publish(site, 'v1');
  assert.deepEqual((await b.open()).versions, ['v1']);
  cut(site);
  assert.deepEqual((await b.open()).versions, ['v1']);
});

test('index.html is asked past the browser\'s own copy', async () => {
  const b = browser(build('v1'));
  await b.install();
  b.asked.length = 0;
  await b.open();
  assert.deepEqual(b.asked, [{ url: AT, cache: 'no-cache' }]);
});

test('a reader of the worker before the sets keeps the data and the reviews, and loses the loose page files', async () => {
  const site = build('v1'), b = browser(site), data = AT + 'data/details/05.0123456789.json';
  b.stores.set('bookshelf-v1', new Map([AT, AT + 'map.js?v=3', AT + 'css/base.css', REVIEWS, data].map(url => [url, new Response('"kept"')])));
  await b.install();
  assert.deepEqual([...b.stores.get('bookshelf-v1').keys()].sort(), [REVIEWS, data, AT + 'page-set'].sort());
  cut(site);
  assert.deepEqual([(await b.open()).versions, await b.json(REVIEWS), await b.json(data)], [['v1'], 'kept', 'kept']);
});

test('a new worker does not take over before it has a whole set', async () => {
  const site = build('v1');
  delete site[AT + 'app.js'];
  await assert.rejects(browser(site).install());
});

test('a browser without navigator.locks keeps the worker it has', async () => {
  const b = browser(build('v1'));
  b.start({});
  await assert.rejects(b.install(), { name: 'TypeError' });
});

test('hashed data files come from the cache, the reviews from the network with the cache for offline', async () => {
  const hashed = AT + 'data/details/05.0123456789.json';
  const site = { [hashed]: '"one"', [REVIEWS]: '"v1"' }, b = browser(site);
  await b.get(hashed);
  await b.get(REVIEWS);
  site[REVIEWS] = '"v2"';
  assert.deepEqual([await b.json(hashed), await b.json(REVIEWS)], ['one', 'v2']);
  assert.equal(b.asked.filter(a => a.url === hashed).length, 1);
  delete site[REVIEWS];
  assert.equal(await b.json(REVIEWS), 'v2');
  assert.equal(await b.get('https://elsewhere/x.json'), undefined);
});

test('the files a new manifest no longer names go, and the old whole data files', async () => {
  const manifest = AT + 'data/manifest.json';
  const urls = ['data/list.aaaaaaaaaa.json', 'data/details/05.bbbbbbbbbb.json', 'book-reviews.json'].map(p => AT + p);
  const b = browser({ ...Object.fromEntries(urls.map(u => [u, '"x"'])), [AT + 'data/list.cccccccccc.json']: '"new"',
    [manifest]: JSON.stringify({ 'list.json': 'list.cccccccccc.json', 'details/05.json': 'details/05.bbbbbbbbbb.json' }) });
  b.stores.set('bookshelf-v1', new Map(['book-cache.json', 'book-profiles.jsonl'].map(p => [AT + p, new Response('"x"')])));
  for (const url of urls) await b.get(url);
  await b.get(manifest);
  await b.get(AT + 'data/list.cccccccccc.json');
  assert.deepEqual([...b.stores.get('bookshelf-v1').keys()].map(u => u.slice(AT.length)).sort(),
    ['book-reviews.json', 'data/details/05.bbbbbbbbbb.json', 'data/list.cccccccccc.json', 'data/manifest.json']);
});

test('the previous data files stay when the load after a publish breaks off', async () => {
  const at = AT + 'data/', manifest = at + 'manifest.json';
  const first = { 'list.json': 'list.aaaaaaaaaa.json' }, second = { 'list.json': 'list.bbbbbbbbbb.json' };
  const site = { [manifest]: JSON.stringify(first), [at + first['list.json']]: '"old list"' }, b = browser(site);
  await b.get(manifest);
  await b.get(at + first['list.json']);
  site[manifest] = JSON.stringify(second);
  assert.deepEqual(await b.json(manifest), second);
  assert.equal(await b.json(at + second['list.json']), 'old list');
  delete site[manifest];
  assert.deepEqual(await b.json(manifest), first);
  assert.equal(await b.json(at + first['list.json']), 'old list');
  Object.assign(site, { [manifest]: JSON.stringify(second), [at + second['list.json']]: '"new list"' });
  await b.get(manifest);
  assert.equal(await b.json(at + second['list.json']), 'new list');
  delete site[manifest];
  assert.deepEqual(await b.json(manifest), second);
  assert.equal([...b.stores.get('bookshelf-v1').keys()].some(u => u.includes('aaaaaaaaaa')), false);
});
