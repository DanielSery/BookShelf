const SORTS = {
  candidates: [['mid','Podle odhadu'],['high','Od nejlepší možnosti'],['low','Od nejjistějších'],
               ['title','Podle názvu'],['author','Podle autora']],
  read:       [['score','Podle hodnocení'],['title','Podle názvu'],['author','Podle autora']],
};

function sortBy(rows, key) {
  const k = {
    mid: b => -b.mid, high: b => -(b.est ? b.est[1] : -1), low: b => -(b.est ? b.est[0] : -1),
    // Candidates nest title and author under .cache, read rows carry them flat.
    title: b => (b.cache ? b.cache.czTitle || b.cache.title : b.title) || '',
    author: b => (b.cache && b.cache.author) || b.author || '',
    score: r => -r.score,
  }[key];
  return rows.slice().sort((a, b) => { const x = k(a), y = k(b); return typeof x === 'string' ? byCzech(x, y) : x - y; });
}

const EMPTY = '<div class="empty">Žádné výsledky</div>';
const grid = cards => `<div class="grid">${cards.join('')}</div>`;

// Laying out all 800+ cards froze a phone for seconds on every tab switch, so the long lists
// draw a first batch and the rest as the reader scrolls near the end.
const LIST_STEP = 40;
let listRest = { rows: [], draw: null };

function longGrid(rows, draw) {
  listRest = { rows: rows.slice(LIST_STEP), draw };
  return `<div class="grid" id="longgrid">${rows.slice(0, LIST_STEP).map(draw).join('')}</div>`;
}

function growList(y = scrollY) {
  const g = F('longgrid');
  while (g && listRest.rows.length && g.getBoundingClientRect().bottom + scrollY < y + 3 * innerHeight) {
    const t = document.createElement('template');
    t.innerHTML = listRest.rows.splice(0, LIST_STEP).map(listRest.draw).join('');
    const cards = [...t.content.children];
    g.append(t.content);
    markClips(cards);
    cardsDrawn(g);
  }
}
addEventListener('scroll', () => growList(), { passive: true });
addEventListener('resize', () => growList());

/** The rows with their genres taking turns, each genre in the order it had. */
function byTurns(rows) {
  const lists = new Map();
  rows.forEach(b => { if (lists.has(b.genre)) lists.get(b.genre).push(b); else lists.set(b.genre, [b]); });
  const all = [...lists.values()], longest = all.reduce((n, l) => Math.max(n, l.length), 0);
  return Array.from({ length: longest }, (_, i) => all.filter(l => i < l.length).map(l => l[i])).flat();
}

// popular.json: {book key: number of libraries that hold it in print}. null until it is loaded, empty when it could not be.
let heldMost = null, heldMostAsked = false;
function heldMostLoad() {
  if (heldMostAsked) return;
  heldMostAsked = true;
  dataFile('popular.json').then(found => { heldMost = found; }, e => { console.error(e); heldMost = {}; })
    .then(() => { if (D && state.view === 'candidates') render(); });
}
// A series is read from its first volume, so that one stands for it.
const leadBook = b => b.isSeries ? b.vols[0] : b;
const heldBy = b => heldMost[leadBook(b).key] || 0;
const mostHeld = rows => {
  const sorted = rows.slice().sort((a, b) => heldBy(b) - heldBy(a));
  return [...byTurns(sorted.filter(heldBy)), ...byTurns(sorted.filter(b => !heldBy(b)))];
};

const ESTIMATE_SORTS = ['mid', 'high', 'low'];
const withoutTips = () => ACCOUNTS && !tasteReady(D.taste.fit);

/** Without an estimate the sorts by it have nothing to go by, and one of them stands for the number of libraries: the
    selected one, so that the choice is still there when the estimate comes. */
function sortNames(none) {
  const sel = F('sort'), kept = ESTIMATE_SORTS.includes(sel.value) ? sel.value : ESTIMATE_SORTS[0];
  [...(sel.options || [])].filter(o => ESTIMATE_SORTS.includes(o.value)).forEach(o => {
    o.disabled = none && o.value !== kept;
    o.textContent = none && o.value === kept ? 'Podle počtu knihoven' : SORTS.candidates.find(([id]) => id === o.value)[1];
  });
}

const START_TITLE = 'Nejčastěji v knihovnách', START_SHOWN = 8, START_LEAST = 4;
const START_AUDIENCE = { ya: 'Pro mládež', childrens: 'Pro děti' };

/** Whether the reader asks for anything of their own, which the starter rows would not answer. */
const listAsked = () => queryWords().length > 0 || state.terms.length > 0 || [...FACETS, 'kind'].some(id => F(id).value)
  || !ESTIMATE_SORTS.includes(F('sort').value) || F('showblocked').checked || F('getloan').checked || F('getebook').checked
  || (!!Library.mine && !F('getmine').checked);

/** The most widely held books by category: [{ id, title, rows }], id being the term of the genre or the audience. */
function starterRows() {
  const known = b => b.isSeries ? !!D.readSeries[b.s.id] || b.vols.some(pageReview) : !!pageReview(b);
  const found = new Map();
  groupSeries(D.books).filter(b => !b.blocked && heldBy(b) && !known(b) && (!Library.mine || held(leadBook(b).key)))
    .sort((a, b) => heldBy(b) - heldBy(a)).forEach(b => {
      const id = START_AUDIENCE[b.audience] ? b.audience : b.genre && 'g:' + b.genre;
      if (id) found.set(id, [...(found.get(id) || []), b].slice(0, START_SHOWN));
    });
  const audiences = Object.keys(START_AUDIENCE), place = ([id]) => audiences.indexOf(id);
  return [...found].filter(([, rows]) => rows.length >= START_LEAST).sort((a, b) => place(a) - place(b))
    .map(([id, rows]) => ({ id, title: START_AUDIENCE[id] || rvCap(termLabel(id)), rows }));
}

/** Stands above the books while the account could not load, or while it is tried again. */
const tipsFault = () => readerFault && !Reader.user ? `<div class="startfault">${rvWaits()}
  <p class="startnote">Vaše hodnocení ani skrytá témata teď neznáme. Proto tu nejsou tipy podle vás a vynecháváme knihy se všemi tématy, která jde skrýt.</p></div>` : '';

function starterHtml(rows) {
  const n = rvRated();
  return `<div class="start">${tipsFault() || `<div class="startrate"><p>${n ? `Pro tipy zatím počítáme ${num(n)} z ${TASTE_MIN_RATED} knih.` : 'Ohodnoťte pět knih, které jste četli, a tipy budou podle vás.'}</p>
      <button type="button" class="rvbtn primary" data-rv-round>Ohodnotit přečtené knihy</button></div>`}
    <h2 class="grouphead">${START_TITLE}</h2>
    <p class="startnote">Pořadí určuje, kolik knihoven knihu má v tisku.${Library.mine ? ' Vybíráme jen z toho, co má i vaše knihovna.' : ''}</p>
    ${rows.map(({ id, title, rows: books }) => `<section class="startrow" aria-label="${esc(title)}">
      <div class="starthead"><h3>${esc(title)}</h3><button type="button" class="linkish" data-start-all="${esc(id)}" aria-label="${esc(`Ukázat všechny: ${title}`)}">Ukázat všechny</button></div>
      ${grid(books.map(tipCard))}</section>`).join('')}</div>`;
}

document.addEventListener('click', e => {
  const all = e.target.closest('[data-start-all]');
  if (!all) return;
  const id = all.dataset.startAll;
  if (START_AUDIENCE[id]) F('audience').value = id; else addTerm(id);
  scrollTo(0, 0);
  render();
  saveView();
  // The pressed button is gone.
  (F('terms').querySelector('.termname') || F('sort')).focus({ preventScroll: true });
});

const setCount = text => { F('count').textContent = text; };

const tipCard = b => b.isSeries ? seriesCard(b) : candidateCard(b);

function candidates() {
  const waits = words => { setCount('…'); return `<div class="empty" role="status">${words}</div>`; };
  if (libraryWaiting()) return waits('Zjišťujeme, co má vaše knihovna…');
  const starts = withoutTips();
  sortNames(starts);
  if (starts) {
    // This browser held an account last time, so the ratings are probably on their way.
    if (!rvKnown && recall(READER_FROM) === 'account') return waits('Načítáme vaše hodnocení…');
    if (!heldMost) { heldMostLoad(); return waits('Vybíráme oblíbené knihy…'); }
    const rows = listAsked() ? [] : starterRows();
    if (rows.length) { setCount(''); return starterHtml(rows); }
  }
  const route = accessRoute();
  const all = groupSeries(D.books.filter(b => !pageReview(b))).filter(candidateFilter(() => true)), sort = F('sort').value;
  const fits = starts && ESTIMATE_SORTS.includes(sort) ? mostHeld(all) : sortBy(all, sort);
  const rows = fits.filter(route);
  setCount(plural(rows.length, ...TERM.book));
  const left = fits.filter(b => !route(b));
  return tipsFault() + (rows.length ? longGrid(accessGroups(rows), b => b.head || tipCard(b)) : EMPTY)
    + loanOffer(left) + unsureCount(left);
}

const READ_GUESS = 'bookshelf.readestimate';
let readGuessOn = recall(READ_GUESS) === '1';

const readEntryCard = r => (r.isSeries ? readSeriesCard : readCard)(r, readGuessOn);

function readGuessBar() {
  const few = readGuessOn && [...D.taste.guesses.values()].some(g => g.few);
  return `<div class="rvacts"><label class="chk"><input type="checkbox" id="readestimate" aria-describedby="readestimatehow"${
      readGuessOn ? ' checked' : ''}> Ukázat odhad</label>
    <span class="bk-meta" id="readestimatehow">Odhad, jako byste knihu ještě nehodnotili.</span></div>
    <p class="bk-meta" id="readfew" role="status"${few ? '' : ' hidden'}>K odhadu potřebujeme aspoň ${TASTE_MIN_RATED} dalších ohodnocených knih, o kterých víme dost.</p>`;
}

document.addEventListener('change', e => {
  if (e.target.id !== 'readestimate') return;
  readGuessOn = e.target.checked;
  store(READ_GUESS, readGuessOn ? '1' : '');
  // The focused switch can be turned by keyboard from further down the list, where the cards above it change height.
  const place = el => el.getBoundingClientRect();
  const first = place(e.target).bottom < 0 && [...document.querySelectorAll('#view .card')].find(c => place(c).bottom > 0);
  const top = first && place(first).top;
  render();
  const again = first && document.querySelector(`#view .card[data-key="${CSS.escape(first.dataset.key)}"]`);
  if (again) scrollBy(0, place(again).top - top);
  F('readestimate').focus({ preventScroll: true });
});

function readView() {
  if (!ACCOUNTS) return readList();
  const waits = rvWaits();
  if (!waits) return `${rvRoundHtml()}<div id="rvown">${readList()}</div>`;
  setCount('');
  return waits;
}

function readList() {
  const all = groupReadSeries(D.read.rows.concat(D.books.filter(pageReview).map(pageReadRow))), kept = all.filter(readFilter());
  // Put down for lack of interest, not disliked (reader, 2026-10-29): kept apart from the
  // scored books so they never sit among the low scores.
  const unfinished = sortBy(kept.filter(r => r.score == null), 'title');
  const rows = sortBy(kept.filter(r => r.score != null), F('sort').value);
  const sliced = state.terms.length || ['form', 'audience', 'origin'].some(id => F(id).value);
  setCount(plural(kept.length, ...TERM.book) +
    (sliced && rows.length ? ` · v průměru: ${band(rows.reduce((s, r) => s + r.score, 0) / rows.length)}` : ''));
  const head = ACCOUNTS ? rvListHead(all.length, all.length - kept.length) : '';
  if (!kept.length) return ACCOUNTS && !all.length ? head : head + EMPTY;
  return head + readGuessBar() + grid(rows.map(readEntryCard)) + (unfinished.length
    ? `<h2 class="grouphead">${TERM.noScore}<span>${num(unfinished.length)}</span></h2>${grid(unfinished.map(readEntryCard))}` : '');
}

const FACETS = ['form', 'audience', 'origin'];
// What was picked in the filters of Přečtené, whose options come from the reader's own books, until the account is known.
let facetsWait = {};

/** Fills the filters of the open tab. want: what to pick in them, else what is picked now. */
function viewFacets(want = {}) {
  const read = state.view === 'read', picked = Object.fromEntries(FACETS.map(id => [id, want[id] ?? (F(id).value || facetsWait[id])]));
  facetsWait = ACCOUNTS && read && rvWaits() ? picked : {};
  fillFacets(read ? 'read' : 'candidates', picked);
}
// In the capture phase, so that a filter the reader clears is gone from here before the view is saved.
document.addEventListener('input', e => { delete facetsWait[e.target.id]; }, true);
document.addEventListener('click', e => { if (e.target.closest('[data-fs-reset]')) facetsWait = {}; }, true);

function setView(v, want = {}) {
  state.view = v;
  history.replaceState(null, '', '#' + v);
  document.querySelectorAll('.tab').forEach(t => t.setAttribute('aria-selected', String(t.dataset.view === v)));
  document.querySelectorAll('#filters [data-for]').forEach(el => {
    el.hidden = !el.dataset.for.split(' ').includes(v);
  });
  // A view without a sort leaves the select as the last list tab set it. When it is the first one opened, the select
  // is still empty and takes the saved sort, or saving the view would lose it.
  const sel = F('sort'), sorts = SORTS[v] || (!sel.value && SORTS.candidates);
  if (sorts) {
    const keep = want.sort ?? sel.value;
    sel.innerHTML = sorts.map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join('');
    // Explicit, not the browser's option 0: sortBy() looks the key up, so '' would crash.
    sel.value = sorts.some(([k]) => k === keep) ? keep : sorts[0][0];
  }
  viewFacets(want);
  render();
  saveView();
}

// plan.js loads after this file.
const VIEWS = { candidates, plan: () => planView(), read: readView, similar: similarView };
// The similar list starts from a card, so a reload or a link cannot land on it.
const canOpen = v => !!VIEWS[v] && v !== 'similar' && (v !== 'plan' || ACCOUNTS);

const PREF_SELECTS = ['form', 'audience', 'origin', 'kind', 'sort'];
const PREF_CHECKS = ['showblocked', 'getmine', 'getloan', 'getebook'];

function captureView() {
  const was = { view: state.view === 'similar' && MAP.from ? MAP.from.view : state.view, terms: state.terms };
  PREF_SELECTS.forEach(id => { was[id] = F(id).value || facetsWait[id] || ''; });
  PREF_CHECKS.forEach(id => { was[id] = F(id).checked; });
  // Off only for want of a library, which the account can still bring.
  if (noLibrary()) { delete was.getmine; delete was.getloan; }
  return was;
}

// Views saved before 2026-12-27 hold one genre, one theme and one tag instead of `terms`.
const savedTerms = was => withoutImplied((Array.isArray(was.terms) ? was.terms
  : [was.genre && ['g:' + was.genre], was.themetag && ['t:' + was.themetag], was.maptag && ['p:' + was.maptag]].filter(Boolean))
  .map(any => [...new Set([].concat(any).flatMap(t => REPLACED_TERMS[t] || t))].filter(t => typeof t === 'string' && termKnown(t)))
  .filter(any => any.length));
// A replaced entry can repeat one that is already set. A group that another group is part of narrows nothing.
const withoutImplied = groups => groups.filter((any, i) => !groups.some((other, k) =>
  k !== i && other.every(t => any.includes(t)) && (other.length < any.length || k < i)));

function restoreView(was) {
  state.terms = savedTerms(was);
  PREF_SELECTS.forEach(id => {
    if ([...F(id).options].some(o => o.value === was[id])) F(id).value = was[id];
  });
  PREF_CHECKS.forEach(id => { if (typeof was[id] === 'boolean') F(id).checked = was[id]; });
  accessSync();
  // The line of the library counts the books, which may have loaded after it.
  if (Library.ready) libraryDraw();
  setView(canOpen(was.view) ? was.view : 'candidates', was);
}

const saveView = () => store('bookshelf.view', JSON.stringify(captureView()));
const savedView = () => { try { return JSON.parse(recall('bookshelf.view')) || {}; } catch { return {}; } };

const cardsDrawn = el => document.dispatchEvent(new CustomEvent('cards-drawn', { detail: el }));

function render() {
  state.terms = state.terms.map(any => any.filter(termKnown)).filter(any => any.length);
  if (textsWanted()) loadSearch();
  renderNotices();
  renderTerms();
  const bar = F('simbar');
  bar.innerHTML = state.view === 'similar' ? mapBar() : '';
  bar.style.setProperty('--headh', document.querySelector('header.top').offsetHeight + 'px');
  const y = scrollY;
  listRest = { rows: [], draw: null };
  LATE.clear();
  F('view').innerHTML = VIEWS[state.view]();
  markClips([F('view')]);
  growList(y);
  if (scrollY !== y) scrollTo(0, y);
  markMore();
  cardsDrawn(F('view'));
}

function markClips(roots = [document]) {
  const clips = roots.flatMap(r => [...r.querySelectorAll('.why.clip')])
    .filter(p => p.nextElementSibling && p.nextElementSibling.hasAttribute('data-more'));
  // Every height before any toggle: a toggle between two reads forces a layout per card.
  const long = clips.map(p => p.scrollHeight > p.clientHeight + 1);
  clips.forEach((p, i) => { p.nextElementSibling.hidden = !long[i]; });
}

// The folded filters still narrow the list, so their summary says how many are set.
function markMore() {
  const on = [...F('more').querySelectorAll('select, input')]
    .filter(el => !el.closest('[hidden]') && (el.type === 'checkbox' ? el.checked : el.value)).length;
  const summary = F('more').querySelector('summary');
  summary.textContent = on ? `Více · ${on}` : 'Více';
  summary.classList.toggle('set', on > 0);
}
