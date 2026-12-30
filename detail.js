// The page of one book. Its address decides whether it is drawn: #kniha-<key> draws the book in place of the open list,
// whose state.view stays as it was, so whatever draws the view again draws the book again too.
const DETAIL_SIMILAR = 6, DETAIL_HOLDERS = 5, DETAIL_SCROLLED = 300;
let detailDrawn = false, detailStarting = null, detailRestoring = false, detailNear = null;
// The book whose spoilers the reader asked for.
let detailTold = null;
// The key drawn last, null for a list.
let detailLast = null;
// Whether boot() loads the data for a list, and the address of a book that came meanwhile with its state of the history.
let detailBooting = false, detailAsked = null;
// The place the open book is still being brought to while its parts load: { y, stop }.
let detailHeld = null;

/** The key in the address of a book, or null when the address is not one. */
function detailKey(hash = location.hash) {
  if (!hash.startsWith(DETAIL_AT)) return null;
  const key = hash.slice(DETAIL_AT.length);
  try { return decodeURIComponent(key); } catch { return key; }
}

const detailBook = key => Object.hasOwn(D.byBook, key) ? D.byBook[key] : null;
const detailName = b => b.cache.czTitle || b.cache.title || b.key;

for (const [view, list] of Object.entries(VIEWS)) {
  VIEWS[view] = () => {
    if (detailRestoring) return '';
    // boot() has just put the address of the list in place of the one of the book.
    if (detailAsked && location.hash !== detailAsked.hash) {
      const { at, hash: asked } = detailAsked;
      history.replaceState(at, '', asked);
      detailAsked = null;
      fsOpen(false);
      // The book is in the page only after this returns.
      Promise.resolve().then(() => detailLand(at.y));
    }
    const key = detailKey(), b = key == null ? null : detailBook(key);
    detailDrawn = key != null;
    // A similar list or an author map still loading for what was open before must not cover this: mapAfter() sees only state.view.
    if (key !== detailLast) {
      mapWaiting++;
      detailHeld?.stop();
    }
    if (detailListed() && history.scrollRestoration === 'manual') detailFree();
    detailLast = key;
    document.body.classList.toggle('detail-open', detailDrawn);
    document.title = b ? `${detailName(b)} · ${APP_NAME}` : APP_NAME;
    return !detailDrawn ? list() : b ? detailHtml(b) : detailUnknown();
  };
}

// A similar list cannot be loaded again: a reload draws another list in its place, which must not open where the similar one was.
const detailListed = () => !detailDrawn && state.view !== 'similar';

/** Gives a list the browser's own way back to its place, all it has on a reload, which detailHold() and detailKeep() switched off. */
function detailFree() {
  const free = () => { if (detailListed()) history.scrollRestoration = 'auto'; };
  // Until the page has loaded, the browser would still use it for what this entry of the history showed before.
  if (document.readyState === 'complete') free();
  else addEventListener('load', () => setTimeout(free), { once: true });
}

function detailLand(y = 0) {
  detailHeld?.stop();
  scrollTo(0, y);
  // load() opens the review sheet again after a sign-in, and the focus belongs there.
  if (!RV) F('dttitle')?.focus({ preventScroll: true });
  if (y) detailHold(y);
}

/** Returns to y each time a part that came late changes the height, until all of them are there or the reader takes over. */
function detailHold(y) {
  const takeovers = ['wheel', 'pointerdown', 'keydown', 'scroll'], page = document.documentElement, height = () => page.scrollHeight;
  let at = scrollY, high = height();
  const grown = new ResizeObserver(() => {
    scrollTo(0, y);
    at = scrollY;
    high = height();
    // The similar books are the last part and load only near the screen, so once the place is reached they no longer move it.
    const reached = Math.abs(scrollY - y) < 2;
    const waiting = [...document.querySelectorAll('.dt [data-late], .dt [role="status"]')].filter(el => !el.hidden);
    if (!waiting.some(el => !reached || !el.closest('#dtsimilar'))) stop();
  });
  const stop = () => {
    grown.disconnect();
    page.style.overflowAnchor = '';
    takeovers.forEach(type => removeEventListener(type, taken, true));
    detailHeld = null;
  };
  const taken = e => {
    // The key that reloads the page is not the reader taking over.
    if (e.type === 'keydown' && (e.altKey || !(e.ctrlKey || e.metaKey ? /^(ArrowUp|ArrowDown|Home|End)$/ : /^(Arrow|Page|Home$|End$|Tab$|Enter$| $)/).test(e.key))) return;
    // The browser itself scrolls when the page gets lower, so only a scroll at the same height is the reader's.
    if (e.type === 'scroll' && (scrollY === at || height() !== high)) return;
    stop();
  };
  detailHeld = { y, stop };
  // Otherwise the browser scrolls on its own when a part above grows, and when the page has loaded.
  page.style.overflowAnchor = 'none';
  history.scrollRestoration = 'manual';
  takeovers.forEach(type => addEventListener(type, taken, true));
  // Not only the view: what stands above it changes the height too.
  grown.observe(document.body);
}

// Not on pagehide: Chrome drops a change of the history made there when the page reloads.
let detailScrolled = 0;
addEventListener('scroll', () => {
  clearTimeout(detailScrolled);
  detailScrolled = setTimeout(() => {
    // An entry without a state is one detailOpen() has not seen yet, and it tells by that where the book was opened from.
    if (detailDrawn && !detailHeld && history.state) history.replaceState({ ...history.state, y: scrollY }, '');
  }, DETAIL_SCROLLED);
}, { passive: true });

/** Draws the book of the address, or the list again when a book was open. False when neither is the case. */
function detailOpen(hash) {
  const key = detailKey(hash);
  if (!D) {
    // Only a load that failed writes there, and it can be tried again.
    const failed = !!F('banners').innerHTML;
    if (failed ? key == null : detailStarting) return true;
    if (detailBooting && !failed) {
      detailAsked = key == null ? null : { hash, at: history.state || { app: true } };
      return true;
    }
    if (key == null) {
      detailBooting = true;
      return false;
    }
    detailBooting = false;
    detailAsked = null;
    detailStarting = detailStart();
    return true;
  }
  if (key == null) return detailDrawn && detailLeave(hash);
  const was = history.state;
  // Tells an address opened from the page, which has somewhere to go back to, from one that came from outside.
  if (!was) history.replaceState({ app: true }, '');
  if (MAP.world) mapCloseAuthor();
  // The sheet is inside the filters, which the book hides, and would keep the page from scrolling.
  fsOpen(false);
  render();
  detailLand(was?.y);
  return true;
}

async function detailStart() {
  document.body.classList.add('detail-open');
  F('banners').innerHTML = '';
  F('view').innerHTML = '<p class="empty" role="status">Načítá se…</p>';
  try {
    await load();
  } catch (e) {
    F('view').innerHTML = '';
    F('banners').innerHTML = `<div class="banner critical"><span class="mark">!</span><div><b>Data se nepodařilo načíst.</b> ${esc(e.message)}</div></div>`;
    return;
  }
  // The address can have changed while the data loaded. Restoring the filters puts that of the list in its place.
  const { hash } = location, at = history.state, saved = savedView(), view = hash.slice(1);
  if (detailKey(hash) == null) return restoreView(canOpen(view) ? { ...saved, view } : saved);
  detailRestoring = true;
  try { restoreView(saved); } finally { detailRestoring = false; }
  history.replaceState(at || { app: false }, '', hash);
  render();
  detailLand(at?.y);
}

const detailSeed = s => s.members ? 'a:' + s.name : s.id;

// Stores with the current entry of the history what coming back to it needs.
function detailKeep(card = null) {
  const similar = state.view === 'similar' && detailKey() == null
    && { mode: mapOpts().mode, seeds: MAP.seeds.map(detailSeed), books: MAP.bookSeeds.map(detailSeed), from: MAP.from };
  history.scrollRestoration = 'manual';
  history.replaceState({ ...history.state, y: scrollY, card, similar }, '');
}

function detailLeave(hash) {
  const was = history.state || {}, view = hash.slice(1);
  const show = to => {
    if (to === state.view && to === view) render();
    else setView(to);
    history.replaceState(was, '');
    growList(was.y || 0);
    scrollTo(0, was.y || 0);
    if (was.card) document.querySelector(`#view .card[data-key="${CSS.escape(was.card)}"] .bk-title a`)?.focus({ preventScroll: true });
  };
  if (view === 'similar' && was.similar) {
    mapReady().then(() => {
      if (location.hash !== hash) return;
      const B = mapBuild(), seeds = ids => ids.map(id => id.startsWith('a:') ? mapAuthorNamed(B, id) : B.byId.get(id)).filter(Boolean);
      mapOpts().mode = was.similar.mode;
      Object.assign(MAP, { seeds: seeds(was.similar.seeds), bookSeeds: seeds(was.similar.books), from: was.similar.from });
      show(MAP.seeds.length ? 'similar' : 'candidates');
    }, () => show('candidates'));
  } else show(canOpen(view) ? view : state.view === 'similar' ? 'candidates' : state.view);
  return true;
}

const DETAIL_BACK = '<button type="button" class="dtback" data-detail-back><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg>Zpět</button>';

const detailUnknown = () => `<div class="dthead"><div class="dtwrap">${DETAIL_BACK}
    <h2 class="dttitle" id="dttitle" tabindex="-1">Tuhle knihu tu nemáme</h2>
    <p class="dtpitch">Adresa může být chybná, nebo jsme knihu z nabídky vyřadili. Zkuste ji najít podle názvu nebo autora.</p>
    <button type="button" class="rvbtn" data-detail-search>Hledat knihu</button></div></div>`;

const detailPart = (title, body, more = '') => body ? `<section class="dtpart"${more}><h3>${title}</h3>${body}</section>` : '';

function detailHtml(b) {
  const mapId = 'c:' + b.key, czt = b.cache.czTitle, en = b.cache.title, rv = pageReview(b);
  const kind = [GENRE[b.genre], FORM[b.form], b.audience !== 'adult' && AUDIENCE[b.audience]].filter(Boolean).join(', ');
  const badges = [beliefBadge(b.belief), b.blocked && badge('blocked', `${TERM.blocked} · ${b.blocked}`),
    ...missingBefore(b).map(g => badge('risk high', 'nejdřív ' + g, NEEDS_EARLIER))].filter(Boolean);
  return `<article class="dt" data-key="${esc(b.key)}">
    <div class="dthead"><div class="dtwrap">${DETAIL_BACK}<div class="dttop">${cover(b.media, b.cache.author || '')}
      <div class="dtabout"><h2 class="dttitle" id="dttitle" tabindex="-1">${esc(detailName(b))}</h2>
        ${czt && en && czt !== en ? `<p class="dtalt">${esc(en)}</p>` : ''}
        <p class="dtauthor">${[esc(b.cache.author), esc(kind)].filter(Boolean).join(' · ')}</p>
        ${late(mapId, () => pitchOf(b.media))}
        ${badges.length ? `<div class="badges">${badges.join('')}</div>` : ''}
        <div class="cardacts">${planSlot(b.key)}${reviewButton(b.key, rv ? 'edit' : 'add')}</div></div></div></div></div>
    <div class="dtwrap dtbody">
      <p class="dtfault" id="dtfault" role="status" hidden>Část údajů o knize se nepodařilo načíst. <button type="button" class="linkish" data-detail-retry>Zkusit znovu</button></p>
      <div class="dtside">${detailPart('Kde si ji půjčit', detailWays(b))}${detailSeries(b)}</div>
      <div class="dtside">${detailWhy(b, rv)}
        ${b.flags & FLAG.tips ? `<section class="dtpart dttips">${late(mapId, () => tipsOf(b.media))}</section>` : ''}
        ${detailTags(b)}</div>
      ${mapHas(mapId) ? detailPart(TERM.similarBooks, `<div id="dtsimilar">${D.sim ? detailSimilar(b) : '<p role="status">Načítá se…</p>'}</div>
        <div class="dtlinks"><button type="button" class="tomap" data-detail-similar="books">Všechny podobné knihy</button>${
        b.flags & FLAG.similarAuthors ? `<button type="button" class="tomap" data-detail-similar="authors">${TERM.similarAuthors}</button>` : ''}${
        b.flags & FLAG.authorMap ? `<button type="button" class="tomap" data-toauthor="${esc(mapId)}">${TERM.authorMap}</button>` : ''}</div>`, ' id="dtnear"') : ''}
    </div></article>`;
}

// Both the borrow link and the edition need the details and the `where` file, or they would depend on which came first.
const detailLate = (b, draw, meanwhile = '') => lateFile(whereFile(b.key), () => late('c:' + b.key, draw, meanwhile), meanwhile);

function detailBorrow(b) {
  const text = url => url.startsWith(recordUrl('')) ? 'Otevřít na Knihovny.cz' : 'Otevřít v katalogu knihovny';
  return detailLate(b, () => {
    const url = borrowUrl(b);
    return url ? `<a class="route borrow" href="${esc(url)}" target="_blank" rel="noreferrer">${text(url)} ↗</a>` : '';
  }, `<span class="route borrow" aria-hidden="true">${text('')} ↗</span>`);
}

/** The libraries that hold a book in print, those in the region of the chosen one first; each with the record of an edition it has. */
function detailHolders(key) {
  const record = new Map(), near = l => !!Library.mine && l.region === Library.mine.region;
  ((WHERE.get(whereFile(key)) || {})[key] || []).forEach(e => e.l.forEach(i => { if (!record.has(i)) record.set(i, e.r); }));
  return [...record].filter(([i]) => Library.all[i]).map(([i, r]) => ({ ...Library.all[i], near: near(Library.all[i]), r }))
    .sort((x, y) => y.near - x.near || y.public - x.public || byCzech(x.region, y.region) || byCzech(x.town, y.town) || byCzech(x.name, y.name));
}

function detailHoldersHtml(b, title) {
  return lateFile(whereFile(b.key), () => {
    const all = detailHolders(b.key);
    if (!all.length) return '<p>Nevíme, které knihovny tuto knihu mají.</p>';
    const list = part => `<ul class="dtholders">${part.map(l => `<li><a href="${esc(recordUrl(l.r))}" target="_blank" rel="noreferrer">${esc(l.name)} ↗</a>
      <span>${esc(l.town)}${l.near ? ' · ve vašem kraji' : ''}</span></li>`).join('')}</ul>`;
    const rest = all.slice(DETAIL_HOLDERS);
    return `<h4>${title}</h4><p>V tisku ji má ${plural(all.length, 'knihovna', 'knihovny', 'knihoven')} ze sítě Knihovny.cz.</p>${list(all.slice(0, DETAIL_HOLDERS))}${
      rest.length ? `<details class="dtrest"><summary>Další knihovny: ${num(rest.length)}</summary>${list(rest)}</details>` : ''}`;
  }, '<p role="status">Načítá se…</p>');
}

function detailPrint(b) {
  const { mine } = Library, a = accessOf(b);
  if (Library.fault) return '<p>Teď nevíme, kdo tuto knihu půjčuje. Údaje knihoven se nepodařilo načíst.</p>';
  if (!mine) {
    return `<div class="dtway"><p>Vyberte si knihovnu a uvidíte, jestli ji má.</p><button type="button" class="rvbtn" data-library aria-haspopup="dialog">Vybrat knihovnu</button></div>
      <div class="dtway">${detailHoldersHtml(b, 'Kdo ji má')}</div>`;
  }
  if (a.mine) {
    return `<div class="dtway"><span class="badge held">${HELD_ICON}${ACCESS_LABEL.mine}</span>
      <p><b>${esc(mine.name)}</b>. Jestli je zrovna volná, ukáže katalog.</p>${detailBorrow(b)}
      ${withEdition(b, words => `<p class="edition"><b>Vydání</b> ${esc(words)}</p>`)}</div>`;
  }
  if (a.loan) {
    return `<div class="dtway loan"><span class="badge elsewhere">${LOAN_ICON}${ACCESS_LABEL.loan}</span>
      <p>Vaše knihovna ji nemá, ale může ji objednat z jiné. Cenu a podmínky vám řekne <b>${esc(mine.name)}</b>.</p></div>
      <div class="dtway">${detailHoldersHtml(b, 'Zajít si do knihovny, která ji má')}</div>`;
  }
  return `<div class="dtway"><span class="badge">Nevíme</span><p>${a.pending ? 'Tuto knihu jsme v knihovnách ještě nehledali.'
    : held(b.key) === false ? 'V tisku ji nemá žádná knihovna, o které víme.' : 'Nevíme, které knihovny tuto knihu mají.'}</p></div>`;
}

function detailWays(b) {
  if (libraryWaiting() || !Library.ready && !Library.fault) return '<p role="status">Zjišťujeme, kdo tuto knihu má…</p>';
  const ebook = !accessOf(b).ebook ? '' : `<div class="dtway"><a class="badge ebook" href="${esc(recordUrl(Library.ebooks[b.key]))}" target="_blank" rel="noreferrer">${ACCESS_LABEL.ebook} ↗</a>
    ${Library.mine?.ebooks ? '' : `<span class="ebookif">${EBOOK_IF}</span>`}</div>`;
  return detailPrint(b) + ebook;
}

function detailWhy(b, rv) {
  const score = (at, words) => `<p class="score ${at == null ? 'bN' : tone(at)}">${words}</p>`;
  if (rv) {
    return detailPart('Vaše hodnocení', score(rv.score ? WORD[rv.score] : null, rv.score ? SCORE_CS[rv.score] : TERM.noScore)
      + (rv.notes ? `<p class="why">${esc(rv.notes)}</p>` : ''));
  }
  if (b.taste) return detailPart(b.est && b.mid >= WORD.recommend ? 'Proč by vás mohla bavit' : 'Jak by vám mohla sednout', (b.est ? score(b.mid, rng(...b.est)) : '') + tasteBlock(b));
  return detailPart('Jak by vám mohla sednout', `<p>${tasteReady(D.taste.fit) ? 'O této knize toho víme příliš málo, abychom odhadli hodnocení.'
    : `Odhad ukážeme, až ohodnotíte aspoň ${TASTE_MIN_RATED} přečtených knih.`}</p>`);
}

function detailTags(b) {
  const profile = D.profiles['c:' + b.key], told = detailTold === b.key;
  const known = Object.entries(profile || {}).filter(([t]) => D.profileTags[t]).sort((x, y) => y[1] - x[1]).map(([t]) => D.profileTags[t]);
  // Most themes come from the profile, so they would stand here twice.
  const themes = b.tags.filter(t => TAGS[t] && !(profile && t in PROFILE_TAGS) && !known.some(k => k.label === TAGS[t])).map(t => ({ label: TAGS[t], group: 'Theme' }));
  const all = [...known, ...themes], shown = all.filter(t => told || !t.spoiler);
  const groups = MAP_GROUPS.map(([id, title]) => [title, shown.filter(t => t.group === id)]).filter(([, tags]) => tags.length);
  if (!all.length) return '';
  return `<section class="dtpart" id="dttags"><h3 tabindex="-1">Štítky</h3>
    <dl class="dttags">${groups.map(([title, tags]) => `<div><dt>${title}</dt><dd>${tags.map(t => badge('', t.label)).join('')}</dd></div>`).join('')}</dl>
    ${shown.length < all.length ? '<button type="button" class="linkish" data-detail-tell>Ukázat, co prozrazuje děj</button>' : ''}</section>`;
}

function detailSeries(b) {
  const s = D.series[D.seriesOf[b.key]];
  if (!s) return '';
  return detailPart(`${TERM.series}: ${esc(s.name)}`, `<ol class="vols">${s.members.map(({ book, n }) => {
    const rv = pageReview(book), word = rv ? (rv.score ? TERM.read : TERM.unfinished) : Library.mine ? accessWords(book) : '';
    return `<li${n ? ` value="${+n}"` : ''}>${book === b ? `<b aria-current="page">${esc(detailName(book))}</b>`
      : `<a href="${esc(detailLink('c:' + book.key))}">${esc(detailName(book))}</a>`}${word ? ` <span class="vr">· ${esc(word)}</span>` : ''}</li>`;
  }).join('')}</ol>`);
}

/** The unread books of other authors closest to a book, whatever the filters of the lists say. Needs mapReady(). */
function detailNearest(b) {
  const B = mapBuild(), p = B.byId.get('c:' + b.key);
  if (!p) return [];
  return B.books.filter(q => q !== p && !q.read && !q.row.blocked && !(p.authorRef && q.authorRef === p.authorRef) && detailLink(q.id))
    .map(q => [simDot(p, q), q]).filter(([sim]) => sim > 0).sort((x, y) => y[0] - x[0]).slice(0, DETAIL_SIMILAR).map(([, q]) => q);
}

const detailSimilar = b => `<ul class="dttiles">${detailNearest(b).map(q => `<li><a href="${esc(detailLink(q.id))}">${cover(q.row.media, q.author)}
    <b>${esc(q.title)}</b></a><span>${esc(q.author)}${q.isSeries ? ` · ${TERM.series.toLowerCase()}` : ''}</span></li>`).join('')}</ul>`;

function detailFill(b) {
  Promise.all([loadDetails(detailsFile('c:' + b.key)), loadWhere(whereFile(b.key))])
    .catch(() => { if (detailKey() === b.key && F('dtfault')) F('dtfault').hidden = false; });
}

function detailWatch(b) {
  detailNear?.disconnect();
  const box = F('dtsimilar');
  if (!box) return;
  if (D.sim) {
    // The data may have come for another book, while this one was already drawn without them.
    if (box.querySelector('[role="status"]')) box.innerHTML = detailSimilar(b);
    return;
  }
  detailNear = new IntersectionObserver(seen => {
    if (!seen.some(x => x.isIntersecting)) return;
    detailNear.disconnect();
    const draw = html => { if (detailKey() === b.key && F('dtsimilar')) F('dtsimilar').innerHTML = html(); };
    mapReady().then(() => draw(() => detailSimilar(b)),
      () => draw(() => '<p role="status">Podobné knihy se nepodařilo načíst. <button type="button" class="linkish" data-detail-retry>Zkusit znovu</button></p>'));
  }, { rootMargin: '200px 0px' });
  detailNear.observe(F('dtnear'));
}

document.addEventListener('cards-drawn', () => {
  const b = detailDrawn && detailBook(detailKey());
  if (!b) return;
  detailFill(b);
  detailWatch(b);
});

document.addEventListener('click', e => {
  const link = e.target.closest(`a[href^="${DETAIL_AT}"]`);
  if (link) {
    if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (link.hash !== location.hash) return detailKeep(link.closest('.card')?.dataset.key);
    // Following it would only wipe the state of this entry of the history, which the way back needs.
    e.preventDefault();
    if (MAP.world) mapCloseAuthor();
    return;
  }
  // A tab pressed while the data still load is the later choice.
  if (!D && e.target.closest('.tab')) detailAsked = null;
  if (!detailDrawn) return;
  const key = detailKey(), b = detailBook(key), similar = e.target.closest('[data-detail-similar]');
  if (similar) {
    mapAfter(similar, mapReady, () => {
      if (detailKey() !== key) return;
      detailKeep();
      // setView() takes over the current entry of the history, and the one of the book is to stay.
      history.pushState(null, '', location.hash);
      mapStart(similar.dataset.detailSimilar, 'c:' + key, true);
      detailKeep();
    });
  } else if (e.target.closest('[data-detail-back]')) {
    if (history.state?.app) history.back();
    else { scrollTo(0, 0); setView(state.view === 'similar' ? 'candidates' : state.view); }
  } else if (e.target.closest('[data-detail-search]')) {
    setView('candidates');
    if (PHONE.matches) fsOpen(true);
    else F('q').focus();
  } else if (e.target.closest('[data-detail-tell]')) {
    detailTold = key;
    F('dttags').outerHTML = detailTags(b);
    F('dttags').querySelector('h3').focus({ preventScroll: true });
  } else if (e.target.closest('[data-detail-retry]')) {
    F('dtfault').hidden = true;
    detailFill(b);
    detailWatch(b);
  }
});

// Before the listener of map.js, which would close the similar list into the list under the book.
document.addEventListener('click', e => {
  if (!MAP.from?.book || state.view !== 'similar' || !e.target.closest('[data-simclose]')) return;
  e.stopPropagation();
  history.back();
}, true);
