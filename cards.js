// cache.obalkyknih.cz serves only registered library catalogues by Referer: it accepts
// localhost and refuses github.io, so off this PC the Open Library copy stands in.
const coverSrc = m => !LOOPBACK && /obalkyknih\.cz/.test(m.cover || '') ? m.coverOL : m.cover;

function cover(media, fallback) {
  const src = coverSrc(media);
  return src
    ? `<img class="cover" src="${esc(src)}" alt="" loading="lazy"
         onerror="this.outerHTML='<div class=&quot;cover-ph&quot;>${esc(fallback)}</div>'">`
    : `<div class="cover-ph">${esc(fallback)}</div>`;
}

// Takes already-escaped html. The toggle stays hidden until markClips() has
// measured the paragraph, so cards with a short reason never grow a dead button.
function whyBlock(html) {
  return `<p class="why clip">${html}</p>
    <button type="button" class="more" data-more hidden>Zobrazit více</button>`;
}

const badge = (cls, text, title = '') =>
  `<span class="badge ${cls}"${title ? ` title="${esc(title)}"` : ''}>${esc(text)}</span>`;
const pitchOf = m => m.pitch ? `<p class="pitch">${esc(m.pitch)}</p>` : m.blurb ? `<p class="blurb">${esc(m.blurb)}</p>` : '';
const tipsOf = (m = {}) => m.treasure ? `<p class="treasure"><b>Co v knize najdete</b>${esc(m.treasure)}</p>` : '';
// Drawn twice: under the cover on a card in the grid, in the text column on a phone and in
// the map panel, where the side column is too narrow to read. CSS shows one of the two.
const inlineTips = (has, mapId, draw) => has ? `<div class="tips inline">${late(mapId, draw)}</div>` : '';

// The parts of the drawn cards that wait for a details file: {number: [file, draw]}.
const LATE = new Map();
const LATE_RETRY = 5000;
let lateCount = 0;

/** draw() once the details of mapId are loaded; until then a stand-in that fillLate() replaces with it. */
const late = (mapId, draw, meanwhile = '') => lateFile(detailsFile(mapId), draw, meanwhile);

// file is a details file, or one of the where/ files of library.js.
function lateFile(file, draw, meanwhile = '') {
  if (DETAILS.ready.has(file) || WHERE.has(file)) return draw();
  LATE.set(String(++lateCount), [file, draw]);
  return `<span data-late="${lateCount}">${meanwhile}</span>`;
}

function fillLate(file) {
  const roots = new Set();
  document.querySelectorAll('[data-late]').forEach(el => {
    const [of, draw] = LATE.get(el.dataset.late) || [];
    if (of !== file) return;
    LATE.delete(el.dataset.late);
    roots.add(el.closest('.authorsheet') || F('view'));
    el.outerHTML = draw();
  });
  roots.forEach(cardsDrawn);
}

// A card asks for its details file about a screen before it is scrolled into view.
let nearCards = null;
document.addEventListener('cards-drawn', e => {
  nearCards ||= new IntersectionObserver(seen => seen.filter(x => x.isIntersecting).forEach(({ target }) => {
    nearCards.unobserve(target);
    const files = [...target.querySelectorAll('[data-late]')].map(el => (LATE.get(el.dataset.late) || [])[0]);
    const again = () => setTimeout(() => { if (target.isConnected) nearCards.observe(target); }, LATE_RETRY);
    Promise.all([...new Set(files.filter(Boolean))].map(f => f.startsWith(WHERE_FOLDER) ? loadWhere(f) : loadDetails(f))).catch(again);
  }), { rootMargin: '100% 0px' });
  new Set([...e.detail.querySelectorAll('[data-late]')].map(el => el.closest('.card')))
    .forEach(card => { if (card) nearCards.observe(card); });
});

// On a phone the side column is too narrow for the map links, so the action row repeats them
// behind a ⋯ menu and CSS shows one of the two.
function cardActions(o) {
  const more = o.mapId && mapHas(o.mapId) ? `<details class="pop cardmore"><summary class="icon" aria-label="${esc('Další možnosti: ' + o.title)}">
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg></summary>
    <div class="poppanel">${mapCardLinks(o.mapId)}</div></details>` : '';
  return o.actions || more ? `<div class="cardacts">${o.actions || ''}${more}</div>` : '';
}

// Read by detail.js.
const DETAIL_AT = '#kniha-';

/** The address of the page of a map id; a series opens at its first volume. Empty for a book that is not on the shelf. */
function detailLink(mapId = '') {
  const at = mapId.indexOf(':'), kind = mapId.slice(0, at), id = mapId.slice(at + 1);
  const key = kind === 'c' ? id : kind === 's' ? D.series[id]?.members[0].key : null;
  return key && D.byBook[key] ? DETAIL_AT + encodeURIComponent(key) : '';
}

function shell(o) {
  const page = detailLink(o.mapId);
  return `<article class="card ${o.tone || 'bN'}${o.dim ? ' dim' : ''}${o.hasTips ? ' has-tips' : ''}" data-key="${esc(o.key)}">
    <div class="colside">${cover(o.media, o.fallback)}${o.mapId && mapHas(o.mapId) ? mapCardLinks(o.mapId) : ''}${
      o.hasTips ? `<div class="tips side">${late(o.mapId, o.tips)}</div>` : ''}</div>
    <div>
      <div class="bk-title">${page ? `<a href="${esc(page)}">${esc(o.title)}</a>` : esc(o.title)}${o.alt ? ` <span class="bk-alt">(${esc(o.alt)})</span>` : ''}</div>
      ${o.author ? `<div class="bk-author">${esc(o.author)}</div>` : ''}
      ${o.score != null ? `<div class="score">${o.score}</div>` : ''}
      ${o.badges.length ? `<div class="badges">${o.badges.join('')}</div>` : ''}
      ${o.body || ''}
      ${cardActions(o)}
    </div>
  </article>`;
}

const GEM_LEVELS = ['easy', 'moderate'];

// Filled by plan.js.
const planSlot = key => `<span data-planslot="${esc(key)}"></span>`;

const missingBefore = b => b.before.map(ref => ref.replace(/^\((.*)\)$/, '$1').replace(/, not on the shelf$/, ''));

function applyTaste(b, model, te) {
  b.taste = te;
  b.blocked = te && te.veto ? model.byId[te.veto].label : null;
  b.est = te && !te.veto ? [te.points, te.points] : null;
  b.mid = b.est ? te.points : -1;
}

// Must match readlog.rows() in tools/readlog.py: a scored or not-finished entry, never a withdrawn one.
const pageReview = b => { const rv = D.taste && D.taste.model.reviews['c:' + b.key]; return rv && 'score' in rv && !rv.withdrawn ? rv : null; };

function tasteRefresh() {
  const { model } = D.taste;
  const scored = D.taste.scored = D.read.rows.map(r => ({ id: 'r:' + r.key, score: r.score }))
    .concat(D.books.filter(pageReview).map(b => ({ id: 'c:' + b.key, score: WORD[pageReview(b).score] ?? null })));
  const fit = D.taste.fit = tasteFit(model, scored);
  D.taste.guesses = new Map();
  D.books.forEach(b => applyTaste(b, model, tasteEstimate(model, fit, 'c:' + b.key)));
  MAP.built = MAP.wix = null;
}

let guessing = false;

/** One part of what a read book would be estimated at without its own review: 'score' or 'volume' for the words
    beside the rating on a card or in a list of volumes, 'detail' for the reasons. A stand-in until it is worked out. */
function readGuess(id, part) {
  const g = D.taste.guesses.get(id);
  if (!g && !guessing) { guessing = true; setTimeout(readGuessNext); }
  const wait = html => `<span data-guess="${esc(id)}" data-part="${part}">${html}</span>`;
  if (part === 'detail') {
    // Holds the place of the reasons, so that the list does not move as they come.
    if (!g) return wait('<details class="scoring" style="visibility: hidden"><summary>Proč</summary></details>');
    if (g.veto) return tasteBlock({ taste: g, blocked: D.taste.model.byId[g.veto].label });
    return g.points == null ? '' : `<details class="scoring"><summary>Proč</summary>${tasteBlock({ taste: g })}</details>`;
  }
  const words = !g ? 'Odhad se počítá' : g.unknown ? 'O knize víme příliš málo' : g.points == null ? '' : `Odhad: ${rng(g.points, g.points)}`;
  const html = !words ? '' : part === 'score' ? ` <span class="bk-alt">${words}</span>` : ` · ${words}`;
  return g ? html : wait(html);
}

// Each fit can take a tenth of a second, so the page gets a pause after every one.
function readGuessNext() {
  const waiting = [...document.querySelectorAll('[data-guess]')];
  guessing = waiting.length > 0;
  if (!guessing) return;
  const onScreen = el => { const { top, bottom } = el.getBoundingClientRect(); return bottom > 0 && top < innerHeight; };
  const id = (waiting.find(onScreen) || waiting[0]).dataset.guess;
  const g = tasteWithout(D.taste.model, D.taste.scored, id);
  D.taste.guesses.set(id, g);
  waiting.filter(el => el.dataset.guess === id).forEach(el => { el.outerHTML = readGuess(id, el.dataset.part); });
  if (g.few) F('readfew').hidden = false;
  setTimeout(readGuessNext);
}

function tasteBlock(b) {
  const t = b.taste;
  if (t.veto) return `<p class="why">Knihu blokuje rys <b>${esc(b.blocked)}</b>.</p>`;
  const signed = x => `${x < 0 ? '−' : '+'}${Math.abs(Math.round(x))}`;
  const tags = Math.round(t.tagPoints);
  const items = t.parts.map(p => `<li><span class="v ${p.points < 0 ? 'costs' : 'earns'}">${signed(p.points)}</span>
      ${esc(p.label)}${p.s < 3 ? ` <span class="bk-meta">${p.s}/3</span>` : ''}</li>`).join('')
    + (tags ? `<li><span class="v ${tags < 0 ? 'costs' : 'earns'}">${signed(tags)}</span> téma a prostředí</li>` : '');
  return `<div class="markers"><b>Odhad podle rysů: ${t.points}</b>, váš základ je ${Math.round(t.base)}${items ? `<ul>${items}</ul>` : ''}</div>`;
}

// `ref` is a cache key, or the r: id of a book read before it was on the shelf.
const REVIEW_BUTTON = {
  add: ['Mám přečteno', '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>'],
  edit: ['Upravit hodnocení', '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.4 3.6a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>'],
};
const reviewButton = (ref, act = 'add') => D.taste
  ? `<button type="button" class="rvopen" data-review="${esc(ref)}">${REVIEW_BUTTON[act][1]}${REVIEW_BUTTON[act][0]}</button>` : '';
const reviewLink = (ref, act = 'add') => D.taste
  ? `<button type="button" class="linkish rvinline" data-review="${esc(ref)}">${REVIEW_BUTTON[act][0]}</button>` : '';

// The data mixes "X #2", "X (book 2)" and "X, volume 2".
const seriesName = s => s && s.replace(/,? \(?(?:book|volume) (\d+)[^)]*\)?$/i, ' #$1');
const NEEDS_EARLIER = 'Navazuje na knihu, která v nabídce není';

function candidateCard(b) {
  const gaps = missingBefore(b), czt = b.cache.czTitle, en = b.cache.title, mapId = 'c:' + b.key;
  const hasTips = !!(b.flags & FLAG.tips), tips = () => tipsOf(b.media);
  return shell({
    key: b.key, media: b.media, fallback: b.cache.author || '', dim: !!b.blocked, mapId,
    tone: b.est ? tone(b.mid) : 'bN', score: b.est ? rng(b.est[0], b.est[1]) : '—',
    title: czt || en, alt: czt && en && czt !== en ? en : '',
    author: [b.cache.author, seriesName(b.cache.series)].filter(Boolean).join(' · '),
    badges: [
      beliefBadge(b.belief),
      D.taste && !b.taste && !b.blocked && (tasteReady(D.taste.fit)
        ? badge('', 'málo údajů', 'O této knize toho víme příliš málo, abychom odhadli hodnocení')
        : badge('', 'zatím bez odhadu', `Odhad ukážeme, až ohodnotíte aspoň ${TASTE_MIN_RATED} přečtených knih`)),
      b.blocked && badge('blocked', `${TERM.blocked} · ${b.blocked}`),
      ...gaps.map(g => badge('risk high', 'nejdřív ' + g, NEEDS_EARLIER)),
    ].filter(Boolean),
    hasTips, tips, actions: borrowLink(b) + infoButton(b) + planSlot(b.key) + reviewButton(b.key),
    body: `${late(mapId, () => pitchOf(b.media))}${inlineTips(hasTips, mapId, tips)}
      <div class="access">${accessLabels(b)}</div>`,
  });
}

// The reader reads a series whole and never picks single titles out of one (2026-10-25),
// so a series is one entry: its range is the mean of its volumes' ranges, and a volume
// that fails a hard filter blocks the series, because reading it whole means reading that.
function seriesEntry(s) {
  const vols = s.members.map(m => m.book), first = vols[0];
  const stop = vols.find(b => b.blocked);
  const scored = vols.filter(b => b.est && !pageReview(b));
  const est = !stop && scored.length
    ? [0, 1].map(i => Math.round(scored.reduce((t, b) => t + b.est[i], 0) / scored.length)) : null;
  return {
    isSeries: true, key: 'series:' + s.id, s, vols, est, mid: est ? (est[0] + est[1]) / 2 : -1,
    blocked: stop ? stop.blocked : null, blockedVol: stop || null,
    cache: { czTitle: s.name, title: s.nameEn || '', author: first.cache.author || '' },
    media: first.media, genre: first.genre, tags: [...new Set(vols.flatMap(b => b.tags))],
    form: first.form, audience: first.audience, origin: first.origin,
    hay: [s.name, s.nameEn, TERM.series, ...vols.map(b => b.hay)].join(' ').toLowerCase(),
  };
}

function groupSeries(books) {
  const out = [], done = new Set();
  books.forEach(b => {
    const id = D.seriesOf[b.key];
    if (!id) return out.push(b);
    if (!done.has(id)) { done.add(id); out.push(seriesEntry(D.series[id])); }
  });
  return out;
}

function volumeLine(b) {
  const czt = b.cache.czTitle, en = b.cache.title, rv = pageReview(b);
  if (rv) return `${esc(czt || en)} <span class="vr">· ${rv.score ? `${TERM.read} · ${SCORE_CS[rv.score]}` : TERM.unfinished} · ${reviewLink(b.key, 'edit')}</span>`;
  const range = b.blocked ? `${TERM.blocked} · ${esc(b.blocked)}` : b.est ? rng(b.est[0], b.est[1]) : '—';
  return `${esc(czt || en)}${czt && en && czt !== en ? ` <span class="vr">(${esc(en)})</span>` : ''}
    <span class="vr">· ${range}${missingBefore(b).map(g => ` · nejdřív ${esc(g)}`).join('')}${D.taste ? ' · ' + reviewLink(b.key) : ''}</span>
    <div class="access">${accessLabels(b)}${borrowLink(b)}${infoButton(b)}</div>`;
}

const volumeList = s => `<ol class="vols">${s.members.map(m =>
  `<li${m.n ? ` value="${+m.n}"` : ''}>${volumeLine(m.book)}</li>`).join('')}</ol>`;

function seriesCard(e) {
  const s = e.s, gapped = e.vols.some(b => missingBefore(b).length), mapId = 's:' + s.id;
  const hasTips = !!(s.flags & FLAG.tips), tips = () => tipsOf(D.seriesMedia[s.id]);
  const note = () => { const m = D.seriesMedia[s.id]; return m && m.note ? `<div class="leaned">${esc(m.note)}</div>` : ''; };
  // s.read is what the owner of the page has read.
  const read = ACCOUNTS ? ((D.readSeries[s.id] || {}).reads || []).map(r => r.title) : s.read;
  const done = read.map(t => `${TERM.read}: ${t}`);
  // A member numbered past the count (a companion collection) fills no counted volume.
  const missing = s.volumes ? s.volumes - s.members.filter(m => !(m.n > s.volumes)).length - read.length : 0;
  if (missing > 0) done.push(`${plural(missing, ...TERM.moreVolumes)} ${TERM.outside}`);
  return shell({
    key: e.key, media: e.media, fallback: e.cache.author, dim: !!e.blocked, mapId,
    tone: e.est ? tone(e.mid) : 'bN', score: e.est ? rng(e.est[0], e.est[1]) : '—',
    title: s.name, alt: s.nameEn && s.nameEn !== s.name ? s.nameEn : '', author: e.cache.author,
    badges: [
      badge('series', TERM.series + (s.volumes ? ' · ' + plural(s.volumes, ...TERM.volume) : '')),
      e.blocked && badge('blocked', `${TERM.blocked} · ${e.blocked} · ${e.blockedVol.cache.czTitle || e.blockedVol.cache.title}`),
      gapped && badge('risk high', 'nejdřív předchozí svazky', NEEDS_EARLIER),
    ].filter(Boolean),
    hasTips, tips, actions: planSlot(e.key),
    body: `${late(mapId, () => pitchOf(e.media))}${inlineTips(hasTips, mapId, tips)}
      ${done.length ? `<div class="vols-done">${done.map(esc).join(' · ')}</div>` : ''}
      <div class="access">${accessLabels(e)}</div>
      ${volumeList(s)}
      ${late(mapId, note)}`,
  });
}

// A series read whole is one entry on the Read tab too, scored as the mean of its volumes;
// each volume keeps its own score and notes inside the card.
function readSeriesEntry(s) {
  const vols = s.reads, first = vols[0];
  const scored = vols.filter(r => r.score != null);
  const score = scored.length ? Math.round(scored.reduce((t, r) => t + r.score, 0) / scored.length) : null;
  return {
    isSeries: true, key: 'rs:' + s.id, s, vols, score,
    title: s.name, alt: s.nameEn && s.nameEn !== s.name ? s.nameEn : '', author: first.author,
    media: first.media, genre: first.genre, tags: [...new Set(vols.flatMap(r => r.tags))], form: first.form,
    audience: first.audience, origin: first.origin,
    notes: vols.length > 1 ? vols.map(r => `${r.title} ${r.score == null ? TERM.unfinished : band(r.score)}`).join('; ') : first.notes,
    hay: [s.name, s.nameEn, TERM.series, ...vols.map(r => r.hay)].join(' ').toLowerCase(),
  };
}

// A volume reviewed on the page stays a shelf member (c:), so it joins its read series by membership.
function groupReadSeries(rows) {
  const out = [], page = {};
  rows.forEach(r => {
    const id = r.book ? D.seriesOf[r.key] : D.readSeriesOf[r.key];
    if (!id) return out.push(r);
    if (!page[id]) { page[id] = []; out.push(id); }
    if (r.book) page[id].push(r);
  });
  return out.map(x => typeof x === 'string' ? readSeriesGroup(x, page[x]) : x);
}

function readSeriesGroup(id, page) {
  const old = D.readSeries[id], at = key => D.series[id].members.findIndex(m => m.key === key);
  const reads = [...(old ? old.reads : []), ...page.sort((a, b) => at(a.key) - at(b.key))];
  return { ...readSeriesEntry({ ...(old || D.series[id]), reads }), mapId: (old ? 'rs:' : 's:') + id };
}

const editRef = r => r.book ? r.key : 'r:' + r.key;
const readId = r => r.ref || 'r:' + r.key;

function readVolumes(vols, guess) {
  return `<ol class="vols">${vols.map(r => `<li>${esc(r.title)} <span class="vr">· ${r.score == null ? TERM.unfinished : band(r.score)}${guess ? readGuess(readId(r), 'volume') : ''} · ${reviewLink(editRef(r), 'edit')}</span>
    ${r.notes ? `<details class="scoring"><summary>${TERM.notes}</summary><p class="why">${esc(r.notes)}</p></details>` : ''}${guess ? readGuess(readId(r), 'detail') : ''}</li>`).join('')}</ol>`;
}

const readScore = x => x.score == null ? '—' : band(x.score);

function readSeriesCard(e, guess = false) {
  const s = e.s, n = e.vols.length, mapId = e.mapId || 'rs:' + s.id, own = guess && n === 1 ? readId(e.vols[0]) : '';
  const hasTips = !!(s.flags & FLAG.tips), tips = () => tipsOf(D.seriesMedia[s.id]);
  const left = D.series[s.id] ? D.series[s.id].members.filter(m => !pageReview(m.book)).length : 0;
  return shell({
    key: e.key, media: e.media, fallback: e.author, title: e.title, alt: e.alt, author: e.author, mapId,
    tone: e.score == null ? 'bN' : tone(e.score), score: readScore(e) + (own && readGuess(own, 'score')),
    badges: [
      badge('series', `${TERM.series} · ${s.readWhole ? 'celá přečtená' : `${TERM.read} ${num(n)}${s.volumes ? ' z ' + num(s.volumes) : ''}`}`),
      left && badge('', `zbývá přečíst: ${num(left)}`),
    ].filter(Boolean),
    hasTips, tips, actions: n > 1 ? '' : reviewButton(editRef(e.vols[0]), 'edit'),
    body: inlineTips(hasTips, mapId, tips) + (n > 1 ? readVolumes(e.vols, guess) : e.notes ? whyBlock(esc(e.notes)) : '')
      + (own && readGuess(own, 'detail')),
  });
}

// A book reviewed on the page stays a shelf book (c:) and is shown on the Read tab as a read row.
function pageReadRow(b) {
  const rv = pageReview(b);
  return {
    title: b.cache.czTitle || b.cache.title || b.key, author: b.cache.author || '', key: b.key, ref: 'c:' + b.key,
    book: b, at: rv.at, score: rv.score ? WORD[rv.score] : null, notes: rv.notes || '',
    media: b.media, flags: b.flags, genre: b.genre, tags: b.tags, belief: b.belief, form: b.form, audience: b.audience, origin: b.origin,
    hay: [b.hay, rv.notes || ''].join(' ').toLowerCase(),
  };
}

// Unscored books already sit under a heading of their own.
function readCard(r, guess = false) {
  const dnf = r.score != null && /(^|[^A-Za-z])DNF([^A-Za-z]|$)|abandon|unfinished/i.test(r.notes);
  const mapId = readId(r), hasTips = !!(r.flags & FLAG.tips), tips = () => tipsOf(r.media);
  return shell({
    key: r.key, media: r.media, fallback: r.author, title: r.title, author: r.author, mapId,
    tone: r.score == null ? 'bN' : tone(r.score), score: readScore(r) + (guess ? readGuess(mapId, 'score') : ''),
    badges: [beliefBadge(r.belief), dnf && badge('', TERM.unfinished), r.at && badge('', 'hodnoceno ' + day(r.at))].filter(Boolean),
    hasTips, tips, actions: reviewButton(editRef(r), 'edit'),
    body: inlineTips(hasTips, mapId, tips) + (r.notes ? whyBlock(esc(r.notes)) : '') + (guess ? readGuess(mapId, 'detail') : ''),
  });
}
