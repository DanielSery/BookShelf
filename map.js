// Similar books and authors, and the author map. Loaded before the main script and run against
// its globals (D, F, esc, plural, tone, band, rng, grid, EMPTY, state, candidateCard, seriesCard,
// readCard, readSeriesCard, markClips, growList, render, setView, setCount, store, recall, candidateFilter,
// readFilter, pageReview, pageReadRow, WORD), all of which exist by the time anything here is
// called. Names are map-prefixed because every top-level declaration shares one scope with index.html.

// seeds: what the similar list is close to, in the current mode; bookSeeds keeps the books
// so that switching Authors -> Books returns to them. from: the tab, scroll and link to go back to.
// opener: the link that opened the author map, which gets the focus back.
const MAP = {
  opts: null, seeds: [], bookSeeds: [], from: null, built: null, memo: null, gen: 0,
  wix: null, world: null, hl: null, opener: '',
};

const MAP_SHOWN = 40;

function mapOpts() {
  if (!MAP.opts) {
    let saved = {};
    try { saved = JSON.parse(recall('bookshelf.similar')) || {}; } catch {}
    MAP.opts = { minSim: 0.4, unread: true, sameAuthor: false, mode: 'books', ...saved };
  }
  return MAP.opts;
}
const mapSaveOpts = () => store('bookshelf.similar', JSON.stringify(MAP.opts));

function mapBuild() {
  if (MAP.built && MAP.built.D === D) return MAP.built;
  const sim = D.sim, NT = sim.tags.length, NF = NT + sim.facets.length;
  const byKey = Object.fromEntries(D.books.map(b => [b.key, b]));
  const readByKey = Object.fromEntries(D.read.rows.map(r => [r.key, r]));
  const dense = v => { const d = new Float32Array(NF); v.forEach(([f, x]) => { d[f] = x; }); return d; };
  const bySimIdx = [], books = [];
  sim.books.forEach((s, i) => {
    const kind = s.id[0], key = s.id.slice(2);
    const row = kind === 'c' ? byKey[key] : readByKey[key];
    if (!row) return;
    // A shelf book reviewed on the page keeps its c: id but is read from then on.
    const readRow = kind === 'c' && pageReview(row) ? pageReadRow(row) : null;
    const p = {
      id: s.id, kind, key, row, readRow, read: kind === 'r' || !!readRow,
      sv: s.v, d: dense(s.v), i: books.length, ref: 'b' + books.length,
      title: kind === 'c' ? row.cache.czTitle || row.cache.title : row.title,
      alt: kind === 'c' && row.cache.czTitle && row.cache.title !== row.cache.czTitle ? row.cache.title : '',
      author: kind === 'c' ? row.cache.author || '' : row.author,
      score: readRow ? readRow.score : kind === 'c' ? (row.est ? row.mid : null) : row.score,
    };
    bySimIdx[i] = p;
    books.push(p);
  });
  // A series is one entry (reader, 2026-10-25: he reads a series whole) with its volumes'
  // summed profile, so it is matched as the one thing he would pick up. Read volumes of a
  // series group apart from its unread ones, scored by what he gave them.
  const vols = new Map();
  books.forEach(p => {
    const sid = p.kind === 'c' ? D.seriesOf[p.key] : D.readSeriesOf[p.key];
    if (sid) vols.set(p.kind + ':' + sid, [...(vols.get(p.kind + ':' + sid) || []), p]);
  });
  const shown = new Map(), aliases = new Map();
  vols.forEach((ps, g) => {
    const kind = g[0], sid = g.slice(2), read = kind === 'r';
    const d = new Float32Array(NF);
    ps.forEach(m => m.d.forEach((x, f) => { d[f] += x; }));
    const norm = Math.hypot(...d) || 1;
    // A shelf series whose every volume was reviewed on the page is read, though it keeps its s: id.
    const row = read ? readSeriesEntry(D.readSeries[sid]) : seriesEntry(D.series[sid]);
    const p = {
      id: (read ? 'rs:' : 's:') + sid, kind, read: ps.every(m => m.read), isSeries: true, key: row.key, row, vols: ps,
      d: d.map(x => x / norm), title: row.s.name, alt: row.s.nameEn && row.s.nameEn !== row.s.name ? row.s.nameEn : '',
      author: read ? row.author : row.cache.author, score: read ? row.score : row.est ? row.mid : null,
    };
    p.sv = [...p.d].map((x, f) => [f, x]).filter(([, x]) => x > 0);
    ps.forEach(m => { shown.set(m, p); aliases.set(m.id, p); });
    aliases.set(p.id, p);
  });
  const visible = books.filter(p => !shown.has(p)).concat([...new Set(shown.values())]);
  books.length = 0;
  visible.forEach((p, i) => { p.i = i; p.ref = 'b' + i; books.push(p); aliases.set(p.id, p); });
  const authors = [];
  sim.authors.forEach(a => {
    const members = [...new Set(a.books.map(i => bySimIdx[i]).filter(Boolean).map(m => shown.get(m) || m))];
    if (!members.length) return;
    const d = new Float32Array(NF);
    members.forEach(m => m.d.forEach((x, f) => { d[f] += x; }));
    const norm = Math.hypot(...d) || 1;
    const au = { name: a.name, members, i: authors.length, ref: 'a' + authors.length, d: d.map(x => x / norm) };
    au.sv = [...au.d].map((x, f) => [f, x]).filter(([, x]) => x > 0);
    members.forEach(m => { m.authorRef = au; });
    authors.push(au);
  });
  const tagIndex = Object.fromEntries(sim.tags.map(([id], i) => [id, i]));
  MAP.built = { D, NT, books, authors, tagIndex, byId: aliases,
                tagIds: sim.tags.map(t => t[0]), tagLabel: sim.tags.map(t => t[2]), tagGroup: sim.tags.map(t => t[3]),
                tagSpoils: sim.tags.map(([id]) => !!(D.profileTags[id] || {}).spoiler) };
  const again = list => list.map(s => s.members ? authors.find(a => a.name === s.name) : books.find(b => b.id === s.id)).filter(Boolean);
  MAP.seeds = again(MAP.seeds);
  MAP.bookSeeds = again(MAP.bookSeeds);
  MAP.memo = null;
  return MAP.built;
}

// What a card's links need, from the flags of list.json, so that no card waits for similar.json.
function mapFlags(mapId) {
  const at = mapId.indexOf(':'), kind = mapId.slice(0, at), id = mapId.slice(at + 1);
  if (kind === 's') return (D.series[id] || {}).flags || 0;
  if (kind === 'rs') return (D.readSeries[id] || {}).readFlags || 0;
  return ((kind === 'c' ? D.byBook[id] : D.readCtx.RF[id]) || {}).flags || 0;
}
const mapHas = mapId => !!(mapFlags(mapId) & FLAG.similar);

let mapLoading = null;

// The profile vectors and the worlds, which the similar lists and the author map need and nothing else does.
function mapReady() {
  mapLoading ||= Promise.all([dataFile('similar.json'), dataFile('worlds.json')]).then(([sim, worlds]) => {
    Object.assign(D, { sim, worlds });
    MAP.built = MAP.wix = null;
  });
  mapLoading.catch(() => { mapLoading = null; });
  return mapLoading;
}

// Runs show() once load() is done, unless the reader has pressed another link or left the view meanwhile.
let mapWaiting = 0;
// The label is kept from the first press: on a second one the button already says that it is loading.
const mapLabels = new WeakMap();
async function mapAfter(button, load, show) {
  const turn = ++mapWaiting, view = state.view;
  if (!mapLabels.has(button)) mapLabels.set(button, button.textContent);
  const slow = setTimeout(() => { button.textContent = 'Načítá se…'; }, 150);
  let failed = false;
  try { await load(); } catch { failed = true; }
  clearTimeout(slow);
  button.textContent = mapLabels.get(button);
  if (turn !== mapWaiting || view !== state.view) return;
  if (failed) rvToast('Podobné knihy a mapu autora se nepodařilo načíst. Zkuste to znovu.');
  else show();
}
const mapByRef = (B, ref) => ref[0] === 'a' ? B.authors[+ref.slice(1)] : B.books[+ref.slice(1)];

function mapMatches(B) {
  const cf = candidateFilter(), rf = readFilter();
  B.books.forEach(p => { p.on = p.readRow ? rf(p.readRow) : p.kind === 'c' ? cf(p.row) : rf(p.row); });
  B.authors.forEach(a => { a.on = a.members.some(m => m.on); });
  MAP.gen++;
}

function simDot(a, b) {
  let s = 0;
  for (const [f, x] of a.sv) s += x * b.d[f];
  return s;
}

// "Close to all of them" is the weakest link: a book scores its lowest similarity to
// any seed, so a match for one seed alone cannot float to the top of a multi-seed list.
function mapResults(B) {
  const o = MAP.opts, seeds = MAP.seeds;
  const key = [MAP.gen, o.mode, o.unread, o.sameAuthor, ...seeds.map(s => s.ref)].join('|');
  if (MAP.memo && MAP.memo.key === key) return MAP.memo.all;
  let pool;
  if (o.mode === 'authors') pool = B.authors.filter(a => a.on && !seeds.includes(a));
  else {
    // The reader knows a seed's author already, and a long series would otherwise
    // fill the whole list with its own volumes.
    const own = o.sameAuthor ? new Set() : new Set(seeds.map(s => s.authorRef));
    pool = B.books.filter(p => p.on && !seeds.includes(p) && !(o.unread && p.read) && !own.has(p.authorRef));
  }
  const all = pool.map(p => { const per = seeds.map(s => simDot(s, p)); return { p, per, sim: Math.min(...per) }; })
    .sort((a, b) => b.sim - a.sim);
  MAP.memo = { key, all };
  return all;
}

const mapAbove = B => mapResults(B).filter(r => r.sim >= MAP.opts.minSim);

// A tag that gives the plot away counts in the similarity, but is never named.
function sharedTags(seeds, p, B, n = 3) {
  return p.sv.filter(([f]) => f < B.NT && !B.tagSpoils[f])
    .map(([f, x]) => [x * Math.min(...seeds.map(s => s.d[f])), f]).filter(([c]) => c > 0)
    .sort((a, b) => b[0] - a[0]).slice(0, n).map(([, f]) => B.tagLabel[f]);
}

const mapTone = p => p.score == null ? 'bN' : tone(p.score);
const mapLabel = p => p.members ? p.name : p.title;

// The same card the Candidates and Read tabs draw, so a book looks the same wherever it is opened.
const mapCard = p => p.readRow ? readCard(p.readRow) : p.kind === 'c' ? (p.isSeries ? seriesCard : candidateCard)(p.row)
  : (p.isSeries ? readSeriesCard : readCard)(p.row);

const MAP_GROUPS = [['Kind', 'Druh'], ['Setting', 'Prostředí'], ['Theme', 'Motivy'], ['Tone', 'Ladění'],
                    ['Audience', 'Čtenáři'], ['Lead', 'Hlavní postava'], ['Telling', 'Vyprávění'],
                    ['Lists', 'Ceny a seznamy'], ['Sensitive', 'Citlivá témata']];

const mapBestFirst = (a, b) => (b.score ?? -1) - (a.score ?? -1);

// A series has the tags of all its volumes. A book with no profile has no tags, so any tag excludes it.
function mapTagged(mapId, tag) {
  const at = mapId.indexOf(':'), kind = mapId.slice(0, at), id = mapId.slice(at + 1);
  const ids = kind === 's' ? D.series[id].members.map(m => 'c:' + m.key)
    : kind === 'rs' ? D.readSeries[id].reads.map(r => 'r:' + r.key) : [mapId];
  return ids.some(x => !!(D.profiles[x] || {})[tag]);
}

function mapCardLinks(mapId) {
  const has = mapFlags(mapId);
  return `<button type="button" class="tomap" data-similar="books:${esc(mapId)}">${TERM.similarBooks}</button>${
    has & FLAG.similarAuthors ? `<button type="button" class="tomap" data-similar="authors:${esc(mapId)}">${TERM.similarAuthors}</button>` : ''}${
    has & FLAG.authorMap ? `<button type="button" class="tomap" data-toauthor="${esc(mapId)}">${TERM.authorMap}</button>` : ''}`;
}

function mapStart(mode, mapId, fromBook = false) {
  const p = mapBuild().byId.get(mapId);
  if (!p) return;
  mapOpts().mode = mode;
  mapSaveOpts();
  MAP.bookSeeds = [p];
  MAP.seeds = mode === 'authors' ? [mapAuthorOf(p)].filter(Boolean) : [p];
  if (state.view !== 'similar') {
    const link = mapLinkTo('similar', `${mode}:${mapId}`);
    MAP.from = { view: state.view, y: scrollY, link, top: mapCardTop(link) };
  }
  if (fromBook) MAP.from = { ...MAP.from, y: 0, book: true };
  mapCloseAuthor();
  setView('similar');
  mapToTop();
}

const mapLinkTo = (kind, value) => `[data-${kind}="${CSS.escape(value)}"]`;

// Where on the screen the card with this link is, or undefined when the list does not have it.
const mapCardTop = link => document.querySelector(`#view .card ${link}`)?.closest('.card').getBoundingClientRect().top;

// The closed <details> that hides an element, or null. Chrome gives boxes to what is inside, too.
function mapFold(el) {
  for (let d = el.closest('details'); d; d = d.parentElement.closest('details')) {
    if (!d.open && !d.querySelector('summary').contains(el)) return d;
  }
  return null;
}
const mapSeen = el => !!el.getClientRects().length && !mapFold(el);

// A card has each link twice, and CSS shows one of the two; on a phone that one is in a closed menu, whose button stands in for it.
function mapFocus(selector) {
  const all = selector ? [...document.querySelectorAll(selector)] : [];
  const el = all.find(mapSeen) || all.map(x => mapFold(x)?.querySelector('summary')).find(x => x && mapSeen(x));
  if (el) el.focus({ preventScroll: true });
}

// Every redraw replaces the bar, and with it the button that had the focus.
function mapToTop() {
  scrollTo(0, 0);
  mapFocus('#simtitle');
}

function mapLeave() {
  const from = MAP.from || { view: 'candidates', y: 0 };
  MAP.seeds = [];
  MAP.bookSeeds = [];
  MAP.from = null;
  setView(from.view);
  growList(from.y);
  scrollTo(0, from.y);
  // Cards further up are taller than before once their texts have loaded.
  const top = from.top == null ? null : mapCardTop(from.link);
  if (top != null) scrollBy(0, top - from.top);
  mapFocus(from.link);
}

function mapSetMode(mode) {
  const o = mapOpts();
  if (o.mode === mode) return;
  o.mode = mode;
  mapSaveOpts();
  MAP.seeds = mode === 'authors' ? [...new Set(MAP.bookSeeds.map(mapAuthorOf).filter(Boolean))] : MAP.bookSeeds.slice();
  if (!MAP.seeds.length) { mapLeave(); return; }
  render();
  mapFocus(mapLinkTo('simmode', mode));
}

function mapSetSeeds(seeds) {
  MAP.seeds = seeds;
  if (mapOpts().mode === 'books') MAP.bookSeeds = seeds.slice();
  if (!seeds.length) { mapLeave(); return; }
  render();
  mapToTop();
}

const MAP_BACK = { candidates: 'Zpět na tipy', read: 'Zpět na přečtené' };
const mapIcon = (path, size) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
const MAP_PLUS = mapIcon('M12 5v14M5 12h14', 18);

function mapBar() {
  const o = mapOpts(), authors = o.mode === 'authors', from = MAP.from || {};
  const seg = [['books', 'Knihy'], ['authors', 'Autoři']].map(([m, label]) =>
    `<button type="button" data-simmode="${m}" aria-pressed="${o.mode === m}">${label}</button>`).join('');
  const seeds = MAP.seeds.map(s => `<span class="simseed">${esc(mapLabel(s))}<button type="button" data-simdrop="${s.ref}"
      aria-label="${TERM.remove}: ${esc(mapLabel(s))}">×</button></span>`);
  return `<section class="band simbar" aria-labelledby="simtitle">
    <button type="button" class="simback" data-simclose>${mapIcon('M15 5l-7 7 7 7', 22)}${from.book ? 'Zpět na knihu' : MAP_BACK[from.view] || 'Zpět na seznam'}</button>
    <h2 id="simtitle" tabindex="-1">${authors ? TERM.similarAuthors : TERM.similarBooks}</h2>
    <div class="simrow">
      <div class="simseeds"><span class="simlabel">Jako</span>${seeds.join('<span>a zároveň</span>')}
        <details class="pop" id="simpick"><summary>${MAP_PLUS}a zároveň jako…</summary>
          <div class="poppanel"><label for="simq">${authors ? 'Jméno autora' : 'Název nebo autor'}</label>
            <input type="search" id="simq" autocomplete="off"><div id="simfound" aria-live="polite"></div></div></details></div>
      <div class="simseg" role="group" aria-label="Co hledat">${seg}</div>
      <label class="simrange"><span>Podobnost aspoň <b id="minsimval">${Math.round(o.minSim * 100)} %</b></span>
        <input type="range" min="10" max="90" step="5" value="${Math.round(o.minSim * 100)}" data-mapopt="minSim" aria-label="Nejmenší podobnost"></label>
      <label class="chk"><input type="checkbox" data-mapopt="unread"${o.unread ? ' checked' : ''}> Jen nepřečtené</label>
      ${authors ? '' : `<label class="chk"><input type="checkbox" data-mapopt="sameAuthor"${o.sameAuthor ? ' checked' : ''}> I od stejného autora</label>`}
    </div></section>`;
}

const MAP_FOUND = 8;

/** The books or authors to add as another seed: those whose names hold every word, a name that starts with the text first. */
function mapFind(B, text) {
  const q = plain(text).trim(), words = q.split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const pool = mapOpts().mode === 'authors' ? B.authors : B.books, after = p => !plain(mapLabel(p)).startsWith(q);
  return pool.filter(p => {
    p.names ??= plain(p.members ? p.name : [p, ...(p.vols || [])].flatMap(x => [x.title, x.alt, x.author]).join(' '));
    return !MAP.seeds.includes(p) && words.every(w => p.names.includes(w));
  }).sort((a, b) => after(a) - after(b) || byCzech(mapLabel(a), mapLabel(b))).slice(0, MAP_FOUND);
}

function mapFoundHtml(text) {
  const found = mapFind(mapBuild(), text);
  if (!found.length) return text.trim() ? '<p>Nic takového tu není.</p>' : '';
  return found.map(p => `<button type="button" data-simadd="${p.ref}"><b>${esc(mapLabel(p))}</b>${
    p.members ? '' : ` <span>${esc(p.author)}</span>`}</button>`).join('');
}

const mapAuthorBooks = a => a.members.filter(m => m.on && !(MAP.opts.unread && m.read)).sort(mapBestFirst);

function mapSimLine(r, B) {
  const shared = sharedTags(MAP.seeds, r.p, B), percent = Math.round(r.sim * 100);
  return `<div class="simline"><b>${percent} %</b><span class="simmeter" aria-hidden="true"><span style="width:${percent}%"></span></span></div>
    ${shared.length ? `<p class="simwhy">Společné: ${esc(shared.join(', '))}</p>` : ''}`;
}

const mapLinks = (p, links) => `<div class="simlinks">${links}<button type="button" class="tomap" data-simadd="${p.ref}"
  title="Hledat, co je podobné všem vybraným">+ a zároveň jako ${p.members ? 'tento autor' : 'tato kniha'}</button></div>`;

const mapBookRow = (r, B) => `<div class="simitem">${mapSimLine(r, B)}${mapCard(r.p)}${mapLinks(r.p, mapHas(r.p.id) ? mapCardLinks(r.p.id) : '')}</div>`;

// One tile per author, so authors wrap in the grid like books do: the best book as a card,
// the rest as names that open the author map at that book.
function mapAuthorRow(r, B) {
  const a = r.p, [best, ...rest] = r.books;
  const also = rest.slice(0, 4).map(m => `<li><button type="button" class="linkish" data-toauthor="${esc(m.id)}">${esc(m.title)}</button>${
    m.kind === 'c' && !m.read ? `<div class="access">${accessLabels(m.row)}</div>` : ''}</li>`);
  if (rest.length > 4) also.push(`<li>${plural(rest.length - 4, ...TERM.more)}</li>`);
  return `<div class="simitem simauthor">${mapSimLine(r, B)}<h3 class="simname">${esc(a.name)}</h3>${mapCard(best)}${
    also.length ? `<ul class="simbooks">${also.join('')}</ul>` : ''}${
    mapLinks(a, mapAuthorMap(a.name).size > 1 ? `<button type="button" class="tomap" data-toauthor="a:${esc(a.name)}">${TERM.authorMap}</button>` : '')}</div>`;
}

function similarView() {
  if (!D.sim || !MAP.seeds.length) return EMPTY;
  const B = mapBuild(), o = mapOpts();
  mapMatches(B);
  const authors = o.mode === 'authors';
  const rows = authors ? mapAbove(B).map(r => ({ ...r, books: mapAuthorBooks(r.p) })).filter(r => r.books.length) : mapAbove(B);
  setCount(plural(rows.length, ...(authors ? TERM.author : TERM.book)));
  if (!rows.length) return '<div class="empty">Nic tak podobného tu s těmito filtry není. Zkuste podobnost snížit.</div>' + unsureNote();
  const shown = rows.slice(0, MAP_SHOWN);
  return loanNote() + grid(shown.map(r => (authors ? mapAuthorRow : mapBookRow)(r, B))) +
    (rows.length > shown.length ? `<p class="mapnote">Nejbližších ${MAP_SHOWN} z ${num(rows.length)}</p>` : '') + unsureNote();
}

// The author map: every book of an author as a reading graph, one box per series or shared
// world. worlds.json holds the researched worlds and their recommended reading order;
// any other series is drawn from list.json, which knows only the shelf, the read rows
// and a volume count.

const MAP_G = { box: 220, lane: 256, h: 40, row: 72, top: 30, head: 36, wrap: 6 };

function mapWorldIndex() {
  if (MAP.wix && MAP.wix.D === D) return MAP.wix;
  const ofLine = {}, ofKey = {}, ofRead = {};
  Object.entries(D.worlds).forEach(([id, w]) => {
    w.lines.forEach(l => { ofLine[l.id] = id; });
    w.books.forEach(b => { if (b.key) ofKey[b.key] = id; if (b.read) ofRead[b.read] = id; });
  });
  Object.entries(D.seriesDoc).forEach(([sid, s]) => {
    if (ofLine[sid]) return;
    (s.members || []).forEach(m => { ofKey[m.key] ??= 's:' + sid; });
    (s.read || []).forEach(t => { ofRead[t] ??= 's:' + sid; });
  });
  MAP.wix = {
    D, ofLine, ofKey, ofRead, worlds: new Map(), authors: new Map(),
    cand: Object.fromEntries(D.books.map(b => [b.key, b])),
    read: Object.fromEntries(D.read.rows.map(r => [r.title, r])),
  };
  return MAP.wix;
}

function mapWorldIdOf(p) {
  if (!p || p.members || !D.worlds) return null;
  const X = mapWorldIndex();
  if (p.isSeries) {
    const sid = p.id.replace(/^r?s:/, '');
    return X.ofLine[sid] || (D.seriesDoc[sid] ? 's:' + sid : null);
  }
  return (p.kind === 'c' ? X.ofKey[p.key] : X.ofRead[p.row.title]) || null;
}

const mapAuthorOf = p => p ? (p.members ? p : p.authorRef || null) : null;

// One box per world, so boxes never connect to each other; books in no series share one
// box of standalones.
function mapAuthorMap(name) {
  const X = mapWorldIndex();
  if (X.authors.has(name)) return X.authors.get(name);
  const au = mapBuild().authors.find(a => a.name === name);
  const ids = new Set(), solo = [];
  (au ? au.members : []).forEach(m => { const id = mapWorldIdOf(m); if (id) ids.add(id); else solo.push(m); });
  Object.entries(D.worlds).forEach(([id, w]) => { if (w.author === name) ids.add(id); });
  const blocks = [...ids].map(mapWorld);
  if (solo.length) {
    solo.sort((a, b) => !!b.read - !!a.read || (b.score ?? -1) - (a.score ?? -1));
    const raw = {
      name: TERM.standalone, lines: [{ id: 'solo', name: TERM.standalone, standalone: true }], links: [], arcs: [],
      books: solo.map(m => m.kind === 'c' ? { id: 'k:' + m.key, line: 'solo', n: null, key: m.key }
                                          : { id: 'r:' + m.row.title, line: 'solo', n: null, read: m.row.title }),
    };
    blocks.push({ ...raw, id: 'solo', solo: true, nodes: raw.books.map(b => mapWorldNode(b, X)) });
  }
  const read = w => w.nodes.filter(n => n.state === 'read').length;
  blocks.sort((a, b) => !!a.solo - !!b.solo || read(b) - read(a) || b.nodes.length - a.nodes.length);
  const m = { name, au, blocks, size: blocks.reduce((t, w) => t + w.nodes.reduce((s, n) => s + mapNodeSize(n), 0), 0) };
  X.authors.set(name, m);
  return m;
}

// Read rows carry a volume number only when it follows the series' own name:
// "Hraničářův učeň #1-4" is volumes 1-4, "Guards! Guards! (Discworld #8)" in the City
// Watch sub-series is not volume 8 of it. Once any entry has no number, which numbers are
// missing is unknown, so the shortfall becomes one untitled entry at the end.
function mapWorldFromSeries(sid) {
  const s = D.seriesDoc[sid], uni = s.kind === 'universe', books = [];
  const own = [s.name, s.nameEn].filter(Boolean).map(t => t.toLowerCase());
  (s.members || []).forEach(m => books.push({ id: 'k:' + m.key, line: sid, n: uni ? null : m.n, key: m.key }));
  (s.read || []).forEach(t => {
    const m = /^(.*?)\s*#(\d+)(?:\s*[-–]\s*(\d+))?/.exec(t);
    if (uni || !m || !own.includes(m[1].toLowerCase())) return books.push({ id: 'r:' + t, line: sid, n: null, read: t });
    for (let n = +m[2]; n <= +(m[3] || m[2]); n++) books.push({ id: `r${n}:${t}`, line: sid, n, read: t });
  });
  if (!uni && books.some(b => b.n == null)) {
    const more = (s.volumes || 0) - books.length;
    if (more > 0) books.push({ id: 'g', line: sid, n: null, count: more, gap: true });
  } else if (!uni) {
    const have = new Set(books.map(b => b.n));
    const last = Math.max(s.volumes || 0, ...have);
    for (let n = 1; n <= last; n++) {
      if (have.has(n)) continue;
      let to = n;
      while (to < last && !have.has(to + 1)) to++;
      books.push({ id: `g:${n}`, line: sid, n, n2: to, count: to - n + 1, gap: true });
      n = to;
    }
  }
  return { name: s.name, nameEn: s.nameEn && s.nameEn !== s.name ? s.nameEn : '', synthetic: true,
           universe: uni, volumes: s.volumes, lines: [{ id: sid, name: s.name, nameEn: s.nameEn, standalone: uni }],
           books, links: [], arcs: [] };
}

function mapWorld(id) {
  const X = mapWorldIndex();
  if (X.worlds.has(id)) return X.worlds.get(id);
  const raw = id.startsWith('s:') ? mapWorldFromSeries(id.slice(2)) : D.worlds[id];
  const w = { ...raw, id, nodes: raw.books.map(b => mapWorldNode(b, X)) };
  w.author ||= (w.nodes.find(n => n.author) || {}).author || '';
  X.worlds.set(id, w);
  return w;
}

function mapWorldNode(b, X) {
  const cand = b.key && X.cand[b.key], row = b.read && X.read[b.read];
  const n = { ...b, title: b.cz || b.en || '', alt: b.cz && b.en && b.cz !== b.en ? b.en : '' };
  if (row) {
    Object.assign(n, { state: 'read', score: row.score, author: row.author, ref: 'r:' + row.key,
                       word: row.score == null ? TERM.unfinished : TERM.read });
    n.title ||= row.title;
  } else if (cand) {
    const rv = pageReview(cand), score = rv ? (rv.score ? WORD[rv.score] : null) : cand.est ? cand.mid : null;
    Object.assign(n, rv
      ? { state: 'read', score, author: cand.cache.author, ref: 'c:' + cand.key, word: score == null ? TERM.unfinished : TERM.read }
      : { state: 'shelf', score, est: cand.est, author: cand.cache.author, ref: 'c:' + cand.key,
          word: TERM.offered });
    n.title ||= cand.cache.czTitle || cand.cache.title;
    n.alt ||= cand.cache.czTitle && cand.cache.title !== cand.cache.czTitle ? cand.cache.title : '';
    n.cand = cand;
  } else if (b.gap) {
    const k = b.count;
    Object.assign(n, { state: 'gap', word: 'název neznáme', title: b.n == null
      ? `${plural(k, ...TERM.moreVolumes)} ${TERM.outside}`
      : `${rvCap(TERM.volume[k === 1 ? 0 : 1])} ${b.n}${k > 1 ? '–' + b.n2 : ''} ${TERM.outside}` });
  } else Object.assign(n, { state: 'absent', word: TERM.notOffered });
  return n;
}

const mapNodeSize = n => n.count || 1;

// The recommended order where research recorded one; otherwise each series in its own
// numbering, starting at its first volume. A researched world's unnumbered books are
// companions read after their series; on a shelf-only series their place is unknown, so
// they get no arrow at all.
function mapReading(w) {
  const ids = new Set(w.nodes.map(n => n.id)), r = w.reading, edges = [], starts = [];
  if (r) {
    (r.chains || []).forEach(c => c.slice(1).forEach((id, i) => edges.push([c[i], id, false])));
    (r.after || []).forEach(([a, b]) => edges.push([a, b, true]));
    starts.push(...(r.starts || []));
  } else w.lines.forEach(l => {
    const list = w.nodes.filter(n => n.line === l.id);
    if (l.standalone) { starts.push(...list.filter(n => !n.gap).map(n => n.id)); return; }
    const num = list.filter(n => n.n != null).sort((a, b) => a.n - b.n);
    num.slice(1).forEach((n, i) => edges.push([num[i].id, n.id, false]));
    if (!num.length) return;
    starts.push(num[0].id);
    if (!w.synthetic) list.filter(n => n.n == null).forEach(n => edges.push([num[num.length - 1].id, n.id, true]));
  });
  return { edges: edges.filter(([a, b]) => ids.has(a) && ids.has(b)), starts: new Set(starts.filter(i => ids.has(i))) };
}

// One column per series (a long list of standalones wraps into several). Books are placed in
// reading order, each on the first row below every book it follows and below the previous
// book of its column, so series read side by side share rows.
function mapGraphLayout(w, R, heads) {
  const cols = [], colOf = {};
  w.lines.forEach(l => {
    const list = w.nodes.filter(n => n.line === l.id);
    if (!list.length) return;
    const k = l.standalone ? Math.ceil(list.length / MAP_G.wrap) : 1, first = cols.length;
    for (let j = 0; j < k; j++) cols.push({ line: l, head: j === 0 });
    list.forEach((n, i) => { colOf[n.id] = first + (l.standalone ? Math.floor(i / MAP_G.wrap) : 0); });
  });
  const inc = Object.fromEntries(w.nodes.map(n => [n.id, []]));
  R.edges.forEach(([a, b]) => inc[b].push(a));
  const rank = n => colOf[n.id] * 1e4 + (n.n ?? 5e3);
  const pending = w.nodes.slice().sort((a, b) => rank(a) - rank(b));
  const row = {}, next = cols.map(() => 0);
  while (pending.length) {
    let i = pending.findIndex(n => inc[n.id].every(p => p in row));
    if (i < 0) i = 0;
    const n = pending.splice(i, 1)[0], c = colOf[n.id];
    row[n.id] = Math.max(next[c], ...inc[n.id].filter(p => p in row).map(p => row[p] + 1));
    next[c] = row[n.id] + 1;
  }
  const top = MAP_G.top + (heads ? MAP_G.head : 0), at = {};
  w.nodes.forEach(n => { at[n.id] = { x: colOf[n.id] * MAP_G.lane, y: top + row[n.id] * MAP_G.row, col: colOf[n.id], row: row[n.id] }; });
  const rows = Math.max(0, ...Object.values(row)) + 1;
  return { cols, at, W: cols.length * MAP_G.lane + 30, H: top + rows * MAP_G.row - (MAP_G.row - MAP_G.h) + 12 };
}

function mapGraphSvg(L, R) {
  const { box, h } = MAP_G, cx = p => p.x + box / 2, out = [];
  R.edges.forEach(([a, b, soft]) => {
    const A = L.at[a], Bp = L.at[b];
    if (!A || !Bp) return;
    const cls = soft ? 'wsoft' : 'wnext', mk = soft ? 'wahs' : 'wahn';
    let d;
    if (A.col === Bp.col && Bp.row === A.row + 1) d = `M${cx(A)},${A.y + h} L${cx(Bp)},${Bp.y - 1}`;
    else if (A.col === Bp.col) {
      // Skipping rows within a column would run through the boxes between, so go round the right.
      const x = A.x + box, x2 = Bp.x + box;
      d = `M${x},${A.y + h / 2} C${x + 44},${A.y + h / 2} ${x2 + 44},${Bp.y + h / 2} ${x2 + 1},${Bp.y + h / 2}`;
    } else {
      const dy = Math.max(20, (Bp.y - A.y - h) / 2);
      d = `M${cx(A)},${A.y + h} C${cx(A)},${A.y + h + dy} ${cx(Bp)},${Bp.y - dy} ${cx(Bp)},${Bp.y - 1}`;
    }
    out.push(`<path class="${cls}" marker-end="url(#${mk})" d="${d}"/>`);
  });
  R.starts.forEach(id => {
    const p = L.at[id];
    if (!p) return;
    out.push(`<g class="wstart"><rect x="${p.x + 4}" y="${p.y - 27}" width="38" height="15" rx="7.5"/>
      <text x="${p.x + 23}" y="${p.y - 16}">start</text>
      <path marker-end="url(#wahg)" d="M${p.x + 23},${p.y - 12} L${p.x + 23},${p.y - 2}"/></g>`);
  });
  return `<svg width="${L.W}" height="${L.H}" aria-hidden="true">${out.join('')}</svg>`;
}

function mapWorldNodeHtml(n, at, B) {
  const p = n.ref && B.byId.get(n.ref), hl = MAP.hl && mapByRef(B, MAP.hl);
  // A two-word range does not fit the box, so a shelf book shows its midpoint's word and the
  // tooltip carries the range.
  const value = n.state === 'read' ? (n.score == null ? '—' : band(n.score))
    : n.state === 'shelf' && n.est ? band(n.score) : '';
  const range = n.state === 'shelf' && n.est && TERM.estimate + ': ' + rng(n.est[0], n.est[1]);
  const tone = n.score == null ? 'bN' : mapTone(n);
  // Read here, not in mapWorldNode: the library can change, and its records come after the map is laid out.
  const word = n.state !== 'shelf' ? n.word
    : accessWords(n.cand) + (n.cand.blocked ? ` · ${TERM.blocked} · ${n.cand.blocked}` : '');
  const url = n.state === 'shelf' && held(n.cand.key) && borrowUrl(n.cand);
  const sub = [word, n.alt, n.year].filter(Boolean).join(' · ');
  const tip = [n.title, n.alt, n.year, word, range, n.note].filter(Boolean).join('\n');
  const link = url
    ? `<a href="${esc(url)}" target="_blank" rel="noreferrer" title="Otevřít záznam ${url.startsWith(recordUrl('')) ? 'na Knihovny.cz' : 'v katalogu knihovny'}">${TERM.borrow} ↗</a>` : '';
  return `<div class="wnode ${n.state} ${tone}${p && p === hl ? ' sel' : ''}" title="${esc(tip)}"
      style="left:${at.x}px;top:${at.y}px;width:${MAP_G.box}px;height:${MAP_G.h}px"${
      p ? ` data-mark="${p.ref}" tabindex="0" role="button"` : ''}>
    <span class="wm ${n.state}"></span>
    <span style="min-width:0"><span class="wt">${n.n != null && !n.gap ? `<i>${esc(n.n)}</i>` : ''}${esc(n.title)}</span>
      <span class="ws">${esc(sub)}</span></span>
    <span class="wend">${value ? `<span class="wv">${esc(value)}</span>` : ''}${link}</span></div>`;
}

const MAP_W_DEFS = `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>${
  [['wahn', 'wah'], ['wahs', 'wah soft'], ['wahg', 'wah go']].map(([id, cls]) => `<marker id="${id}" viewBox="0 0 8 8" refX="7" refY="4"
    markerWidth="7" markerHeight="7" orient="auto"><path class="${cls}" d="M0,0 L8,4 L0,8 z"/></marker>`).join('')}</defs></svg>`;

function mapTally(nodes) {
  const LABEL = { read: TERM.read, shelf: TERM.offered, gap: TERM.notOffered };
  const tally = new Map(Object.values(LABEL).map(k => [k, 0]));
  nodes.forEach(n => { const k = LABEL[n.state] || n.word; tally.set(k, (tally.get(k) || 0) + mapNodeSize(n)); });
  const total = nodes.reduce((t, n) => t + mapNodeSize(n), 0);
  return `${plural(total, ...TERM.book)} · ${[...tally].filter(([, k]) => k).map(([label, k]) => `${label} ${num(k)}`).join(', ')}`;
}

// Why the boxes are ordered as they are, and what links the series, folded under each box.
function mapWorldNotes(w) {
  const byId = Object.fromEntries(w.nodes.map(n => [n.id, n]));
  const name = id => byId[id] ? byId[id].title : (w.lines.find(l => l.id === id) || {}).name || id;
  const KIND = { then: 'pokračování', prequel: 'předchozí příběh', crossover: 'propojení' };
  const items = [
    ...(w.links || []).map(k => `<li><span class="wk">${KIND[k.kind] || k.kind}</span><b>${esc(name(k.from))}</b> → <b>${
      esc(name(k.to))}</b>${k.note ? ' — ' + esc(k.note) : ''}</li>`),
    ...w.lines.filter(l => l.note).map(l => `<li><b>${esc(l.name)}</b> — ${esc(l.note)}</li>`),
    ...(w.arcs || []).filter(a => a.note).map(a => `<li><b>${esc(a.name)}</b> — ${esc(a.note)}</li>`),
  ];
  const src = [...new Set([...(w.reading && w.reading.sources || []), ...(w.sources || [])])]
    .map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">${i + 1}</a>`).join(' ');
  const why = w.reading && w.reading.note;
  if (!why && !items.length && !w.checked) return '';
  return `<details class="wbnotes"><summary>${w.reading ? 'Proč toto pořadí' : TERM.notes}</summary>
    ${why ? `<p class="wbwhy">${esc(why)}</p>` : ''}
    ${items.length ? `<ul class="wplinks">${items.join('')}</ul>` : ''}
    ${w.checked ? `<p class="mapnote">Zjištěno ${esc(day(w.checked))}${
      src ? ` · zdroje ${src}` : ''}</p>` : ''}</details>`;
}

function mapGraph(w, B) {
  const R = mapReading(w), heads = w.lines.filter(l => w.nodes.some(n => n.line === l.id)).length > 1;
  const L = mapGraphLayout(w, R, heads);
  return `<div class="wpgraph" style="width:${L.W}px;height:${L.H}px">${mapGraphSvg(L, R)}
    ${heads ? L.cols.map((c, i) => c.head ? `<div class="wlane" style="left:${i * MAP_G.lane}px;top:4px;width:${MAP_G.lane - 12}px" title="${
      esc(c.line.note || '')}"><b>${esc(c.line.name)}</b><span>${esc(c.line.nameEn && c.line.nameEn !== c.line.name ? c.line.nameEn : '')}</span></div>` : '').join('') : ''}
    ${w.nodes.map(n => mapWorldNodeHtml(n, L.at[n.id], B)).join('')}
  </div>`;
}

function mapAuthorHtml(m, B) {
  const head = w => w.solo ? `<b>${TERM.standalone}</b>`
    : `<b>${esc(w.name)}</b>${w.nameEn ? ` <span class="bk-alt">${esc(w.nameEn)}</span>` : ''}`;
  const many = m.blocks.length > 1;
  return `<div class="wphead">
      <div><div class="bk-title">${esc(m.name)}</div>
        <div class="bk-meta">${esc(mapTally(m.blocks.flatMap(w => w.nodes)))}</div></div>
      <button type="button" class="unpick" data-world-close title="${TERM.close} (Esc)" aria-label="${TERM.close}">×</button>
    </div>
    <div class="wpbody">${MAP_W_DEFS}
      <div class="wblocks">${m.blocks.map(w => `<section class="wblock"><div class="wbhead">${head(w)}
          ${many ? `<div class="bk-meta">${esc(mapTally(w.nodes))}</div>` : ''}${mapWorldNotes(w)}</div>
        ${mapGraph(w, B)}</section>`).join('')}</div>
    </div>`;
}

const mapAuthorNamed = (B, v) => v.startsWith('a:') ? B.authors.find(a => a.name === v.slice(2)) : mapAuthorOf(B.byId.get(v));

// The boxes link to the catalogue and open cards, so the details of every drawn book come first. Without them the map still works.
async function mapAuthorReady(v) {
  await mapReady();
  const au = mapAuthorNamed(mapBuild(), v);
  if (!au) return;
  const refs = mapAuthorMap(au.name).blocks.flatMap(w => w.nodes).map(n => n.ref).filter(Boolean);
  const inMine = refs.filter(ref => ref.startsWith('c:') && held(ref.slice(2))).map(ref => whereFile(ref.slice(2)));
  await Promise.allSettled([...[...new Set(refs.map(detailsFile))].map(loadDetails), ...[...new Set(inMine)].map(loadWhere)]);
}

// v is a book's map id, which also marks that book, or 'a:' + an author's name.
function mapOpenAuthor(v) {
  const B = mapBuild(), p = v.startsWith('a:') ? null : B.byId.get(v);
  const au = mapAuthorNamed(B, v);
  if (!au) return;
  MAP.world = 'a:' + au.name;
  MAP.hl = p ? p.ref : null;
  // From a card inside the map the way back stays the link that opened it first.
  if (F('authorsheet').hidden) MAP.opener = mapLinkTo('toauthor', v);
  mapSheetRender(true);
  mapFocus('#authorsheet .sheetpanel');
}

function mapCloseAuthor() {
  const open = !!MAP.world;
  MAP.world = null;
  MAP.hl = null;
  mapSheetRender();
  if (open) mapFocus('#view ' + MAP.opener);
}

function mapSheetRender(fresh = false) {
  const el = F('authorsheet');
  if (!el) return;
  const id = MAP.world, m = id && mapAuthorMap(id.slice(2));
  el.hidden = !m;
  document.body.classList.toggle('sheet-open', !!m);
  if (!m) { el.innerHTML = ''; delete el.dataset.world; return; }
  const B = mapBuild(), body = el.querySelector('.wpbody');
  const keep = !fresh && body && el.dataset.world === id ? [body.scrollLeft, body.scrollTop] : null;
  const hl = MAP.hl && mapByRef(B, MAP.hl), had = document.activeElement;
  const focus = !el.contains(had) ? '' : had.dataset.mark ? mapLinkTo('mark', had.dataset.mark) : '.sheetpanel';
  el.innerHTML = `<div class="sheetpanel" role="dialog" aria-modal="true" tabindex="-1" aria-label="${esc(`${TERM.authorMap}: ${m.name}`)}">
    ${mapAuthorHtml(m, B)}
    <aside class="sheetside">${hl ? mapCard(hl) : '<p class="mapnote">Klepnutím na knihu zobrazíte její kartu.</p>'}</aside></div>`;
  el.dataset.world = id;
  const nb = el.querySelector('.wpbody'), sel = el.querySelector('.wnode.sel');
  if (keep) [nb.scrollLeft, nb.scrollTop] = keep;
  else if (sel) {
    nb.scrollTop = Math.max(0, sel.offsetTop + sel.closest('.wblock').offsetTop - nb.clientHeight / 3);
    nb.scrollLeft = Math.max(0, sel.offsetLeft + sel.closest('.wblock').offsetLeft - nb.clientWidth / 3);
  }
  if (focus) mapFocus('#authorsheet ' + focus);
  markClips();
  cardsDrawn(el);
}

document.addEventListener('click', e => {
  const sim = e.target.closest('[data-similar]');
  if (sim) {
    const v = sim.dataset.similar, at = v.indexOf(':');
    mapAfter(sim, mapReady, () => mapStart(v.slice(0, at), v.slice(at + 1)));
    return;
  }
  const to = e.target.closest('[data-toauthor]');
  if (to) { const v = to.dataset.toauthor; mapAfter(to, () => mapAuthorReady(v), () => mapOpenAuthor(v)); return; }
  const sheet = F('authorsheet');
  if (sheet && !sheet.hidden) {
    if (e.target === sheet || e.target.closest('[data-world-close]')) { mapCloseAuthor(); return; }
    const mark = !e.target.closest('#authorsheet a') && e.target.closest('[data-mark]');
    if (mark) { MAP.hl = MAP.hl === mark.dataset.mark ? null : mark.dataset.mark; mapSheetRender(); return; }
  }
  if (state.view !== 'similar') return;
  const B = mapBuild();
  const mode = e.target.closest('[data-simmode]');
  if (mode) { mapSetMode(mode.dataset.simmode); return; }
  if (e.target.closest('[data-simclose]')) { mapLeave(); return; }
  const add = e.target.closest('[data-simadd]'), p = add && mapByRef(B, add.dataset.simadd);
  if (p) { if (!MAP.seeds.includes(p)) mapSetSeeds([...MAP.seeds, p]); return; }
  const drop = e.target.closest('[data-simdrop]');
  if (drop) mapSetSeeds(MAP.seeds.filter(s => s.ref !== drop.dataset.simdrop));
});

// The slider redraws only the list: redrawing the bar would replace the slider mid-drag.
document.addEventListener('input', e => {
  const opt = e.target.closest('[data-mapopt]');
  if (!opt) return;
  const o = mapOpts(), name = opt.dataset.mapopt;
  if (name === 'minSim') {
    o.minSim = +opt.value / 100;
    F('minsimval').textContent = opt.value + ' %';
  } else o[name] = opt.checked;
  mapSaveOpts();
  LATE.clear();
  F('view').innerHTML = similarView();
  markClips();
  cardsDrawn(F('view'));
});

// The toggle event does not bubble.
document.addEventListener('toggle', e => {
  if (e.target.id !== 'simpick' || !e.target.open) return;
  // The button can stand near the right edge, where the panel would run out of the window.
  const panel = e.target.querySelector('.poppanel');
  panel.style.left = '';
  panel.style.left = Math.min(0, document.documentElement.clientWidth - 16 - panel.getBoundingClientRect().right) + 'px';
  F('simq').focus();
}, true);
document.addEventListener('input', e => { if (e.target.id === 'simq') F('simfound').innerHTML = mapFoundHtml(e.target.value); });

// Tab stays inside the open map, as the page behind it is covered.
function mapKeepTab(e) {
  const all = [...F('authorsheet').querySelectorAll('a[href], button, summary, [tabindex="0"]')].filter(mapSeen);
  const at = all.indexOf(document.activeElement), to = e.shiftKey ? at <= 0 && all.at(-1) : at === all.length - 1 && all[0];
  if (to) { e.preventDefault(); to.focus(); }
}

document.addEventListener('keydown', e => {
  const map = MAP.world && F('reviewsheet').hidden;
  if (e.key === 'Escape' && map) { mapCloseAuthor(); return; }
  if (e.key === 'Tab' && map) mapKeepTab(e);
  if (e.key === 'Escape' && e.target.closest && e.target.closest('#simpick')) F('simpick').querySelector('summary').focus();
  const node = (e.key === 'Enter' || e.key === ' ') && e.target.closest && e.target.closest('.wnode[data-mark]');
  if (node) { e.preventDefault(); node.click(); }
});
