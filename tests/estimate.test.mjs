import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const context = vm.createContext({ location: { hostname: 'x' }, TextEncoder, console });
vm.runInContext(['labels', 'estimate', 'data'].map(f => read(f + '.js')).join('\n'), context);
const page = vm.runInContext('({ tasteModel, tasteFit, tasteEstimate, tagGroups, scoredTags })', context);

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

test('the points of the tag groups add up to the points of all tags', () => {
  // Arrange
  const tags = { 'c:a': { sea: 3, war: 2, love: 1 }, 'c:b': { sea: 1 }, 'c:c': { war: 3, love: 2 } };
  const taste = Object.fromEntries(Object.keys(tags).map((id, n) => [id, { it: n ? 3 : 2 }]));
  const groups = page.tagGroups([['sea', 'moře', 'Setting'], ['war', 'válka', 'Theme'], ['love', 'láska', 'Theme']]);
  const scored = [{ id: 'c:a', score: 92 }, { id: 'c:b', score: 60 }, { id: 'c:c', score: 30 }];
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
