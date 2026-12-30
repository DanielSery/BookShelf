import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const context = vm.createContext({ location: { hostname: 'x' }, TextEncoder, console });
vm.runInContext(['labels', 'estimate', 'data'].map(f => read(f + '.js')).join('\n'), context);
const page = vm.runInContext('({ tasteModel, tasteFit, tasteEstimate, tasteLeftOut, tasteReasons, tasteSeen, tagGroups, scoredTags })', context);

const graded = (id, prior = 0) => ({ id, kind: 'graded', prior, label: id });
const close = (got, wanted) => assert.ok(Math.abs(got - wanted) < 1e-9, `${got} is not ${wanted}`);

// Twelve books: every other one has the marker and is scored `more` points above the rest.
function weightOf(prior, more) {
  const ids = [...Array(12).keys()].map(n => 'c:' + n);
  const taste = Object.fromEntries(ids.map((id, n) => [id, n % 2 ? { it: 3 } : {}]));
  const model = page.tasteModel([graded('it', prior)], taste, {}, { reviews: {} });
  return page.tasteFit(model, ids.map((id, n) => ({ id, score: 60 + (n % 2 ? more : 0) }))).w.it;
}

test("a reader's own ratings can move a marker either way, whatever it starts with", () => {
  assert.ok(weightOf(0, 20) > 3);
  assert.ok(weightOf(0, -20) < -3);
  assert.ok(weightOf(2, -20) < -2);
  assert.ok(weightOf(-2, 20) > 2);
});

test('a marker the reader ticked only one way never counts the other way', () => {
  // Arrange: the one book with the marker is rated against its tick
  const ids = [...Array(12).keys()].map(n => 'c:' + n);
  const weight = (score, ticks) => {
    const model = page.tasteModel([graded('it')], Object.fromEntries(ids.map((id, n) => [id, n ? {} : { it: 3 }])), {}, { reviews: ticks });
    return page.tasteFit(model, ids.map((id, n) => ({ id, score: n ? 60 : score }))).w.it;
  };
  // Act / Assert
  assert.ok(weight(92, {}) > 1);
  assert.ok(Math.abs(weight(92, { 'c:0': { hurt: ['it'] } })) < 1e-3);
  assert.ok(Math.abs(weight(30, { 'c:0': { helped: ['it'] } })) < 1e-3);
  assert.ok(weight(92, { 'c:0': { hurt: ['it'] }, 'c:1': { helped: ['it'] } }) > 1);
  assert.ok(Math.abs(weight(92, { 'c:unfinished': { score: null, hurt: ['it'] } })) < 1e-3);
  assert.ok(weight(92, { 'c:unfinished': { score: null, hurt: ['it'], withdrawn: true } }) > 1);
});

test('no estimate before five rated books, but a blocked book is blocked at once', () => {
  // Arrange
  const ids = [...Array(8).keys()].map(n => 'c:' + n);
  const markers = [graded('it'), { id: 'never', kind: 'veto', label: 'never' }];
  const model = page.tasteModel(markers, { ...Object.fromEntries(ids.map(id => [id, { it: 3 }])), 'c:7': { never: 3 } }, {}, { reviews: {} });
  const after = n => page.tasteFit(model, ids.slice(0, n).map(id => ({ id, score: 92 })));
  // Act / Assert
  assert.equal(page.tasteEstimate(model, after(4), 'c:6'), null);
  assert.equal(page.tasteEstimate(model, after(4), 'c:7').veto, 'never');
  assert.equal(page.tasteEstimate(model, after(0), 'c:6'), null);
  assert.equal(page.tasteEstimate(model, after(0), 'c:7').veto, 'never');
  assert.equal(page.tasteEstimate(model, after(5), 'c:6').points, 92);
});

test('the list hides blocked books only, with estimates or without them', () => {
  // Arrange
  const element = () => ({ value: '', checked: false, addEventListener() {} });
  const list = vm.createContext({ location: { hostname: 'x' }, TextEncoder, console, document: { getElementById: element, addEventListener() {} }, addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) });
  vm.runInContext(['labels', 'estimate', 'data', 'map', 'filters', 'cards', 'library'].map(f => read(f + '.js')).join('\n') + '\nconst ACCOUNTS = false;', list);
  const books = [{ key: 'good', it: 3 }, { key: 'bad', it: 1 }, { key: 'unmarked' }, { key: 'stopped', never: 3 }];
  const rated = [...Array(6).keys()].map(n => ({ key: String(n), score: n % 2 ? 92 : 30 }));
  list.given = { rated, books: books.map(b => ({ key: b.key, tags: [], hay: '' })),
    markers: [{ ...graded('it'), shape: [0, 0, 1] }, { id: 'never', kind: 'veto', label: 'never' }],
    taste: Object.fromEntries([...rated.map((r, n) => ['r:' + r.key, n % 2 ? { it: 3 } : {}]),
      ...books.map(({ key, ...m }) => ['c:' + key, m])]) };
  const shown = n => vm.runInContext(`D = { books: given.books, read: { rows: given.rated.slice(0, ${n}) }, taste: { model: tasteModel(given.markers, given.taste, {}, {}) } };
    tasteRefresh(); JSON.stringify(D.books.filter(candidateFilter()).map(b => b.key))`, list);
  // Act / Assert
  for (const n of [0, 1, 4, 6]) assert.equal(shown(n), '["good","bad","unmarked"]', `${n} ratings`);
});

// Eight books with the marker, of which the last also has the topic.
function withTopic(hidden, reviews = {}) {
  const ids = [...Array(8).keys()].map(n => 'c:' + n), markers = [graded('it'), graded('other'), { id: 'topic', kind: 'veto', label: 'topic' }];
  const taste = { ...Object.fromEntries(ids.map((id, n) => [id, n % 2 ? { it: 3 } : { other: 3 }])), 'c:7': { it: 3, topic: 3 }, 'c:only': { it: 1, topic: 3 } };
  return { ...page.tasteModel(markers, taste, {}, { reviews }), ...(hidden && { hidden }) };
}
const scoredBooks = n => [...Array(n).keys()].map(i => ({ id: 'c:' + i, score: i % 2 ? 92 : 30 }));

test('a topic blocks a book only for the reader who hides it, and otherwise says nothing about it', () => {
  // Arrange
  const of = hidden => { const model = withTopic(hidden); return id => page.tasteEstimate(model, page.tasteFit(model, scoredBooks(6)), id); };
  const mine = of(['consent:2026-12-30', 'topic']), open = of([]);
  // Act / Assert
  assert.equal(of(undefined)('c:7').veto, 'topic');
  assert.equal(mine('c:7').veto, 'topic');
  assert.equal(open('c:7').points, open('c:5').points);
  assert.equal(open('c:only'), null);
});

test('the fit counts exactly the scored books that nothing leaves out', () => {
  // Arrange
  const reviews = { 'r:unknown': { added: {} }, 'r:told': { added: { it: 2 } }, 'c:1': { removed: ['it'] }, 'c:3': { added: { topic: 1 } } };
  const scored = [...scoredBooks(8), { id: 'c:unfinished', score: null }, { id: 'r:unknown', score: 60 }, { id: 'r:told', score: 60 }];
  for (const [hidden, left] of [[[], ['r:unknown']], [['topic'], ['c:3', 'c:7', 'r:unknown']]]) {
    const model = withTopic(hidden, reviews), counts = scored.filter(r => r.score != null && !page.tasteLeftOut(model, r.id));
    // Act / Assert
    assert.equal(page.tasteFit(model, scored).n, counts.length);
    assert.deepEqual(scored.filter(r => r.score != null && page.tasteLeftOut(model, r.id)).map(r => r.id).sort(), left);
  }
  assert.equal(page.tasteLeftOut(withTopic([], reviews), 'r:unknown').unmarked, true);
  assert.equal(page.tasteLeftOut(withTopic(['topic'], reviews), 'c:3').veto, 'topic');
});

test('a reason names a book of the reader that shows it, one where they ticked it first, and never a tag that may not be told', () => {
  // Arrange
  const tags = { 'c:1': { sea: 3, ending: 3 }, 'c:3': { sea: 3, ending: 3 }, 'c:new': { sea: 3, ending: 3 } };
  const reasons = reviews => {
    const model = { ...withTopic([], reviews), tags };
    model.taste['c:new'] = { it: 3, other: 3 };
    const scored = scoredBooks(6), rated = scored.map(r => ({ ...r, m: page.tasteSeen(model, r.id) }));
    return page.tasteReasons(model, page.tasteEstimate(model, page.tasteFit(model, scored), 'c:new'), rated, { sea: 'moře' });
  };
  // Act
  const plain = reasons({}), ticked = reasons({ 'c:5': { helped: ['it'] }, 'c:4': { hurt: ['other'] } });
  // Assert
  assert.deepEqual([...plain].map(r => [r.label, r.good, r.said]).sort(), [['it', true, false], ['moře', true, false], ['other', false, false]]);
  for (const r of plain) assert.ok(r.good ? r.book.score === 92 : r.book.score === 30, r.label);
  assert.deepEqual([...ticked].filter(r => r.said).map(r => [r.label, r.book.id]).sort(), [['it', 'c:5'], ['other', 'c:4']]);
});

test('the points of the tag groups add up to the points of all tags', () => {
  // Arrange
  const tags = { 'c:a': { sea: 3, war: 2, love: 1 }, 'c:b': { sea: 1 }, 'c:c': { war: 3, love: 2 }, 'c:d': {}, 'c:e': {} };
  const taste = Object.fromEntries(Object.keys(tags).map((id, n) => [id, { it: n ? 3 : 2 }]));
  const groups = page.tagGroups([['sea', 'moře', 'Setting'], ['war', 'válka', 'Theme'], ['love', 'láska', 'Theme']]);
  const scored = [{ id: 'c:a', score: 92 }, { id: 'c:b', score: 60 }, { id: 'c:c', score: 30 }, { id: 'c:d', score: 75 }, { id: 'c:e', score: 60 }];
  const estimate = given => {
    const model = page.tasteModel([graded('it')], taste, tags, { reviews: {} }, given), fit = page.tasteFit(model, scored);
    return { fit, found: page.tasteEstimate(model, fit, 'c:c'), a: page.tasteEstimate(model, fit, 'c:a') };
  };
  // Act
  const { fit, found, a } = estimate(groups);
  // Assert
  assert.deepEqual(Object.keys(a.groups).sort(), ['Setting', 'Theme']);
  close(a.groups.Setting, fit.wt.sea);
  close(a.groups.Theme, fit.wt.war * 2 / 3 + fit.wt.love / 3);
  close(a.groups.Setting + a.groups.Theme, a.tagPoints);
  assert.deepEqual(Object.keys(found.groups), ['Theme']);
  assert.equal(estimate(undefined).found.points, found.points);
});

test('load() gives the model the group of each tag', () => {
  assert.match(read('data.js'), /model: \{ \.\.\.tasteModel\(.*\), groups: tagGroups\(list\.tags\) \}/);
});

test('a marker starts with points only where the file says why, and with 2 at most', () => {
  const markers = JSON.parse(read('book-markers.json')).markers.filter(m => m.kind === 'graded');
  for (const m of markers) assert.ok(m.prior === 0 ? !m.why : Math.abs(m.prior) <= 2 && m.why, m.id);
});

test('a fit with 100 ratings takes under 100 ms', () => {
  // Arrange
  const markers = JSON.parse(read('book-markers.json')).markers, marks = markers.filter(m => m.kind === 'graded').map(m => m.id);
  const names = [...Array(170).keys()].map(n => 't' + n), ids = [...Array(100).keys()].map(n => 'c:' + n);
  const some = (from, n, k) => Object.fromEntries([...Array(k).keys()].map(i => [from[(n * 7 + i * 11) % from.length], (n + i) % 3 + 1]));
  const model = page.tasteModel(markers, Object.fromEntries(ids.map((id, n) => [id, some(marks, n, 6)])),
    Object.fromEntries(ids.map((id, n) => [id, some(names, n, 14)])), { reviews: {} });
  const scored = ids.map((id, n) => ({ id, score: 30 + n * 37 % 63 }));
  // Act: the quickest of a few runs, as the others also measure the rest of the machine
  const times = [...Array(5)].map(() => { const t = performance.now(); page.tasteFit(model, scored); return performance.now() - t; });
  // Assert
  assert.ok(Math.min(...times) < 100, `${times.map(t => t.toFixed(0))} ms`);
});
