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
const standIn = own => new Proxy(own, { get: (o, key) => key in o ? o[key] : anything() });

const library = (code, more = {}) => ({ code, name: 'Knihovna ' + code, town: code, region: 'Kraj', public: true, ...more });
const DATA = {
  'libraries.json': { at: '2026-12-29', libraries: [library('mkp'), library('mkvalmez', { ebooks: true }), library('knir')] },
  'popular.json': { doma: 2, domae: 2, jinde: 3, jindee: 1, elektro: 0, nikde: 0 },
  'ebooks.json': { domae: 'palmknihy.1', jindee: 'palmknihy.2', elektro: 'palmknihy.3' },
  'held/mkvalmez.json': ['doma', 'domae'],
  'held/knir.json': [],
};
const EDITIONS = {
  doma: [{ r: 'mkp.1', l: [0] }, { r: 'mkp.2', l: [0, 1], y: 1999 }], domae: [{ r: 'mkp.3', l: [1] }],
  jinde: [{ r: 'mkp.4', l: [0] }, { r: 'mkp.5', l: [0] }], jindee: [{ r: 'mkp.6', l: [0] }],
};
const BOOKS = ['doma', 'domae', 'jinde', 'jindee', 'elektro', 'nikde', 'neznama'];

async function page(chosen, { broken = false, loaded = true } = {}) {
  const stored = new Map(chosen ? [['bookshelf.library', chosen]] : []), listeners = {}, els = {};
  const element = id => els[id] ||= standIn({ id, checked: false, value: '', innerHTML: '', contains: () => false, addEventListener() {} });
  const context = vm.createContext({
    document: standIn({
      getElementById: element, activeElement: null, querySelectorAll: () => [],
      addEventListener: (type, fn) => { (listeners[type] ||= []).push(fn); },
    }),
    localStorage: { getItem: k => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v) },
    sessionStorage: anything(), history: anything(), matchMedia: () => anything(), IntersectionObserver: anything(),
    navigator: { userAgent: '' }, location: { hostname: 'x', protocol: 'http:', hash: '', search: '' },
    addEventListener() {}, Event, CustomEvent, URL, URLSearchParams, TextEncoder, TextDecoder, setTimeout, clearTimeout,
    console: { ...console, error() {} },
    fetch: async path => {
      const name = path.replace('data/', ''), body = name === 'manifest.json' ? Object.fromEntries(Object.keys(DATA).map(n => [n, n])) : DATA[name];
      return body && !broken ? { ok: true, status: 200, json: async () => structuredClone(body) } : { ok: false, status: 404 };
    },
  });
  context.window = context;
  for (const name of files) vm.runInContext(read(name), context, { filename: name });
  const run = code => vm.runInContext(code, context);
  Object.assign(context, { KEYS: BOOKS, EDITIONS });
  run(`render = () => {};
    { const books = KEYS.map(key => ({ key, cache: { czTitle: key, title: key, author: 'Autor' }, media: { pitch: 'Popis.', treasure: 'Poklad' }, cz: {}, before: [], tags: [],
        flags: FLAG.tips, belief: null, taste: null, est: null, mid: -1, hay: key, genre: '', form: '', audience: 'adult', origin: '' }));
      D = { books, byBook: Object.fromEntries(books.map(b => [b.key, b])), seriesOf: {}, series: {}, seriesMedia: {}, taste: null, readCtx: { RF: {} } }; }
    globalThis.details = () => KEYS.forEach(key => DETAILS.ready.add(detailsFile('c:' + key)));
    globalThis.where = () => KEYS.forEach(key => WHERE.set(whereFile(key), { ...WHERE.get(whereFile(key)), ...(EDITIONS[key] && { [key]: EDITIONS[key] }) }));`);
  if (loaded) run('details(); where()');
  listeners['app-start'].forEach(fn => fn());
  for (let i = 0; i < 50; i++) await new Promise(setImmediate);
  const words = html => html.replace(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim();
  return {
    run, words, click: target => listeners.click.forEach(fn => fn({ target })),
    line: key => words(run(`whereWords(D.byBook.${key})`)), main: (key, how = '') => run(`borrowMain(D.byBook.${key}${how && ', ' + how})`),
    card: key => run(`candidateCard(D.byBook.${key})`),
  };
}

const LOAN = 'Jen v jiné knihovně · meziknihovní výpůjčka se platí', RECORD = 'https://www.knihovny.cz/Record/';
const button = html => { const m = /^<a class="mainbtn( outlined)?" href="([^"]+)"[^>]*>(.*)<\/a>$/.exec(html); return m && [m[3], m[2], m[1] ? 'outlined' : 'filled']; };

test('the line and the main button say where a book is to be had', async () => {
  const p = await page('mkvalmez');
  assert.equal(p.line('doma'), '✓ Ve vaší knihovně');
  assert.deepEqual(button(p.main('doma')), ['Vypůjčit ↗', RECORD + 'mkp.2', 'filled']);
  assert.equal(p.line('jinde'), LOAN);
  assert.deepEqual(button(p.main('jinde')), ['Najít na Knihovny.cz ↗', RECORD + 'mkp.4', 'outlined']);
  assert.equal(p.line('elektro'), 'E-kniha · půjčí ji vaše knihovna');
  assert.deepEqual(button(p.main('elektro')), ['Půjčit e-knihu ↗', RECORD + 'palmknihy.3', 'filled']);
  for (const key of ['nikde', 'neznama']) {
    assert.equal(p.line(key), 'Nevíme, které knihovny ji mají');
    assert.equal(p.main(key), '');
  }
});

test('a book in print and as an e-book keeps the line and the button of the print, with a link to the e-book', async () => {
  const p = await page('mkvalmez');
  assert.equal(p.line('domae'), '✓ Ve vaší knihovně · také e-kniha ↗');
  assert.match(p.run('whereWords(D.byBook.domae)'), /<a href="[^"]*palmknihy\.1"[^>]*>také e-kniha ↗<\/a>/);
  assert.equal(button(p.main('domae'))[0], 'Vypůjčit ↗');
  assert.equal(p.line('jindee'), LOAN + ' · také e-kniha ↗');
  assert.equal(button(p.main('jindee'))[1], RECORD + 'mkp.6');
});

test('an e-book is promised only when the library is known to lend e-books', async () => {
  for (const chosen of ['knir', null]) {
    const p = await page(chosen);
    assert.equal(p.line('elektro'), 'E-kniha · pokud vaše knihovna e-knihy půjčuje');
    assert.equal(button(p.main('elektro'))[2], 'outlined');
  }
});

test('without a library nothing is claimed of a printed book', async () => {
  const p = await page(null);
  for (const key of ['doma', 'jinde', 'nikde']) assert.equal(p.run(`whereWords(D.byBook.${key})`) + p.main(key), '');
});

test('data of the libraries that did not load leave every book unknown, and without a library say nothing', async () => {
  const p = await page('mkvalmez', { broken: true });
  assert.equal(p.run('Library.fault'), true);
  for (const key of BOOKS) assert.deepEqual([p.line(key), p.main(key)], ['Nevíme, které knihovny ji mají', '']);
  const none = await page(null, { broken: true });
  for (const key of BOOKS) assert.equal(none.line(key) + none.main(key), '');
});

test('the main button keeps its place, unseen and with the same words, until its address is there', async () => {
  const p = await page('mkvalmez', { loaded: false });
  const waits = (key, words) => {
    assert.match(p.main(key), new RegExp(`<span class="mainbtn" aria-hidden="true">${words} ↗</span>`));
    assert.doesNotMatch(p.main(key), /href/);
  };
  waits('doma', 'Vypůjčit');
  waits('jinde', 'Najít na Knihovny.cz');
  assert.ok(button(p.main('elektro')));
  p.run('where()');
  waits('doma', 'Vypůjčit');
  assert.ok(button(p.main('jinde')));
  p.run('details()');
  assert.ok(button(p.main('doma')));
});

test('a loan can have other words on its button, which change no other button', async () => {
  const p = await page('mkvalmez'), how = "{ loan: 'Půjčit meziknihovně' }";
  assert.deepEqual(button(p.main('jinde', how)), ['Půjčit meziknihovně ↗', RECORD + 'mkp.4', 'outlined']);
  assert.equal(button(p.main('doma', how))[0], 'Vypůjčit ↗');
  assert.match((await page('mkvalmez', { loaded: false })).main('jinde', how), /aria-hidden="true">Půjčit meziknihovně ↗/);
});

test('a card goes from the title over the estimate, the description and the line to the buttons', async () => {
  const p = await page('mkvalmez');
  p.run('D.taste = { fit: { few: true } }');
  const card = p.card('doma'), at = ['class="bk-title"', 'class="bk-author"', 'class="score"', 'data-info', 'class="badges"', 'class="infopanel"', 'class="pitch"',
    'class="where in"', 'class="mainbtn"', 'data-planslot="doma"', 'data-review="doma"'].map(part => card.indexOf(part));
  assert.ok(at.every((x, i) => x > (at[i - 1] ?? -1)), at.join());
  assert.doesNotMatch(card, /class="access"|class="badge held"/);
});

test('without the account and the plan a card of an unknown book has an empty row, which the styles hide', async () => {
  const p = await page('mkvalmez');
  assert.match(p.card('nikde'), /<div class="cardacts"><span data-planslot="nikde"><\/span><\/div>/);
  assert.match(read('css/library.css'), /\.cardacts:not\(:has\(button, \.mainbtn\)\) \{ display: none; \}/);
});

test('a card in the plan says so and takes the book out again', async () => {
  const p = await page('mkvalmez');
  p.run("Reader.plan = { 'c:doma': { state: 'want', position: 1 }, 'c:jinde': { state: 'reading', position: 1 } }");
  assert.match(p.run("planSlotHtml('doma')"), /planned" data-plan="out\|doma" aria-label="V plánu, odebrat z plánu">.*V plánu<\/button>$/);
  assert.match(p.run("planSlotHtml('jinde')"), /data-plan="open\|jinde">.*Právě čtu<\/button>$/);
  assert.match(p.run("planSlotHtml('nikde')"), /data-plan="add\|nikde"/);
  assert.doesNotMatch(p.run("['doma', 'jinde', 'nikde'].map(planSlotHtml).join('')"), /aria-pressed/);
});

test('"i" stands beside the estimate only when there is a reason or an edition', async () => {
  const p = await page('mkvalmez');
  assert.match(p.card('doma'), /<div class="score">—<\/div><button [^>]*data-info aria-expanded="false" aria-label="Proč a které vydání"/);
  assert.match(p.card('doma'), /<div class="infopanel" hidden><p class="edition"><b>Vydání<\/b> 1999/);
  assert.doesNotMatch(p.card('jinde'), /data-info|infopanel/);
  p.run("Object.assign(D.byBook.jinde, { taste: { veto: 'x' }, blocked: 'nuda' })");
  assert.match(p.card('jinde'), /data-info.*<div class="infopanel" hidden><p class="why">Knihu blokuje rys <b>nuda<\/b>/s);
});

test('"i" opens and closes its panel and says so', async () => {
  const p = await page('mkvalmez'), panel = { hidden: true }, said = [];
  const info = { closest: () => ({ querySelector: () => panel }), setAttribute: (name, value) => said.push(`${name}=${value}`) };
  const target = { closest: wanted => wanted === '[data-info]' ? info : null };
  p.click(target);
  assert.equal(panel.hidden, false);
  p.click(target);
  assert.equal(panel.hidden, true);
  assert.deepEqual(said, ['aria-expanded=true', 'aria-expanded=false']);
});

test('no card and no page file shows what is to be found in a book', async () => {
  const p = await page('mkvalmez');
  assert.doesNotMatch(p.card('doma'), /Poklad|najdete/);
  for (const name of [...files, 'app.js', 'index.html', 'css/base.css', 'css/detail.css', 'css/library.css', 'css/similar.css']) {
    assert.doesNotMatch(read(name), /Co v knize najdete|treasure|has-tips/, name);
  }
});
