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
    <button type="button" class="more" data-more hidden>Show more</button>`;
}

const VERDICT_ORDER = ['fires', 'costs', 'unknown', 'earns', 'clear'];

// Dives before 2026-12-27 settled the rulebook's axes with a verdict each; later ones correct the markers.
function dossierBlock(d) {
  const links = e => (e.src || []).filter(u => /^https?:\/\//.test(u))
    .map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">${i + 1}</a>`).join(' ');
  const item = (cls, head, e) => `<li><span class="v ${esc(cls)}">${esc(head)}</span> — ${esc(e.note || '')}${
    links(e) ? `<span class="src">[${links(e)}]</span>` : ''}</li>`;
  const items = d.axes
    ? Object.entries(d.axes).sort(([, a], [, b]) => VERDICT_ORDER.indexOf(a.v) - VERDICT_ORDER.indexOf(b.v))
      .map(([id, a]) => item(a.v, `${a.v} · ${nice(id)}`, a))
    : Object.entries(d.evidence || {}).map(([id, e]) => item('', ((D.taste && D.taste.model.byId[id]) || { label: id }).label, e));
  const was = d.pre && d.pre.score != null ? `, was ${band(d.pre.score)}` : '';
  return `<details class="dossier"><summary>Deep dive ${esc(d.at || '')}${was}</summary>
    <ul>${items.join('')}</ul></details>`;
}

const badge = (cls, text, title = '') =>
  `<span class="badge ${cls}"${title ? ` title="${esc(title)}"` : ''}>${esc(text)}</span>`;
const pitchOf = m => m.pitch ? `<p class="pitch">${esc(m.pitch)}</p>` : m.blurb ? `<p class="blurb">${esc(m.blurb)}</p>` : '';
const tipsOf = (m = {}) => m.treasure ? `<p class="treasure"><b>The treasure</b>${esc(m.treasure)}</p>` : '';
const seriesTips = id => tipsOf(D.seriesMedia[id]);
// Drawn twice: under the cover on a card in the grid, in the text column on a phone and in
// the map panel, where the side column is too narrow to read. CSS shows one of the two.
const inlineTips = tips => tips ? `<div class="tips inline">${tips}</div>` : '';

// On a phone the side column is too narrow for the map links, so the action row repeats them
// behind a ⋯ menu and CSS shows one of the two.
function cardActions(o) {
  const more = o.mapId && mapHas(o.mapId) ? `<details class="pop cardmore"><summary class="icon" aria-label="${esc('More for ' + o.title)}">
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg></summary>
    <div class="poppanel">${mapCardLinks(o.mapId)}</div></details>` : '';
  return o.actions || more ? `<div class="cardacts">${o.actions || ''}${more}</div>` : '';
}

function shell(o) {
  return `<article class="card ${o.tone || 'bN'}${o.dim ? ' dim' : ''}${o.tips ? ' has-tips' : ''}" data-key="${esc(o.key)}">
    <div class="colside">${cover(o.media, o.fallback)}${o.mapId && mapHas(o.mapId) ? mapCardLinks(o.mapId) : ''}${
      o.tips ? `<div class="tips side">${o.tips}</div>` : ''}</div>
    <div>
      <div class="bk-title">${esc(o.title)}${o.alt ? ` <span class="bk-alt">(${esc(o.alt)})</span>` : ''}</div>
      ${o.author ? `<div class="bk-author">${esc(o.author)}</div>` : ''}
      ${o.score != null ? `<div class="score">${o.score}</div>` : ''}
      ${o.badges.length ? `<div class="badges">${o.badges.join('')}</div>` : ''}
      ${o.body || ''}
      ${cardActions(o)}
    </div>
  </article>`;
}

const LIBRARY = { valmez: 'Městská knihovna Valašské Meziříčí', roznov: 'Městská knihovna Rožnov pod Radhoštěm' };
const EN_LEVEL = { easy: 'easy English', moderate: 'moderate English' };
const GEM_LEVELS = Object.keys(EN_LEVEL);

const routeLink = (href, label, title = '') => href
  ? `<a class="route" href="${esc(href)}" target="_blank" rel="noreferrer"${title ? ` title="${esc(title)}"` : ''}>${esc(label)} ↗</a>`
  : `<b>${esc(label)}</b>`;

function accessLine(b) {
  const bits = [];
  if (b.cz.state === 'verified') {
    const br = b.cz.branches || [];
    const where = b.lib === 'roznov' ? ' · Rožnov' + (br.length && !br.includes('Rožnov') ? ` (${br.join(', ')})` : '') : '';
    const edition = [b.cz.year, b.cz.translator && 'přel. ' + b.cz.translator].filter(Boolean).join(', ');
    bits.push(routeLink(b.cz.recordUrl, 'Borrow' + where, LIBRARY[b.lib]) + (edition ? ` <em>${esc(edition)}</em>` : ''));
  }
  if (b.cz.state === 'eloan')
    bits.push(routeLink(b.cz.recordUrl, 'E-loan', LIBRARY.valmez) + (b.cz.year ? ` <em>${esc(b.cz.year)}</em>` : ''));
  if (b.czEd)
    bits.push(routeLink(b.czEd.source, 'Czech edition', 'Databáze knih · not held by either library')
      + (b.czEd.year ? ` <em>${esc(b.czEd.year)}, not in a library</em>` : ' <em>not in a library</em>'));
  if (b.enGem) {
    const ec = b.cache.enCopy, et = b.cache.enText;
    bits.push((ec ? routeLink(ec.recordUrl, 'Borrow in English' + (ec.library === 'roznov' ? ' · Rožnov' : ''), LIBRARY[ec.library])
      : routeLink('', 'Read in English')) + ` <em title="${esc(et.why || '')}">${esc(EN_LEVEL[et.level])}</em>`);
  }
  return bits.join('<br>') || '<em>No route yet</em>';
}

const missingBefore = b => (b.cache.prereq || [])
  .filter(p => p.need === 'hard' && ['absent', 'rejected'].includes(p.kind))
  .map(p => p.ref.replace(/^\((.*)\)$/, '$1'));

function applyTaste(b, model, te) {
  b.taste = te;
  b.blocked = te && te.veto ? model.byId[te.veto].axis : null;
  b.est = te && !te.veto ? [te.points, te.points] : null;
  b.mid = b.est ? te.points : -1;
  b.enGem = b.gemRoute && !!b.est && b.mid >= 80;
}

// Must match readlog.rows() in tools/readlog.py: a scored or not-finished entry, never a withdrawn one.
const pageReview = b => { const rv = D.taste && D.taste.model.reviews['c:' + b.key]; return rv && 'score' in rv && !rv.withdrawn ? rv : null; };

function tasteRefresh() {
  const { model } = D.taste;
  const scored = D.read.rows.map(r => ({ id: 'r:' + r.key, score: r.score }))
    .concat(D.books.filter(pageReview).map(b => ({ id: 'c:' + b.key, score: WORD[pageReview(b).score] ?? null })));
  const fit = D.taste.fit = tasteFit(model, scored);
  D.books.forEach(b => applyTaste(b, model, fit && tasteEstimate(model, fit, 'c:' + b.key)));
  MAP.built = MAP.wix = null;
}

function tasteBlock(b) {
  const t = b.taste;
  if (t.veto) return `<p class="why">Blocked by the marker <b>${esc(D.taste.model.byId[t.veto].label)}</b>.</p>`;
  const signed = x => `${x < 0 ? '−' : '+'}${Math.abs(Math.round(x))}`;
  const tags = Math.round(t.tagPoints);
  const items = t.parts.map(p => `<li><span class="v ${p.points < 0 ? 'costs' : 'earns'}">${signed(p.points)}</span>
      ${esc(p.label)}${p.s < 3 ? ` <span class="bk-meta">${p.s}/3</span>` : ''}</li>`).join('')
    + (tags ? `<li><span class="v ${tags < 0 ? 'costs' : 'earns'}">${signed(tags)}</span> subject and setting</li>` : '');
  return `<div class="markers"><b>Markers: ${t.points}</b>, from your baseline ${Math.round(t.base)}${items ? `<ul>${items}</ul>` : ''}</div>`;
}

// `ref` is a cache key, or the r: id of a book read before it was on the shelf.
const REVIEW_ICON = {
  'I read it': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
  'Edit review': '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.4 3.6a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>',
};
const reviewButton = (ref, label = 'I read it') => D.taste
  ? `<button type="button" class="rvopen" data-review="${esc(ref)}">${REVIEW_ICON[label] || ''}${label}</button>` : '';
const reviewLink = (ref, label = 'I read it') => D.taste
  ? `<button type="button" class="linkish rvinline" data-review="${esc(ref)}">${label}</button>` : '';

function candidateCard(b) {
  const gaps = missingBefore(b), czt = b.cache.czTitle, en = b.cache.title, tips = tipsOf(b.media);
  return shell({
    key: b.key, media: b.media, fallback: b.cache.author || '', dim: !!b.blocked, mapId: 'c:' + b.key,
    tone: b.est ? tone(b.mid) : 'bN', score: b.est ? rng(b.est[0], b.est[1]) : '—',
    title: czt || en, alt: czt && en && czt !== en ? en : '',
    author: (b.cache.author || '') + (b.cache.series ? ' · ' + b.cache.series : ''),
    badges: [
      beliefBadge(b.belief),
      b.dossier && badge('deep', 'deep-dived'),
      D.taste && !b.taste && !b.blocked && badge('', 'not enough known', 'Too little is known about this book to predict a score'),
      b.blocked && badge('blocked', 'blocked · ' + nice(b.blocked)),
      ...gaps.map(g => badge('risk high', 'needs ' + g, 'High risk')),
      ...b.stale.map(s => badge('stale', 're-verify · ' + s)),
    ].filter(Boolean),
    tips, actions: reviewButton(b.key),
    body: `${pitchOf(b.media)}${inlineTips(tips)}
      <div class="access">${accessLine(b)}</div>
      ${b.taste || b.dossier ? `<details class="scoring"><summary>Why</summary>
        ${b.taste ? tasteBlock(b) : ''}${b.dossier ? dossierBlock(b.dossier) : ''}</details>` : ''}`,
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
    dossier: vols.some(b => b.dossier),
    cache: { czTitle: s.name, title: s.nameEn || '', author: first.cache.author || '' },
    media: first.media, genre: first.genre, tags: [...new Set(vols.flatMap(b => b.tags))],
    form: first.form, audience: first.audience, origin: first.origin,
    hasCz: vols.some(b => b.hasCz),
    hasEloan: !vols.some(b => b.hasCz) && vols.some(b => b.hasEloan),
    czEd: vols.some(b => b.hasCz || b.hasEloan) ? null : (vols.find(b => b.czEd) || {}).czEd || null,
    enGem: vols.some(b => b.enGem), lib: first.lib,
    hay: [s.name, s.nameEn, 'series', ...vols.map(b => b.hay)].join(' ').toLowerCase(),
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
  if (rv) return `${esc(czt || en)} <span class="vr">· read · ${rv.score ? rvCap(rv.score) : 'not finished'} · ${reviewLink(b.key, 'Edit review')}</span>`;
  const range = b.blocked ? `blocked · ${esc(nice(b.blocked))}` : b.est ? rng(b.est[0], b.est[1]) : '—';
  const access = b.hasCz ? (b.cz.recordUrl ? routeLink(b.cz.recordUrl, 'Borrow') : 'CZ print')
    : b.hasEloan ? 'e-loan only'
    : b.czEd ? routeLink(b.czEd.source, 'Czech edition') + ', not in a library'
    : b.enGem ? (b.cache.enCopy ? routeLink(b.cache.enCopy.recordUrl, 'Borrow in English') : 'English gem')
    : 'not in print here';
  return `${esc(czt || en)}${czt && en && czt !== en ? ` <span class="vr">(${esc(en)})</span>` : ''}
    <span class="vr">· ${range} · ${access}${missingBefore(b).map(g => ` · needs ${esc(g)}`).join('')}${D.taste ? ' · ' + reviewLink(b.key) : ''}</span>
    ${b.taste ? `<details class="scoring"><summary>Why</summary>${tasteBlock(b)}</details>` : ''}`;
}

const volumeList = s => `<ol class="vols">${s.members.map(m =>
  `<li${m.n ? ` value="${+m.n}"` : ''}>${volumeLine(m.book)}</li>`).join('')}</ol>`;

function seriesCard(e) {
  const s = e.s, gapped = e.vols.some(b => missingBefore(b).length), tips = seriesTips(s.id);
  const done = s.read.map(t => 'read: ' + t);
  // A member numbered past the count (a companion collection) fills no counted volume.
  const missing = s.volumes ? s.volumes - s.members.filter(m => !(m.n > s.volumes)).length - s.read.length : 0;
  if (missing > 0) done.push(`${missing} more not on the shelf`);
  return shell({
    key: e.key, media: e.media, fallback: e.cache.author, dim: !!e.blocked, mapId: 's:' + s.id,
    tone: e.est ? tone(e.mid) : 'bN', score: e.est ? rng(e.est[0], e.est[1]) : '—',
    title: s.name, alt: s.nameEn && s.nameEn !== s.name ? s.nameEn : '', author: e.cache.author,
    badges: [
      badge('series', 'Series' + (s.volumes ? ' · ' + plural(s.volumes, 'volume') : '')),
      e.blocked && badge('blocked', `blocked · ${nice(e.blocked)} · ${e.blockedVol.cache.czTitle || e.blockedVol.cache.title}`),
      gapped && badge('risk high', 'needs earlier volumes', 'High risk'),
    ].filter(Boolean),
    tips,
    body: `${pitchOf(e.media)}${inlineTips(tips)}
      ${done.length ? `<div class="vols-done">${done.map(esc).join(' · ')}</div>` : ''}
      ${volumeList(s)}
      ${s.note ? `<div class="leaned">${esc(s.note)}</div>` : ''}`,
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
    notes: vols.length > 1 ? vols.map(r => `${r.title} ${r.score == null ? 'not finished' : band(r.score)}`).join('; ') : first.notes,
    hay: [s.name, s.nameEn, 'series', ...vols.map(r => r.hay)].join(' ').toLowerCase(),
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

function readVolumes(vols) {
  return `<ol class="vols">${vols.map(r => `<li>${esc(r.title)} <span class="vr">· ${r.score == null ? 'not finished' : band(r.score)} · ${reviewLink(editRef(r), 'Edit review')}</span>
    ${r.notes ? `<details class="scoring"><summary>Notes</summary><p class="why">${esc(r.notes)}</p></details>` : ''}</li>`).join('')}</ol>`;
}

const readScore = x => x.score == null ? '—' : band(x.score);

function readSeriesCard(e) {
  const s = e.s, n = e.vols.length, tips = seriesTips(s.id);
  const left = D.series[s.id] ? D.series[s.id].members.filter(m => !pageReview(m.book)).length : 0;
  return shell({
    key: e.key, media: e.media, fallback: e.author, title: e.title, alt: e.alt, author: e.author, mapId: e.mapId || 'rs:' + s.id,
    tone: e.score == null ? 'bN' : tone(e.score), score: readScore(e),
    badges: [
      badge('series', 'Series · ' + (s.readWhole ? 'read whole' : `${n}${s.volumes ? ' of ' + s.volumes : ''} read`)),
      left && badge('', `${left} more to read`),
    ].filter(Boolean),
    tips, actions: n > 1 ? '' : reviewButton(editRef(e.vols[0]), 'Edit review'),
    body: inlineTips(tips) + (n > 1 ? readVolumes(e.vols) : e.notes ? whyBlock(esc(e.notes)) : ''),
  });
}

// A book reviewed on the page stays a shelf book (c:) and is shown on the Read tab as a read row.
function pageReadRow(b) {
  const rv = pageReview(b);
  return {
    title: b.cache.czTitle || b.cache.title || b.key, author: b.cache.author || '', key: b.key, ref: 'c:' + b.key,
    book: b, at: rv.at, score: rv.score ? WORD[rv.score] : null, notes: rv.notes || '',
    media: b.media, genre: b.genre, tags: b.tags, belief: b.belief, form: b.form, audience: b.audience, origin: b.origin,
    hay: [b.hay, rv.notes || ''].join(' ').toLowerCase(),
  };
}

// Unscored books already sit under their own "Not finished" heading.
function readCard(r) {
  const dnf = r.score != null && /(^|[^A-Za-z])DNF([^A-Za-z]|$)|abandon|unfinished/i.test(r.notes);
  const tips = tipsOf(r.media);
  return shell({
    key: r.key, media: r.media, fallback: r.author, title: r.title, author: r.author, mapId: r.ref || 'r:' + r.key,
    tone: r.score == null ? 'bN' : tone(r.score), score: readScore(r),
    badges: [beliefBadge(r.belief), dnf && badge('', 'did not finish'), r.at && badge('', 'reviewed ' + r.at)].filter(Boolean),
    tips, actions: reviewButton(editRef(r), 'Edit review'),
    body: inlineTips(tips) + (r.notes ? whyBlock(esc(r.notes)) : ''),
  });
}
