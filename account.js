const ACCOUNT_BACK = 'bookshelf.signin', ACCOUNT_TIMEOUT = 20000;
const ACCOUNT_GOOGLE = '<svg width="20" height="20" viewBox="0 0 48 48" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/><path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/><path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"/><path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/></svg>';
let accountClient = null, accountLoading = true, accountMsg = '';
// The reader's id, or null, from the last sign-in or sign-out heard during a load; undefined when there was none.
let accountNews;

// Runs before the page reads its address: Google's answer goes, and the view it left comes back.
function accountAnswer() {
  const url = new URL(location.href), code = url.searchParams.get('code'), error = url.searchParams.get('error');
  if (!code && !error) return {};
  ['code', 'error', 'error_code', 'error_description', 'sb'].forEach(p => url.searchParams.delete(p));
  history.replaceState(null, '', url.pathname + url.search + (recall(ACCOUNT_BACK) || ''));
  store(ACCOUNT_BACK, '');
  return { code, error };
}

const accountScript = () => new Promise((resolve, reject) => {
  const el = document.createElement('script');
  el.src = 'vendor/supabase.js';
  const fail = () => { el.remove(); reject(new Error('vendor/supabase.js')); };
  const limit = setTimeout(fail, ACCOUNT_TIMEOUT);
  el.onload = () => { clearTimeout(limit); resolve(); };
  el.onerror = () => { clearTimeout(limit); fail(); };
  document.head.append(el);
});

// Requests for tables bring their own signal, from db.timeout; the sign-in requests have none.
const accountFetch = (url, options = {}) => fetch(url, options.signal ? options : { ...options, signal: AbortSignal.timeout(ACCOUNT_TIMEOUT) });

const accountStale = id => id ? !Reader.user || Reader.user.id !== id : !!(Reader.user || readerFault);

async function accountOpening({ code, error }) {
  if (!accountClient) {
    try { await accountScript(); } finally { F('account').hidden = false; }
    accountClient = supabase.createClient(SUPABASE_URL, SUPABASE_KEY, {
      auth: { flowType: 'pkce', detectSessionInUrl: false }, db: { timeout: ACCOUNT_TIMEOUT }, global: { fetch: accountFetch },
    });
    // Signing in or out in another tab arrives here too.
    accountClient.auth.onAuthStateChange((event, session) => {
      if (!['SIGNED_IN', 'SIGNED_OUT'].includes(event)) return;
      const id = session ? session.user.id : null;
      if (accountLoading) accountNews = id;
      else if (accountStale(id)) accountLoad(readerLoad());
    });
  }
  if (code) error = (await accountClient.auth.exchangeCodeForSession(code)).error;
  if (error) accountMsg = error === 'access_denied' ? 'Přihlášení jste zrušili.' : 'Přihlášení se nepovedlo. Zkuste to znovu.';
  // The load that follows reads the session anew, so this sign-in is no news to it.
  accountNews = undefined;
  return accountClient;
}

async function accountLoad(loading) {
  accountLoading = true;
  accountDraw();
  await loading.catch(console.error);
  accountLoading = false;
  const news = accountNews;
  accountNews = undefined;
  if (news !== undefined && accountStale(news)) return accountLoad(readerLoad());
  accountDraw();
}

function accountBody() {
  const msg = accountMsg ? `<p class="acmsg" role="status">${esc(accountMsg)}</p>` : '';
  if (accountLoading) return '<p role="status">Účet se načítá…</p>';
  if (Reader.user) {
    const { name, email } = Reader.user;
    return `<p class="acname">${esc(name)}</p>${email && email !== name ? `<p class="acmail">${esc(email)}</p>` : ''}${msg}
      <button type="button" class="rvbtn" data-account="out">Odhlásit se</button>`;
  }
  if (readerFault) {
    return `<p class="acmsg" role="status">${esc(readerFault)}</p>
      <button type="button" class="rvbtn" data-account="retry">Zkusit znovu</button>
      ${accountClient ? '<button type="button" class="rvbtn" data-account="out">Odhlásit se</button>' : ''}`;
  }
  return `<p>S účtem Google si uložíte přečtené knihy, jejich hodnocení a co chcete číst dál. Najdete je pak na každém zařízení, kde se přihlásíte.</p>${msg}
    <button type="button" class="rvbtn acgoogle" data-account="in">${ACCOUNT_GOOGLE}Přihlásit se přes Google</button>`;
}

function accountDraw() {
  const panel = F('accountpanel'), had = panel.contains(document.activeElement);
  panel.querySelector('.acbody').innerHTML = accountBody();
  F('accountmore').hidden = accountLoading || !Reader.user;
  if (had && !panel.contains(document.activeElement)) panel.focus();
}

function accountShow() {
  accountDraw();
  if (!F('accountpanel').open) F('accountpanel').showModal();
}

async function accountAct(act) {
  accountMsg = '';
  if (act === 'close') return F('accountpanel').close();
  if (act === 'retry') return accountLoad(readerConnect(accountOpening({})));
  if (act === 'out') return accountClient.auth.signOut({ scope: 'local' });
  store(ACCOUNT_BACK, location.hash);
  await accountClient.auth.signInWithOAuth({
    provider: 'google', options: { redirectTo: new URL('./', location.href).href, queryParams: { prompt: 'select_account' } },
  });
}

function accountStart() {
  // #accountmore is for the settings other files add to a signed-in account; a redraw leaves it alone.
  document.body.insertAdjacentHTML('beforeend', `<dialog class="acpanel" id="accountpanel" aria-labelledby="actitle" tabindex="-1">
    <div class="achead"><h2 id="actitle">Můj účet</h2>
      <button type="button" class="rvclose" data-account="close" aria-label="${TERM.close}">${RV_ICON.x}</button></div>
    <div class="acbody"></div><div id="accountmore" hidden></div></dialog>`);
  F('account').setAttribute('aria-haspopup', 'dialog');
  F('account').onclick = accountShow;
  F('accountpanel').addEventListener('click', e => {
    const b = e.target.closest('[data-account]');
    if (b) accountAct(b.dataset.account);
    else if (e.target === e.currentTarget) e.currentTarget.close();
  });
  F('accountpanel').addEventListener('close', () => { accountMsg = ''; });
  // On window, ahead of the review sheet's own handler: Escape must not close the sheet under the panel.
  addEventListener('keydown', e => { if (e.key === 'Escape' && F('accountpanel').open) e.stopImmediatePropagation(); }, true);
  document.addEventListener('reader-signin', () => {
    accountMsg = 'Pro uložení se přihlaste.';
    accountShow();
  });
  accountLoad(readerConnect(accountOpening(accountAnswer()))).then(() => { if (accountMsg) accountShow(); });
}
if (ACCOUNTS) document.addEventListener('app-start', accountStart);
