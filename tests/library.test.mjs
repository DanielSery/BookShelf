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

const LIBRARIES = {
  at: '2026-12-29', libraries: [
    { code: 'nacr', name: 'Knihovna Národního archivu', town: 'Praha', region: 'Hlavní město Praha', public: false },
    { code: 'mkp', name: 'Městská knihovna v Praze', town: 'Praha', region: 'Hlavní město Praha', public: true, ebooks: true },
    { code: 'mkvalmez', name: 'Městská knihovna Valašské Meziříčí', town: 'Valašské Meziříčí', region: 'Zlínský kraj', public: true, ebooks: true },
    { code: 'knir', name: 'Městská knihovna Rožnov pod Radhoštěm', town: 'Rožnov pod Radhoštěm', region: 'Zlínský kraj', public: true },
  ],
};
// fahrenheit: in both, but its first edition only in Prague; solaris: not in Valašské Meziříčí; volano: only as an e-book;
// nikde: in the catalogue of no library; neznama: in no file.
const HOLDINGS = {
  'libraries.json': LIBRARIES,
  'popular.json': { fahrenheit: 3, solaris: 2, volano: 0, nikde: 0, dil1: 2, dil2: 1 },
  'ebooks.json': { volano: 'palmknihy.1', solaris: 'palmknihy.2' },
  'held/mkvalmez.json': ['fahrenheit', 'dil1'],
  'held/knir.json': ['fahrenheit', 'solaris'],
};
const EDITIONS = {
  fahrenheit: [{ r: 'mkp.1', l: [1] }, { r: 'vkta.70412', l: [1, 2, 3] }, { r: 'knir.9', l: [3] }],
  solaris: [{ r: 'nkp.NKC01-1', l: [1, 3] }],
};
const BOOKS = ['fahrenheit', 'solaris', 'volano', 'nikde', 'neznama', 'dil1', 'dil2'];

// All files of the page but app.js, with made-up holdings and books instead of the shelf.
async function page(library, holdings = HOLDINGS) {
  const stored = new Map(library ? [['bookshelf.library', library]] : []), els = {}, listeners = {}, site = {};
  const element = id => els[id] ||= standIn({
    id, checked: id === 'getmine', value: '', hidden: false, innerHTML: '', contains: () => false, addEventListener() {},
  });
  const context = vm.createContext({
    document: standIn({
      getElementById: element, activeElement: null,
      addEventListener: (type, fn) => { (listeners[type] ||= []).push(fn); }, querySelectorAll: () => [],
    }),
    localStorage: { getItem: k => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v) },
    sessionStorage: anything(), history: anything(), matchMedia: () => anything(), IntersectionObserver: anything(),
    navigator: { userAgent: '' }, location: { hostname: 'x', protocol: 'http:', hash: '', search: '' },
    addEventListener() {}, Event, CustomEvent, URL, URLSearchParams, TextEncoder, TextDecoder, setTimeout, clearTimeout,
    console: { ...console, error() {} },
    fetch: async path => path in site ? { ok: true, status: 200, json: async () => structuredClone(site[path]) } : { ok: false, status: 404 },
  });
  context.window = context;
  for (const name of files) vm.runInContext(read(name), context, { filename: name });
  const run = code => vm.runInContext(code, context);

  const data = { ...holdings };
  if (holdings === HOLDINGS) for (const [key, list] of Object.entries(EDITIONS)) {
    const name = `where/${run(`chunkOf('${key}')`)}.json`;
    data[name] = { ...data[name], [key]: list };
  }
  site['data/manifest.json'] = Object.fromEntries(Object.keys(data).map(name => [name, name]));
  for (const [name, content] of Object.entries(data)) site['data/' + name] = content;

  context.KEYS = BOOKS;
  run(`globalThis.shown = 0; render = () => { shown++; };
    globalThis.book = key => ({ key, cache: { czTitle: key, title: key }, media: {}, cz: {}, before: [], stale: [], tags: [], flags: 0,
      belief: null, taste: null, est: null, mid: -1, hay: key, genre: '', form: '', audience: 'adult', origin: '' });
    { const books = KEYS.map(book), byBook = Object.fromEntries(books.map(b => [b.key, b]));
      D = { books, byBook, seriesOf: {}, series: {}, seriesMedia: {}, taste: null, readCtx: { RF: {} } }; }
    globalThis.series = { isSeries: true, vols: [D.byBook.dil1, D.byBook.dil2] };`);
  listeners['app-start'].forEach(fn => fn());
  const settle = async () => { for (let i = 0; i < 50; i++) await new Promise(setImmediate); };
  await settle();
  const pass = () => [...run('D.books.filter(accessRoute()).map(b => b.key)')];
  const tick = (...ids) => ['getmine', 'getloan', 'getebook'].forEach(id => { element(id).checked = ids.includes(id); });
  const click = selector => listeners.click.forEach(fn => fn({ target: { closest: wanted => wanted === selector ? {} : null }, stopPropagation() {} }));
  return { run, settle, pass, tick, element, stored, click };
}

test('the chosen library decides what is held', async () => {
  const valmez = await page('mkvalmez'), roznov = await page('knir');
  const has = p => ['fahrenheit', 'solaris', 'neznama'].map(key => p.run(`held('${key}')`));
  assert.deepEqual(has(valmez), [true, false, null]);
  assert.deepEqual(has(roznov), [true, true, null]);
});

test('the borrow link opens the first edition the chosen library holds, never simply the first', async () => {
  const p = await page('mkvalmez');
  await p.run("loadWhere(whereFile('fahrenheit'))");
  p.run("DETAILS.ready.add(detailsFile('c:fahrenheit'))");
  assert.match(p.run('borrowLink(D.byBook.fahrenheit)'), /href="https:\/\/www\.knihovny\.cz\/Record\/vkta\.70412"/);
  assert.equal(p.run('borrowLink(D.byBook.solaris)'), '');
  assert.equal(p.run('borrowUrl(D.byBook.solaris)'), null);
});

test('the borrow link opens the own catalogue of the two libraries whose records we know', async () => {
  const p = await page('mkvalmez'), url = () => p.run('borrowUrl(D.byBook.fahrenheit)');
  const choose = async code => { await p.run(`readerSetLibrary('${code}')`); await p.settle(); };
  await p.run("loadWhere(whereFile('fahrenheit'))");
  p.run("globalThis.edition = WHERE.get(whereFile('fahrenheit')).fahrenheit[1]; WHERE.get(whereFile('fahrenheit')).fahrenheit = [edition]");
  assert.equal(url(), 'https://www.knihovny.cz/Record/vkta.70412');
  p.run("edition.m = ['knir.5']");
  assert.equal(url(), 'https://www.knihovny.cz/Record/vkta.70412');
  p.run("edition.m = ['knir.5', 'mkvalmez.38ea-1', 'mkvalmez.38ea-2']");
  assert.equal(url(), 'https://katalog.mekvalmez.cz/records/38ea-1');
  p.run("Object.assign(D.byBook.fahrenheit.cz, { recordUrl: 'https://katalog.mekvalmez.cz/records/38ea-2' })");
  assert.equal(url(), 'https://katalog.mekvalmez.cz/records/38ea-2');
  p.run("DETAILS.ready.add(detailsFile('c:fahrenheit'))");
  assert.match(p.run('borrowLink(D.byBook.fahrenheit)'), /href="https:\/\/katalog\.mekvalmez\.cz\/records\/38ea-2"/);
  await choose('knir');
  assert.equal(url(), 'https://katalog.knir.cz/records/5');
  p.run('edition.l.push(1)');
  await choose('mkp');
  assert.equal(url(), 'https://www.knihovny.cz/Record/vkta.70412');
});

test('the borrow link is the same whichever file of the book comes first', async () => {
  for (const order of ['where', 'details']) {
    const p = await page('mkvalmez');
    p.run(`dataFile = async name => name.startsWith('details/')
      ? { books: { fahrenheit: { cz: { recordUrl: 'https://katalog.mekvalmez.cz/records/b' } } }, read: {}, series: {} }
      : { fahrenheit: [{ r: 'mkp.1', l: [1, 2], m: ['mkvalmez.a', 'mkvalmez.b'] }] }`);
    const link = () => p.run('borrowLink(D.byBook.fahrenheit)');
    const loads = ["loadWhere(whereFile('fahrenheit'))", "loadDetails(detailsFile('c:fahrenheit'))"];
    if (order === 'details') loads.reverse();
    assert.doesNotMatch(link(), /href/);
    await p.run(loads[0]);
    assert.match(link(), /data-late="\d+"><span class="route borrow" aria-hidden="true"/, order);
    assert.doesNotMatch(link(), /href/);
    await p.run(loads[1]);
    assert.match(link(), /href="https:\/\/katalog\.mekvalmez\.cz\/records\/b"/, order);
  }
});

test('the labels never call a book of other libraries borrowable', async () => {
  const p = await page('mkvalmez'), labels = key => p.run(`accessLabels(D.byBook.${key})`);
  assert.match(labels('fahrenheit'), /badge held.*Ve vaší knihovně/);
  assert.match(labels('solaris'), /badge elsewhere.*Meziknihovní výpůjčka, placená.*E-kniha z knihovny/s);
  assert.doesNotMatch(labels('solaris'), /Ve vaší knihovně|pokud vaše knihovna/);
  assert.match(labels('neznama'), />Nevíme</);
  assert.match(labels('nikde'), />Nevíme</);
  assert.match(labels('volano'), /^<a class="badge ebook" href="https:\/\/www\.knihovny\.cz\/Record\/palmknihy\.1"/);
  assert.match((await page('knir')).run('accessLabels(D.byBook.volano)'), /pokud vaše knihovna e-knihy půjčuje/);
});

test('a card of a book held elsewhere does not offer to borrow it, and keeps a place for the plan', async () => {
  const p = await page('mkvalmez');
  await p.run("Promise.all(['fahrenheit', 'solaris'].map(key => loadWhere(whereFile(key))))");
  p.run("['fahrenheit', 'solaris'].forEach(key => DETAILS.ready.add(detailsFile('c:' + key)))");
  assert.match(p.run('candidateCard(D.byBook.fahrenheit)'), /class="mainbtn" href="[^"]*vkta\.70412".*>Vypůjčit ↗.*<span data-planslot="fahrenheit"><\/span>/s);
  assert.doesNotMatch(p.run('candidateCard(D.byBook.solaris)'), /Vypůjčit/);
  assert.match(p.run('accessWords(D.byBook.solaris)'), /^placená/);
});

test('the three choices can be combined, and an e-book in no print is found with its own only', async () => {
  const p = await page('mkvalmez');
  assert.deepEqual(p.pass(), ['fahrenheit', 'dil1']);
  p.tick('getloan');
  assert.deepEqual(p.pass(), ['solaris', 'dil2']);
  p.tick('getebook');
  assert.deepEqual(p.pass(), ['solaris', 'volano']);
  p.tick('getmine', 'getloan');
  assert.deepEqual(p.pass(), ['fahrenheit', 'solaris', 'dil1', 'dil2']);
  p.tick();
  assert.deepEqual(p.pass(), BOOKS);
});

test('books of other libraries come last, under a heading that says it is paid', async () => {
  const p = await page('mkvalmez');
  p.tick('getmine', 'getloan');
  const rows = p.run('accessGroups([...D.books].reverse().filter(accessRoute()))');
  assert.deepEqual([...rows].map(b => b.head ? 'head' : b.key), ['dil1', 'fahrenheit', 'head', 'dil2', 'solaris']);
  assert.match(rows[2].head, /placená, cenu určuje vaše knihovna/);
  p.tick('getmine');
  assert.match(p.run('loanOffer(D.books.filter(b => !accessRoute()(b)))'), /<b>2<\/b>/);
});

test('books we know no way to get are counted under the list, and shown on request until the choice changes', async () => {
  const p = await page('mkvalmez'), offer = () => p.run('unsureCount(D.books.filter(b => !accessRoute()(b)))');
  assert.match(offer(), /<b>2<\/b>.*data-unsure-show/s);
  assert.match(p.run('unsureNote()'), /data-unsure-show/);
  p.run('unsureShown = true');
  assert.deepEqual(p.pass(), ['fahrenheit', 'nikde', 'neznama', 'dil1']);
  assert.equal(offer() + p.run('unsureNote()'), '');
  p.run('accessSync()');
  assert.deepEqual(p.pass(), ['fahrenheit', 'dil1']);
  p.tick('getebook');
  assert.equal(offer(), '');
});

test('a book lent as an e-book is still counted when nobody knows who has it in print', async () => {
  const { solaris, ...popular } = HOLDINGS['popular.json'];
  const p = await page('mkvalmez', { ...HOLDINGS, 'popular.json': popular });
  assert.match(p.run('unsureCount(D.books.filter(b => !accessRoute()(b)))'), /<b>3<\/b>/);
  p.run('unsureShown = true');
  assert.deepEqual(p.pass(), ['fahrenheit', 'solaris', 'nikde', 'neznama', 'dil1']);
  p.run('unsureShown = false');
  p.tick('getmine', 'getebook');
  assert.match(p.run('unsureCount(D.books.filter(b => !accessRoute()(b)))'), /<b>2<\/b>/);
});

test('books not looked up yet stand below the held ones while they are more than a few', async () => {
  const cases = [['15 %', 15, 0, true, true], ['96 %', 96, 0, true, false], ['all, 8 % without a match', 92, 8, true, false], ['older data', 15, 0, false, false]];
  for (const [name, matched, missed, field, grouped] of cases) {
    // Arrange: k0 is held, the other matched ones are in other libraries, the last ones are not looked up
    const p = await page('mkvalmez');
    p.run(`D.books = [...Array(100).keys()].map(n => book('k' + n)); Library.held = new Set(['k0']); Library.ebooks = {};
      Library.popular = Object.fromEntries([...Array(${matched}).keys()].map(n => ['k' + n, 1]));
      Library.missed = ${field} ? new Set([...Array(${missed}).keys()].map(n => 'k' + (${matched} + n))) : null; accessSync(); libraryDraw()`);

    // Act
    const rows = [...p.run('accessGroups(D.books.filter(accessRoute()))')], hint = p.run('unsureCount(D.books.filter(b => !accessRoute()(b)))');

    // Assert
    assert.equal(rows[0].key, 'k0', name);
    assert.equal(rows.length, grouped ? 2 + 100 - matched : 1, name);
    const heads = rows => rows.map(r => r.head || '').join('').replace(/\s/g, ' ');
    assert.equal(/Nevíme, zda.*Zatím jsme prošli 15 z 100 knih</.test(heads(rows)), grouped, name);
    assert.doesNotMatch(p.element('mylibrary').innerHTML, /prošli/, name);
    p.run('unsureShown = true');
    const shown = heads([...p.run('accessGroups(D.books.filter(accessRoute()))')]);
    assert.match(shown, /Nevíme, zda/, name);
    assert.equal(shown.includes('Zatím jsme prošli'), grouped, name);
    p.run('unsureShown = false');
    assert.equal(hint.includes('data-unsure-show'), !grouped, name);
    if (grouped) assert.match(rows[1].head, /Nevíme, zda je vaše knihovna má/);
    assert.equal(p.run("D.books.filter(b => accessOf(b).mine).length"), 1, name);
  }
});

test('a book looked up without a sure match is only in the hint, also while the shelf is incomplete', async () => {
  const p = await page('mkvalmez', { ...HOLDINGS, 'libraries.json': { ...LIBRARIES, missed: ['dil1'] }, 'popular.json': { fahrenheit: 3, nikde: 0, dil2: 1 }, 'held/mkvalmez.json': ['fahrenheit'] });
  assert.deepEqual(p.pass(), ['fahrenheit', 'neznama']);
  assert.match(p.run('unsureCount(D.books.filter(b => !accessRoute()(b)))'), /<b>4<\/b>/);
  assert.match(p.run('accessLabels(D.byBook.dil1)'), />Nevíme</);
  p.tick('getebook');
  assert.deepEqual(p.pass(), ['solaris', 'volano']);
});

test('a series on loan in part says of how many volumes we do not know, and stands in one place only', async () => {
  // Of five volumes the first two are in other libraries, unless the case says otherwise.
  const LOAN = { popular: ['v0', 'v1'] }, REST = ['v2', 'v3', 'v4'];
  const cases = [
    { name: 'the others not looked up', ...LOAN, missed: [], group: /Nevíme, zda/, loan: true, count: 3, offer: 'unsure' },
    { name: 'one not looked up, two without a match', ...LOAN, missed: ['v2', 'v3'], group: /Nevíme, zda/, loan: true, count: 3, offer: 'unsure' },
    { name: 'the others without a match', ...LOAN, missed: REST, group: /Jen meziknihovní/, loan: true, count: 3, offer: 'loan' },
    { name: 'data without missed', ...LOAN, missed: null, group: /Jen meziknihovní/, loan: true, count: 3, offer: 'loan' },
    { name: 'all held elsewhere', popular: ['v0', 'v1', ...REST], missed: [], group: /Jen meziknihovní/, loan: true, count: 0, offer: 'loan' },
    { name: 'one held', ...LOAN, held: ['v0'], missed: [], group: null, loan: false, count: 0, offer: null },
  ];
  for (const { name, popular, held = [], missed, group, loan, count, offer } of cases) for (const pending of [0, 20]) {
    // Arrange: 100 single books, of which the last ones are not looked up, and the series
    const at = `${name}, ${pending} other books not looked up`, p = await page('mkvalmez');
    p.run(`globalThis.vols = [...Array(5).keys()].map(n => book('v' + n)); globalThis.five = { isSeries: true, vols };
      D.books = [...[...Array(100).keys()].map(n => book('k' + n)), ...vols]; Library.ebooks = {};
      Library.held = new Set(${JSON.stringify(held)}); Library.missed = ${missed ? `new Set(${JSON.stringify(missed)})` : null};
      Library.popular = Object.fromEntries([...[...Array(${100 - pending}).keys()].map(n => 'k' + n), ...${JSON.stringify(popular)}].map(key => [key, 1]))`);
    const listed = () => p.run('accessRoute()(five)');
    const headOf = () => { const rows = [...p.run('accessGroups([five])')]; return rows.length > 1 ? rows[0].head : null; };
    const offers = () => p.run('(left => [loanOffer(left) && "loan", unsureCount(left) && "unsure"].filter(Boolean).join())([five].filter(b => !accessRoute()(b)))');
    const grouped = () => group ? assert.match(headOf(), group, at) : assert.equal(headOf(), null, at);

    // Act and assert: the card
    const labels = p.run('accessLabels(five)');
    assert.equal(labels.includes('Meziknihovní výpůjčka, placená'), loan, at);
    assert.equal(/u (\d+) svazků nevíme/.exec(labels)?.[1], count ? String(count) : undefined, at);

    // Nothing chosen, then loans, then both
    p.tick();
    grouped();
    p.tick('getloan');
    assert.equal(listed(), loan, at);
    if (loan) grouped();
    p.tick('getmine', 'getloan');
    assert.equal(listed(), true, at);
    grouped();
    assert.equal(offers(), '', at);

    // Only what the library holds: in the list, or in one offer
    p.tick('getmine');
    const waits = offer === 'unsure' && pending > 0;
    assert.equal(listed(), !offer || waits, at);
    assert.equal(offers(), offer && !waits ? offer : '', at);
    if (listed()) grouped();
    p.run('unsureShown = true');
    assert.equal(listed(), offer !== 'loan', at);
    assert.equal(offers(), offer === 'loan' ? 'loan' : '', at);
  }
});

test('the button of the unknown books brings exactly as many as it says, and no loan', async () => {
  // Arrange: a series with a volume on loan and one without a sure match, one with a volume without a match only, and single books
  const p = await page('mkvalmez');
  p.run(`Library.missed = new Set(['nikde', 'neznama', 'a2', 'b1']); Library.popular = { ...Library.popular, a1: 1 };
    globalThis.rows = [...D.books.filter(b => !b.key.startsWith('dil')), { isSeries: true, vols: [book('a1'), book('a2')] }, { isSeries: true, vols: [book('b1')] }];`);
  const listed = () => p.run('rows.filter(accessRoute()).length');
  const number = offer => +(/<b>(\d+)<\/b>/.exec(p.run(`${offer}(rows.filter(b => !accessRoute()(b)))`)) || [])[1] || 0;
  const before = listed(), unsure = number('unsureCount'), loans = number('loanOffer');
  assert.deepEqual([before, unsure, loans], [1, 3, 2]);

  // Act
  p.click('[data-unsure-show]');

  // Assert
  assert.equal(listed(), before + unsure);
  assert.equal(number('loanOffer'), loans);
  assert.equal(number('unsureCount'), 0);
});

test('the number of unknown volumes is in the right Czech form', async () => {
  const p = await page('mkvalmez', { ...HOLDINGS, 'popular.json': { fahrenheit: 3, dil2: 1 }, 'held/mkvalmez.json': ['fahrenheit'] });
  assert.match(p.run('accessLabels(series)'), /placená.*>u 1 svazku nevíme</s);
});

test('the similar list speaks of unknown books only when the choice leaves some out', async () => {
  const p = await page('mkvalmez', { ...HOLDINGS, 'popular.json': { fahrenheit: 3, volano: 0, dil1: 2, dil2: 1 } });
  p.run("D.books = D.books.filter(b => !['nikde', 'neznama'].includes(b.key))");
  assert.match(p.run('unsureNote()'), /data-unsure-show/);
  p.tick('getmine', 'getebook');
  assert.equal(p.run('unsureNote()'), '');
});

test('without a library only the e-book choice works', async () => {
  const p = await page(null);
  assert.deepEqual(p.run('[F("getmine").checked, F("getloan").checked]').join(), 'false,false');
  assert.deepEqual(p.pass(), BOOKS);
  assert.match(p.element('mylibrary').innerHTML, /Vybrat knihovnu/);
  assert.equal(p.run('accessLabels(D.byBook.fahrenheit)'), '');
  p.tick('getebook');
  assert.deepEqual(p.pass(), ['solaris', 'volano']);
  assert.equal('getmine' in p.run('captureView()'), false);
});

test('a library picked later changes the open list without a reload', async () => {
  const p = await page('mkvalmez'), before = p.run('shown');
  await p.run("readerSetLibrary('knir')");
  await p.settle();
  assert.equal(p.stored.get('bookshelf.library'), 'knir');
  assert.ok(p.run('shown') > before);
  assert.deepEqual(p.pass(), ['fahrenheit', 'solaris']);
  assert.match(p.element('mylibrary').innerHTML, /Rožnov/);
});

test('the line is one button with the name of the library, and only the window says of what day the data are', async () => {
  // Arrange
  const p = await page('mkvalmez'), html = p.element('mylibrary').innerHTML, windows = [];
  const open = async at => {
    at.run(`globalThis.html = ''; document.body = { insertAdjacentHTML: (_, text) => { html = text; } };
      { const real = document.getElementById; document.getElementById = id => id === 'libpick' && !html ? null : real(id); }`);
    await at.run('libraryPick()');
    return at.run('html').replace(/\s+/g, ' ');
  };

  // Act
  windows.push(await open(p), await open(await page(null)));

  // Assert
  assert.match(html, /^<button type="button" class="libname" data-library aria-haspopup="dialog" aria-label="Městská knihovna Valašské Meziříčí, změnit knihovnu">Městská knihovna Valašské Meziříčí <svg [^>]*aria-hidden="true">.*<\/svg><\/button>$/);
  assert.match(windows[0], /<\/h2>.*<p class="libat">Co knihovna má, víme ke dni 29\. 12\. 2026\.<\/p> <p>Ukážeme/);
  assert.doesNotMatch(windows[1], /víme ke dni/);
});

test('the window offers every library and marks the chosen one', async () => {
  const p = await page('knir');
  p.run(`libraryList(${JSON.stringify(LIBRARIES.libraries)})`);
  const html = p.element('liblist').innerHTML;
  assert.deepEqual([...html.matchAll(/data-lib="(\w+)" aria-pressed="(\w+)"/g)].map(m => m.slice(1).join()), ['mkp,false', 'nacr,false', 'knir,true', 'mkvalmez,false']);
  assert.equal(p.stored.get('bookshelf.library'), 'knir');
});

test('while the holdings load the line says so and has no button', async () => {
  const p = await page('mkvalmez');
  p.run('dataFile = () => new Promise(() => {}); libraryLoad()');
  await p.settle();
  assert.match(p.element('mylibrary').innerHTML, /Zjišťujeme, co má vaše knihovna/);
  assert.doesNotMatch(p.element('mylibrary').innerHTML, /<button/);
});

test('the focus returns to the line once it has a button again', async () => {
  const p = await page('mkvalmez');
  const focused = p.run(`{ let n = 0; const box = F('mylibrary'); box.querySelector = () => box.innerHTML.includes('<button') ? { focus() { n++; } } : null;
    box.contains = () => true; document.activeElement = {}; () => n; }`);
  p.run('dataFile = () => new Promise(() => {}); libraryLoad()');
  assert.equal(focused(), 0);
  p.run("F('mylibrary').contains = () => false; document.activeElement = document.body = {}; Library.ready = true; libraryDraw()");
  assert.equal(focused(), 1);
  p.run('libraryDraw()');
  assert.equal(focused(), 1);
});

test('a series chosen by name shows although the library does not hold it', async () => {
  const p = await page('mkvalmez');
  p.run("series.s = { id: 'pern' }; series.vols = [D.byBook.solaris]");
  assert.equal(p.run('accessRoute()(series)'), false);
  p.run("state.terms = [['k:s:pern']]");
  assert.equal(p.run('accessRoute()(series)'), true);
  assert.deepEqual(p.pass(), ['fahrenheit', 'dil1']);
});

test('a series chosen by name stands where it can be had, also by a way that is switched off', async () => {
  const p = await page('mkvalmez');
  const rows = key => [...p.run(`series.s = { id: 'pern' }; series.vols = [D.byBook.${key}]; accessGroups([series])`)].map(b => b.head || 'card');
  p.run("state.terms = [['k:s:pern']]");
  const [head, card] = rows('dil2');
  assert.match(head, /Jen meziknihovní výpůjčkou/);
  assert.equal(card, 'card');
  assert.deepEqual(rows('volano'), ['card']);
  assert.match(rows('neznama')[0], /Nevíme/);
});

test('the first library picked turns its choice on', async () => {
  const p = await page(null);
  await p.run("readerSetLibrary('mkvalmez')");
  await p.settle();
  assert.deepEqual(p.pass(), ['fahrenheit', 'dil1']);
});

test('a series says how many volumes the library holds', async () => {
  const p = await page('mkvalmez');
  assert.match(p.run('accessLabels(series)').replace(/\s/g, ' '), /Ve vaší knihovně: 1 svazek</);
  assert.doesNotMatch(p.run('accessLabels(series)'), /Meziknihovní/);
});

test('the edition is named only when the borrow link opens it', async () => {
  const p = await page('knir');
  await p.run("Promise.all(['fahrenheit', 'solaris'].map(key => loadWhere(whereFile(key))))");
  p.run("['fahrenheit', 'solaris'].forEach(key => DETAILS.ready.add(detailsFile('c:' + key)))");
  p.run("Object.assign(D.byBook.solaris.cz, { library: 'roznov', year: 2003, recordUrl: 'https://katalog.knir.cz/records/77' })");
  assert.equal(p.run('infoButton(D.byBook.solaris)'), '');
  p.run("WHERE.get(whereFile('solaris')).solaris[0].r = 'knir.77'");
  assert.match(p.run('infoButton(D.byBook.solaris)'), /aria-label="Proč a které vydání".*2003/s);
  assert.equal(p.run('infoButton(D.byBook.fahrenheit)'), '');
});

test('the edition follows the borrow link: ours when merged into its record, else its year alone', async () => {
  const p = await page('mkvalmez'), key = 'fahrenheit', shown = () => p.run(`infoButton(D.byBook.${key})`).match(/<b>Vydání<\/b> ([^<]*)/)?.[1];
  await p.run(`loadWhere(whereFile('${key}'))`);
  p.run(`DETAILS.ready.add(detailsFile('c:${key}'))`);
  p.run(`Object.assign(D.byBook.${key}.cz, { year: 2015, translator: 'Jarmila Emmerová', recordUrl: 'https://x/records/38ea-1' })`);
  p.run(`globalThis.editions = WHERE.get(whereFile('${key}')).${key}`);
  assert.equal(shown(), undefined);
  p.run("editions[0].y = 1957; editions[1].y = 2015; editions[1].m = ['knir.5', 'mkvalmez.38ea-1']; editions[2].y = 2001");
  assert.equal(shown(), '2015, přel. Jarmila Emmerová');
  assert.equal(p.run(`borrowUrl(D.byBook.${key})`), 'https://katalog.mekvalmez.cz/records/38ea-1');
  p.run("editions[1].m = ['knir.5']; editions[1].y = 2009");
  assert.equal(shown(), '2009');
  p.run("editions[1].l = [1, 2]");
  await p.run("readerSetLibrary('knir')");
  await p.settle();
  assert.equal(p.run(`borrowUrl(D.byBook.${key})`), 'https://www.knihovny.cz/Record/knir.9');
  assert.equal(shown(), '2001');
});

test('holdings that did not load leave every book in the list as unknown', async () => {
  const p = await page('mkvalmez', { 'libraries.json': LIBRARIES });
  assert.equal(p.run('Library.ready'), true);
  assert.equal(p.run("held('fahrenheit')"), null);
  const broken = await page('mkvalmez');
  broken.run("dataFile = async () => { throw new Error('offline'); }; libraryLoad()");
  await broken.settle();
  assert.equal(broken.run('Library.fault'), true);
  assert.deepEqual(broken.pass(), BOOKS);
  assert.match(broken.element('mylibrary').innerHTML, /Zkusit znovu/);
});

test('without a library a failed load is told and can be tried again', async () => {
  const p = await page(null);
  p.run("globalThis.loads = dataFile; dataFile = async () => { throw new Error('offline'); }; libraryLoad()");
  await p.settle();
  assert.match(p.element('mylibrary').innerHTML, /Filtr e-knih.*Zkusit znovu.*Vybrat knihovnu/s);
  p.run('dataFile = loads; libraryLoad()');
  await p.settle();
  assert.doesNotMatch(p.element('mylibrary').innerHTML, /Zkusit znovu/);
  p.tick('getebook');
  assert.deepEqual(p.pass(), ['solaris', 'volano']);
});

test('a library the page does not know is the same as none', async () => {
  const p = await page('novaknihovna');
  assert.match(p.element('mylibrary').innerHTML, /Vybrat knihovnu/);
  assert.equal(p.run("held('solaris')"), null);
  assert.doesNotMatch(p.run('accessLabels(D.byBook.solaris)'), /Meziknihovní|Nevíme/);
});

test('the picker searches without accents and lists public libraries first in each region', async () => {
  const p = await page(null);
  p.run('globalThis.all = ' + JSON.stringify(LIBRARIES.libraries));
  const found = q => JSON.parse(p.run(`JSON.stringify(libraryRegions(all, ${JSON.stringify(q)}).map(([r, l]) => [r, l.map(x => x.code)]))`));
  assert.deepEqual(found(''), [['Hlavní město Praha', ['mkp', 'nacr']], ['Zlínský kraj', ['knir', 'mkvalmez']]]);
  assert.deepEqual(found('roznov'), [['Zlínský kraj', ['knir']]]);
  assert.deepEqual(found('knihovna mezirici'), [['Zlínský kraj', ['mkvalmez']]]);
  assert.deepEqual(found('londyn'), []);
});
