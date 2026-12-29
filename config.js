const SUPABASE_URL = 'https://czkliztxaeyvxhaadwky.supabase.co';
const SUPABASE_KEY = 'sb_publishable_DTQrta9IlK7sVm5ZxZ7WAg_HEnxjGhI';

const ACCOUNTS_ON = 'bookshelf.accounts';
if (location.hash === '#ucty') store(ACCOUNTS_ON, '1');
const ACCOUNTS = recall(ACCOUNTS_ON) === '1';
addEventListener('hashchange', () => { if (location.hash === '#ucty') location.reload(); });
