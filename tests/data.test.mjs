import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const answer = (status, body) => ({ ok: status < 400, status, json: async () => structuredClone(body), clone() { return this; } });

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

function worker(site) {
  const on = {}, kept = new Map(), asked = [];
  const cache = {
    match: async req => kept.get(req.url), put: async (req, res) => { kept.set(req.url, res); },
    keys: async () => [...kept.keys()].map(url => ({ url })), delete: async req => kept.delete(req.url),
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
  const get = async url => {
    const waits = [];
    let res;
    on.fetch({ request: { url, method: 'GET' }, respondWith: r => { res = r; }, waitUntil: p => waits.push(p) });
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
  const sw = worker({ ...Object.fromEntries(urls.map(u => [u, 'x'])), [manifest]: { 'details/05.json': 'details/05.bbbbbbbbbb.json' } });
  for (const url of urls) await sw.get(url);
  await sw.get(manifest);
  assert.deepEqual([...sw.kept.keys()].map(u => u.slice(at.length)).sort(),
    ['book-reviews.json', 'data.js', 'data/details/05.bbbbbbbbbb.json', 'data/manifest.json']);
});
