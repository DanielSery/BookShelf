import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const files = [...read('index.html').matchAll(/<script src="([^"?]+)[^"]*"><\/script>/g)].map(m => m[1]).filter(name => name !== 'app.js');

// Any read, write or call on it succeeds.
const anything = () => new Proxy(function () {}, {
  get: (_, key) => key === Symbol.toPrimitive ? () => '' : key === Symbol.iterator ? [][Symbol.iterator] : key === 'then' ? undefined : anything(),
  set: () => true, apply: () => anything(), construct: () => anything(),
});
// The same, but what is set on it stays.
const standIn = own => new Proxy(own, { get: (o, key) => key in o ? o[key] : anything() });

const library = (code, town, region, more) => ({ code, name: `Knihovna ${town}`, town, region, public: true, ...more });
const LIBRARIES = [
  library('mkp', 'Praha', 'Hlavní město Praha'), library('ustav', 'Zlín', 'Zlínský kraj', { public: false }),
  library('mkvalmez', 'Valašské Meziříčí', 'Zlínský kraj', { ebooks: true }), library('knir', 'Rožnov', 'Zlínský kraj'),
  library('mkbrno', 'Brno', 'Jihomoravský kraj'),
];
// ma: in both home libraries, each with an edition of its own; jinde: in neither; nikde: in no library; hledana: looked up without a match;
// dalsi: not looked up; prvni and druha: a series.
const DATA = {
  'libraries.json': { at: '2026-12-29', libraries: LIBRARIES, missed: ['hledana'] },
  'popular.json': { ma: 2, jinde: 3, nikde: 0, prvni: 1, druha: 1 },
  'ebooks.json': { nikde: 'palmknihy.1' },
  'held/mkvalmez.json': ['ma', 'druha'], 'held/knir.json': ['ma'],
};
const EDITIONS = {
  ma: [{ r: 'mkp.1', l: [2], y: 1999, m: ['mkvalmez.a', 'mkvalmez.b'] }, { r: 'knir.7', l: [3], y: 2010, m: ['knir.7'] }],
  jinde: [{ r: 'mkp.5', l: [0, 4] }, { r: 'mkp.6', l: [0, 1, 3] }],
};
const BOOKS = ['ma', 'jinde', 'nikde', 'hledana', 'dalsi', 'prvni', 'druha'];

async function page(code = 'mkvalmez') {
  const stored = new Map(code ? [['bookshelf.library', code]] : []), els = {}, listeners = {}, onWindow = {}, site = {}, open = new Set();
  const element = id => els[id] ||= standIn({ id, checked: false, value: id === 'sort' ? 'title' : '', hidden: false, innerHTML: '', contains: () => false, addEventListener() {} });
  const location = { hostname: 'x', protocol: 'http:', hash: '', search: '' };
  const history = { state: null, replaceState(state, _, hash) { this.state = state; if (hash) location.hash = hash; }, pushState(state) { this.state = state; } };
  const context = vm.createContext({
    document: standIn({
      getElementById: element, activeElement: null, title: '', readyState: 'complete',
      body: standIn({ classList: { toggle: (name, on) => open[on ? 'add' : 'delete'](name), contains: name => open.has(name), add: name => open.add(name) } }),
      addEventListener: (type, fn) => { (listeners[type] ||= []).push(fn); }, querySelectorAll: () => [],
    }),
    localStorage: { getItem: k => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v) },
    sessionStorage: anything(), history, matchMedia: () => anything(), IntersectionObserver: anything(), scrollTo() {}, scrollY: 0,
    navigator: { userAgent: '' }, location, CSS: { escape: s => s },
    addEventListener: (type, fn) => { (onWindow[type] ||= []).push(fn); }, removeEventListener: (type, fn) => { onWindow[type] = onWindow[type].filter(f => f !== fn); },
    ResizeObserver: anything(), Event, CustomEvent, URL, URLSearchParams, TextEncoder, TextDecoder, setTimeout, clearTimeout,
    console: { ...console, error() {} },
    fetch: async path => path in site ? { ok: true, status: 200, json: async () => structuredClone(site[path]) } : { ok: false, status: 404 },
  });
  context.window = context;
  for (const name of files) vm.runInContext(read(name), context, { filename: name });
  const run = code => vm.runInContext(code, context);

  const data = { ...DATA };
  for (const key of BOOKS) {
    const name = `where/${run(`chunkOf('${key}')`)}.json`;
    data[name] = { ...data[name], ...(EDITIONS[key] && { [key]: EDITIONS[key] }) };
  }
  site['data/manifest.json'] = Object.fromEntries(Object.keys(data).map(name => [name, name]));
  for (const [name, content] of Object.entries(data)) site['data/' + name] = content;

  context.KEYS = BOOKS;
  run(`globalThis.book = key => ({ key, cache: { czTitle: 'Kniha ' + key, title: key, author: 'Autor' }, media: {}, cz: {}, before: [], stale: [], tags: [], flags: 0,
      belief: null, taste: null, est: null, mid: -1, hay: key, genre: 'sf', form: 'novel', audience: 'adult', origin: '' });
    { const books = KEYS.map(book), byBook = Object.fromEntries(books.map(b => [b.key, b])), members = ['prvni', 'druha'].map((key, i) => ({ key, n: i + 1, book: byBook[key] }));
      D = { books, byBook, seriesOf: { prvni: 's1', druha: 's1' }, series: { s1: { id: 's1', name: 'Cyklus', read: [], members } }, seriesMedia: {}, profiles: {}, profileTags: {},
        taste: { model: { reviews: {}, byId: {} }, fit: null }, readCtx: { RF: {} } }; }
    for (const name of ['growList', 'mapCloseAuthor', 'renderNotices', 'renderTerms', 'markMore', 'fillFacets']) globalThis[name] = () => {};
    KEYS.forEach(key => DETAILS.ready.add(detailsFile('c:' + key)));`);
  listeners['app-start'].forEach(fn => fn());
  const settle = async () => { for (let i = 0; i < 50; i++) await new Promise(setImmediate); };
  await settle();
  await run("Promise.all(KEYS.map(key => loadWhere(whereFile(key))))");
  const show = key => run(`detailHtml(D.byBook['${key}'])`).replace(/\s+/g, ' ');
  // found: what the target is or lies in, by a part of the selector.
  const click = found => listeners.click.forEach(fn => fn({
    target: { closest: selector => Object.entries(found).find(([part]) => selector.includes(part))?.[1] || null }, stopPropagation() {}, preventDefault() { found.stopped = true; },
  }));
  const fire = (type, event) => (onWindow[type] || []).slice().forEach(fn => fn({ type, ...event }));
  return { run, settle, show, location, history, element, open, click, fire };
}

test('the borrow link and the edition are those of the card, and change with the library', async () => {
  const p = await page(), link = html => /<a class="(?:route borrow|mainbtn)" href="([^"]+)"/.exec(html)?.[1], edition = html => /<b>Vydání<\/b> ([^<]+)/.exec(html)?.[1];
  const both = at => {
    const card = p.run('candidateCard(D.byBook.ma)'), html = p.show('ma');
    assert.equal(link(html), link(card), at);
    assert.equal(edition(html), edition(card), at);
    return [link(html), edition(html)];
  };
  assert.deepEqual(both('one of several ids'), ['https://katalog.mekvalmez.cz/records/a', '1999']);
  p.run("Object.assign(D.byBook.ma.cz, { recordUrl: 'https://katalog.mekvalmez.cz/records/b', year: 2001, translator: 'Jan Novák' })");
  assert.deepEqual(both('the known id'), ['https://katalog.mekvalmez.cz/records/b', '2001, přel. Jan Novák']);
  await p.run("readerSetLibrary('knir')");
  await p.settle();
  assert.deepEqual(both('another library'), ['https://katalog.knir.cz/records/7', '2010']);
});

test('a held book says that the catalogue knows whether it is free', async () => {
  const html = (await page()).show('ma');
  assert.match(html, /badge held.*Ve vaší knihovně.*Knihovna Valašské Meziříčí.*Jestli je zrovna volná, ukáže katalog\..*Otevřít v katalogu knihovny/);
  assert.doesNotMatch(html, /Meziknihovní/);
});

test('a book held elsewhere has the paid loan and its libraries, the same region first, and no borrow link', async () => {
  const p = await page(), html = p.show('jinde');
  assert.match(html, /Meziknihovní výpůjčka, placená.*V tisku ji má 4 knihovny/);
  assert.doesNotMatch(html, /route borrow|Ve vaší knihovně/);
  assert.deepEqual([...p.run("detailHolders('jinde').map(l => l.code)")], ['knir', 'ustav', 'mkp', 'mkbrno']);
  assert.match(html, /Record\/mkp\.6"[^>]*>Knihovna Rožnov ↗<\/a> <span>Rožnov · ve vašem kraji/);
  assert.match(html, /Record\/mkp\.5"[^>]*>Knihovna Praha/);
});

test('a book nobody is known to hold says what we know, and an e-book is a way of its own', async () => {
  const p = await page();
  assert.match(p.show('nikde'), /V tisku ji nemá žádná knihovna.*href="https:\/\/www\.knihovny\.cz\/Record\/palmknihy\.1"/);
  assert.doesNotMatch(p.show('nikde'), /pokud vaše knihovna/);
  assert.match((await page('knir')).show('nikde'), /pokud vaše knihovna e-knihy půjčuje/);
  assert.match(p.show('hledana'), /Nevíme, které knihovny tuto knihu mají/);
  assert.match(p.show('dalsi'), /ještě nehledali/);
});

test('without a library the page offers the choice and all who hold the book', async () => {
  assert.match((await page(null)).show('jinde'), /data-library.*V tisku ji má 4 knihovny/);
});

test('tags that give the plot away wait for the button', async () => {
  const p = await page();
  assert.doesNotMatch(p.show('ma'), /dttags/);
  p.run("D.profiles['c:ma'] = { a: 1, b: 3 }; D.profileTags = { a: { label: 'vesmír', group: 'Setting' }, b: { label: 'smrt dítěte', group: 'Sensitive', spoiler: true } }");
  assert.match(p.show('ma'), /Prostředí.*vesmír.*data-detail-tell/);
  assert.doesNotMatch(p.show('ma'), /smrt dítěte|Citlivá témata/);
  p.run("detailTold = 'ma'");
  assert.match(p.show('ma'), /Citlivá témata.*smrt dítěte/);
  assert.doesNotMatch(p.show('ma'), /data-detail-tell/);
  p.run("D.profileTags.b.spoiler = false; detailTold = null");
  assert.doesNotMatch(p.show('ma'), /data-detail-tell/);
});

test('a series opens at its first volume, whose page lists the others', async () => {
  const p = await page();
  assert.deepEqual(['s:s1', 'c:ma', 'r:ma', 'rs:s1', 'c:neni', 's:neni'].map(id => p.run(`detailLink('${id}')`)), ['#kniha-prvni', '#kniha-ma', '', '', '', '']);
  assert.match(p.show('prvni'), /Série: Cyklus.*Ve vaší knihovně 1 z 2.*aria-current="page">.*Kniha prvni <small>\(tato kniha\).*data-vol="c:druha"/);
  p.run("VOLUME_LISTS.set('s1|prvni', { open: 'c:druha' })");
  assert.match(p.show('prvni'), /Kniha druha.*href="#kniha-druha">O knize/);
});

test('the address decides what is drawn, and an unknown key offers the search', async () => {
  const p = await page(), view = () => p.element('view').innerHTML;
  assert.equal(p.run("detailOpen('#read')"), false);
  p.location.hash = '#kniha-ma';
  assert.equal(p.run('detailOpen(location.hash)'), true);
  assert.match(view(), /id="dttitle"[^>]*>Kniha ma</);
  assert.equal(p.open.has('detail-open'), true);
  assert.equal(p.run('document.title'), 'Kniha ma · Co číst dál');
  assert.equal(p.run('state.view'), 'candidates');
  assert.equal(p.history.state.app, true);
  // What a shared link starts with, so that its back button never leaves the page.
  p.history.state = { app: false };
  p.run('detailOpen(location.hash)');
  assert.equal(p.history.state.app, false);
  for (const key of ['neni', '%E0', 'constructor']) {
    p.location.hash = '#kniha-' + key;
    assert.equal(p.run('detailOpen(location.hash)'), true);
    assert.match(view(), /Tuhle knihu tu nemáme.*data-detail-search/s, key);
  }
});

test('leaving a book draws the list again, also when it was the open one', async () => {
  const p = await page();
  p.location.hash = '#kniha-ma';
  p.run('detailOpen(location.hash)');
  p.location.hash = '#candidates';
  assert.equal(p.run('detailOpen(location.hash)'), true);
  assert.doesNotMatch(p.element('view').innerHTML, /dttitle/);
  assert.equal(p.open.has('detail-open'), false);
  assert.equal(p.run('document.title'), 'Co číst dál');
  assert.equal(p.run("detailOpen('#candidates')"), false);
});

test('a similar list or a map still loading does not cover the book opened meanwhile', async () => {
  for (const [opened, shown] of [[false, 1], [true, 0]]) {
    const p = await page();
    p.run("globalThis.shown = 0; mapAfter({ textContent: '' }, () => new Promise(done => { globalThis.loaded = done; }), () => { shown++; })");
    if (opened) {
      p.location.hash = '#kniha-ma';
      p.run('detailOpen(location.hash)');
    }
    p.run('loaded()');
    await p.settle();
    assert.equal(p.run('shown'), shown);
  }
});

test('similar books that came for another book fill the place that waits for them', async () => {
  const p = await page(), box = p.element('dtsimilar');
  p.run('detailNearest = () => []; D.sim = {}');
  box.innerHTML = 'drawn';
  box.querySelector = () => null;
  p.run('detailWatch(D.byBook.ma)');
  assert.equal(box.innerHTML, 'drawn');
  box.querySelector = () => ({});
  p.run('detailWatch(D.byBook.ma)');
  assert.match(box.innerHTML, /dttiles/);
});

test('the link to the open book is not followed, so the way back stays', async () => {
  const p = await page(), link = hash => ({ hash, closest: () => null });
  p.location.hash = '#kniha-ma';
  p.run('detailOpen(location.hash)');
  const same = { 'a[href^="#kniha-"]': link('#kniha-ma') }, other = { 'a[href^="#kniha-"]': link('#kniha-jinde') };
  p.click(same);
  assert.equal(same.stopped, true);
  assert.equal(p.history.state.app, true);
  p.click(other);
  assert.equal(other.stopped, undefined);
  assert.equal(p.history.state.y, 0);
});

test('a book closes the filter sheet, which would keep the page from scrolling', async () => {
  const p = await page();
  p.run('globalThis.sheet = true; fsOpen = on => { sheet = on; }');
  p.location.hash = '#kniha-ma';
  p.run('detailOpen(location.hash)');
  assert.equal(p.run('sheet'), false);
});

test('the series list tells a volume not finished from one that was read', async () => {
  const p = await page(), review = score => p.run(`D.taste.model.reviews['c:prvni'] = { score: ${JSON.stringify(score)} }`);
  review(null);
  assert.match(p.show('druha'), /Kniha prvni<\/span><span class="slstate ">nedočteno</);
  review('endorse');
  assert.match(p.show('druha'), /Kniha prvni<\/span><span class="slstate read"><span aria-hidden="true">✓<\/span> přečteno</);
});

test('the address of a book that comes while a list loads is kept', async () => {
  const p = await page();
  p.run('globalThis.kept = D; D = null');
  assert.equal(p.run("detailOpen('')"), false);
  p.location.hash = '#kniha-ma';
  assert.equal(p.run('detailOpen(location.hash)'), true);
  // What boot() does once its data are there.
  p.run("D = kept; setView('candidates')");
  assert.equal(p.location.hash, '#kniha-ma');
  assert.match(p.element('view').innerHTML, /id="dttitle"[^>]*>Kniha ma</);
  assert.equal(p.history.state.app, true);
  p.run("setView('candidates')");
  assert.equal(p.location.hash, '#candidates');
  assert.doesNotMatch(p.element('view').innerHTML, /dttitle/);
});

// A page whose list still loads, with the address of a book that came meanwhile. arrive() is what boot() does once its data are there.
async function bootingPage(at = null) {
  const p = await page();
  p.run("globalThis.kept = D; D = null; detailOpen('')");
  Object.assign(p.location, { hash: '#kniha-ma' });
  p.history.state = at;
  p.run('detailOpen(location.hash)');
  return { ...p, arrive: () => p.run("D = kept; setView('candidates')") };
}

test('a book opens after a first load that failed', async () => {
  const p = await bootingPage();
  p.element('banners').innerHTML = 'failed';
  p.run("load = async () => { D = kept; }; restoreView = () => setView('candidates')");
  assert.equal(p.run("detailOpen('#read')"), true);
  assert.equal(p.run('detailOpen(location.hash)'), true);
  await p.settle();
  assert.match(p.element('view').innerHTML, /id="dttitle"[^>]*>Kniha ma</);
  assert.equal(p.element('banners').innerHTML, '');
  p.run("setView('candidates')");
  assert.equal(p.location.hash, '#candidates');
});

test('a tab pressed during the first load wins over the book asked for before it', async () => {
  const p = await bootingPage();
  p.location.hash = '#read';
  p.click({ '.tab': {} });
  p.arrive();
  assert.equal(p.location.hash, '#candidates');
  assert.doesNotMatch(p.element('view').innerHTML, /dttitle/);
});

test('a book kept from the first load closes the filter sheet and opens at its stored place', async () => {
  const p = await bootingPage({ app: true, y: 700 });
  p.run('globalThis.sheet = true; globalThis.place = null; fsOpen = on => { sheet = on; }; scrollTo = (x, y) => { place = y; }');
  p.arrive();
  await p.settle();
  assert.deepEqual([p.run('sheet'), p.run('place')], [false, 700]);
});

test('a book that loads with the page opens at its stored place, with the focus on its title', async () => {
  for (const [state, place] of [[{ app: true, y: 700 }, 700], [null, 0]]) {
    const p = await page();
    p.run("globalThis.kept = D; D = null; load = async () => { D = kept; }; restoreView = () => setView('candidates'); globalThis.place = null; scrollTo = (x, y) => { place = y; }");
    let focused = false;
    p.element('dttitle').focus = () => { focused = true; };
    p.location.hash = '#kniha-ma';
    p.history.state = state;
    p.run('detailOpen(location.hash)');
    await p.settle();
    assert.deepEqual([p.run('place'), focused], [place, true]);
  }
});

test('a similar list opened from a book is told so before it is drawn', async () => {
  const p = await page();
  p.location.hash = '#kniha-ma';
  p.run('detailOpen(location.hash); globalThis.started = null; mapReady = async () => {}; mapStart = (...given) => { started = given; }');
  p.click({ '[data-detail-similar]': { dataset: { detailSimilar: 'books' }, textContent: '' } });
  await p.settle();
  assert.equal(p.run('JSON.stringify(started)'), '["books","c:ma",true]');
});

// A book opened at 700 while the page is only as high as max allows; grow(max) is a late part that makes it higher.
async function heldPage() {
  const p = await page();
  p.run(`globalThis.max = 200; globalThis.watching = false; globalThis.lateParts = [{ closest: () => null }];
    document.querySelectorAll = selector => selector.includes('data-late') ? lateParts : [];
    document.documentElement = { style: {}, get scrollHeight() { return max; } };
    scrollTo = (x, y) => { scrollY = Math.min(y, max); };
    ResizeObserver = class { constructor(fn) { globalThis.resized = fn; } observe() { watching = true; } disconnect() { watching = false; } };`);
  p.location.hash = '#kniha-ma';
  p.history.state = { app: true, y: 700 };
  p.run('detailOpen(location.hash)');
  return { ...p, grow: max => p.run(`max = ${max}; if (watching) resized()`) };
}

test('a book returns to its stored place as its late parts come, and stops once all are there', async () => {
  const p = await heldPage();
  assert.equal(p.run('scrollY'), 200);
  p.grow(500);
  assert.equal(p.run('scrollY'), 500);
  p.grow(900);
  assert.deepEqual([p.run('scrollY'), p.run('watching')], [700, true]);
  p.run('lateParts = []');
  p.grow(1000);
  assert.equal(p.run('watching'), false);
});

test('similar books that wait below the reached place do not hold it', async () => {
  const p = await heldPage();
  p.run("lateParts = [{ closest: selector => selector === '#dtsimilar' ? {} : null }]");
  p.grow(500);
  assert.equal(p.run('watching'), true);
  p.grow(900);
  assert.equal(p.run('watching'), false);
});

test('the stored place is given up when the reader takes over or another page is drawn', async () => {
  for (const take of [p => p.fire('wheel'), p => p.fire('pointerdown'), p => p.fire('keydown', { key: 'PageDown' }),
    p => p.fire('keydown', { key: 'Home', ctrlKey: true }), p => p.fire('keydown', { key: 'ArrowUp', metaKey: true }), p => p.run("setView('candidates')")]) {
    const p = await heldPage();
    take(p);
    p.grow(900);
    assert.deepEqual([p.run('scrollY'), p.run('detailHeld')], [200, null]);
  }
});

test('a scroll of the reader gives the stored place up, one that comes with a new height does not', async () => {
  const p = await heldPage();
  p.fire('scroll');
  p.run('max = 500; scrollY = 300');
  p.fire('scroll');
  p.grow(500);
  assert.equal(p.run('scrollY'), 500);
  p.run('scrollY = 0');
  p.fire('scroll');
  p.grow(900);
  assert.deepEqual([p.run('scrollY'), p.run('detailHeld')], [0, null]);
});

test('the browser does not scroll on its own while a book returns to its place, and does again for a list', async () => {
  const p = await heldPage(), anchor = () => p.run('document.documentElement.style.overflowAnchor');
  assert.deepEqual([anchor(), p.history.scrollRestoration], ['none', 'manual']);
  p.fire('wheel');
  assert.deepEqual([anchor(), p.history.scrollRestoration], ['', 'manual']);
  p.run("setView('candidates')");
  assert.equal(p.history.scrollRestoration, 'auto');
});

test('a list gone back to gets the way of the browser to its place again', async () => {
  const p = await heldPage();
  Object.assign(p.history, { state: { app: true, y: 0 }, scrollRestoration: 'manual' });
  p.location.hash = '#candidates';
  p.run('detailOpen(location.hash)');
  assert.equal(p.history.scrollRestoration, 'auto');
});

test('a page that gets lower above the book does not give the stored place up, and a scroll of the reader after it does', async () => {
  const p = await heldPage();
  p.run('max = 150; scrollY = 150');
  p.fire('scroll');
  p.grow(150);
  assert.notEqual(p.run('detailHeld'), null);
  p.run('scrollY = 20');
  p.fire('scroll');
  p.grow(900);
  assert.deepEqual([p.run('scrollY'), p.run('detailHeld')], [20, null]);
});

test('a similar list opened from a book has no way back of the browser, the list of a tab after it has', async () => {
  const p = await heldPage();
  p.run("mapReady = async () => {}; mapStart = () => setView('similar')");
  p.click({ '[data-detail-similar]': { dataset: { detailSimilar: 'books' }, textContent: '' } });
  await p.settle();
  assert.deepEqual([p.run('detailDrawn'), p.run('state.view'), p.history.scrollRestoration], [false, 'similar', 'manual']);
  p.run("setView('candidates')");
  assert.equal(p.history.scrollRestoration, 'auto');
});

test('a list drawn in place of a similar one on a reload gets the way back of the browser only once the page has loaded', async () => {
  const p = await page();
  p.run("document.readyState = 'interactive'");
  p.history.scrollRestoration = 'manual';
  p.run("setView('candidates')");
  await p.settle();
  assert.equal(p.history.scrollRestoration, 'manual');
  p.fire('load');
  await new Promise(done => setTimeout(done, 5));
  assert.equal(p.history.scrollRestoration, 'auto');
});

test('a reload by keyboard keeps the place not reached yet', async () => {
  const p = await heldPage();
  for (const event of [{ key: 'F5' }, { key: 'Control', ctrlKey: true }, { key: 'r', ctrlKey: true }, { key: 'ArrowLeft', altKey: true }, { key: 'PageDown', ctrlKey: true }]) p.fire('keydown', event);
  p.grow(900);
  assert.equal(p.run('scrollY'), 700);
});

test('a book stores its place once the reader stops scrolling, but not while it is still brought to one; a list does not', async () => {
  const p = await heldPage(), scrolled = async () => {
    p.fire('scroll');
    await new Promise(done => setTimeout(done, 350));
  };
  await scrolled();
  assert.equal(p.history.state.y, 700);
  p.run('scrollY = 50');
  await scrolled();
  assert.deepEqual([p.history.state.y, p.history.state.app], [50, true]);
  p.history.state = null;
  await scrolled();
  assert.equal(p.history.state, null);
  p.run("setView('candidates')");
  p.history.state = { app: true };
  await scrolled();
  assert.equal(p.history.state.y, undefined);
});

test('the focus stays in the review sheet that opened again after a sign-in', async () => {
  const p = await page();
  let focused = false;
  p.element('dttitle').focus = () => { focused = true; };
  p.location.hash = '#kniha-ma';
  p.run('RV = {}; detailOpen(location.hash)');
  assert.equal(focused, false);
  p.run('RV = null; detailOpen(location.hash)');
  assert.equal(focused, true);
});
