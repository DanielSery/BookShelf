import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));

const EVA = { id: 'eva', email: 'eva@example.com', created_at: '2026-12-29T10:00:00Z', user_metadata: { full_name: 'Eva' } };
const JAN = { id: 'jan', email: 'jan@example.com', user_metadata: {} };
const ROWS = {
  profiles: [{ user_id: 'eva', library: 'valmez', hidden_topics: ['war'], created_at: '2026-12-29T10:00:00Z' }],
  reviews: [{ user_id: 'eva', book_id: 'c:duna', title: 'Duna', score: 'endorse', notes: 'Skvělé.', withdrawn: true },
            { user_id: 'jan', book_id: 'c:cizi', title: 'Cizí', score: null, notes: 'Tajné.', withdrawn: false }],
  plan: [{ user_id: 'eva', book_id: 'c:hobit', state: 'want', position: 1, due: null, added_at: '2026-12-29T10:00:00Z' }],
};

// Stands in for supabase-js: the calls store.js and account.js make, on rows held in memory.
function fakeClient() {
  const client = { db: plain(ROWS), user: EVA, error: null, calls: [] };
  client.from = table => {
    let row = null, one = false;
    const only = {};
    const chain = {
      select: () => chain, order: () => chain, range: () => chain,
      eq: (k, v) => { only[k] = v; return chain; },
      single: () => { one = true; return chain; }, maybeSingle: () => { one = true; return chain; },
      upsert: r => { row = plain(r); return chain; },
      then: (ok, bad) => Promise.resolve().then(() => {
        if (client.error) return { data: null, error: client.error };
        if (row) {
          client.calls.push(`save ${table}`);
          const old = client.db[table].find(r => r.user_id === row.user_id);
          return { data: plain(Object.assign(old, row)), error: null };
        }
        const rows = plain(client.db[table].filter(r => Object.entries(only).every(([k, v]) => r[k] === v)));
        return { data: one ? rows[0] || null : rows, error: null, count: rows.length };
      }).then(ok, bad),
    };
    return chain;
  };
  client.rpc = async name => { client.calls.push(name); return { data: null, error: client.error }; };
  client.auth = {
    getSession: async () => ({ data: { session: client.user && { user: client.user } }, error: null }),
    signOut: async ({ scope }) => { client.calls.push(`signOut ${scope}`); client.user = null; return { error: null }; },
  };
  return client;
}

async function signedIn(client) {
  const saved = new Map(), events = [], element = { innerHTML: '' };
  const scope = vm.createContext({
    localStorage: { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, String(v)) },
    location: { hostname: 'localhost', hash: '' }, addEventListener() {},
    document: { dispatchEvent: e => events.push(e.type), addEventListener() {}, getElementById: () => element },
    Event, console: { error() {} },
  });
  vm.runInContext(read('review.js').match(/^const rvToday = .*$/m)[0], scope);
  for (const name of ['labels.js', 'data.js', 'config.js', 'store.js', 'account.js']) vm.runInContext(read(name), scope, { filename: name });
  const run = code => vm.runInContext(code, scope);
  scope.opening = Promise.resolve(client);
  await run('readerConnect(opening)');
  return { run, saved, events, element, hidden: () => plain(run('Reader.hidden')) };
}

// Makes the consent dialog answer at once.
function dialogAnswers(b, client, value) {
  const listeners = {}, shown = { times: 0 };
  Object.assign(b.element, {
    addEventListener: (type, fn) => { listeners[type] = fn; }, remove() {}, returnValue: value,
    showModal: () => { shown.times++; shown.callsBefore = [...client.calls]; listeners.close(); },
  });
  b.run('document.body = { insertAdjacentHTML() {} }');
  return shown;
}

test('the export holds every column of the reader\'s own rows and nothing of others', async () => {
  const b = await signedIn(fakeClient()), data = plain(await b.run('myDataExport()'));
  assert.deepEqual(data.account, { id: 'eva', email: 'eva@example.com', created_at: EVA.created_at, user_metadata: { full_name: 'Eva' } });
  assert.deepEqual(data.profile, ROWS.profiles[0]);
  assert.deepEqual(data.reviews, [ROWS.reviews[0]]);
  assert.deepEqual(data.plan, ROWS.plan);
});

test('an export that fails says so instead of giving half of the data', async () => {
  const client = fakeClient(), b = await signedIn(client);
  client.error = { code: '', message: 'TypeError: Failed to fetch' };
  await assert.rejects(b.run('myDataExport()'), { message: 'Údaje se nepodařilo stáhnout. Zkuste to znovu.' });
});

test('deleting the account signs out and clears what the browser keeps of it', async () => {
  const client = fakeClient(), b = await signedIn(client);
  assert.equal(b.saved.get('bookshelf.library'), 'valmez');
  await b.run('myDataDelete()');
  assert.deepEqual(client.calls, ['delete_account', 'signOut local']);
  assert.equal(b.saved.get('bookshelf.library'), '');
  assert.equal(b.saved.get('bookshelf.libraryfrom'), '');
});

for (const [name, error, message] of [
  ['refused by the server', { code: 'P0001', message: 'no' }, 'Server smazání odmítl (P0001), nic se nesmazalo.'],
  ['with an expired sign-in', { code: 'PGRST303', message: 'JWT expired' }, 'Přihlášení vypršelo, nic se nesmazalo. Přihlaste se znovu.'],
  ['without an answer', { code: '', message: 'TypeError: Failed to fetch' }, 'Server neodpověděl, smazání se nepodařilo potvrdit. Zkuste to znovu.'],
]) {
  test(`a deletion ${name} keeps the reader signed in and the browser as it was`, async () => {
    const client = fakeClient(), b = await signedIn(client);
    client.error = error;
    await assert.rejects(b.run('myDataDelete()'), { message });
    assert.deepEqual(client.calls, ['delete_account']);
    assert.equal(b.saved.get('bookshelf.library'), 'valmez');
    assert.equal(b.run('Reader.user.id'), 'eva');
  });
}

test('when another tab signed in someone else, nothing of theirs is deleted or exported', async () => {
  const client = fakeClient(), b = await signedIn(client);
  client.user = JAN;
  for (const act of ['myDataDelete()', 'myDataExport()']) {
    await assert.rejects(b.run(act), { message: 'Přihlášení se mezitím změnilo. Načtěte stránku znovu.' });
  }
  assert.deepEqual(client.calls, []);
});

test('consent is asked for before anything is saved, kept with the topics, and not asked for again', async () => {
  const client = fakeClient(), b = await signedIn(client), shown = dialogAnswers(b, client, 'souhlas');
  assert.equal(await b.run('topicsConsent()'), true);
  assert.deepEqual(shown.callsBefore, []);
  const kept = b.hidden();
  assert.equal(kept.length, 2);
  assert.equal(kept[0], 'war');
  assert.match(kept[1], /^consent:\d{4}-\d\d-\d\d$/);
  assert.deepEqual(client.db.profiles[0].hidden_topics, kept);
  assert.equal(await b.run('topicsConsent()'), true);
  assert.equal(shown.times, 1);
});

test('a refused consent saves nothing', async () => {
  const client = fakeClient(), b = await signedIn(client);
  dialogAnswers(b, client, '');
  assert.equal(await b.run('topicsConsent()'), false);
  assert.deepEqual(client.calls, []);
});

test('taking the consent back clears the topics too', async () => {
  const client = fakeClient(), b = await signedIn(client);
  dialogAnswers(b, client, 'souhlas');
  await b.run('topicsConsent()');
  await b.run('topicsRevoke()');
  assert.deepEqual(client.db.profiles[0].hidden_topics, []);
  assert.equal(b.run('topicsAgreed()'), false);
});

test('signed out, consent asks to sign in', async () => {
  const client = fakeClient();
  client.user = null;
  const b = await signedIn(client);
  await assert.rejects(b.run('topicsConsent()'), e => e.signIn === true);
  assert.deepEqual(b.events, ['reader-signin']);
});

test('the privacy page names a contact and is linked from the footer and the sign-in', () => {
  assert.match(read('soukromi.html'), /href="mailto:[^"@]+@[^"@]+\.\w+"/);
  assert.match(read('index.html').split('<footer')[1], /href="soukromi\.html"/);
  assert.match(read('account.js').split('function accountDraw')[0], /href="soukromi\.html"/);
});
