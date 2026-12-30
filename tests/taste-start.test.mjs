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

const MARKERS = [{ id: 'discovery', label: 'discovery', kind: 'graded', prior: 0 }, { id: 'bleakness', label: 'bleakness', kind: 'graded', prior: 0 },
  { id: 'detective-plot', label: 'detective', topic: 'detektivky', kind: 'veto' }];
const [GOOD, BAD, TOPIC] = [2, 5, 8];

// Ten books of each of two genres, a genre of three, six for young adults, six for children, and a series of three volumes.
// The first of a genre is held most; the last is not in popular.json. Every other book has the liked trait.
const some = (n, name, genre, audience, most) => [...Array(n).keys()].map(i => ({ key: `${name}-${i}`, genre, audience, held: i === n - 1 ? undefined : most - i,
  markers: [i % 2 ? BAD : GOOD, ...(name === 'fantasy' && i === 1 ? [TOPIC] : [])] }));
const BOOKS = [...some(10, 'fantasy', 'fantasy', 'adult', 90), ...some(10, 'sf', 'sf', 'adult', 80), ...some(3, 'thriller', 'thriller', 'adult', 99),
  ...some(6, 'ya', 'fantasy', 'ya', 95), ...some(6, 'dite', 'sf', 'childrens', 94),
  ...[60, 70, 71].map((held, i) => ({ key: 'dil-' + (i + 1), genre: 'sf', audience: 'adult', held, markers: [GOOD] }))];
const RATED = [...Array(70).keys()].map(i => ({ key: 'r' + i, markers: [i % 2 ? BAD : GOOD] }));
const column = (rows, field) => rows.map(b => b[field] ?? null);
const DATA = {
  'list.json': {
    books: { key: column(BOOKS, 'key'), czTitle: column(BOOKS, 'key'), author: BOOKS.map(b => 'Autor ' + b.key), genre: column(BOOKS, 'genre'),
      audience: column(BOOKS, 'audience'), markers: column(BOOKS, 'markers') },
    read: { key: column(RATED, 'key'), markers: column(RATED, 'markers') }, tags: [], dates: [], ttl: {}, markers: MARKERS,
    series: { id: ['cyklus'], kind: ['series'], name: ['Cyklus'], members: [[['dil-1', 1], ['dil-2', 2], ['dil-3', 3]]], read: [[]] },
  },
  'popular.json': Object.fromEntries(BOOKS.filter(b => b.held).map(b => [b.key, b.held])),
  'libraries.json': { at: '2026-12-30', libraries: [{ code: 'velka', name: 'Velká', town: 'A', region: 'A', public: true }, { code: 'mala', name: 'Malá', town: 'B', region: 'A', public: true }], missed: BOOKS.filter(b => !b.held).map(b => b.key) },
  'ebooks.json': { 'fantasy-0': 'e.1' }, 'search.json': {}, 'volumes.json': {},
  'held/velka.json': BOOKS.map(b => b.key).filter(k => k !== 'fantasy-0' && k !== 'dil-1'), 'held/mala.json': ['fantasy-1', 'fantasy-2', 'fantasy-3', 'sf-1'],
};
const row = (id, score) => ({ user_id: 'eva', book_id: id, title: id.slice(2), author: 'A', score, notes: '', helped: [], hurt: [], removed: [], added: {} });
const ratings = n => RATED.slice(0, n).map((b, i) => row('r:' + b.key, i % 2 ? 'oppose' : 'endorse'));

/** The page at Tipy, for a reader with `rows` signed in, or signed out without them. */
async function page({ rows = null, hidden = [], library = null, data = DATA, accounts = true, kept = {}, connect = true } = {}) {
  const saved = new Map(Object.entries({ ...(accounts && { 'bookshelf.accounts': '1' }), ...(library && { 'bookshelf.library': library }), ...kept }));
  const listeners = {}, els = { view: { innerHTML: '', querySelectorAll: () => [] }, count: {} };
  const server = { rows, profile: { library, hidden_topics: hidden } };
  for (const id of ['q', 'form', 'audience', 'origin', 'kind']) els[id] = { value: '', addEventListener() {} };
  for (const id of ['showblocked', 'getmine', 'getloan', 'getebook']) els[id] = { checked: id === 'getmine', addEventListener() {} };
  els.sort = { value: 'mid', addEventListener() {}, focus() {}, options: ['mid', 'high', 'low', 'title', 'author'].map(value => ({ value, textContent: '', disabled: false })) };
  const from = table => {
    let act = 'select', sent = null;
    const answer = () => {
      if (table === 'profiles') return { data: Object.assign(server.profile, sent), error: null };
      if (act === 'upsert') server.rows = [...server.rows.filter(r => r.book_id !== sent.book_id), sent];
      return { data: act === 'upsert' ? sent : table === 'reviews' ? plain(server.rows) : [], error: null, count: table === 'reviews' ? server.rows.length : 0 };
    };
    const chain = { select: () => chain, order: () => chain, range: () => chain, single: () => chain, eq: () => chain, match: () => chain,
      maybeSingle: () => Promise.resolve({ data: plain(server.profile), error: null }), upsert: r => { act = 'upsert'; sent = plain(r); return chain; },
      then: (ok, bad) => Promise.resolve(answer()).then(ok, bad) };
    return chain;
  };
  const document = new Proxy({}, { set: () => true, get: (_, key) => ({
    addEventListener: (type, fn) => (listeners[type] ||= []).push(fn), dispatchEvent() {}, querySelectorAll: () => [], getElementById: id => els[id] || anything(),
  })[key] || anything() });
  const scope = vm.createContext({
    document, navigator: { userAgent: '' }, location: { hostname: 'x', hash: '', href: 'https://x/' }, history: anything(), matchMedia: () => ({ matches: false, addEventListener() {} }),
    localStorage: { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, String(v)) }, sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    addEventListener() {}, scrollTo() {}, setTimeout() {}, clearTimeout() {}, scrollY: 0, innerHeight: 800, CSS: { escape: s => s }, console: { error: e => errors.push(e) },
    IntersectionObserver: class { observe() {} unobserve() {} }, ResizeObserver: class { observe() {} disconnect() {} }, Event, CustomEvent, URL, TextEncoder, TextDecoder, AbortSignal,
    fetch: async path => {
      if (path === 'data/manifest.json') return { ok: true, status: 200, json: async () => Object.fromEntries(Object.keys(data).map(n => [n, n])) };
      if (path === 'book-reviews.json') return { ok: true, status: 200, json: async () => ({ reviews: {} }) };
      const found = data[path.replace('data/', '')];
      return found ? { ok: true, status: 200, json: async () => plain(found) } : { ok: false, status: 404 };
    },
  });
  for (const name of files) vm.runInContext(read(name), scope, { filename: name });
  const run = code => vm.runInContext(code, scope), settle = () => new Promise(resolve => setTimeout(resolve, 20));
  scope.server = { from, auth: { getSession: async () => ({ data: { session: rows && { user: { id: 'eva', email: 'eva@example.com', user_metadata: {} } } }, error: null }) } };
  run('markClips = growList = markMore = fillFacets = () => {}; renderTerms = renderNotices = () => {}; accountShow = accountDraw = () => {}');
  // Not the start of account.js, which would open the real sign-in.
  if (accounts) run('readerOn(rvReader)');
  run('readerOn(libraryChanged); libraryLoad()');
  await run('load()');
  const p = { run, els, server, saved, settle, get: code => plain(run(code)), html: () => els.view.innerHTML,
    draw: async () => { run('render()'); await settle(); return els.view.innerHTML; },
    connect: async () => { await run('readerConnect(Promise.resolve(server))'); await settle(); },
    click: dataset => (listeners.click || []).forEach(fn => fn({ target: { closest: s => Object.keys(dataset).some(k => s === `[data-${k.replace(/[A-Z]/g, c => '-' + c.toLowerCase())}]`) ? { dataset } : null } })),
    rows: () => els.view.innerHTML.split('<section class="startrow"').slice(1).map(s => [/aria-label="([^"]+)"/.exec(s)[1], [...s.matchAll(/<article[^>]*data-key="([^"]+)"/g)].map(m => m[1])]),
    cards: () => [...els.view.innerHTML.matchAll(/<article[^>]*data-key="([^"]+)"/g)].map(m => m[1]) };
  if (accounts && connect) await p.connect();
  await p.draw();
  return p;
}
const names = (name, from, to) => Array.from({ length: to - from + 1 }, (_, i) => `${name}-${from + i}`);

test('none or four ratings show the starter rows, five and seventy the personal tips', async () => {
  for (const n of [0, 4, 5, 70]) {
    // Arrange / Act
    const p = await page({ rows: ratings(n) }), personal = n >= 5;
    // Assert
    assert.equal(p.rows().length > 0, !personal, `${n} ratings`);
    assert.equal(p.run('D.books.some(b => b.est)'), personal, `${n} ratings`);
    assert.equal(p.run('D.taste.fit ? D.taste.fit.n : 0'), n);
    if (!personal) continue;
    const order = p.get("D.books.map(b => [b.key, b.mid])"), mid = Object.fromEntries(order);
    const single = p.cards().filter(k => !k.startsWith('series:')).map(k => mid[k]);
    assert.deepEqual(single, single.slice().sort((a, b) => b - a));
    assert.ok(mid['sf-0'] > mid['sf-1'], `${mid['sf-0']} ${mid['sf-1']}`);
  }
});

test('the fifth rating replaces the rows by tips', async () => {
  const p = await page({ rows: ratings(4) });
  assert.ok(p.rows().length);
  await p.run("rvStore('c:sf-0', { title: 'sf-0', author: 'A', score: 'endorse' })");
  assert.equal(p.rows().length, 0);
  assert.ok(p.cards().length > 10);
  assert.deepEqual([p.els.sort.options[0].textContent, p.els.sort.options[1].disabled], ['Podle odhadu', false]);
});

test('each category has one row of the most widely held books, and a book stands in one only', async () => {
  const p = await page(), rows = Object.fromEntries(p.rows()), all = Object.values(rows).flat();
  assert.deepEqual(rows, { Fantasy: names('fantasy', 0, 7), 'Sci-fi': names('sf', 0, 7), 'Pro mládež': names('ya', 0, 4), 'Pro děti': names('dite', 0, 4) });
  assert.equal(new Set(all).size, all.length);
  assert.match(p.html(), /<h2 class="grouphead">Nejčastěji v knihovnách<\/h2>/);
  assert.match(p.html(), /data-rv-round/);
});

test('a series stands once, by its first volume', async () => {
  const popular = { ...DATA['popular.json'], 'dil-1': 100 }, p = await page({ data: { ...DATA, 'popular.json': popular } });
  const rows = Object.fromEntries(p.rows());
  assert.deepEqual(rows['Sci-fi'], ['series:cyklus', ...names('sf', 0, 6)]);
});

test('rated and hidden books are not in the rows, also below five ratings', async () => {
  const p = await page({ rows: [row('c:fantasy-0', 'endorse'), row('c:sf-2', null)], hidden: ['consent:2026-12-30', 'detective-plot'] });
  const rows = Object.fromEntries(p.rows());
  assert.deepEqual(rows.Fantasy, names('fantasy', 2, 8));
  assert.deepEqual(rows['Sci-fi'], ['sf-0', 'sf-1', ...names('sf', 3, 8)]);
  assert.match(p.html(), /počítáme 1 z 5/);
});

test('with a library the rows hold only what it has in print, and a row of fewer than four goes', async () => {
  const big = Object.fromEntries((await page({ library: 'velka' })).rows());
  assert.deepEqual(big.Fantasy, names('fantasy', 1, 8));
  assert.equal(Object.values(big).flat().includes('series:cyklus'), false);
  const small = await page({ library: 'mala' });
  assert.deepEqual(small.rows(), []);
  assert.deepEqual(small.cards(), ['fantasy-1', 'sf-1', 'fantasy-2', 'fantasy-3']);
});

test('a reader without ratings who sorts or filters sees every book', async () => {
  const p = await page(), all = BOOKS.length - 2;
  p.els.sort.value = 'title';
  await p.draw();
  assert.equal(p.cards().length, all);
  p.els.sort.value = 'mid';
  p.els.kind.value = 'single';
  await p.draw();
  // The genres take turns, and the books nobody could look up come last.
  assert.deepEqual(p.cards().slice(0, 4), ['thriller-0', 'ya-0', 'dite-0', 'thriller-1']);
  assert.deepEqual(p.cards().slice(-5).sort(), ['dite-5', 'fantasy-9', 'sf-9', 'thriller-2', 'ya-5']);
  assert.equal(p.cards().length, all - 1);
  assert.deepEqual([p.els.sort.options[0].textContent, p.els.sort.options[1].disabled, p.els.sort.options[3].disabled], ['Podle počtu knihoven', true, false]);
});

test('"Ukázat všechny" opens the list with the filter of its row', async () => {
  const p = await page();
  p.click({ startAll: 'g:sf' });
  assert.deepEqual(p.get('state.terms'), [['g:sf']]);
  assert.deepEqual(p.cards().slice(0, 3), ['dite-0', 'dite-1', 'dite-2']);
  assert.equal(p.cards().length, 17);
  p.run('state.terms = []');
  p.click({ startAll: 'ya' });
  assert.deepEqual([p.els.audience.value, p.cards().length], ['ya', 6]);
});

test('a hidden topic takes a book out of the list also without an estimate, and a search by words still finds it, marked', async () => {
  const p = await page({ rows: [], hidden: ['detective-plot'] });
  p.els.sort.value = 'title';
  await p.draw();
  assert.equal(p.cards().includes('fantasy-1'), false);
  p.els.q.value = 'fantasy-1';
  await p.draw();
  assert.deepEqual(p.cards(), ['fantasy-1']);
  assert.match(p.html(), /skryto podle vás · detektivky/);
  assert.match(p.html(), /skrýváte téma <b>detektivky</);
  p.els.q.value = '';
  await p.run('readerSetHidden([])');
  assert.equal(p.cards().includes('fantasy-1'), true);
});

test('a choice of a topic keeps the consent, and nothing is saved without it', async () => {
  const p = await page({ rows: [], hidden: ['consent:2026-12-30', 'other'] }), choose = checked => {
    p.run(`globalThis.one = { value: 'detective-plot', checked: ${checked}, focus() {} }`);
    return p.run('topicsSet(one)');
  };
  await choose(true);
  assert.deepEqual(p.server.profile.hidden_topics, ['consent:2026-12-30', 'other', 'detective-plot']);
  assert.equal(p.run("D.byBook['fantasy-1'].blocked"), 'detektivky');
  await choose(false);
  assert.deepEqual(p.server.profile.hidden_topics, ['consent:2026-12-30', 'other']);
  assert.equal(p.run("D.byBook['fantasy-1'].blocked"), null);
  p.run('topicsConsent = async () => false');
  await choose(true);
  assert.deepEqual(p.server.profile.hidden_topics, ['consent:2026-12-30', 'other']);
});

test('a reason speaks of the books of the reader, without points', async () => {
  const p = await page({ rows: ratings(70) }), words = key => p.run(`tasteBlock(D.byBook['${key}'])`).replace(/\s+/g, ' ');
  assert.match(words('sf-0'), /Objevování z nutnosti, stejně jako u knihy <b>r\d+<\/b>\. Tu jste označili za skvělou\./);
  assert.match(words('sf-1'), /class="against">Trvalá bezútěšnost, stejně jako u knihy <b>r\d+<\/b>\. Ta vám nesedla\./);
  assert.doesNotMatch(words('sf-0') + words('sf-1'), /\d\/3|základ|class="v /);
});

test('an estimate shown beside a rating does not repeat why the book does not count', async () => {
  const p = await page({ rows: [...ratings(8), row('r:cizi', 'endorse'), row('c:fantasy-1', 'endorse')], hidden: ['detective-plot'] });
  p.run("D.taste.scored.forEach(r => D.taste.guesses.set(r.id, tasteWithout(D.taste.model, D.taste.scored, r.id)))");
  const card = id => p.run(`readCard(D.read.rows.concat(D.books.filter(pageReview).map(pageReadRow)).find(r => readId(r) === '${id}'), true)`);
  assert.match(card('r:cizi'), /víme o ní málo/);
  assert.doesNotMatch(card('r:cizi'), /víme příliš málo/);
  assert.equal(card('c:fantasy-1').match(/skrýváte téma/g).length, 1);
  assert.match(card('r:r0'), /Odhad: /);
});

test('a reader whose ratings are still on their way is not shown the rows', async () => {
  const p = await page({ rows: ratings(6), connect: false, kept: { 'bookshelf.libraryfrom': 'account' } });
  assert.deepEqual(p.rows(), []);
  assert.match(p.html(), /Načítáme vaše hodnocení/);
  await p.connect();
  assert.ok(p.cards().length > 10);
});

test('when the account cannot be opened, Tipy says so and leaves out every topic, also after another try', async () => {
  // Arrange
  const p = await page({ rows: ratings(6), hidden: ['consent:2026-12-30', 'detective-plot'], connect: false, kept: { 'bookshelf.libraryfrom': 'account' } });
  const fail = async () => { await p.run("readerConnect(Promise.reject(new Error('x'))).catch(() => {})"); await p.settle(); };
  const faulty = () => {
    assert.match(p.html(), /Účet se nepodařilo načíst/);
    assert.match(p.html(), /data-rv-retry/);
    assert.doesNotMatch(p.html(), /data-rv-round|Načítáme/);
    assert.deepEqual(Object.fromEntries(p.rows()).Fantasy, ['fantasy-0', ...names('fantasy', 2, 8)]);
  };
  // Act / Assert
  await fail();
  faulty();
  p.run('rvKnown = false');
  assert.match(await p.draw(), /Načítáme vaše hodnocení/);
  await fail();
  faulty();
  p.els.q.value = 'fantasy-1';
  assert.match(await p.draw(), /Účet se nepodařilo načíst/);
  assert.doesNotMatch(p.html(), /skryto podle vás|skrýváte téma/);
  p.els.q.value = '';
  await p.connect();
  assert.doesNotMatch(p.html(), /Účet se nepodařilo načíst/);
  assert.equal(p.rows().length, 0);
  assert.ok(p.cards().length > 10);
});

test('a chosen sort by the estimate stays chosen under the name of the order it has without one', async () => {
  const p = await page(), sorts = () => p.els.sort.options.slice(0, 3).map(o => [o.textContent, o.disabled]);
  p.els.sort.value = 'high';
  await p.draw();
  assert.deepEqual(sorts(), [['Podle odhadu', true], ['Podle počtu knihoven', false], ['Od nejjistějších', true]]);
  p.run('sortNames(false)');
  assert.deepEqual(sorts(), [['Podle odhadu', false], ['Od nejlepší možnosti', false], ['Od nejjistějších', false]]);
});

test('a choice of a topic builds on what the account holds now', async () => {
  // Arrange
  const p = await page({ rows: [], hidden: ['consent:2026-12-01', 'other'] });
  p.run("topicsConsent = async () => topicsAgreed(); globalThis.one = { value: 'detective-plot', checked: true, focus() {} }");
  // Act / Assert: another tab hid a topic
  p.server.profile.hidden_topics = ['consent:2026-12-01', 'other', 'third'];
  await p.run('topicsSet(one)');
  assert.deepEqual(p.server.profile.hidden_topics, ['consent:2026-12-01', 'other', 'third', 'detective-plot']);
  // Act / Assert: the consent was taken back on another device
  p.server.profile.hidden_topics = [];
  await p.run('one.checked = true, topicsSet(one)');
  assert.deepEqual(p.server.profile.hidden_topics, []);
  assert.deepEqual(p.get('Reader.hidden'), []);
});

test('the choices of topics come without the panel being opened again, and a failure is said', async () => {
  const p = await page({ rows: [] });
  p.els.topics = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
  const loading = p.run('topicsLoad()');
  assert.match(p.els.topics.innerHTML, /Témata se načítají/);
  await loading;
  assert.match(p.els.topics.innerHTML, /value="detective-plot"> Detektivky</);
  p.run("topicsList = null; dataFile = async () => { throw new Error('x'); }");
  await p.run('topicsLoad()');
  assert.match(p.els.topics.innerHTML, /nepodařilo načíst/);
  assert.equal(errors.splice(0).length, 1);
});

test('without the number of libraries the whole list shows', async () => {
  const { 'popular.json': gone, ...data } = DATA, p = await page({ data });
  assert.equal(errors.splice(0).length, 1);
  assert.deepEqual(p.rows(), []);
  assert.equal(p.cards().length, BOOKS.length - 2);
});

test('with accounts off there are no rows, and a topic blocks for everyone', async () => {
  const p = await page({ accounts: false });
  assert.deepEqual(p.rows(), []);
  assert.equal(p.cards().length, BOOKS.length - 3);
  assert.match(p.run("D.byBook['fantasy-1'].blocked"), /^detektivka$/);
});

test('list.json names the topics', () => {
  assert.match(read('tools/site_parts/books.py'), /"markers": \[\{f: m\[f\] for f in \([^)]*"topic"/);
  for (const m of JSON.parse(read('book-markers.json')).markers) assert.equal(!!m.topic, m.kind === 'veto', m.id);
});
