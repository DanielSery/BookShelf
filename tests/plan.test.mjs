import { afterEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const files = [...read('index.html').matchAll(/<script src="([^"?]+)[^"]*"><\/script>/g)].map(m => m[1]).filter(name => name !== 'app.js');
const plain = value => JSON.parse(JSON.stringify(value));

const EVA = { id: 'eva', email: 'eva@example.com', user_metadata: {} };
const OFFLINE = { code: '', message: 'TypeError: Failed to fetch' };
const BOOKS = [['duna', 'Duna'], ['hobit', 'Hobit'], ['babicka', 'Babička'], ['nadace', 'Nadace'], ['nadace-2', 'Nadace a říše'], ['nadace-3', 'Druhá nadace']];
const LIST = {
  books: { key: BOOKS.map(b => b[0]), czTitle: BOOKS.map(b => b[1]), author: BOOKS.map(() => 'Autor') },
  read: { key: [] }, tags: [], dates: [], ttl: {}, markers: [],
  series: { id: ['nadace'], kind: ['series'], name: ['Nadace'], members: [[['nadace', 1], ['nadace-2', 2], ['nadace-3', 3]]], read: [[]] },
};
const SITE = { 'data/manifest.json': { 'list.json': 'list.json' }, 'data/list.json': LIST, 'book-reviews.json': { reviews: {} } };

// Stands in for the DOM: any read, write or call on it succeeds.
const anything = () => new Proxy(function () {}, {
  get: (_, key) => key === Symbol.toPrimitive ? () => '' : key === Symbol.iterator ? [][Symbol.iterator] : key === 'then' ? undefined : anything(),
  set: () => true,
  apply: () => anything(),
});

// store.js only logs an error of a listener, so that a confirmed save does not look failed.
const errors = [];
afterEach(() => assert.deepEqual(errors.splice(0), []));

// Stands in for supabase-js with the tables of one reader in memory. fails: the error of a table that refuses changes.
function fakeServer(plan) {
  const server = { fails: {}, plan, reviews: {}, user: EVA };
  server.auth = { getSession: async () => ({ data: { session: server.user && { user: server.user } }, error: null }) };
  server.from = table => {
    let row = null, gone = null;
    const answer = async () => {
      const rows = server[table] || {};
      if (!row && !gone) return { data: plain(Object.values(rows)), error: null, count: Object.keys(rows).length };
      if (server.fails[table]) return { data: null, error: server.fails[table] };
      if (gone) delete rows[gone];
      else rows[row.book_id] = { ...rows[row.book_id], ...row };
      return { data: row && plain(rows[row.book_id]), error: null };
    };
    const chain = {
      select: () => chain, order: () => chain, range: () => chain, single: () => chain, eq: () => chain,
      maybeSingle: async () => ({ data: null, error: null }),
      upsert: r => { row = plain(r); return chain; }, delete: () => chain, match: key => { gone = key.book_id; return chain; },
      then: (ok, bad) => answer().then(ok, bad),
    };
    return chain;
  };
  return server;
}

/** The page of a signed-in reader. plan: { shelf key: [state, position, due] }. */
async function page(plan = {}, { accounts = true, connect = true } = {}) {
  const rows = Object.fromEntries(Object.entries(plan).map(([key, [state, position, due = null]]) =>
    ['c:' + key, { user_id: 'eva', book_id: 'c:' + key, state, position, due, added_at: '2026-12-01T00:00:00Z' }]));
  const server = fakeServer(rows), saved = new Map(accounts ? [['bookshelf.accounts', '1']] : []), listeners = {}, fields = {}, timers = [];
  const focus = { on: { dataset: {}, matches: () => false } };
  const document = new Proxy({}, {
    get: (_, key) => key === 'activeElement' ? focus.on : ({
      addEventListener: (type, fn) => (listeners[type] ||= []).push(fn),
      dispatchEvent: e => { (listeners[e.type] || []).forEach(fn => fn(e)); },
      getElementById: id => fields[id] ||= ['q', 'minscore', 'form', 'audience', 'origin', 'kind', 'sort'].includes(id) ? { value: '', addEventListener() {} } : anything(),
    })[key] || anything(),
    set: () => true,
  });
  const scope = vm.createContext({
    document, server, navigator: { userAgent: '' }, location: { hostname: 'x', hash: '', href: 'https://x/' }, history: anything(), matchMedia: anything(),
    localStorage: { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, String(v)) },
    sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    addEventListener() {}, scrollTo() {}, setTimeout: fn => timers.push(fn), clearTimeout() {}, CSS: { escape: s => s }, console: { error: e => errors.push(e) },
    IntersectionObserver: class { observe() {} }, Event, CustomEvent, URL, TextEncoder, TextDecoder, AbortSignal,
    fetch: async path => path in SITE ? { ok: true, status: 200, json: async () => plain(SITE[path]) } : { ok: false, status: 404 },
  });
  for (const name of files) vm.runInContext(read(name), scope, { filename: name });
  const run = code => vm.runInContext(code, scope), settle = async () => { for (let i = 0; i < 50; i++) await new Promise(setImmediate); };
  run('var toasts = []; rvToast = text => toasts.push(text); fillAccess = fillFacets = render = () => {}; libraryLoad = accountStart = () => {}');
  // The start of review.js and of the plan; account.js would open the real sign-in.
  run("rvKnown = false; if (ACCOUNTS) readerOn(rvReader)");
  await run('load()');
  if (connect) await run('readerConnect(Promise.resolve(server))');
  const press = async (...acts) => {
    for (const plan of acts) {
      const b = { dataset: { plan }, hasAttribute: () => false, closest: s => s === 'button' || s === 'button[data-plan]' ? b : null };
      listeners.click.forEach(fn => fn({ target: b }));
    }
    await settle();
  };
  const order = state => plain(run(`planRows(${state ? `'${state}'` : ''}).map(r => r.id.slice(2))`));
  return { run, settle, press, order, server, listeners, focus, timers, get: code => plain(run(code)) };
}

test('a position lies between its neighbours, also at the ends and in an empty plan', async () => {
  const { run } = await page();
  assert.equal(run('planBetween(undefined, undefined)'), 1);
  assert.equal(run('planBetween(undefined, 1)'), 0);
  assert.equal(run('planBetween(4, undefined)'), 5);
  assert.equal(run('planBetween(1, 2)'), 1.5);
  assert.equal(run('planBetween(2, 2)'), null);
  assert.equal(run('planBetween(1, 1 + Number.EPSILON)'), null);
});

test('one book is saved for a move, and all of them when no number is left between two', async () => {
  const { get } = await page(), rows = list => JSON.stringify(list.map(([id, position]) => ({ id, position })));
  assert.deepEqual(get(`planMoves(${rows([['a', 1], ['b', 2], ['c', 3]])}, 'c', 1)`), [['c', 1.5]]);
  assert.deepEqual(get(`planMoves(${rows([['a', 1], ['b', 2], ['c', 3]])}, 'a', 2)`), [['a', 4]]);
  assert.deepEqual(get(`planMoves(${rows([['a', 1], ['b', 1], ['c', 5]])}, 'c', 1)`), [['c', 2], ['b', 3]]);
});

test('books are added at the end and moved by one, twice for two quick taps', async () => {
  const p = await page({ duna: ['reading', 7] });
  await p.press('add|hobit', 'add|babicka');
  assert.deepEqual(p.order('want'), ['hobit', 'babicka']);
  assert.ok(p.server.plan['c:hobit'].position > 7);
  await p.press('add|series:nadace');
  await p.press('up|c:nadace', 'up|c:nadace');
  assert.deepEqual(p.order('want'), ['nadace', 'hobit', 'babicka']);
  await p.press('down|c:nadace', 'up|c:hobit', 'down|c:babicka');
  assert.deepEqual(p.order('want'), ['hobit', 'nadace', 'babicka']);
});

test('a second tap at once does not take the book out again, a later one does', async () => {
  const p = await page();
  await p.press('add|hobit', 'add|hobit');
  assert.deepEqual(p.order(), ['hobit']);
  await p.press('out|hobit');
  assert.deepEqual(p.order(), []);
});

test('a tap made while the account loads never takes a planned book out', async () => {
  const p = await page({ hobit: ['want', 3] }, { connect: false });
  assert.match(p.run("planSlotHtml('hobit')"), /data-plan="add\|hobit" aria-label="Chci číst, přidat do plánu">.*Chci číst</);
  const connecting = p.run('readerConnect(Promise.resolve(server))');
  await p.press('add|hobit');
  await connecting;
  assert.equal(p.server.plan['c:hobit'].position, 3);
  assert.match(p.run('toasts.at(-1)'), /v plánu už je/);
  assert.match(p.run("planSlotHtml('hobit')"), /class="rvopen planadd planned" data-plan="out\|hobit" aria-label="V plánu, odebrat z plánu">.*V plánu</);
  assert.doesNotMatch(p.run("planSlotHtml('hobit')"), /aria-pressed/);
});

test('the plan is not drawn under a drag, a press or a date being typed, and once after it', async () => {
  const p = await page({ duna: ['reading', 1], hobit: ['want', 2] }), drawn = () => p.run('drawn');
  p.run("state.view = 'plan'; var drawn = 0; render = () => { drawn++; }; readerOn(planDraw)");
  p.focus.on = { dataset: { planDue: 'c:duna' }, matches: s => s === '[data-plan-due]' };
  await p.run("planRun(() => planPatch('c:duna', { due: '2027-01-22' }))");
  assert.equal(drawn(), 0);
  p.focus.on = { dataset: {}, matches: () => false };
  p.run('PLAN.dragging = true; planCatchUp()');
  assert.equal(drawn(), 0);
  p.run('PLAN.dragging = false');
  p.listeners.pointerdown.forEach(fn => fn({ button: 0, target: { closest: () => null } }));
  p.run('planCatchUp()');
  assert.equal(drawn(), 0);
  p.listeners.pointerup.forEach(fn => fn({}));
  p.timers.at(-1)();
  p.run('planCatchUp()');
  assert.equal(drawn(), 1);
});

test('a drag ends when another drawing of the page takes its row away', async () => {
  const p = await page({ duna: ['want', 1], hobit: ['want', 2] }), frames = [];
  p.run('var drawn = 0; render = () => { drawn++; }; state.view = "plan"');
  p.run('globalThis').requestAnimationFrame = fn => frames.push(fn);
  const row = { isConnected: true, parentElement: {}, style: {}, classList: { add() {}, remove() {} }, getBoundingClientRect: () => ({ top: 0, height: 40 }),
    setPointerCapture() {}, addEventListener() {} };
  p.listeners.pointerdown.forEach(fn => fn({ button: 0, clientY: 10, preventDefault() {}, target: { closest: () => row } }));
  assert.equal(p.run('PLAN.dragging'), true);
  row.isConnected = false;
  frames.shift()();
  p.listeners.pointerup.forEach(fn => fn({}));
  p.timers.at(-1)();
  p.run('planDraw()');
  assert.equal(p.run('drawn'), 1);
});

test('a dropped book stands beside its neighbour also when the filter hides others', async () => {
  const p = await page({ duna: ['want', 1], hobit: ['want', 2], babicka: ['want', 3], nadace: ['want', 4] });
  await p.run("planRun(() => planPlace('c:nadace', { under: 'c:hobit' }))");
  assert.deepEqual(p.order(), ['duna', 'nadace', 'hobit', 'babicka']);
  await p.run("planRun(() => planPlace('c:duna', { over: 'c:hobit' }))");
  assert.deepEqual(p.order(), ['nadace', 'hobit', 'duna', 'babicka']);
});

test('a book is started and put back without losing its place, and only the return date goes', async () => {
  const p = await page({ duna: ['want', 1], hobit: ['want', 2] });
  await p.press('start|c:duna');
  assert.deepEqual([p.order('reading'), p.order('want')], [['duna'], ['hobit']]);
  await p.run("planRun(() => planPatch('c:duna', { due: '2027-01-22' }))");
  assert.equal(p.server.plan['c:duna'].due, '2027-01-22');
  await p.press('back|c:duna');
  assert.deepEqual(p.order('want'), ['duna', 'hobit']);
  assert.equal(p.server.plan['c:duna'].due, null);
});

test('a finished book leaves the plan once the rating is saved, not when saving it fails', async () => {
  const p = await page({ duna: ['reading', 1], hobit: ['want', 2] });
  await p.press('finish|c:duna');
  assert.equal(p.run('RV.id'), 'c:duna');
  assert.deepEqual(p.order(), ['duna', 'hobit']);
  p.server.fails.reviews = OFFLINE;
  p.run("RV.score = 'endorse'");
  await p.run('rvSave(false)');
  await p.settle();
  assert.deepEqual([p.order(), Object.keys(p.server.plan)], [['duna', 'hobit'], ['c:duna', 'c:hobit']]);
  delete p.server.fails.reviews;
  await p.run('rvSave(false)');
  await p.settle();
  assert.deepEqual([p.order(), Object.keys(p.server.plan)], [['hobit'], ['c:hobit']]);
});

test('when only the plan cannot be saved, the reader is told that the rating was', async () => {
  const p = await page({ duna: ['reading', 1] });
  p.server.fails.plan = OFFLINE;
  await p.run("rvStore('c:duna', { title: 'Duna', score: 'endorse' })");
  await p.settle();
  assert.deepEqual(p.order(), ['duna']);
  assert.match(p.run('toasts.at(-1)'), /^Hodnocení je uložené, ale kniha zůstala v plánu\./);
});

test('a deleted rating changes nothing in the plan', async () => {
  const p = await page({ duna: ['reading', 1] });
  await p.run("rvStore('c:duna', null)");
  await p.settle();
  assert.deepEqual(p.order(), ['duna']);
});

test('a series adds its next unread volume, and the one after takes the place of a finished one', async () => {
  const p = await page({ hobit: ['want', 1] });
  await p.press('add|series:nadace', 'add|babicka');
  assert.deepEqual(p.order(), ['hobit', 'nadace', 'babicka']);
  await p.run("rvStore('c:nadace', { title: 'Nadace', score: 'recommend' })");
  await p.settle();
  assert.deepEqual(p.order(), ['hobit', 'nadace-2', 'babicka']);
  assert.equal(p.run("planSlotId('series:nadace')"), 'c:nadace-2');
  await p.run("rvStore('c:nadace-2', { title: 'Nadace a říše', score: null })");
  await p.settle();
  assert.deepEqual(p.order(), ['hobit', 'babicka']);
});

test('a next volume that is planned already keeps its place, and no later one is added', async () => {
  const p = await page({ nadace: ['reading', 1], hobit: ['want', 2], 'nadace-2': ['want', 3] });
  await p.run("rvStore('c:nadace', { title: 'Nadace', score: 'recommend' })");
  await p.settle();
  assert.deepEqual(p.order(), ['hobit', 'nadace-2']);
});

test('the return date is Czech and marked when it is near or past', async () => {
  const { run } = await page(), note = days => {
    const d = new Date();
    d.setDate(d.getDate() + days);
    return run(`planDueNote('${d.toLocaleDateString('sv')}')`).replace(/\s/g, ' ');
  };
  assert.match(run("planDueNote('2099-01-22')").replace(/\s/g, ' '), /class="plandue">22\. 1\. 2099</);
  assert.match(note(-1), /late.*po termínu/);
  assert.match(note(0), /near.*dnes/);
  assert.match(note(1), /near.*zítra/);
  assert.match(note(7), /near.*za 7 dní/);
  assert.doesNotMatch(note(8), /near|late|za 8/);
  assert.equal(run('planDueNote(null)'), '');
});

test('a half-typed date is not saved', async () => {
  const p = await page({ duna: ['reading', 1, '2027-01-22'] });
  const type = async (value, badInput = false) => {
    p.run(`planDue({ planChanged: true, dataset: { planDue: 'c:duna' }, value: '${value}', validity: { badInput: ${badInput} } })`);
    await p.settle();
    return p.server.plan['c:duna'].due;
  };
  assert.equal(await type('0002-01-22'), '2027-01-22');
  assert.equal(await type('', true), '2027-01-22');
  assert.equal(await type('2027-02-01'), '2027-02-01');
  assert.equal(await type(''), null);
});

test('a date changed back while the first change is being saved ends as the reader left it', async () => {
  const p = await page({ duna: ['reading', 1, '2027-01-22'] });
  p.run(`for (const value of ['2027-01-23', '2027-01-22']) planDue({ planChanged: true, dataset: { planDue: 'c:duna' }, value, validity: {} })`);
  await p.settle();
  assert.equal(p.server.plan['c:duna'].due, '2027-01-22');
});

test('a reload on the plan keeps the sort of the tips', async () => {
  const p = await page();
  p.run("setView('plan', { sort: 'title' })");
  assert.equal(p.run('captureView().sort'), 'title');
  p.run("setView('candidates')");
  assert.equal(p.run("F('sort').value"), 'title');
});

test('the filter shows the ways to get a book and says how many it hides', async () => {
  const p = await page({ duna: ['want', 1], hobit: ['want', 2], babicka: ['want', 3] });
  p.run("Reader.library = 'a'; Object.assign(Library, { ready: true, mine: { code: 'a', ebooks: true }, held: new Set(['duna']), popular: { duna: 2, hobit: 1, babicka: 0 }, ebooks: { babicka: 'palmknihy.1' } })");
  const shown = (...ways) => { p.run(`PLAN.ways = new Set(${JSON.stringify(ways)})`); return p.get("planRows('want').filter(r => planShows(r.id)).map(r => r.id.slice(2))"); };
  assert.deepEqual([shown(), shown('mine'), shown('loan'), shown('mine', 'ebook')], [['duna', 'hobit', 'babicka'], ['duna'], ['hobit'], ['duna', 'babicka']]);
  shown('mine');
  assert.match(p.run('planView()'), /Ve vaší knihovně.*Filtr skrývá další knihy: 2/s);
  assert.doesNotMatch(p.run('planView()'), />Hobit</);
  assert.deepEqual((p.run('Library.mine = Reader.library = null'), shown('mine', 'loan')), ['duna', 'hobit', 'babicka']);
});

test('a planned book that left the shelf can only be taken out', async () => {
  const p = await page({ zmizela: ['reading', 1] }), html = p.run('planView()');
  assert.match(html, /Kniha už není v nabídce.*data-plan="drop\|c:zmizela"/s);
  assert.doesNotMatch(html, /data-plan="finish/);
});

test('without the preview there is no plan and no button on the cards', async () => {
  const p = await page({}, { accounts: false, connect: false });
  assert.equal(p.run("canOpen('plan')"), false);
  const slot = { dataset: { planslot: 'duna' }, innerHTML: '' };
  p.listeners['cards-drawn'].forEach(fn => fn({ detail: { querySelectorAll: s => s === '[data-planslot]' ? [slot] : [] } }));
  assert.equal(slot.innerHTML, '');
});

test('signed out, the plan asks for the sign-in', async () => {
  const p = await page({}, { connect: false });
  p.server.user = null;
  assert.match(p.run('planView()'), /Účet se načítá/);
  await p.run('readerConnect(Promise.resolve(server))');
  assert.match(p.run('planView()'), /data-rv-signin/);
  await p.press('add|duna');
  assert.deepEqual(p.get('[Reader.plan, toasts]'), [{}, []]);
});
