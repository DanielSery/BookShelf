// The no-agent estimate: a baseline plus each taste marker's effect, fitted from the read books'
// scores and pulled toward the priors in book-markers.json, most of them 0. A port of solve() in
// tools/taste.py; the constants below must match its chosen settings. Names are
// taste-prefixed because every top-level declaration shares one scope with index.html.

const TASTE_LAM = 10, TASTE_LAM_TAGS = 12.5, TASTE_RELAX = 1;
const TASTE_SHAPE = [0.33, 0.67, 1];
const TASTE_MIN_EVIDENCE = 2;
const TASTE_MIN_RATED = 5;

// taste and tags: {id: {marker or tag: strength 1-3}}; a book nobody has marked is missing from taste.
// groups: {tag: group}, for the points of each tag group.
// The page adds `hidden`, the topics a reader hides; without it every veto of the file blocks.
function tasteModel(markers, taste, tags, reviewsDoc, groups = {}) {
  return { groups, markers, byId: Object.fromEntries(markers.map(m => [m.id, m])), taste, tags, reviews: reviewsDoc.reviews || {} };
}

// What training sees: screening's markers, corrected by the reader's review.
function tasteSeen(model, id) {
  const rv = model.reviews[id] || {}, m = { ...(model.taste[id] || {}) };
  Object.entries(rv.added || {}).forEach(([t, s]) => { m[t] = Math.max(s, m[t] || 0); });
  (rv.removed || []).forEach(t => { delete m[t]; });
  return m;
}

const tasteMarked = (model, id) => !!model.taste[id] || Object.keys((model.reviews[id] || {}).added || {}).length > 0;

const tasteTopic = (model, t) => (model.byId[t] || {}).kind === 'veto';
const tasteStops = (model, t) => tasteTopic(model, t) && (!model.hidden || model.hidden.includes(t));
const tasteVeto = (model, m) => Object.keys(m).find(t => tasteStops(model, t)) || null;
const tasteValue = (model, t, s) => (model.byId[t].shape || TASTE_SHAPE)[s - 1];

function tasteSolve(M, v) {
  const n = v.length;
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    [M[c], M[p]] = [M[p], M[c]];
    [v[c], v[p]] = [v[p], v[c]];
    for (let r = c + 1; r < n; r++) {
      const f = M[r][c] / M[c][c];
      if (!f) continue;
      for (let k = c; k < n; k++) M[r][k] -= f * M[c][k];
      v[r] -= f * v[c];
    }
  }
  const x = new Float64Array(n);
  for (let r = n - 1; r >= 0; r--) {
    let s = v[r];
    for (let k = r + 1; k < n; k++) s -= M[r][k] * x[k];
    x[r] = s / M[r][r];
  }
  return x;
}

/** Why a scored book cannot count in the fit: { unmarked } when nothing is known about it, { veto } with the marker that
    blocks it, null when it counts. */
function tasteLeftOut(model, id) {
  if (!tasteMarked(model, id)) return { unmarked: true };
  const veto = tasteVeto(model, tasteSeen(model, id));
  return veto ? { veto } : null;
}

// scored: [{id, score}] for the books the reader has scored. A book his review vetoes is left out:
// its score is the veto's doing, and no weight should learn from it. null when no book is left,
// since the baseline is then unknown.
function tasteFit(model, scored) {
  const graded = model.markers.filter(m => m.kind === 'graded');
  const rows = scored.filter(r => r.score != null && !tasteLeftOut(model, r.id))
    .map(r => ({ ...r, m: tasteSeen(model, r.id), t: model.tags[r.id] || {} }));
  if (!rows.length) return null;
  const tagIds = [...new Set(rows.flatMap(r => Object.keys(r.t)))].sort();
  const cols = [...graded.map(m => m.id), ...tagIds.map(t => 'tag:' + t)];
  const P = cols.length + 1;
  const prior = [0, ...graded.map(m => m.prior), ...tagIds.map(() => 0)];
  const ticked = new Array(P).fill(0);
  rows.forEach(r => {
    const rv = model.reviews[r.id] || {};
    new Set([...(rv.helped || []), ...(rv.hurt || [])]).forEach(t => {
      const c = cols.indexOf(t);
      if (c >= 0) ticked[c + 1]++;
    });
  });
  // A marker the reader only ever ticked as hurting must not add points, nor the other way round: without
  // this, a tick on a book rated against it would, as ticks weaken the pull. Ticks on a book the fit leaves out,
  // such as an unfinished one, count here too.
  const said = Object.values(model.reviews).filter(rv => !rv.withdrawn);
  const helped = new Set(said.flatMap(rv => rv.helped || [])), hurt = new Set(said.flatMap(rv => rv.hurt || []));
  const side = [0, ...cols.map(t => helped.has(t) - hurt.has(t))];
  const lam = [0, ...graded.map(() => TASTE_LAM), ...tagIds.map(() => TASTE_LAM_TAGS)]
    .map((l, i) => l / (1 + TASTE_RELAX * ticked[i]));
  const row = r => [1, ...graded.map(m => r.m[m.id] ? tasteValue(model, m.id, r.m[m.id]) : 0),
                    ...tagIds.map(t => (r.t[t] || 0) / 3)];
  const A = rows.map(row);
  const AtA = Array.from({ length: P }, (_, i) => Float64Array.from({ length: P }, (_, j) =>
    A.reduce((s, a) => s + a[i] * a[j], 0)));
  const Aty = Float64Array.from({ length: P }, (_, i) => A.reduce((s, a, k) => s + a[i] * rows[k].score, 0));

  const pinned = new Array(P).fill(false);
  let theta = null;
  for (let more = true; more;) {
    theta = tasteSolve(AtA.map((r, i) => { const c = Float64Array.from(r); c[i] += pinned[i] ? 1e9 : lam[i]; return c; }),
      Aty.map((x, i) => x + (pinned[i] ? 0 : lam[i] * prior[i])));
    more = false;
    for (let i = 0; i < P; i++) if (!pinned[i] && side[i] * theta[i] < 0) pinned[i] = more = true;
  }
  const w = {}, wt = {};
  cols.forEach((c, i) => { if (c.startsWith('tag:')) wt[c.slice(4)] = theta[i + 1]; else w[c] = theta[i + 1]; });
  return { base: theta[0], w, wt, n: rows.length, ticked: Object.fromEntries(cols.map((c, i) => [c, ticked[i + 1]])) };
}

const tasteReady = fit => !!fit && fit.n >= TASTE_MIN_RATED;

// null when the reader has rated too few books or the markers' strengths add up to too little evidence: such
// a book would otherwise come out near the baseline, which is the average of books the reader chose to read and
// looks like a recommendation.
function tasteEstimate(model, fit, id) {
  const m = model.taste[id] || {};
  const veto = tasteVeto(model, m);
  if (veto) return { veto };
  // A topic the reader does not hide has no weight, so it tells nothing about the book either.
  const evidence = Object.entries(m).reduce((a, [t, s]) => a + (tasteTopic(model, t) ? 0 : s), 0);
  if (!tasteReady(fit) || evidence < TASTE_MIN_EVIDENCE) return null;
  const all = Object.entries(m).filter(([t]) => fit.w[t] != null)
    .map(([t, s]) => ({ id: t, label: model.byId[t].label, s, points: fit.w[t] * tasteValue(model, t, s) }));
  const parts = all.filter(p => Math.abs(p.points) >= 0.5).sort((a, b) => Math.abs(b.points) - Math.abs(a.points));
  let tagPoints = 0;
  const groups = {};
  Object.entries(model.tags[id] || {}).forEach(([t, x]) => {
    const points = (fit.wt[t] || 0) * x / 3, group = model.groups[t] || '';
    tagPoints += points;
    groups[group] = (groups[group] || 0) + points;
  });
  const raw = fit.base + all.reduce((s, p) => s + p.points, 0) + tagPoints;
  return { points: Math.max(0, Math.min(100, Math.round(raw))), parts, tagPoints, groups, base: fit.base, id, fit };
}

const TASTE_REASONS = 3;

/** What moved the estimate `te` most: [{ label, good, book, said }]. `book` is a book of the reader that shows it, `said` whether the
    reader ticked it there; when no reason has such a book, it is null. rated: [{ id, score, m }] of the books that count, m from
    tasteSeen(). tagLabels: {tag: label} of the tags that may be told. */
function tasteReasons(model, te, rated, tagLabels) {
  const traits = te.parts.map(({ id, label, points }) => ({ id, label, points, strength: r => r.m[id] || 0 }));
  const tags = Object.entries(model.tags[te.id] || {}).filter(([t]) => tagLabels[t])
    .map(([t, x]) => ({ id: 'tag:' + t, label: tagLabels[t], points: (te.fit.wt[t] || 0) * x / 3, strength: r => (model.tags[r.id] || {})[t] || 0 }));
  const all = [...traits, ...tags].filter(p => Math.abs(p.points) >= 0.5).sort((a, b) => Math.abs(b.points) - Math.abs(a.points));
  const used = new Set(), found = [];
  for (const p of all) {
    if (found.length === TASTE_REASONS) break;
    const good = p.points > 0, words = good ? ['endorse', 'recommend'] : ['discourage', 'oppose'];
    const said = r => ((model.reviews[r.id] || {})[good ? 'helped' : 'hurt'] || []).includes(p.id);
    const book = rated.filter(r => r.id !== te.id && p.strength(r) && (said(r) || words.includes(bandId(r.score))))
      .sort((a, b) => said(b) - said(a) || used.has(a.id) - used.has(b.id) || (good ? b.score - a.score : a.score - b.score) || p.strength(b) - p.strength(a))[0];
    if (!book) continue;
    used.add(book.id);
    found.push({ label: p.label, good, book, said: said(book) });
  }
  return found.length ? found : all.slice(0, TASTE_REASONS).map(p => ({ label: p.label, good: p.points > 0, book: null, said: false }));
}

// What tasteEstimate would say had the reader never reviewed this book. Where it says nothing, the reason:
// few when too few other books count, unknown when the book itself has too few markers.
function tasteWithout(model, scored, id) {
  const others = { ...model, reviews: { ...model.reviews } };
  delete others.reviews[id];
  const fit = tasteFit(others, scored.filter(r => r.id !== id));
  return tasteEstimate(others, fit, id) || (tasteReady(fit) ? { unknown: true } : { few: true });
}
