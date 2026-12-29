const SUPABASE_URL = '';
const SUPABASE_KEY = '';

const ACCOUNTS_ON = 'bookshelf.accounts';
if (location.hash === '#ucty') store(ACCOUNTS_ON, '1');
const ACCOUNTS = recall(ACCOUNTS_ON) === '1';
addEventListener('hashchange', () => { if (location.hash === '#ucty') location.reload(); });
