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

const TAGS = [
  ['dystopia', 'dystopie', 'Kind'], ['near-future', 'blízká budoucnost', 'Setting'], ['oppression', 'útlak', 'Theme'],
  ['unreliable', 'nespolehlivý vypravěč', 'Telling', { spoiler: true }],
];
// Weights in the order of TAGS. s1 and s2 are the volumes of one series.
const PROFILES = {
  seed: [5, 2, 1, 5], near: [5, 2, 1, 5], paid: [5, 1, 1, 0], ebook: [3, 3, 3, 0], other: [0, 5, 0, 0], sameman: [5, 2, 0, 5], s1: [2, 2, 0, 0], s2: [2, 0, 2, 0],
};
const AUTHORS = { seed: 'Ray <Bradbury>', near: 'Celeste Ngová', paid: 'Karin Boyeová', ebook: 'Hugh Howey', other: 'Petr Šabach', sameman: 'Ray <Bradbury>', s1: 'Ann Leckie', s2: 'Ann Leckie' };
const TITLES = { seed: '451 stupňů', near: 'Žlutá srdce', paid: 'Kallocain', ebook: 'Silo', other: 'Občanský průkaz', sameman: 'Marťanská kronika', s1: 'Díl první', s2: 'Díl druhý' };

// All files of the page but app.js, with made-up books, profiles and holdings.
function page({ tags = TAGS, reviews = {} } = {}) {
  const els = {}, element = id => (els[id] ||= { id, value: '', checked: false, innerHTML: '', hidden: true, textContent: '', addEventListener() {} });
  const context = vm.createContext({
    document: new Proxy({ getElementById: element, addEventListener() {}, querySelectorAll: () => [] }, { get: (o, k) => k in o ? o[k] : anything() }),
    localStorage: { getItem: () => null, setItem() {} }, sessionStorage: anything(), history: anything(), matchMedia: () => anything(), IntersectionObserver: anything(),
    navigator: { userAgent: '' }, location: { hostname: 'x', protocol: 'http:', hash: '', search: '' }, addEventListener() {}, CSS: { escape: s => s },
    fetch: async () => { throw new Error('offline'); }, scrollY: 0, scrollTo() {}, Event, CustomEvent, URL, URLSearchParams, TextEncoder, TextDecoder, setTimeout, clearTimeout, console,
  });
  context.window = context;
  for (const name of files) vm.runInContext(read(name), context, { filename: name });
  const unit = v => { const n = Math.hypot(...v); return v.map((x, f) => [f, x / n]).filter(([, x]) => x); };
  const keys = Object.keys(PROFILES), names = [...new Set(Object.values(AUTHORS))];
  context.given = {
    tags, reviews, titles: TITLES, authors: AUTHORS, keys,
    profiles: Object.fromEntries(keys.map(k => ['c:' + k, Object.fromEntries(PROFILES[k].map((x, f) => [tags[f][0], x]).filter(([, x]) => x))])),
    sim: {
      tags: tags.map(([id, label, group]) => [id, id, label, group]), facets: [], books: keys.map(k => ({ id: 'c:' + k, v: unit(PROFILES[k]) })),
      authors: names.map(name => ({ name, books: keys.flatMap((k, i) => AUTHORS[k] === name ? [i] : []) })),
    },
  };
  const run = code => vm.runInContext(code, context), json = code => JSON.parse(run(`JSON.stringify(${code})`));
  run(`{
    const books = given.keys.map(key => ({ key, cache: { czTitle: given.titles[key], title: key, author: given.authors[key] }, media: {}, cz: {}, before: [], stale: [],
      tags: [], flags: FLAG.similar, belief: null, taste: null, est: null, mid: -1, hay: key, genre: '', form: '', audience: 'adult', origin: '' }));
    const byBook = Object.fromEntries(books.map(b => [b.key, b])), members = ['s1', 's2'].map((key, i) => ({ key, n: i + 1, book: byBook[key] }));
    D = { books, byBook, sim: given.sim, worlds: {}, seriesOf: { s1: 'S', s2: 'S' }, series: { S: { id: 'S', name: 'Impérium', members, read: [], flags: 1 } }, seriesMedia: {},
      seriesDoc: {}, readSeries: {}, readSeriesOf: {}, read: { rows: [] }, readCtx: { RF: {} }, profiles: given.profiles, profileTags: profileTagInfo(given.tags, given.profiles),
      taste: { model: { reviews: given.reviews }, fit: null } };
    Object.assign(Library, { ready: true, mine: { code: 'x', name: 'X', ebooks: true }, held: new Set(['near']), popular: { near: 2, paid: 3, ebook: 0 }, ebooks: { ebook: 'palmknihy.1' } });
    state.view = 'similar';
  }`);
  const seeds = (...ids) => run(`mapBuild(); mapOpts(); MAP.seeds = ${JSON.stringify(ids)}.map(id => MAP.built.byId.get(id))`);
  const results = () => { run('mapMatches(mapBuild())'); return json('mapResults(mapBuild()).map(r => [mapLabel(r.p), Math.round(r.sim * 100)])'); };
  return { run, json, element, seeds, results };
}

test('the similar books come by similarity, without the author of the seed', () => {
  const p = page();
  p.seeds('c:seed');
  assert.deepEqual(p.results(), [['Žlutá srdce', 100], ['Kallocain', 73], ['Impérium', 72], ['Silo', 62], ['Občanský průkaz', 27]]);
  p.run('MAP.opts.sameAuthor = true');
  assert.deepEqual(p.results()[1], ['Marťanská kronika', 99]);
});

test('several seeds: a book is as similar as to the seed it is least like', () => {
  const p = page();
  p.seeds('c:seed', 'c:other');
  assert.deepEqual(Object.fromEntries(p.results())['Žlutá srdce'], 27);
});

test('a tag that gives the plot away is never named, though it counts in the similarity', () => {
  const p = page();
  p.seeds('c:seed');
  p.results();
  assert.deepEqual(p.json("sharedTags(MAP.seeds, MAP.built.byId.get('c:near'), MAP.built, 9)"), ['dystopie', 'blízká budoucnost', 'útlak']);
  assert.doesNotMatch(p.run('similarView()'), /nespolehlivý/);
  p.run("MAP.opts.mode = 'authors'; MAP.seeds = [MAP.built.authors[0]]");
  assert.doesNotMatch(p.run('similarView()'), /nespolehlivý/);
});

test('data of the version before, without the spoiler field, still shows the list', () => {
  const p = page({ tags: TAGS.map(t => t.slice(0, 3)) });
  p.seeds('c:seed');
  assert.match(p.run('similarView()'), /Společné: dystopie, nespolehlivý vypravěč, blízká budoucnost/);
});

test('a result shows its percentage, a bar, the label of the library and the links', () => {
  const p = page();
  p.seeds('c:seed');
  p.run('MAP.opts.minSim = 0.1');
  const [, near, paid, series, ebook] = p.run('similarView()').split('<div class="simitem">');
  assert.match(near, /<b>100 %<\/b>.*width:100%/);
  assert.match(near, /Ve vaší knihovně/);
  assert.match(near, /data-similar="books:c:near"/);
  assert.match(near, /data-simadd="b\d+"/);
  assert.match(paid, /Meziknihovní výpůjčka, placená/);
  assert.match(series, /Impérium/);
  assert.match(ebook, /E-kniha z knihovny/);
});

test('the other books of a similar author carry the label too', () => {
  const p = page();
  p.run("D.sim.authors = [{ name: 'A', books: [0] }, { name: 'B', books: [1, 2, 3] }]");
  p.run("mapBuild(); mapOpts().mode = 'authors'; MAP.opts.minSim = 0.1; MAP.seeds = [MAP.built.authors[0]]");
  const html = p.run('similarView()'), list = html.slice(html.indexOf('class="simbooks"'));
  assert.match(html, /<h3 class="simname">B<\/h3>/);
  assert.match(list, /data-toauthor="c:paid">Kallocain<\/button><div class="access">.*Meziknihovní výpůjčka, placená/);
});

test('unread only follows the ratings of the reader; a series counts as read once all its volumes are', () => {
  const rated = keys => Object.fromEntries(keys.map(k => ['c:' + k, { score: 'recommend' }]));
  const shown = keys => { const p = page({ reviews: rated(keys) }); p.seeds('c:seed'); return p.results().map(r => r[0]); };
  assert.ok(!shown(['near']).includes('Žlutá srdce'));
  assert.ok(shown(['s1']).includes('Impérium'));
  assert.ok(!shown(['s1', 's2']).includes('Impérium'));
});

test('the bar names what is searched, the seeds and the way back', () => {
  const p = page();
  p.seeds('c:seed', 'c:paid');
  p.run("MAP.from = { view: 'read', y: 0 }");
  const books = p.run('mapBar()');
  for (const text of ['Podobné knihy</h2>', 'Zpět na přečtené', '451 stupňů', '<span>a zároveň</span>', 'Podobnost aspoň', 'Jen nepřečtené', 'I od stejného autora']) assert.ok(books.includes(text), text);
  p.run("MAP.opts.mode = 'authors'; MAP.seeds = [MAP.built.authors[0]]");
  const authors = p.run('mapBar()');
  assert.ok(authors.includes('Podobní autoři</h2>') && authors.includes('Ray &lt;Bradbury&gt;') && !authors.includes('I od stejného autora'));
});

test('the way back names the book when the list was opened from its page', () => {
  const p = page();
  p.run("globalThis.bar = ''; mapCloseAuthor = mapToTop = () => {}; setView = v => { bar = mapBar(); state.view = v; }; state.view = 'candidates'");
  p.run("mapStart('books', 'c:seed')");
  assert.match(p.run('bar'), /Zpět na tipy/);
  p.run("mapStart('books', 'c:near', true)");
  assert.match(p.run('bar'), /Zpět na knihu/);
  assert.doesNotMatch(p.run('bar'), /Zpět na tipy/);
});

test('another seed is found by title or author, without accents, and never one that is there', () => {
  const p = page(), find = text => p.json(`mapFind(mapBuild(), ${JSON.stringify(text)}).map(mapLabel)`);
  p.seeds('c:seed');
  assert.deepEqual(find('zluta'), ['Žlutá srdce']);
  assert.deepEqual(find('karin KALLO'), ['Kallocain']);
  assert.deepEqual(find('bradbury'), ['Marťanská kronika']);
  assert.deepEqual(find('díl první'), ['Impérium'], 'a series by the title of a volume');
  assert.deepEqual(find('  '), []);
  assert.match(p.run("mapFoundHtml('xyz')"), /Nic takového tu není/);
  p.run("MAP.opts.mode = 'authors'; MAP.seeds = []");
  assert.deepEqual(find('bradbury'), ['Ray <Bradbury>']);
  assert.ok(p.run("mapFoundHtml('bradbury')").includes('Ray &lt;Bradbury&gt;'));
});
