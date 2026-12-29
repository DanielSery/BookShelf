import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const answer = (status, body) => ({ ok: status < 400, status, json: async () => structuredClone(body), arrayBuffer: async () => new ArrayBuffer(0), clone() { return this; } });

// data.js against a made-up server: site is {path: content}, asked the list of requested paths.
function page(site) {
  const asked = [];
  const context = vm.createContext({
    location: { hostname: 'x' }, TextEncoder, console,
    fetch: async path => {
      asked.push(path);
      if (site[path] === 'offline') throw new TypeError('offline');
      return path in site ? answer(200, site[path]) : answer(404);
    },
  });
  vm.runInContext(read('labels.js') + read('data.js'), context);
  return { asked, run: code => vm.runInContext(code, context) };
}

test('dataFile finds the hashed name and loads each file once', async () => {
  const { asked, run } = page({ 'data/manifest.json': { 'a.json': 'a.111.json', 'b.json': 'b.222.json' }, 'data/a.111.json': [1], 'data/b.222.json': [2] });
  const got = await Promise.all([run("dataFile('a.json')"), run("dataFile('a.json')"), run("dataFile('b.json')")]);
  assert.deepEqual(got, [[1], [1], [2]]);
  assert.equal(got[0], got[1]);
  assert.deepEqual(asked, ['data/manifest.json', 'data/a.111.json', 'data/b.222.json']);
});

test('dataFile reads the manifest again when the site was published meanwhile', async () => {
  const site = { 'data/manifest.json': { 'a.json': 'a.111.json', 'b.json': 'b.111.json' }, 'data/a.111.json': [1] };
  const { run } = page(site);
  await run("dataFile('a.json')");
  Object.assign(site, { 'data/manifest.json': { 'b.json': 'b.222.json' }, 'data/b.222.json': [2] });
  assert.deepEqual(await run("dataFile('b.json')"), [2]);
});

test('a file that failed can be asked for again', async () => {
  const site = { 'data/manifest.json': 'offline', 'data/a.111.json': [1] };
  const { run } = page(site);
  await assert.rejects(run("dataFile('a.json')"), /nepodařilo stáhnout/);
  site['data/manifest.json'] = { 'a.json': 'a.111.json' };
  assert.deepEqual(await run("dataFile('a.json')"), [1]);
  await assert.rejects(run("dataFile('c.json')"), /na webu chybí/);
});

// The same values as in tools/tests/test_build_site.py, and one with accents.
test('chunkOf gives the number the build used', () => {
  const { run } = page({});
  assert.deepEqual(['', 'a', 'žluťoučký'].map(k => run(`chunkOf(${JSON.stringify(k)})`)), ['05', '44', '53']);
});

test('covers, columns and weights of list.json are unpacked', () => {
  const { run } = page({});
  assert.equal(run("coverUrl('o12')"), 'https://cache.obalkyknih.cz/file/cover/12/preview510');
  assert.equal(run("coverUrl('l34')"), 'https://covers.openlibrary.org/b/id/34-M.jpg');
  assert.equal(run("coverUrl('https://x/y.jpg')"), 'https://x/y.jpg');
  assert.equal(run('coverUrl(null)'), null);
  assert.equal(run("JSON.stringify(listRows({ key: ['a', 'b'], n: [1, null] }))"), '[{"key":"a","n":1},{"key":"b","n":null}]');
  assert.equal(run("JSON.stringify(weights(['x', 'y'], [5, 0]))"), '{"y":3,"x":1}');
});

// site is {url: content}; a url that is missing fails as it does offline.
function worker(site) {
  const on = {}, kept = new Map(), asked = [], url = req => new URL(req.url || req, 'https://h/B/').href;
  const cache = {
    match: async req => kept.get(url(req)), put: async (req, res) => { kept.set(url(req), res); },
    keys: async () => [...kept.keys()].map(url => ({ url })), delete: async req => kept.delete(url(req)),
  };
  const context = vm.createContext({
    URL, caches: { open: async () => cache },
    self: { location: { origin: 'https://h' }, addEventListener: (name, f) => { on[name] = f; }, skipWaiting() {}, clients: { claim() {} } },
    fetch: async req => {
      asked.push(req.url);
      if (!site[req.url]) throw new TypeError('offline');
      return answer(200, site[req.url]);
    },
  });
  vm.runInContext(read('sw.js'), context);
  const get = async address => {
    const waits = [];
    let res;
    on.fetch({ request: { url: address, method: 'GET' }, respondWith: r => { res = r; }, waitUntil: p => waits.push(p) });
    const body = res && await (await res).json();
    await Promise.all(waits);
    return body;
  };
  return { get, kept, asked };
}

test('sw.js serves hashed files from the cache and the rest from the network, with the cache for offline', async () => {
  const hashed = 'https://h/B/data/details/05.0123456789.json', script = 'https://h/B/data.js';
  const site = { [hashed]: 'one', [script]: 'v1' }, sw = worker(site);
  await sw.get(hashed);
  await sw.get(script);
  site[script] = 'v2';
  assert.deepEqual([await sw.get(hashed), await sw.get(script)], ['one', 'v2']);
  assert.equal(sw.asked.filter(u => u === hashed).length, 1);
  delete site[script];
  assert.equal(await sw.get(script), 'v2');
  assert.equal(await sw.get('https://elsewhere/x.json'), undefined);
});

test('sw.js drops the files a new manifest no longer names, and the old whole data files', async () => {
  const at = 'https://h/B/', manifest = at + 'data/manifest.json';
  const urls = ['data/list.aaaaaaaaaa.json', 'data/details/05.bbbbbbbbbb.json', 'book-cache.json', 'book-profiles.jsonl', 'book-reviews.json', 'data.js'].map(p => at + p);
  const sw = worker({ ...Object.fromEntries(urls.map(u => [u, 'x'])), [manifest]: { 'list.json': 'list.cccccccccc.json', 'details/05.json': 'details/05.bbbbbbbbbb.json' },
    [at + 'data/list.cccccccccc.json']: 'new' });
  for (const url of urls) await sw.get(url);
  await sw.get(manifest);
  await sw.get(at + 'data/list.cccccccccc.json');
  assert.deepEqual([...sw.kept.keys()].map(u => u.slice(at.length)).sort(),
    ['book-reviews.json', 'data.js', 'data/details/05.bbbbbbbbbb.json', 'data/list.cccccccccc.json', 'data/manifest.json']);
});

test('sw.js keeps the previous files when the load after a publish breaks off', async () => {
  const at = 'https://h/B/data/', manifest = at + 'manifest.json';
  const first = { 'list.json': 'list.aaaaaaaaaa.json' }, second = { 'list.json': 'list.bbbbbbbbbb.json' };
  const site = { [manifest]: first, [at + first['list.json']]: 'old list' }, sw = worker(site);
  await sw.get(manifest);
  await sw.get(at + first['list.json']);
  site[manifest] = second;
  assert.deepEqual(await sw.get(manifest), second);
  assert.equal(await sw.get(at + second['list.json']), 'old list');
  delete site[manifest];
  assert.deepEqual(await sw.get(manifest), first);
  assert.equal(await sw.get(at + first['list.json']), 'old list');
  Object.assign(site, { [manifest]: second, [at + second['list.json']]: 'new list' });
  await sw.get(manifest);
  assert.equal(await sw.get(at + second['list.json']), 'new list');
  delete site[manifest];
  assert.deepEqual(await sw.get(manifest), second);
  assert.equal([...sw.kept.keys()].some(u => u.includes('aaaaaaaaaa')), false);
});
