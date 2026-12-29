function fillSelect(id, allLabel, pairs) {
  document.getElementById(id).innerHTML =
    `<option value="">${esc(allLabel)}</option>` +
    pairs.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

// Genre / form / audience are shared by the Candidates and Read tabs, so the counts
// are rebuilt per view: 239 adult candidates shown beside 48 read books would be a lie.
// A selection survives the rebuild when its value exists on the new tab.
function fillFacets(view, want = {}) {
  const rows = view === 'read' ? D.read.rows : D.books.filter(b => !b.blocked);
  const facet = (key, dict) => {
    const n = {};
    rows.forEach(b => { if (b[key]) n[b[key]] = (n[b[key]] || 0) + 1; });
    return Object.keys(n).sort((a, c) => n[c] - n[a]).map(v => [v, `${dict[v] || v} (${n[v]})`]);
  };
  for (const [id, all, pairs] of [
    ['form', 'Any form', facet('form', FORM)],
    // 'kids' is a convenience union, not a stored value: ya + childrens together.
    ['audience', 'Any audience', facet('audience', AUDIENCE).concat([['kids', "— children's + YA"]])],
    ['origin', 'Any origin', facet('origin', ORIGIN)],
  ]) {
    const keep = want[id] ?? F(id).value;
    fillSelect(id, all, pairs);
    F(id).value = pairs.some(([v]) => v === keep) ? keep : '';
  }
  fillSelect('genre', 'Add genre', facet('genre', GENRE).map(([v, l]) => ['g:' + v, l]));
  const themes = Object.keys(TAGS).map(t => [t, rows.filter(b => b.tags.includes(t)).length]).filter(([, n]) => n);
  const groups = [['Themes', themes.map(([t, n]) => ['t:' + t, TAGS[t], n])],
    ...MAP_GROUPS.map(([g, label]) => [label, Object.entries(D.profileTags).filter(([, t]) => t.group === g && !t.theme)
      .map(([id, t]) => ['p:' + id, t.label, t.n]).sort((a, b) => a[1].localeCompare(b[1]))])];
  F('tag').innerHTML = '<option value="">Add tag</option>' + groups.filter(([, list]) => list.length).map(([label, list]) =>
    `<optgroup label="${esc(label)}">${list.map(([v, l, n]) => `<option value="${esc(v)}">${esc(l)} (${n})</option>`).join('')}</optgroup>`).join('');
}

// A second genre is an alternative to the first, since a book has one genre; a tag narrows.
function addTerm(t) {
  if (state.terms.flat().includes(t)) return;
  const genres = t[0] === 'g' && state.terms.find(any => any.every(x => x[0] === 'g'));
  if (genres) genres.push(t);
  else state.terms.push([t]);
}

function dropTerm(t) {
  state.terms = state.terms.map(any => any.filter(x => x !== t)).filter(any => any.length);
}

// The word before term `t` switches: "or" splits its group there, "and" joins the two groups.
function switchJoiner(t) {
  const g = state.terms.findIndex(any => any.includes(t)), at = state.terms[g].indexOf(t);
  if (at) state.terms.splice(g, 1, state.terms[g].slice(0, at), state.terms[g].slice(at));
  else state.terms.splice(g - 1, 2, [...state.terms[g - 1], ...state.terms[g]]);
}

// Genres and tags whose name fits what is typed, offered as filters below the search box.
function offers() {
  const q = plain(F('q').value.trim());
  if (q.length < 2) return [];
  const all = [...Object.keys(GENRE).map(g => 'g:' + g), ...Object.keys(TAGS).map(t => 't:' + t),
    ...Object.entries(D.profileTags).filter(([, t]) => !t.theme).map(([id]) => 'p:' + id)];
  return all.map(t => [t, plain(termLabel(t))]).filter(([t, l]) => (' ' + l).includes(' ' + q) && !state.terms.flat().includes(t))
    .sort((a, b) => b[1].startsWith(q) - a[1].startsWith(q) || a[1].length - b[1].length).slice(0, 6).map(([t]) => t);
}

function renderTerms() {
  const chip = t => `<span class="term">${esc(termLabel(t))}<button type="button" data-term-drop="${esc(t)}" aria-label="${esc('Remove ' + termLabel(t))}">×</button></span>`;
  const joiner = (t, word) => `<button type="button" class="joiner" data-term-join="${esc(t)}" title="Switch to “${word === 'or' ? 'and' : 'or'}”">${word}</button>`;
  const html = state.terms.map((any, g) => (g ? joiner(any[0], 'and') : '') + (any.length > 1
    ? `<span class="anyof">${any.map((t, i) => (i ? joiner(t, 'or') : '') + chip(t)).join('')}</span>` : chip(any[0]))).join('');
  const more = offers().map(t => `<button type="button" class="offer" data-term-add="${esc(t)}">+ ${esc(termLabel(t))}</button>`).join('');
  document.querySelectorAll('.terms').forEach(el => { el.innerHTML = html + (el.id === 'terms' ? more : ''); });
}

// E-loans (2026-10-24) and Czech editions neither library holds (2026-11-03) are routes
// the reader keeps apart: only the options that name them include them, and the default
// is print.
const ACCESS = [
  ['cz', 'CZ print', b => b.hasCz],
  ['czv', 'Valašské Meziříčí', b => b.lib === 'valmez'],
  ['czr', 'Rožnov', b => b.lib === 'roznov'],
  ['cze', 'CZ print or e-loan', b => b.hasCz || b.hasEloan],
  ['eloan', 'E-loan only', b => b.hasEloan],
  ['czed', 'Czech edition, not in a library', b => !!b.czEd],
  ['engem', 'English gems', b => b.enGem],
  ['none', 'No route yet', b => !b.hasCz && !b.hasEloan && !b.czEd],
];

function fillAccess() {
  const live = D.books.filter(x => !x.blocked);
  fillSelect('access', 'Any access', ACCESS.map(([v, label, f]) => [v, `${label} (${live.filter(f).length})`]));
  F('access').value = 'cz';
  const blocked = D.books.length - live.length;
  F('nblocked').textContent = blocked ? ` ${blocked}` : '';
}

// Off this PC only the critical ones show: the rest are data gaps fixed by running a tool.
function notices() {
  const out = [];
  const add = (crit, html, list = [], cls = '') => out.push({ crit, html: `<div class="banner${crit ? ' critical' : ''}">
    <span class="mark">${crit ? '!' : '·'}</span><div>${html}${
      list.length ? `<div class="leaned ${cls}">${list.map(esc).join('<br>')}</div>` : ''}</div></div>` });
  const unfaceted = D.read.rows.filter(r => !r.genre || !r.form || !r.audience);
  if (unfaceted.length) add(false, `<b>${plural(unfaceted.length, 'read book')} without genre,
    form or audience</b> — invisible to the facet filters. Add them to <code>book-read-facets.json</code> under the key shown.`,
    unfaceted.map(r => r.key + ' — ' + r.title));
  const noOrigin = D.books.filter(b => !b.origin).map(b => b.key).concat(D.read.rows.filter(r => !r.origin).map(r => r.key));
  if (noOrigin.length) add(false, `<b>${plural(noOrigin.length, 'book')} with no origin</b> — invisible to the
    Origin filter. Add them to <code>book-origin.json</code> or run <code>python tools/fetch-origin.py</code>.`, noOrigin);
  const nc = D.books.filter(b => NO_COVER(b.media)).length
           + D.read.rows.filter(r => NO_COVER(r.media)).length;
  const nb = D.books.filter(b => !b.media.blurb).length;
  if (nc || nb) add(false, `<b>${[nc && plural(nc, 'row') + ' without a cover', nb && plural(nb, 'candidate') +
    ' without a blurb'].filter(Boolean).join(', ')}</b> — run <code>python tools/fetch-media.py &lt;today&gt;</code>.`);
  const unmapped = D.sim ? mapBuild().unmapped : 0;
  if (unmapped) add(false, `<b>${plural(unmapped, 'book')} without a similarity profile</b> — invisible to
    Similar books and the tag filter. Profile them with <code>python tools/similarity.py</code>.`);
  return LOOPBACK ? out : out.filter(n => n.crit);
}

function renderNotices() {
  const list = notices(), box = F('noticebox'), btn = F('notices');
  box.hidden = !list.length;
  if (!list.length) box.open = false;
  btn.classList.toggle('critical', list.some(n => n.crit));
  btn.textContent = (list.some(n => n.crit) ? '! ' : '') + plural(list.length, 'notice');
  F('noticelist').innerHTML = list.map(n => n.html).join('');
}

// Shared by the Candidates tab and the similar list.
function candidateFilter() {
  const words = queryWords(), min = +F('minscore').value, frm = F('form').value, aud = F('audience').value;
  const org = F('origin').value, kind = F('kind').value;
  const deep = F('deeponly').checked, blocked = F('showblocked').checked;
  const route = (ACCESS.find(([v]) => v === F('access').value) || [])[2] || (() => true);
  return b => {
    if (kind === 'series' ? !b.isSeries : kind === 'single' && b.isSeries) return false;
    if (!blocked && b.blocked) return false;
    if (!wordsMatch(words, b)) return false;
    if (!termsMatch(b, b.isSeries ? 's:' + b.s.id : 'c:' + b.key)) return false;
    if (frm && b.form !== frm) return false;
    if (aud === 'kids' ? b.audience === 'adult' : aud && b.audience !== aud) return false;
    // A book with no origin row is excluded by either value rather than defaulting to
    // 'translation', for the same reason an unfaceted read row is not adult by default.
    if (org && b.origin !== org) return false;
    if (deep && !b.dossier) return false;
    if (min && !(b.est && b.est[0] >= min)) return false;
    return route(b);
  };
}

function readFilter() {
  const words = queryWords(), min = +F('minscore').value, frm = F('form').value, aud = F('audience').value;
  const org = F('origin').value, kind = F('kind').value;
  return r => {
    if (kind === 'series' ? !r.isSeries : kind === 'single' && r.isSeries) return false;
    if (!wordsMatch(words, r)) return false;
    if (r.score != null && r.score < min) return false;
    if (!termsMatch(r, r.isSeries ? r.mapId || 'rs:' + r.s.id : r.ref || 'r:' + r.key)) return false;
    if (frm && r.form !== frm) return false;
    // An unfaceted row has audience '' and is excluded by any audience filter,
    // including 'kids' — being unclassified is not evidence of being adult.
    if (aud === 'kids' ? !(r.audience === 'ya' || r.audience === 'childrens')
                       : aud && r.audience !== aud) return false;
    if (org && r.origin !== org) return false;
    return true;
  };
}

// The phone's filter sheet holds the same controls as the desktop bar, so the More popover
// has to stay open while the sheet shows it.
const FILTER_DEFAULTS = { access: 'cz', minscore: '65' };
const PHONE = matchMedia('(max-width: 640px)');

function fsOpen(on) {
  if (on === document.body.classList.contains('fs-open')) return;
  document.body.classList.toggle('fs-open', on);
  F('more').open = on;
  (on ? F('fsheet').querySelector('.rvclose') : F('fbtn')).focus({ preventScroll: true });
}

function fsReset() {
  state.terms = [];
  F('fsheet').querySelectorAll('select').forEach(s => { s.value = FILTER_DEFAULTS[s.id] ?? ''; });
  F('fsheet').querySelectorAll('input[type="checkbox"]').forEach(c => { c.checked = false; });
  render();
  saveView();
}

F('fbtn').onclick = () => fsOpen(true);
PHONE.addEventListener('change', () => fsOpen(false));
document.addEventListener('click', e => {
  if (e.target.closest('[data-fs-close]')) fsOpen(false);
  else if (e.target.closest('[data-fs-reset]')) fsReset();
});
