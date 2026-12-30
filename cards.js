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

// On a phone and on a narrow card the side column is too narrow for the map links, so the line with
// the estimate repeats them behind a ⋯ menu and CSS shows one of the two.
function scoreLine(o) {
  const more = o.mapId && mapHas(o.mapId) ? `<details class="pop cardmore"><summary class="icon" aria-label="${esc('Další možnosti: ' + o.title)}">
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg></summary>
    <div class="poppanel">${mapCardLinks(o.mapId)}</div></details>` : '';
  return `<div class="scoreline"><div class="score">${o.score}</div>${o.info || ''}${more}</div>`;
}

// Read by detail.js.
const DETAIL_AT = '#kniha-';

/** The address of the page of a map id; a series opens at its first volume. Empty for a book that is not on the shelf. */
function detailLink(mapId = '') {
  const at = mapId.indexOf(':'), kind = mapId.slice(0, at), id = mapId.slice(at + 1);
  const key = kind === 'c' ? id : kind === 's' ? D.series[id]?.members[0].key : null;
  return key && D.byBook[key] ? DETAIL_AT + encodeURIComponent(key) : '';
}

// With `under` the body stands in a box of its own, which a narrow card puts under the cover.
function shell(o) {
  const page = detailLink(o.mapId), body = `${o.body || ''}${o.actions ? `<div class="cardacts">${o.actions}</div>` : ''}`;
  return `<article class="card ${o.tone || 'bN'}${o.dim ? ' dim' : ''}${o.under ? ' bookcard' : ''}" data-key="${esc(o.key)}">
    <div class="colside">${cover(o.media, o.fallback)}${o.mapId && mapHas(o.mapId) ? mapCardLinks(o.mapId) : ''}</div>
    <div>
      <div class="bk-title">${page ? `<a href="${esc(page)}">${esc(o.title)}</a>` : esc(o.title)}${o.alt ? ` <span class="bk-alt">(${esc(o.alt)})</span>` : ''}</div>
      ${o.author ? `<div class="bk-author">${esc(o.author)}</div>` : ''}
      ${scoreLine(o)}
      ${o.badges.length ? `<div class="badges">${o.badges.join('')}</div>` : ''}
      ${o.under ? '' : body}
    </div>
    ${o.under ? `<div class="cardbody">${body}</div>` : ''}
  </article>`;
}

const GEM_LEVELS = ['easy', 'moderate'];

// Filled by plan.js.
const planSlot = key => `<span data-planslot="${esc(key)}"></span>`;

const missingBefore = b => b.before.map(ref => ref.replace(/^\((.*)\)$/, '$1').replace(/, not on the shelf$/, ''));

/** A blocking marker in words: with accounts it is a topic the reader hides, worded neutrally. */
const topicName = (model, id) => (ACCOUNTS && model.byId[id].topic) || model.byId[id].label;
const blockedBadge = (...what) => badge('blocked', [ACCOUNTS && D.taste.model.hidden ? 'skryto podle vás' : TERM.blocked, ...what].join(' · '));

function applyTaste(b, model, te) {
  b.taste = te;
  b.blocked = te && te.veto ? topicName(model, te.veto) : null;
  b.est = te && !te.veto ? [te.points, te.points] : null;
  b.mid = b.est ? te.points : -1;
}

// Must match readlog.rows() in tools/readlog.py: a scored or not-finished entry, never a withdrawn one.
const pageReview = b => { const rv = D.taste && D.taste.model.reviews['c:' + b.key]; return rv && 'score' in rv && !rv.withdrawn ? rv : null; };

// Undefined, which blocks every topic, while the account could not load: the reader's choice is unknown then.
// Compared by rvReader(), so it must be the array of Reader itself.
const tasteHidden = () => readerFault && !Reader.user ? undefined : Reader.hidden;

function tasteRefresh() {
  const { model } = D.taste;
  if (ACCOUNTS) model.hidden = tasteHidden();
  D.taste.rated = null;
  const scored = D.taste.scored = D.read.rows.map(r => ({ id: 'r:' + r.key, score: r.score }))
    .concat(D.books.filter(pageReview).map(b => ({ id: 'c:' + b.key, score: WORD[pageReview(b).score] ?? null })));
  const fit = D.taste.fit = tasteFit(model, scored);
  D.taste.guesses = new Map();
  D.books.forEach(b => applyTaste(b, model, tasteEstimate(model, fit, 'c:' + b.key)));
  MAP.built = MAP.wix = null;
}

/** Why a scored book does not count for the tips, for its card. Empty when it counts. */
function countNote(id, ref) {
  const out = ACCOUNTS && tasteLeftOut(D.taste.model, id);
  if (!out) return '';
  return `<p class="countnote">${out.veto ? `Do tipů se nepočítá, protože skrýváte téma <b>${esc(topicName(D.taste.model, out.veto))}</b>.`
    : `Do tipů se zatím nepočítá, víme o ní málo. Pomůže, když v Upřesnit přidáte, co v ní je.
      <button type="button" class="rvopen" data-review="${esc(ref)}" data-review-more>Upřesnit</button>`}</p>`;
}

let guessing = false;

/** One part of what a read book would be estimated at without its own review: 'score' or 'volume' for the words
    beside the rating on a card or in a list of volumes, 'detail' for the reasons. A stand-in until it is worked out. */
function readGuess(id, part) {
  const g = D.taste.guesses.get(id);
  if (!g && !guessing) { guessing = true; setTimeout(readGuessNext); }
  const wait = html => `<span data-guess="${esc(id)}" data-part="${part}">${html}</span>`;
  const { model } = D.taste, out = ACCOUNTS && tasteLeftOut(model, id);
  // countNote() on the same card gives this reason already.
  const told = !!out && (out.unmarked || out.veto in (model.taste[id] || {}));
  if (part === 'detail') {
    // Holds the place of the reasons, so that the list does not move as they come.
    if (!g) return wait(told ? '' : '<details class="scoring" style="visibility: hidden"><summary>Proč</summary></details>');
    if (g.veto) return told ? '' : tasteBlock({ taste: g, blocked: topicName(model, g.veto) });
    return g.points == null ? '' : `<details class="scoring"><summary>Proč</summary>${tasteBlock({ taste: g })}</details>`;
  }
  const words = !g ? 'Odhad se počítá' : g.unknown ? (told ? '' : 'O knize víme příliš málo') : g.points == null ? '' : `Odhad: ${rng(g.points, g.points)}`;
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

const TASTE_SAID = { endorse: 'Tu jste označili za skvělou.', recommend: 'Tu jste označili za dobrou.', discourage: 'Ta pro vás byla slabá.', oppose: 'Ta vám nesedla.' };

function tasteWords(b) {
  const { model, scored } = D.taste, t = b.taste;
  if (t.veto) return `<p class="why">Do tipů ji nedáváme, protože ${model.hidden ? 'skrýváte téma' : 'má téma, které možná skrýváte:'} <b>${esc(b.blocked)}</b>.</p>`;
  const rated = D.taste.rated ||= scored.filter(r => r.score != null && !tasteLeftOut(model, r.id)).map(r => ({ ...r, m: tasteSeen(model, r.id) }));
  const told = Object.fromEntries(Object.entries(D.profileTags).filter(([, tag]) => !tag.spoiler).map(([id, tag]) => [id, tag.label]));
  const items = tasteReasons(model, t, rated, told).map(({ label, good, book, said }) => {
    const what = esc(rvCap(label)), name = book && `<b>${esc(rvBook(book.id).title)}</b>`;
    const words = !book ? (good ? `${what}.` : `Spíš proti: ${esc(label)}.`)
      : said ? `${what}. ${good ? 'To jste ocenili' : 'To vám vadilo'} u knihy ${name}.`
        : `${what}, stejně jako u knihy ${name}. ${TASTE_SAID[bandId(book.score)]}`;
    return `<li${good ? '' : ' class="against"'}>${words}</li>`;
  });
  return `<div class="markers">${items.length ? `<ul class="tastewhy">${items.join('')}</ul>` : 'Odhad vychází hlavně z toho, jak hodnotíte knihy celkově.'}</div>`;
}

function tasteBlock(b) {
  if (ACCOUNTS) return tasteWords(b);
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
  return shell({
    key: b.key, media: b.media, fallback: b.cache.author || '', dim: !!b.blocked, mapId,
    tone: b.est ? tone(b.mid) : 'bN', score: b.est ? rng(b.est[0], b.est[1]) : '—',
    title: czt || en, alt: czt && en && czt !== en ? en : '',
    author: [b.cache.author, seriesName(b.cache.series)].filter(Boolean).join(' · '),
    badges: [
      beliefBadge(b.belief),
      D.taste && !b.taste && !b.blocked && (tasteReady(D.taste.fit)
        ? badge('', 'málo údajů', 'O této knize toho víme příliš málo, abychom odhadli hodnocení')
        : badge('', 'zatím bez odhadu', `Odhad ukážeme, až ohodnotíte aspoň ${TASTE_MIN_RATED} přečtených knih, o kterých víme dost`)),
      b.blocked && blockedBadge(b.blocked),
      ...gaps.map(g => badge('risk high', 'nejdřív ' + g, NEEDS_EARLIER)),
    ].filter(Boolean),
    under: true, info: infoToggle(b), actions: borrowMain(b) + planSlot(b.key) + reviewButton(b.key),
    body: infoPanel(b) + late(mapId, () => pitchOf(b.media)) + whereWords(b),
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

// A longer series shows only this many volumes around the next one, and buttons for the rest.
const VOLUMES_WHOLE = 12, VOLUMES_SHOWN = 5;
// The lists of volumes of one series are told apart by `at`: '' on its card, the key of the book on a book page, and this on Přečtené, where only the unread ones stand.
const VOLUMES_LEFT = '+';

/** The volumes of a series in order: [{ id, n, to, units, title, alt, author, book, cs, holds, rated }]. `book` is the shelf book that has the
    volume, null when the page does not have it; `rated` is { word, ref } once this reader rated it, on its own or in an omnibus. An omnibus
    of the shelf is one row from `n` to `to` that stands for all its `units`. A book numbered past the total, a companion of the series, has no units:
    it is in the list and never counted. */
function seriesVolumes(sid) {
  const s = D.series[sid] || (D.readSeries || {})[sid] || D.seriesDoc[sid], others = (D.seriesMedia[sid] || {}).others || [];
  const reads = ((D.readSeries || {})[sid] || {}).reads || [], readRow = new Map(reads.map(r => [r.key, r]));
  const members = s.members.filter(m => Object.hasOwn(D.byBook, m.key)), onShelf = new Set(members.map(m => m.key));
  const shelfBook = key => key && Object.hasOwn(D.byBook, key) ? D.byBook[key] : null;
  const byRow = r => r ? { word: r.score == null ? '' : band(r.score), ref: 'r:' + r.key } : null;
  const byBook = b => { const rv = b && pageReview(b); return rv ? { word: rv.score ? SCORE_CS[rv.score] : '', ref: b.key } : null; };
  const own = [s.name, s.nameEn].filter(Boolean).map(t => t.toLowerCase()), counts = v => !(s.volumes && v.n > s.volumes);

  const shelf = members.map(m => {
    const b = D.byBook[m.key], { czTitle, title, author } = b.cache, inside = others.filter(v => v.in === m.key), holds = inside.filter(v => !readRow.has(v.id));
    const numbers = [m.n, ...holds.map(v => v.n)].filter(n => n != null).map(Number);
    return { id: 'c:' + m.key, n: numbers.length ? Math.min(...numbers) : null, to: numbers.length ? Math.max(...numbers) : null,
      units: inside.length ? holds.filter(counts).length : +counts(m), title: czTitle || title || m.key, alt: czTitle && title && czTitle !== title ? title : '', author: author || '',
      book: b, holds: holds.map(v => v.title), rated: byBook(b) };
  });
  const more = others.filter(v => readRow.has(v.id) || !onShelf.has(v.in)).map(v => {
    const book = shelfBook(v.in);
    return { id: 'r:' + v.id, n: v.n ?? null, to: v.n ?? null, units: +counts(v), title: v.title, alt: v.orig || '', author: v.author || '', book, cs: v.cs, holds: [],
      rated: byRow(readRow.get(v.id)) || byBook(book) || byRow(readRow.get(v.in)) };
  });
  // Read books that the list of the volumes does not name, such as "Nadace #3".
  const listed = new Set(others.flatMap(v => [v.id, v.in]));
  const rest = reads.filter(r => !r.book && !listed.has(r.key)).map(r => {
    const m = /^(.*?)\s*#(\d+)(?:\s*[-–]\s*(\d+))?/.exec(r.title), numbered = m && own.includes(m[1].toLowerCase()), n = numbered ? +m[2] : null, to = numbered ? +(m[3] || m[2]) : null;
    return { id: 'r:' + r.key, n, to, units: !counts({ n }) ? 0 : numbered ? to - n + 1 : 1, title: r.title, alt: '', author: r.author, book: null, holds: [], rated: byRow(r) };
  });
  const at = v => v.n ?? Infinity;
  return [...shelf, ...more, ...rest].sort((a, b) => at(a) === at(b) ? 0 : at(a) - at(b));
}

const volumeUnits = (vols, fits) => vols.filter(fits).reduce((sum, v) => sum + v.units, 0);
const volumeNumber = v => v.n == null ? '' : v.to > v.n ? `${num(v.n)}–${num(v.to)}` : num(v.n);
const volumeNext = vols => vols.findIndex(v => v.units && !v.rated && (v.book || v.cs !== false));
const volumeUnknown = a => (a.unsure || a.pending) && !a.mine && !a.loan && !a.ebook;

/** How much of a series is read: { read, of, open }, with `of` null when nobody knows how many volumes there are. */
function volumesRead(sid, vols = seriesVolumes(sid)) {
  const s = D.series[sid] || (D.readSeries || {})[sid] || D.seriesDoc[sid], media = D.seriesMedia[sid] || {}, count = volumeUnits(vols, () => true);
  const open = !!media.open || !media.others && !(s.volumes && s.volumes <= count);
  return { read: volumeUnits(vols, v => v.rated), of: open && !s.volumes ? null : Math.max(count, s.volumes || 0), open };
}

function volumesLibrary(vols, of) {
  if (!tellsUnknown()) return '';
  const access = new Map(vols.filter(v => v.book).map(v => [v, accessOf(v.book)])), n = way => volumeUnits(vols, v => access.has(v) && access.get(v)[way]);
  const held = n('mine'), all = volumeUnits(vols, () => true), unknown = volumeUnits(vols, v => v.book ? volumeUnknown(access.get(v)) : v.cs !== false);
  const line = held ? `<span class="in"><span aria-hidden="true">✓</span> ${held >= Math.max(of || 0, all) ? 'Celá ve vaší knihovně' : `Ve vaší knihovně ${num(held)} z ${num(Math.max(of || 0, all))}`}</span>`
    : n('loan') ? '<span class="loan">Jen v jiné knihovně <small>· meziknihovní výpůjčka se platí</small></span>'
    : n('ebook') ? `<span${lendsEbooks() ? ' class="in"' : ''}>E-kniha <small>· ${lendsEbooks() ? 'půjčí ji vaše knihovna' : EBOOK_IF}</small></span>` : '';
  if (!line) return '<span>Nevíme, které knihovny ji mají</span>';
  return line + (unknown ? `<span>u ${plural(unknown, ...TERM.ofVolumes)} nevíme</span>` : '');
}

function volumesHead(sid, vols, next) {
  const { read, of, open } = volumesRead(sid, vols);
  const bar = vols.flatMap((v, i) => Array(v.units).fill(v.rated ? ' class="r"' : i === next ? ' class="n"' : ''));
  return `<div class="slsum">${volumesLibrary(vols, of)}<span>${of != null && read >= of ? '<b>přečteno všechno</b>' : `přečteno <b>${num(read)}</b>${of == null ? '' : ` z ${num(of)}`}`}</span>
      ${open ? '<span>Seznam nemusí být úplný.</span>' : ''}</div>
    <div class="slbar" aria-hidden="true">${bar.map(c => `<i${c}></i>`).join('')}</div>`;
}

/** [style, words] of the state of a volume in its row; both empty when there is nothing to say. */
function volumeState(v, { next, vols, left }) {
  if (v.rated) return v.rated.word ? ['read', `<span aria-hidden="true">✓</span> ${TERM.read}`] : ['', TERM.unfinished];
  const a = v.book && accessOf(v.book), loans = b => b.book && accessOf(b.book).loan;
  const [cls, word] = v.book && v.book.blocked ? ['', TERM.blocked]
    : !v.book ? ['', v.cs === false ? TERM.notCzech : TERM.notOffered]
    // The line above the list says it once when it holds for all volumes; the list of those left to read has no such line.
    : a.loan ? !left && vols.every(loans) ? ['', ''] : ['loan', TERM.byLoan]
    : a.mine || !tellsUnknown() ? ['', '']
    : a.ebook ? left || vols.some(b => b.book && accessOf(b.book).mine || loans(b)) ? ['', TERM.asEbook] : ['', '']
    : ['', TERM.unknownPlace];
  return !next ? [cls, word] : word ? [cls || 'next', `${TERM.nextShort} · ${word}`] : ['next', TERM.nextUp];
}

function volumeOpened(v, at) {
  const page = v.book && v.book.key !== at ? detailLink('c:' + v.book.key) : '', ref = v.book ? v.book.key : v.id;
  const about = [esc(v.alt), page && `<a href="${esc(page)}">O knize</a>`].filter(Boolean).join(' · ');
  const search = 'https://www.knihovny.cz/Search/Results?type=AllFields&lookfor=' + encodeURIComponent(`${v.title} ${v.author}`.trim());
  const main = v.book ? borrowMain(v.book, { loan: 'Půjčit meziknihovně' })
    : `<a class="mainbtn outlined" href="${esc(search)}" target="_blank" rel="noreferrer">Hledat na Knihovny.cz ↗</a>`;
  return `<div class="slmore">${about ? `<p class="slabout">${about}</p>` : ''}${v.holds.length ? `<p class="slabout">Obsahuje: ${esc(v.holds.join(', '))}</p>` : ''}
    ${v.book && tellsUnknown() && volumeUnknown(accessOf(v.book)) ? '<p class="slwhy">Nevíme, které knihovny ji mají.</p>' : ''}
    <div class="slacts">${main}${v.rated && v.rated.word ? `<b class="slscore">${esc(v.rated.word)}</b>` : ''}${v.rated ? reviewButton(v.rated.ref, 'edit') : reviewButton(ref)}</div></div>`;
}

function volumeRow(v, { next, open, at, vols, waiting }) {
  const here = !!v.book && v.book.key === at, [cls, words] = waiting && !v.rated ? ['', ''] : volumeState(v, { next, vols, left: at === VOLUMES_LEFT });
  return `<li class="${[open && 'open', next && 'nx', !v.book && !v.rated && 'gone', here && 'cur'].filter(Boolean).join(' ')}">
    <button type="button" class="slline" data-vol="${esc(v.id)}" aria-expanded="${open}"${here ? ' aria-current="page"' : ''}><span class="no">${volumeNumber(v)}</span>
      <span class="slname">${esc(v.title)}${here ? ' <small>(tato kniha)</small>' : ''}</span><span class="slstate ${cls}">${words}</span><span class="slgo" aria-hidden="true">›</span></button>
    ${open ? volumeOpened(v, at) : ''}</li>`;
}

const volumesOf = (sid, at) => { const vols = seriesVolumes(sid); return at === VOLUMES_LEFT ? vols.filter(v => v.units && !v.rated) : vols; };

/** Without the details file only the shelf volumes are known, so nothing is said of the series as a whole. */
function volumeList(sid, at) {
  const waiting = !DETAILS.ready.has(detailsFile('s:' + sid)), vols = volumesOf(sid, at), left = at === VOLUMES_LEFT, key = `${sid}|${at}`;
  if (!vols.length) return '';
  const next = waiting ? -1 : volumeNext(vols), kept = VOLUME_LISTS.get(key) || {};
  const open = kept.open !== undefined ? kept.open : left || next < 0 ? null : vols[next].id;
  const from = Math.max(0, Math.min(Math.max(0, next) - 2, vols.length - VOLUMES_SHOWN)), whole = vols.length <= (left ? VOLUMES_SHOWN : VOLUMES_WHOLE);
  const shown = vols.map((v, i) => whole || (i >= from && i < from + VOLUMES_SHOWN) || v.id === open || (kept.shown || new Set()).has(v.id) || (!!v.book && v.book.key === at));
  let rows = '';
  for (let i = 0; i < vols.length; i++) {
    let end = i;
    while (end < vols.length && !shown[end]) end++;
    // A button for one volume would take as much room as the volume.
    if (end - i < 2) rows += volumeRow(vols[i], { next: i === next, open: vols[i].id === open, at, vols, waiting });
    else {
      const first = vols[i], last = vols[end - 1];
      rows += `<li><button type="button" class="slrest" data-vol-rest="${i}|${end}">${first.n != null && last.n != null
        ? `Díly ${num(first.n)} až ${num(last.to)}` : plural(end - i, ...TERM.otherParts)}</button></li>`;
      i = end - 1;
    }
  }
  const head = left ? `<h4 class="slhead">Zbývá přečíst: ${num(volumeUnits(vols, () => true))}</h4>` : waiting ? '' : volumesHead(sid, vols, next);
  return `<div class="sl" data-vols="${esc(key)}">${head}<ol>${rows}</ol></div>`;
}

const seriesList = (sid, at = '') => late('s:' + sid, () => volumeList(sid, at), volumeList(sid, at));

// The volume whose rating the reader opened, { key, id }, where the focus returns to.
let volumeAt = null;

/** What rvOpen() must know of the volume of a pressed button, which the page may not have. */
function volumeWant(button) {
  const list = button.closest('[data-vols]');
  volumeAt = null;
  if (!list) return {};
  const id = button.closest('li').querySelector('[data-vol]').dataset.vol, v = seriesVolumes(list.dataset.vols.split('|')[0]).find(x => x.id === id);
  volumeAt = { key: list.dataset.vols, id };
  return v ? { title: v.title, author: v.author } : {};
}

function volumeRefocus() {
  if (!volumeAt) return;
  const { key, id } = volumeAt, line = name => document.querySelector(`[data-vols="${CSS.escape(key)}"] ${name}`);
  volumeAt = null;
  if (document.activeElement && document.activeElement !== document.body) return;
  (line(`[data-vol="${CSS.escape(id)}"]`) || line('.nx [data-vol]') || line('[data-vol]'))?.focus({ preventScroll: true });
}

function volumesRedraw(list, id) {
  const key = list.dataset.vols, [sid, at] = key.split('|'), box = list.parentElement, sheet = list.closest('.authorsheet');
  const line = () => box.querySelector(`[data-vols="${CSS.escape(key)}"] [data-vol="${CSS.escape(id)}"]`), was = line()?.getBoundingClientRect().top;
  list.outerHTML = volumeList(sid, at);
  line().focus({ preventScroll: true });
  // The row that closes can stand above the pressed one, which is to stay under the finger.
  if (was !== undefined && !sheet) scrollBy(0, line().getBoundingClientRect().top - was);
  cardsDrawn(sheet || F('view'));
}

document.addEventListener('click', e => {
  const line = e.target.closest('[data-vol]'), rest = e.target.closest('[data-vol-rest]');
  if (!line && !rest) return;
  const list = (line || rest).closest('[data-vols]'), key = list.dataset.vols, kept = VOLUME_LISTS.get(key) || {};
  if (line) {
    const id = line.dataset.vol;
    // Also in `shown`: closed again, a row of a long series would fold away under the finger.
    VOLUME_LISTS.set(key, { open: line.getAttribute('aria-expanded') === 'true' ? null : id, shown: new Set([...(kept.shown || []), id]) });
    return volumesRedraw(list, id);
  }
  const [from, to] = rest.dataset.volRest.split('|'), ids = volumesOf(...key.split('|')).slice(from, to).map(v => v.id);
  VOLUME_LISTS.set(key, { ...kept, shown: new Set([...(kept.shown || []), ...ids]) });
  volumesRedraw(list, ids[0]);
});

/** Names the volume that "Chci číst" of a series plans, when it is not the one marked as next. */
function volumePlanned(sid) {
  const vols = seriesVolumes(sid), next = vols[volumeNext(vols)], id = planSlotId('series:' + sid), v = vols.find(x => x.id === id);
  if (!v || v === next) return '';
  return `${Reader.plan[id] ? '' : 'zařadí '}${v.n != null && v.n === v.to ? `${num(v.n)}. díl` : esc(v.title)}`;
}

/** Draws those names again after a change of the plan, which redraws only the buttons. */
function volumesPlanned() {
  document.querySelectorAll('[data-planned]').forEach(el => { el.innerHTML = volumePlanned(el.dataset.planned); });
}

function seriesCard(e) {
  const s = e.s, gapped = e.vols.some(b => missingBefore(b).length), mapId = 's:' + s.id;
  const note = () => { const m = D.seriesMedia[s.id]; return m && m.note ? `<div class="leaned">${esc(m.note)}</div>` : ''; };
  return shell({
    key: e.key, media: e.media, fallback: e.cache.author, dim: !!e.blocked, mapId,
    tone: (e.est ? tone(e.mid) : 'bN') + ' seriescard', score: e.est ? rng(e.est[0], e.est[1]) : '—',
    title: s.name, alt: s.nameEn && s.nameEn !== s.name ? s.nameEn : '', author: [e.cache.author, TERM.series.toLowerCase()].filter(Boolean).join(' · '),
    badges: [
      e.blocked && blockedBadge(e.blocked, e.blockedVol.cache.czTitle || e.blockedVol.cache.title),
      gapped && badge('risk high', 'nejdřív předchozí svazky', NEEDS_EARLIER),
    ].filter(Boolean),
    under: true, actions: planSlot(e.key) + late(mapId, () => `<span class="slplan" data-planned="${esc(s.id)}">${volumePlanned(s.id)}</span>`),
    body: late(mapId, () => pitchOf(e.media)) + seriesList(s.id) + late(mapId, note),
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
  // Without read books of its own in the data the read series has no links, but that of the shelf may.
  return { ...readSeriesEntry({ ...(old || D.series[id]), reads }), mapId: (old && (old.readFlags || !D.series[id]) ? 'rs:' : 's:') + id };
}

const editRef = r => r.book ? r.key : 'r:' + r.key;
const readId = r => r.ref || 'r:' + r.key;
const readCounts = r => r.score == null ? '' : countNote(readId(r), editRef(r));

// The rows in the order of the series, each with its number once the volumes are known.
function readInOrder(sid, rows) {
  const vols = seriesVolumes(sid), place = new Map(rows.map(r => [r, vols.findIndex(v => v.rated && v.rated.ref === editRef(r))]));
  const numbered = vols.some(v => v.n != null), sorted = rows.slice().sort((a, b) => place.get(a) - place.get(b));
  const mark = r => { const v = vols[place.get(r)]; return !numbered || !v ? '' : Number.isInteger(v.n) ? ` value="${v.n}"` : ' class="unnumbered"'; };
  return [sorted, mark];
}

function readVolumes(vols, guess, mark = () => '') {
  return `<ol class="vols">${vols.map(r => `<li${mark(r)}>${esc(r.title)} <span class="vr">· ${r.score == null ? TERM.unfinished : band(r.score)}${guess ? readGuess(readId(r), 'volume') : ''} · ${reviewLink(editRef(r), 'edit')}</span>
    ${r.notes ? `<details class="scoring"><summary>${TERM.notes}</summary><p class="why">${esc(r.notes)}</p></details>` : ''}${readCounts(r)}${guess ? readGuess(readId(r), 'detail') : ''}</li>`).join('')}</ol>`;
}

const readScore = x => x.score == null ? '—' : band(x.score);

function readSeriesCard(e, guess = false) {
  const s = e.s, n = e.vols.length, mapId = e.mapId || 'rs:' + s.id, own = guess && n === 1 ? readId(e.vols[0]) : '';
  const plain = `${TERM.series} · ${s.readWhole && !ACCOUNTS ? 'celá přečtená' : `${TERM.read} ${num(n)}${s.volumes ? ' z ' + num(s.volumes) : ''}`}`;
  const counted = () => {
    if (!(D.seriesMedia[s.id] || {}).others) return badge('series', plain);
    const { read, of } = volumesRead(s.id);
    return badge('series', `${TERM.series} · ${of != null && read >= of ? 'celá přečtená' : `${TERM.read} ${num(read)}${of == null ? '' : ' z ' + num(of)}`}`);
  };
  return shell({
    key: e.key, media: e.media, fallback: e.author, title: e.title, alt: e.alt, author: e.author, mapId,
    tone: (e.score == null ? 'bN' : tone(e.score)) + ' seriescard', score: readScore(e) + (own && readGuess(own, 'score')),
    under: true, badges: [late(mapId, counted, badge('series', plain))],
    body: (n > 1 ? late(mapId, () => { const [rows, mark] = readInOrder(s.id, e.vols); return readVolumes(rows, guess, mark); }, readVolumes(e.vols, guess)) : e.notes ? whyBlock(esc(e.notes)) : '')
      + (n > 1 ? '' : readCounts(e.vols[0])) + (own && readGuess(own, 'detail')) + (n > 1 ? '' : `<div class="cardacts">${reviewButton(editRef(e.vols[0]), 'edit')}</div>`) + seriesList(s.id, VOLUMES_LEFT),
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
  const mapId = readId(r);
  return shell({
    key: r.key, media: r.media, fallback: r.author, title: r.title, author: r.author, mapId,
    tone: r.score == null ? 'bN' : tone(r.score), score: readScore(r) + (guess ? readGuess(mapId, 'score') : ''),
    badges: [beliefBadge(r.belief), dnf && badge('', TERM.unfinished), r.at && badge('', 'hodnoceno ' + day(r.at))].filter(Boolean),
    actions: reviewButton(editRef(r), 'edit'),
    body: (r.notes ? whyBlock(esc(r.notes)) : '') + readCounts(r) + (guess ? readGuess(mapId, 'detail') : ''),
  });
}
