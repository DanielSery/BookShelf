import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const files = [...read('index.html').matchAll(/<script src="([^"?]+)[^"]*"><\/script>/g)].map(m => [m[1], read(m[1])]);

// Stands in for the DOM: any read, write or call on it succeeds.
const anything = () => new Proxy(function () {}, {
  get: (_, key) => key === Symbol.toPrimitive ? () => '' : key === Symbol.iterator ? [][Symbol.iterator]
    : key === 'then' ? undefined : anything(),
  set: () => true,
  apply: () => anything(),
  construct: () => anything(),
});

function browserLike() {
  const page = vm.createContext({
    document: anything(), localStorage: anything(), sessionStorage: anything(), history: anything(), matchMedia: anything(),
    navigator: { userAgent: '' }, location: { hostname: 'localhost', protocol: 'http:', hash: '', search: '' },
    addEventListener() {}, dispatchEvent() {}, fetch: async () => { throw new Error('offline'); },
    Event, CustomEvent, URL, URLSearchParams, TextEncoder, TextDecoder, setTimeout, clearTimeout, console,
  });
  page.window = page;
  return page;
}

test('index.html loads app.js last and holds no script of its own but the theme snippet', () => {
  assert.equal(files.at(-1)[0], 'app.js');
  const inline = [...read('index.html').matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
  assert.equal(inline.length, 1);
  assert.match(inline[0], /bookshelf\.theme/);
});

// A const, let or class declared twice, or used by an earlier file while it loads, throws here.
test('the files load in page order in one shared scope', () => {
  const page = browserLike();
  for (const [name, code] of files) {
    assert.doesNotThrow(() => vm.runInContext(code, page, { filename: name }), `${name} does not load`);
  }
});

// Two functions of one name replace each other without an error.
test('no two top-level functions share a name', () => {
  const at = {};
  for (const [name, code] of files) {
    for (const [, fn] of code.matchAll(/^(?:async )?function\*? *([\w$]+)/gm)) (at[fn] ||= []).push(name);
  }
  assert.deepEqual(Object.entries(at).filter(([, where]) => where.length > 1), []);
});
