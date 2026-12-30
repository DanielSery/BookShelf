import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const files = [...read('index.html').matchAll(/<script src="([^"?]+)[^"]*"><\/script>/g)].map(m => m[1]).filter(name => name !== 'app.js');

// Any read, write or call on it succeeds; what is set on a stand-in stays.
const anything = () => new Proxy(function () {}, {
  get: (_, key) => key === Symbol.toPrimitive ? () => '' : key === Symbol.iterator ? [][Symbol.iterator] : key === 'then' ? undefined : anything(),
  set: () => true, apply: () => anything(), construct: () => anything(),
});
const standIn = own => new Proxy(own, { get: (o, key) => key in o ? o[key] : anything() });

const TAGS = [
  ['dragons', 'draci', 'Kind'], ['sea', 'moře a lodě', 'Setting'], ['suicide', 'sebevražda', 'Sensitive', { scored: false }],
  ['child-death', 'smrt dítěte', 'Sensitive', { spoiler: true, scored: false }],
];
// key, Czech title, title, author, genre, tags of the profile, marks
const BOOKS = [
  ['drak', 'Dračí let', 'Dragonflight', 'Anne McCaffrey', 'sf', [0]],
  ['patrani', 'Dračí pátrání', 'Dragonquest', 'Todd McCaffrey', 'sf', [0]],
  ['more', 'Moře', 'The Sea', 'John Banville', 'litfic', [1, 2]],
  ['znameni', 'Dobrá znamení', 'Good Omens', 'Terry Pratchett a Neil Gaiman', 'fantasy', [3]],
  ['zeme', 'Úžasná Zeměplocha', 'Discworld', 'Terry Pratchett', 'fantasy', []],
  ['dravec', 'Ostříž', 'Kestrel', 'Dragan Čapek', 'historical', []],
  ['stop', 'Zakázaná', 'Banned', 'Jan Drahý', 'horror', [2]],
];
const column = at => BOOKS.map(b => b[at]);
const LIST = {
  ttl: {}, dates: [], markers: [{ id: 'never', kind: 'veto', label: 'never' }], tags: TAGS,
  books: { key: column(0), czTitle: column(1), title: column(2), author: column(3), genre: column(4), profile: column(5).map(list => list.map(t => 3 * t + 1)),
    markers: BOOKS.map(b => b[0] === 'stop' ? [2] : null), flags: BOOKS.map(() => 1), form: BOOKS.map(() => 'novel') },
  read: { key: ['stara-kniha'], genre: ['family'], form: ['novel'], profile: [[1]] },
  series: { id: ['pern'], kind: ['series'], name: ['Drakeni z Pernu'], nameEn: ['Pern'], volumes: [2], members: [[['drak', 1], ['patrani', 2]]], read: [[]], flags: [1] },
};
const SITE = {
  'data/manifest.json': { 'list.json': 'list.json', 'search.json': 'search.json' }, 'data/list.json': LIST,
  'data/search.json': { drak: 'jezdci vlakna', more: 'vdovec vzpomina', zeme: 'mag turista', stop: 'vzpomina' },
  'book-reviews.json': { reviews: { 'r:stara-kniha': { title: 'Stará kniha', author: 'Eva Nová', score: 'recommend', at: '2026-12-01' } } },
};

async function page(site = SITE, kept = {}) {
  const els = {}, asked = [], listeners = {}, past = [{ state: null }];
  const element = id => els[id] ||= standIn({ id, value: '', checked: false, hidden: false, innerHTML: '', textContent: '', addEventListener() {}, options: [] });
  const context = vm.createContext({
    document: standIn({ getElementById: element, activeElement: null, addEventListener() {}, querySelectorAll: () => [] }),
    localStorage: { getItem: k => kept[k] ?? null, setItem() {} }, sessionStorage: anything(),
    history: { get state() { return past.at(-1).state; }, pushState: state => past.push({ state }), replaceState: state => { past.at(-1).state = state; },
      back() { past.pop(); (listeners.popstate || []).forEach(fn => fn()); } },
    matchMedia: () => ({ matches: false, addEventListener() {} }), IntersectionObserver: anything(), navigator: { userAgent: '' },
    location: { hostname: 'x', protocol: 'http:', hash: '', search: '' }, addEventListener: (type, fn) => (listeners[type] ||= []).push(fn), scrollTo() {}, scrollY: 0,
    Event, CustomEvent, URL, URLSearchParams, TextEncoder, TextDecoder, setTimeout() {}, clearTimeout() {}, console: { ...console, error() {} },
    fetch: async path => { asked.push(path); return path in site ? { ok: true, status: 200, json: async () => structuredClone(site[path]) } : { ok: false, status: 500 }; },
  });
  context.window = context;
  for (const name of files) vm.runInContext(read(name), context, { filename: name });
  const run = code => vm.runInContext(code, context), json = code => JSON.parse(run(`JSON.stringify(${code})`));
  run('globalThis.drawn = 0; render = () => { drawn++; }; globalThis.told = []; rvToast = text => told.push(text)');
  await run('load()');
  const list = text => json(`searchGroups(${JSON.stringify(text)}).map(g => [g.title, g.rows.map(r => r.label)])`);
  const shown = (...terms) => {
    run(`state.terms = ${JSON.stringify(terms)}`);
    return json(`(state.view === 'read' ? groupReadSeries(D.read.rows).filter(readFilter()) : groupSeries(D.books).filter(candidateFilter(() => true))).map(b => b.s ? b.s.id : b.key)`);
  };
  return { run, json, list, shown, element, asked, site, past };
}

test('the list groups what a word can mean, and what starts with it comes first', async () => {
  const p = await page();
  assert.deepEqual(p.list('dra'), [
    ['Štítek', ['draci']], ['Autor', ['Dragan Čapek', 'Jan Drahý']], ['Kniha', ['Dračí let', 'Dračí pátrání', 'Drakeni z Pernu']],
    ['Popis', ['Hledat „dra“ v popisech']],
  ]);
  assert.deepEqual(p.list('fan').map(([title]) => title), ['Žánr', 'Popis']);
  assert.deepEqual(p.list('d'), []);
});

test('letters match without accents, at the start of a word and in any order of the words', async () => {
  const p = await page(), found = text => p.list(text).flatMap(([, rows]) => rows).slice(0, -1);
  assert.deepEqual(found('ČAPEK'), ['Dragan Čapek']);
  assert.deepEqual(found('capek dragan'), ['Dragan Čapek']);
  assert.deepEqual(found('apek'), []);
  assert.deepEqual(found('zemepl'), ['Úžasná Zeměplocha']);
  assert.deepEqual(found('good om'), ['Dobrá znamení']);
});

test('a group has five entries at most', async () => {
  const p = await page();
  p.run("for (let n = 0; n < 9; n++) D.books.push({ ...D.byBook.zeme, key: 'z' + n }); SEARCH.index = null");
  assert.equal(p.list('uzasna').find(([title]) => title === 'Kniha')[1].length, 5);
});

test('an author stands once, also when two wrote a book, and says how many books there are', async () => {
  const p = await page();
  assert.deepEqual(p.json("searchGroups('pratchett')[0].rows.map(r => [r.t, r.n])"), [['a:Terry Pratchett', 2]]);
  assert.deepEqual(p.json("['Brycz, Pavel', 'Arkady and Boris Strugatsky', 'Kurt Vonnegut, jr.', 'Lee Child & Andrew Child', 'Jan Kotouč, Lucie Lukačovičová', null].map(authorNames)"),
    [['Brycz, Pavel'], ['Arkady and Boris Strugatsky'], ['Kurt Vonnegut, jr.'], ['Lee Child', 'Andrew Child'], ['Jan Kotouč', 'Lucie Lukačovičová'], []]);
});

test('without typing every genre and every tag can be reached, those that spoil a story in the last group only', async () => {
  const p = await page(), first = p.json("searchGroups('')");
  const terms = first[0].rows.map(r => r.t);
  assert.deepEqual([...terms].sort(), ['g:fantasy', 'g:historical', 'g:horror', 'g:litfic', 'g:sf']);
  assert.equal(first[1].rows.at(-1).label, 'Prozrazuje děj');
  for (const row of first[1].rows) {
    p.run(`searchChoose(${JSON.stringify(row)})`);
    const [back, ...tags] = p.json("searchGroups('')[0].rows");
    assert.ok(back.back);
    terms.push(...tags.map(r => r.t));
  }
  assert.deepEqual(terms.filter(t => t[0] === 'p').sort(), ['p:child-death', 'p:dragons', 'p:sea', 'p:suicide']);
  assert.deepEqual(p.list('smrt').map(([title]) => title), ['Popis']);
});

test('a tag chosen in its group becomes a chip', async () => {
  const p = await page();
  p.run("SEARCH.group = 'Setting'; searchChoose(searchGroups('')[0].rows[1])");
  assert.deepEqual(p.json('state.terms'), [['p:sea']]);
  assert.match(p.run("searchRowHtml(searchGroups('mor').find(g => g.title === 'Štítek')?.rows[0] || searchIndex().tags.find(e => e.t === 'p:sea'), 0)"), /moře a lodě.*1 kniha/);
});

test('what is chosen already is not offered again', async () => {
  const p = await page();
  p.run("addTerm('!p:dragons'); addTerm('g:sf')");
  assert.deepEqual(p.list('draci').map(([title]) => title), ['Kniha', 'Popis']);
  assert.equal(p.json("searchGroups('')[0].rows.map(r => r.t)").includes('g:sf'), false);
});

test('each kind of chip alone, joined and with "bez"', async () => {
  const p = await page();
  await p.run('loadSearch()');
  const all = ['pern', 'more', 'znameni', 'zeme', 'dravec'];
  const cases = [
    [['g:sf'], ['pern']], [['p:sea'], ['more']], [['a:Terry Pratchett'], ['znameni', 'zeme']], [['a:Todd McCaffrey'], ['pern']],
    [['d:vzpomíná'], ['more']], [['k:s:pern'], ['pern']],
  ];
  assert.deepEqual(p.shown(), all);
  for (const [any, keys] of cases) {
    assert.deepEqual(p.shown(any), keys, any[0]);
    assert.deepEqual(p.shown(['!' + any[0]]), all.filter(key => !keys.includes(key)), `bez ${any[0]}`);
  }
  assert.deepEqual(p.shown(['g:sf', 'a:Terry Pratchett']), ['pern', 'znameni', 'zeme']);
  assert.deepEqual(p.shown(['a:Terry Pratchett'], ['!a:Neil Gaiman']), ['zeme']);
  assert.deepEqual(p.shown(['g:sf', 'g:litfic'], ['!p:suicide']), ['pern']);
  assert.deepEqual(p.shown(['a:Terry Pratchett'], ['d:mag']), ['zeme']);
});

test('a second genre, author or named card is an alternative, anything else narrows', async () => {
  const p = await page();
  p.run("['g:sf', 'p:sea', 'g:fantasy', 'a:A', 'a:B', 'd:mag', 'g:sf', 'k:s:pern', 'k:r:stara-kniha'].forEach(addTerm)");
  assert.deepEqual(p.json('state.terms'), [['g:sf', 'g:fantasy'], ['p:sea'], ['a:A', 'a:B'], ['d:mag'], ['k:s:pern', 'k:r:stara-kniha']]);
});

test('a tap takes a chip from "a" to "nebo" to "bez" and back', async () => {
  const p = await page(), tap = t => { p.run(`globalThis.now = switchTerm('${t}')`); return [p.run('now'), p.json('state.terms')]; };
  p.run("state.terms = [['g:sf'], ['p:sea'], ['d:mag']]");
  assert.deepEqual(tap('p:sea'), ['p:sea', [['g:sf', 'p:sea'], ['d:mag']]]);
  assert.deepEqual(tap('p:sea'), ['!p:sea', [['g:sf'], ['!p:sea'], ['d:mag']]]);
  assert.deepEqual(tap('d:mag'), ['d:mag', [['g:sf', 'd:mag'], ['!p:sea']]]);
  assert.deepEqual(tap('!p:sea'), ['p:sea', [['g:sf', 'd:mag'], ['p:sea']]]);
  p.run("state.terms = [['g:sf']]");
  assert.deepEqual(tap('g:sf'), ['!g:sf', [['!g:sf']]]);
  assert.deepEqual(tap('!g:sf'), ['g:sf', [['g:sf']]]);
});

test('the page warns that a tag left out can be missing at a book, and says no such thing of a genre', async () => {
  const p = await page(), note = terms => { p.run(`state.terms = ${JSON.stringify(terms)}; renderTerms()`); return p.element('termnote').innerHTML; };
  assert.match(note([['!p:suicide']]), /u méně známých knih chybět.*sebevražda/);
  assert.equal(note([['p:suicide'], ['!g:sf']]), '');
  assert.match(p.element('terms').innerHTML, /<b>bez<\/b> sci-fi/);
});

test('a book opens its page; a series and a read book show only their card, also when blocked', async () => {
  const p = await page(), row = text => p.json(`searchGroups('${text}').find(g => g.title === 'Kniha').rows[0]`);
  assert.equal(row('dobra').page, 'znameni');
  assert.equal(row('drakeni').t, 'k:s:pern');
  assert.equal(row('stara').t, 'k:r:stara-kniha');
  assert.deepEqual(['s:pern', 'r:stara-kniha'].map(id => p.run(`searchView('${id}')`)), ['candidates', 'read']);
  p.run("D.byBook.drak.blocked = 'x'");
  assert.deepEqual(p.shown(['g:sf']), []);
  assert.deepEqual(p.shown(['k:s:pern']), ['pern']);
  p.run("state.view = 'read'");
  assert.deepEqual(p.shown(['k:r:stara-kniha']), ['stara-kniha']);
  assert.deepEqual(p.shown(['k:s:pern']), []);
});

test('a read book that is a volume of a series shows the card of the series', async () => {
  const series = { ...LIST.series, read: [['Stará kniha']] };
  const p = await page({ ...SITE, 'data/list.json': { ...LIST, series } });
  p.run("state.view = 'read'");
  assert.equal(p.json("searchGroups('stara').find(g => g.title === 'Kniha').rows[0]").t, 'k:r:stara-kniha');
  assert.deepEqual(p.shown(['k:r:stara-kniha']), ['pern']);
  assert.deepEqual(p.shown(['!k:r:stara-kniha']), []);
  p.run("state.view = 'candidates'");
  assert.deepEqual(p.shown(['k:r:stara-kniha']), []);
});

test('every book is listed, the best estimate first and those without one last', async () => {
  const p = await page();
  p.run("D.books.forEach((b, i) => { b.est = i % 2 ? null : [10 * i, 10 * i]; b.mid = b.est ? 10 * i : -1; }); D.series = {}; D.seriesOf = {}");
  assert.deepEqual(p.json("sortBy(D.books.filter(b => !b.blocked).filter(candidateFilter(() => true)), 'mid').map(b => b.mid)"), [40, 20, 0, -1, -1, -1]);
});

test('a view saved with a rating, a genre and a tag opens without an error', async () => {
  const p = await page();
  p.run("setView = () => {}; restoreView({ view: 'candidates', minscore: '65', genre: 'sf', tag: 'x', maptag: 'sea', sort: 'mid' })");
  assert.deepEqual(p.json('state.terms'), [['g:sf'], ['p:sea']]);
  assert.equal('minscore' in p.run('captureView()'), false);
  const terms = [['a:Terry Pratchett', 'g:sf'], ['!p:suicide'], ['d:mag'], ['k:s:pern']];
  assert.deepEqual(p.json(`savedTerms(${JSON.stringify({ terms: [...terms, ['!p:gone'], ['k:s:gone'], ['d:'], ['x']] })})`), terms);
});

test('a read book chosen by name waits for the account, and goes when the account does not have it', async () => {
  // Arrange
  const p = await page(SITE, { 'bookshelf.accounts': '1' }), terms = [['k:r:stara-kniha', 'k:rs:gone'], ['g:sf']];
  const saved = () => p.json(`savedTerms(${JSON.stringify({ terms: [...terms, ['k:s:gone']] })})`);

  // Act
  const waiting = saved();
  p.run('state.terms = savedTerms({ terms: [["k:r:stara-kniha"]] }); renderTerms()');
  const chip = p.element('terms').innerHTML;
  p.run(`rvKnown = true; readFill(${JSON.stringify(SITE['book-reviews.json'].reviews)})`);

  // Assert
  assert.deepEqual(waiting, terms);
  assert.match(chip, /přečtená kniha/);
  assert.deepEqual(saved(), [['k:r:stara-kniha'], ['g:sf']]);
  p.run('readFill({})');
  assert.deepEqual(saved(), [['g:sf']]);
});

test('a key held down to clear the text leaves the chips', async () => {
  const p = await page(), press = repeat => p.run(`searchKey({ key: 'Backspace', repeat: ${repeat}, preventDefault() {} })`);
  p.run("state.terms = [['g:sf'], ['p:sea']]");
  press(true);
  assert.deepEqual(p.json('state.terms'), [['g:sf'], ['p:sea']]);
  press(false);
  assert.deepEqual(p.json('state.terms'), [['g:sf']]);
});

test('on a phone Enter tells the number of books once the list is drawn', async () => {
  // Arrange
  const p = await page(), history = p.run('history'), { back } = history;
  let leave;
  history.back = () => { leave = back; };
  p.element('count').textContent = '812 knih';
  p.run("fsAlone = () => {}; render = () => { F('count').textContent = '2 knihy'; }; fsOpen(true)");

  // Act
  p.run("searchKey({ key: 'Enter', preventDefault() {} })");
  const before = p.element('qsay').textContent;
  leave();

  // Assert
  assert.equal(before, '');
  assert.equal(p.element('qsay').textContent, 'Nalezeno: 2 knihy');
});

test('on a phone a second Enter while the screen closes leaves the choice just made', async () => {
  // Arrange
  const p = await page(), history = p.run('history'), { back } = history;
  let leave;
  history.back = () => { leave = back; };
  p.run("fsAlone = () => {}; setView = v => { state.view = v; }; fsOpen(true); SEARCH.rows = [{ t: 'k:r:stara-kniha' }]; SEARCH.at = 0");

  // Act
  p.run("for (let n = 0; n < 2; n++) searchKey({ key: 'Enter', preventDefault() {} })");
  leave();

  // Assert
  assert.equal(p.run('state.view'), 'read');
  assert.match(p.element('qsay').textContent, /^Přidáno: Stará kniha/);
});

test('the descriptions are asked for only once the books are here', async () => {
  const p = await page(), wanted = () => p.asked.includes('data/search.json');
  p.run('globalThis.loaded = D; D = null; searchTyped()');
  assert.deepEqual([wanted(), p.run('searchTexts')], [false, '']);
  p.run('D = loaded');
  await p.run('loadSearch()');
  assert.ok(wanted());
  assert.deepEqual(p.shown(['d:mag']), ['zeme']);
});

test('words in the field look everywhere, as they did', async () => {
  const p = await page(), find = text => { p.element('q').value = text; return p.shown(); };
  await p.run('loadSearch()');
  assert.deepEqual(find('MAG zem'), ['zeme']);
  assert.deepEqual(find('pratch'), ['znameni', 'zeme']);
  assert.deepEqual(find('vlakna'), ['pern']);
});

test('while the descriptions load or fail their entry says so, and the rest works', async () => {
  // Arrange
  const { 'data/search.json': words, ...site } = SITE, p = await page(site), last = () => p.json("searchGroups('mag').at(-1).rows[0]");
  p.run("state.terms = [['d:mag'], ['g:fantasy']]");

  // Act
  const loading = p.run('loadSearch()'), during = last();
  await loading;

  // Assert
  assert.match(during.note, /načítají/);
  assert.match(last().label, /nepodařilo načíst/);
  assert.ok(last().retry);
  assert.match(p.element('termnote').innerHTML, /nepodařilo načíst.*data-texts-retry/);
  assert.deepEqual(p.shown(['d:mag'], ['g:fantasy']), ['znameni', 'zeme']);
  assert.deepEqual(p.shown(['d:mag', 'g:sf']), ['pern']);
  site['data/search.json'] = words;
  await p.run('loadSearch()');
  assert.deepEqual(p.shown(['d:mag'], ['g:fantasy']), ['zeme']);
  assert.equal(last().t, 'd:mag');
});

test('the screen of a phone has an entry of the history, and closing it leaves the page where it was', async () => {
  const p = await page();
  p.run('fsAlone = () => {}');
  for (const close of ['history.back()', 'fsOpen(false)', 'fsOpen(false, () => { globalThis.after = fsShown; })']) {
    p.run('fsOpen(true)');
    assert.deepEqual([p.run('fsShown'), p.past.length, p.run('SEARCH.open')], ['search', 2, true], close);
    p.run(close);
    assert.deepEqual([p.run('fsShown'), p.past.length, p.run('SEARCH.open')], ['', 1, false], close);
  }
  assert.equal(p.run('after'), '');
});

test('the styles have nothing left of the deep dives', () => {
  assert.doesNotMatch(read('css/base.css'), /dossier|badge\.deep/);
});
