F('theme').onclick = () => {
  const cur = document.documentElement.dataset.theme;
  const dark = cur ? cur === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.dataset.theme = dark ? 'light' : 'dark';
  store('bookshelf.theme', document.documentElement.dataset.theme);
};
document.querySelectorAll('.tab').forEach(t => t.onclick = () => { scrollTo(0, 0); setView(t.dataset.view); });
F('filters').addEventListener('input', e => {
  if (e.target.id === 'q' && searchTyped()) return;
  render();
  saveView();
});
F('filters').addEventListener('click', e => {
  const b = e.target.closest('[data-term-drop], [data-term-mode]');
  if (!b) return;
  const { termDrop, termMode } = b.dataset, chips = () => [...F('terms').querySelectorAll('.termname')];
  const at = chips().findIndex(x => x.dataset.termMode === termDrop), now = termDrop ? dropTerm(termDrop) : switchTerm(termMode);
  render();
  saveView();
  const left = chips(), next = termDrop ? left[at] || left.at(-1) : left.find(x => x.dataset.termMode === now);
  if (next) next.focus({ preventScroll: true });
  else searchFocus();
});
// On a phone the further filters are a panel over the page.
F('more').addEventListener('click', e => {
  if (!PHONE.matches) return;
  if (e.target.closest('summary')) { e.preventDefault(); fsOpen('more'); }
  // The shade around the panel belongs to the element itself.
  else if (e.target === F('more')) fsOpen(false);
});
addEventListener('hashchange', () => {
  if (detailOpen(location.hash)) return;
  const v = location.hash.slice(1);
  if (canOpen(v) && v !== state.view) { scrollTo(0, 0); setView(v); }
});

const closePops = keep => document.querySelectorAll('details.pop[open]').forEach(d => {
  if (!d.contains(keep) && !(d.id === 'more' && fsShown)) d.open = false;
});
document.addEventListener('click', e => {
  closePops(e.target);
  const more = e.target.closest('button[data-more]');
  if (!more) return;
  const p = more.previousElementSibling;
  more.textContent = p.classList.toggle('open') ? 'Zobrazit méně' : 'Zobrazit více';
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
const SHARE_ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-label="Sdílet"><path d="M12 3v12"/><path d="m8 7 4-4 4 4"/><path d="M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1"/></svg>';
const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const standalone = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
const installWaiting = () => { const v = recall(INSTALL); return v === 'done' || (!!v && Date.now() - +v < INSTALL_WAIT); };
let installPrompt = null;

function installShow(kind) {
  const el = F('install');
  el.innerHTML = kind === 'ios'
    ? `${INSTALL_ICON}<div><b>Přidejte si ${APP_NAME} na plochu</b>
        <ol><li>V liště klepněte na <b>Sdílet</b> ${SHARE_ICON}</li><li>Vyberte <b>Přidat na plochu</b></li></ol>
        <p>Aplikace na ploše má vlastní úložiště. Před prvním hodnocením do ní znovu vložte svůj token pro GitHub.</p></div>
      <div class="instbtns"><button type="button" class="rvbtn" data-install="later">Teď ne</button>
        <button type="button" class="rvbtn primary" data-install="done">Rozumím</button></div>`
    : `${INSTALL_ICON}<div><b>Nainstalujte si ${APP_NAME}</b>
        <p>Otevřete ji z plochy na celou obrazovku. Naposledy načtené knihy si prohlédnete i bez připojení.</p></div>
      <div class="instbtns"><button type="button" class="rvbtn" data-install="later">Teď ne</button>
        <button type="button" class="rvbtn primary" data-install="go">Nainstalovat</button></div>`;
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
      <b>Data se nepodařilo načíst.</b> ${esc(e.message)}${location.protocol === 'file:'
        ? '<br>Otevřete stránku přes HTTP pomocí <code>./serve.ps1</code>, z <code>file://</code> data načíst nejde.' : ''}</div></div>`;
    return;
  }
  const was = savedView(), linked = location.hash.slice(1);
  restoreView(canOpen(linked) ? { ...was, view: linked } : was);
  if (IOS && !standalone() && !installWaiting()) installShow('ios');
}
boot();
