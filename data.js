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

function readDecorate(r, { RM, RF, PT, PW, OR }) {
  r.media = RM[r.key] || {};
  const f = RF[r.key] || {};
  r.genre = f.genre || ''; r.form = f.form || '';
  r.tags = allTags(f.tags, PT['r:' + r.key], f.genre, PW['r:' + r.key], f.form);
  r.belief = beliefOf(PW['r:' + r.key], f.form);
  // '' rather than 'adult': an unfaceted read row must not masquerade as adult,
  // or a missing facet row silently joins the wrong bucket instead of showing as a gap.
  r.audience = f.audience || '';
  r.origin = (OR[r.key] || {}).orig || '';
  r.plainHay = null;
  r.hay = [r.title, r.author, r.notes, GENRE[f.genre] || f.genre || '', ...tagLabels(r.tags),
           FORM[f.form] || f.form || '', AUDIENCE[f.audience] || f.audience || '',
           ORIGIN[r.origin] || ''].join(' ').toLowerCase();
  return r;
}

// After the review sheet saves or deletes an r: review. Rows are updated in place because
// D.readSeries holds the same objects.
function readSync(id, entry) {
  const key = id.slice(2), row = D.read.rows.find(r => r.key === key);
  if (!row) return;
  if (entry) { Object.assign(row, readDecorate(readRows({ reviews: { [id]: entry } })[0], D.readCtx)); return; }
  D.read.rows.splice(D.read.rows.indexOf(row), 1);
  const sid = D.readSeriesOf[key];
  if (!sid) return;
  delete D.readSeriesOf[key];
  const s = D.readSeries[sid];
  s.reads = s.reads.filter(r => r !== row);
  if (!s.reads.length) delete D.readSeries[sid];
}

const state = { view: 'candidates', terms: [] };
let D = null;

const LOOPBACK = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);

const store = (k, v) => { try { localStorage.setItem(k, v); } catch {} };
const recall = k => { try { return localStorage.getItem(k); } catch { return null; } };

async function load() {
  const get = async (p, kind) => {
    const r = await fetch(p, { cache: 'no-cache' });
    if (!r.ok) throw new Error(p + ' → HTTP ' + r.status);
    return kind === 'text' ? r.text() : r.json();
  };
  const [cache, media, readFacets, originDoc, deepText, sim, seriesDoc, worldsDoc,
         markersDoc, tasteText, reviewsDoc, profilesText] = await Promise.all([
    get('book-cache.json'), get('book-media.json'),
    // A missing facets file is survivable: the notices list the orphans.
    get('book-read-facets.json').catch(() => ({ facets: {} })),
    get('book-origin.json').catch(() => ({ books: {}, read: {} })),
    get('book-deep.jsonl', 'text').catch(() => ''),
    get('book-similarity.json').catch(() => null),
    get('book-series.json').catch(() => ({ series: {} })),
    get('book-worlds.json').catch(() => ({ worlds: {} })),
    get('book-markers.json').catch(() => null),
    get('book-taste.jsonl', 'text').catch(() => ''),
    get('book-reviews.json'),
    get('book-profiles.jsonl', 'text').catch(() => ''),
  ]);

  const ttl = cache._ttlDays || {};
  const M = media.media || {}, RM = media.readMedia || {}, SM = media.seriesMedia || {};
  const OB = originDoc.books || {}, OR = originDoc.read || {};
  const DEEP = Object.fromEntries(jsonl(deepText).filter(d => d.key).map(d => [d.key, d]));
  const PW = profileWeights(sim), PT = profileTags(PW);

  const books = cache.books.map(b => {
    const m = M[b.key] || {};
    const cz = b.cz || {}, et = b.enText || {};
    const gemRoute = cz.state !== 'verified' && GEM_LEVELS.includes(et.level);
    const tags = allTags(b.tags, PT['c:' + b.key], b.genre, PW['c:' + b.key], b.form);
    const belief = beliefOf(PW['c:' + b.key], b.form);
    const stale = [];
    for (const [route, r, k] of [['CZ print', cz, 'cz']]) {
      const lim = ttl[k + '.' + r.state], age = r.checked ? daysSince(r.checked) : null;
      if (lim && age != null && age > lim) stale.push(route + ' checked ' + age + ' d ago, TTL ' + lim + ' d');
    }
    return {
      key: b.key, cache: b, cz, media: m, stale, dossier: DEEP[b.key] || null,
      blocked: null, est: null, mid: -1,
      hasCz: cz.state === 'verified', hasEloan: cz.state === 'eloan',
      czEd: cz.state === 'none' ? b.czEdition || null : null,
      // A gem is a book worth hunting down in English (reader, 2026-10-25): neither
      // library has it in print, its English is easy for a non-native reader, and the
      // predicted score is 80 or more (lowered from 85 the same day).
      gemRoute, enGem: false,
      lib: cz.state === 'verified' ? cz.library || 'valmez' : '',
      genre: b.genre || '', tags, belief, form: b.form || '', audience: b.audience || 'adult',
      origin: (OB[b.key] || {}).orig || '',
      hay: [b.key, b.title, b.czTitle, b.author, m.blurb, m.pitch,
            GENRE[b.genre] || b.genre, ...tagLabels(tags), FORM[b.form] || b.form,
            AUDIENCE[b.audience] || b.audience,
            ORIGIN[(OB[b.key] || {}).orig] || ''].join(' ').toLowerCase(),
    };
  });

  const reviews = rvApplyPending(reviewsDoc);
  const readCtx = { RM, RF: readFacets.facets || {}, PT, PW, OR };
  const read = { rows: readRows(reviews).map(r => readDecorate(r, readCtx)) };

  const byBook = Object.fromEntries(books.map(b => [b.key, b]));
  const byReadTitle = Object.fromEntries(read.rows.map(r => [r.title, r]));
  const series = {}, seriesOf = {}, readSeries = {}, readSeriesOf = {};
  Object.entries(seriesDoc.series || {}).forEach(([id, s]) => {
    if (s.kind !== 'series') return;
    const members = (s.members || []).filter(m => byBook[m.key]);
    if (members.length) {
      series[id] = { ...s, id, members: members.map(m => ({ ...m, book: byBook[m.key] })) };
      members.forEach(m => { seriesOf[m.key] = id; });
    }
    const reads = (s.read || []).map(t => byReadTitle[t]).filter(Boolean);
    if (reads.length) {
      readSeries[id] = { ...s, id, reads };
      reads.forEach(r => { readSeriesOf[r.key] = id; });
    }
  });

  D = { profileTags: profileTagInfo(sim), cache, books, read, readCtx, sim, series, seriesOf, readSeries, readSeriesOf, seriesMedia: SM,
        seriesDoc: seriesDoc.series || {}, worlds: worldsDoc.worlds || {},
        taste: markersDoc && { model: tasteModel(markersDoc, tasteText, reviews, profilesText), fit: null } };
  if (D.taste) tasteRefresh();
  fillAccess();
}

// {tag: {label, group, n}} for every profile tag some book has. One that means the same as a theme is left to the theme.
function profileTagInfo(sim) {
  if (!sim) return {};
  const n = new Array(sim.tags.length).fill(0);
  sim.books.forEach(b => b.v.forEach(([f]) => { if (f < n.length) n[f]++; }));
  const same = new Set(Object.values(PROFILE_TAGS).filter(r => r.length === 1 && r[0].length === 1).map(r => r[0][0]));
  return Object.fromEntries(sim.tags.map(([id, label, , group], f) => [id, { label, group, n: n[f], theme: same.has(id) }])
    .filter(([, t]) => t.n));
}
