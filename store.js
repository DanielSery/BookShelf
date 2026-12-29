// The reader's own data. A change is in Reader only after the server confirmed it; a save that
// fails rejects with an Error whose message is Czech and ready to show, and Reader stays as it was.
// user: { id, name, email } or null; reviews: { book id: entry as in book-reviews.json };
// plan: { book id: { state, position, due, added_at } }.

const READER_LIBRARY = 'bookshelf.library';
// Where the browser's library comes from: 'account' for a copy of the account's own, 'fault' for one picked
// while the account could not load, empty for one picked signed out. A copy is never uploaded: it would bring
// back a library cleared on another device, or give it to the next reader who signs in here.
const READER_FROM = 'bookshelf.libraryfrom';
const READER_NOTES_MAX = 4000, READER_PAGE = 1000;
const readerKeep = (library, from) => { store(READER_LIBRARY, library || ''); store(READER_FROM, from); };
const READER_NOBODY = () => ({ user: null, library: recall(READER_LIBRARY) || null, hidden: [], reviews: {}, plan: {} });

const Reader = READER_NOBODY();
const readerFns = new Set();
let readerClient = null;
// Why the account is unknown; without it, no Reader.user means signed out.
let readerFault = '';

/** Calls fn(Reader) after every change. Returns a function that stops it. */
function readerOn(fn) {
  readerFns.add(fn);
  return () => readerFns.delete(fn);
}

function readerChange(part) {
  Object.assign(Reader, part);
  readerFns.forEach(fn => {
    // An error in a listener must not make a confirmed save look failed.
    try { fn(Reader); } catch (e) { console.error(e); }
  });
}

// One at a time: two quick saves of one book must arrive in order, and a load must not bring back
// what a save has just replaced.
let readerLast = Promise.resolve();
function readerRun(job) {
  const run = readerLast.then(job);
  readerLast = run.catch(() => {});
  return run;
}

// For saves: one made for a reader must not land in the account of another who signed in meanwhile.
function readerRunSave(job) {
  const asked = Reader.user && Reader.user.id;
  return readerRun(() => {
    if (asked && Reader.user && Reader.user.id !== asked) throw new Error('Mezitím se přihlásil někdo jiný, nic se neuložilo.');
    // A failed load keeps its own reader, so this fault belongs to another one.
    if (asked && !Reader.user && readerFault) throw new Error(readerFault);
    return job();
  });
}

function readerError(e) {
  if (e.code === '23514') {
    return new Error(/at most/.test(e.message) ? 'Víc knih už se do vašeho účtu nevejde, nic se neuložilo.'
      : 'Něco z toho je na uložení příliš dlouhé, nic se neuložilo. Zkraťte to a zkuste to znovu.');
  }
  if (['42501', 'PGRST301', 'PGRST303'].includes(e.code)) return new Error('Přihlášení vypršelo, nic se neuložilo. Přihlaste se znovu.');
  if (e.code) return new Error(`Server změnu odmítl (${e.code}), nic se neuložilo.`);
  return new Error('Server neodpověděl, uložení se nepodařilo potvrdit. Zkuste to znovu.');
}

async function readerAnswer(request) {
  const { data, error } = await request;
  if (error) throw readerError(error);
  return data;
}

const readerReview = r => ({
  title: r.title, author: r.author, score: r.score, ...(r.logged != null ? { logged: r.logged } : {}), notes: r.notes,
  ...(r.at ? { at: r.at } : {}), helped: r.helped, hurt: r.hurt, removed: r.removed, added: r.added,
  ...(r.withdrawn ? { withdrawn: true } : {}),
});
const readerReviewRow = e => ({
  title: e.title || '', author: e.author || '', score: e.score || null, logged: e.logged == null ? null : String(e.logged),
  notes: e.notes || '', at: e.at || null, helped: e.helped || [], hurt: e.hurt || [], removed: e.removed || [],
  added: e.added || {}, withdrawn: !!e.withdrawn,
});
const readerPlan = r => ({ state: r.state, position: r.position, due: r.due, added_at: r.added_at });
// Without added_at the server keeps the day the book was planned, or sets it for a new one.
const readerPlanRow = e => ({ state: e.state, position: e.position, due: e.due || null, ...(e.added_at ? { added_at: e.added_at } : {}) });

async function readerRows(table, id, entry) {
  const rows = [];
  for (;;) {
    const { data, error, count } = await readerClient.from(table).select('*', { count: 'exact' }).eq('user_id', id)
      .order('book_id').range(rows.length, rows.length + READER_PAGE - 1);
    if (error) throw error;
    rows.push(...data);
    if (!data.length || rows.length >= count) return Object.fromEntries(rows.map(r => [r.book_id, entry(r)]));
  }
}

const readerProfile = part => readerAnswer(readerClient.from('profiles')
  .upsert({ user_id: Reader.user.id, ...part }, { onConflict: 'user_id' }).select().single());

async function readerFetch() {
  let user = Reader.user;
  try {
    const { data, error } = await readerClient.auth.getSession();
    // Any other error means the server refused the stored session, so nobody is signed in.
    if (error && error.name === 'AuthRetryableFetchError') throw error;
    user = data.session && data.session.user;
    if (!user) {
      if (recall(READER_FROM) === 'fault') store(READER_FROM, '');
      readerFault = '';
      readerChange(READER_NOBODY());
      return;
    }
    const [profile, reviews, plan] = await Promise.all([
      readerClient.from('profiles').select('*').eq('user_id', user.id).maybeSingle(),
      readerRows('reviews', user.id, readerReview), readerRows('plan', user.id, readerPlan),
    ]);
    if (profile.error) throw profile.error;
    const { library, hidden_topics: hidden } = profile.data || {}, about = user.user_metadata || {};
    const picked = recall(READER_LIBRARY) || null, from = recall(READER_FROM);
    const upload = from === 'fault' ? picked !== (library || null) : !from && !library && !!picked;
    readerFault = '';
    if (!upload) readerKeep(library, 'account');
    readerChange({ user: { id: user.id, name: about.full_name || about.name || user.email, email: user.email },
                   library: upload ? picked : library || null, hidden: hidden || [], reviews, plan });
    // A failure here loses nothing: the browser keeps the choice and the next load tries again.
    if (upload) await readerProfile({ library: picked }).then(() => store(READER_FROM, 'account')).catch(() => {});
  } catch (e) {
    readerFault = 'Účet se nepodařilo načíst. Zkuste to za chvíli znovu.';
    const same = user && Reader.user && user.id === Reader.user.id;
    readerChange(same ? {} : READER_NOBODY());
    throw new Error(readerFault, { cause: e });
  }
}

/** Loads the signed-in reader's data, or empties Reader when nobody is signed in. */
const readerLoad = () => readerRun(readerFetch);

/** Takes a promise of the Supabase client and loads. Saves made meanwhile wait for it. */
const readerConnect = opening => readerRun(async () => {
  try {
    readerClient = await opening;
  } catch (e) {
    readerFault = 'Účet se nepodařilo načíst. Zkuste to za chvíli znovu.';
    readerChange({});
    throw new Error(readerFault, { cause: e });
  }
  await readerFetch();
});

function readerNeeded() {
  if (Reader.user) return;
  if (readerFault) throw new Error(readerFault);
  document.dispatchEvent(new Event('reader-signin'));
  throw Object.assign(new Error('Pro uložení se přihlaste.'), { signIn: true });
}

/** Saves the library to the account. Signed out it stays in this browser until the first sign-in; when the
    account could not load, until it does. null clears it. */
const readerSetLibrary = code => readerRunSave(async () => {
  const library = Reader.user ? (await readerProfile({ library: code || null })).library : code || null;
  readerKeep(library, Reader.user ? 'account' : readerFault ? 'fault' : '');
  readerChange({ library });
});

/** Saves the whole list of hidden topics. */
const readerSetHidden = ids => readerRunSave(async () => {
  readerNeeded();
  readerChange({ hidden: (await readerProfile({ hidden_topics: ids })).hidden_topics });
});

const readerSave = (part, table, id, row, entry) => readerRunSave(async () => {
  readerNeeded();
  const key = { user_id: Reader.user.id, book_id: id }, rows = readerClient.from(table);
  const saved = await readerAnswer(row ? rows.upsert({ ...key, ...row }, { onConflict: 'user_id,book_id' }).select().single()
    : rows.delete().match(key));
  const all = { ...Reader[part] };
  if (row) all[id] = entry(saved); else delete all[id];
  readerChange({ [part]: all });
});

/** Saves a review under its book id (c:… or r:…); null deletes it. */
async function readerSaveReview(id, entry) {
  // The database counts characters, not the UTF-16 units of .length.
  const over = entry ? [...(entry.notes || '')].length - READER_NOTES_MAX : 0;
  if (over > 0) throw new Error(`Poznámky mohou mít nejvýš ${num(READER_NOTES_MAX)} znaků, zkraťte je o ${num(over)}.`);
  return readerSave('reviews', 'reviews', id, entry && readerReviewRow(entry), readerReview);
}

/** Saves a book of the plan under its book id; null takes it out. */
const readerSavePlan = async (id, entry) => readerSave('plan', 'plan', id, entry && readerPlanRow(entry), readerPlan);
