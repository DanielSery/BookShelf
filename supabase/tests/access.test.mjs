import { PGlite } from '@electric-sql/pglite';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { before, beforeEach, test } from 'node:test';

const MIGRATION = readFileSync(new URL('../migrations/0001_reader_data.sql', import.meta.url), 'utf8');
const REVIEWS = new URL('../../book-reviews.json', import.meta.url);

const A = '00000000-0000-4000-8000-00000000000a';
const B = '00000000-0000-4000-8000-00000000000b';
const TABLES = ['profiles', 'reviews', 'plan'];
const DENIED = { code: '42501' };
const TOO_BIG = { code: '23514' };

// The default privileges are those of an older Supabase project, the case where a missing revoke would show.
const SUPABASE_STUB = `
  create role anon nologin;
  create role authenticated nologin;
  create schema auth;
  create table auth.users (id uuid primary key);
  create function auth.uid() returns uuid language sql stable
    as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
  grant usage on schema auth, public to anon, authenticated;
  alter default privileges in schema public grant all on tables to anon, authenticated;
  alter default privileges in schema public grant all on functions to anon, authenticated;
`;

let db;

// As the Data API does it: one transaction under the caller's role and token.
const as = (role, uid, sql, params) => db.transaction(async tx => {
  await tx.query(`select set_config('request.jwt.claim.sub', $1, true)`, [uid ?? '']);
  await tx.exec(`set local role ${role}`);
  return tx.query(sql, params);
});
const reader = (uid, sql, params) => as('authenticated', uid, sql, params);
const visitor = (sql, params) => as('anon', null, sql, params);

// As the Data API does it: only the fields that were sent are named, so the rest take their defaults.
const save = (uid, table, row) => {
  const columns = Object.keys(row).map(c => `"${c}"`).join(', ');
  return reader(uid, `insert into public.${table} (${columns})
    select ${columns} from jsonb_populate_record(null::public.${table}, $1)`, [row]);
};

const rowsOf = async uid => Object.fromEntries(await Promise.all(TABLES.map(async t =>
  [t, (await db.query(`select to_jsonb(t) as row from public.${t} t where user_id = $1`, [uid])).rows.map(r => r.row)])));

async function fill(uid) {
  await save(uid, 'profiles', { user_id: uid, library: 'VALMEZ', hidden_topics: ['horror'] });
  await save(uid, 'reviews', { user_id: uid, book_id: 'c:dune', score: 'endorse', notes: `notes of ${uid}` });
  await save(uid, 'plan', { user_id: uid, book_id: 'c:hyperion', state: 'want', position: 1 });
}

before(async () => {
  db = new PGlite();
  await db.exec(SUPABASE_STUB);
  await db.exec(MIGRATION);
});

beforeEach(async () => {
  await db.exec('truncate auth.users cascade');
  await db.query('insert into auth.users values ($1), ($2)', [A, B]);
  await fill(A);
  await fill(B);
});

for (const table of TABLES) {
  test(`signed out reads and writes nothing in ${table}`, async () => {
    await assert.rejects(visitor(`select * from public.${table}`), DENIED);
    await assert.rejects(visitor(`insert into public.${table} (user_id) values ($1)`, [A]), DENIED);
    await assert.rejects(visitor(`update public.${table} set user_id = user_id`), DENIED);
    await assert.rejects(visitor(`delete from public.${table}`), DENIED);
    await assert.rejects(visitor(`truncate public.${table}`), DENIED);
  });

  test(`a token without a reader reaches no rows in ${table}`, async () => {
    assert.equal((await reader(null, `select * from public.${table}`)).rows.length, 0);
    assert.equal((await reader(null, `delete from public.${table}`)).affectedRows, 0);
  });

  test(`reader A reaches only their own rows in ${table}`, async () => {
    const before = await rowsOf(B);

    const seen = await reader(A, `select user_id from public.${table}`);
    const updated = await reader(A, `update public.${table} set user_id = user_id where user_id = $1`, [B]);
    const deleted = await reader(A, `delete from public.${table} where user_id = $1`, [B]);

    assert.deepEqual(seen.rows, [{ user_id: A }]);
    assert.equal(updated.affectedRows, 0);
    assert.equal(deleted.affectedRows, 0);
    await assert.rejects(reader(A, `truncate public.${table}`), DENIED);
    assert.deepEqual(await rowsOf(B), before);
  });

  test(`reader A cannot give their row in ${table} to B`, async () => {
    await db.query(`delete from public.${table} where user_id = $1`, [B]);

    await assert.rejects(reader(A, `update public.${table} set user_id = $1`, [B]), DENIED);
  });
}

test('reader A cannot insert as B', async () => {
  await db.query('delete from public.profiles where user_id = $1', [B]);

  await assert.rejects(save(A, 'profiles', { user_id: B }), DENIED);
  await assert.rejects(save(A, 'reviews', { user_id: B, book_id: 'c:new', score: 'oppose' }), DENIED);
  await assert.rejects(save(A, 'plan', { user_id: B, book_id: 'c:new', state: 'want', position: 2 }), DENIED);
});

test('reader A can change and delete their own rows', async () => {
  await reader(A, `insert into public.reviews (user_id, book_id, score) values ($1, 'c:dune', 'neutral')
    on conflict (user_id, book_id) do update set score = excluded.score`, [A]);
  await reader(A, `update public.profiles set library = 'ROZNOV'`);
  await reader(A, 'delete from public.plan');

  const own = await rowsOf(A);
  assert.equal(own.reviews[0].score, 'neutral');
  assert.equal(own.profiles[0].library, 'ROZNOV');
  assert.deepEqual(own.plan, []);
});

test('delete_account removes only the caller', async () => {
  const before = await rowsOf(B);

  await reader(A, 'select public.delete_account()');

  assert.deepEqual(await rowsOf(A), { profiles: [], reviews: [], plan: [] });
  assert.deepEqual(await rowsOf(B), before);
  assert.deepEqual((await db.query('select id from auth.users')).rows, [{ id: B }]);
});

test('delete_account is closed to visitors and does nothing without a reader', async () => {
  await assert.rejects(visitor('select public.delete_account()'), DENIED);
  await reader(null, 'select public.delete_account()');

  assert.equal((await db.query('select id from auth.users')).rows.length, 2);
});

test('delete_account ignores objects the caller puts in the way', async () => {
  await db.exec('grant create on schema public to authenticated');
  await reader(A, `create function public.uid() returns uuid language sql as $$ select '${B}'::uuid $$`);
  await db.transaction(async tx => {
    await tx.query(`select set_config('request.jwt.claim.sub', $1, true)`, [A]);
    await tx.exec('set local role authenticated; create temp table users (id uuid); set local search_path = pg_temp, public');
    await tx.query('select public.delete_account()');
  });

  assert.deepEqual((await db.query('select id from auth.users')).rows, [{ id: B }]);
  await db.exec('drop function public.uid(); revoke create on schema public from authenticated');
});

test('texts over their limit are refused', async () => {
  const review = over => save(A, 'reviews', { user_id: A, book_id: 'c:new', ...over });
  const long = n => 'x'.repeat(n);

  await review({ notes: long(4000) });
  await db.query(`delete from public.reviews where book_id = 'c:new'`);
  for (const over of [
    { book_id: 'c:' + long(199) }, { book_id: 'dune' }, { score: 'great' }, { logged: long(11) },
    { title: long(301) }, { author: long(301) }, { notes: long(4001) },
    { helped: [long(1500)] }, { hurt: [long(1500)] }, { removed: [long(1500)] },
    { added: { [long(1500)]: 1 } }, { added: [1] },
  ]) await assert.rejects(review(over), TOO_BIG, JSON.stringify(over).slice(0, 60));

  await assert.rejects(reader(A, 'update public.profiles set library = $1', [long(51)]), TOO_BIG);
  await assert.rejects(reader(A, 'update public.profiles set hidden_topics = $1', [[long(4000)]]), TOO_BIG);
  await assert.rejects(reader(A, `update public.plan set state = 'done'`), TOO_BIG);
});

test('a reader cannot keep rows past the cap, and the cap is each reader\'s own', async () => {
  const add = (uid, table, from, to) => reader(uid, table === 'reviews'
    ? `insert into public.reviews (user_id, book_id) select $1, 'c:' || n from generate_series($2::int, $3::int) n`
    : `insert into public.plan (user_id, book_id, state, position)
       select $1, 'c:' || n, 'want', n from generate_series($2::int, $3::int) n`, [uid, from, to]);

  for (const [table, cap] of [['reviews', 5000], ['plan', 2000]]) {
    await add(A, table, 1, cap - 1);
    await assert.rejects(add(A, table, cap, cap), TOO_BIG);
    await add(B, table, 1, 1);
  }
});

const SAMPLES = {
  'c:full': {
    title: 'Ozvěna věcí budoucích', author: 'James Islington', score: 'recommend', logged: '9.6',
    notes: 'Quotes "…" and\nlines', at: '2026-12-17', helped: ['coherent-world', 'discovery'], hurt: ['padding'],
    removed: ['bleakness'], added: { 'sex-volume': 1, 'coherent-world': 3 },
  },
  'r:withdrawn': {
    title: 'R.U.R.', author: 'Karel Čapek', score: null, withdrawn: true, notes: '', helped: [], hurt: [], added: {},
  },
};

async function assertKept(entries) {
  await db.query('delete from public.reviews where user_id = $1', [A]);
  for (const [book_id, entry] of Object.entries(entries)) await save(A, 'reviews', { user_id: A, book_id, ...entry });

  const kept = Object.fromEntries((await rowsOf(A)).reviews.map(({ user_id, book_id, ...rest }) => [book_id, rest]));
  // An absent field and its default mean the same to the page.
  const absent = { logged: null, at: null, removed: [], withdrawn: false };
  const expected = Object.fromEntries(Object.entries(entries).map(([id, entry]) => [id, { ...absent, ...entry }]));
  assert.deepEqual(kept, expected);
}

test('a review keeps every field', () => assertKept(SAMPLES));

test('every entry of book-reviews.json is kept without loss',
  { skip: !existsSync(REVIEWS) && 'book-reviews.json is no longer in the repository' },
  () => assertKept(JSON.parse(readFileSync(REVIEWS, 'utf8')).reviews));
