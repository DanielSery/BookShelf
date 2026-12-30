import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const TAGS = [
  ['sea', 'moře a lodě', 'Setting'], ['inner-life', 'vnitřní svět', 'Telling'], ['series', 'dlouhá série', 'Telling'], ['memoir', 'paměti', 'Kind'],
  ['dragons', 'draci', 'Kind', { scored: false }], ['suicide', 'sebevražda', 'Sensitive', { scored: false }],
  ['child-death', 'smrt dítěte', 'Sensitive', { spoiler: true, scored: false }], ['classic', 'klasika', 'Lists', { scored: false }],
];
const everyTag = Object.fromEntries(TAGS.map(([id]) => [id, 2]));

// The page's scripts with made-up data in D and simple stand-ins for the elements of the filter.
function page(tags = TAGS, profiles = { 'c:a': everyTag }) {
  const elements = {};
  const element = id => (elements[id] ||= { value: '', innerHTML: '', addEventListener() {} });
  const context = vm.createContext({ location: { hostname: 'x' }, TextEncoder, console, document: { getElementById: element, addEventListener() {} }, addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) });
  vm.runInContext(['labels', 'estimate', 'data', 'map', 'filters', 'search', 'views'].map(f => read(f + '.js')).join('\n'), context);
  context.given = { tags, profiles };
  vm.runInContext(`D = { profiles: given.profiles, profileTags: profileTagInfo(given.tags, given.profiles), read: { rows: [] }, series: {}, readSeries: {},
    books: [{ key: 'a', cache: {}, genre: 'ideas', tags: ['inner-life', 'long-series'] }] }`, context);
  return { element, run: code => vm.runInContext(code, context), json: code => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, context)) };
}

function offered(p) {
  return p.json(`Object.fromEntries(searchGroups('').at(-1).rows.map(({ opens, label }) => {
    SEARCH.group = opens;
    const [, ...tags] = searchGroups('')[0].rows;
    SEARCH.group = '';
    return [label, tags.map(e => e.t)];
  }))`);
}

test('the filter offers spoilers under a heading of their own and no dropped entry', () => {
  assert.deepEqual(offered(page()), {
    'Hlavní témata': ['t:inner-life', 't:long-series'], Druh: ['p:dragons', 'p:memoir'], 'Prostředí': ['p:sea'],
    'Ceny a seznamy': ['p:classic'], 'Citlivá témata': ['p:suicide'], 'Prozrazuje děj': ['p:child-death'],
  });
});

test('data of the version before, without the new field, still fills the filter', () => {
  const p = page(TAGS.slice(0, 4).map(t => t.slice(0, 3)), { 'c:a': { sea: 3, series: 2, memoir: 1 } });
  assert.deepEqual(offered(p), { 'Hlavní témata': ['t:inner-life', 't:long-series'], Druh: ['p:memoir'], 'Prostředí': ['p:sea'] });
});

test('a saved filter opens with the entries that replace the dropped ones', () => {
  const p = page();
  const saved = was => p.json(`savedTerms(${JSON.stringify(was)})`);
  assert.deepEqual(saved({ terms: [['t:introspective']] }), [['t:inner-life']]);
  assert.deepEqual(saved({ terms: [['p:series'], ['p:sea']] }), [['t:long-series'], ['p:sea']]);
  assert.deepEqual(saved({ themetag: 'big-questions' }), [['p:memoir', 'g:ideas']]);
  assert.deepEqual(saved({ terms: [['t:inner-life'], ['t:introspective'], ['g:sf', 'g:sf']] }), [['t:inner-life'], ['g:sf']]);
  assert.deepEqual(saved({ terms: [['g:ideas'], ['t:big-questions']] }), [['g:ideas']]);
  assert.deepEqual(saved({ terms: [['t:gone'], [7]] }), []);
});

test('every replacement is an entry the page knows', () => {
  const p = page();
  const known = new Set(readFileSync(new URL('../tools/similarity-prompt.md', import.meta.url), 'utf8').match(/^\| [a-z0-9-]+ (?=\|)/gm).map(x => x.slice(2, -1)));
  for (const t of p.json('Object.values(REPLACED_TERMS).flat()')) {
    const id = t.slice(2);
    assert.ok(t[0] === 'p' ? known.has(id) : p.run(`${t[0] === 'g' ? 'GENRE' : 'TAGS'}[${JSON.stringify(id)}]`), t);
  }
});

test('an unscored tag changes no score', () => {
  const p = page();
  const scores = extra => p.json(`(() => {
    const ids = [...Array(9).keys()].map(n => 'c:' + n);
    const markers = [{ id: 'up', kind: 'graded', prior: 5, label: 'U' }, { id: 'down', kind: 'graded', prior: -5, label: 'D' }];
    const taste = Object.fromEntries(ids.map((id, n) => [id, { up: n % 3 + 1, down: (n + 1) % 3 + 1 }]));
    const profiles = Object.fromEntries(ids.map((id, n) => [id, { sea: n % 3 + 1, memoir: 1, ...(n > 4 ? ${JSON.stringify(extra)} : {}) }]));
    const model = tasteModel(markers, taste, scoredTags(given.tags, profiles), { reviews: {} });
    const fit = tasteFit(model, ids.map((id, n) => ({ id, score: 40 + 6 * n })));
    return ids.map(id => tasteEstimate(model, fit, id));
  })()`);
  assert.deepEqual(scores({ dragons: 3, suicide: 2, 'child-death': 1, classic: 3 }), scores({}));
  assert.notDeepEqual(scores({ 'inner-life': 3 }), scores({}));
});

test('the call in load() leaves the unscored tags out', () => {
  assert.match(read('data.js'), /tasteModel\(markers, taste, scoredTags\(list\.tags, profiles\), reviews\)/);
});
