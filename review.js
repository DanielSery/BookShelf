// The review sheet: the reader says in one word how a book was, with an optional note, and can mark what moved
// the score. With ACCOUNTS on it saves to the reader's account, else it commits the entry to book-reviews.json on
// main through the GitHub API. Here too: the first round of ratings and the form for a book that is not on the
// shelf. Runs against the globals of the other files; names are rv-prefixed for the shared scope.

const RV_REPO = 'DanielSery/BookShelf', RV_BRANCH = 'main', RV_PATH = 'book-reviews.json';
const RV_TOKEN = 'bookshelf.ghtoken', RV_PENDING = 'bookshelf.rvpending';
// Meanings shortened from _scores in book-reviews.json.
const RV_SCORES = [
  ['endorse', 'Velký zážitek, možná až dokonalá kniha', 'bS'],
  ['recommend', 'Příjemné čtení, které stálo za to', 'bA'],
  ['neutral', 'Ani zvlášť dobrá, ani špatná', 'bB'],
  ['discourage', 'Moc vás nebavila', 'bC'],
  ['oppose', 'Čtení vám nebylo příjemné', 'bF'],
  ['', 'Odložená, nepočítá se jako špatná', 'bN'],
];
const RV_RANK = { endorse: 5, recommend: 4, neutral: 3, discourage: 2, oppose: 1 };
const RV_STRENGTH = ['slabý', 'zřetelný', 'hlavní'];
const RV_PICK = 'Vyberte hodnocení, nebo Nedočteno.';
const RV_PENDING_MS = 3600000;
// What a refused save left in this browser, {'<reader id> <book id>': draft}.
const RV_DRAFTS = 'bookshelf.rvdrafts', RV_DRAFT_MS = 7 * 86400000;
// The book to open again when the reader comes back from the sign-in. In sessionStorage, which lasts through the
// redirect, as another open tab could otherwise take it.
const RV_BACK = 'bookshelf.rvback', RV_BACK_MS = 3600000;
// Stands for the form for a new book where otherwise the ref of a book is.
const RV_NEW = '+';
let RV = null;
// Whether store.js has said who is signed in; Reader.user alone is null until then too.
let rvKnown = false;

const rvCap = w => w[0].toUpperCase() + w.slice(1);
const rvToday = () => new Date().toLocaleDateString('sv');
const rvJson = text => { try { return JSON.parse(text) || {}; } catch { return {}; } };
const rvKept = k => rvJson(recall(k));
const rvPending = () => rvKept(RV_PENDING);
const rvReaderId = () => ACCOUNTS && Reader.user ? Reader.user.id : null;
const rvWord = score => {
  const [id, meaning, tone] = RV_SCORES.find(s => s[0] === (score || ''));
  return { id, label: SCORE_CS[id] || TERM.noScore, meaning, tone };
};
const rvLogged = v => `${String(v).replace('.', ',')} / ${+String(v).replace(',', '.') <= 10 ? 10 : 100}`;

const RV_ICON = {
  up: '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/></svg>',
  down: '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/></svg>',
  x: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>',
  search: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
};

// Pages keeps serving the old file for a few minutes after a save, so until the fetched file
// carries an entry this browser saved, the browser shows its own copy of it.
function rvApplyPending(doc) {
  const pend = rvPending(), reviews = doc.reviews = doc.reviews || {};
  Object.entries(pend).forEach(([id, p]) => {
    if (JSON.stringify(reviews[id] ?? null) === JSON.stringify(p.e) || Date.now() - p.t > RV_PENDING_MS) delete pend[id];
    else if (p.e) reviews[id] = p.e;
    else delete reviews[id];
  });
  store(RV_PENDING, JSON.stringify(pend));
  return doc;
}

function rvBook(id) {
  const key = id.slice(2);
  if (id.startsWith('r:')) {
    const rv = D.taste.model.reviews[id], row = D.read.rows.find(r => r.key === key);
    return rv && 'score' in rv && !rv.withdrawn
      ? { title: rv.title, alt: '', author: rv.author || '', media: row ? row.media : {}, predicted: null } : null;
  }
  const b = D.byBook[key];
  if (!b) return null;
  const c = b.cache;
  return { title: c.czTitle || c.title || b.key, alt: c.czTitle && c.title !== c.czTitle ? c.title : '', author: c.author || '',
           media: b.media, predicted: b.est ? bandId(b.mid) : null };
}

/** Opens the sheet for a shelf key or an r: id. want: a word picked already, or title and author of a book not known yet. */
function rvOpen(ref, want = {}) {
  if (!D) return;
  const moved = ref.startsWith('r:') && !D.taste.model.reviews[ref] && shelfId(ref, want.title);
  if (moved) ref = moved.slice(2);
  const id = ref.startsWith('r:') ? ref : 'c:' + ref, rv = D.taste.model.reviews[id] || {}, reader = rvReaderId();
  const draft = rvDraft(id), fresh = draft || want;
  const who = rvBook(id) || (fresh.title && { title: fresh.title, alt: '', author: fresh.author, media: {}, predicted: null });
  if (!who) return;
  const editing = 'score' in rv, ticks = {};
  ['helped', 'hurt', 'removed'].forEach(side => (rv[side] || []).forEach(t => { ticks[t] = side; }));
  RV = { ref, id, reader, want, ...who, editing, score: editing ? rv.score : undefined, was: rv.score, logged: rv.logged, at: rv.at,
         notes: rv.notes || '', noted: !!rv.notes, ticks, added: { ...(rv.added || {}) }, token: '', busy: false, msg: '', err: false,
         sure: false, more: !!want.more, query: '', restored: !!draft };
  if (draft) Object.assign(RV, { score: draft.score, notes: draft.notes, ticks: draft.ticks, added: draft.added });
  if ('score' in want) RV.score = want.score;
  rvRender();
  F('reviewsheet').querySelector('.rvpanel').focus();
}

/** Opens the form for a book by title and author. */
function rvAdd() {
  if (!D) return;
  RV = { ref: RV_NEW, id: RV_NEW, adding: true, reader: rvReaderId(), want: {}, title: '', author: '', busy: false, msg: '', err: false, sure: false };
  rvRender();
  (F('rvtitle') || F('reviewsheet').querySelector('.rvpanel')).focus();
}

const rvGated = () => ACCOUNTS && !RV.reader;

const rvDraftKey = (id, reader) => `${reader} ${id}`;
function rvDrafts() {
  const all = rvKept(RV_DRAFTS);
  return Object.fromEntries(Object.entries(all).filter(([, d]) => Date.now() - d.t < RV_DRAFT_MS));
}
const rvDraftsStore = all => store(RV_DRAFTS, Object.keys(all).length ? JSON.stringify(all) : '');
const rvDraft = id => rvReaderId() && rvDrafts()[rvDraftKey(id, rvReaderId())] || null;
function rvDraftKeep({ id, reader, title, author, score, notes, ticks, added }) {
  rvDraftsStore({ ...rvDrafts(), [rvDraftKey(id, reader)]: { title, author, score, notes, ticks, added, t: Date.now() } });
}
function rvDraftDrop(id, reader) {
  const { [rvDraftKey(id, reader)]: gone, ...rest } = rvDrafts();
  rvDraftsStore(rest);
}

function rvBackKeep(ref, want = {}, reader = null) {
  try { sessionStorage.setItem(RV_BACK, JSON.stringify({ ref, want, reader, t: Date.now() })); } catch {}
}
function rvBackTake() {
  try {
    const text = sessionStorage.getItem(RV_BACK);
    sessionStorage.removeItem(RV_BACK);
    return rvJson(text);
  } catch { return {}; }
}

/** After the sign-in: opens the book the reader left for it. */
function rvResume() {
  if (!D || !Reader.user) return;
  const { ref, want, reader, t } = rvBackTake();
  if (!ref || RV || Date.now() - t > RV_BACK_MS || (reader && reader !== Reader.user.id)) return;
  if (ref === RV_NEW) rvAdd(); else rvOpen(ref, want);
}

function rvClose() {
  RV = null;
  const el = F('reviewsheet');
  el.hidden = true;
  el.innerHTML = '';
  document.body.classList.remove('rv-open');
  volumeRefocus();
}

function rvCompare() {
  if (!RV.score || !RV.predicted) return '';
  const d = RV_RANK[RV.score] - RV_RANK[RV.predicted];
  return d ? `${d > 0 ? 'Lepší' : 'Horší'} než odhad.` : 'Stejně jako odhad.';
}

// rvEntry keeps `logged` and `at` only while the word is the one the review was saved with.
function rvKeepNote() {
  if (!RV.editing || RV.score === RV.was) {
    return RV.logged != null ? `Když necháte ${rvWord(RV.was).label}, zůstane i původní známka ${rvLogged(RV.logged)}. Nové hodnocení ji nahradí a dostane dnešní datum.` : '';
  }
  return RV.logged != null ? `Nové hodnocení nahradí původní známku ${rvLogged(RV.logged)} a dostane dnešní datum.`
    : 'Nové hodnocení dostane dnešní datum.';
}

function rvMarked() {
  const n = side => Object.values(RV.ticks).filter(v => v === side).length;
  const h = n('helped'), u = n('hurt'), r = n('removed'), a = Object.keys(RV.added).length;
  return [h && 'pomohlo ' + h, u && 'uškodilo ' + u, a && 'přidáno ' + a, r && 'v knize není ' + r].filter(Boolean).join(' · ')
    || 'Co pomohlo a co uškodilo. Zpřesní to vaše tipy.';
}

function rvWords() {
  const pred = RV.predicted && rvWord(RV.predicted), keep = rvKeepNote();
  const buttons = RV_SCORES.map(([id]) => rvWord(id)).map(({ id, label, meaning, tone }) =>
    `<button type="button" class="rvword ${tone}" data-rv-score="${id}" aria-pressed="${RV.score !== undefined && (RV.score || '') === id}">
      <span class="dot" aria-hidden="true"></span><b>${label}</b><span>${meaning}</span></button>`).join('');
  return `<div class="rvh"><h2 id="rvhow">Jaká byla?</h2>${pred
      ? `<span class="rvpred ${pred.tone}"><span class="dot" aria-hidden="true"></span>Odhad <b>${pred.label}</b></span>` : ''}</div>
    <div class="rvwords" role="group" aria-labelledby="rvhow">${buttons}</div>
    ${rvCompare() ? `<p class="rvnote">${rvCompare()}</p>` : ''}
    ${keep ? `<p class="rvkeep${RV.score === RV.was ? '' : ' warn'}">${esc(keep)}</p>` : ''}`;
}

function rvMarkerRows() {
  const { model, fit } = D.taste, m = model.taste[RV.id] || {};
  const ids = [...new Set([...Object.keys(m), ...Object.keys(RV.added)])].filter(t => model.byId[t]);
  const strength = t => Math.max(m[t] || 0, RV.added[t] || 0);
  const effect = t => tasteStops(model, t) ? null : ((fit && fit.w[t]) || 0) * tasteValue(model, t, strength(t));
  const rank = t => effect(t) == null ? Infinity : Math.abs(effect(t));
  return ids.sort((a, b) => rank(b) - rank(a)).map(t => {
    const mk = model.byId[t], fx = effect(t), own = t in RV.added && !(t in m), tick = RV.ticks[t] || '';
    const pts = fx == null ? '<span class="v costs">blokuje</span>'
      : Math.round(fx) ? `<span class="v ${fx < 0 ? 'costs' : 'earns'}">${fx < 0 ? '−' : '+'}${Math.abs(Math.round(fx))}</span>` : '<span class="v">0</span>';
    const meta = [`${strength(t)}/3 · ${RV_STRENGTH[strength(t) - 1]}`, own && 'přidáno vámi', tick === 'removed' && 'v knize není'];
    const btn = (side, cls, label, icon) =>
      `<button type="button" class="${cls}" data-rv-tick="${esc(t)}|${side}" aria-pressed="${tick === side}" aria-label="${label}" title="${label}">${icon}</button>`;
    return `<li class="${tick === 'removed' ? 'out' : ''}">${pts}
      <div class="rvmkname"><div>${esc(mk.label)}</div><div class="bk-meta">${meta.filter(Boolean).join(' · ')}</div></div>
      <div class="rvicons" role="group" aria-label="${esc(mk.label)}">${btn('helped', 'up', 'Pomohlo', RV_ICON.up)}${btn('hurt', 'down', 'Uškodilo', RV_ICON.down)}${
        own ? `<button type="button" class="out" data-rv-drop="${esc(t)}" aria-label="${TERM.remove}" title="${TERM.remove}">${RV_ICON.x}</button>`
          : btn('removed', 'out', 'V knize není', RV_ICON.x)}</div></li>`;
  }).join('');
}

function rvSuggestions() {
  const q = plain(RV.query.trim());
  if (!q) return '';
  const { model, fit } = D.taste, have = { ...(model.taste[RV.id] || {}), ...RV.added };
  const hits = model.markers.filter(mk => !(mk.id in have) && plain(mk.label).includes(q))
    .sort((a, b) => byCzech(a.label, b.label)).slice(0, 6);
  if (!hits.length) return `<p class="bk-meta">Žádný rys neodpovídá hledání „${esc(RV.query.trim())}“.</p>`;
  const note = mk => {
    if (tasteStops(model, mk.id)) return `<span class="costs">${ACCOUNTS ? 'Knihy, které ho mají, skrýváte' : 'Blokuje knihy, které ho mají'}</span>`;
    const w = Math.round(((fit && fit.w[mk.id]) || 0) * tasteValue(model, mk.id, 3));
    return w ? `${w > 0 ? 'Přidá až +' : 'Ubere až −'}${Math.abs(w)}` : 'Ve vašich hodnoceních zatím bez vlivu';
  };
  return `<ul class="rvsugg">${hits.map(mk => `<li><div class="rvmkname"><div>${esc(mk.label)}</div>
      <div class="bk-meta">${note(mk)}</div></div>
      <div class="wseg" role="group" aria-label="${esc('Přidat se silou: ' + mk.label)}">${[1, 2, 3].map(s =>
        `<button type="button" data-rv-add="${esc(mk.id)}|${s}" aria-label="Přidat jako ${RV_STRENGTH[s - 1]}">${s}</button>`).join('')}</div></li>`).join('')}</ul>
    <p class="bk-meta">${RV_STRENGTH.map((s, i) => `${i + 1} ${s}`).join(' · ')}</p>`;
}

function rvMarkers() {
  const marked = !!D.taste.model.taste[RV.id];
  return `<p class="rvnote">Body říkají, kolik který rys přidává k odhadu. Označte ty, které pomohly nebo uškodily, ostatní nechte být.</p>
    ${marked ? '' : '<p class="rvnote">Tato kniha zatím nemá určené rysy. Přidejte ty, které má, jinak hodnocení odhad nezpřesní.</p>'}
    <ul class="rvmarks">${rvMarkerRows()}</ul>
    <label class="rvsub" for="rvq">Přidejte rys, který kniha má</label>
    <div class="rvsearch">${RV_ICON.search}<input id="rvq" type="search" autocomplete="off" spellcheck="false"
      placeholder="Hledat rysy, třeba hrdina nebo začátek" value="${esc(RV.query)}"></div>
    <div id="rvsugg">${rvSuggestions()}</div>`;
}

function rvToken() {
  if (ACCOUNTS) return '';
  return recall(RV_TOKEN)
    ? `<p class="bk-meta">Ukládá se do vašeho záznamu na GitHubu pomocí tokenu v tomto prohlížeči · <button type="button" class="linkish" data-rv-forget>Zapomenout token</button></p>`
    : `<label class="rvsub" for="rvtoken">Token pro GitHub</label>
       <input id="rvtoken" type="password" autocomplete="off" spellcheck="false" placeholder="github_pat_…" value="${esc(RV.token)}">
       <p class="bk-meta">Token typu <i lang="en">fine-grained</i> s právem <i lang="en">Contents: read and write</i> pro ${RV_REPO} a s ničím dalším.
       Zůstane v tomto prohlížeči, kde ho může přečíst každá stránka na ${esc(location.hostname)}.</p>`;
}

function rvReviewBody() {
  return `${RV.restored ? `<p class="rvkeep">Vrátili jsme, co se posledně neuložilo. <button type="button" class="linkish" data-rv-discard>Zahodit</button></p>` : ''}
    ${rvWords()}
    <label class="rvsub" for="rvnotes">Poznámka <span class="bk-meta">nepovinná</span></label>
    <textarea id="rvnotes" rows="4" placeholder="Co se povedlo a co ne"${RV.busy ? ' readonly' : ''}>${esc(RV.notes)}</textarea>
    <details class="rvmore"${RV.more ? ' open' : ''}><summary><b>Upřesnit</b><span class="bk-meta">${rvMarked()}</span></summary>${rvMarkers()}</details>
    ${rvToken()}`;
}

/** What stands in place of the ratings while the account loads or when it could not; '' when neither is so. */
function rvWaits() {
  if (!rvKnown) return '<div class="acbody rvgate"><p role="status">Účet se načítá…</p></div>';
  if (Reader.user || !readerFault) return '';
  return `<div class="acbody rvgate"><p class="acmsg" role="status">${esc(readerFault)}</p>
    <button type="button" class="rvbtn" data-rv-retry>Zkusit znovu</button></div>`;
}

const rvSignIn = why => `<div class="acbody rvgate"><p>${why}</p>
  <button type="button" class="rvbtn acgoogle" data-rv-signin>${ACCOUNT_GOOGLE}Přihlásit se přes Google</button>
  <p class="acprivacy"><a href="soukromi.html">Co o vás uložíme a jak to smažete</a></p></div>`;

const rvGate = () => rvWaits()
  || rvSignIn('Hodnocení se ukládá k vašemu účtu, proto se nejdřív přihlaste. Potom se vrátíte sem a můžete psát.');

function rvAddBody() {
  return `<label class="rvsub" for="rvtitle">Název</label>
    <input id="rvtitle" class="rvline" maxlength="300" autocomplete="off" value="${esc(RV.title)}">
    <label class="rvsub" for="rvauthor">Autor</label>
    <input id="rvauthor" class="rvline" maxlength="300" autocomplete="off" value="${esc(RV.author)}">
    <div id="rvfound">${rvFound()}</div>`;
}

const RV_FOUND = 5;
// Shelf books and the reader's own ones that fit what is typed: [{ref, title, author}].
function rvMatches() {
  const title = plain(RV.title.trim()), author = plain(RV.author.trim());
  if (title.length < 2) return [];
  const has = (text, q) => q.split(/\s+/).every(w => text.includes(w));
  return [...D.books.map(b => ({ ref: b.key, title: b.cache.czTitle || b.cache.title || b.key, other: b.cache.title || '', author: b.cache.author || '' })),
          ...D.read.rows.map(r => ({ ref: 'r:' + r.key, title: r.title, other: '', author: r.author }))]
    .map(x => ({ ...x, names: [plain(x.title), plain(x.other)], by: plain(x.author) }))
    .map(x => ({ ...x, exact: x.names.includes(title), starts: x.names.some(n => n.startsWith(title)), fits: has(x.by, author) }))
    // The author can be written in another way here, such as Le Guin and Le Guinová, so an exact title is enough.
    .filter(x => x.exact || (x.fits && x.names.some(n => has(n, title))))
    .sort((a, b) => b.exact - a.exact || b.fits - a.fits || b.starts - a.starts || byCzech(a.title, b.title));
}

function rvFound() {
  const hits = rvMatches().slice(0, RV_FOUND);
  return hits.length ? `<p class="rvsub">Je to některá z těchto?</p><ul class="rvsugg">${hits.map(x =>
    `<li><button type="button" class="rvhit" data-rv-found="${esc(x.ref)}"><b>${esc(x.title)}</b><span class="bk-meta">${esc(x.author)}</span></button></li>`).join('')}</ul>` : '';
}

const RV_ID_MAX = 150;
function rvNewId(title, author) {
  const slug = plain(`${title} ${author}`).replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '');
  return 'r:' + [...slug].slice(0, RV_ID_MAX).join('');
}

function rvAddNext() {
  const title = RV.title.trim(), author = RV.author.trim();
  if (!title || !author) {
    rvSay(title ? 'Napište i autora.' : 'Napište název knihy.', true);
    return F(title ? 'rvauthor' : 'rvtitle').focus();
  }
  const known = rvMatches().filter(x => x.exact), same = known.find(x => x.by === plain(author)), typed = `${title}|${author}`;
  if (known.length && !same && RV.asked !== typed) {
    RV.asked = typed;
    return rvSay('Knihu s tímto názvem už tu máme. Vyberte ji ze seznamu, nebo znovu stiskněte Pokračovat a přidáte jinou.');
  }
  rvOpen(same ? same.ref : rvNewId(title, author), { title, author });
}

function rvFoot() {
  if (rvGated()) return '';
  if (RV.adding) return '<span class="spacer"></span><button type="button" class="rvbtn primary" data-rv-next>Pokračovat</button>';
  const off = RV.busy ? ' disabled' : '';
  if (!RV.editing) return `<span class="spacer"></span><button type="button" class="rvbtn primary" data-rv-save${off}>Uložit hodnocení</button>`;
  return `<button type="button" class="rvbtn danger" data-rv-delete${off}>${RV.sure ? 'Opravdu smazat' : 'Smazat'}</button>
    <span class="spacer"></span><button type="button" class="rvbtn primary" data-rv-save${off}>Uložit</button>`;
}

// Keyboard focus and the scroll position survive a re-render; the selector names the control
// by the data attribute it carries.
function rvFocusKey(el) {
  if (!el || !el.attributes) return null;
  if (el.id) return '#' + CSS.escape(el.id);
  const a = [...el.attributes].find(x => x.name.startsWith('data-rv-'));
  return a ? `[${a.name}="${CSS.escape(a.value)}"]` : null;
}

// The header is drawn once per sheet: redrawing it would reload the cover on every tap.
function rvShell() {
  const { alt } = RV, title = RV.adding ? 'Přidat přečtenou knihu' : RV.title;
  const chips = RV.id.startsWith('r:') && RV.editing ? [!ACCOUNTS && 'Přečteno dřív, než šlo hodnotit na stránce',
    RV.logged != null && 'Původní známka ' + rvLogged(RV.logged)].filter(Boolean) : [];
  return `<div class="rvpanel" data-id="${esc(RV.id)}" role="dialog" aria-modal="true" aria-label="${esc(RV.adding ? title : 'Hodnocení: ' + title)}" tabindex="-1">
    <div class="rvgrab" aria-hidden="true"></div>
    <div class="rvhead">${RV.adding ? '' : `<div class="rvthumb">${cover(RV.media, '')}</div>`}
      <div class="rvwho"><div class="bk-title">${esc(title)}${alt ? ` <span class="bk-alt">(${esc(alt)})</span>` : ''}</div>
        ${RV.adding ? '' : `<div class="bk-author">${esc(RV.author)}</div>`}
        ${chips.length ? `<div class="rvchips">${chips.map(c => `<span>${esc(c)}</span>`).join('')}</div>` : ''}</div>
      <button type="button" class="rvclose" data-rv-close aria-label="${TERM.close}">${RV_ICON.x}</button></div>
    <div class="rvbody"></div><div class="rvfoot"></div></div>`;
}

function rvRender() {
  const el = F('reviewsheet');
  if (!el.querySelector(`.rvpanel[data-id="${CSS.escape(RV.id)}"]`)) el.innerHTML = rvShell();
  const body = el.querySelector('.rvbody'), scroll = body.scrollTop, more = body.querySelector('.rvmore');
  const focus = el.contains(document.activeElement) ? rvFocusKey(document.activeElement) : null;
  if (more) RV.more = more.open;
  body.innerHTML = rvGated() ? rvGate() : RV.adding ? rvAddBody() : rvReviewBody();
  el.querySelector('.rvfoot').innerHTML = (RV.msg ? `<p class="rvmsg${RV.err ? ' err' : ''}" role="status">${esc(RV.msg)}</p>` : '') + rvFoot();
  body.scrollTop = scroll;
  const back = focus && el.querySelector(focus);
  if (back) back.focus({ preventScroll: true });
  el.hidden = false;
  document.body.classList.add('rv-open');
}

function rvSay(msg, err = false) {
  RV.msg = msg;
  RV.err = err;
  rvRender();
}

// Updates the sheet in place: a full render would take the caret out of the notes.
function rvDisarm() {
  if (!RV.sure) return;
  Object.assign(RV, { sure: false, msg: '', err: false });
  const sheet = F('reviewsheet'), msg = sheet.querySelector('.rvmsg');
  sheet.querySelector('[data-rv-delete]').textContent = 'Smazat';
  if (msg) msg.remove();
}

function rvEntry() {
  const side = s => Object.keys(RV.ticks).filter(t => RV.ticks[t] === s).sort();
  // An unchanged word keeps the number an old read was logged with, and the day it was given.
  const same = RV.score === RV.was, logged = same && RV.logged != null ? { logged: RV.logged } : {};
  const at = same ? RV.at : rvToday();
  return { title: RV.title, author: RV.author, score: RV.score, ...logged, notes: RV.notes.trim(), ...(at ? { at } : {}),
           helped: side('helped'), hurt: side('hurt'), removed: side('removed'),
           added: Object.fromEntries(Object.entries(RV.added).sort()) };
}

const rvDecode = b64 => new TextDecoder().decode(Uint8Array.from(atob(b64.replace(/\s/g, '')), c => c.charCodeAt(0)));
function rvEncode(text) {
  const bytes = new TextEncoder().encode(text);
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

function rvRefusal(status) {
  if (status === 401) return 'GitHub token odmítl (401): je v něm překlep, vypršel, nebo byl zrušen.';
  if (status === 403 || status === 404) return `Token nemůže zapisovat do ${RV_REPO} (${status}): potřebuje pro něj právo zapisovat obsah (Contents).`;
  return `GitHub vrátil chybu ${status}, nic se neuložilo.`;
}

// Read-modify-write of the whole file: a 409 means another save landed between the read and the
// write, so the read is repeated rather than overwriting that save. without: ids to delete as well.
async function rvCommit(token, id, entry, message, without = []) {
  const url = `https://api.github.com/repos/${RV_REPO}/contents/${RV_PATH}`;
  const headers = { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' };
  for (let attempt = 0; attempt < 3; attempt++) {
    const got = await fetch(`${url}?ref=${RV_BRANCH}&t=${Date.now()}`, { headers, cache: 'no-store' });
    if (!got.ok && got.status !== 404) throw new Error(rvRefusal(got.status));
    const file = got.ok ? await got.json() : null;
    const doc = file ? JSON.parse(rvDecode(file.content)) : { schema: 1, reviews: {} };
    doc.reviews = doc.reviews || {};
    if (entry) doc.reviews[id] = entry; else delete doc.reviews[id];
    without.forEach(old => { delete doc.reviews[old]; });
    const body = { message, branch: RV_BRANCH, content: rvEncode(JSON.stringify(doc, null, 1) + '\n') };
    if (file) body.sha = file.sha;
    const put = await fetch(url, { method: 'PUT', headers, body: JSON.stringify(body) });
    if (put.ok) return;
    if (put.status !== 409) throw new Error(rvRefusal(put.status));
  }
  throw new Error('Mezitím se ukládaly jiné změny, takže se nic neuložilo. Zkuste to znovu.');
}

const RV_SIDES = ['helped', 'hurt', 'removed'];
const rvWritten = rv => !!rv.notes || RV_SIDES.some(side => (rv[side] || []).length) || Object.keys(rv.added || {}).length > 0;

/** Whether `rv` holds all that the reader wrote in `old`, except for its word. */
const rvHolds = (rv, old) => (!old.notes || old.notes === rv.notes) && RV_SIDES.every(side => (old[side] || []).every(t => (rv[side] || []).includes(t)))
  && Object.entries(old.added || {}).every(([t, s]) => (rv.added || {})[t] === s);

/** Saves to the account of this reader; null deletes. Resolves once the server confirmed it. */
async function rvStore(id, entry, reader = rvReaderId()) {
  // store.js compares the readers only when one is known at the call, which is not so while an account loads.
  await readerRun(() => {});
  readerNeeded();
  if (Reader.user.id !== reader) throw new Error('Mezitím se přihlásil někdo jiný, nic se neuložilo.');
  const old = D?.moved?.[id] || [], seen = old.length ? D.taste.model.reviews[id] : null;
  // An older rating with notes the reader was never shown stays stored.
  const replaced = old.filter(was => rvHolds(seen, D.given[was]));
  // The old ids go first here, or the rating would come back from one of them.
  if (!entry) for (const was of old) await readerSaveReview(was, null);
  if (entry || !old.length || id in Reader.reviews) await readerSaveReview(id, entry);
  rvDraftDrop(id, reader);
  if (!entry) return;
  document.dispatchEvent(new CustomEvent('review-saved', { detail: { id, entry } }));
  try {
    for (const was of replaced) if (Reader.user && Reader.user.id === reader) await readerSaveReview(was, null);
  } catch {
    // The rating is saved and wins over the old one, which the next change deletes.
  }
}

async function rvSave(remove) {
  if (!remove && RV.score === undefined) return rvSay(RV_PICK, true);
  const token = ACCOUNTS ? '' : recall(RV_TOKEN) || RV.token.trim();
  if (!ACCOUNTS && !token) { rvSay('Pro uložení vložte níže token pro GitHub.', true); return F('rvtoken').focus(); }
  const at = RV, entry = remove ? null : rvEntry(), title = at.title, without = remove ? D.moved[at.id] || [] : [];
  at.busy = true;
  rvSay(remove ? 'Maže se…' : 'Ukládá se…');
  try {
    if (ACCOUNTS) await rvStore(at.id, entry, at.reader);
    else await rvCommit(token, at.id, entry, `${remove ? 'Review deleted' : 'Review'}: ${title}`, without);
  } catch (e) {
    at.busy = false;
    if (ACCOUNTS) {
      if (!remove) rvDraftKeep(at);
      if (e.signIn) rvBackKeep(at.ref, { title, author: at.author }, at.reader);
      if (RV === at) rvSay(e.signIn && !remove ? 'Pro uložení se přihlaste. Co jste napsali, vám po přihlášení vrátíme.' : e.message, true);
      else rvToast(e.message);
      return;
    }
    const refused = /\(401\)/.test(e.message);
    if (refused) store(RV_TOKEN, '');
    if (RV === at) {
      rvSay(e instanceof TypeError ? 'GitHub neodpovídá, nic se neuložilo.' : e.message, true);
      if (refused) F('rvtoken').focus();
    }
    return;
  }
  // An account's reviews are on the page already: rvReader heard of the change.
  if (!ACCOUNTS) rvCommitted(token, at.id, entry, without);
  if (RV === at) rvClose();
  rvToast(remove ? `Hodnocení knihy ${title} je smazané.`
    : `Hodnocení knihy ${title} je uložené. Najdete ji mezi přečtenými${ACCOUNTS ? '' : ', na webu se změna projeví za pár minut'}.`);
}

function rvCommitted(token, id, entry, without = []) {
  store(RV_TOKEN, token);
  store(RV_PENDING, JSON.stringify({ ...rvPending(), ...Object.fromEntries([id, ...without].map(i => [i, { e: i === id ? entry : null, t: Date.now() }])) }));
  const reviews = D.given;
  if (entry) reviews[id] = entry; else delete reviews[id];
  without.forEach(old => { delete reviews[old]; });
  readFill(reviews);
  render();
}

// Every change of the account arrives here, also a save made on this page and a sign-in in another tab.
function rvReader() {
  const waited = !rvKnown;
  rvKnown = true;
  if (!D) return;
  if (RV && RV.reader && Reader.user && Reader.user.id !== RV.reader) rvClose();
  const changed = D.given !== Reader.reviews || D.taste.model.hidden !== tasteHidden();
  if (changed) { readFill(Reader.reviews); fillAccess(); }
  if (changed && SORTS[state.view]) viewFacets();
  if (!rvRoundPatch() && (changed || waited || state.view === 'read')) render();
  volumesPlanned();
  if (RV && rvGated()) {
    if (!Reader.user) rvRender();
    else if (RV.adding) rvAdd();
    else rvOpen(RV.ref, RV.want);
  }
  rvResume();
}
// config.js, which sets ACCOUNTS, loads after this file.
document.addEventListener('app-start', () => {
  if (recall(RV_DRAFTS)) rvDraftsStore(rvDrafts());
  if (ACCOUNTS) readerOn(rvReader);
});

function rvToast(text) {
  let el = F('rvtoast');
  if (!el) {
    document.body.insertAdjacentHTML('beforeend', '<div class="rvtoast" id="rvtoast" role="status" hidden></div>');
    el = F('rvtoast');
  }
  el.textContent = text;
  el.hidden = false;
  clearTimeout(rvToast.timer);
  rvToast.timer = setTimeout(() => { el.hidden = true; }, 6000);
}

document.addEventListener('click', e => {
  const open = e.target.closest('[data-review]');
  // Keyboard focus can still reach the cards behind an open sheet.
  if (open) { if (!RV) rvOpen(open.dataset.review, { ...volumeWant(open), more: 'reviewMore' in open.dataset }); return; }
  if (!RV) return;
  const sheet = F('reviewsheet');
  if (e.target === sheet || e.target.closest('[data-rv-close]')) { if (!RV.busy) rvClose(); return; }
  if (RV.busy) return;
  if (e.target.closest('[data-rv-discard]')) {
    const { ref, id, reader, want } = RV;
    rvDraftDrop(id, reader);
    // Closed first: rvOpen leaves an open sheet as it is when it cannot name the book.
    rvClose();
    rvOpen(ref, want);
    return;
  }
  if (e.target.closest('[data-rv-next]')) { rvAddNext(); return; }
  const found = e.target.closest('[data-rv-found]');
  if (found) { rvOpen(found.dataset.rvFound); return; }
  if (e.target.closest('[data-rv-score], [data-rv-tick], [data-rv-drop], [data-rv-add]')) rvDisarm();
  const score = e.target.closest('[data-rv-score]');
  if (score) { RV.score = score.dataset.rvScore || null; RV.msg = ''; rvRender(); return; }
  const tick = e.target.closest('[data-rv-tick]');
  if (tick) {
    const [t, side] = tick.dataset.rvTick.split('|');
    if (RV.ticks[t] === side) delete RV.ticks[t]; else RV.ticks[t] = side;
    rvRender();
    return;
  }
  const drop = e.target.closest('[data-rv-drop]');
  if (drop) { delete RV.added[drop.dataset.rvDrop]; delete RV.ticks[drop.dataset.rvDrop]; rvRender(); return; }
  const add = e.target.closest('[data-rv-add]');
  if (add) {
    const [t, s] = add.dataset.rvAdd.split('|');
    RV.added[t] = +s;
    RV.query = '';
    rvRender();
    F('rvq').focus({ preventScroll: true });
    return;
  }
  if (e.target.closest('[data-rv-forget]')) { store(RV_TOKEN, ''); rvRender(); return; }
  if (e.target.closest('[data-rv-save]')) rvSave(false);
  else if (e.target.closest('[data-rv-delete]')) {
    const book = RV.id.startsWith('r:'), shown = D.taste.model.reviews[RV.id] || {};
    const unseen = (D.moved[RV.id] || []).some(was => !rvHolds(shown, D.given[was]));
    // An old read's notes, and any note in an account, exist nowhere else.
    if ((book || (ACCOUNTS && (RV.noted || unseen))) && !RV.sure) {
      RV.sure = true;
      rvSay(`Smazáním zmizí ${book ? 'kniha i její poznámky' : unseen ? 'hodnocení i poznámky, také starší, které tu nejsou vidět,' : 'hodnocení i poznámka'} z vašeho záznamu. Potvrďte tlačítkem Opravdu smazat.`, true);
    } else rvSave(true);
  }
});

document.addEventListener('input', e => {
  if (!RV) return;
  if (e.target.id === 'rvnotes') {
    RV.notes = e.target.value;
    rvDisarm();
  } else if (e.target.id === 'rvtoken') RV.token = e.target.value;
  else if (e.target.id === 'rvtitle' || e.target.id === 'rvauthor') {
    RV[e.target.id.slice(2)] = e.target.value;
    F('rvfound').innerHTML = rvFound();
  } else if (e.target.id === 'rvq') { RV.query = e.target.value; F('rvsugg').innerHTML = rvSuggestions(); }
});

document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && RV) { e.stopImmediatePropagation(); if (!RV.busy) rvClose(); }
  if (e.key === 'Enter' && RV && ['rvtitle', 'rvauthor'].includes(e.target.id)) rvAddNext();
}, true);

// The first round: widely held books of every genre, one tap a word. ROUND.on once the reader opened it by hand,
// ROUND.keys once the books are chosen, so that a rated one stays in its place.
const RV_ROUND = 'bookshelf.rvround', RV_ROUND_GOAL = 5, RV_ROUND_STEP = 8;
let ROUND = null;

const rvRoundWho = () => rvReaderId() || '-';
const rvScored = () => D.taste.scored.filter(r => r.score != null).length;
/** How many of the scored books count for the tips. */
const rvRated = () => D.taste.fit ? D.taste.fit.n : 0;

function rvRoundNow() {
  const who = rvRoundWho();
  if (!ROUND || ROUND.who !== who) ROUND = { who, on: false, keys: null, shown: RV_ROUND_STEP, busy: new Set(), failed: false };
  // Once shown it stays until the reader ends it, also past the fifth book.
  ROUND.on ||= rvRated() < RV_ROUND_GOAL && recall(RV_ROUND) !== who;
  return ROUND;
}

// The genres take turns, each from its most widely held book down. Of a series only the first volume counts.
function rvRoundPick(popular) {
  const first = b => !D.seriesOf[b.key] || D.series[D.seriesOf[b.key]].members[0].key === b.key;
  return byTurns(D.books.filter(b => popular[b.key] && first(b) && !pageReview(b) && !tasteLeftOut(D.taste.model, 'c:' + b.key))
    .sort((a, b) => popular[b.key] - popular[a.key])).map(b => b.key);
}

/** The books on the page. One that stopped counting since, for a topic hidden meanwhile, leaves unless it is rated. */
function rvRoundKeys(round) {
  round.keys = round.keys.filter(key => pageReview(D.byBook[key]) || !tasteLeftOut(D.taste.model, 'c:' + key));
  return round.keys.slice(0, round.shown);
}

function rvRoundLoad(round) {
  round.failed = false;
  dataFile('popular.json').then(popular => { round.keys = rvRoundPick(popular); }, () => { round.failed = true; })
    .then(() => { if (ROUND === round && state.view === 'read') render(); });
}

const rvBars = n => Array.from({ length: RV_ROUND_GOAL }, (_, i) => `<span class="${i < n ? 'on' : ''}"></span>`).join('');

function rvProgress() {
  const n = rvRated(), scored = rvScored(), of = `${num(n)} z ${RV_ROUND_GOAL}`;
  const less = scored > n ? `Ohodnoceno ${num(scored)}, pro tipy zatím počítáme ${num(n)}` : '';
  if (n <= RV_ROUND_GOAL && less) return `<div class="rvprogress less">${rvBars(n)}<b aria-hidden="true">${of}</b><p>${less}</p></div>`;
  return n > RV_ROUND_GOAL ? `<div class="rvprogress"><b>${less || `Ohodnoceno: ${num(n)}`}</b></div>`
    : `<div class="rvprogress" role="img" aria-label="Ohodnoceno ${of}">${rvBars(n)}<b>${of}</b></div>`;
}

function rvRoundBook(key) {
  const { title, author, media } = rvBook('c:' + key), rv = pageReview(D.byBook[key]);
  return `<li data-rv-book="${esc(key)}">${cover(media, title)}<div><b class="rvname">${esc(title)}</b><span class="bk-author">${esc(author)}</span>
    <div class="rvquick" role="group" aria-label="${esc('Hodnocení: ' + title)}">${RV_SCORES.filter(([id]) => id).map(([id]) =>
      `<button type="button" data-rv-quick="${esc(key)}|${id}" aria-pressed="${!!rv && rv.score === id}">${SCORE_CS[id]}</button>`).join('')}</div>
    <div data-rv-why="${esc(key)}">${rvRoundWhy(key)}</div></div></li>`;
}

const rvRoundWhy = key => (pageReview(D.byBook[key]) || {}).score ? countNote('c:' + key, key) : '';

function rvRoundActs(round) {
  const done = rvRated() >= RV_ROUND_GOAL;
  return `${round.keys && round.keys.length > round.shown ? '<button type="button" class="rvbtn" data-rv-more>Další knihy</button>' : ''}
    <button type="button" class="rvbtn" data-rv-new>Přidat jinou knihu</button>
    <button type="button" class="rvbtn${done ? ' primary' : ''}" data-rv-skip>${done ? 'Hotovo, ukázat tipy' : 'Přeskočit, ukázat oblíbené knihy'}</button>`;
}

function rvRoundHtml() {
  const round = rvRoundNow();
  if (!round.on) return '';
  if (!round.keys && !round.failed) rvRoundLoad(round);
  const books = round.failed ? '<p class="err">Knihy se nepodařilo načíst. <button type="button" class="linkish" data-rv-more>Zkusit znovu</button></p>'
    : !round.keys ? '<p role="status">Knihy se načítají…</p>'
      : `<ul>${rvRoundKeys(round).map(rvRoundBook).join('')}</ul>`;
  return `<section class="rvround" id="rvround" aria-labelledby="rvroundh"><h2 id="rvroundh">Co už jste četli?</h2>
    <p>Ohodnoťte aspoň pět knih a tipy začnou být podle vás.${Reader.user ? '' : ' K uložení se přihlásíte účtem Google.'}</p>
    ${rvProgress()}${books}<div class="rvacts">${rvRoundActs(round)}</div></section>`;
}

// After a rating only what it changed is drawn, so the covers do not blink and the focus stays. False when the
// round is not on the page.
function rvRoundPatch() {
  const el = F('rvround');
  if (!el || !Reader.user || !ROUND || ROUND.who !== rvRoundWho()) return false;
  el.querySelector('.rvprogress').outerHTML = rvProgress();
  if (ROUND.keys) {
    const keys = rvRoundKeys(ROUND), there = [...el.querySelectorAll('[data-rv-book]')];
    there.filter(li => !keys.includes(li.dataset.rvBook)).forEach(li => li.remove());
    const more = keys.filter(key => !there.some(li => li.dataset.rvBook === key));
    if (more.length) el.querySelector('ul')?.insertAdjacentHTML('beforeend', more.map(rvRoundBook).join(''));
  }
  el.querySelectorAll('[data-rv-why]').forEach(box => { box.innerHTML = rvRoundWhy(box.dataset.rvWhy); });
  el.querySelectorAll('[data-rv-quick]').forEach(b => {
    const [key, score] = b.dataset.rvQuick.split('|'), rv = pageReview(D.byBook[key]);
    b.setAttribute('aria-pressed', String(!!rv && rv.score === score));
  });
  el.querySelector('.rvacts').innerHTML = rvRoundActs(ROUND);
  F('rvown').innerHTML = readList();
  markClips([F('rvown')]);
  cardsDrawn(F('rvown'));
  return true;
}

/** Shows the first round, also to a reader who skipped it. */
function rvRoundOpen() {
  rvRoundNow().on = true;
  scrollTo(0, 0);
  setView('read');
}

function rvRoundEnd() {
  store(RV_ROUND, rvRoundWho());
  ROUND = null;
  scrollTo(0, 0);
  setView('candidates');
}

// A second tap on the word takes it back; what the reader wrote about the book is never deleted by a tap.
async function rvQuick(key, score) {
  if (!Reader.user) return rvOpen(key, { score });
  const id = 'c:' + key, round = ROUND, had = D.taste.model.reviews[id] || {}, { logged, withdrawn, ...kept } = had;
  if (round.busy.has(id)) return;
  const same = had.score === score && !withdrawn;
  const more = [had, ...(D.moved[id] || []).map(was => D.given[was])].some(rvWritten);
  if (rvDraft(id) || (same && more)) return rvOpen(key, { score });
  const { title, author } = rvBook(id), reader = Reader.user.id;
  round.busy.add(id);
  try {
    await rvStore(id, same ? null : { notes: '', helped: [], hurt: [], removed: [], added: {}, ...kept, title, author, score, at: rvToday() });
  } catch (e) {
    if (e.signIn) rvBackKeep(key, { score }, reader);
    rvToast(e.message);
  } finally {
    round.busy.delete(id);
  }
}

/** The head of the reader's own books: ways to add one, and how many the filters hide. */
function rvListHead(total, hidden) {
  const round = ROUND && ROUND.on;
  const acts = round ? '' : `<div class="rvacts"><button type="button" class="rvbtn primary" data-rv-new>Přidat přečtenou knihu</button>
    <button type="button" class="rvbtn" data-rv-round>Ohodnotit oblíbené knihy</button></div>`;
  return `${round && total ? '<h2 class="grouphead">Vaše přečtené knihy</h2>' : ''}${acts}
    ${total || round ? '' : '<p class="empty">Zatím tu nemáte žádnou knihu.</p>'}
    ${hidden ? `<p class="rvhidden">Filtry skrývají další knihy: ${num(hidden)}. <button type="button" class="linkish" data-rv-showall>Zobrazit všechny</button></p>` : ''}`;
}

function rvShowAll() {
  F('q').value = '';
  fsReset();
  const least = F('minscore');
  if (least) least.value = '0';
  render();
  saveView();
}

document.addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  const { rvQuick: tap } = b.dataset, is = name => b.hasAttribute('data-rv-' + name);
  // Only these two are in the sheet; the others stand behind it, where the keyboard can still reach them.
  if (RV && !is('retry') && !is('signin')) return;
  if (tap) rvQuick(...tap.split('|'));
  else if (is('new')) rvAdd();
  else if (is('round')) rvRoundOpen();
  else if (is('skip')) rvRoundEnd();
  else if (is('more')) { if (ROUND.keys) ROUND.shown += RV_ROUND_STEP; else rvRoundLoad(ROUND); render(); }
  else if (is('showall')) rvShowAll();
  else if (is('retry')) { rvKnown = false; if (RV) rvRender(); if (['read', 'candidates'].includes(state.view)) render(); accountAct('retry'); }
  else if (is('signin')) { if (RV) rvBackKeep(RV.ref, RV.want); accountAct('in'); }
});
