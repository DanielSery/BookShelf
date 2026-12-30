function fillSelect(id, allLabel, pairs) {
  document.getElementById(id).innerHTML =
    `<option value="">${esc(allLabel)}</option>` +
    pairs.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
}

// Form / audience / origin are shared by the Candidates and Read tabs, so the counts
// are rebuilt per view: 239 adult candidates shown beside 48 read books would be a lie.
// A selection survives the rebuild when its value exists on the new tab.
function fillFacets(view, want = {}) {
  const rows = view === 'read' ? D.read.rows.concat(D.books.filter(pageReview)) : D.books.filter(b => !b.blocked);
  const facet = (key, dict) => {
    const n = {};
    rows.forEach(b => { if (b[key]) n[b[key]] = (n[b[key]] || 0) + 1; });
    return Object.keys(n).sort((a, c) => n[c] - n[a]).map(v => [v, `${dict[v] || v} (${num(n[v])})`]);
  };
  for (const [id, all, pairs] of [
    ['form', 'Libovolná forma', facet('form', FORM)],
    // 'kids' is a convenience union, not a stored value: ya + childrens together.
    ['audience', 'Pro kohokoli', facet('audience', AUDIENCE).concat([['kids', 'pro děti i mládež']])],
    ['origin', 'Libovolný původ', facet('origin', ORIGIN)],
  ]) {
    const keep = want[id] ?? F(id).value;
    fillSelect(id, all, pairs);
    F(id).value = pairs.some(([v]) => v === keep) ? keep : '';
  }
}

const chosen = t => state.terms.flat().some(x => bare(x) === t);
const positive = any => !isNot(any[0]);

// A second genre, author or named card is an alternative to the first, as a book has one of each; a tag narrows.
function addTerm(t) {
  if (chosen(t)) return;
  const same = 'gak'.includes(t[0]) && state.terms.find(any => any.every(x => x[0] === t[0]));
  if (same) same.push(t);
  else state.terms.push([t]);
}

function dropTerm(t) {
  state.terms = state.terms.map(any => any.filter(x => x !== t)).filter(any => any.length);
}

/** How a chip stands: 'a', 'nebo' or 'bez', and what a tap on it changes that to. */
function termMode(t) {
  const g = state.terms.findIndex(any => any.includes(t));
  if (isNot(t)) return { now: 'bez', next: 'a' };
  if (state.terms[g].indexOf(t)) return { now: 'nebo', next: 'bez' };
  return { now: 'a', next: state.terms.slice(0, g).some(positive) ? 'nebo' : 'bez' };
}

/** Switches a chip to its next state and returns its term from then on. */
function switchTerm(t) {
  const { next } = termMode(t), g = state.terms.findIndex(any => any.includes(t)), any = state.terms[g];
  if (next === 'nebo') {
    state.terms.splice(g, 1);
    state.terms.slice(0, g).findLast(positive).push(...any);
    return t;
  }
  const now = next === 'bez' ? '!' + t : bare(t), rest = any.filter(x => x !== t);
  state.terms.splice(g, 1, ...(rest.length ? [rest] : []), [now]);
  return now;
}

function renderTerms() {
  const word = (t, text) => `<span class="joiner" data-term-mode="${esc(t)}" aria-hidden="true">${text}</span>`;
  const chip = t => {
    const { now, next } = termMode(t), label = termText(t), without = now === 'bez';
    const hint = `Přepnout na „${next}“`;
    return `<span class="term${without ? ' leftout' : ''}"><button type="button" class="termname" data-term-mode="${esc(t)}" title="${hint}" aria-label="${
      esc(`${without ? 'bez ' : ''}${label}${now === 'nebo' ? ', nebo' : ''}. ${hint}`)}">${without ? '<b>bez</b> ' : ''}${esc(label)}</button><button type="button" class="termdrop" data-term-drop="${
      esc(t)}" aria-label="${esc(`${TERM.remove}: ${label}`)}">×</button></span>`;
  };
  F('terms').innerHTML = state.terms.map((any, g) => (g && positive(any) ? word(any[0], 'a') : '') + (any.length > 1
    ? `<span class="anyof">${any.map((t, i) => (i ? word(t, 'nebo') : '') + chip(t)).join('')}</span>` : chip(any[0]))).join('');
  termNotes();
  searchDraw();
}

/** What the reader must know about the chosen chips to read the list right. */
function termNotes() {
  const all = state.terms.flat(), tags = all.filter(t => isNot(t) && 'tp'.includes(bare(t)[0]));
  const out = [];
  if (tags.length) out.push(`Štítek může u méně známých knih chybět. I kniha, která tu zůstala, proto může obsahovat: ${esc(tags.map(termLabel).join(', '))}.`);
  if (all.some(isText) && searchTexts !== 'ready') {
    out.push(searchTexts === 'failed'
      ? 'Popisy knih se nepodařilo načíst, proto podle nich teď nehledáme. <button type="button" class="linkish" data-texts-retry>Zkusit znovu</button>'
      : 'Načítáme popisy knih…');
  }
  const html = out.map(x => `<p>${x}</p>`).join('');
  F('termnote').hidden = !html || !!F('terms').hidden;
  if (F('termnote').innerHTML !== html) F('termnote').innerHTML = html;
}

function fillAccess() {
  const blocked = D.books.filter(b => b.blocked).length;
  F('nblocked').textContent = blocked ? ` ${num(blocked)}` : '';
}

// Off this PC only the critical ones show: the rest are data gaps fixed by running a tool.
function notices() {
  const out = [];
  const add = (crit, html, list = [], cls = '') => out.push({ crit, html: `<div class="banner${crit ? ' critical' : ''}">
    <span class="mark">${crit ? '!' : '·'}</span><div>${html}${
      list.length ? `<div class="leaned ${cls}">${list.map(esc).join('<br>')}</div>` : ''}</div></div>` });
  const unfaceted = D.read.rows.filter(r => !r.genre || !r.form || !r.audience);
  if (unfaceted.length) add(false, `<b>Přečtené bez žánru, formy nebo čtenářů: ${plural(unfaceted.length, ...TERM.book)}</b>
    — filtry je nenajdou. Doplňte je do <code>book-read-facets.json</code> pod uvedeným klíčem.`,
    unfaceted.map(r => r.key + ' — ' + r.title));
  const noOrigin = D.books.filter(b => !b.origin).map(b => b.key).concat(D.read.rows.filter(r => !r.origin).map(r => r.key));
  if (noOrigin.length) add(false, `<b>Bez původu: ${plural(noOrigin.length, ...TERM.book)}</b> — filtr původu je nenajde.
    Doplňte je do <code>book-origin.json</code>, nebo spusťte <code>python tools/fetch-origin.py</code>.`, noOrigin);
  const lacking = (rows, flag) => rows.filter(x => x.flags & flag).length;
  const nc = lacking(D.books, FLAG.noCover) + lacking(D.read.rows, FLAG.noCover), nb = lacking(D.books, FLAG.noBlurb);
  if (nc || nb) add(false, `<b>${[nc && 'Bez obálky: ' + plural(nc, ...TERM.book), nb && 'Bez popisu: ' + plural(nb, ...TERM.book)]
    .filter(Boolean).join(', ')}</b> — spusťte <code>python tools/fetch-media.py &lt;today&gt;</code>.`);
  const unmapped = [...D.books, ...D.read.rows].filter(x => !(x.flags & FLAG.similar)).length;
  if (unmapped) add(false, `<b>Bez profilu podobnosti: ${plural(unmapped, ...TERM.book)}</b> — podobné knihy
    ani štítky je nenajdou. Doplňte je pomocí <code>python tools/similarity.py</code>.`);
  return LOOPBACK ? out : out.filter(n => n.crit);
}

function renderNotices() {
  const list = notices(), box = F('noticebox'), btn = F('notices');
  box.hidden = !list.length;
  if (!list.length) box.open = false;
  btn.classList.toggle('critical', list.some(n => n.crit));
  btn.textContent = (list.some(n => n.crit) ? '! ' : '') + plural(list.length, ...TERM.notice);
  F('noticelist').innerHTML = list.map(n => n.html).join('');
}

// Shared by the Candidates tab and the similar list.
function candidateFilter(route = accessRoute()) {
  const words = queryWords(), terms = termsNow(), named = namedCards(), frm = F('form').value, aud = F('audience').value;
  const org = F('origin').value, kind = F('kind').value;
  // A reader who searches by words also gets what they hide, marked so.
  const blocked = F('showblocked').checked || (ACCOUNTS && (words.length > 0 || terms.flat().some(t => t[0] === 'd')));
  return b => {
    if (kind === 'series' ? !b.isSeries : kind === 'single' && b.isSeries) return false;
    if (!blocked && b.blocked && !named(b)) return false;
    if (!wordsMatch(words, b)) return false;
    if (!termsMatch(terms, b, b.isSeries ? 's:' + b.s.id : 'c:' + b.key)) return false;
    if (frm && b.form !== frm) return false;
    if (aud === 'kids' ? b.audience === 'adult' : aud && b.audience !== aud) return false;
    // A book with no origin row is excluded by either value rather than defaulting to
    // 'translation', for the same reason an unfaceted read row is not adult by default.
    if (org && b.origin !== org) return false;
    return route(b);
  };
}

function readFilter() {
  const words = queryWords(), terms = termsNow(), frm = F('form').value, aud = F('audience').value;
  const org = F('origin').value, kind = F('kind').value;
  return r => {
    if (kind === 'series' ? !r.isSeries : kind === 'single' && r.isSeries) return false;
    if (!wordsMatch(words, r)) return false;
    if (!termsMatch(terms, r, r.isSeries ? r.mapId || 'rs:' + r.s.id : r.ref || 'r:' + r.key)) return false;
    if (frm && r.form !== frm) return false;
    // An unfaceted row has audience '' and is excluded by any audience filter,
    // including 'kids' — being unclassified is not evidence of being adult.
    if (aud === 'kids' ? !(r.audience === 'ya' || r.audience === 'childrens')
                       : aud && r.audience !== aud) return false;
    if (org && r.origin !== org) return false;
    return true;
  };
}

const PHONE = matchMedia('(max-width: 640px)');
// What covers the page on a phone: 'search', 'more' or ''. It takes an entry of the history, so that the phone's back button closes it.
let fsShown = '', fsLeaving = false, fsThen = null, fsWords = '';

/** Opens the search screen (true) or the panel of further filters ('more') on a phone, or closes what is open.
    then: runs after closing, once the entry of the history below is the current one, as setView() writes to that. */
function fsOpen(on, then = null) {
  const what = on === true ? 'search' : on || '';
  if (!what) {
    if (!fsShown) return then?.();
    fsThen = then || fsThen;
    if (fsLeaving) return;
    fsLeaving = !!history.state?.fs;
    return fsLeaving ? history.back() : fsHide();
  }
  if (fsShown) return;
  fsShown = what;
  fsWords = F('q').value;
  // A book chosen on the screen takes its entry of the history, and the way back from the book needs the place in the list.
  detailKeep();
  history.pushState({ fs: true }, '');
  document.body.classList.add('fs-open', 'fs-' + what);
  if (what === 'more') F('more').open = true;
  fsAlone(F(what === 'more' ? 'more' : 'fsheet'), true);
  if (what === 'search') { searchOpen(); F('q').focus({ preventScroll: true }); }
  else F('more').querySelector('.rvclose').focus({ preventScroll: true });
}

function fsHide() {
  const was = fsShown, then = fsThen, typed = was === 'search' && F('q').value !== fsWords;
  fsShown = '';
  fsLeaving = false;
  fsThen = null;
  document.body.classList.remove('fs-open', 'fs-' + was);
  F('more').open = false;
  fsAlone(F(was === 'more' ? 'more' : 'fsheet'), false);
  searchClose();
  // The field itself would keep the keyboard open.
  (was === 'more' ? F('more').querySelector('summary') : F('fsheet')).focus({ preventScroll: true });
  if (then) then();
  else if (typed) render();
}

/** Keeps the focus and the screen readers inside `el`, or lets them out again. */
function fsAlone(el, on) {
  for (let at = el; at !== document.body; at = at.parentElement) {
    for (const other of at.parentElement.children) if (other !== at) other.inert = on;
  }
}

addEventListener('popstate', () => {
  if (!fsShown) return;
  fsHide();
  if (detailListed()) detailFree();
});

function fsReset() {
  state.terms = [];
  F('q').value = '';
  document.querySelectorAll('#more select').forEach(s => { s.value = ''; });
  document.querySelectorAll('#filters input[type="checkbox"]').forEach(c => { c.checked = c.defaultChecked; });
  accessSync();
  render();
  saveView();
}

PHONE.addEventListener('change', () => fsOpen(false));
document.addEventListener('click', e => {
  if (e.target.closest('[data-fs-close]')) fsOpen(false);
  else if (e.target.closest('[data-fs-reset]')) fsReset();
  else if (e.target.closest('[data-texts-retry]')) { loadSearch(); termNotes(); }
});
