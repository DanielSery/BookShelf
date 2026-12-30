const APP_NAME = 'Co číst dál';

const TERM = {
  book: ['kniha', 'knihy', 'knih'], author: ['autor', 'autoři', 'autorů'],
  volume: ['svazek', 'svazky', 'svazků'], ofVolumes: ['svazku', 'svazků', 'svazků'], moreVolumes: ['další svazek', 'další svazky', 'dalších svazků'],
  more: ['další', 'další', 'dalších'], notice: ['upozornění', 'upozornění', 'upozornění'],
  series: 'Série', edition: 'České vydání', catalogue: 'katalog',
  borrow: 'Vypůjčit', borrowEn: 'Vypůjčit v angličtině', eloan: 'E-výpůjčka', interlibrary: 'Meziknihovní výpůjčka',
  noLibrary: 'není v knihovně', offered: 'v nabídce', notOffered: 'není v nabídce', outside: 'mimo nabídku',
  read: 'přečteno', unfinished: 'nedočteno', noScore: 'Nedočteno', estimate: 'odhad', blocked: 'blokováno',
  similarBooks: 'Podobné knihy', similarAuthors: 'Podobní autoři', authorMap: 'Mapa autora', standalone: 'Samostatné knihy',
  remove: 'Odebrat', close: 'Zavřít', notes: 'Poznámky',
  nextUp: 'další na řadě', nextShort: 'další', unknownPlace: 'nevíme, kde je', notCzech: 'česky nevyšlo', byLoan: 'meziknihovně', asEbook: 'e-kniha',
  otherParts: ['další díl', 'další díly', 'dalších dílů'],
};

const num = n => Number(n).toLocaleString('cs');
const plural = (n, one, few, many) => `${num(n)} ${n === 1 ? one : n >= 2 && n <= 4 ? few : many}`;
const byCzech = (a, b) => a.localeCompare(b, 'cs');
const day = iso => { const d = new Date(iso + 'T00:00:00'); return isNaN(d) ? String(iso) : d.toLocaleDateString('cs'); };

// The reader scores in five words (2026-11-09); everything underneath stays on 0-100, so
// this is the only place a score is turned into a word. The marker breakdown under Why
// and in the review sheet keeps its points (reader, 2026-11-21). BAND and WORD must match
// tools/readlog.py, which reads the same log.
const BAND = [[85,'endorse'],[65,'recommend'],[55,'neutral'],[45,'discourage'],[0,'oppose']];
const WORD = { endorse: 92, recommend: 75, neutral: 60, discourage: 50, oppose: 30 };
const SCORE_CS = { endorse: 'Skvělá', recommend: 'Dobrá', neutral: 'Průměrná', discourage: 'Slabá', oppose: 'Nesedla mi' };
const bandId = s => BAND.find(b => s >= b[0])[1];
const band = s => SCORE_CS[bandId(s)];
const rng = (a, b) => band(a) === band(b) ? band(a) : `${band(a)}–${band(b)}`;

// Colour only ever repeats the word printed beside it, so discourage-orange and
// oppose-red sitting close in colour space is acceptable: nothing is distinguished by hue alone.
const TONE = { endorse: 'bS', recommend: 'bA', neutral: 'bB', discourage: 'bC', oppose: 'bF' };
const tone = s => TONE[bandId(s)];

const esc = t => String(t == null ? '' : t).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const daysSince = iso => { const d = new Date(iso + 'T00:00:00'); return isNaN(d) ? null : Math.round((Date.now() - d) / 86400000); };
const F = id => document.getElementById(id);

const GENRE = {
  sf: 'sci-fi', fantasy: 'fantasy', litfic: 'umělecká próza',
  historical: 'historické', testimony: 'svědectví a paměti',
  allegory: 'alegorie a bajky', thriller: 'thriller', ideas: 'věda a myšlení',
  detective: 'detektivky', romance: 'romantika', humor: 'humor', horror: 'horor', family: 'rodina a vztahy',
};
const FORM = { novel: 'román', novella: 'novela', stories: 'povídky',
               nonfiction: 'literatura faktu', verse: 'poezie' };
// Who the edition was published FOR — a fact, orthogonal to genre. Whether an
// adult should read it anyway is axis:childrens, priced in the estimate.
const AUDIENCE = { adult: 'pro dospělé', ya: 'pro mládež', childrens: 'pro děti' };
// What language the work was WRITTEN in, not what the reading costs — how much a
// translation loses is the reader's own judgement and is not recorded anywhere here.
const ORIGIN = { cs: 'původně česky', foreign: 'překlad' };
// Themes orthogonal to genre: one book can be fantasy and world exploration at once.
const TAGS = {
  ancient: 'starověk', medieval: 'středověk', 'medieval-fantasy': 'středověká fantasy',
  'modern-war': 'moderní válka', ww2: '2. světová válka', holocaust: 'holocaust',
  'communist-era': 'komunistický režim', space: 'vesmír', exploration: 'objevování světa',
  'true-story': 'skutečný příběh', 'inner-life': 'vnitřní svět', 'first-person': 'ich-forma',
  'long-series': 'dlouhá série',
};
// Filter entries that are no longer offered, with the ones a saved filter opens with instead.
const REPLACED_TERMS = {
  't:introspective': ['t:inner-life'],
  't:big-questions': ['p:memoir', 'p:biography', 'p:popular-science', 'p:essays', 'p:faith-nonfiction', 'g:ideas'],
  'p:series': ['t:long-series'],
};
const MARKER_CS = {
  'real-occult': 'skutečný okultismus', 'staged-human-sacrifice': 'lidská oběť v ději', 'detective-plot': 'detektivka',
  'infidelity-premise': 'nevěra jako základ děje', 'sex-plot': 'sex jako základ děje',
  'same-sex-lead': 'stejnopohlavní vztah hlavní postavy',
  'confusing-opening-switch': 'začátek střídá linie dřív, než zaujmou',
  'confusing-opening-context': 'začátek bez souvislostí', 'early-stall': 'děj brzy uvázne',
  'invented-rite': 'vymyšlený rituál v ději', 'sex-portrayal-contrast': 'hloupí muži, chytré ženy',
  'crude-sex': 'vulgární sexuální obsah', 'sex-volume': 'hodně sexuálního obsahu',
  'infidelity-subplot': 'nevěra ve vedlejší linii', 'same-sex-secondary': 'stejnopohlavní vztah vedlejších postav',
  'religion-mocked': 'zesměšňování víry', 'theology-subject': 'teologie jako téma knihy',
  'flat-lead': 'plochý hrdina', 'unrootable-lead': 'není komu fandit', 'passive-lead': 'pasivní hrdina',
  'unearned-competence': 'nezasloužené schopnosti', 'world-logic-breach': 'svět nebo děj nedrží pohromadě',
  bleakness: 'trvalá bezútěšnost', padding: 'rozvláčnost a odbočky', 'low-drive': 'málo láká číst dál',
  'action-over-motives': 'události před postavami', 'unconnected-collection': 'soubor nesouvisejících textů',
  verse: 'psáno ve verších', 'childish-register': 'dětský styl vyprávění', 'child-feel-lead': 'hrdina působí dětsky',
  'sequel-rerun': 'pokračování opakuje první knihu', discovery: 'objevování z nutnosti',
  'nameable-idea': 'podněty k zamyšlení', 'faith-examined': 'víra braná vážně', 'interesting-lead': 'zajímavý hrdina',
  'rootable-lead': 'je komu fandit', 'motives-on-page': 'postavy před událostmi',
  'differentiated-cast': 'každá postava myslí po svém', 'coherent-world': 'svět a děj drží pohromadě',
  momentum: 'rychlý začátek a stálý tah',
};
// Lifted into `tags` from the similarity profiles rather than authored in book-cache.json,
// so a book without a profile never carries them. A book gets the tag when one of the
// [profile tag, tags it must not have, least weight] rules matches.
const NOT_MODERN = ['ancient', 'medieval', 'pseudo-medieval', 'early-modern', 'nineteenth-century',
                    'secondary-world', 'space', 'alien-world', 'far-future'];
const PROFILE_TAGS = {
  ancient: [['ancient']], medieval: [['medieval']], 'medieval-fantasy': [['pseudo-medieval']],
  'modern-war': [['ww1'], ['ww2'], ['war-novel', NOT_MODERN]], ww2: [['ww2']], holocaust: [['holocaust']],
  'communist-era': [['communist-era']], space: [['space']],
  'true-story': [['memoir', [], 2], ['biography', [], 2], ['history-nonfiction', [], 2], ['true-story']],
  'inner-life': [['inner-life']],
  'first-person': [['first-person']],
};
const allTags = (own, profiled) => [...new Set([...(own || []), ...(profiled || [])])];
// {id: on(tag, least weight)} over the books' profiles.
const profileWeights = profiles => Object.fromEntries(Object.entries(profiles)
  .map(([id, w]) => [id, (t, least = 1) => (w[t] || 0) >= least]));
const profileTags = PW => {
  const out = {};
  for (const [id, on] of Object.entries(PW)) {
    const got = Object.keys(PROFILE_TAGS).filter(c => PROFILE_TAGS[c].some(([t, not = [], least]) => on(t, least) && !not.some(x => on(x))));
    if (got.length) out[id] = got;
  }
  return out;
};
// How far a book's story can be believed, shown as a card badge: the first level that matches.
// `true-story` marks a true account only when the book is non-fiction (collected testimony).
const NOVEL_FORMS = ['novel', 'novella'];
const REAL_ACCOUNT = on => ['memoir', 'biography', 'history-nonfiction'].some(t => on(t, 2));
const INVENTED_WORLD = ['secondary-world', 'alien-world', 'space', 'far-future', 'magic', 'alt-history'];
const BELIEF = [
  ['skutečné události', 'Literatura faktu: skuteční lidé a skutečné události',
   (on, form) => !NOVEL_FORMS.includes(form) && REAL_ACCOUNT(on)],
  ['skutečné události', 'Literatura faktu: skuteční lidé a skutečné události',
   (on, form) => on('true-story') && form === 'nonfiction'],
  ['podle skutečných událostí', 'Román o skutečných lidech a událostech, scény a myšlenky jsou dílem autora',
   on => on('true-story') || REAL_ACCOUNT(on)],
  ['skutečné dějiny, smyšlený příběh', 'Smyšlené postavy ve skutečné době nebo válce',
   on => ['historical-novel', 'war-novel'].some(t => on(t, 2)) && !INVENTED_WORLD.some(t => on(t))],
];
const beliefOf = (on, form) => on && BELIEF.find(([, , test]) => test(on, form)) || null;
const beliefBadge = bl => bl && badge('belief', bl[0], bl[1]);
const tagLabels = tags => tags.map(t => TAGS[t] || t);

const AUTHOR_LISTS = new Map();
/** The people in an author's name, which can stand for two writers of one book. */
function authorNames(author) {
  if (!author) return [];
  if (!AUTHOR_LISTS.has(author)) {
    const people = author.replace(/\([^)]*\)/g, '').split(/\s*[,;&]\s*| (?:a|and|et) /).map(p => p.trim());
    // "Brycz, Pavel" and "Arkady and Boris Strugatsky" are not lists of full names.
    const names = people.length > 1 && people.every(p => /^\p{Lu}\S*( \S+){1,3}$/u.test(p));
    AUTHOR_LISTS.set(author, names ? [...new Set(people)] : [author]);
  }
  return AUTHOR_LISTS.get(author);
}
const authorsOf = x => x.vols ? [...new Set(x.vols.flatMap(authorsOf))] : authorNames((x.cache || x).author);

// The filter: groups joined by "and", the terms inside a group by "or". A term is g:<genre>, t:<theme of TAGS>, p:<profile tag>,
// a:<author>, d:<words of a description> or k:<map id of a card>. A "!" before it leaves out what it matches.
const isNot = t => t[0] === '!';
const bare = t => isNot(t) ? t.slice(1) : t;
// A series is s: among the tips and rs: among the read books.
const cardId = mapId => mapId.replace(/^rs:/, 's:');

function cardName(mapId) {
  const at = mapId.indexOf(':'), kind = mapId.slice(0, at), id = mapId.slice(at + 1);
  if (kind === 'r') return (D.read.rows.find(r => r.key === id) || {}).title;
  return kind === 's' || kind === 'rs' ? ((D.series[id] || D.readSeries[id]) || {}).name : null;
}

function termLabel(term) {
  const t = bare(term), id = t.slice(2);
  const label = { g: () => GENRE[id], t: () => TAGS[id], p: () => (D.profileTags[id] || {}).label, a: () => id,
    d: () => id && `v popisu „${id}“`, k: () => cardName(id) }[t[0]];
  return t[1] === ':' && label && label() || null;
}

// The names of the read books come with the account, so until it is known a term without one may still be good.
const nameWaits = t => /^k:rs?:/.test(bare(t)) && ACCOUNTS && !!rvWaits();
const termKnown = t => !!termLabel(t) || nameWaits(t);
const termText = t => termLabel(t) || (bare(t).startsWith('k:rs:') ? 'přečtená série' : 'přečtená kniha');

const hasWords = (x, words) => x.vols ? x.vols.some(v => hasWords(v, words)) : words.every(w => ((x.book || x).about || '').includes(w));

/** Whether the card of `mapId` is the one that shows `id`: a read volume of a series has no card of its own. */
const showsCard = (id, mapId) => cardId(id) === cardId(mapId) || (id.startsWith('r:') && mapId === 'rs:' + D.readSeriesOf[id.slice(2)]);

function hasTerm(x, mapId, term) {
  const t = bare(term), id = t.slice(2), kind = t[0];
  const has = kind === 'g' ? x.genre === id : kind === 't' ? x.tags.includes(id) : kind === 'a' ? authorsOf(x).includes(id)
    : kind === 'd' ? hasWords(x, wordsOf(id)) : kind === 'k' ? showsCard(id, mapId) : mapTagged(mapId, id);
  return has !== isNot(term);
}

const isText = t => bare(t)[0] === 'd';
/** The filter without the words for descriptions while those are not here, as nothing can be said about them then. */
const termsNow = () => searchTexts === 'ready' ? state.terms : state.terms.map(any => any.filter(t => !isText(t))).filter(any => any.length);
const termsMatch = (terms, x, mapId) => terms.every(any => any.some(t => hasTerm(x, mapId, t)));
/** Whether a card is chosen by its name. Such a card shows wherever it can be had. */
function namedCards() {
  const names = new Set(state.terms.flat().filter(t => t[0] === 'k').map(t => cardId(t.slice(2))));
  return names.size ? b => names.has(b.isSeries ? 's:' + b.s.id : 'c:' + b.key) : () => false;
}

const plain = s => s.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const wordsOf = text => plain(text).split(/\s+/).filter(Boolean);
const queryWords = () => wordsOf(F('q').value);
const wordsMatch = (words, x) => {
  if (!words.length) return true;
  x.plainHay = x.plainHay || plain(x.hay);
  return words.every(w => x.plainHay.includes(w));
};
