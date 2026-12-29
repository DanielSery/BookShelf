import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const files = [...read('index.html').matchAll(/<script src="([^"?]+)[^"]*"><\/script>/g)].map(m => m[1])
  .filter(name => !name.startsWith('vendor/')).map(name => [name, read(name)]);

// Stands for a ${…} inside a template literal.
const HOLE = '\u0001';

// Every string and template literal of a file with its line; literals inside a ${…} come separately.
function literals(code) {
  const out = [], lineAt = i => code.slice(0, i).split('\n').length;
  let i = 0;
  const quoted = q => {
    const at = i++;
    let s = '';
    while (code[i] !== q) { if (code[i] === '\\') i++; s += code[i++]; }
    i++;
    out.push([s, lineAt(at)]);
  };
  const template = () => {
    const at = i++;
    let s = '';
    while (code[i] !== '`') {
      if (code[i] === '\\') { s += code[i + 1]; i += 2; }
      else if (code.startsWith('${', i)) { i += 2; script('}'); i++; s += HOLE; }
      else s += code[i++];
    }
    i++;
    out.push([s, lineAt(at)]);
  };
  const regex = () => {
    let inClass = false;
    for (i++; inClass || code[i] !== '/'; i++) {
      if (code[i] === '\\') i++;
      else if (code[i] === '[') inClass = true;
      else if (code[i] === ']') inClass = false;
    }
    i++;
  };
  function script(end) {
    let depth = 0, before = '';
    while (i < code.length) {
      const c = code[i];
      if (c === end && !depth) return;
      if (code.startsWith('//', i)) { while (i < code.length && code[i] !== '\n') i++; continue; }
      if (code.startsWith('/*', i)) { i = code.indexOf('*/', i) + 2; continue; }
      if (c === '"' || c === "'") quoted(c);
      else if (c === '`') template();
      else if (c === '/' && (!before || /[=(,:;!&|?{}[\n>]/.test(before))) regex();
      else {
        if (c === '{') depth++;
        if (c === '}') depth--;
        i++;
      }
      if (!/\s/.test(c)) before = c;
    }
  }
  script();
  return out;
}

const SHOWN_ATTRIBUTES = /\b(?:title|aria-label|alt|placeholder)="([^"]*)"/g;

// What a reader sees or hears of a literal: the text between the tags and the spoken attributes.
function shown(literal) {
  const html = literal.replace(/<code>[\s\S]*?<\/code>/g, ' ').replace(/<i lang="en">[\s\S]*?<\/i>/g, ' ');
  const attributes = [...html.matchAll(SHOWN_ATTRIBUTES)].map(m => m[1]);
  return [html.replace(/<[^>]*>/g, ' ').replace(/<[^>]*$/, ' '), ...attributes].join(' ');
}

const FUNCTION_WORDS = `the and or of with without not in is are was were be been this that these those it its you your
  from for at as an if than then there here what which who why how when where will would could should can cannot
  has have did does no yes but only less any all some none other every each into about after before`.split(/\s+/);
const CONTENT_WORDS = `book books shelf more series volume volumes author authors read reading unread score scores review reviews
  marker markers notes note genre tag tags form origin access search filter filters show hide add added remove removed
  delete deleted save saved close back next cancel install open loading load error failed predicted prediction blocked
  borrow library loan edition translation original similar same map start similarity minimum finished finish picked
  novel novels stories verse adult young children classic world war history fiction science literary memoir fable
  endorse recommend neutral discourage oppose helped hurt veto minor clear central optional written candidate candidates
  notice notices cover blurb profile record matches nothing found try again click press paste choose tap
  title sources researched checked needs earlier mean sort deep dive dived gems print english czech`.split(/\s+/);

// Words of code and Czech words spelt the same.
const ALSO_CZECH = new Set(['no', 'start', 'none', 'as', 'an', 'at', 'in', 'is']);
const functionWords = new Set(FUNCTION_WORDS.filter(w => !ALSO_CZECH.has(w)));
const words = new Set([...FUNCTION_WORDS, ...CONTENT_WORDS].filter(w => !ALSO_CZECH.has(w)));

// Text that is English on purpose: it goes to GitHub, not on the page.
const NOT_SHOWN = new Set(['Review deleted', 'Review']);

function english(literal) {
  if (NOT_SHOWN.has(literal)) return [];
  const text = shown(literal).replaceAll(HOLE, ' ');
  // A lone lowercase word is mostly an id of the code (`read`, `title`), so only words no id uses count there.
  const isText = /\s/.test(literal.trim()) || /^\p{Lu}/u.test(text.trim()) || literal.includes('<');
  return (text.match(/(?<![\p{L}\d_.#[=-])\p{L}+(?![\p{L}\d_=-]|\.\p{L})/gu) || []).filter(w => {
    const low = w.toLowerCase();
    return isText ? words.has(low) : functionWords.has(low);
  });
}

test('the scan sees English in every kind of text', () => {
  const found = code => literals(code).flatMap(([s]) => english(s));
  assert.deepEqual(found("const x = 'Show more';"), ['Show', 'more']);
  assert.deepEqual(found('const x = `<b title="Remove ${esc(\'Any form\')}">Kniha</b>`;'), ['Any', 'form', 'Remove']);
  assert.deepEqual(found("joiner(t, 'or') // the shelf"), ['or']);
  assert.deepEqual(found("const x = s.replace(/'the'/g, 'kniha'), y = `<button class=\"book shelf\">Zpět</button>`;"), []);
});

test('no text in the js files is English', () => {
  const found = files.flatMap(([name, code]) => literals(code)
    .map(([s, line]) => [english(s), `${name}:${line} ${s.replaceAll(HOLE, '…').replace(/\s+/g, ' ').slice(0, 100)}`])
    .filter(([hits]) => hits.length).map(([hits, where]) => `${where} [${hits.join(', ')}]`));
  assert.deepEqual(found, []);
});

test('the name of the page stands in one place', () => {
  const places = files.flatMap(([name, code]) => literals(code).filter(([s]) => /Co číst dál|Book shelf/i.test(s)).map(() => name));
  assert.deepEqual(places, ['labels.js']);
});

function labels() {
  const page = vm.createContext({ document: {}, console });
  vm.runInContext(read('labels.js'), page);
  return expression => vm.runInContext(expression, page);
}

test('every marker of book-markers.json has a Czech label', () => {
  const inPage = labels()('Object.keys(MARKER_CS)');
  const inData = JSON.parse(read('book-markers.json')).markers.map(m => m.id);
  assert.deepEqual([...inPage].sort(), inData.sort());
});

test('Czech counts, dates, order and score words', () => {
  const run = labels();
  const count = n => run(`plural(${n}, ...TERM.book)`).replace(/\s/g, ' ');
  assert.deepEqual([0, 1, 2, 4, 5, 21, 1234].map(count),
    ['0 knih', '1 kniha', '2 knihy', '4 knihy', '5 knih', '21 knih', '1 234 knih']);
  assert.equal(run("day('2026-10-29')").replace(/\s/g, ' '), '29. 10. 2026');
  assert.deepEqual([...run("['Život', 'Zub', 'Chata', 'Cesta', 'Hora', 'Čas'].sort(byCzech)")], ['Cesta', 'Čas', 'Hora', 'Chata', 'Zub', 'Život']);
  assert.deepEqual([...run('[92, 75, 60, 50, 30].map(band)')], ['Skvělá', 'Dobrá', 'Průměrná', 'Slabá', 'Nesedla mi']);
  assert.equal(run('rng(60, 75)'), 'Průměrná–Dobrá');
});
