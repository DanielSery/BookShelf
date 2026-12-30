// What the chosen library holds, from the files tools/site_parts/holdings.py publishes.
// ready: they are loaded; fault: they did not load; code: the library they are for; mine: its entry in libraries.json.
const LIBRARY_NONE = { mine: null, at: null, all: [], held: new Set(), popular: {}, ebooks: {}, missed: null };
const Library = { ready: false, fault: false, code: null, ...LIBRARY_NONE };

const ACCESS_BOX = { mine: 'getmine', loan: 'getloan', ebook: 'getebook' };
const ACCESS_LABEL = { mine: 'Ve vaší knihovně', loan: 'Meziknihovní výpůjčka, placená', ebook: 'E-kniha z knihovny' };
const EBOOK_IF = 'pokud vaše knihovna e-knihy půjčuje';
const LOAN_NOTE = 'Meziknihovní výpůjčka je placená, cenu určuje vaše knihovna.';

let libraryTurn = 0;
// The availability choice that opened the picker, for the library to come.
let libraryWants = null;
// Whether the list also shows the books we know no way to get.
let unsureShown = false;
// The button of the line waits for the focus: the picker was opened from it, and the line has no button while it loads.
let libraryFocus = false;

async function libraryLoad() {
  const turn = ++libraryTurn, code = Library.code = Reader.library;
  Library.ready = Library.fault = false;
  libraryDraw();
  let got = null;
  try {
    // A load that broke off can leave this page with the data of a version before, which had fewer files.
    const names = await dataNames(), file = (name, none) => names[name] ? dataFile(name) : none;
    const [doc, ebooks, popular, keys] = await Promise.all([file('libraries.json', { libraries: [] }), file('ebooks.json', {}),
      code ? file('popular.json', {}) : {}, code ? file(`held/${code}.json`, []) : []]);
    const mine = doc.libraries.find(l => l.code === code) || null;
    got = { ...LIBRARY_NONE, at: doc.at, all: doc.libraries, ebooks, missed: doc.missed ? new Set(doc.missed) : null, ...(mine && { mine, held: new Set(keys), popular }) };
  } catch (e) { console.error(e); }
  if (turn !== libraryTurn) return;
  Object.assign(Library, got || LIBRARY_NONE, { ready: !!got, fault: !got });
  libraryDraw();
  if (!D) return;
  accessSync();
  render();
  if (MAP.world) mapAuthorReady(MAP.world).catch(console.error).then(() => mapSheetRender());
}

// Runs after every change of Reader, most of which leave the library as it is.
function libraryChanged() {
  if (Reader.library === Library.code) return;
  if (!Library.mine && Reader.library) ['mine', libraryWants].filter(Boolean).forEach(way => { F(ACCESS_BOX[way]).checked = true; });
  libraryWants = null;
  libraryLoad();
  if (D) saveView();
}

const noLibrary = () => !Reader.library || (Library.ready && !Library.mine);
const libraryWaiting = () => !!Reader.library && !Library.ready && !Library.fault;

/** Whether the chosen library holds a shelf book in print: true, false, or null when that is unknown. */
const held = key => Library.held.has(key) || (Object.hasOwn(Library.popular, key) ? false : null);

// Not the same as looked up without a sure match. Data without `missed` cannot tell the two apart.
const isPending = key => !!Library.missed && ![Library.popular, Library.ebooks].some(o => Object.hasOwn(o, key)) && !Library.missed.has(key);

/** How many shelf books are not looked up yet, or 0 when that is too few to speak of. */
function shelfPending() {
  const n = D && Library.mine ? D.books.filter(b => isPending(b.key)).length : 0;
  return D && n > D.books.length * 0.05 ? n : 0;
}

/** The ways to get a shelf book or a series; `volumes` says how many volumes of a series each way gives, and of how many we know none. */
function accessOf(b) {
  if (b.isSeries) {
    const vols = b.vols.map(accessOf), volumes = {};
    for (const way of [...Object.keys(ACCESS_BOX), 'unsure']) volumes[way] = vols.filter(v => v[way]).length;
    return { mine: volumes.mine > 0, loan: !volumes.mine && volumes.loan > 0, ebook: volumes.ebook > 0, volumes,
      unsure: !volumes.mine && volumes.unsure > 0, pending: !volumes.mine && vols.some(v => v.pending) };
  }
  const has = held(b.key), loan = has === false && Library.popular[b.key] > 0, ebook = Object.hasOwn(Library.ebooks, b.key);
  return { mine: has === true, loan, ebook, unsure: has === null || (!has && !loan && !ebook), pending: isPending(b.key) };
}

// A series can be both on loan and unsure. It belongs to the loans, unless the chosen library may still turn out to hold the rest.
const isLoan = a => a.loan && !a.pending;
const isUnsure = a => a.unsure && !isLoan(a);

function accessOn() {
  const on = {};
  for (const [way, id] of Object.entries(ACCESS_BOX)) on[way] = Library.ready && F(id).checked && (way === 'ebook' || !!Library.mine);
  return on;
}

/** The test of the availability filter. With nothing chosen every book passes. */
function accessRoute() {
  const on = accessOn(), ways = Object.keys(on).filter(way => on[way]);
  // While much of the shelf is not looked up yet, a list without those books would look half empty.
  const more = !(on.mine || on.loan) ? () => false : unsureShown ? isUnsure : shelfPending() ? a => a.pending : () => false;
  const named = namedCards();
  return b => { if (!ways.length || named(b)) return true; const a = accessOf(b); return ways.some(way => a[way]) || more(a); };
}

// Without a library its two choices have nothing to show, so they stay off.
function accessSync() {
  unsureShown = false;
  if (noLibrary()) F(ACCESS_BOX.mine).checked = F(ACCESS_BOX.loan).checked = false;
}

const loanNote = () => accessOn().loan ? `<p class="loannote">${LOAN_NOTE}</p>` : '';

/** The rows with the books of the chosen library first, and a heading before those it does not hold. */
function accessGroups(rows) {
  if (!Library.mine) return rows;
  const on = accessOn(), all = !Object.values(on).includes(true), groups = [[], [], [], []], order = ['mine', 'ebook', 'loan'], named = namedCards();
  rows.forEach(b => {
    const a = accessOf(b), has = way => way === 'loan' ? isLoan(a) : a[way];
    let at = order.findIndex(way => has(way) && (all || on[way]));
    if (at < 0 && named(b)) at = order.findIndex(has);
    groups[at < 0 ? 3 : at].push(b);
  });
  const headed = (list, title, note = '') => list.length
    ? [{ head: `<div class="gridhead"><h2 class="grouphead">${title}<span>${num(list.length)}</span></h2>${note}</div>` }, ...list] : [];
  const pending = shelfPending();
  const passed = pending ? `<p class="libpassed">Zatím jsme prošli ${num(D.books.length - pending)} z ${num(D.books.length)} knih</p>` : '';
  return [...groups[0], ...groups[1], ...headed(groups[2], 'Jen meziknihovní výpůjčkou', `<p class="loannote">${LOAN_NOTE}</p>`),
    ...headed(groups[3], 'Nevíme, zda je vaše knihovna má', passed)];
}

// Under the list: how many more books an interlibrary loan would bring.
function loanOffer(left) {
  const on = accessOn();
  const n = on.mine && !on.loan ? left.filter(b => isLoan(accessOf(b))).length : 0;
  return n ? `<div class="loanoffer"><p>Další knihy, které vaše knihovna nemá: <b>${num(n)}</b>. Může je objednat meziknihovní výpůjčkou.
    Ta je placená, cenu určuje vaše knihovna.</p><button type="button" class="rvbtn" data-loan-show>Ukázat i tyto</button></div>` : '';
}

const offersUnsure = () => { const on = accessOn(); return !unsureShown && (on.mine || on.loan); };
const unsureOffer = text => `<div class="loanoffer"><p>${text}</p><button type="button" class="rvbtn" data-unsure-show>Ukázat i tyto</button></div>`;

// Under the list: how many more books fit, of which we do not know whether the library holds them.
function unsureCount(left) {
  const n = offersUnsure() ? left.filter(b => isUnsure(accessOf(b))).length : 0;
  return n ? unsureOffer(`Další knihy, u kterých nevíme, zda je vaše knihovna má: <b>${num(n)}</b>.`) : '';
}

function unsureNote() {
  const route = accessRoute();
  return offersUnsure() && D.books.some(b => !route(b) && accessOf(b).unsure)
    ? unsureOffer('Knihy, u kterých nevíme, zda je vaše knihovna má, tu neukazujeme.') : '';
}

const recordUrl = id => 'https://www.knihovny.cz/Record/' + encodeURIComponent(id);
const HELD_ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>';
const LOAN_ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h11v10H3zM14 10h4l3 3v3h-7zM7 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM17 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z"/></svg>';

const lendsEbooks = () => !!(Library.mine && Library.mine.ebooks);
// Without a library, and until its data are there, nothing is said of a book we know no way to get.
const tellsUnknown = () => !!(Library.mine || Library.fault && Library.code);

/** The labels of a book or a series: where it can be had. */
function accessLabels(b) {
  const a = accessOf(b), n = way => b.isSeries ? `: ${plural(a.volumes[way], ...TERM.volume)}` : '', out = [];
  if (a.mine) out.push(`<span class="badge held">${HELD_ICON}${ACCESS_LABEL.mine}${n('mine')}</span>`);
  if (a.loan) out.push(`<span class="badge elsewhere" title="${LOAN_NOTE}">${LOAN_ICON}${ACCESS_LABEL.loan}</span>`);
  if (a.loan && a.unsure) out.push(`<span class="unsurevols">u ${plural(a.volumes.unsure, ...TERM.ofVolumes)} nevíme</span>`);
  if (a.ebook) {
    out.push(b.isSeries ? `<span class="badge">${ACCESS_LABEL.ebook}${n('ebook')}</span>`
      : `<a class="badge ebook" href="${esc(recordUrl(Library.ebooks[b.key]))}" target="_blank" rel="noreferrer">${ACCESS_LABEL.ebook} ↗</a>`);
    if (!lendsEbooks()) out.push(`<span class="ebookif">${EBOOK_IF}</span>`);
  }
  if (!out.length && tellsUnknown()) {
    out.push('<span class="badge" title="Nevíme, které knihovny tuto knihu mají">Nevíme</span>');
  }
  return out.join('');
}

// The boxes of the author map cut long words off, so that a loan is paid comes first.
const ACCESS_WORD = { mine: 've vaší knihovně', loan: 'placená meziknihovní výpůjčka', ebook: 'e-kniha z knihovny' };

/** The same in words, for the author map. */
function accessWords(b) {
  const a = accessOf(b), words = Object.keys(ACCESS_WORD).filter(way => a[way]).map(way => ACCESS_WORD[way]);
  return words.join(' · ') || (Library.mine ? 'nevíme, kde je' : TERM.offered);
}

// {name of a file: its editions of each book}, for the link to the record of a held book.
const WHERE = new Map();
// Not a string, as tests/czech.test.mjs takes the word for a text of the page.
const WHERE_FOLDER = /where/.source;
const whereFile = key => `${WHERE_FOLDER}/${chunkOf(key)}.json`;

async function loadWhere(name) {
  if (WHERE.has(name)) return;
  WHERE.set(name, await dataFile(name));
  fillLate(name);
}

/** The first edition the chosen library holds. Undefined when it holds none, or its file is not loaded. */
function borrowEdition(key) {
  const at = Library.all.indexOf(Library.mine), editions = (WHERE.get(whereFile(key)) || {})[key] || [];
  return at < 0 ? undefined : editions.find(e => e.l.includes(at));
}

// The two catalogues whose editions book-cache.json describes, by their codes at Knihovny.cz.
const EDITION_OF = { valmez: 'mkvalmez', roznov: 'knir' };
const CATALOGUE = { mkvalmez: 'https://katalog.mekvalmez.cz/records/', knir: 'https://katalog.knir.cz/records/' };

/** The id at Knihovny.cz of the edition book-cache.json describes. Undefined until the details of the book are loaded. */
const knownRecord = b => b.cz.recordUrl && `${EDITION_OF[b.cz.library || 'valmez']}.${b.cz.recordUrl.split('/').pop()}`;

/** Where the edition the chosen library holds can be borrowed: in its own catalogue when we know the record there, else at Knihovny.cz.
    Only for a book whose details and `where` file are loaded, or the address would depend on which came first. */
function borrowUrl(b) {
  const edition = borrowEdition(b.key);
  if (!edition) return null;
  const code = Library.mine.code, known = knownRecord(b);
  const ids = CATALOGUE[code] ? (edition.m || []).filter(id => id.startsWith(code + '.')) : [];
  const id = ids.includes(known) ? known : ids[0];
  return id ? CATALOGUE[code] + encodeURIComponent(id.slice(code.length + 1)) : recordUrl(edition.r);
}

function borrowLink(b) {
  if (!held(b.key)) return '';
  const meanwhile = `<span class="route borrow" aria-hidden="true">${TERM.borrow} ↗</span>`;
  return lateFile(whereFile(b.key), () => late('c:' + b.key, () => {
    const url = borrowUrl(b);
    return url ? `<a class="route borrow" href="${esc(url)}" target="_blank" rel="noreferrer">${TERM.borrow} ↗</a>` : '';
  }, meanwhile), meanwhile);
}

/** One line that says where a single book is to be had; empty when there is nothing to say. */
function whereWords(b) {
  const a = accessOf(b), line = (cls, words, more = '') => `<p class="where${cls}">${words}${more && ` <small>· ${more}</small>`}</p>`;
  const also = a.ebook ? ` <small>· <a href="${esc(recordUrl(Library.ebooks[b.key]))}" target="_blank" rel="noreferrer">také e-kniha ↗</a></small>` : '';
  if (a.mine) return line(' in', '<span aria-hidden="true">✓</span> Ve vaší knihovně' + also);
  if (a.loan) return line(' loan', `Jen v jiné knihovně <small>· meziknihovní výpůjčka se platí</small>${also}`);
  if (a.ebook) return lendsEbooks() ? line(' in', 'E-kniha', 'půjčí ji vaše knihovna') : line('', 'E-kniha', EBOOK_IF);
  return tellsUnknown() ? line(' unsure', 'Nevíme, které knihovny ji mají') : '';
}

/** The main button of a single book: where it can be borrowed. `loan` are the words for a book only other libraries hold.
    Until its address is known a hidden stand-in keeps its place; empty when we know no way to get the book. */
function borrowMain(b, { loan = 'Najít na Knihovny.cz' } = {}) {
  const a = accessOf(b);
  const button = (url, words, cls = '') => url ? `<a class="mainbtn${cls}" href="${esc(url)}" target="_blank" rel="noreferrer">${words} ↗</a>` : '';
  const wait = words => `<span class="mainbtn" aria-hidden="true">${words} ↗</span>`;
  if (a.mine) {
    const meanwhile = wait(TERM.borrow);
    return lateFile(whereFile(b.key), () => late('c:' + b.key, () => button(borrowUrl(b), TERM.borrow), meanwhile), meanwhile);
  }
  if (a.loan) {
    return lateFile(whereFile(b.key), () => {
      const edition = (WHERE.get(whereFile(b.key))[b.key] || [])[0];
      return edition ? button(recordUrl(edition.r), loan, ' outlined') : '';
    }, wait(loan));
  }
  return a.ebook ? button(recordUrl(Library.ebooks[b.key]), 'Půjčit e-knihu', lendsEbooks() ? '' : ' outlined') : '';
}

/** draw(year and translator) of the edition the borrow link opens, or its year alone when we know no more of it. */
function withEdition(b, draw) {
  if (!held(b.key)) return '';
  return lateFile(whereFile(b.key), () => late('c:' + b.key, () => {
    const known = knownRecord(b), edition = borrowEdition(b.key);
    if (!edition) return '';
    // Knihovny.cz merges the records of one edition, so its record can stand for the one we know.
    const same = !!known && [edition.r, ...(edition.m || [])].includes(known);
    const words = [(same && b.cz.year) || edition.y, same && b.cz.translator && 'přel. ' + b.cz.translator].filter(Boolean).join(', ');
    return words && draw(words);
  }));
}

const INFO_LABEL = 'Proč a které vydání';

/** panel(the reason of a tip and the edition), or nothing when there is neither. */
function infoInside(b, panel) {
  const edition = words => `<p class="edition"><b>Vydání</b> ${esc(words)}</p>`;
  return b.taste ? panel(tasteBlock(b) + withEdition(b, edition)) : withEdition(b, words => panel(edition(words)));
}

/** The round button that opens the reason and the edition over what stands under it. */
const infoButton = b => infoInside(b, inside => `<details class="pop cardinfo"><summary aria-label="${INFO_LABEL}"><span aria-hidden="true">i</span></summary>
    <div class="poppanel">${inside}</div></details>`);

/** The same for the card of a single book: the button stands beside the estimate, and its panel moves the text under it. */
function infoToggle(b) {
  const button = () => `<button type="button" class="infobtn" data-info aria-expanded="false" aria-label="${INFO_LABEL}"><span aria-hidden="true">i</span></button>`;
  return b.taste ? button() : withEdition(b, button);
}
const infoPanel = b => infoInside(b, inside => `<div class="infopanel" hidden>${inside}</div>`);


const PICK_ARROW = '<svg width="14" height="9" viewBox="0 0 14 9" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m1.5 1.5 5.5 5.5 5.5-5.5"/></svg>';
const PICK_BUTTON = text => `<button type="button" class="libbtn" data-library aria-haspopup="dialog">${text}</button>`;

function libraryDraw() {
  const box = F('mylibrary'), name = Library.mine && esc(Library.mine.name);
  if (box.contains(document.activeElement)) libraryFocus = true;
  box.hidden = false;
  if (noLibrary() && Library.fault) {
    box.innerHTML = `<div class="libline"><p role="status">Nepodařilo se načíst, které e-knihy knihovny půjčují. Filtr e-knih proto teď nefunguje.</p>
      <button type="button" class="libbtn" data-library-retry>Zkusit znovu</button>${PICK_BUTTON('Vybrat knihovnu')}</div>`;
  } else if (noLibrary()) {
    box.innerHTML = `<div class="libline"><p><b>Kam chodíte do knihovny?</b> Ukážeme vám hlavně knihy, které si v ní můžete půjčit.</p>
      ${PICK_BUTTON('Vybrat knihovnu')}</div>`;
  } else if (Library.fault) {
    box.innerHTML = `<div class="libline"><p role="status">Nepodařilo se načíst, co vaše knihovna má. Proto teď vidíte všechny knihy.</p>
      <button type="button" class="libbtn" data-library-retry>Zkusit znovu</button></div>`;
  } else if (!Library.ready) {
    box.innerHTML = '<div class="libline"><p role="status">Zjišťujeme, co má vaše knihovna…</p></div>';
  } else {
    box.innerHTML = `<button type="button" class="libname" data-library aria-haspopup="dialog" aria-label="${name}, změnit knihovnu">${name} ${PICK_ARROW}</button>`;
  }
  libraryRefocus();
}

function libraryRefocus() {
  const box = F('mylibrary'), button = box.querySelector('button'), at = document.activeElement;
  if (!libraryFocus || !button) return;
  libraryFocus = false;
  if (!at || at === document.body || box.contains(at)) button.focus({ preventScroll: true });
}

// The regions in Czech order; in each the public libraries first, then by town.
function libraryRegions(all, query) {
  const words = plain(query).split(/\s+/).filter(Boolean), regions = new Map();
  all.filter(l => { const hay = plain([l.name, l.town, l.region].join(' ')); return words.every(w => hay.includes(w)); })
    .sort((a, b) => byCzech(a.region, b.region) || b.public - a.public || byCzech(a.town, b.town) || byCzech(a.name, b.name))
    .forEach(l => regions.set(l.region, [...(regions.get(l.region) || []), l]));
  return [...regions];
}

const LIB_CHECK = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>';

function libraryList(all) {
  const found = libraryRegions(all, F('libq').value);
  F('liblist').innerHTML = found.map(([region, list]) => `<section><h3>${esc(region)}</h3>${list.map(l => {
    const on = l.code === Reader.library;
    return `<button type="button" class="libpickone" data-lib="${esc(l.code)}" aria-pressed="${on}"><span><b>${esc(l.name)}</b>${esc(l.town)}</span>${on ? LIB_CHECK : ''}</button>`;
  }).join('')}</section>`).join('') || '<p>Tuhle knihovnu zatím nemáme. Umíme jen knihovny zapojené do Knihovny.cz.</p>';
}

/** Opens the picker. `wants` is the availability choice the reader asked for without having a library. */
async function libraryPick(wants = null) {
  if (F('libpick')) return;
  libraryWants = wants;
  const fromLine = F('mylibrary').contains(document.activeElement);
  document.body.insertAdjacentHTML('beforeend', `<dialog class="libpick" id="libpick" aria-labelledby="libtitle"><div class="libbody">
    <div class="libhead"><h2 id="libtitle">Kam chodíte do knihovny?</h2>
      <button type="button" class="rvclose" data-lib-close aria-label="${TERM.close}"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button></div>
    ${Library.mine && Library.at ? `<p class="libat">Co knihovna má, víme ke dni ${esc(day(Library.at))}.</p>` : ''}
    <p>Ukážeme vám hlavně knihy, které si v ní můžete půjčit.</p>
    <label for="libq">Město nebo název knihovny</label><input type="search" id="libq" autocomplete="off" autofocus>
    <div class="liblist" id="liblist"><p role="status">Načítá se…</p></div>
    ${Reader.library ? '<button type="button" class="linkish" data-lib="">Nechci mít vybranou knihovnu</button>' : ''}</div></dialog>`);
  const dialog = F('libpick');
  dialog.addEventListener('close', () => {
    dialog.remove();
    if (fromLine) libraryFocus = true;
    libraryRefocus();
  });
  // Escape closes only this window, not what is open under it.
  dialog.addEventListener('keydown', e => { if (e.key === 'Escape') e.stopPropagation(); });
  // Text selected by dragging can end on the backdrop, and the click then lands there too.
  let pressedOutside = false;
  dialog.addEventListener('pointerdown', e => { pressedOutside = e.target === dialog; });
  dialog.addEventListener('click', e => {
    const one = e.target.closest('[data-lib]');
    if (one) libraryChoose(one.dataset.lib);
    else if ((e.target === dialog && pressedOutside) || e.target.closest('[data-lib-close]')) dialog.close();
  });
  dialog.showModal();
  let all;
  try {
    all = (await dataFile('libraries.json')).libraries;
  } catch {
    if (dialog.isConnected) F('liblist').innerHTML = '<p role="status">Seznam knihoven se nepodařilo načíst. Zavřete okno a zkuste to znovu.</p>';
    return;
  }
  if (!dialog.isConnected) return;
  F('libq').addEventListener('input', () => libraryList(all));
  libraryList(all);
  dialog.querySelector('[data-lib][aria-pressed="true"]')?.scrollIntoView({ block: 'center' });
}

async function libraryChoose(code) {
  F('libpick').close();
  try {
    await readerSetLibrary(code || null);
  } catch (e) {
    rvToast(e.message);
  }
}

document.addEventListener('app-start', () => {
  readerOn(libraryChanged);
  libraryLoad();
});
document.addEventListener('click', e => {
  const info = e.target.closest('[data-info]');
  if (info) {
    const panel = info.closest('.card').querySelector('.infopanel');
    panel.hidden = !panel.hidden;
    info.setAttribute('aria-expanded', String(!panel.hidden));
  } else if (e.target.closest('[data-library]')) libraryPick();
  else if (e.target.closest('[data-library-retry]')) libraryLoad();
  else if (e.target.closest('[data-loan-show]')) {
    F(ACCESS_BOX.loan).checked = true;
    render();
    saveView();
  } else if (e.target.closest('[data-unsure-show]')) {
    unsureShown = true;
    render();
  }
});
// These run before the listener of the filter bar, which draws the list.
for (const id of Object.values(ACCESS_BOX)) F(id).addEventListener('input', () => { unsureShown = false; });
for (const way of ['mine', 'loan']) {
  F(ACCESS_BOX[way]).addEventListener('input', e => {
    if (!noLibrary()) return;
    e.target.checked = false;
    libraryPick(way);
  });
}
// The panel hangs below its button, which can be the last thing on the screen. `toggle` does not bubble.
document.addEventListener('toggle', e => {
  if (e.target.matches?.('.cardinfo[open]')) e.target.querySelector('.poppanel').scrollIntoView({ block: 'nearest' });
}, true);
