// Must match score100() in tools/readlog.py: a book scored before the five words keeps its number.
const score100 = rv => {
  const x = rv.logged == null || !String(rv.logged).trim() ? NaN : +String(rv.logged).replace(',', '.');
  if (!Number.isFinite(x)) return WORD[rv.score] ?? null;
  return Math.round(x <= 10 ? x * 10 : x);
};

// Books read before they were on the shelf; a reviewed shelf book is a c: review instead.
const readRows = doc => Object.entries(doc.reviews || {})
  .filter(([id, rv]) => id.startsWith('r:') && 'score' in rv && !rv.withdrawn)
  .map(([id, rv]) => ({ title: rv.title || '', author: rv.author || '', score: score100(rv), notes: rv.notes || '',
                        at: rv.at, key: id.slice(2) }));

function readDecorate(r, { RM, RF, PT, PW }) {
  r.media = RM[r.key] || {};
  const f = RF[r.key] || {};
  r.genre = f.genre || ''; r.form = f.form || '';
  r.tags = allTags(f.tags, PT['r:' + r.key]);
  r.belief = beliefOf(PW['r:' + r.key], f.form);
  // '' rather than 'adult': an unfaceted read row must not masquerade as adult,
  // or a missing facet row silently joins the wrong bucket instead of showing as a gap.
  r.audience = f.audience || '';
  r.origin = f.origin || '';
  r.flags = f.flags ?? FLAG.noCover;
  r.plainHay = null;
  r.hay = [r.title, r.author, r.notes, GENRE[f.genre] || f.genre || '', ...tagLabels(r.tags),
           FORM[f.form] || f.form || '', AUDIENCE[f.audience] || f.audience || '',
           ORIGIN[r.origin] || ''].join(' ').toLowerCase();
  return r;
}

// {id of a volume that is not on the shelf, without its r: : its series}, from volumes.json and the details files.
const VOLUMES = new Map();
let volumesLoad = null;

// {key of a list of volumes: { open: the row that is open, null for none, shown: the rows of a long series asked for }}.
const VOLUME_LISTS = new Map();

/** Learns which series the reader's r: books belong to, and draws the page again when that changes anything. */
function loadVolumes() {
  volumesLoad ||= dataFile('volumes.json').then(found => {
    Object.entries(found).forEach(([sid, ids]) => ids.forEach(id => VOLUMES.set(id, sid)));
    if (!Object.keys(D.given).some(id => id.startsWith('r:') && VOLUMES.has(id.slice(2)) && !D.readSeriesOf[id.slice(2)])) return;
    readFill(D.given);
    render();
  }, () => { volumesLoad = null; });
}

// Must match shelf_slugs() in tools/readlog.py. null stands for an id that two books share.
function shelfSlugs() {
  const slugs = new Map();
  D.books.forEach(({ key, cache }) => new Set([cache.czTitle, cache.title].filter(Boolean).map(t => rvNewId(t, cache.author || '')))
    .forEach(id => slugs.set(id, slugs.has(id) ? null : 'c:' + key)));
  return slugs;
}

/** The shelf book that an r: id stands for since it came to the shelf, or null. Must match shelf_id() in tools/readlog.py. */
function shelfId(id, title = '') {
  const key = id.slice(2), known = D.readCtx.RF[key];
  D.wasOf ||= new Map(Object.values(D.seriesDoc || {}).flatMap(s => Object.entries(s.was || {}).filter(([k]) => D.byBook[k]).map(([k, was]) => ['r:' + was, 'c:' + k])));
  if (D.wasOf.has(id)) return D.wasOf.get(id);
  // list.json also names the books that were only rated by hand, with nothing about them.
  if (VOLUMES.has(key) || (known && known.genre) || Object.values(D.seriesDoc || {}).some(s => (s.read || []).includes(title))) return null;
  D.slugs ||= shelfSlugs();
  return D.slugs.get(id) || null;
}

/** The reviews with those of books that came to the shelf since moved to their shelf id, and {shelf id: the ids it was
    given under}. A review of the shelf book itself wins. Must match on_shelf() in tools/readlog.py. */
function shelfReviews(given) {
  const moved = {};
  Object.keys(given).filter(id => id.startsWith('r:')).forEach(id => {
    const to = shelfId(id, given[id].title);
    if (to) (moved[to] ||= [])[D.wasOf.has(id) ? 'unshift' : 'push'](id);
  });
  if (!Object.keys(moved).length) return { reviews: given, moved };
  const reviews = { ...given };
  Object.entries(moved).forEach(([to, from]) => {
    if (!('score' in (reviews[to] || {}))) reviews[to] = given[from[0]];
    from.forEach(id => { delete reviews[id]; });
  });
  return { reviews, moved };
}

/** Puts the reader's reviews into the page in place of the ones it had. Whoever calls it draws the view again. */
function readFill(given) {
  const { reviews, moved } = shelfReviews(given);
  const rows = readRows({ reviews }).map(r => readDecorate(r, D.readCtx));
  const byTitle = Object.fromEntries(rows.map(r => [r.title, r])), readSeries = {}, readSeriesOf = {}, bySeries = {};
  rows.forEach(r => { const sid = VOLUMES.get(r.key); if (sid) (bySeries[sid] ||= []).push(r); });
  Object.entries(D.seriesDoc).forEach(([id, s]) => {
    const reads = s.kind === 'series' ? [...new Set([...s.read.map(t => byTitle[t]).filter(Boolean), ...(bySeries[id] || [])])] : [];
    if (!reads.length) return;
    readSeries[id] = { ...s, reads };
    reads.forEach(r => { readSeriesOf[r.key] = id; });
  });
  D.taste.model.reviews = reviews;
  // `given` as it came: only what is stored may be saved and compared, never the moved copy.
  Object.assign(D, { given, moved, read: { rows }, readSeries, readSeriesOf });
  VOLUME_LISTS.forEach(list => { delete list.open; });
  if (Object.keys(given).some(id => id.startsWith('r:') && !readSeriesOf[id.slice(2)] && !D.wasOf.has(id))) loadVolumes();
  tasteRefresh();
}

const state = { view: 'candidates', terms: [] };
let D = null;

const LOOPBACK = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);

const store = (k, v) => { try { localStorage.setItem(k, v); } catch {} };
const recall = k => { try { return localStorage.getItem(k); } catch { return null; } };

async function getJson(path, options) {
  const r = await fetch(path, options).catch(() => null);
  if (!r) throw new Error(`Soubor ${path} se nepodařilo stáhnout.`);
  if (!r.ok) throw Object.assign(new Error(`Soubor ${path}: server vrátil chybu ${r.status}.`), { status: r.status });
  return r.json();
}

const DATA = { names: null, files: new Map() };

function dataNames() {
  DATA.names ||= getJson('data/manifest.json', { cache: 'no-cache' });
  DATA.names.catch(() => { DATA.names = null; });
  return DATA.names;
}

/** The parsed content of a file under data/, named without its hash. Each file loads once; a failed one can be asked for again. */
function dataFile(name) {
  if (!DATA.files.has(name)) {
    const file = openData(name);
    DATA.files.set(name, file);
    file.catch(() => DATA.files.delete(name));
  }
  return DATA.files.get(name);
}

async function openData(name) {
  const used = await dataNames();
  const path = names => {
    if (!names[name]) throw new Error(`Soubor data/${name} na webu chybí.`);
    return 'data/' + names[name];
  };
  try {
    return await getJson(path(used));
  } catch (e) {
    if (e.status !== 404) throw e;
    // The site was published again while this page was open, which renames the files.
    DATA.names = null;
    return getJson(path(await dataNames()));
  }
}

// Bits of the `flags` arrays in list.json. Must match tools/site_parts/books.py, as must COVER_URL and chunkOf.
const FLAG = { similar: 1, authorMap: 2, similarAuthors: 4, tips: 8, noCover: 16, noBlurb: 32 };
const COVER_URL = { o: n => `https://cache.obalkyknih.cz/file/cover/${n}/preview510`, l: n => `https://covers.openlibrary.org/b/id/${n}-M.jpg` };
const coverUrl = code => code && /^[ol]\d+$/.test(code) ? COVER_URL[code[0]](code.slice(1)) : code;

const FILES = 64;
function chunkOf(key) {
  let h = 0x811C9DC5;
  for (const byte of new TextEncoder().encode(key)) h = Math.imul(h ^ byte, 0x01000193) >>> 0;
  return String(h % FILES).padStart(2, '0');
}

// list.json holds one array per field.
const listRows = cols => (Object.values(cols)[0] || []).map((_, i) => Object.fromEntries(Object.entries(cols).map(([field, list]) => [field, list[i]])));
const weights = (names, pairs) => Object.fromEntries((pairs || []).map(x => [names[Math.floor(x / 3)], x % 3 + 1]));

async function load() {
  const get = path => getJson(path, { cache: 'no-cache' });
  const [list, reviewsDoc] = await Promise.all([dataFile('list.json'), ACCOUNTS ? null : get('book-reviews.json')]);
  const shelf = listRows(list.books), readList = listRows(list.read);
  const tagIds = list.tags.map(t => t[0]), markerIds = list.markers.map(m => m.id);

  const taste = {}, profiles = {};
  [['c:', shelf], ['r:', readList]].forEach(([kind, rows]) => rows.forEach(x => {
    if (x.markers) taste[kind + x.key] = weights(markerIds, x.markers);
    if (x.profile) profiles[kind + x.key] = weights(tagIds, x.profile);
  }));
  const PW = profileWeights(profiles), PT = profileTags(PW);

  const books = shelf.map(x => {
    const id = 'c:' + x.key, verified = x.cz === 'verified';
    const tags = allTags(x.tags, PT[id]);
    const checked = x.checked == null ? null : list.dates[x.checked];
    const lim = list.ttl[x.cz], age = checked ? daysSince(checked) : null;
    return {
      // What loadDetails() adds later: texts to media, edition and links to cz, czEd and cache.enCopy.
      key: x.key, cz: { state: x.cz, library: x.library, checked }, media: { cover: coverUrl(x.cover), coverOL: coverUrl(x.coverOL) },
      cache: { key: x.key, title: x.title, czTitle: x.czTitle, author: x.author, series: x.series, enText: { level: x.english } },
      flags: x.flags, before: x.before || [],
      stale: lim && age != null && age > lim ? ['dostupnost ověřena ' + day(checked)] : [],
      blocked: null, est: null, mid: -1,
      hasCz: verified, hasEloan: x.cz === 'eloan',
      czEd: x.cz === 'none' && x.czEdition ? {} : null,
      // A gem is a book worth hunting down in English (reader, 2026-10-25): neither
      // library has it in print, its English is easy for a non-native reader, and the
      // predicted score is 80 or more (lowered from 85 the same day).
      gemRoute: !verified && GEM_LEVELS.includes(x.english), enGem: false,
      lib: verified ? x.library || 'valmez' : '',
      genre: x.genre || '', tags, belief: beliefOf(PW[id], x.form), form: x.form || '', audience: x.audience || 'adult',
      origin: x.origin || '',
      hay: [x.key, x.title, x.czTitle, x.author, GENRE[x.genre] || x.genre, ...tagLabels(tags), FORM[x.form] || x.form,
            AUDIENCE[x.audience] || x.audience, ORIGIN[x.origin] || ''].join(' ').toLowerCase(),
    };
  });

  const markers = list.markers.map(m => ({ ...m, label: MARKER_CS[m.id] || m.label }));
  const reviews = ACCOUNTS ? { reviews: Reader.reviews } : rvApplyPending(reviewsDoc);
  const RF = Object.fromEntries(readList.map(x => [x.key, x]));
  const RM = Object.fromEntries(readList.map(x => [x.key, { cover: coverUrl(x.cover), coverOL: coverUrl(x.coverOL) }]));
  const readCtx = { RM, RF, PT, PW };

  const byBook = Object.fromEntries(books.map(b => [b.key, b]));
  const seriesDoc = Object.fromEntries(listRows(list.series).map(s =>
    [s.id, { ...s, members: s.members.map(([key, n]) => ({ key, n })) }]));
  const series = {}, seriesOf = {};
  Object.entries(seriesDoc).forEach(([id, s]) => {
    if (s.kind !== 'series') return;
    const members = s.members.filter(m => byBook[m.key]);
    if (!members.length) return;
    series[id] = { ...s, members: members.map(m => ({ ...m, book: byBook[m.key] })) };
    members.forEach(m => { seriesOf[m.key] = id; });
  });

  // sim and worlds stay null until mapReady() loads them.
  D = { profileTags: profileTagInfo(list.tags, profiles), profiles, books, byBook, readCtx, sim: null, worlds: null,
        series, seriesOf, seriesMedia: {}, seriesDoc,
        taste: { model: { ...tasteModel(markers, taste, scoredTags(list.tags, profiles), reviews), groups: tagGroups(list.tags) }, fit: null } };
  readFill(D.taste.model.reviews);
  fillAccess();
  // Also without a search, so that descriptions can be searched offline later.
  setTimeout(loadSearch, SEARCH_AFTER);
  if (ACCOUNTS) rvResume();
}

// The details file of a map id: c:<key>, r:<key>, s:<series> or rs:<series>. A whole series is in one file.
function detailsFile(mapId) {
  const at = mapId.indexOf(':'), kind = mapId.slice(0, at), id = mapId.slice(at + 1);
  return chunkOf((kind === 'c' ? D.seriesOf[id] : kind === 'r' ? D.readSeriesOf[id] : null) || id);
}

const DETAILS = { ready: new Set(), loading: new Map() };

/** Loads one details file into the books, read rows and series it covers, then fills the cards that wait for it. */
function loadDetails(file) {
  if (!DETAILS.loading.has(file)) {
    const done = dataFile(`details/${file}.json`).then(found => {
      Object.entries(found.books).forEach(([key, x]) => {
        const b = D.byBook[key];
        if (!b) return;
        Object.assign(b.media, x.media);
        Object.assign(b.cz, x.cz);
        if (b.czEd) Object.assign(b.czEd, x.czEdition);
        Object.assign(b.cache, { enCopy: x.enCopy, flags: x.flags });
      });
      Object.entries(found.read).forEach(([key, x]) => Object.assign(D.readCtx.RM[key] || {}, x.media));
      Object.assign(D.seriesMedia, found.series);
      Object.entries(found.series).forEach(([sid, s]) => (s.others || []).forEach(v => VOLUMES.set(v.id, sid)));
      DETAILS.ready.add(file);
      fillLate(file);
    });
    DETAILS.loading.set(file, done);
    done.catch(() => DETAILS.loading.delete(file));
  }
  return DETAILS.loading.get(file);
}

let searchWords = null, searchTold = false;
// The words of the descriptions: '' not asked for yet, 'loading', 'ready' or 'failed'.
let searchTexts = '';
// Long enough for the texts of the first cards to come first, on a slow connection too.
const SEARCH_AFTER = 4000;

const textsWanted = () => queryWords().length > 0 || state.terms.flat().some(isText);

/** Adds the words of the descriptions to what the search field looks through. */
function loadSearch() {
  if (!D || searchWords) return searchWords;
  searchTexts = 'loading';
  searchWords = dataFile('search.json').then(words => {
    D.books.forEach(b => {
      b.about = words[b.key] || '';
      b.hay += ' ' + b.about;
      b.plainHay = null;
    });
    searchTexts = 'ready';
    // The rows of the similar list copy the text of their volumes.
    MAP.built = null;
    searchDraw();
    if (textsWanted()) render();
  }, () => {
    searchWords = null;
    searchTexts = 'failed';
    searchDraw();
    termNotes();
    // Every key press tries again, so the reader is told once until the field gets the focus again. An open list says it itself.
    if (searchTold || SEARCH.open || !queryWords().length) return;
    searchTold = true;
    rvToast('Popisy knih se nepodařilo načíst. Hledá se jen v názvech, autorech, žánrech a štítcích.');
  });
  return searchWords;
}

/** The profiles without the tags that list.json keeps out of the scores. */
function scoredTags(tags, profiles) {
  const left = new Set(tags.filter(([, , , more]) => more && more.scored === false).map(([id]) => id));
  return Object.fromEntries(Object.entries(profiles).map(([id, w]) =>
    [id, Object.fromEntries(Object.entries(w).filter(([t]) => !left.has(t)))]));
}

const tagGroups = tags => Object.fromEntries(tags.map(([id, , group]) => [id, group]));

// {tag: {label, group, n}} for every profile tag some book has. One that means the same as a theme is left to the theme.
function profileTagInfo(tags, profiles) {
  const n = {};
  Object.values(profiles).forEach(p => Object.keys(p).forEach(t => { n[t] = (n[t] || 0) + 1; }));
  const same = new Set(Object.values(PROFILE_TAGS).filter(r => r.length === 1 && r[0].length === 1).map(r => r[0][0]));
  return Object.fromEntries(tags.filter(([id]) => n[id]).map(([id, label, group, more]) =>
    [id, { label, group, n: n[id], theme: same.has(id) || 'p:' + id in REPLACED_TERMS, spoiler: !!more && !!more.spoiler }]));
}
