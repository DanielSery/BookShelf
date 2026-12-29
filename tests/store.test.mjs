import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));

const DEFAULTS = {
  profiles: { library: null, hidden_topics: [] },
  reviews: {},
  plan: { due: null, added_at: '2026-12-29T10:00:00+00:00' },
};
const KEYS = { profiles: ['user_id'], reviews: ['user_id', 'book_id'], plan: ['user_id', 'book_id'] };

// Stands in for supabase-js: the calls store.js makes, on tables held in memory. At most
// maxRows rows come back at once, as from the real server.
function fakeClient(maxRows = 1000) {
  const db = { profiles: [], reviews: [], plan: [] }, client = { db, user: null, error: null, authError: null, requests: [] };
  const request = table => {
    let act = 'select', row, one = false, span = [0, Infinity];
    const only = {};
    const chain = {
      select: () => chain,
      eq: (k, v) => { only[k] = v; return chain; },
      match: all => { Object.assign(only, all); return chain; },
      order: () => chain,
      range: (from, to) => { span = [from, to + 1]; return chain; },
      single: () => { one = true; return chain; },
      maybeSingle: () => { one = true; return chain; },
      upsert: r => { act = 'upsert'; row = plain(r); return chain; },
      delete: () => { act = 'delete'; return chain; },
      then: (ok, bad) => Promise.resolve().then(answer).then(ok, bad),
    };
    const answer = () => {
      client.requests.push(`${act} ${table}`);
      if (client.error) return { data: null, error: client.error };
      const same = r => Object.entries(act === 'upsert' ? Object.fromEntries(KEYS[table].map(k => [k, row[k]])) : only)
        .every(([k, v]) => r[k] === v);
      if (act === 'delete') { db[table] = db[table].filter(r => !same(r)); return { data: null, error: null }; }
      if (act === 'upsert') {
        const at = db[table].findIndex(same), next = { ...DEFAULTS[table], ...db[table][at], ...row };
        if (at < 0) db[table].push(next); else db[table][at] = next;
        return { data: plain(next), error: null };
      }
      const all = db[table].filter(same);
      if (one) return { data: all[0] ? plain(all[0]) : null, error: null };
      return { data: plain(all.slice(span[0], Math.min(span[1], span[0] + maxRows))), error: null, count: all.length };
    };
    return chain;
  };
  client.from = request;
  client.auth = {
    getSession: async () => ({ data: { session: client.user && { user: client.user } }, error: client.authError }),
  };
  return client;
}

const EVA = { id: 'eva', email: 'eva@example.com', user_metadata: { full_name: 'Eva' } };
const JAN = { id: 'jan', email: 'jan@example.com', user_metadata: {} };
const REVIEW = {
  title: 'Duna', author: 'Frank Herbert', score: 'endorse', logged: '9,5', notes: 'Skvělé.', at: '2026-12-29',
  helped: ['world'], hurt: [], removed: [], added: { world: 2 },
};

// A browser: what localStorage held before the page loaded, and the page's own scripts.
function browser(kept = {}) {
  const saved = new Map(Object.entries(kept)), events = [];
  const scope = vm.createContext({
    localStorage: { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, String(v)) },
    location: { hostname: 'localhost' }, document: { dispatchEvent: e => events.push(e.type) },
    Event, console: { error() {} },
  });
  for (const name of ['labels.js', 'data.js', 'store.js']) vm.runInContext(read(name), scope, { filename: name });
  const page = vm.runInContext('({ readerConnect, readerLoad, readerSetLibrary, readerSetHidden, readerSaveReview, readerSavePlan, readerOn })', scope);
  return { page, saved, events, reader: () => plain(vm.runInContext('Reader', scope)) };
}

async function signedIn(client, user = EVA, kept = {}) {
  const b = browser(kept);
  client.user = user;
  await b.page.readerConnect(Promise.resolve(client));
  return b;
}

test('signed out, the library stays in this browser and is there after a reload', async () => {
  const client = fakeClient(), b = browser();
  await b.page.readerConnect(Promise.resolve(client));
  await b.page.readerSetLibrary('valmez');
  assert.equal(b.reader().library, 'valmez');
  assert.equal(browser(Object.fromEntries(b.saved)).reader().library, 'valmez');
  assert.deepEqual(client.requests, []);
});

test('signed out, saving anything else asks to sign in and keeps nothing', async () => {
  const b = browser();
  await b.page.readerConnect(Promise.resolve(fakeClient()));
  const saves = [() => b.page.readerSaveReview('c:duna', REVIEW), () => b.page.readerSavePlan('c:duna', { state: 'want', position: 1 }),
                 () => b.page.readerSetHidden(['war'])];
  for (const save of saves) await assert.rejects(save, e => e.signIn === true && e.message === 'Pro uložení se přihlaste.');
  assert.deepEqual(b.events, ['reader-signin', 'reader-signin', 'reader-signin']);
  assert.deepEqual(b.reader(), { user: null, library: null, hidden: [], reviews: {}, plan: {} });
});

test('what one browser saves, another one loads the same', async () => {
  const client = fakeClient(), first = await signedIn(client);
  await first.page.readerSetLibrary('valmez');
  await first.page.readerSetHidden(['war', 'religion']);
  await first.page.readerSaveReview('c:duna', REVIEW);
  await first.page.readerSaveReview('r:old', { title: 'Stará', author: '', score: null, notes: '', helped: [], hurt: [], added: {} });
  await first.page.readerSavePlan('c:hobit', { state: 'want', position: 1.5, due: '2027-01-15' });
  const second = await signedIn(client);
  assert.deepEqual(second.reader(), first.reader());
  assert.deepEqual(second.reader(), {
    user: { id: 'eva', name: 'Eva', email: 'eva@example.com' }, library: 'valmez', hidden: ['war', 'religion'],
    reviews: { 'c:duna': REVIEW, 'r:old': { title: 'Stará', author: '', score: null, notes: '', helped: [], hurt: [], removed: [], added: {} } },
    plan: { 'c:hobit': { state: 'want', position: 1.5, due: '2027-01-15', added_at: '2026-12-29T10:00:00+00:00' } },
  });
});

test('null deletes a review and a planned book', async () => {
  const client = fakeClient(), b = await signedIn(client);
  await b.page.readerSaveReview('c:duna', REVIEW);
  await b.page.readerSavePlan('c:duna', { state: 'reading', position: 1 });
  await b.page.readerSaveReview('c:duna', null);
  await b.page.readerSavePlan('c:duna', null);
  assert.deepEqual([b.reader().reviews, b.reader().plan, client.db.reviews, client.db.plan], [{}, {}, [], []]);
});

test('a failed save says so in Czech and changes nothing', async () => {
  const client = fakeClient(), b = await signedIn(client);
  await b.page.readerSetLibrary('valmez');
  await b.page.readerSaveReview('c:duna', REVIEW);
  const before = b.reader();
  const failures = [
    [{ message: 'TypeError: Failed to fetch', code: '' }, /Server neodpověděl/],
    [{ message: 'A reader can keep at most 5000 rows in reviews', code: '23514' }, /Víc knih/],
    [{ message: 'new row violates check constraint', code: '23514' }, /příliš dlouhé/],
    [{ message: 'permission denied for table reviews', code: '42501' }, /Přihlášení vypršelo/],
    [{ message: 'boom', code: 'XX000' }, /XX000/],
  ];
  for (const [error, says] of failures) {
    client.error = error;
    await assert.rejects(b.page.readerSaveReview('c:duna', { ...REVIEW, notes: 'Jinak' }), { message: says });
    await assert.rejects(b.page.readerSaveReview('c:duna', null), { message: says });
    await assert.rejects(b.page.readerSetLibrary('roznov'), { message: says });
  }
  assert.deepEqual(b.reader(), before);
  assert.equal(b.saved.get('bookshelf.library'), 'valmez');
});

test('notes over the limit are refused before the server is asked', async () => {
  const client = fakeClient(), b = await signedIn(client);
  client.requests.length = 0;
  await assert.rejects(b.page.readerSaveReview('c:duna', { ...REVIEW, notes: '📚'.repeat(4001) }), /zkraťte je o 1\./);
  assert.deepEqual(client.requests, []);
  await b.page.readerSaveReview('c:duna', { ...REVIEW, notes: '📚'.repeat(4000) });
});

test('the first sign-in takes over the library picked signed out', async () => {
  const client = fakeClient(), b = await signedIn(client, EVA, { 'bookshelf.library': 'roznov' });
  assert.equal(b.reader().library, 'roznov');
  assert.equal(client.db.profiles[0].library, 'roznov');
});

test('a library already in the account wins over the one in the browser', async () => {
  const client = fakeClient();
  client.db.profiles.push({ user_id: 'eva', library: 'valmez', hidden_topics: [] });
  const b = await signedIn(client, EVA, { 'bookshelf.library': 'roznov' });
  assert.equal(b.reader().library, 'valmez');
  assert.equal(b.saved.get('bookshelf.library'), 'valmez');
  assert.equal(client.db.profiles[0].library, 'valmez');
});

test('a library cleared on one device does not come back from another', async () => {
  const client = fakeClient(), first = await signedIn(client);
  await first.page.readerSetLibrary('valmez');
  const second = await signedIn(client);
  await first.page.readerSetLibrary(null);
  await second.page.readerLoad();
  assert.equal(second.reader().library, null);
  assert.equal(client.db.profiles[0].library, null);
});

test('the library of one account is not given to the next one signed in here', async () => {
  const client = fakeClient(), b = await signedIn(client);
  await b.page.readerSetLibrary('valmez');
  client.user = null;
  await b.page.readerLoad();
  client.user = JAN;
  await b.page.readerLoad();
  assert.equal(b.reader().library, null);
  assert.ok(!client.db.profiles.some(p => p.user_id === 'jan'));
});

// A browser whose signed-in reader has valmez in the account and picked roznov while it could not load.
async function pickedInFault(client) {
  client.db.profiles.push({ user_id: 'eva', library: 'valmez', hidden_topics: [] });
  const b = browser();
  Object.assign(client, { user: EVA, error: { message: 'TypeError: Failed to fetch', code: '' } });
  await assert.rejects(b.page.readerConnect(Promise.resolve(client)));
  await b.page.readerSetLibrary('roznov');
  client.error = null;
  return b;
}

test('a library picked while the account could not load is saved once it loads', async () => {
  const client = fakeClient(), b = await pickedInFault(client);
  await b.page.readerLoad();
  assert.equal(b.reader().library, 'roznov');
  assert.equal(client.db.profiles[0].library, 'roznov');
});

test('after a sign-out, a library picked in a fault no longer replaces the one in an account', async () => {
  const client = fakeClient(), b = await pickedInFault(client);
  client.user = null;
  await b.page.readerLoad();
  client.user = EVA;
  await b.page.readerLoad();
  assert.equal(b.reader().library, 'valmez');
  assert.equal(client.db.profiles[0].library, 'valmez');
});

test('a save made for one reader does not land in the account of another', async () => {
  const client = fakeClient(), b = await signedIn(client);
  client.user = JAN;
  const loading = b.page.readerLoad(), saving = b.page.readerSaveReview('c:duna', REVIEW);
  await assert.rejects(saving, /přihlásil někdo jiný/);
  await loading;
  assert.deepEqual(client.db.reviews, []);
});

test('a library picked by one reader does not reach the account of another that failed to load', async () => {
  const client = fakeClient(), b = await signedIn(client);
  client.db.profiles.push({ user_id: 'jan', library: 'valmez', hidden_topics: [] });
  Object.assign(client, { user: JAN, error: { message: 'TypeError: Failed to fetch', code: '' } });
  const loading = b.page.readerLoad(), saving = b.page.readerSetLibrary('roznov');
  await Promise.all([assert.rejects(loading), assert.rejects(saving, /nepodařilo načíst/)]);
  client.error = null;
  await b.page.readerLoad();
  assert.equal(b.reader().library, 'valmez');
  assert.equal(client.db.profiles.find(p => p.user_id === 'jan').library, 'valmez');
});

test('signing out leaves only the library, and the next reader gets their own data', async () => {
  const client = fakeClient(), b = await signedIn(client);
  await b.page.readerSetLibrary('valmez');
  await b.page.readerSaveReview('c:duna', REVIEW);
  client.user = null;
  await b.page.readerLoad();
  assert.deepEqual(b.reader(), { user: null, library: 'valmez', hidden: [], reviews: {}, plan: {} });
  client.user = JAN;
  await b.page.readerLoad();
  assert.deepEqual(b.reader().user, { id: 'jan', name: 'jan@example.com', email: 'jan@example.com' });
  assert.deepEqual(b.reader().reviews, {});
});

test('every row is loaded when the server returns them in parts', async () => {
  const client = fakeClient(400);
  for (let i = 0; i < 1001; i++) client.db.reviews.push({ ...REVIEW, user_id: 'eva', book_id: `c:${i}` });
  assert.equal(Object.keys((await signedIn(client)).reader().reviews).length, 1001);
});

// Hidden topics are saved as one list, so a save on top of a half-loaded account would erase the rest.
test('an account that did not load is not saved to, but the library can still be picked', async () => {
  const client = fakeClient(), b = browser();
  Object.assign(client, { user: EVA, error: { message: 'TypeError: Failed to fetch', code: '' } });
  await assert.rejects(b.page.readerConnect(Promise.resolve(client)), /nepodařilo načíst/);
  await assert.rejects(b.page.readerSetHidden(['war']), e => !e.signIn && /nepodařilo načíst/.test(e.message));
  await b.page.readerSetLibrary('valmez');
  assert.equal(b.reader().library, 'valmez');
  assert.deepEqual(b.events, []);
  client.error = null;
  await b.page.readerLoad();
  assert.deepEqual([b.reader().user.id, client.db.profiles[0].library], ['eva', 'valmez']);
});

test('an unreachable sign-in server does not look like a sign-out', async () => {
  const client = fakeClient(), b = await signedIn(client);
  await b.page.readerSaveReview('c:duna', REVIEW);
  Object.assign(client, { user: null, authError: { name: 'AuthRetryableFetchError' } });
  await assert.rejects(b.page.readerLoad());
  assert.deepEqual(b.reader().reviews, { 'c:duna': REVIEW });
});

test('a save made while the account loads waits for it', async () => {
  const client = fakeClient(), b = browser();
  client.user = EVA;
  let open;
  const loading = b.page.readerConnect(new Promise(resolve => { open = resolve; }));
  const saving = b.page.readerSaveReview('c:duna', REVIEW);
  open(client);
  await Promise.all([loading, saving]);
  assert.deepEqual(b.reader().reviews, { 'c:duna': REVIEW });
});

test('listeners hear each change until they stop, and one that throws does not fail the save', async () => {
  const client = fakeClient(), b = await signedIn(client), heard = [];
  b.page.readerOn(() => { throw new Error('listener'); });
  const stop = b.page.readerOn(r => heard.push(r.library));
  await b.page.readerSetLibrary('valmez');
  stop();
  await b.page.readerSetLibrary(null);
  assert.deepEqual(heard, ['valmez']);
  assert.equal(b.reader().library, null);
});
