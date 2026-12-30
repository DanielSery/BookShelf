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
    <button type="button" class="rvbtn acgoogle" data-account="in">${ACCOUNT_GOOGLE}Přihlásit se přes Google</button>
    <p class="acprivacy"><a href="soukromi.html">Co o vás uložíme a jak to smažete</a></p>`;
}

function accountDraw() {
  const panel = F('accountpanel'), had = panel.contains(document.activeElement);
  myDataStep('');
  panel.querySelector('.acbody').innerHTML = accountBody();
  F('accountmore').hidden = accountLoading || !Reader.user;
  topicsDraw();
  if (had && !panel.contains(document.activeElement)) panel.focus();
}

function accountShow() {
  accountDraw();
  topicsLoad();
  topicsSay('');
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

const MY_DATA_WORD = 'SMAZAT';
const MY_DATA_PRIVACY = '<p class="acprivacy"><a href="soukromi.html">Jak s údaji zacházíme</a></p>';
let myDataAt = '';

// Waits for the saves under way, and stops when another tab has signed in someone else meanwhile.
const myDataRun = job => readerRunSave(async () => {
  readerNeeded();
  const { data } = await readerClient.auth.getSession(), user = data.session && data.session.user;
  if (!user || user.id !== Reader.user.id) throw new Error('Přihlášení se mezitím změnilo. Načtěte stránku znovu.');
  return job(user);
});

/** Everything the account holds, as the database returns it. */
const myDataExport = () => myDataRun(async user => {
  const whole = row => row;
  try {
    const [profile, reviews, plan] = await Promise.all([
      readerClient.from('profiles').select('*').eq('user_id', user.id).maybeSingle(),
      readerRows('reviews', user.id, whole), readerRows('plan', user.id, whole),
    ]);
    if (profile.error) throw profile.error;
    return {
      exported_at: new Date().toISOString(),
      account: { id: user.id, email: user.email, created_at: user.created_at, user_metadata: user.user_metadata },
      profile: profile.data, reviews: Object.values(reviews), plan: Object.values(plan),
    };
  } catch (e) {
    throw new Error('Údaje se nepodařilo stáhnout. Zkuste to znovu.', { cause: e });
  }
});

async function myDataDelete() {
  await myDataRun(async () => {
    const { error } = await readerClient.rpc('delete_account');
    if (!error) return;
    if (['42501', 'PGRST301', 'PGRST303'].includes(error.code)) throw new Error('Přihlášení vypršelo, nic se nesmazalo. Přihlaste se znovu.');
    if (error.code) throw new Error(`Server smazání odmítl (${error.code}), nic se nesmazalo.`);
    // Without an answer the account may be gone already; deleting it again does no harm.
    throw new Error('Server neodpověděl, smazání se nepodařilo potvrdit. Zkuste to znovu.');
  });
  readerKeep(null, '');
  store(ACCOUNT_BACK, '');
  accountMsg = 'Účet i všechno, co v něm bylo, je smazané.';
  // Its error only says that the server no longer knows the reader; the browser is signed out first.
  await readerClient.auth.signOut({ scope: 'local' });
}

function myDataSave(data) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: `moje-data-${rvToday()}.json` });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function myDataBody() {
  const title = '<h3 id="mydatatitle">Moje data</h3>', msg = '<p class="acmsg" role="status"></p>';
  const load = '<button type="button" class="rvbtn" data-mydata="export">Stáhnout moje data</button>';
  const back = '<button type="button" class="rvbtn" data-mydata="">Zrušit</button>';
  if (myDataAt === 'delete') {
    return `${title}<p>Smaže se váš účet a s ním knihovna, hodnocení, poznámky, plán i skrytá témata. Vrátit to nejde.</p>
      <p>Jestli si je chcete nechat, nejdřív si je stáhněte.</p>${load}
      <form><label for="mydataword">Pro potvrzení napište ${MY_DATA_WORD}</label>
        <input id="mydataword" autocomplete="off" autocapitalize="characters" spellcheck="false">
        <div class="acrow"><button class="rvbtn danger">Smazat účet</button>${back}</div></form>${msg}`;
  }
  if (myDataAt === 'revoke') {
    return `${title}<p>Odvoláním souhlasu se smažou všechna vaše skrytá témata.</p>
      <div class="acrow"><button type="button" class="rvbtn danger" data-mydata="revoked">Odvolat a smazat</button>${back}</div>${msg}`;
  }
  return `${title}${load}
    ${topicsAgreed() ? '<button type="button" class="rvbtn" data-mydata="revoke">Odvolat souhlas se skrytými tématy</button>' : ''}
    <button type="button" class="rvbtn danger" data-mydata="delete">Smazat účet</button>${msg}${MY_DATA_PRIVACY}`;
}

function myDataStep(step) {
  myDataAt = step;
  F('mydata').innerHTML = myDataBody();
}

async function myDataAct(act) {
  const box = F('mydata'), say = text => { const el = box.querySelector('.acmsg'); if (el) el.textContent = text; };
  if (['', 'delete', 'revoke'].includes(act)) {
    const from = myDataAt;
    myDataStep(act);
    return box.querySelector(act === 'delete' ? '#mydataword' : act ? '[data-mydata=""]' : `[data-mydata="${from}"]`).focus();
  }
  if (act === 'deleted' && F('mydataword').value.trim().toUpperCase() !== MY_DATA_WORD) {
    say(`Napište slovo ${MY_DATA_WORD}, jinak se nic nesmaže.`);
    return F('mydataword').focus();
  }
  const controls = [...box.querySelectorAll('button, input')], had = document.activeElement;
  controls.forEach(el => { el.disabled = true; });
  say(act === 'export' ? 'Údaje se stahují…' : 'Maže se…');
  try {
    if (act === 'export') { myDataSave(await myDataExport()); say('Údaje jsou stažené.'); }
    if (act === 'deleted') await myDataDelete();
    if (act === 'revoked') { await topicsRevoke(); myDataStep(''); F('accountpanel').focus(); }
  } catch (e) {
    say(e.message);
  } finally {
    controls.forEach(el => { el.disabled = false; });
    if (box.contains(had)) had.focus();
  }
}

function myDataStart() {
  myDataStep('');
  readerOn(() => { if (!myDataAt) myDataStep(''); });
  F('mydata').addEventListener('click', e => {
    const b = e.target.closest('[data-mydata]');
    if (b) myDataAct(b.dataset.mydata);
  });
  F('mydata').addEventListener('submit', e => { e.preventDefault(); myDataAct('deleted'); });
}

// The consent is kept among the hidden topics. Every save of the list must keep this entry, and the score skips it.
const TOPICS_CONSENT = 'consent:';
const topicsIsConsent = t => t.startsWith(TOPICS_CONSENT);
const topicsAgreed = () => Reader.hidden.some(topicsIsConsent);
let topicsAsking = null;

const topicsAsk = () => topicsAsking ||= new Promise(resolve => {
  document.body.insertAdjacentHTML('beforeend', `<dialog class="acpanel" id="topicsconsent" aria-labelledby="topicstitle" tabindex="-1" autofocus>
    <form method="dialog"><h2 id="topicstitle">Uložit skrytá témata?</h2>
      <p>Souhlasím, aby se k mému účtu ukládala témata, která skryji, i když mohou naznačit něco o mé víře, zdraví nebo sexuální orientaci.</p>
      <p class="acsmall">Souhlas můžete kdykoli odvolat v části Moje data. Skrytá témata se tím smažou. <a href="soukromi.html" target="_blank">Jak s údaji zacházíme</a></p>
      <div class="acrow"><button class="rvbtn primary" value="souhlas">Souhlasím</button><button class="rvbtn" value="">Nesouhlasím</button></div>
    </form></dialog>`);
  const dialog = F('topicsconsent');
  dialog.addEventListener('close', () => { topicsAsking = null; dialog.remove(); resolve(dialog.returnValue === 'souhlas'); });
  dialog.showModal();
});

/** Saves what change() makes of the list the account holds now, which another tab or device may have changed since
    the page loaded. Nothing is saved when it returns null. True when saved. */
const topicsSave = change => readerRunSave(async () => {
  readerNeeded();
  const row = await readerAnswer(readerClient.from('profiles').select('*').eq('user_id', Reader.user.id).maybeSingle());
  const now = (row && row.hidden_topics) || [], next = change(now);
  readerChange({ hidden: next ? (await readerProfile({ hidden_topics: next })).hidden_topics : now });
  return !!next;
});

/** True when the reader agreed that hidden topics are stored; asks first if they have not yet. */
async function topicsConsent() {
  readerNeeded();
  if (topicsAgreed()) return true;
  const reader = Reader.user.id;
  if (!await topicsAsk()) return false;
  if (!Reader.user || Reader.user.id !== reader) throw new Error('Mezitím se přihlásil někdo jiný, nic se neuložilo.');
  await topicsSave(now => now.some(topicsIsConsent) ? now : [...now, TOPICS_CONSENT + rvToday()]);
  return true;
}

/** Takes the consent back, which clears the hidden topics too. */
const topicsRevoke = () => readerSetHidden([]);

// Skrytá témata: the markers of kind veto, each a choice of the reader. None is set at first.
const topicsSay = text => { const el = F('topics').querySelector('.acmsg'); if (el) el.textContent = text; };

// The markers of kind veto, null until list.json is here.
let topicsList = null;

const topicsWait = words => { F('topics').innerHTML = `<h3 id="topicshead">Skrytá témata</h3><p role="status">${words}</p>`; };

async function topicsLoad() {
  if (topicsList) return;
  topicsWait('Témata se načítají…');
  try {
    topicsList = (await dataFile('list.json')).markers.filter(m => m.kind === 'veto');
  } catch (e) {
    console.error(e);
    return topicsWait('Témata se nepodařilo načíst. Zavřete účet a otevřete ho za chvíli znovu.');
  }
  topicsDraw();
}

/** Shows what the account holds. The choices are drawn once, so that a redraw leaves the focus on them. */
function topicsDraw() {
  if (!topicsList) return;
  const box = F('topics');
  if (!box.querySelector('input')) {
    box.innerHTML = `<h3 id="topicshead">Skrytá témata</h3>
      <p>Knihy s tématem, které tu označíte, vám nebudeme nabízet. Když je najdete hledáním, budou označené.</p>
      <div class="topiclist" role="group" aria-labelledby="topicshead">${topicsList.map(m =>
        `<label class="chk"><input type="checkbox" value="${esc(m.id)}"> ${esc(rvCap(m.topic || MARKER_CS[m.id] || m.label))}</label>`).join('')}</div>
      <p class="acmsg" role="status"></p>`;
  }
  box.querySelectorAll('input').forEach(el => { el.checked = Reader.hidden.includes(el.value); });
}

async function topicsSet(one) {
  const { value: id, checked: hide } = one, all = [...F('topics').querySelectorAll('input')];
  all.forEach(el => { el.disabled = true; });
  topicsSay('Ukládá se…');
  try {
    const change = now => !hide || now.some(topicsIsConsent) ? [...now.filter(t => t !== id), ...(hide ? [id] : [])] : null;
    let agreed, saved = false;
    // Not saved means that the consent was taken back meanwhile, so it is asked for again.
    do agreed = await topicsConsent(); while (agreed && !(saved = await topicsSave(change)));
    if (saved) {
      topicsSay(hide ? 'Uloženo, téma je skryté.' : 'Uloženo, téma už neskrýváme.');
    } else topicsSay('Bez souhlasu se témata neukládají.');
  } catch (e) {
    topicsSay(e.message);
  } finally {
    all.forEach(el => { el.disabled = false; });
    topicsDraw();
    one.focus();
  }
}

function topicsStart() {
  readerOn(topicsDraw);
  F('topics').addEventListener('change', e => topicsSet(e.target));
}

function accountStart() {
  // #accountmore is for the settings other files add to a signed-in account; a redraw leaves it alone.
  document.body.insertAdjacentHTML('beforeend', `<dialog class="acpanel" id="accountpanel" aria-labelledby="actitle" tabindex="-1">
    <div class="achead"><h2 id="actitle">Můj účet</h2>
      <button type="button" class="rvclose" data-account="close" aria-label="${TERM.close}">${RV_ICON.x}</button></div>
    <div class="acbody"></div><div id="accountmore" hidden><section class="acmore" id="topics" aria-labelledby="topicshead"></section><section class="acmore" id="mydata" aria-labelledby="mydatatitle"></section></div></dialog>`);
  topicsStart();
  myDataStart();
  F('account').setAttribute('aria-haspopup', 'dialog');
  F('account').onclick = accountShow;
  F('accountpanel').addEventListener('click', e => {
    const b = e.target.closest('[data-account]');
    if (b) accountAct(b.dataset.account);
    else if (e.target === e.currentTarget) e.currentTarget.close();
  });
  F('accountpanel').addEventListener('close', () => { accountMsg = ''; });
  // On window, ahead of the review sheet's own handler: Escape must not close the sheet under the panel.
  addEventListener('keydown', e => { if (e.key === 'Escape' && document.querySelector('.acpanel[open]')) e.stopImmediatePropagation(); }, true);
  document.addEventListener('reader-signin', () => {
    accountMsg = 'Pro uložení se přihlaste.';
    accountShow();
  });
  accountLoad(readerConnect(accountOpening(accountAnswer()))).then(() => { if (accountMsg) accountShow(); });
}
if (ACCOUNTS) document.addEventListener('app-start', accountStart);
