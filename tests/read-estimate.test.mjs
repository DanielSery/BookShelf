import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));

const MARKERS = [{ id: 'it', kind: 'graded', prior: 0, label: 'it' }, { id: 'pace', kind: 'graded', prior: 0, label: 'pace' },
                 { id: 'never', kind: 'veto', label: 'zakázaný rys' }];
const review = (score, more = {}) => ({ title: '', author: 'A', score, notes: '', helped: [], hurt: [], removed: [], added: {}, ...more });

/** The page with the read books of `reviews` (r: ids), the markers of `taste` and the read series {id: [keys]}. */
function page({ reviews, taste, series = {}, on = true }) {
  const saved = new Map(on ? [['bookshelf.readestimate', '1']] : []), timers = [], listeners = {}, few = { hidden: true };
  const fields = { q: '', minscore: '', form: '', audience: '', origin: '', kind: '', access: '', sort: 'title' };
  const p = { html: '', saved, few, timers, listeners };
  const scope = vm.createContext({
    location: { hostname: 'x', hash: '' }, navigator: { userAgent: '' }, matchMedia: () => ({ matches: false, addEventListener() {} }),
    localStorage: { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, v) }, sessionStorage: { getItem: () => null, setItem() {} },
    addEventListener() {}, setTimeout: fn => timers.push(fn), clearTimeout() {}, innerHeight: 800, TextEncoder, CustomEvent, URL, console,
    document: {
      addEventListener: (type, fn) => (listeners[type] ||= []).push(fn), dispatchEvent() {},
      getElementById: id => id === 'readfew' ? few : id === 'count' ? {} : { value: fields[id] ?? '', checked: false, options: [], addEventListener() {}, focus() {} },
      // The stand-ins of p.html, all on the screen but those p.below names.
      querySelectorAll: () => [...p.html.matchAll(/<span data-guess="([^"]+)" data-part="(\w+)">(?: <span.*?<\/span>|<details.*?<\/details>|[^<]*)<\/span>/g)].map(([tag, guess, part]) => ({
        dataset: { guess, part },
        getBoundingClientRect: () => (p.below || []).includes(guess) ? { top: 900, bottom: 950 } : { top: 10, bottom: 20 },
        set outerHTML(html) { p.html = p.html.replace(tag, () => html); },
      })),
    },
  });
  vm.runInContext(['map', 'estimate', 'review', 'labels', 'data', 'filters', 'cards', 'views'].map(f => read(f + '.js')).join('\n;')
    + '\n;const ACCOUNTS = false;', scope);
  const books = Object.fromEntries(Object.entries(reviews).map(([id, rv]) => [id, { ...rv, title: id.slice(2) }]));
  scope.given = { markers: MARKERS, taste, reviews: books,
    series: Object.fromEntries(Object.entries(series).map(([id, keys]) => [id, { id, kind: 'series', name: id, members: [], read: keys }])) };
  vm.runInContext(`D = { books: [], byBook: {}, series: {}, seriesOf: {}, seriesMedia: {}, seriesDoc: given.series, profiles: {}, sim: null,
    readCtx: { RM: {}, RF: {}, PT: {}, PW: {} }, taste: { model: tasteModel(given.markers, given.taste, {}, {}), fit: null } };
    DETAILS.ready.has = () => true; readFill(given.reviews);`, scope);
  p.run = code => vm.runInContext(code, scope);
  p.draw = () => { p.html = p.run('readList()'); return p.html; };
  p.step = () => timers.shift()();
  p.finish = () => { while (timers.length) p.step(); return p.html; };
  p.card = key => p.html.split('<article').find(c => c.includes(`data-key="${key}"`));
  return p;
}

// Eight books of which every second has the marker and is liked.
const eight = () => ({
  reviews: Object.fromEntries([...Array(8).keys()].map(n => ['r:' + n, review(n % 2 ? 'endorse' : 'oppose')])),
  taste: Object.fromEntries([...Array(8).keys()].map(n => ['r:' + n, n % 2 ? { it: 3 } : { pace: 2 }])),
});
const without = (given, id) => {
  const p = page(given);
  p.run(`given.id = '${id}'`);
  return plain(p.run('tasteWithout(D.taste.model, D.taste.scored, given.id)'));
};

test('nothing the reader said about a book changes its own estimate', () => {
  // Arrange
  const given = eight(), before = without(given, 'r:1');
  const said = [review('oppose'), review(null), review('endorse', { helped: ['pace'], hurt: ['it'] }),
    review('endorse', { added: { pace: 3 }, removed: ['it'] }), review('endorse', { added: { never: 3 } })];
  // Act / Assert
  assert.ok(before.points > 60, String(before.points));
  for (const rv of said) assert.deepEqual(without({ ...given, reviews: { ...given.reviews, 'r:1': rv } }, 'r:1'), before);
});

test('what the reader said about another book does', () => {
  const given = eight(), before = without(given, 'r:1');
  for (const rv of [review('oppose'), review('endorse', { helped: ['it'] }), review('endorse', { removed: ['it'] })]) {
    assert.notDeepEqual(without({ ...given, reviews: { ...given.reviews, 'r:3': rv } }, 'r:1'), before);
  }
});

test('the numbers are those of a fit on a page where the review never was', () => {
  const given = eight(), { 'r:1': own, ...others } = given.reviews, p = page({ ...given, reviews: others });
  assert.deepEqual(without(given, 'r:1'), plain(p.run("tasteEstimate(D.taste.model, D.taste.fit, 'r:1')")));
});

test('without an estimate the first reason counts: a blocking trait, too few other books, too few markers', () => {
  const given = eight();
  given.reviews['r:bare'] = given.reviews['r:stop'] = review('neutral');
  given.taste['r:stop'] = { never: 2 };
  const small = { ...given, reviews: Object.fromEntries(Object.entries(given.reviews).filter(([id]) => !['r:5', 'r:6', 'r:7'].includes(id))) };
  assert.deepEqual(without(given, 'r:stop'), { veto: 'never' });
  assert.deepEqual(without(given, 'r:bare'), { unknown: true });
  assert.deepEqual(without(small, 'r:stop'), { veto: 'never' });
  assert.deepEqual(without(small, 'r:0'), { few: true });
  assert.ok(without({ ...small, reviews: { ...small.reviews, 'r:new': review(null) }, taste: { ...small.taste, 'r:new': { it: 3 } } }, 'r:new').points > 0);
});

test('each card shows its estimate and Proč beside the own rating, or why there is none', () => {
  // Arrange
  const given = eight();
  given.reviews['r:open'] = review(null);
  given.reviews['r:bare'] = given.reviews['r:stop'] = review('neutral');
  Object.assign(given.taste, { 'r:open': { it: 3 }, 'r:stop': { never: 2 } });
  const p = page(given);
  // Act
  p.draw();
  assert.match(p.card('1'), /class="score">Skvělá.*Odhad se počítá/s);
  p.finish();
  // Assert
  assert.match(p.card('1'), /class="score">Skvělá.*Odhad: \S+<.*<summary>Proč<\/summary><div class="markers">/s);
  assert.match(p.card('open'), /class="score">—.*Odhad: \S+<.*<summary>Proč/s);
  assert.match(p.card('bare'), /O knize víme příliš málo/);
  assert.doesNotMatch(p.card('bare'), /Proč|Odhad/);
  assert.match(p.card('stop'), /Knihu blokuje rys <b>zakázaný rys<\/b>/);
  assert.doesNotMatch(p.card('stop'), /Odhad/);
  assert.equal(p.few.hidden, true);
  // Act / Assert: drawn again, all is there at once and nothing is worked out
  assert.doesNotMatch(p.draw(), /data-guess/);
  assert.equal(p.timers.length, 0);
});

test('eight rated books of which four count: one line above the list, and no card blames the book', () => {
  const given = eight();
  for (const n of [4, 5, 6, 7]) delete given.taste['r:' + n];
  const p = page(given);
  assert.match(p.draw(), /id="readfew"[^>]* hidden>K odhadu potřebujeme aspoň 5 dalších ohodnocených knih/);
  p.finish();
  assert.equal(p.few.hidden, false);
  assert.doesNotMatch(p.html.replace(/<label.*?<\/div>/s, ''), /O knize víme|Odhad|Proč/);
  assert.doesNotMatch(p.draw().match(/<p[^>]*id="readfew"[^>]*>/)[0], /hidden/);
});

test('a series shows the estimate on its card for one read volume, and at each volume for two', () => {
  // Arrange
  const p = page({ ...eight(), series: { jedna: ['1'], dve: ['3', '4'] } });
  // Act
  p.draw();
  p.finish();
  // Assert
  assert.match(p.card('rs:jedna'), /class="score">Skvělá.*Odhad: .*<summary>Proč/s);
  const [head, volumes] = p.card('rs:dve').split('<ol class="vols">');
  assert.doesNotMatch(head, /Odhad/);
  assert.equal(volumes.match(/ · Odhad: /g).length, 2);
  assert.equal(volumes.match(/<summary>Proč/g).length, 2);
});

test('the same cards among the similar books and on the map show no estimate', () => {
  const p = page({ ...eight(), series: { jedna: ['1'], dve: ['3', '4'] } });
  p.draw();
  const cards = p.run(`[{ kind: 'r', row: D.read.rows[0] }, { readRow: D.read.rows[0] }, ...['jedna', 'dve'].map(id =>
    ({ kind: 'r', isSeries: true, row: readSeriesEntry(D.readSeries[id]) }))].map(mapCard)`);
  assert.equal(cards.length, 4);
  for (const html of cards) assert.doesNotMatch(html, /Odhad|Proč|data-guess/);
});

test('one fit at a time, the cards on the screen first, and none while the switch is off', () => {
  // Arrange
  const p = page(eight()), off = page({ ...eight(), on: false });
  p.below = ['r:0', 'r:1', 'r:2'];
  // Act
  p.draw();
  off.draw();
  const order = [];
  while (p.timers.length) {
    assert.equal(p.timers.length, 1);
    p.step();
    order.push(p.run('[...D.taste.guesses.keys()].length'));
  }
  // Assert
  assert.deepEqual(order, [1, 2, 3, 4, 5, 6, 7, 8, 8]);
  assert.deepEqual(plain(p.run('[...D.taste.guesses.keys()].slice(5)')), ['r:0', 'r:1', 'r:2']);
  assert.equal(off.timers.length, 0);
  assert.doesNotMatch(off.html, /data-guess|Odhad:|Odhad se počítá/);
  assert.match(off.html, /id="readestimate"[^>]*> Ukázat odhad/);
});

test('a changed review works all estimates out again', () => {
  const p = page(eight());
  p.draw();
  p.finish();
  p.run("D.taste.model.reviews['r:3'].score = 'oppose'; readFill(D.taste.model.reviews)");
  assert.match(p.draw(), /data-guess/);
});

test('the switch keeps its state and works at once', () => {
  const p = page({ ...eight(), on: false });
  p.run('render = () => {}; scrollBy = () => {}');
  const turn = checked => p.listeners.change.forEach(fn => fn({ target: { id: 'readestimate', checked, getBoundingClientRect: () => ({ bottom: 100 }) } }));
  turn(true);
  assert.equal(p.saved.get('bookshelf.readestimate'), '1');
  assert.equal(p.run('readGuessOn'), true);
  turn(false);
  assert.equal(p.saved.get('bookshelf.readestimate'), '');
});
