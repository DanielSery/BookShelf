// The reading plan: what the reader wants to read, in their own order, and what they are reading now.
// Only with ACCOUNTS on. Every change waits for the server, as Reader does.

// held: a drawing waits until the reader lets go of the page; dragging and pressed say that they have not yet.
const PLAN = { ways: new Set(), busy: new Set(), timer: 0, held: false, dragging: false, pressed: false, release: 0 };
const PLAN_NEAR_DAYS = 7, PLAN_DATE_WAIT = 900, PLAN_CLICK_WAIT = 50, PLAN_READ_SHOWN = 5;
const PLAN_WAYS = { mine: 'V mé knihovně', loan: 'Meziknihovní výpůjčka', ebook: 'E-kniha z knihovny' };

const planIcon = (path, size = 18) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
const PLAN_ICON = {
  mark: planIcon('M6 3h12v18l-6-4.5L6 21z', 16), done: planIcon('M5 12l5 5 9-10', 20), up: planIcon('M6 15l6-6 6 6'), down: planIcon('M6 9l6 6 6-6'),
  grip: planIcon('M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01', 20),
};

/** The planned books of one state, or of both, in their order: [{ id, state, position, due, added_at }]. */
const planRows = state => Object.entries(Reader.plan).map(([id, entry]) => ({ id, ...entry })).filter(r => !state || r.state === state)
  .sort((a, b) => a.position - b.position || String(a.added_at).localeCompare(String(b.added_at)) || (a.id < b.id ? -1 : 1));

/** The position between two neighbours, either of which may be missing; null when no number is left between them. */
function planBetween(over, under) {
  if (over == null) return under == null ? 1 : under - 1;
  if (under == null) return over + 1;
  const middle = over + (under - over) / 2;
  return over < middle && middle < under ? middle : null;
}

/** The positions to save so that the book `id` stands at index `at` of the other rows: [[id, position]]. */
function planMoves(rows, id, at) {
  const others = rows.filter(r => r.id !== id), position = r => r && r.position;
  const between = planBetween(position(others[at - 1]), position(others[at]));
  if (between != null) return [[id, between]];
  const order = [...others.slice(0, at), rows.find(r => r.id === id), ...others.slice(at)];
  return order.map((r, i) => [r.id, i + 1]).filter(([, p], i) => order[i].position !== p);
}

const planEnd = () => planBetween(planRows().at(-1)?.position);

let planLast = Promise.resolve();

/** Runs a change after the ones before it, so that it starts from what they saved. Resolves to whether it was saved. */
function planRun(job) {
  const reader = rvReaderId();
  const run = planLast.then(async () => {
    // The account may still be loading.
    await readerRun(() => {});
    readerNeeded();
    if (reader && Reader.user.id !== reader) throw new Error('Mezitím se přihlásil někdo jiný, nic se neuložilo.');
    await job();
  });
  planLast = run.catch(() => {});
  return run.then(() => true, e => {
    // The account panel, which is open now, says the same.
    if (!e.signIn) rvToast(e.message);
    planDraw();
    return false;
  });
}

// For the taps that a second one would take back.
async function planOnce(id, job) {
  if (PLAN.busy.has(id)) return false;
  PLAN.busy.add(id);
  try { return await planRun(job); } finally { PLAN.busy.delete(id); }
}

const planPatch = (id, part) => Reader.plan[id] ? readerSavePlan(id, { ...Reader.plan[id], ...part }) : undefined;

const planTitle = id => (rvBook(id) || { title: 'Kniha' }).title;

const planUnread = members => members.map(m => m.book).filter(b => !pageReview(b)).map(b => 'c:' + b.key);

/** The book a card slot stands for. For a series the volume that is planned, else the first one not read yet. */
function planSlotId(key) {
  if (!key.startsWith('series:')) return D.byBook[key] ? 'c:' + key : null;
  const ids = planUnread((D.series[key.slice(7)] || { members: [] }).members);
  return ids.find(id => Reader.plan[id]) || ids[0] || null;
}

function planSlotHtml(key) {
  const id = planSlotId(key);
  if (!id) return '';
  const { state } = Reader.plan[id] || {};
  return state === 'reading' ? `<button type="button" class="rvopen planadd" data-plan="open|${esc(key)}">${PLAN_ICON.mark}Právě čtu</button>`
    : state ? `<button type="button" class="rvopen planadd planned" data-plan="out|${esc(key)}" aria-label="V plánu, odebrat z plánu">${PLAN_ICON.mark}V plánu</button>`
    : `<button type="button" class="rvopen planadd" data-plan="add|${esc(key)}" aria-label="Chci číst, přidat do plánu">${PLAN_ICON.mark}Chci číst</button>`;
}

function planSlots(root) {
  root.querySelectorAll('[data-planslot]').forEach(el => {
    const html = planSlotHtml(el.dataset.planslot);
    if (el.planHtml === html) return;
    const had = el.contains(document.activeElement);
    el.innerHTML = el.planHtml = html;
    if (had) el.querySelector('button')?.focus({ preventScroll: true });
  });
}

// What the plan holds is asked in the queue: a tap made while the account loads can be for a book planned already.
const planAdd = key => planOnce(key, async () => {
  const id = planSlotId(key);
  if (!id) return;
  const planned = Reader.plan[id];
  if (!planned) await readerSavePlan(id, { state: 'want', position: planEnd() });
  rvToast(`${planTitle(id)}: ${planned ? 'v plánu už je.' : 'přidáno do plánu.'}`);
});

const planOut = key => planOnce(key, async () => {
  const id = planSlotId(key);
  if (!id || (Reader.plan[id] || {}).state !== 'want') return;
  await readerSavePlan(id, null);
  rvToast(`${planTitle(id)}: v plánu už není.`);
});

/** Moves a wanted book before the book `under`, or behind the book `over`. Runs in the queue of planRun. */
async function planPlace(id, { over, under }) {
  const rows = planRows('want'), others = rows.filter(r => r.id !== id).map(r => r.id);
  const at = over ? others.indexOf(over) + 1 : others.indexOf(under);
  if (!rows.some(r => r.id === id) || at < 0 || (over && !at)) { planDraw(); return; }
  for (const [moved, position] of planMoves(rows, id, at)) await planPatch(moved, { position });
}

// The neighbour is looked up in the queue, so that two quick taps move a book by two.
const planStep = (id, up) => planRun(async () => {
  const shown = planRows('want').filter(r => planShows(r.id)).map(r => r.id), to = shown[shown.indexOf(id) + (up ? -1 : 1)];
  if (to) await planPlace(id, up ? { under: to } : { over: to });
});

/** After a saved rating: the book leaves the plan, and the next volume of its series takes its place. */
async function planFinish({ id, entry }) {
  const planned = Reader.plan[id];
  if (!planned) return;
  await planRun(async () => {
    try {
      await readerSavePlan(id, null);
    } catch (e) {
      throw new Error(`Hodnocení je uložené, ale kniha zůstala v plánu. ${e.message}`);
    }
    const next = entry.score && planNextVolume(id);
    if (!next) return;
    try {
      await readerSavePlan(next, { state: 'want', position: planned.position });
    } catch (e) {
      throw new Error(`Hodnocení je uložené, ale další svazek se do plánu nepřidal. ${e.message}`);
    }
    rvToast(`Hodnocení je uložené. V plánu je teď další svazek: ${planTitle(next)}.`);
  });
}

function planNextVolume(id) {
  const key = id.slice(2), series = id.startsWith('c:') && D.series[D.seriesOf[key]];
  if (!series) return null;
  const at = series.members.findIndex(m => m.key === key);
  const next = planUnread(series.members.slice(at + 1))[0];
  return next && !Reader.plan[next] ? next : null;
}

const planDays = due => Math.round((new Date(due + 'T00:00:00') - new Date(rvToday() + 'T00:00:00')) / 86400000);

function planDueNote(due) {
  if (!due) return '';
  const n = planDays(due), near = n <= PLAN_NEAR_DAYS;
  const left = n < 0 ? 'po termínu' : n === 0 ? 'dnes' : n === 1 ? 'zítra' : `za ${plural(n, 'den', 'dny', 'dní')}`;
  return `<span class="plandue${n < 0 ? ' late' : near ? ' near' : ''}">${esc(day(due))}${near ? ` · ${left}` : ''}</span>`;
}

function planDue(input) {
  clearTimeout(PLAN.timer);
  const id = input.dataset.planDue, { value } = input;
  // While a date is typed, the field gives none, or one of a year such as 0002.
  if (!input.planChanged || !Reader.plan[id] || input.validity.badInput || (value && value < '2000')) return;
  planRun(async () => {
    // Compared here, as a save before this one can still change the date.
    if (value === ((Reader.plan[id] || {}).due || '')) return;
    await planPatch(id, { due: value || null });
    const note = document.querySelector(`[data-plan-note="${CSS.escape(id)}"]`);
    if (note) note.innerHTML = planDueNote(value);
  });
}

const planWaysOn = () => Object.keys(PLAN_WAYS).filter(way => PLAN.ways.has(way) && Library.ready && (way === 'ebook' || Library.mine));

function planShows(id) {
  const on = planWaysOn(), b = D.byBook[id.slice(2)];
  if (!on.length) return true;
  if (!id.startsWith('c:') || !b) return false;
  const a = accessOf(b);
  return on.some(way => a[way]);
}

function planFilter() {
  const boxes = Object.entries(PLAN_WAYS).map(([way, label]) => `<label class="chk"><input type="checkbox" data-plan="way|${way}"${
    PLAN.ways.has(way) && (way === 'ebook' || !noLibrary()) ? ' checked' : ''}> ${label}</label>`).join('');
  return `<div class="planby" role="group" aria-labelledby="planbyname"><span id="planbyname">Dostupnost knih, které chci číst</span>${boxes}</div>
    ${planWaysOn().includes('loan') ? `<p class="loannote">${LOAN_NOTE}</p>` : ''}`;
}

/** What a row shows of a planned book, which may have left the shelf since. */
function planBook(id) {
  const b = id.startsWith('c:') ? D.byBook[id.slice(2)] : null, known = rvBook(id);
  if (!known) return { title: 'Kniha už není v nabídce', author: id.slice(2), media: {}, access: '', gone: true };
  return { title: known.title, author: [known.author, b && seriesName(b.cache.series)].filter(Boolean).join(' · '), media: known.media,
    access: b ? `<div class="access">${accessLabels(b)}</div>` : '' };
}

const planButton = (act, id, cls, text, label = '') =>
  `<button type="button" class="${cls}" data-plan="${act}|${esc(id)}"${label ? ` aria-label="${esc(label)}"` : ''}>${text}</button>`;

function planReadingCard({ id, due }) {
  const { title, author, media, access, gone } = planBook(id);
  return `<li class="plannow">${cover(media, title)}<div><span class="planstate">Právě čtu</span><h3>${esc(title)}</h3><span>${esc(author)}</span>${access}
    <label class="plandate">Vrátit do <input type="date" data-plan-due="${esc(id)}" value="${esc(due || '')}" min="2000-01-01" max="2099-12-31" aria-label="${esc('Vrátit do: ' + title)}"></label>
    <span data-plan-note="${esc(id)}" role="status">${planDueNote(due)}</span>
    <div class="planacts">${gone ? '' : planButton('finish', id, 'planfinish', PLAN_ICON.done + 'Dočteno, ohodnotit', 'Dočteno, ohodnotit: ' + title)}
      ${planButton('back', id, 'linkish', 'Zatím nečtu', 'Zatím nečtu: ' + title)}
      ${planButton('drop', id, 'linkish', TERM.remove, `${TERM.remove} z plánu: ${title}`)}</div></div></li>`;
}

function planWantRow({ id }, i, rows) {
  const { title, author, media, access, gone } = planBook(id);
  const step = (act, label, off) => `<button type="button" data-plan="${act}|${esc(id)}" aria-label="${esc(`${label}: ${title}`)}"${off ? ' disabled' : ''}>${PLAN_ICON[act]}</button>`;
  return `<li data-plan-row="${esc(id)}"><span class="plangrip" data-plan-grip title="Přetáhněte na jiné místo">${PLAN_ICON.grip}</span>${cover(media, title)}
    <div class="planwho"><b class="planname">${esc(title)}</b><span class="bk-author">${esc(author)}</span>${access}</div>
    <div class="planacts">${gone ? '' : planButton('start', id, 'rvbtn', 'Začít číst', 'Začít číst: ' + title)}
      ${planButton('drop', id, 'linkish', TERM.remove, `${TERM.remove} z plánu: ${title}`)}</div>
    <div class="plansteps">${step('up', 'Posunout výš', !i)}${step('down', 'Posunout níž', i === rows.length - 1)}</div></li>`;
}

function planWantList() {
  const all = planRows('want'), rows = all.filter(r => planShows(r.id)), hidden = all.length - rows.length;
  if (!all.length) return '<p>Zatím tu nic není. V <a href="#candidates">Tipech</a> stiskněte u knihy Chci číst.</p>';
  return `${rows.length ? `<ol class="planlist">${rows.map(planWantRow).join('')}</ol>` : ''}${hidden
    ? `<p class="rvhidden">Filtr skrývá další knihy: ${num(hidden)}. ${planButton('unfilter', '', 'linkish', 'Zobrazit všechny')}</p>` : ''}`;
}

function planReadList() {
  const rows = [...D.read.rows, ...D.books.filter(pageReview).map(pageReadRow)]
    .sort((a, b) => (b.at || '').localeCompare(a.at || '')).slice(0, PLAN_READ_SHOWN);
  return `<section class="planread" aria-labelledby="planreadh"><h3 id="planreadh">Přečtené</h3>
    <p>${rows.length ? 'Z těchto hodnocení počítáme vaše tipy.' : 'Zatím tu nemáte žádnou knihu.'}</p>
    <ul>${rows.map(r => `<li>${cover(r.media, r.title)}<div><b class="planname">${esc(r.title)}</b><span class="bk-author">${esc(r.notes || r.author)}</span></div>
      <span class="planscore ${r.score == null ? 'bN' : tone(r.score)}">${r.score == null ? TERM.noScore : band(r.score)}</span></li>`).join('')}</ul>
    <button type="button" class="rvbtn" data-rv-new>Přidat přečtenou knihu</button></section>`;
}

function planView() {
  setCount('');
  const waits = rvWaits() || (Reader.user ? '' : rvSignIn('Plán se ukládá k vašemu účtu, proto se nejdřív přihlaste.'));
  const head = '<h2 class="plantitle" tabindex="-1">Můj čtenářský plán</h2>';
  if (waits) return head + waits;
  const reading = planRows('reading');
  return `${head}<div class="plancols"><div class="planmain">${planFilter()}
    ${reading.length ? `<section aria-label="Právě čtu"><ul class="plannows">${reading.map(planReadingCard).join('')}</ul>
      <p class="plannote">Datum vrácení je jen vaše poznámka. Skutečný termín zná vaše knihovna.</p></section>` : ''}
    <section aria-labelledby="planwanth"><h3 id="planwanth">Chci číst</h3>${planWantList()}</section></div>${planReadList()}</div>`;
}

// Drawing again would take the dragged row, the half-typed date or the pressed button out of the page.
const planHeld = () => PLAN.dragging || PLAN.pressed || !!document.activeElement?.matches('[data-plan-due]');
const planCatchUp = () => { if (PLAN.held) planDraw(); };

// The click comes after the release.
function planRelease() {
  clearTimeout(PLAN.release);
  PLAN.release = setTimeout(() => { PLAN.pressed = false; planCatchUp(); }, PLAN_CLICK_WAIT);
}

/** Draws the plan again, or the buttons on the cards of another view. The focus stays on the control it was on. */
function planDraw() {
  if (!D) return;
  if (state.view !== 'plan') return planSlots(document);
  PLAN.held = planHeld();
  if (PLAN.held) return;
  const at = document.activeElement, { plan, planDue: due } = at && F('view').contains(at) ? at.dataset : {};
  render();
  if (!plan && !due) return;
  const [act, id] = (plan || '').split('|'), find = name => document.querySelector(`[data-plan="${CSS.escape(`${name}|${id}`)}"]:enabled`);
  // At either end of the list the button just used is off, and a removed row takes its buttons with it.
  const again = due ? document.querySelector(`[data-plan-due="${CSS.escape(due)}"]`) : find(act) || (act === 'up' && find('down')) || (act === 'down' && find('up'));
  (again || document.querySelector('.plantitle'))?.focus({ preventScroll: true });
}

const PLAN_ACTS = {
  add: planAdd,
  out: planOut,
  open: () => { mapCloseAuthor(); scrollTo(0, 0); setView('plan'); },
  up: id => planStep(id, true),
  down: id => planStep(id, false),
  start: id => planOnce(id, () => planPatch(id, { state: 'reading' })),
  back: id => planOnce(id, () => planPatch(id, { state: 'want', due: null })),
  drop: id => planOnce(id, () => readerSavePlan(id, null)),
  finish: id => { if (!RV) rvOpen(id.startsWith('c:') ? id.slice(2) : id); },
  unfilter: () => { PLAN.ways.clear(); planDraw(); },
};

function planWay(box, way) {
  if (way !== 'ebook' && noLibrary()) {
    box.checked = false;
    libraryPick();
    return;
  }
  if (box.checked) PLAN.ways.add(way); else PLAN.ways.delete(way);
  planDraw();
}

// Works for a mouse and a finger alike, which the drag and drop of the browser does not.
function planDrag(e) {
  const row = e.target.closest('[data-plan-row]'), list = row.parentElement, grab = e.clientY - row.getBoundingClientRect().top;
  const before = row.previousElementSibling;
  let y = e.clientY, on = PLAN.dragging = true;
  e.preventDefault();
  row.setPointerCapture(e.pointerId);
  row.classList.add('dragged');
  const middle = el => { const { top, height } = el.getBoundingClientRect(); return top + height / 2; };
  function follow() {
    if (!on) return;
    // Another drawing of the page took the row away, and its pointerup with it.
    if (!row.isConnected) { end(false); return; }
    const edge = 90;
    if (y < edge) scrollBy(0, -8); else if (y > innerHeight - edge) scrollBy(0, 8);
    // The neighbours move around the row, as a row taken out of the page would lose the pointer.
    const over = row.previousElementSibling, under = row.nextElementSibling, top = y - grab, bottom = top + row.offsetHeight;
    if (over && top < middle(over)) list.insertBefore(over, row.nextSibling);
    else if (under && bottom > middle(under)) list.insertBefore(under, row);
    row.style.transform = '';
    row.style.transform = `translateY(${y - grab - row.getBoundingClientRect().top}px)`;
    requestAnimationFrame(follow);
  }
  function end(save) {
    if (!on) return;
    on = PLAN.dragging = false;
    row.classList.remove('dragged');
    row.style.transform = '';
    if (!row.isConnected) return;
    const over = row.previousElementSibling, under = row.nextElementSibling;
    if (!save) planDraw();
    else if (over !== before) {
      // The answer to this save draws the list; an earlier drawing would show the old order for a moment.
      PLAN.held = false;
      planRun(() => planPlace(row.dataset.planRow, over ? { over: over.dataset.planRow } : { under: under.dataset.planRow }));
    }
  }
  row.addEventListener('pointermove', m => { y = m.clientY; });
  row.addEventListener('pointerup', () => end(true));
  row.addEventListener('pointercancel', () => end(false));
  requestAnimationFrame(follow);
}

if (ACCOUNTS) {
  document.addEventListener('app-start', () => {
    document.querySelector('.tab[data-view="plan"]').hidden = false;
    readerOn(planDraw);
  });
  document.addEventListener('cards-drawn', e => planSlots(e.detail));
  document.addEventListener('review-saved', e => { planFinish(e.detail); });
  document.addEventListener('click', e => {
    const b = e.target.closest('button[data-plan]');
    if (!b) return;
    const at = b.dataset.plan.indexOf('|');
    PLAN_ACTS[b.dataset.plan.slice(0, at)](b.dataset.plan.slice(at + 1));
  });
  document.addEventListener('change', e => {
    const { plan = '', planDue: due } = e.target.dataset;
    if (plan.startsWith('way|')) planWay(e.target, plan.slice(4));
    if (!due) return;
    e.target.planChanged = true;
    clearTimeout(PLAN.timer);
    PLAN.timer = setTimeout(() => planDue(e.target), PLAN_DATE_WAIT);
  });
  document.addEventListener('focusout', e => {
    if (!e.target.dataset.planDue) return;
    planDue(e.target);
    // The focus is not at its next place yet, and a press that moved it there may still last.
    setTimeout(planCatchUp, PLAN_CLICK_WAIT);
  });
  document.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    clearTimeout(PLAN.release);
    PLAN.pressed = true;
    if (e.target.closest('[data-plan-grip]')) planDrag(e);
  });
  for (const type of ['pointerup', 'pointercancel']) document.addEventListener(type, planRelease);
}
