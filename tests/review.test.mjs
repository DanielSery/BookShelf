import { afterEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const files = [...read('index.html').matchAll(/<script src="([^"?]+)[^"]*"><\/script>/g)].map(m => m[1]).filter(name => name !== 'app.js');
const plain = value => JSON.parse(JSON.stringify(value));

const EVA = { id: 'eva', email: 'eva@example.com', user_metadata: { full_name: 'Eva' } };
const JAN = { id: 'jan', email: 'jan@example.com', user_metadata: {} };
const OFFLINE = { code: '', message: 'TypeError: Failed to fetch' };

const BOOKS = [
  ['duna', 'Duna', 'Frank Herbert', 'sf'], ['nadace', 'Nadace', 'Isaac Asimov', 'sf'], ['nadace-2', 'Nadace a říše', 'Isaac Asimov', 'sf'],
  ['hobit', 'Hobit', 'J. R. R. Tolkien', 'fantasy'], ['babicka', 'Babička', 'Božena Němcová', 'litfic'], ['nikde', 'Nikde', 'Nikdo', 'litfic'],
];
const LIST = {
  // Each book has the first marker, 'nadace' the topic too.
  books: { ...Object.fromEntries(['key', 'czTitle', 'author', 'genre'].map((field, i) => [field, BOOKS.map(b => b[i])])), markers: BOOKS.map(b => b[0] === 'nadace' ? [2, 5] : [2]) },
  read: { key: ['stara-kniha'], genre: ['litfic'] },
  series: { id: ['nadace'], kind: ['series'], name: ['Nadace'], members: [[['nadace', 1], ['nadace-2', 2]]], read: [['Nadace #3']] },
  tags: [], dates: [], ttl: {}, markers: [{ id: 'padding', label: 'padding', kind: 'graded', prior: -5 }, { id: 'detective-plot', label: 'detective', topic: 'detektivky', kind: 'veto' }],
};
const POPULAR = { duna: 90, nadace: 80, 'nadace-2': 70, hobit: 100, babicka: 60 };
const SITE = {
  'data/manifest.json': { 'list.json': 'list.json', 'popular.json': 'popular.json' }, 'data/list.json': LIST, 'data/popular.json': POPULAR,
  'book-reviews.json': { reviews: { 'c:duna': { title: 'Duna', author: 'Frank Herbert', score: 'neutral', logged: '6', notes: 'Stará.' } } },
};

// Stands in for the DOM: any read, write or call on it succeeds.
const anything = () => new Proxy(function () {}, {
  get: (_, key) => key === Symbol.toPrimitive ? () => '' : key === Symbol.iterator ? [][Symbol.iterator] : key === 'then' ? undefined : anything(),
  set: () => true,
  apply: () => anything(),
});

// store.js only logs an error of a listener, so that a confirmed save does not look failed.
const errors = [];
afterEach(() => assert.deepEqual(errors.splice(0), []));

// Stands in for supabase-js with the reviews of every reader in memory.
function fakeServer() {
  const server = { user: null, error: null, rows: [], saves: 0, profile: {} };
  const answer = async (act, row, only) => {
    if (server.error) return { data: null, error: server.error };
    const same = r => Object.entries(only).every(([k, v]) => r[k] === v);
    if (act === 'delete') { server.rows = server.rows.filter(r => !same(r)); return { data: null, error: null }; }
    if (act === 'upsert') {
      server.saves++;
      server.rows = [...server.rows.filter(r => r.user_id !== row.user_id || r.book_id !== row.book_id), row];
      return { data: plain(row), error: null };
    }
    const found = plain(server.rows.filter(same));
    return { data: found, error: null, count: found.length };
  };
  server.from = table => {
    let act = 'select', row = null;
    const saved = () => ({ data: act === 'upsert' && table === 'profiles' ? Object.assign(server.profile, row) : [], error: null, count: 0 });
    const only = {}, chain = {
      select: () => chain, order: () => chain, range: () => chain, single: () => chain,
      maybeSingle: () => Promise.resolve({ data: null, error: null }),
      eq: (k, v) => { only[k] = v; return chain; }, match: all => { Object.assign(only, all); return chain; },
      upsert: r => { act = 'upsert'; row = plain(r); return chain; }, delete: () => { act = 'delete'; return chain; },
      then: (ok, bad) => (table === 'reviews' ? answer(act, row, only) : Promise.resolve(saved())).then(ok, bad),
    };
    return chain;
  };
  server.auth = { getSession: async () => ({ data: { session: server.user && { user: server.user } }, error: null }) };
  return server;
}

/** The page after its start. kept: what localStorage held; tab: what sessionStorage did. Without a server the preview of
    accounts is off. */
async function page({ server = null, kept = {}, tab = new Map(), site = SITE, github = null } = {}) {
  const saved = new Map(Object.entries({ ...(server ? { 'bookshelf.accounts': '1' } : {}), ...kept }));
  const listeners = {}, events = [], requests = [], fields = {}, els = {};
  const document = new Proxy({}, {
    get: (_, key) => ({
      addEventListener: (type, fn) => (listeners[type] ||= []).push(fn),
      dispatchEvent: e => { events.push(e); (listeners[e.type] || []).forEach(fn => fn(e)); },
      getElementById: id => els[id] || (['q', 'minscore', 'form', 'audience', 'origin', 'kind', 'sort'].includes(id) ? fields[id] ||= { value: id === 'sort' ? 'title' : '', addEventListener() {} } : anything()),
    })[key] || anything(),
    set: () => true,
  });
  const scope = vm.createContext({
    document, navigator: { userAgent: '' }, location: { hostname: 'x', hash: '', href: 'https://x/' }, history: anything(), matchMedia: anything(),
    localStorage: { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, String(v)) },
    sessionStorage: { getItem: k => tab.get(k) ?? null, setItem: (k, v) => tab.set(k, v), removeItem: k => tab.delete(k) },
    addEventListener() {}, scrollTo() {}, setTimeout() {}, clearTimeout() {}, CSS: { escape: s => s }, console: { error: e => errors.push(e) },
    IntersectionObserver: class { observe() {} },
    Event, CustomEvent, URL, TextEncoder, TextDecoder, AbortSignal, atob, btoa,
    fetch: async (path, options = {}) => {
      requests.push({ path, ...options });
      if (path.startsWith('https://api.github.com/')) return github(options);
      return path in site ? { ok: true, status: 200, json: async () => plain(site[path]) } : { ok: false, status: 404 };
    },
  });
  for (const name of files) vm.runInContext(read(name), scope, { filename: name });
  const run = code => vm.runInContext(code, scope);
  run('var realFacets = fillFacets; fillAccess = fillFacets = render = () => {}; var toasts = []; rvToast = text => toasts.push(text)');
  // Only the one of review.js: account.js would open the real sign-in.
  listeners['app-start'][0]();
  scope.server = server;
  const b = {
    run, saved, tab, requests, els, get: code => { const v = run(code); return v === undefined ? undefined : plain(v); },
    send: (type, target) => listeners[type].forEach(fn => fn({ target })),
    connect: () => run('readerConnect(Promise.resolve(server))'),
    signIn: user => { server.user = user; return run('readerLoad()'); },
    reviews: () => events.filter(e => e.type === 'review-saved').map(e => plain(e.detail)),
    press: (name, value = '') => {
      const attribute = 'data-rv-' + name, key = 'rv' + name[0].toUpperCase() + name.slice(1);
      const button = { dataset: { [key]: value }, hasAttribute: a => a === attribute };
      button.closest = selector => selector === 'button' || selector.split(', ').includes(`[${attribute}]`) ? button : null;
      listeners.click.forEach(fn => fn({ target: button }));
    },
  };
  await run('load()');
  return b;
}

async function signedIn(user = EVA, options = {}) {
  const server = options.server || fakeServer();
  server.user = user;
  const b = await page({ ...options, server });
  await b.connect();
  return Object.assign(b, { server });
}

test('the account fills the ratings and the read rows at the start and after each change', async () => {
  const server = fakeServer();
  server.rows = [
    { user_id: 'eva', book_id: 'c:duna', title: 'Duna', author: 'Frank Herbert', score: 'endorse', notes: '', helped: [], hurt: [], removed: [], added: {} },
    { user_id: 'eva', book_id: 'r:nadace-3', title: 'Nadace #3', author: 'Isaac Asimov', score: 'recommend', notes: '', helped: [], hurt: [], removed: [], added: {} },
  ];
  const b = await signedIn(EVA, { server });
  assert.equal(b.run('D.given === Reader.reviews'), true);
  assert.deepEqual(b.get('D.read.rows.map(r => [r.key, r.score])'), [['nadace-3', 75]]);
  assert.deepEqual(b.get('D.readSeriesOf'), { 'nadace-3': 'nadace' });
  assert.equal(b.run("pageReview(D.byBook.duna).score"), 'endorse');
  assert.equal(b.requests.some(r => r.path === 'book-reviews.json'), false);

  await b.run("rvStore('r:nova', { title: 'Nová', author: 'A', score: null })");
  assert.deepEqual(b.get('D.read.rows.map(r => [r.key, r.score])'), [['nadace-3', 75], ['nova', null]]);
  await b.run("rvStore('r:nadace-3', null)");
  assert.deepEqual(b.get('[D.read.rows.map(r => r.key), D.readSeriesOf, D.readSeries]'), [['nova'], {}, {}]);
  server.user = null;
  await b.run('readerLoad()');
  assert.deepEqual(b.get('D.read.rows'), []);
});

test('the account may be known before the book list', async () => {
  const server = fakeServer(), b = await page({ server });
  b.run('D = null');
  await b.connect();
  await b.signIn(EVA);
  await b.run("readerSaveReview('c:hobit', { title: 'Hobit', score: 'neutral' })");
  await b.run('load()');
  assert.equal(b.run('pageReview(D.byBook.hobit).score'), 'neutral');
});

test('a review is announced once the server confirmed it, a deletion is not', async () => {
  const b = await signedIn();
  b.run("rvOpen('duna'); RV.score = 'endorse'; RV.notes = ' Skvělé. '");
  const saving = b.run('rvSave(false)');
  assert.deepEqual(b.reviews(), []);
  await saving;
  assert.deepEqual(b.reviews().map(d => [d.id, d.entry.score, d.entry.notes]), [['c:duna', 'endorse', 'Skvělé.']]);
  assert.equal(b.run('RV'), null);
  b.run("rvOpen('duna'); RV.score = 'neutral'");
  await b.run('rvSave(false)');
  assert.equal(b.server.rows[0].score, 'neutral');
  b.run("rvOpen('duna')");
  await b.run('rvSave(true)');
  assert.deepEqual(b.server.rows, []);
  assert.equal(b.run('pageReview(D.byBook.duna)'), null);
  assert.equal(b.reviews().length, 2);
});

test('an unfinished book is saved without a score, and a sheet without a choice is not saved', async () => {
  const b = await signedIn();
  b.run("rvOpen('duna')");
  await b.run('rvSave(false)');
  assert.equal(b.run('RV.msg'), 'Vyberte hodnocení, nebo Nedočteno.');
  b.press('score', '');
  await b.run('rvSave(false)');
  assert.equal(b.server.rows[0].score, null);
  assert.equal(b.run("pageReadRow(D.byBook.duna).score"), null);
});

test('a failed save keeps the text, in the sheet and after a reload, for the same reader only', async () => {
  const b = await signedIn();
  b.run("rvOpen('duna'); RV.score = 'recommend'; RV.notes = 'Dlouhá poznámka'");
  b.server.error = OFFLINE;
  await b.run('rvSave(false)');
  assert.deepEqual(b.get('[RV.notes, RV.busy, RV.err]'), ['Dlouhá poznámka', false, true]);
  assert.deepEqual(b.reviews(), []);
  b.server.error = null;

  const other = await signedIn(JAN, { kept: Object.fromEntries(b.saved) });
  other.run("rvOpen('duna')");
  assert.equal(other.run('RV.notes'), '');
  const later = await signedIn(EVA, { kept: Object.fromEntries(b.saved) });
  assert.equal(later.run('RV'), null);
  later.run("rvOpen('duna')");
  assert.deepEqual(later.get('[RV.score, RV.notes, RV.restored]'), ['recommend', 'Dlouhá poznámka', true]);
  await later.run('rvSave(false)');
  assert.equal(later.server.rows[0].notes, 'Dlouhá poznámka');
  assert.equal(later.saved.get('bookshelf.rvdrafts'), '');
});

test('a restored text can be thrown away', async () => {
  const b = await signedIn();
  b.run("rvOpen('duna'); RV.score = 'recommend'; RV.notes = 'Nechci'; rvDraftKeep(RV); rvClose(); rvOpen('duna')");
  assert.match(b.run('rvReviewBody()'), /data-rv-discard/);
  b.press('discard');
  assert.deepEqual(b.get('[RV.notes, RV.restored]'), ['', false]);
  assert.equal(b.run('RV.score'), undefined);
});

test('the kept text of one reader survives what another one saves for the same book', async () => {
  const b = await signedIn();
  b.run("rvOpen('duna'); RV.score = 'recommend'; RV.notes = 'Text Evy'; rvDraftKeep(RV); rvClose()");
  await b.signIn(JAN);
  await b.run("rvStore('c:duna', { title: 'Duna', score: 'neutral' })");
  b.run("rvOpen('duna'); RV.notes = 'Text Jana'; rvDraftKeep(RV); rvClose()");
  await b.signIn(EVA);
  b.run("rvOpen('duna')");
  assert.equal(b.run('RV.notes'), 'Text Evy');
});

test('a kept text older than seven days leaves the browser at the next start', async () => {
  const draft = days => ({ title: 'Duna', author: '', score: null, notes: 'x', ticks: {}, added: {}, t: Date.now() - days * 86400000 });
  const kept = { 'bookshelf.rvdrafts': JSON.stringify({ 'eva c:duna': draft(8), 'eva c:hobit': draft(6) }) };
  const b = await page({ server: fakeServer(), kept });
  assert.deepEqual(Object.keys(JSON.parse(b.saved.get('bookshelf.rvdrafts'))), ['eva c:hobit']);
});

test('a save pressed while another reader is signing in does not land in their account', async () => {
  const b = await signedIn();
  b.run("rvOpen('duna'); RV.score = 'endorse'; RV.notes = 'Text Evy'");
  await b.signIn(null);
  const loading = b.signIn(JAN), saving = b.run('rvSave(false)');
  await Promise.all([loading, saving]);
  assert.deepEqual(b.server.rows, []);
  assert.deepEqual(b.get('[RV, toasts]'), [null, ['Mezitím se přihlásil někdo jiný, nic se neuložilo.']]);
  await b.signIn(EVA);
  b.run("rvOpen('duna')");
  assert.equal(b.run('RV.notes'), 'Text Evy');
});


test('signed out, the sheet asks to sign in before anything can be typed and opens the book again afterwards', async () => {
  const server = fakeServer(), b = await page({ server });
  b.run("rvOpen('duna')");
  assert.match(b.run('rvGate()'), /načítá/);
  await b.connect();
  assert.match(b.run('rvGate()'), /data-rv-signin/);
  assert.equal(b.run('rvGated()'), true);
  assert.equal(b.run('rvFoot()'), '');
  b.run('accountAct = () => {}');
  b.press('signin');

  server.user = EVA;
  const elsewhere = await signedIn(EVA, { server, kept: Object.fromEntries(b.saved) });
  assert.equal(elsewhere.run('RV'), null);
  const back = await page({ server, kept: Object.fromEntries(b.saved), tab: b.tab });
  assert.equal(back.run('RV'), null);
  await back.connect();
  assert.deepEqual(back.get('[RV.id, rvGated()]'), ['c:duna', false]);
  assert.match(back.run('rvReviewBody()'), /<textarea/);
  const reload = await signedIn(EVA, { server, kept: Object.fromEntries(back.saved), tab: back.tab });
  assert.equal(reload.run('RV'), null);
});

test('a save refused because nobody is signed in comes back with its text after the sign-in', async () => {
  const b = await signedIn();
  b.run("rvOpen('r:nova-autor', { title: 'Nová', author: 'Autor' }); RV.score = 'endorse'; RV.notes = 'Napsané'");
  await b.signIn(null);
  await b.run('rvSave(false)');
  assert.match(b.run('RV.msg'), /přihlaste/);
  assert.equal(b.run('RV.notes'), 'Napsané');

  const other = await signedIn(JAN, { kept: Object.fromEntries(b.saved), tab: new Map(b.tab) });
  assert.equal(other.run('RV'), null);
  const back = await signedIn(EVA, { kept: Object.fromEntries(b.saved), tab: b.tab });
  assert.deepEqual(back.get('[RV.id, RV.title, RV.author, RV.score, RV.notes]'), ['r:nova-autor', 'Nová', 'Autor', 'endorse', 'Napsané']);
  back.press('discard');
  assert.deepEqual(back.get('[RV.id, RV.title, RV.author, RV.notes, RV.restored]'), ['r:nova-autor', 'Nová', 'Autor', '', false]);
});

test('the sheet of one reader closes when another one signs in', async () => {
  const b = await signedIn();
  b.run("rvOpen('duna'); RV.notes = 'Moje'");
  await b.signIn(JAN);
  assert.equal(b.run('RV'), null);
});

test('a book is added by title and author, but one that is known opens as it is', async () => {
  const b = await signedIn();
  b.run("rvAdd(); RV.title = 'Žlutý pes'");
  b.press('next');
  assert.equal(b.run('RV.msg'), 'Napište i autora.');
  b.run("RV.author = 'Čeněk Říha'");
  b.press('next');
  assert.deepEqual(b.get('[RV.id, RV.title, RV.editing]'), ['r:zluty-pes-cenek-riha', 'Žlutý pes', false]);
  b.press('score', 'recommend');
  await b.run('rvSave(false)');
  assert.deepEqual(b.get('D.read.rows.map(r => [r.title, r.author, r.score])'), [['Žlutý pes', 'Čeněk Říha', 75]]);

  b.run("rvAdd(); RV.title = 'zluty'");
  assert.deepEqual(b.get('rvMatches().map(x => x.ref)'), ['r:zluty-pes-cenek-riha']);
  b.run("RV.title = 'duna'; RV.author = 'frank herbert'");
  b.press('next');
  assert.equal(b.run('RV.id'), 'c:duna');
});

test('an exact title with only a part of the author asks once before it becomes another book', async () => {
  const b = await signedIn();
  b.run("rvAdd(); RV.title = 'Duna'; RV.author = 'Herbert'");
  b.press('next');
  assert.deepEqual(b.get('[RV.id, RV.adding]'), ['+', true]);
  assert.match(b.run('RV.msg'), /už tu máme/);
  b.press('next');
  assert.equal(b.run('RV.id'), 'r:duna-herbert');
});

test('a book of the shelf is found also under another form of the name of its author', async () => {
  for (const author of ['F. Herbertová', 'Jan Novák']) {
    const b = await signedIn(), typed = `rvAdd(); RV.title = 'duna'; RV.author = '${author}'`;
    b.run(typed);
    assert.match(b.run('rvFound()'), /data-rv-found="duna"/);
    b.press('next');
    assert.equal(b.run('RV.adding'), true);
    assert.match(b.run('RV.msg'), /už tu máme/);
    b.press('next');
    assert.match(b.run('RV.id'), /^r:duna-/);
  }
  const b = await signedIn();
  b.run("rvAdd(); RV.title = 'dun'; RV.author = 'Jan Novák'");
  assert.deepEqual(b.get('rvMatches()'), []);
  b.press('next');
  assert.equal(b.run('RV.id'), 'r:dun-jan-novak');
});

test('a fitting author comes first among books of one title', async () => {
  const b = await signedIn();
  await b.run("rvStore('r:duna-novak', { title: 'Duna', author: 'Jan Novák', score: 'neutral' })");
  const found = author => { b.run(`rvAdd(); RV.title = 'Duna'; RV.author = '${author}'`); return b.get('rvMatches().map(x => x.ref)'); };
  assert.deepEqual(found('Novák'), ['r:duna-novak', 'duna']);
  assert.deepEqual(found('Herbert'), ['duna', 'r:duna-novak']);
});

test('a button behind an open sheet leaves the typed text alone', async () => {
  const b = await signedIn();
  b.run("rvRoundHtml(); rvOpen('duna'); RV.notes = 'Rozepsané'");
  ['new', 'round', 'skip', 'more', 'showall'].forEach(name => b.press(name));
  b.press('quick', 'hobit|endorse');
  assert.deepEqual(b.get('[RV.id, RV.notes]'), ['c:duna', 'Rozepsané']);
  assert.equal(b.server.saves, 0);
});

test('a series names only the volumes this reader has read', async () => {
  const b = await signedIn();
  const card = "seriesCard(seriesEntry(D.series.nadace))";
  assert.doesNotMatch(b.run(card), /Nadace #3/);
  await b.run("rvStore('r:nadace-3', { title: 'Nadace #3', author: 'Isaac Asimov', score: 'recommend' })");
  assert.match(b.run(card).replace(/\s+/g, ' '), /Nadace #3<\/span><span class="slstate read"><span aria-hidden="true">✓<\/span> přečteno/);
});

test('the filters of Přečtené count the rated books of the shelf too', async () => {
  const site = { ...SITE, 'data/list.json': { ...LIST, books: { ...LIST.books, form: BOOKS.map(() => 'novel') } } }, b = await signedIn(EVA, { site });
  b.run('var filled = {}; fillSelect = (id, all, pairs) => { filled[id] = pairs; }');
  await b.run("rvStore('c:duna', { title: 'Duna', score: 'endorse' })");
  b.run("realFacets('read')");
  assert.deepEqual(b.get('filled.form'), [['novel', 'román (1)']]);
});

test('the saved filters of Přečtené wait for the account', async () => {
  const server = fakeServer();
  server.user = EVA;
  server.rows = [{ user_id: 'eva', book_id: 'r:stara-kniha', title: 'Stará kniha', author: 'A', score: 'neutral', notes: '', helped: [], hurt: [], removed: [], added: {} }];
  const books = { ...LIST, read: { key: ['stara-kniha'], genre: ['litfic'], form: ['novel'] } };
  const b = await page({ server, site: { ...SITE, 'data/list.json': books } });
  b.run("fillFacets = realFacets; setView('read', { form: 'novel' })");
  assert.equal(b.run("F('form').value"), '');
  assert.equal(JSON.parse(b.saved.get('bookshelf.view')).form, 'novel');
  await b.connect();
  assert.equal(b.run("F('form').value"), 'novel');
});

test('a filter of Přečtené cleared before the account is known stays cleared', async () => {
  const b = await page({ server: fakeServer() }), stored = () => JSON.parse(b.saved.get('bookshelf.view'));
  b.run("fillFacets = realFacets; setView('read', { form: 'novel', audience: 'kids' }); F('audience').value = ''");
  b.send('input', { id: 'audience', closest: () => null });
  b.run('saveView()');
  assert.deepEqual([stored().form, stored().audience], ['novel', '']);
  b.send('click', { closest: selector => selector === '[data-fs-reset]' ? {} : null });
  b.run('saveView()');
  assert.equal(stored().form, '');
});

test('the first round takes turns between genres and leaves out later volumes, rated books and unknown holdings', async () => {
  const b = await signedIn();
  assert.deepEqual(b.get(`rvRoundPick(${JSON.stringify(POPULAR)})`), ['hobit', 'duna', 'babicka', 'nadace']);
  await b.run("rvStore('c:duna', { title: 'Duna', score: 'endorse' })");
  assert.deepEqual(b.get(`rvRoundPick(${JSON.stringify(POPULAR)})`), ['hobit', 'nadace', 'babicka']);
});

test('one tap rates, another word changes it, the same word takes it back', async () => {
  const b = await signedIn();
  b.run('rvRoundHtml()');
  await b.run("rvQuick('hobit', 'recommend')");
  assert.match(b.run('rvProgress()'), /1 z 5/);
  await b.run("rvQuick('hobit', 'endorse')");
  assert.deepEqual(b.server.rows.map(r => [r.book_id, r.title, r.score]), [['c:hobit', 'Hobit', 'endorse']]);
  assert.match(b.run("rvRoundBook('hobit')"), /hobit\|endorse" aria-pressed="true"/);
  await b.run("rvQuick('hobit', 'endorse')");
  assert.deepEqual(b.server.rows, []);
  assert.equal(b.reviews().length, 2);
});

test('a tap keeps a note and never deletes it', async () => {
  const b = await signedIn();
  await b.run("rvStore('c:hobit', { title: 'Hobit', score: 'recommend', logged: '8', notes: 'Poznámka' })");
  b.run('rvRoundHtml()');
  await b.run("rvQuick('hobit', 'endorse')");
  assert.deepEqual(b.server.rows.map(r => [r.score, r.logged, r.notes]), [['endorse', null, 'Poznámka']]);
  await b.run("rvQuick('hobit', 'endorse')");
  assert.equal(b.server.rows.length, 1);
  assert.equal(b.run('RV.id'), 'c:hobit');
});

test('two quick taps on one book send one save, and a tap without a sign-in opens the sheet with the word', async () => {
  const b = await signedIn();
  b.run('rvRoundHtml()');
  await Promise.all([b.run("rvQuick('hobit', 'endorse')"), b.run("rvQuick('hobit', 'neutral')")]);
  assert.equal(b.server.saves, 1);
  await b.signIn(null);
  await b.run("rvQuick('duna', 'neutral')");
  assert.deepEqual(b.get('[rvGated(), RV.score]'), [true, 'neutral']);
  await b.signIn(EVA);
  assert.deepEqual(b.get('[rvGated(), RV.id, RV.score]'), [false, 'c:duna', 'neutral']);
});

test('the round ends when skipped, for this reader, and not at the fifth book', async () => {
  const b = await signedIn();
  b.run('setView = () => {}');
  for (const [i, [key]] of BOOKS.slice(0, 5).entries()) {
    assert.match(b.run('rvRoundHtml()'), new RegExp(`${i} z 5`));
    await b.run(`rvQuick('${key}', 'neutral')`);
  }
  assert.match(b.run('rvRoundHtml()'), /Hotovo, ukázat tipy/);
  assert.equal((await signedIn(EVA, { server: b.server })).run('rvRoundHtml()'), '');

  const c = await signedIn(JAN);
  assert.match(c.run('rvRoundHtml()'), /Přeskočit/);
  c.run('setView = () => {}');
  c.press('skip');
  assert.equal(c.run('rvRoundHtml()'), '');
  c.press('round');
  assert.match(c.run('rvRoundHtml()'), /0 z 5/);
  assert.match((await signedIn(EVA, { kept: Object.fromEntries(c.saved) })).run('rvRoundHtml()'), /0 z 5/);
});

/** Puts the round and the list under it on the page: what the page writes into them can be read from html. */
async function roundOnPage(b) {
  b.run('rvRoundHtml()');
  await new Promise(resolve => setTimeout(resolve, 20));
  const el = b.els.rvround = { html: b.run('rvRoundHtml()'), querySelector: name => parts[name], querySelectorAll: name => (many[name] || (() => []))() };
  const put = (find, html) => { const was = el.html; el.html = was.replace(find, () => html); };
  const parts = {
    '.rvprogress': { set outerHTML(html) { put(/<div class="rvprogress[^]*?<\/div>/, html); } },
    '.rvacts': { set innerHTML(html) { put(/<div class="rvacts">[^]*?<\/div>/, `<div class="rvacts">${html}</div>`); } },
    ul: { insertAdjacentHTML: (where, html) => put(/<\/ul>/, html + '</ul>') },
  };
  const many = {
    '[data-rv-book]': () => [...el.html.matchAll(/<li data-rv-book="([^"]+)">[^]*?<\/li>/g)].map(([li, key]) => ({ dataset: { rvBook: key }, remove: () => put(li, '') })),
    '[data-rv-why]': () => [...el.html.matchAll(/<div data-rv-why="([^"]+)">[^]*?<\/div>/g)].map(([box, key]) =>
      ({ dataset: { rvWhy: key }, set innerHTML(html) { put(box, `<div data-rv-why="${key}">${html}</div>`); } })),
  };
  b.els.rvown = { innerHTML: '', querySelectorAll: () => [], contains: () => false };
  return { round: () => el.html, list: () => b.els.rvown.innerHTML, books: () => many['[data-rv-book]']().map(li => li.dataset.rvBook) };
}
const UNKNOWN = 'víme o ní málo', LESS = /pro tipy zatím počítáme/g;

test('the round counts what the estimate counts, and each book that does not count says why', async () => {
  // Arrange
  const b = await signedIn(), { round, list, books } = await roundOnPage(b);
  const state = () => { assert.equal(b.run('rvRated()'), b.run('D.taste.fit ? D.taste.fit.n : 0')); return [b.run('rvScored()'), b.run('rvRated()')]; };
  const done = () => [/Hotovo, ukázat tipy/.test(round()), b.run('D.books.some(x => x.est)')];
  // Act: five books, one of them by title only and one with a topic that the reader hides afterwards
  for (const key of ['hobit', 'duna', 'babicka', 'nadace']) await b.run(`rvQuick('${key}', 'endorse')`);
  await b.run("rvStore('r:cizi', { title: 'Cizí', author: 'A', score: 'recommend' })");
  assert.deepEqual(state(), [5, 4]);
  await b.run("readerSetHidden(['consent:2026-12-30', 'detective-plot'])");
  // Assert
  assert.deepEqual(state(), [5, 3]);
  assert.deepEqual(done(), [false, false]);
  assert.equal(round().match(LESS).length, 1);
  assert.match(round(), /Ohodnoceno 5, pro tipy zatím počítáme 3</);
  assert.deepEqual(books(), ['hobit', 'duna', 'babicka', 'nadace']);
  assert.match(round().split('data-rv-why="nadace"')[1], /skrýváte téma <b>detektivky</);
  const card = title => list().split('<article').find(x => x.includes(`${title}<`) || x.includes(`>${title}`));
  assert.match(card('Cizí'), new RegExp(UNKNOWN));
  assert.match(card('Cizí'), /data-review="r:cizi" data-review-more/);
  assert.match(card('Nadace'), /skrýváte téma <b>detektivky</);
  assert.equal(list().split('class="countnote"').length - 1, 2);

  // Act / Assert: a trait makes the first one count, showing the topic again the other
  await b.run("rvStore('r:cizi', { title: 'Cizí', author: 'A', score: 'recommend', added: { padding: 2 } })");
  assert.deepEqual(state(), [5, 4]);
  assert.doesNotMatch(list(), new RegExp(UNKNOWN));
  assert.deepEqual(done(), [false, false]);
  await b.run("readerSetHidden(['consent:2026-12-30'])");
  assert.deepEqual(state(), [5, 5]);
  assert.deepEqual(done(), [true, true]);
  assert.doesNotMatch(round() + list(), /countnote|pro tipy zatím/);
});

test('a book with a topic hidden meanwhile leaves the round unless it is rated, and is not offered later', async () => {
  const b = await signedIn(), { round, books } = await roundOnPage(b);
  assert.deepEqual(books(), ['hobit', 'duna', 'babicka', 'nadace']);
  await b.run("readerSetHidden(['consent:2026-12-30', 'detective-plot'])");
  assert.deepEqual(books(), ['hobit', 'duna', 'babicka']);
  assert.match(round(), /0 z 5/);
  assert.deepEqual(b.get(`rvRoundPick(${JSON.stringify(POPULAR)})`), ['hobit', 'duna', 'babicka']);
});

test('"Upřesnit" opens the rating with the traits open', async () => {
  const b = await signedIn();
  await b.run("rvStore('r:cizi', { title: 'Cizí', author: 'A', score: 'recommend' })");
  const press = more => b.send('click', { dataset: { review: 'r:cizi', ...more }, closest(selector) { return selector === '[data-review]' ? this : null; } });
  // The stand-in for the sheet has every element at once, also the one a new sheet does not have yet.
  b.run("var drawn = []; rvRender = () => drawn.push(rvReviewBody().includes('<details class=\"rvmore\" open>'))");
  press({ reviewMore: '' });
  b.run('rvClose()');
  press({});
  assert.deepEqual(b.get('drawn'), [true, false]);
});

test('a trait blocks books only for the reader who hides its topic', async () => {
  const b = await signedIn();
  b.run("rvOpen('hobit'); RV.query = 'detektivka'");
  assert.doesNotMatch(b.run('rvSuggestions()'), /skrýváte/);
  await b.run("readerSetHidden(['consent:2026-12-30', 'detective-plot'])");
  assert.match(b.run('rvSuggestions()'), /skrýváte/);
});

test('without the holdings the round says so and can try again', async () => {
  const site = { ...SITE, 'data/manifest.json': { 'list.json': 'list.json' } }, b = await signedIn(EVA, { site });
  b.run('rvRoundHtml()');
  await new Promise(resolve => setTimeout(resolve, 20));
  assert.match(b.run('rvRoundHtml()'), /nepodařilo načíst/);
});

test('with accounts off a review goes to GitHub as before and nothing of the account is used', async () => {
  const sent = [];
  const file = { schema: 1, reviews: { 'c:hobit': { title: 'Hobit', score: 'neutral' } } };
  const github = options => {
    if (options.method !== 'PUT') return { ok: true, status: 200, json: async () => ({ sha: 'abc', content: Buffer.from(JSON.stringify(file)).toString('base64') }) };
    sent.push(options);
    return { ok: true, status: 200 };
  };
  const b = await page({ kept: { 'bookshelf.ghtoken': 'token' }, github });
  assert.equal(b.run('ACCOUNTS'), false);
  assert.equal(b.run('pageReview(D.byBook.duna).notes'), 'Stará.');
  b.run("readerSaveReview = () => { throw new Error('account used'); }; rvOpen('duna')");
  assert.match(b.run('rvReviewBody()'), /GitHub/);
  b.run("RV.score = 'endorse'; RV.notes = 'Příliš žluťoučký'");
  await b.run('rvSave(false)');
  const body = JSON.parse(sent[0].body), saved = JSON.parse(Buffer.from(body.content, 'base64').toString('utf8'));
  assert.equal(sent[0].headers.Authorization, 'Bearer token');
  assert.deepEqual([body.message, body.branch, body.sha], ['Review: Duna', 'main', 'abc']);
  assert.deepEqual(saved.reviews['c:hobit'], file.reviews['c:hobit']);
  assert.deepEqual([saved.reviews['c:duna'].score, saved.reviews['c:duna'].notes, 'logged' in saved.reviews['c:duna']], ['endorse', 'Příliš žluťoučký', false]);
  assert.equal(b.run('pageReview(D.byBook.duna).score'), 'endorse');
  assert.ok('c:duna' in JSON.parse(b.saved.get('bookshelf.rvpending')));
});
