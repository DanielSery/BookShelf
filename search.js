// The one search field: the list under it says what a word can mean, and the reader chooses.
const SEARCH_LEAST = 2, SEARCH_SHOWN = 5;
// at: the marked entry, -1 for none; group: the group of tags open in the list; rows: the entries drawn, in order.
const SEARCH = { open: false, at: -1, group: '', rows: [], made: [], index: null };

const TAG_GROUPS = () => [['themes', 'Hlavní témata'], ...MAP_GROUPS, ['spoilers', 'Prozrazuje děj']];
const searchFold = text => ' ' + plain(text).replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

/** Everything the list can offer in the open view: terms with the number of their books, then the books and series by name. */
function searchIndex() {
  const read = state.view === 'read', made = [D, D.read, D.taste && D.taste.fit, read];
  if (SEARCH.index && made.every((x, i) => x === SEARCH.made[i])) return SEARCH.index;
  const rows = read ? [...D.read.rows.map(r => ['r:' + r.key, r]), ...D.books.filter(pageReview).map(b => ['c:' + b.key, b])]
    : D.books.map(b => ['c:' + b.key, b]);
  const n = new Map();
  rows.forEach(([id, b]) => {
    const own = [b.genre && 'g:' + b.genre, ...b.tags.map(t => 't:' + t), ...authorsOf(b).map(a => 'a:' + a),
      ...Object.keys(D.profiles[id] || {}).filter(t => D.profileTags[t] && !D.profileTags[t].theme).map(t => 'p:' + t)];
    // A blocked book is not counted, but its terms are still offered.
    new Set(own.filter(Boolean)).forEach(t => n.set(t, (n.get(t) || 0) + (b.blocked ? 0 : 1)));
  });
  const terms = [...n].map(([t, count]) => ({ t, label: termLabel(t), n: count })).filter(e => e.label)
    .map(e => ({ ...e, group: tagGroupOf(e.t), hay: searchFold(e.label) }));
  const names = [
    ...D.books.map(b => ({ page: b.key, label: b.cache.czTitle || b.cache.title || b.key, note: b.cache.author, also: b.cache.title })),
    ...Object.entries(D.series).map(([id, s]) => ({ t: 'k:s:' + id, label: s.name, note: 'série', also: s.nameEn })),
    ...Object.entries(D.readSeries).filter(([id]) => !D.series[id]).map(([id, s]) => ({ t: 'k:rs:' + id, label: s.name, note: 'přečtená série', also: s.nameEn })),
    ...D.read.rows.map(r => ({ t: 'k:r:' + r.key, label: r.title, note: [r.author, TERM.read].filter(Boolean).join(' · ') })),
  ].map(e => ({ ...e, hay: searchFold(e.label) + (e.also && e.also !== e.label ? ' /' + searchFold(e.also) : '') }));
  const kind = which => terms.filter(e => which === e.t[0]), themes = Object.keys(TAGS), place = e => themes.indexOf(e.t.slice(2));
  SEARCH.made = made;
  SEARCH.index = { genres: kind('g').sort((a, b) => b.n - a.n), tags: [...kind('t').sort((a, b) => place(a) - place(b)), ...kind('p').sort((a, b) => byCzech(a.label, b.label))], authors: kind('a'), names };
  return SEARCH.index;
}

const tagGroupOf = t => t[0] === 't' ? 'themes' : t[0] !== 'p' ? '' : D.profileTags[t.slice(2)].spoiler ? 'spoilers' : D.profileTags[t.slice(2)].group;

/** What the list shows for a text: [{ title, rows }]. A row has t (a term), page (a book), opens (a group of tags), back or retry. */
function searchGroups(text) {
  const I = searchIndex(), q = searchFold(text).trim(), free = list => list.filter(e => !chosen(e.t));
  if (!text.trim()) {
    if (SEARCH.group) {
      return [{ title: TAG_GROUPS().find(([id]) => id === SEARCH.group)[1],
        rows: [{ back: true, label: 'Zpět na všechny žánry a štítky' }, ...free(I.tags.filter(e => e.group === SEARCH.group))] }];
    }
    const groups = TAG_GROUPS().map(([id, label]) => ({ opens: id, label, n: I.tags.filter(e => e.group === id).length })).filter(g => g.n);
    return [{ title: 'Žánr', rows: free(I.genres) }, { title: 'Štítek', rows: groups }].filter(g => g.rows.length);
  }
  if (q.length < SEARCH_LEAST) return [];
  const words = q.split(' ').map(w => ' ' + w), starts = e => e.hay.startsWith(' ' + q);
  const best = (list, order) => list.filter(e => words.every(w => e.hay.includes(w)) && !(e.t && chosen(e.t)))
    .sort((a, b) => starts(b) - starts(a) || order(a, b) || byCzech(a.label, b.label)).slice(0, SEARCH_SHOWN);
  const short = (a, b) => a.label.length - b.label.length, common = (a, b) => b.n - a.n;
  const said = `Hledat „${text.trim()}“ v popisech`;
  const texts = searchTexts === 'failed' ? { retry: true, label: 'Popisy knih se nepodařilo načíst. Zkusit znovu' }
    : { t: 'd:' + text.trim(), label: said, note: searchTexts === 'ready' ? '' : 'popisy se ještě načítají' };
  return [{ title: 'Žánr', rows: best(I.genres, short) }, { title: 'Štítek', rows: best(I.tags.filter(e => e.group !== 'spoilers'), short) },
    { title: 'Autor', rows: best(I.authors, common) }, { title: 'Kniha', rows: best(I.names, short) }, { title: 'Popis', rows: [texts] }]
    .filter(g => g.rows.length);
}

function searchRowHtml(row, i) {
  const note = row.opens ? plural(row.n, 'štítek', 'štítky', 'štítků') : row.n != null ? plural(row.n, ...TERM.book) : row.note;
  return `<div class="qrow${row.back ? ' back' : ''}" role="option" id="qrow${i}" data-row="${i}" aria-selected="${i === SEARCH.at}"><span>${esc(row.label)}</span>${
    note ? `<span class="qnote">${esc(note)}</span>` : ''}</div>`;
}

/** Draws the list again when it is open. */
function searchDraw() {
  if (!SEARCH.open) return;
  const q = F('q'), list = F('qlist'), groups = D ? searchGroups(q.value) : [];
  SEARCH.rows = groups.flatMap(g => g.rows);
  SEARCH.at = Math.min(SEARCH.at, SEARCH.rows.length - 1);
  let i = 0;
  list.innerHTML = groups.map((g, k) => `<div role="group" aria-labelledby="qhead${k}"><div class="qhead" id="qhead${k}">${esc(g.title)}</div>${
    g.rows.map(row => searchRowHtml(row, i++)).join('')}</div>`).join('');
  list.hidden = !groups.length;
  F('qhint').textContent = !D ? 'Načítá se…' : groups.length ? '' : 'Napište aspoň dvě písmena.';
  q.setAttribute('aria-expanded', String(!list.hidden));
  searchMark(SEARCH.at);
}

function searchMark(at) {
  SEARCH.at = at;
  F('qlist').querySelectorAll('[data-row]').forEach((el, i) => el.setAttribute('aria-selected', String(i === at)));
  if (at < 0) return F('q').removeAttribute('aria-activedescendant');
  F('q').setAttribute('aria-activedescendant', 'qrow' + at);
  F('qrow' + at).scrollIntoView({ block: 'nearest' });
}

function searchOpen() {
  if (!SEARCH.open) Object.assign(SEARCH, { open: true, at: -1, group: '' });
  searchTold = false;
  loadSearch();
  searchDraw();
}

function searchClose() {
  if (!SEARCH.open) return;
  SEARCH.open = false;
  F('qlist').hidden = true;
  F('q').setAttribute('aria-expanded', 'false');
  F('q').removeAttribute('aria-activedescendant');
}

const searchSay = text => { F('qsay').textContent = text; };

/** Gives the field the focus without opening the list, or on a phone what is around it, as the field would open the keyboard. */
function searchFocus() {
  if (PHONE.matches) return F('fsheet').focus({ preventScroll: true });
  F('q').focus({ preventScroll: true });
  searchClose();
}

/** The view that has the card of a map id: the open one, when it can. */
function searchView(mapId) {
  const at = mapId.indexOf(':'), id = mapId.slice(at + 1);
  const vols = mapId.slice(0, at) === 's' ? D.series[id].members.map(m => m.book) : [];
  const read = !vols.length || !!D.readSeries[id] || vols.some(pageReview);
  if (state.view === 'read' && read) return 'read';
  return vols.some(b => !pageReview(b)) ? 'candidates' : 'read';
}

function searchChoose(row, byKey = false) {
  if (row.opens || row.back) {
    SEARCH.group = row.opens || '';
    SEARCH.at = byKey ? (row.opens ? 1 : 0) : -1;
    searchDraw();
    F('qlist').scrollTop = 0;
    return;
  }
  if (row.retry) return loadSearch();
  F('q').value = '';
  if (row.page) return searchPage(row.page);
  addTerm(row.t);
  const view = row.t[0] === 'k' ? searchView(row.t.slice(2)) : state.view;
  fsOpen(false, () => {
    if (view === state.view) render();
    else setView(view);
    saveView();
    const chip = [...F('terms').querySelectorAll('.termname')].find(x => x.dataset.termMode === row.t);
    if (PHONE.matches) chip?.focus({ preventScroll: true });
    chip?.closest('.term').scrollIntoView({ block: 'nearest', inline: 'nearest' });
    searchSay(`Přidáno: ${termLabel(row.t)}. Nalezeno: ${F('count').textContent}`);
  });
  searchClose();
}

function searchPage(key) {
  const page = DETAIL_AT + encodeURIComponent(key);
  if (!fsShown) {
    searchClose();
    render();
    detailKeep();
    location.hash = page;
    return;
  }
  // The book takes the entry of the history the screen has, so that one step back from it is the list.
  fsHide();
  location.replace(page);
}

/** After a key press in the field. True when the list of books is covered and can wait. */
function searchTyped() {
  Object.assign(SEARCH, { at: -1, group: '' });
  if (PHONE.matches && !fsShown) fsOpen(true);
  if (!SEARCH.open) searchOpen();
  if (!fsShown) return false;
  searchDraw();
  return true;
}

function searchKey(e) {
  if (e.isComposing) return;
  const { key } = e, q = F('q');
  if (key === 'ArrowDown' || key === 'ArrowUp') {
    e.preventDefault();
    if (!SEARCH.open) return PHONE.matches ? fsOpen(true) : searchOpen();
    const n = SEARCH.rows.length + 1;
    searchMark((SEARCH.at + 1 + (key === 'ArrowDown' ? 1 : n - 1)) % n - 1);
  } else if (key === 'Enter') {
    e.preventDefault();
    if (SEARCH.open && SEARCH.at >= 0) return searchChoose(SEARCH.rows[SEARCH.at], true);
    // A choice made just before still waits for the screen to close.
    if (fsLeaving) return;
    const covered = !!fsShown;
    fsOpen(false, () => {
      if (covered && D) render();
      searchSay(`Nalezeno: ${F('count').textContent}`);
    });
    searchClose();
    if (textsWanted()) loadSearch();
  } else if (key === 'Escape' && SEARCH.open && !fsShown) {
    // The browser would empty the field too.
    e.preventDefault();
    e.stopPropagation();
    searchClose();
  } else if (key === 'Backspace' && !e.repeat && !q.value && state.terms.length) {
    e.preventDefault();
    const last = state.terms.at(-1).at(-1), name = termText(last);
    dropTerm(last);
    render();
    saveView();
    searchSay(`Odebráno: ${name}. Nalezeno: ${F('count').textContent}`);
  }
}

F('q').addEventListener('focus', () => { if (!PHONE.matches) searchOpen(); });
F('q').addEventListener('click', () => { if (PHONE.matches) fsOpen(true); else searchOpen(); });
F('q').addEventListener('blur', () => { if (!fsShown) searchClose(); });
F('q').addEventListener('keydown', searchKey);
// A press on the list must not take the focus from the field, which would close the list.
F('qlist').addEventListener('mousedown', e => e.preventDefault());
F('qlist').addEventListener('click', e => {
  const row = e.target.closest('[data-row]');
  if (row) searchChoose(SEARCH.rows[+row.dataset.row]);
});

// The keyboard of a phone lies over the page, so the screen is only as high as what is left above it.
function searchFit() {
  const seen = globalThis.visualViewport;
  if (!seen || fsShown !== 'search') return;
  F('fsheet').style.setProperty('--seen-top', `${seen.offsetTop}px`);
  F('fsheet').style.setProperty('--seen-height', `${seen.height}px`);
}
for (const type of ['resize', 'scroll']) globalThis.visualViewport?.addEventListener(type, searchFit);
