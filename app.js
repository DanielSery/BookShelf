F('theme').onclick = () => {
  const cur = document.documentElement.dataset.theme;
  const dark = cur ? cur === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.dataset.theme = dark ? 'light' : 'dark';
  store('bookshelf.theme', document.documentElement.dataset.theme);
};
document.querySelectorAll('.tab').forEach(t => t.onclick = () => { scrollTo(0, 0); setView(t.dataset.view); });
F('filters').addEventListener('input', e => {
  if (e.target.id === 'genre' || e.target.id === 'tag') {
    if (e.target.value) addTerm(e.target.value);
    e.target.value = '';
  }
  render();
  saveView();
});
F('filters').addEventListener('click', e => {
  const b = e.target.closest('[data-term-add], [data-term-drop], [data-term-join]');
  if (!b) return;
  const { termAdd, termDrop, termJoin } = b.dataset, box = b.closest('.terms');
  if (termAdd) { addTerm(termAdd); F('q').value = ''; }
  else if (termDrop) dropTerm(termDrop);
  else switchJoiner(termJoin);
  render();
  saveView();
  const again = termJoin && [...box.querySelectorAll('[data-term-join]')].find(x => x.dataset.termJoin === termJoin);
  (again || (PHONE.matches ? null : F(termAdd ? 'q' : 'tag')))?.focus({ preventScroll: true });
});
addEventListener('hashchange', () => {
  if (detailOpen(location.hash)) return;
  const v = location.hash.slice(1);
  if (canOpen(v) && v !== state.view) { scrollTo(0, 0); setView(v); }
});

const closePops = keep => document.querySelectorAll('details.pop[open]').forEach(d => {
  if (!d.contains(keep) && !(d.id === 'more' && document.body.classList.contains('fs-open'))) d.open = false;
});
document.addEventListener('click', e => {
  closePops(e.target);
  const more = e.target.closest('button[data-more]');
  if (!more) return;
  const p = more.previousElementSibling;
  more.textContent = p.classList.toggle('open') ? 'Show less' : 'Show more';
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  closePops(null);
  fsOpen(false);
});

// Installing matters on a phone, where the page otherwise lives in a browser tab. "Not now"
// waits a month; the iPhone hint, once acknowledged, never comes back.
const INSTALL = 'bookshelf.install', INSTALL_WAIT = 30 * 86400000;
const INSTALL_ICON = '<img src="icons/icon-192.png" alt="" width="44" height="44">';
const SHARE_ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-label="Share"><path d="M12 3v12"/><path d="m8 7 4-4 4 4"/><path d="M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1"/></svg>';
const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const standalone = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
const installWaiting = () => { const v = recall(INSTALL); return v === 'done' || (!!v && Date.now() - +v < INSTALL_WAIT); };
let installPrompt = null;

function installShow(kind) {
  const el = F('install');
  el.innerHTML = kind === 'ios'
    ? `${INSTALL_ICON}<div><b>Add Book shelf to your Home Screen</b>
        <ol><li>Tap <b>Share</b> ${SHARE_ICON} in the toolbar</li><li>Choose <b>Add to Home Screen</b></li></ol>
        <p>The app on your Home Screen keeps its own storage. Paste your GitHub token there once more before your first review.</p></div>
      <div class="instbtns"><button type="button" class="rvbtn" data-install="later">Not now</button>
        <button type="button" class="rvbtn primary" data-install="done">Got it</button></div>`
    : `${INSTALL_ICON}<div><b>Install Book shelf</b>
        <p>Open it from your home screen, full screen. It keeps the last shelf it loaded, so you can browse offline.</p></div>
      <div class="instbtns"><button type="button" class="rvbtn" data-install="later">Not now</button>
        <button type="button" class="rvbtn primary" data-install="go">Install</button></div>`;
  el.hidden = false;
}

const installHide = mark => { if (mark) store(INSTALL, mark); F('install').hidden = true; };

addEventListener('beforeinstallprompt', e => {
  if (IOS || !matchMedia('(pointer: coarse)').matches) return;
  e.preventDefault();
  installPrompt = e;
  if (!installWaiting()) installShow('android');
});
addEventListener('appinstalled', () => installHide('done'));
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-install]');
  if (!b) return;
  const act = b.dataset.install;
  if (act === 'later') return installHide(String(Date.now()));
  if (act === 'done' || !installPrompt) return installHide('done');
  installPrompt.prompt();
  const { outcome } = await installPrompt.userChoice;
  installPrompt = null;
  installHide(outcome === 'accepted' ? 'done' : String(Date.now()));
});

// Off this PC only: on localhost a cached copy would hide edits being made to the page.
if ('serviceWorker' in navigator && !LOOPBACK) navigator.serviceWorker.register('sw.js').catch(() => {});

async function boot() {
  document.dispatchEvent(new Event('app-start'));
  if (detailOpen(location.hash)) return;
  try {
    await load();
  } catch (e) {
    F('banners').innerHTML = `<div class="banner critical"><span class="mark">!</span><div>
      <b>Could not load the data.</b> ${esc(e.message)}${location.protocol === 'file:'
        ? '<br>Open the page over HTTP with <code>./serve.ps1</code>: <code>fetch</code> is blocked on <code>file://</code>.' : ''}</div></div>`;
    return;
  }
  const was = savedView(), linked = location.hash.slice(1);
  restoreView(canOpen(linked) ? { ...was, view: linked } : was);
  if (IOS && !standalone() && !installWaiting()) installShow('ios');
}
boot();
