import { afterEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const files = [...read('index.html').matchAll(/<script src="([^"?]+)[^"]*"><\/script>/g)].map(m => m[1]).filter(name => name !== 'app.js');
const plain = value => value === undefined ? undefined : JSON.parse(JSON.stringify(value));

// Any read, write or call on it succeeds.
const anything = () => new Proxy(function () {}, {
  get: (_, key) => key === Symbol.toPrimitive ? () => '' : key === Symbol.iterator ? [][Symbol.iterator] : key === 'then' ? undefined : anything(),
  set: () => true, apply: () => anything(), construct: () => anything(),
});
const errors = [];
afterEach(() => assert.deepEqual(errors.splice(0), []));

const EVA = { id: 'eva', email: 'eva@example.com', user_metadata: { full_name: 'Eva' } };
const volume = (id, n, title, more = {}) => ({ id, ...(n == null ? {} : { n }), title, author: 'Autor A', ...more });
const row = (id, title, more = {}) => ({ user_id: 'eva', book_id: id, title, author: 'Autor A', score: 'recommend', notes: '', helped: [], hurt: [], removed: [], added: {}, ...more });

/** The page after its start with one series, 'cyklus'. members: { key: number }, was: { key: id }; others and open as in the details file,
    null for data from before they were there; ways: { key: 'mine' | 'loan' | 'unsure' | 'ebook' }, a key left out is not looked up. */
async function page({ members = { a: 1, b: 2 }, others = [], open, volumes = null, read: reads = [], was = null, ways = {}, chosen = 'mkp', rows = [], singles = [], known = [], markers = {}, ready = true } = {}) {
  const books = [...Object.keys(members).map(key => ({ key, czTitle: 'Díl ' + key, title: 'Part ' + key, author: 'Autor A' })), ...singles];
  const column = field => books.map(b => b[field] ?? null);
  const server = { user: EVA, rows, refuse: () => false, log: [] };
  const looked = way => Object.keys(ways).filter(k => way.includes(ways[k]));
  const data = {
    'list.json': { books: { key: column('key'), czTitle: column('czTitle'), title: column('title'), author: column('author'), genre: books.map(() => 'sf'), markers: books.map(b => markers[b.key] || null) },
      read: { key: known, genre: known.map(() => 'sf') }, tags: [], dates: [], ttl: {}, markers: [{ id: 'padding', label: 'padding', kind: 'graded', prior: -5 }, { id: 'momentum', label: 'momentum', kind: 'graded', prior: 5 }],
      series: { id: ['cyklus'], kind: ['series'], name: ['Cyklus'], volumes: [volumes], members: [Object.entries(members)], read: [reads], ...(was && { was: [was] }) } },
    'libraries.json': { at: '2026-12-29', libraries: [{ code: 'mkp', name: 'Praha', town: 'Praha', region: 'Praha', public: true, ebooks: true }], missed: looked('unsure') },
    'popular.json': Object.fromEntries(looked(['mine', 'loan']).map(k => [k, 2])), 'ebooks.json': Object.fromEntries(looked('ebook').map(k => [k, 'e.' + k])), 'held/mkp.json': looked('mine'),
    ...(others && { 'volumes.json': { cyklus: others.map(v => v.id) } }), 'search.json': {},
  };
  const saved = new Map([['bookshelf.accounts', '1'], ...(chosen ? [['bookshelf.library', chosen]] : [])]), listeners = {};
  const from = table => {
    let act = 'select', sent = null;
    const only = {}, chain = {
      select: () => chain, order: () => chain, range: () => chain, single: () => chain, maybeSingle: () => Promise.resolve({ data: { library: chosen, hidden_topics: [] }, error: null }),
      eq: (k, v) => { only[k] = v; return chain; }, match: all => { Object.assign(only, all); return chain; },
      upsert: r => { act = 'upsert'; sent = plain(r); return chain; }, delete: () => { act = 'delete'; return chain; },
      then: (ok, bad) => Promise.resolve().then(() => {
        if (table !== 'reviews') return { data: [], error: null, count: 0 };
        const id = sent ? sent.book_id : only.book_id;
        if (act !== 'select') server.log.push(`${act} ${id}`);
        if (server.refuse(act, id)) return { data: null, error: { code: '', message: 'TypeError: Failed to fetch' } };
        if (act !== 'select') server.rows = server.rows.filter(r => r.book_id !== id).concat(sent || []);
        return act === 'upsert' ? { data: plain(sent), error: null } : { data: plain(server.rows), error: null, count: server.rows.length };
      }).then(ok, bad),
    };
    return chain;
  };
  const els = {}, names = [];
  const scope = vm.createContext({
    document: new Proxy({}, { set: () => true, get: (_, key) => ({
      addEventListener: (type, fn) => (listeners[type] ||= []).push(fn), dispatchEvent: e => (listeners[e.type] || []).forEach(fn => fn(e)), querySelectorAll: s => s === '[data-planned]' ? names : [],
      getElementById: id => ['q', 'minscore', 'form', 'audience', 'origin', 'kind', 'sort'].includes(id) ? els[id] ||= { value: id === 'sort' ? 'title' : '', addEventListener() {} } : anything(),
    })[key] || anything() }),
    navigator: { userAgent: '' }, location: { hostname: 'x', hash: '', href: 'https://x/' }, history: anything(), matchMedia: anything(), IntersectionObserver: anything(),
    localStorage: { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, String(v)) }, sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    addEventListener() {}, scrollTo() {}, setTimeout() {}, clearTimeout() {}, CSS: { escape: s => s }, console: { error: e => errors.push(e) },
    Event, CustomEvent, URL, URLSearchParams, TextEncoder, TextDecoder, AbortSignal,
    fetch: async path => {
      const name = path.replace('data/', ''), body = name === 'manifest.json' ? Object.fromEntries(Object.keys(data).map(n => [n, n])) : data[name];
      return body ? { ok: true, status: 200, json: async () => plain(body) } : { ok: false, status: 404 };
    },
  });
  for (const name of files) vm.runInContext(read(name), scope, { filename: name });
  const run = code => vm.runInContext(code, scope);
  run('fillAccess = fillFacets = render = () => {}; var toasts = []; rvToast = text => toasts.push(text)');
  scope.server = { from, auth: { getSession: async () => ({ data: { session: { user: EVA } }, error: null }) } };
  const settle = async () => { for (let i = 0; i < 60; i++) await new Promise(setImmediate); };
  await run('load()');
  // account.js would open the real sign-in.
  listeners['app-start'].filter(fn => fn.name !== 'accountStart').forEach(fn => fn());
  await settle();
  await run('readerConnect(Promise.resolve(server))');
  await settle();
  scope.found = others ? { others, ...(open && { open: 1 }) } : {};
  run("D.seriesMedia.cyklus = found; (found.others || []).forEach(v => VOLUMES.set(v.id, 'cyklus'))");
  if (ready) run("DETAILS.ready.add(detailsFile('s:cyklus')); D.books.forEach(b => { DETAILS.ready.add(detailsFile('c:' + b.key)); WHERE.set(whereFile(b.key), Object.fromEntries(D.books.map(x => [x.key, [{ r: 'mkp.' + x.key, l: [0] }]]))); })");
  const words = html => html.replace(/<svg.*?<\/svg>/gs, '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
  // Each row of a list: its number, title, state and whether it is open; for a button of a long series only its words.
  const parse = html => ({
    html, sum: words(/<div class="slsum">.*?<\/div>/s.exec(html)?.[0] || ''), bar: [...html.matchAll(/<i(?: class="(.)")?><\/i>/g)].map(m => m[1] || '-').join(''),
    rows: [...html.matchAll(/<li(?: class="([^"]*)")?>.*?<\/li>/gs)].map(([li, cls]) => {
      if (/data-vol-rest/.test(li)) return words(li);
      return [words(/class="no">(.*?)<\/span>/s.exec(li)[1]), words(/class="slname">(.*?)<\/span>/s.exec(li)[1]), words(/class="slstate[^>]*>(.*?)<span class="slgo"/s.exec(li)[1]), /aria-expanded="true"/.test(li)];
    }),
  });
  const list = (at = '') => parse(run(`volumeList('cyklus', '${at}')`));
  return {
    run, settle, server, words, list, names, get: code => plain(run(code)), card: () => run('seriesCard(seriesEntry(D.series.cyklus))'),
    states: () => list().rows.map(r => r[2]), opened: () => /<div class="slmore">.*?<\/div>\s*<\/div>/s.exec(list().html)?.[0],
    readCards: () => run('groupReadSeries(D.read.rows.concat(D.books.filter(pageReview).map(pageReadRow)))').map(e => e.isSeries ? run('readSeriesCard')(e) : run('readCard')(e)),
    ids: () => server.rows.map(r => r.book_id).sort(),
  };
}

test('volumes stand in order: one between two numbers in its place, one without a number at the end', async () => {
  const p = await page({ members: { a: 1, b: 2 }, others: [volume('x', null, 'Povídky'), volume('n', 1.5, 'Novela'), volume('c', 3, 'Třetí')], ways: { a: 'mine', b: 'mine' } });
  assert.deepEqual(p.list().rows.map(r => r.slice(0, 2)), [['1', 'Díl a'], ['1,5', 'Novela'], ['2', 'Díl b'], ['3', 'Třetí'], ['', 'Povídky']]);
});

test('each row says its state in words, and the open one is the next volume', async () => {
  const p = await page({ members: { a: 1, b: 2, c: 3, d: 4 }, ways: { a: 'mine', b: 'mine', c: 'loan', d: 'unsure' }, rows: [row('c:a', 'Díl a')],
    others: [volume('e', 5, 'Fifth', { cs: false }), volume('f', 6, 'Šestý', { cs: true }), volume('g', 7, 'Sedmý')] });
  assert.deepEqual(p.states(), ['✓ přečteno', 'další na řadě', 'meziknihovně', 'nevíme, kde je', 'česky nevyšlo', 'není v nabídce', 'není v nabídce']);
  assert.deepEqual(p.list().rows.map(r => r[3]), [false, true, false, false, false, false, false]);
  assert.equal(p.list().bar, 'rn-----');
  p.run("D.byBook.c.blocked = 'nuda'");
  assert.equal(p.states()[2], 'blokováno');
});

test('a volume not finished counts as read and says so', async () => {
  const p = await page({ ways: { a: 'mine', b: 'mine' }, rows: [row('c:a', 'Díl a', { score: null })] });
  assert.deepEqual(p.states(), ['nedočteno', 'další na řadě']);
  assert.match(p.list().sum, /přečteno 1 z 2/);
});

test('the next volume can be one the page does not have, never one without a Czech edition', async () => {
  const others = [volume('x', 0, 'Zero', { cs: false }), volume('c', 3, 'Třetí')], both = [row('c:a', 'Díl a'), row('c:b', 'Díl b')];
  const p = await page({ others, rows: both, ways: { a: 'mine', b: 'mine' } });
  assert.deepEqual(p.list().rows.at(-1), ['3', 'Třetí', 'další · není v nabídce', true]);
  const none = await page({ others, rows: [...both, row('r:c', 'Třetí')], ways: { a: 'mine', b: 'mine' } });
  assert.ok(none.list().rows.every(r => !r[3]));
  assert.doesNotMatch(none.list().html, /class="[^"]*\bnx\b/);
});

test('an open row leads to the book and to a way to get it', async () => {
  const p = await page({ ways: { a: 'loan', b: 'unsure' }, others: [volume('c', 3, 'Třetí & poslední', { orig: 'Third', author: 'Jiný Autor' })] });
  assert.match(p.opened(), /Part a · <a href="#kniha-a">O knize<\/a>.*Půjčit meziknihovně ↗.*data-review="a"/s);
  p.run("VOLUME_LISTS.set('cyklus|', { open: 'c:b' })");
  assert.match(p.opened(), /Nevíme, které knihovny ji mají\./);
  assert.doesNotMatch(p.opened(), /mainbtn/);
  p.run("VOLUME_LISTS.set('cyklus|', { open: 'r:c' })");
  assert.match(p.opened(), /Third.*href="https:\/\/www\.knihovny\.cz\/Search\/Results\?type=AllFields&amp;lookfor=T%C5%99et%C3%AD%20%26%20posledn%C3%AD%20Jin%C3%BD%20Autor" target="_blank".*Hledat na Knihovny\.cz ↗.*data-review="r:c"/s);
  assert.doesNotMatch(p.opened(), /O knize|knihovně/);
  p.run("VOLUME_LISTS.set('cyklus|', { open: null })");
  assert.equal(p.opened(), undefined);
});

test('a rated volume shows the score and lets the reader change it', async () => {
  const p = await page({ ways: { a: 'mine', b: 'mine' }, rows: [row('c:a', 'Díl a')] });
  p.run("VOLUME_LISTS.set('cyklus|', { open: 'c:a' })");
  assert.match(p.words(p.opened()), /Vypůjčit ↗|Dobrá/);
  assert.match(p.opened(), /slscore">Dobrá<.*data-review="a".*Upravit hodnocení/s);
});

test('the line above the list for all held, some, only a loan, only e-books, none and no library', async () => {
  const line = async (ways, more = {}) => (await page({ ways, volumes: 2, ...more })).list().sum;
  assert.equal(await line({ a: 'mine', b: 'mine' }), '✓ Celá ve vaší knihovně přečteno 0 z 2');
  assert.equal(await line({ a: 'mine', b: 'loan' }), '✓ Ve vaší knihovně 1 z 2 přečteno 0 z 2');
  assert.equal(await line({ a: 'loan', b: 'loan' }), 'Jen v jiné knihovně · meziknihovní výpůjčka se platí přečteno 0 z 2');
  assert.equal(await line({ a: 'ebook', b: 'ebook' }), 'E-kniha · půjčí ji vaše knihovna přečteno 0 z 2');
  assert.equal(await line({ a: 'unsure' }), 'Nevíme, které knihovny ji mají přečteno 0 z 2');
  assert.equal(await line({ a: 'mine' }, { chosen: null }), 'přečteno 0 z 2');
  assert.equal(await line({ a: 'mine', b: 'mine' }, { rows: [row('c:a', 'A'), row('c:b', 'B')] }), '✓ Celá ve vaší knihovně přečteno všechno');
});

test('volumes nobody was asked about are counted after the line, never as ones the library lacks', async () => {
  const others = [volume('c', 3, 'Třetí'), volume('d', 4, 'Fourth', { cs: false })];
  const held = await page({ ways: { a: 'mine', b: 'unsure' }, others });
  assert.match(held.words(held.card()), /Ve vaší knihovně 1 z 4 u 2 svazků nevíme/);
  assert.equal(held.states()[1], 'nevíme, kde je');
  const loan = await page({ ways: { a: 'loan' }, others: [] });
  assert.match(loan.words(loan.card()), /meziknihovní výpůjčka se platí u 1 svazku nevíme/);
  assert.deepEqual(loan.states(), ['další · meziknihovně', 'nevíme, kde je']);
});

test('what all volumes share stands only above the list', async () => {
  const loan = await page({ ways: { a: 'loan', b: 'loan' } }), some = await page({ ways: { a: 'ebook', b: 'mine' } });
  assert.deepEqual(loan.states(), ['další na řadě', '']);
  assert.deepEqual(some.states(), ['další · e-kniha', '']);
});

test('the unread volumes on Přečtené say each what all of them share', async () => {
  const left = async way => (await page({ members: { a: 1, b: 2, c: 3 }, ways: { a: 'mine', b: way, c: way }, rows: [row('c:a', 'A')] })).list('+').rows.map(r => r[2]);
  assert.deepEqual(await left('loan'), ['další · meziknihovně', 'meziknihovně']);
  assert.deepEqual(await left('ebook'), ['další · e-kniha', 'e-kniha']);
});

test('a book numbered past the total stands in the list and is not counted', async () => {
  const ways = { a: 'mine', b: 'mine', c: 'mine' };
  const read = await page({ members: { a: 1, b: 2, c: 3 }, volumes: 2, ways, rows: [row('c:a', 'A'), row('c:b', 'B')] });
  assert.equal(read.list().sum, '✓ Celá ve vaší knihovně přečteno všechno');
  assert.equal(read.list().bar, 'rr');
  assert.deepEqual(read.list().rows.map(r => r[0]), ['1', '2', '3']);
  assert.deepEqual(read.list('+').rows, []);
  const gap = await page({ members: { a: 1, b: 2, c: 4 }, volumes: 3, others: null, ways });
  assert.equal(gap.list().sum, '✓ Ve vaší knihovně 2 z 3 přečteno 0 z 3 Seznam nemusí být úplný.');
});

test('a list that may lack a volume says so, and claims no total that nobody knows', async () => {
  const rows = [row('c:a', 'A')];
  assert.match((await page({ open: true, rows })).list().sum, /přečteno 1 Seznam nemusí být úplný\.$/);
  assert.match((await page({ open: true, volumes: 5, rows })).list().sum, /přečteno 1 z 5 Seznam/);
  assert.doesNotMatch((await page({ others: [volume('c', 3, 'C')], rows })).list().sum, /Seznam/);
});

test('an omnibus on the shelf is one row for all its volumes', async () => {
  const others = [1, 2, 3].map(n => volume('v' + n, n, 'Svazek ' + n, { in: 'a' })).concat(volume('v4', 4, 'Svazek 4'));
  const p = await page({ members: { a: 1 }, others, ways: { a: 'mine' }, volumes: 4 });
  assert.deepEqual(p.list().rows.map(r => r.slice(0, 2)), [['1–3', 'Díl a'], ['4', 'Svazek 4']]);
  assert.match(p.list().sum, /^✓ Ve vaší knihovně 3 z 4 u 1 svazku nevíme přečteno 0 z 4$/);
  assert.match(p.opened(), /Obsahuje: Svazek 1, Svazek 2, Svazek 3/);
  await p.run("rvStore('c:a', { title: 'A', author: 'Autor A', score: 'neutral' })");
  assert.match(p.list().sum, /přečteno 3 z 4/);
  assert.equal(p.list().bar, 'rrrn');
});

test('an omnibus read before counts for each volume inside, whose rating is that of the omnibus', async () => {
  const p = await page({ members: { c: 3 }, read: ['Cyklus #1-2'], others: [volume('v1', 1, 'První', { in: 'cyklus-1-2' }), volume('v2', 2, 'Druhý', { in: 'cyklus-1-2' })], rows: [row('r:cyklus-1-2', 'Cyklus #1-2')], ways: { c: 'mine' } });
  assert.deepEqual(p.list().rows.map(r => [r[0], r[2]]), [['1', '✓ přečteno'], ['2', '✓ přečteno'], ['3', 'další na řadě']]);
  p.run("VOLUME_LISTS.set('cyklus|', { open: 'r:v1' })");
  assert.match(p.opened(), /data-review="r:cyklus-1-2".*Upravit/s);
});

test('a long series shows five rows around the next one and buttons for the rest', async () => {
  const many = Object.fromEntries(Array.from({ length: 24 }, (_, i) => ['k' + (i + 1), i + 1])), upTo = n => Array.from({ length: n }, (_, i) => row('c:k' + (i + 1), 'x'));
  const p = await page({ members: many, rows: upTo(18) }), numbers = at => p.list(at).rows.map(r => typeof r === 'string' ? r : r[0]);
  assert.deepEqual(numbers(), ['Díly 1 až 16', '17', '18', '19', '20', '21', 'Díly 22 až 24']);
  assert.deepEqual(numbers('k3'), ['Díly 1 až 2', '3', 'Díly 4 až 16', '17', '18', '19', '20', '21', 'Díly 22 až 24']);
  assert.match(p.list('k3').html, /aria-current="page".*?Díl k3 <small>\(tato kniha\)/s);
  p.run("VOLUME_LISTS.set('cyklus|', { shown: new Set(['c:k22', 'c:k23', 'c:k24']) })");
  assert.deepEqual(numbers(), ['Díly 1 až 16', '17', '18', '19', '20', '21', '22', '23', '24']);
  const end = await page({ members: many, rows: upTo(23) });
  assert.deepEqual(end.list().rows.length, 6);
  const twelve = await page({ members: Object.fromEntries(Object.entries(many).slice(0, 12)) });
  assert.equal(twelve.list().rows.length, 12);
});

test('a volume closed again keeps its row in a long series', async () => {
  const p = await page({ members: Object.fromEntries(Array.from({ length: 24 }, (_, i) => ['k' + (i + 1), i + 1])), rows: Array.from({ length: 18 }, (_, i) => row('c:k' + (i + 1), 'x')) });
  p.run("volumesRedraw = () => {}; VOLUME_LISTS.set('cyklus|', { open: 'c:k3' })");
  const list = { dataset: { vols: 'cyklus|' } }, line = { dataset: { vol: 'c:k3' }, getAttribute: () => 'true', closest: () => list };
  p.run('document').dispatchEvent({ type: 'click', target: { closest: s => s === '[data-vol]' ? line : null } });
  assert.deepEqual(p.list().rows.find(r => r[0] === '3'), ['3', 'Díl k3', '✓ přečteno', false]);
});

test('the book page marks its own volume and has no link to it', async () => {
  const p = await page({ ways: { a: 'mine', b: 'mine' } });
  assert.match(p.list('a').html, /Díl a <small>\(tato kniha\)/);
  assert.doesNotMatch(p.list('a').html, /O knize/);
  assert.match(p.run('detailSeries(D.byBook.a)'), /Série: Cyklus.*data-vols="cyklus\|a"/s);
});

test('"Chci číst" of a series names the volume it plans when another is next', async () => {
  const p = await page({ others: [volume('z', 0.5, 'Předehra')], ways: { a: 'mine', b: 'mine' } });
  assert.equal(p.run("volumePlanned('cyklus')"), 'zařadí 1. díl');
  assert.match(p.card(), /<span class="slplan" data-planned="cyklus">zařadí 1\. díl<\/span>/);
  const same = await page({ ways: { a: 'mine', b: 'mine' } });
  assert.equal(same.run("volumePlanned('cyklus')"), '');
});

test('the volume named beside "Chci číst" follows the plan, and "zařadí" goes once it is in it', async () => {
  const p = await page({ others: [volume('z', 0.5, 'Předehra')], ways: { a: 'mine', b: 'mine' } }), name = { dataset: { planned: 'cyklus' }, innerHTML: '' };
  p.names.push(name);
  for (const [plan, words] of [["{ 'c:b': { state: 'want', position: 1 } }", '2. díl'], ["{ 'c:b': { state: 'reading', position: 1 } }", '2. díl'], ['{}', 'zařadí 1. díl']]) {
    p.run(`readerChange({ plan: ${plan} })`);
    assert.equal(name.innerHTML, words, plan);
  }
});

test('the card has the list once, before the note, and no label with the number of volumes', async () => {
  const p = await page({ volumes: 2 }), card = p.card();
  assert.equal(card.match(/class="sl"/g).length, 1);
  assert.doesNotMatch(card, /class="badge series"|class="access"|cardinfo|data-info/);
  assert.ok(card.indexOf('class="sl"') < card.indexOf('data-planslot="series:cyklus"'));
});

test('data without the new fields still give the list of the shelf volumes', async () => {
  const p = await page({ others: null, volumes: 4, ways: { a: 'mine', b: 'mine' }, rows: [row('r:kdysi-autor-a', 'Kdysi')] });
  assert.deepEqual(p.list().rows.map(r => r[1]), ['Díl a', 'Díl b']);
  assert.equal(p.list().sum, '✓ Ve vaší knihovně 2 z 4 přečteno 0 z 4 Seznam nemusí být úplný.');
  assert.deepEqual(p.get('D.read.rows.map(r => r.key)'), ['kdysi-autor-a']);
});

test('until the details are there nothing is said of the series as a whole', async () => {
  const p = await page({ ready: false, ways: { a: 'mine', b: 'mine' } });
  assert.equal(p.list().sum, '');
  assert.ok(p.list().rows.every(r => !r[2] && !r[3]));
});

test('a volume the page does not have is rated with its own author and stands in its series', async () => {
  // Arrange
  const p = await page({ others: [volume('treti-jiny-autor', 3, 'Třetí', { author: 'Jiný Autor' }), volume('d', 4, 'Čtvrtý')], ways: { a: 'mine', b: 'mine' }, rows: [row('c:a', 'Díl a')] });
  const list = { dataset: { vols: 'cyklus|' } }, li = { querySelector: () => ({ dataset: { vol: 'r:treti-jiny-autor' } }) };
  p.run('globalThis.press = b => rvOpen(b.dataset.review, volumeWant(b))');
  // Act
  p.run('press')({ dataset: { review: 'r:treti-jiny-autor' }, closest: s => s === 'li' ? li : list });
  assert.deepEqual(p.get('[RV.title, RV.author, RV.editing]'), ['Třetí', 'Jiný Autor', false]);
  p.run("RV.score = 'endorse'");
  await p.run('rvSave(false)');
  // Assert
  assert.deepEqual(p.server.rows.filter(r => r.book_id[0] === 'r').map(r => [r.book_id, r.title, r.author]), [['r:treti-jiny-autor', 'Třetí', 'Jiný Autor']]);
  assert.deepEqual(p.states(), ['✓ přečteno', 'další na řadě', '✓ přečteno', 'není v nabídce']);
  const [card, ...more] = p.readCards();
  assert.equal(more.length, 0);
  assert.match(card.replace(/\s+/g, ' '), /<ol class="vols"><li value="1">Díl a .*<li value="3">Třetí .*Zbývá přečíst: 2.*Díl b.*Čtvrtý/);
  assert.match(p.words(card), /Série · přečteno 2 z 4/);
});

const TICKS = { score: 'endorse', helped: ['momentum'], hurt: [], removed: ['padding'], added: { momentum: 2 } };
// Six rated books, so that there is an estimate.
const RATED = [...'abcdef'].map((key, i) => row('c:' + key, key, { score: i % 2 ? 'oppose' : 'endorse' }));
const SIX = { members: Object.fromEntries([...'abcdefgh'].map((k, i) => [k, i + 1])), markers: Object.fromEntries([...'abcdefgh'].map((k, i) => [k, i % 2 ? [2] : [5, 1]])) };

test('a rating from before the shelf gives the same estimates as one of the shelf book, and counts once', async () => {
  const estimates = async (id, was) => {
    const p = await page({ ...SIX, was, rows: [...RATED, row(id, 'G', TICKS)] });
    return p.get('({ est: D.books.map(b => b.taste && b.taste.points), scored: D.taste.scored.length, w: D.taste.fit.w, reads: D.read.rows.length, own: pageReview(D.byBook.g) })');
  };
  const now = await estimates('c:g', null), before = await estimates('r:kdysi', { g: 'kdysi' });
  assert.ok(now.est.some(x => x != null));
  assert.deepEqual(before, now);
  assert.equal(now.scored, 7);
});

test('the shelf book keeps a rating of its own beside an older one', async () => {
  const p = await page({ was: { a: 'kdysi' }, rows: [row('r:kdysi', 'Kdysi'), row('c:a', 'Díl a', { score: 'oppose' })] });
  assert.equal(p.run('pageReview(D.byBook.a).score'), 'oppose');
  assert.deepEqual(p.get('D.read.rows'), []);
});

test('a changed rating moves to the shelf id, the old one is deleted only after it is saved', async () => {
  const p = await page({ was: { a: 'kdysi' }, rows: [row('r:kdysi', 'Kdysi', { notes: 'Moje.' })] });
  p.run("rvOpen('a')");
  assert.deepEqual(p.get('[RV.editing, RV.notes, RV.score]'), [true, 'Moje.', 'recommend']);
  // Act: the save is refused
  p.server.refuse = act => act === 'upsert';
  p.run("RV.score = 'endorse'");
  await p.run('rvSave(false)');
  assert.deepEqual(p.ids(), ['r:kdysi']);
  assert.equal(p.run('pageReview(D.byBook.a).score'), 'recommend');
  // Act: only the deletion of the old one is refused
  p.server.refuse = act => act === 'delete';
  await p.run('rvSave(false)');
  assert.deepEqual(p.ids(), ['c:a', 'r:kdysi']);
  assert.equal(p.run('RV'), null);
  assert.equal(p.run('pageReview(D.byBook.a).score'), 'endorse');
  assert.match(p.run('toasts.at(-1)'), /je uložené/);
  // Act: the next change cleans up
  p.server.refuse = () => false;
  p.run("rvOpen('a'); RV.score = 'neutral'");
  await p.run('rvSave(false)');
  assert.deepEqual(p.ids(), ['c:a']);
  assert.deepEqual(p.server.log.slice(-2), ['upsert c:a', 'delete r:kdysi']);
});

test('a save never deletes an older rating with notes the reader was not shown', async () => {
  const change = async (id, given) => {
    const p = await page(given);
    p.run(`rvOpen('${id}'); RV.score = 'neutral'`);
    await p.run('rvSave(false)');
    return p.ids();
  };
  const both = notes => ({ was: { a: 'kdysi' }, rows: [row('r:kdysi', 'Kdysi', { notes }), row('c:a', 'Díl a')] });
  assert.deepEqual(await change('a', both('Moje.')), ['c:a', 'r:kdysi']);
  assert.deepEqual(await change('a', both('')), ['c:a']);
  const twice = { singles: [SLEPOTA], rows: [row('r:slepota-jose-saramago', 'Slepota', { notes: 'První.' }), row('r:ensaio-sobre-a-cegueira-jose-saramago', 'Slepota', { notes: 'Druhé.' })] };
  assert.deepEqual(await change('slepota', twice), ['c:slepota', 'r:ensaio-sobre-a-cegueira-jose-saramago']);
});

test('a second tap on the word opens the sheet when an older rating has notes', async () => {
  const p = await page({ was: { a: 'kdysi' }, rows: [row('r:kdysi', 'Kdysi', { notes: 'Moje.' }), row('c:a', 'Díl a')] });
  p.run('rvRoundNow()');
  await p.run("rvQuick('a', 'recommend')");
  assert.equal(p.run('RV.ref'), 'a');
  assert.deepEqual(p.ids(), ['c:a', 'r:kdysi']);
});

test('deleting asks first when an older rating has notes the sheet does not show', async () => {
  const p = await page({ was: { a: 'kdysi' }, rows: [row('r:kdysi', 'Kdysi', { notes: 'Moje.' }), row('c:a', 'Díl a')] });
  const press = async () => {
    p.run('document').dispatchEvent({ type: 'click', target: { closest: s => s === '[data-rv-delete]' ? {} : null } });
    await p.settle();
  };
  p.run("rvOpen('a')");
  await press();
  assert.deepEqual(p.ids(), ['c:a', 'r:kdysi']);
  assert.match(p.run('RV.msg'), /také starší, které tu nejsou vidět/);
  await press();
  assert.deepEqual(p.ids(), []);
});

test('a deleted rating does not come back from the older id', async () => {
  const p = await page({ was: { a: 'kdysi' }, rows: [row('r:kdysi', 'Kdysi'), row('c:a', 'Díl a')] });
  await p.run("rvStore('c:a', null)");
  assert.deepEqual(p.ids(), []);
  assert.equal(p.run('pageReview(D.byBook.a)'), null);
});

const SLEPOTA = { key: 'slepota', czTitle: 'Slepota', title: 'Ensaio sobre a cegueira', author: 'José Saramago' };
test('a single novel added by hand counts as the shelf book by its Czech and by its original title', async () => {
  for (const id of ['r:slepota-jose-saramago', 'r:ensaio-sobre-a-cegueira-jose-saramago']) {
    const p = await page({ singles: [SLEPOTA], rows: [row(id, 'Slepota')] });
    assert.equal(p.run('pageReview(D.byBook.slepota).score'), 'recommend', id);
    assert.deepEqual(p.get('D.read.rows'), []);
    p.run("rvOpen('slepota'); RV.score = 'neutral'");
    await p.run('rvSave(false)');
    assert.deepEqual(p.ids(), ['c:slepota']);
  }
});

test('a rating by hand that fits two books, none, a volume or a book read before stays as it is', async () => {
  const twins = [SLEPOTA, { ...SLEPOTA, key: 'slepota-2', title: 'Blindness' }], stays = async (id, given) => {
    const p = await page({ ...given, rows: [row(id, 'Slepota')] });
    assert.deepEqual(p.get('D.read.rows.map(r => r.key)'), [id.slice(2)], id);
    assert.ok(p.run('D.books.every(b => !pageReview(b))'));
  };
  await stays('r:slepota-jose-saramago', { singles: twins });
  await stays('r:slepota-nekdo-jiny', { singles: [SLEPOTA] });
  await stays('r:slepota-jose-saramago', { singles: [SLEPOTA], others: [volume('slepota-jose-saramago', 3, 'Slepota')] });
  await stays('r:slepota-jose-saramago', { singles: [SLEPOTA], known: ['slepota-jose-saramago'] });
});

test('the ids of the shelf are worked out only for a rating that needs them', async () => {
  assert.equal((await page({ singles: [SLEPOTA], rows: [row('c:a', 'A')] })).run('D.slugs'), undefined);
  assert.equal((await page({ others: [volume('c', 3, 'C')], rows: [row('r:c', 'C')], was: { a: 'kdysi' } })).get('D.readSeriesOf').c, 'cyklus');
});
