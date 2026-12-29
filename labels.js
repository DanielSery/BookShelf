const APP_NAME = 'Co číst dál';

const TERM = {
  book: ['kniha', 'knihy', 'knih'], author: ['autor', 'autoři', 'autorů'],
  volume: ['svazek', 'svazky', 'svazků'], moreVolumes: ['další svazek', 'další svazky', 'dalších svazků'],
  more: ['další', 'další', 'dalších'], notice: ['upozornění', 'upozornění', 'upozornění'],
  series: 'Série', edition: 'České vydání', catalogue: 'katalog',
  borrow: 'Vypůjčit', borrowEn: 'Vypůjčit v angličtině', eloan: 'E-výpůjčka', interlibrary: 'Meziknihovní výpůjčka',
  noLibrary: 'není v knihovně', offered: 'v nabídce', notOffered: 'není v nabídce', outside: 'mimo nabídku',
  read: 'přečteno', unfinished: 'nedočteno', noScore: 'Nedočteno', estimate: 'odhad', blocked: 'blokováno',
  similarBooks: 'Podobné knihy', similarAuthors: 'Podobní autoři', authorMap: 'Mapa autora', standalone: 'Samostatné knihy',
  remove: 'Odebrat', close: 'Zavřít', notes: 'Poznámky',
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

// A coverNote means the two-pass lookup already ran and Open Library had nothing, so
// the row is settled and re-running fetch-media.py cannot clear it. Only a row nothing
// has looked up yet is a gap worth naming.
const NO_COVER = m => !m.cover && !m.coverNote;
const esc = t => String(t == null ? '' : t).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const daysSince = iso => { const d = new Date(iso + 'T00:00:00'); return isNaN(d) ? null : Math.round((Date.now() - d) / 86400000); };
const jsonl = text => text.split('\n').filter(l => l.trim()).map(l => JSON.parse(l));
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
  'big-questions': 'velké otázky', 'true-story': 'skutečný příběh', 'inner-life': 'vnitřní svět',
  introspective: 'pohled do nitra', 'first-person': 'ich-forma',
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
// [profile tag, tags it must not have, least weight] rules matches, or its genre is in GENRE_TAGS.
// Must match PROFILE_TAGS and GENRE_TAGS in tools/deep.py.
const NOT_MODERN = ['ancient', 'medieval', 'pseudo-medieval', 'early-modern', 'nineteenth-century',
                    'secondary-world', 'space', 'alien-world', 'far-future'];
const PROFILE_TAGS = {
  ancient: [['ancient']], medieval: [['medieval']], 'medieval-fantasy': [['pseudo-medieval']],
  'modern-war': [['ww1'], ['ww2'], ['war-novel', NOT_MODERN]], ww2: [['ww2']], holocaust: [['holocaust']],
  'communist-era': [['communist-era']], space: [['space']],
  'big-questions': [['memoir'], ['biography'], ['popular-science'], ['essays'], ['faith-nonfiction']],
  'true-story': [['memoir', [], 2], ['biography', [], 2], ['history-nonfiction', [], 2], ['true-story']],
  'inner-life': [['inner-life']],
  'first-person': [['first-person']],
};
const GENRE_TAGS = { ideas: 'big-questions' };
// `psychological` also marks manuals and thrillers, so without `inner-life` only other fiction counts.
// Must match introspective() in tools/deep.py.
const NOT_INTROSPECTIVE = ['thriller', 'popular-science', 'for-children'];
const isIntrospective = (on, form) => !!on && on('psychological', 2) &&
  (on('inner-life') || (form !== 'nonfiction' && !NOT_INTROSPECTIVE.some(t => on(t))));
const allTags = (own, profiled, genre, on, form) => [...new Set([...(own || []), ...(profiled || []), GENRE_TAGS[genre],
  isIntrospective(on, form) && 'introspective'].filter(Boolean))];
// id -> on(tag, least weight) over that book's profile.
const profileWeights = sim => {
  const out = {};
  if (!sim) return out;
  const at = new Map(sim.tags.map((x, i) => [x[0], i]));
  sim.books.forEach(p => {
    // A cached book-similarity.json from before weights were written passes every weight test.
    const w = new Map(p.v.map(([i, , wt]) => [i, wt ?? 3]));
    out[p.id] = (t, least = 1) => (w.get(at.get(t)) || 0) >= least;
  });
  return out;
};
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

// The genre and tag filter: groups joined by "and", the terms inside a group by "or".
// A term is g:<genre>, t:<theme of TAGS> or p:<profile tag>.
const termLabel = t => {
  const id = t.slice(2);
  return (t[0] === 'g' ? GENRE[id] : t[0] === 't' ? TAGS[id] : (D.profileTags[id] || {}).label) || null;
};
const hasTerm = (x, mapId, t) => t[0] === 'g' ? x.genre === t.slice(2) : t[0] === 't' ? x.tags.includes(t.slice(2))
  : mapTagged(mapId, t.slice(2));
const termsMatch = (x, mapId) => state.terms.every(any => any.some(t => hasTerm(x, mapId, t)));
const plain = s => s.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const queryWords = () => plain(F('q').value).split(/\s+/).filter(Boolean);
const wordsMatch = (words, x) => {
  if (!words.length) return true;
  x.plainHay = x.plainHay || plain(x.hay);
  return words.every(w => x.plainHay.includes(w));
};
