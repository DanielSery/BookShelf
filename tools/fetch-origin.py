"""Write book-origin.json: was the work WRITTEN in Czech, or is it read in translation.

    python tools/fetch-origin.py <scratchdir>

The viewer app's Origin filter reads it. Three rules, weakest last:

  translator  book-cache.json already records a Czech translator          -> foreign
  statement   the catalogue record says "z anglického originálu" or
              "Přeloženo z němčiny"                                       -> foreign
  author      the author is in CS_AUTHORS or FOREIGN_AUTHORS below        -> either

THE CATALOGUE EVIDENCE IS ONE-DIRECTIONAL. A translation statement proves a
translation; its absence proves nothing, because older records simply omit it - the
Czech records for Robinson Crusoe, Medvídek Pú and Jurassic Park carry no translation
note at all. Measured 2026-08-28 on the 203 shelf books with no translator: 73 had a
statement, 120 had a Czech record with none, and only 59 of those 120 were really
Czech. That is why an author whose language is not known here gets NO ROW rather than
a default: a wrong value in the small `cs` bucket is what the filter exists to show,
and the app's Gaps panel names an unrowed book instead of guessing.

Two inverse traps the audit caught, both handled: an English edition of a Czech
original reads "Přeloženo z češtiny" (Josef Čapek's A Doggie and a Pussycat), and a
plain "Original" in a note is not a translation statement (Prašina).

The `read` namespace cannot be derived - a book read before it was on the shelf has
no cache entry - so existing read rows are MERGED, never recomputed.

The statement evidence is cached in <scratchdir>/origin-evidence.jsonl and reused, so
a re-run after screening in new books costs only the new titles.
"""
import json, io, os, re, sys, time, unicodedata
import urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import readlog

# The unrowed-author report prints Czech names, and a cp1252 console kills the process
# on the first one - after book-origin.json is already written, so the run looks like a
# crash but the output is complete. Reconfigure rather than strip the accents: the names
# are the actionable part of that report.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

UA = {"User-Agent": "Mozilla/5.0 (book-shelf/1.0 personal reading list)"}
BASE = "https://katalog.mekvalmez.cz/api/search"
TAG = re.compile(r"<[^>]+>")

TRANS = re.compile(
    r"p[řr]elo[žz]|"
    r"origin[áa]lu?\s*:?\s*\w|"
    r"n[áa]zev\s+origin[áa]lu|"
    r"z\s+(angli|n[ěe]m|francouz|rus|špan|ital|pol|švéd|norš|dán|niz|holand|maďar|"
    r"japon|čín|hebrej|arab|finš|portug|katal|latin|island|turec|ukraj|vietnam)",
    re.I)
FROM_CS = re.compile(r"p[řr]elo[žz]\w*\s+z\s+[čc]e[šs]tiny", re.I)

CS_AUTHORS = {
    # Backfilled 2026-08-31 after the 119-book promotion run: every one is an
    # unambiguously Czech-language author, so this is a lookup gap being closed,
    # not a guess about a language. The no-row default stays for genuinely unknown ones.
    "Daniel Rušar", "David Kühn", "Egon Bondy", "Helena Bernardová", "Helena Zakova", "Irena Riclova Lachoutova", "Ivana Peroutkova", "Jan Liška", "Jana Olivova", "Josef Farkas", "Josef Formanek", "Kamila Ulčová", "Ladislav Chrudina", "Lucie Hlavinkova", "Ludmila Vaňková", "Marie Rejfova", "Martina Grmolenská", "Nada Revilakova", "Nikkarin", "Nina Spitalnikova", "Nina Špitálníková", "Petr Hugo Slik", "Petra Kvasnickova", "Samuel Hornek", "Tereza Kučírková", "Tomáš Cícha", "Veronika Zacharova & Stepanka Sekaninova", "Vilém Sacher", "Vojtěch Otčenášek", "Zdeněk Volný", "Zuzana Pospisilova",
    "Ivona Březinová", "Jana Sramkova", "Petula Bendula", "Vilma Kadlečková", "Jaroslav Němeček",
    "Alena Mornštajnová", "Alois Jirásek", "Arnošt Lustig", "Bohumil Hrabal",
    "Božena Němcová", "David Glockner", "David Senk", "Drahomíra Pithartová",
    "Edita Dufkova", "Eduard Štorch", "Ester Stará, Jiří Franta", "František Kotleta",
    "František Tichý", "Helena Beránková, Libor Adam, Jan Vohlídal", "Helga Weissová",
    "Ilka Pacovska", "Iva Pekárková", "Ivan Klima", "Ivan Olbracht", "Jakub Hoza",
    "Jan Dobias", "Jan Drnek", "Jan Kotouč, Lucie Lukačovičová", "Jan Neruda",
    "Jan Werich", "Jarmila Novotná", "Jaroslav Foglar", "Josef Frais", "Julie Novakova",
    "Julius Zeyer", "Karel Poláček", "Karel Čapek", "Kateřina Blažková",
    "Kateřina Tučková",
    "Kateřina Tučková, Jakuba Katalpa, Jaroslav Rudiš, Petra Dvořáková, Marie Hajdová, "
    "David Jan Žák, Petra Klabouchová, Michal Vrba, Michaela Klevisová, Leoš Kyša",
    "Kateřina Čupová, Karel Čapek", "Klára Svobodová", "Kristýna Freiová",
    "Ladislav Fuks", "Ladislav Klimeš", "Lenka Elbe", "Lenka Poláčková", "Lubos Taraba",
    "Lucie Paulova", "Luisa Nováková", "Marcela Mlynarova", "Marek Jandak",
    "Martin Vopěnka", "Martin Šinkovský (ill. Ticho762 / Petr Novák)",
    "Martina Šimůnková", "Mila Linc", "Milan Kundera", "Miroslav Kubes", "Ota Pavel",
    "Patrik Ouředník", "Pavel Brycz", "Pavel Kohout", "Petr Hugo Šlik", "Petr Neužil",
    "Petr Schink", "Petr Šesták", "Petra Machova", "Roman Bureš", "Silvie Seborova",
    "Svatopluk Čech", "Tatana Rubasova & Jindrich Janicek", "Tereza Boučková",
    "Tomas Bartos", "Tomas Padevet", "Tomáš Němec", "Veronika Hurdová", "Viktor Fischl",
    "Vladislav Vančura", "Vlastislav Toman, František Kobík, Karel Zeman",
    "Vojtěch Matocha", "Václav Dvořák", "Věra Mertlíková", "Zdena Frýbová",
    "Zuzana Hartmanová", "Zuzana Strachotová", "Zuzana Svěží",
    "written and drawn by Josef Čapek",
    # Backfilled 2026-09-01, the 45 books the 118-book run left unrowed. Every one is a
    # Czech name on a Czech publisher with a catalogue record carrying no translation
    # statement, which is the weakest of the three rules and why they need naming here.
    # Emma Surdu is the only one that needed checking outside the repo: Czech-Romanian,
    # writing in Czech - Sauronova nevesta was published as the first Czech-language
    # fan fiction to reach print, not as a translation of one.
    "Barbora Camillová", "Blanka Luxova", "Daniela Krolupperová", "David Kostak",
    "Emma Surdu", "Eva Tvrdá", "Filip Vávra", "Gábina Pokorná", "Ivan R. Vičar",
    "Ivana Kocmanová", "Jana Májová", "Jarmila Dolanská", "Jaromír Sypal",
    "Jaroslav Formánek", "Jaroslav Konvička", "Jindřich Šimon Baar",
    "Kateřina Kubalová", "Ladislav Malý", "Lenka Jakešová", "Marie Fasorova",
    "Marketa Hejkalova", "Markéta Pilátová", "Martin Ryšavý", "Martina Mia Svobodová",
    "Martina Spinkova", "Miloš Ešner", "Miroslav Stuchlý", "Ondrej Sekora",
    "Pavel Radosta", "Petra Braunová", "Petra Lukesova", "Renata Špačková",
    "Richard Vokurka", "Stanislava Reschová", "Tereza Kaňkovská Kučerová",
    "Tereza Ricanova", "Tom Gottwald", "Tom Jurka", "Tomáš Hanák",
    "Vanessa Vernerova", "Veronika Válková", "Zdeněk Novák", "Zdeňka Šiborová",
    # Backfilled 2026-09-02 from the 120-book run: Czech children's and YA authors, all
    # on Czech publishers with no translation statement. `Eva Papouskova` appears twice
    # in the catalogue, accented and not, and `aname()` now collapses the two - one entry
    # covers both, which is what that normalisation was added for.
    "Adam Folta", "Alžběta Johanka Petrová", "Dagmar Urbankova", "Eva Papoušková",
    "Helena Beránková", "Iva Hlavackova", "Ivana Pecháčková", "Jakub Plachý",
    "Jana Buresova", "Jana M. Brůžková", "Jiri Bulin", "Martina Dolezalova",
    "Michal Cunderle", "Miloš Kratochvíl", "Oldřiška Ciprová", "Olga Cerna",
    "Otakar Batlicka", "Pavla Holanová", "Premysl Janyr", "Radka Zadinova",
    "Renáta Fučíková", "Stanislava Nopova", "Veronika Valentová", "Vojtech Steklac",
    "Vratislav Manak",
    # And 38 more from the second 120-book run, same shape: Czech picture-book, early-
    # reader and middle-grade authors on Czech imprints with no translation statement.
    "Adéla Rosípalová", "Anna Burdová", "Arnošt Goldflam", "Barbora Melíková",
    "Barbora Stolínová", "Bohunka Trelová", "Daisy Mrázková", "Dominika Mecová",
    "Evelína Koubová", "Ilona Komárková", "Iva Hoňková", "Jan Lebeda",
    "Jaromír Štejnar", "Klára Smolíková", "Kristýna Täubelová", "Lída Holá",
    "Marie Urbánková", "Marie Šnajdrová", "Markéta Harasimová", "Marta Dancingerová",
    "Marta Knauerová", "Martina Kučerová", "Michaela Fišarová", "Milada Kubátová",
    "Miroslava Salajková", "Olga Rusnáková", "Ondřej Neff", "Pavel Šrut",
    "Petr Váša", "Petra Martišková", "Renata Štulcová", "Renáta Navrátilová",
    "Tereza Kopecká", "Tereza Pařízková", "Tereza Shalvarová", "Veronika Krištofová",
    "Veronika Souralová", "Šárka Sochová Landová",
    # The science-fiction run, 2026-09-02. Czech SF is a much bigger share of the shelf
    # than the earlier slices suggested: 41 of that run's 119 books. `Thomas Blanc` is
    # the only one that needed checking - a Czech pseudonym, debut 2019, launched at
    # Karlovy Vary, illustrated by Mirek Vojacek - not a French author.
    "Adam Pýcha", "Aleš Pitzmos", "Jan Kotouč", "Jan Kovanic", "Jana Rečková",
    "Jiří W. Procházka", "Josef Pecinovský", "Josef Rubáš", "Karel Cubeca",
    "Kristýna Sněgoňová", "Marek Skřipský", "Pavel Bareš", "Pavel Fritz",
    "Pavel Hénik", "Petr Heteša", "Petr Rušeb", "Thomas Blanc", "Vladimír Šlechta",
    "Vlaďka Sacká", "editor Ondřej Jireš",
    # The fantasy run, 2026-09-03. Mostly established Czech names plus the academic and
    # self-published tail the `--marc none` slice pulls in. `Michael Newchop` is the only
    # one that needed checking: an anglophone-looking pseudonym, but a West Bohemian
    # author writing in Czech (Klika, 2022) whose pen name is also a character in the book.
    # `Jan Křesadlo` and `Luděk Frýbort` wrote from exile IN Czech, so they are `cs`.
    "Adriana Knápková, Drahomíra Pavelková, Karel Šteker", "Alisek", "Anna Bolavá",
    "Anna Žídková", "Barbora Bazalova", "Barbora Haplova",
    "Barbora Walterová Benešová", "Denisa Proskova", "Eva Hauserová a kol.",
    "Filip Kurečka", "František Běhounek", "František Niedl",
    "Hana Urbancova, Pavla Vrabcova", "Helena Kucerova", "Helena Mackova",
    "Irena Zítková", "Ivo Mozny", "Jakub Pokorný", "Jakub Zeman", "Jan Keller",
    "Jan Křesadlo", "Jana Bilkova", "Jaroslav Benda", "Jitka Horáková",
    "Jitka Vysekalova a kolektiv", "Jiří Čechal", "Karel Naxera",
    "Karel Osoha, Ondřej Kavalír, Vojtěch Mašek", "Karel Sládek",
    "Kateřina Müllerová", "Kristina M. Waagnerová", "Luděk Frýbort",
    "Martin Sichinger", "Michael Newchop", "Michaela Duffková", "Michaela Hánová",
    "Michal Novotny", "Miloš Urban", "Ota Hofman", "Petr Opršal", "Petr Stančík",
    "Petr Tomšů", "Petra Neomillnerová", "Petra Stehlíková",
    "Tatana Polaskova, Dagmar Milotova, Zuzana Dvorakova",
    "Tereza Kimplova, Leona Jochmannova, Jan Svoboda", "Tomáš Vondrovic",
    "Vaclav Kotrman, Leos Kysa (eds.)", "Viktor Ulip", "Vladimír Medek",
    "Vlastimil Vondruška", "Vlastimil Čech, Olga Mužíková, Pavel Slepička",
    "Václav Kotrman, Jaroslav Kříž (eds.)", "Václav Šorel", "Zdeněk Šafář",
    "Zlatuše Marková", "Štěpán Kučera",
    # Backfilled 2026-10-25 for the books screened on 2026-10-24/25.
    "Alexej Fedjarov", "František Drašner", "Hlavinková L.", "Jakub Arbes", "Jakub Jahl", "Jan Bobek", "Jan Fikáček", "Jiří Poskočil", "Josef Kuře", "Pavel Hrejsemnou", "Petr Hejna", "Rudolf Těsnohlídek", "Tomáš Kučera", "Tomáš Sedláček", "Vladimír Poklop", "Zdeněk Jarchovský",
    # Backfilled 2026-12-27 for the 1,580 books of the middling pass.
    "Albert Kudělka", "Albert Čuba", "Alena Damijo", "Alexander Stainforth", "Anna Strnadová", "Blanka Jehlíková",
    "Bára Dočkalová", "Dagmar Zezulová", "Daniela Drtinová, Jiří Horáček", "David Jan Žák", "Eduard Bass",
    "Eduard Goldstücker", "Egon Hostovský", "Erazim Kohák", "Erich Kulka", "Evžen Vítkovský", "František Koukolík",
    "Halina Pawlowská", "Hana Kulasová", "Hana Marie Körnerová", "Hana Parkánová-Whitton", "Hana Pinknerová",
    "Hana Whitton", "Ilona Borská", "Inesa Trojovská", "Irena Fuchsová", "Iva Hercíková", "Ivan Fíla", "Ivan Kraus",
    "Jakub Stanjura", "Jan Amos Komenský", "Jan Kucin", "Jan Novák", "Jan Sokol", "Jan Stejskal", "Jan Švrček",
    "Jan Žáček", "Jana Bernášková", "Jana Poncarová", "Jana Svobodová", "Jaroslav Boubín", "Jaroslav Boček",
    "Jaroslav J.R. Tylich", "Jaroslav Rudiš", "Jaroslava Skleničková", "Jindra Jarošová", "Jiří Grygar",
    "Jiří Lederer", "Jiří S. Kupka", "Jiří Stránský", "Josef Bureš", "Josef Fousek", "Josef Toman", "Josef Volf",
    "Josef Škvorecký", "Kamila Kopřivová", "Karel Hvížďala", "Karel Kalecký", "Karel Pecka", "Ladislav Špaček",
    "Lucie Strachová", "Ludvík Souček", "Magdaléna Platzová", "Marek Baroš", "Marek Eben", "Martin Selner",
    "Michaela Dopitová", "Michaela Duffková, ilustrace Jindra Applová", "Michaela Hošková", "Michal Vlk",
    "Milena Štráfeldová", "Mirka Skočílková", "Natálie Kocábová", "Ota Filip", "Peter Zamarovský", "Petr Brožovský",
    "Petr Vydra", "Petr Šabach", "Petra Klabouchová", "Petra Kubašková", "Petra Zhřívalová", "Radmila Ravenn",
    "Richard Glazar", "Rudolf Těsnohlídek & Vendula Chalánková", "Sabina Hrabáčová", "Tereza Komorousová",
    "Tereza Kratochvílová", "Tomáš Halík", "Uljana Donátová", "Viktorie Bartoníčková, Alžběta Dvořáková",
    "Vlasta Svobodová", "Vojtěch Jochim, Jakub Cahlík", "Václav Havel", "Václav Hrabě", "Václav Křístek",
    "Věra Řeháčková", "Zdeněk Galuška", "Zuzana Hubeňáková", "Zuzana Koubková", "Štěpán Javůrek",
}

# Only the authors the two deterministic rules never reach: a Czech record that omits
# the translation note, or no Czech edition at all (the free-EN-audio route).
FOREIGN_AUTHORS = {
    "A. A. Milne", "Antoine de Saint-Exupéry", "Anton Pavlovič Čechov", "Hermann Hesse", "Cixin Liu", "Christelle Chatel",
    "Astrid Lindgren", "Ayaan Hirsi Ali", "Blake Crouch", "Brandon Sanderson",
    "Chalíl Džibrán", "Christopher Paolini", "Clifford D. Simak", "Daniel Defoe",
    "Dennis E. Taylor", "Edgar Allan Poe", "Eduard Limonov", "Ernest Hemingway",
    "Ernest Thompson Seton", "F. Scott Fitzgerald", "Fjodor Michajlovič Dostojevskij",
    "Francis Scott Key Fitzgerald", "Francoise Sagan", "Franz Kafka",
    "Gabriel García Márquez", "Gerald Durrell", "H. G. Wells", "Haruki Murakami",
    "Ira Levin", "Isaak Emmanuilovič Babel", "Ivan Sergejevič Turgeněv",
    "James Islington", "James S. A. Corey", "Joe Abercrombie", "John Irving",
    "Jules Verne", "Józef Mackiewicz", "Lea Kampe", "Lewis Carroll", "Martha Wells",
    "Matt Dinniman", "Michael Crichton", "Monika Zgustova", "Neil White",
    "Pierce Brown", "Ray Bradbury", "Roald Dahl", "Robert Silverberg",
    "Sarah A. Parker", "Sarah Beth Durst", "Sequoia Nagamatsu", "TJ Klune",
    "William Gibson", "Yann Martel",
    "Jan Hora (podle Rudyarda Kiplinga)",
    "Alice Oseman", "John Hare", "Katarína Macurová", "Kjŏng-tchak", "Tanya Stewner",
    # The fantasy run, 2026-09-03.
    "Arthur C. Clarke", "Bernard Malamud", "James Gurney",
    # Backfilled 2026-10-25 for the books screened on 2026-10-24/25.
    "Alan Dean Foster", "Albert Camus", "Alastair Reynolds", "Aldous Huxley", "Alex Pheby", "Alexandr Solženicyn", "Alexei Panshin", "Alice Munroová", "Andrew Rowe", "Anil Ananthaswamy", "Ann Aguirre", "Anne McCaffrey", "Audre Lorde", "Bernard Werber", "Bill Mesler", "Brother Yun", "C. J. Cherryh", "Carl Sagan", "Chris Beckett", "Christopher Ruocchio", "Claire North", "Corrie ten Boom", "Dan Carlin", "Daniel Keyes", "David Herbert Lawrence", "David Weber", "Devon Price", "Elizabeth Moon", "Emma Newman", "Flannery O'Connor", "Frank Herbert", "Frans de Waal", "Fred Hoyle", "Frederik Pohl", "Gordon R. Dickson", "Graham Greene", "Greg Bear", "Guy de Maupassant", "Günter Grass", "Hal Clement", "Harry Harrison", "Hervé Le Tellier", "Hugh Howey", "Hyeonseo Lee", "Ian McEwan", "Imre Kertesz", "Ishmael Beah", "J.M. Coetzee", "Jack Campbell", "James L. Cambias", "Jennifer L. Armentroutová", "Jim Butcher", "Joan Didionová", "Joe Haldeman", "John Marsden", "John Scalzi", "John Steakley", "John Updike", "John V. Fleming", "John Wyndham", "John le Carré", "Jose Saramago", "Julian Barnes", "Kai Bird", "Karen Traviss", "Karin Boyeová", "Kazuo Ishiguro", "Kurt Vonnegut", "Kurt Vonnegut jr", "Kurt Vonnegut ml", "Larry Niven", "Linda Nagata", "Lindsay Ellis", "Lois McMaster Bujold", "Louis-Ferdinand Celine", "M. L. Wang", "Margaret Atwoodová", "Mario Vargas Llosa", "Mark Lawrence", "Martin Amis", "Mary Doria Russell", "Mary E. Pearson", "Michael Cunningham", "Michel Faber", "Nana Kwame Adjei-Brenyah", "Oliver Sacks", "Orson Scott Card", "Paolo Bacigalupi", "Philip E. Tetlock", "Philip K. Dick", "Piers Paul Read", "Rae Carson", "Robert A. Heinlein", "Robert Aickman", "Robert Buettner", "Robert Charles Wilson", "Robert Holdstock", "Robert Irwin", "Robert J. Sawyer", "Robert L. Forward", "Robin Hobb", "Rui Zink", "Saul Bellow", "Scott Westerfeld", "Sébastien de Castell", "Siddhartha Mukherjee", "Simon Jimenez", "Sofia Samatarová", "Stanislaw Lem", "Stanisław Lem", "Stefan Zweig", "Sue Burke", "Suzanne Rogerson", "Vernor Vinge", "Victoria Aveyardová", "Viktor Pelevin", "Vladimir Nabokov", "Vladimír Nabokov", "Walter Jon Williams", "Walter M. Miller, Jr", "Walter Moers", "Wesley Chu", "Will Wight", "Willa Catherová", "William Faulkner",
    "Adrian Tchaikovsky", "Alan Paton", "Alfred Lansing", "Bilquis Sheikh", "Bruce Olson", "C. Robert Cargill", "Daniel Suarez", "Don Richardson", "Elias Chacour", "Emily Tesh", "Gracia Burnham", "Holly Ordway", "Jim Lovell, Jeffrey Kluger", "Jonathan Renshaw", "Maryam Rostampour, Marziyeh Amirizadeh", "Michael J. Sullivan", "Nik Ripken", "Steve Saint", "Trevor Noah", "William Kamkwamba, Bryan Mealer", "Brother Andrew, John Sherrill, Elizabeth Sherrill",
    # Backfilled 2026-12-27 for the books at 65 or more, spelled as book-cache.json has them.
    "Alan Ereira", "Aldo Leopold", "Betty Friedan", "Brian Keenan", "Charles Darwin", "Christopher Dawson", "Erich Fromm", "Francis Scott Fitzgerald", "Henri Bergson", "Jeho Svatost dalajlama", "Karen Blixen", "Konrad Lorenz", "Paul Schmidt", "Predrag Matvejevič", "Quentin Skinnner", "Roger Scruton", "Stephen Hawking a Roger Penrose", "Steven Runciman", "[Tändzin Gjamccho]", "uspořádal Jan Kumpera",
    "Albert Einstein", "Alexis de Tocqueville", "Alfred Bester", "Amy Thomson", "Annalee Newitz",
    "Arkadij a Boris Strugačtí", "Arthur Schopenhauer", "Aurelius Augustinus", "Brian W. Aldiss", "Charles Stross",
    "Charlie Jane Anders", "Connie Willis", "Dan Simmons", "David Brin", "Donna Woolfolk Crossová", "E.T. Seton",
    "Emily St. John Mandel", "Erich Maria Remarque", "George Orwell", "Gustaw Herling-Grudziński", "Ian McDonald",
    "Immaculée Ilibagiza", "Ingmar Bergman", "Isaac Asimov", "Issak Emmanuilovič Babel", "Jack London",
    "Jack McDevitt", "James Kruss", "Jan Pavel II.", "Jeff VanderMeer", "John Varley", "Jostein Gaarder",
    "José Ortega y Gasset", "Kaliane Bradley", "Kim Stanley Robinson", "Larry Niven, Jerry Pournelle",
    "Margaret Atwood", "Michael Ende", "Michael R. Fletcher", "N. K. Jemisin", "Neal Stephenson", "Octavia E. Butler",
    "P. D. James", "Patrick Ness", "Patrick Rothfuss", "Paul Davies", "Paul Zindel", "Peter Watts",
    "Philip Jose Farmer", "Pierre Boulle", "Rachel Caine", "Robert Merle", "Sam J. Miller", "Susanna Clarke",
    "Suzy McKee Charnas", "Thomas Keneally", "Thor Heyerdahl", "Timothy Garton Ash",
    "John W. Campbell", "Ursula K. Le Guin", "Vonda N. McIntyre",
    "Walter Tevis", "William Golding", "Wilson Rawls", "Yoon Ha Lee",
    "podle Rudyarda Kiplinga píše a kreslí Jan Hora",
}

# Where the rules below go wrong for one book: Patočka wrote this one in German, and the catalogue
# has a translation statement on the Čtyřlístek volume.
BY_BOOK = {"evropa-a-doba-poevropska": "foreign", "velke-dobrodruzstvi-ctyrlistku": "cs",
           "kacirske-eseje-o-filosofii-dejin": "cs"}

# Only where the honest value needed something no field in the repo states.
NOTES = {
    "a-doggie-and-a-pussycat":
        "Czech original; this is the English edition, so its record reads "
        "'Přeloženo z češtiny' — the inverse of a translation into Czech.",
    "jsem-milena-z-prahy":
        "The Spanish 'Soy Milena de Praga' (Galaxia Gutenberg, Feb 2024) preceded the "
        "Czech Ikar edition; no translator is recorded because Zgustová writes in both "
        "languages.",
    "maugli":
        "A Czech RETELLING, not a translation: Jan Hora rewrote Kipling rather than "
        "translating him, so no translator is recorded. Filed `foreign` because the work "
        "being read is still Kipling's and was written in English — the adaptation is a "
        "route to it, not a Czech original.",
    "mesicni-zrnko":
        "Macurová writes in Slovak, so the Czech edition is a translation. Recorded "
        "because Slovak is the one language where `foreign` looks wrong at a glance — "
        "the field is about what the work was written in, not how far it had to travel.",
    "ortel-kafka": "Kafka wrote in German — Czech-born is not Czech-language.",
    "zert-kundera":
        "Kundera's Czech-language period. The French novels (Slowness, Identity, "
        "Ignorance) are translations into Czech and carry a translator.",
}

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = sys.argv[1] if len(sys.argv) > 1 else "."
EVIDENCE = os.path.join(SCRATCH, "origin-evidence.jsonl")


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def aname(a):
    """An author as an unordered bag of surname-length words, diacritics folded.

    The two lists below were matched by exact string until 2026-09-01, and the catalogue
    writes one author several ways: MARC-inverted ("Brycz, Pavel"), unaccented, and with
    a middle initial. Four books in one run were reported unrowed for an author already
    named in CS_AUTHORS. Words shorter than three characters go, which drops initials.
    Deliberately NOT de-feminised - Novak and Novakova are different people, and a wrong
    value in the small cs bucket is exactly what the filter exists to expose."""
    return frozenset(w for w in norm(a).split("-") if len(w) >= 3)


def rd(name):
    return io.open(os.path.join(REPO, name), encoding="utf-8")


def search(q):
    url = BASE + "?" + urllib.parse.urlencode(
        {"q": q, "pageSize": 60, "pageNumber": 1}, quote_via=urllib.parse.quote)
    for _ in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=45) as r:
                return json.load(r)
        except Exception:
            time.sleep(2)
    return None


def notes(rec):
    out = []
    for row in rec.get("detailTableRows") or []:
        c = row.get("columns") or []
        if len(c) < 2:
            continue
        lab = TAG.sub("", c[0].get("content") or "").lower()
        if "pozn" in lab or "unifikovan" in lab:
            out.append(re.sub(r"\s+", " ", TAG.sub(" ", c[1].get("content") or "")).strip())
    return [x for x in out if x]


def statements(book):
    """Every responsibility statement and note on any catalogue edition of the work."""
    t = book.get("czTitle") or book.get("title") or ""
    d = search(" ".join(re.split(r"\s+", t)[:6])) or {}
    atoks = {w for w in norm(book["author"]).split("-") if len(w) > 3}
    tk = norm(t)[:18]
    out = []
    for r in ((d.get("result") or {}).get("content")) or []:
        rs = (r.get("responsibilityStatement") or {}).get("text") or ""
        ra = norm(" ".join(a.get("text") or "" for a in (r.get("primaryAuthors") or [])))
        if tk and tk not in norm(r.get("name")):
            continue
        if atoks and not (atoks & set((ra + "-" + norm(rs)).split("-"))):
            continue
        out += [rs] + notes(r)
    return [s for s in out if s]


cache = json.load(rd("book-cache.json"))
need = [b for b in cache["books"] if not (b.get("cz") or {}).get("translator")]

CS_N = {aname(a) for a in CS_AUTHORS}
FOREIGN_N = {aname(a) for a in FOREIGN_AUTHORS}
both = CS_N & FOREIGN_N
if both:
    sys.exit("author in both lists after normalising: " + repr(both))

ev = {}
if os.path.exists(EVIDENCE):
    for l in io.open(EVIDENCE, encoding="utf-8"):
        r = json.loads(l)
        ev[r["key"]] = r["statements"]
if any(b["key"] not in ev for b in need):
    f = io.open(EVIDENCE, "a", encoding="utf-8", newline="\n")
    for i, b in enumerate(need):
        if b["key"] in ev:
            continue
        ev[b["key"]] = statements(b)
        f.write(json.dumps({"key": b["key"], "statements": ev[b["key"]]},
                           ensure_ascii=False) + "\n")
        f.flush()
        print("fetched", i, "/", len(need), b["key"], flush=True)
        time.sleep(0.25)
    f.close()

books, unknown = {}, []
for b in cache["books"]:
    k, a = b["key"], b["author"]
    translated = [s for s in ev.get(k, []) if TRANS.search(s) and not FROM_CS.search(s)]
    if k in BY_BOOK:
        o, src = BY_BOOK[k], "author"
    elif (b.get("cz") or {}).get("translator"):
        o, src = "foreign", "translator"
    elif translated:
        o, src = "foreign", "statement"
    elif aname(a) in CS_N:
        o, src = "cs", "author"
    elif aname(a) in FOREIGN_N:
        o, src = "foreign", "author"
    else:
        unknown.append((k, a))
        continue
    books[k] = {"orig": o, "src": src}
    if k in NOTES:
        books[k]["note"] = NOTES[k]

prev = {}
if os.path.exists(os.path.join(REPO, "book-origin.json")):
    prev = (json.load(rd("book-origin.json")).get("read")) or {}
read, lost = {}, []
for r in readlog.rows(os.path.join(REPO, "book-reviews.json"), kind="r"):
    s = r["key"]
    if s in prev:
        read[s] = prev[s]
    else:
        lost.append(r["title"])

doc = {
    "_readme":
        "Was the work WRITTEN in Czech, or is the reader reading a translation. The "
        "viewer app's Origin filter, on the Candidates and Read tabs. A fact about the "
        "work, never a judgement about it - what a translation costs the reading is the "
        "reader's own call and is not recorded anywhere here. Regenerable for "
        "`books` by tools/fetch-origin.py; `read` is merged, never recomputed, because "
        "a book read before it was on the shelf has no cache entry to derive from. Kept out of "
        "book-cache.json so that regenerating it never forces that hand-formatted file "
        "to be reserialised, and out of book-read-facets.json because this covers both "
        "tabs and that file covers only the read table.",
    "schema": 1,
    "_key": "`books` by book-cache.json key; `read` by the r: id in book-reviews.json "
            "- the SAME key as book-media.json's readMedia and book-read-facets.json.",
    "_orig": "cs = written in Czech. foreign = written in another language, so the "
             "Czech edition is a translation. The language of the original is "
             "deliberately NOT recorded: it would be a third covered at best, and a "
             "half-filled field invites being trusted.",
    "_src": "How the value was decided, weakest last. `translator` - book-cache.json "
            "records a Czech translator. `statement` - the catalogue record says "
            "'z anglického originálu' or 'Přeloženo z němčiny'. `author` - the author "
            "writes in Czech, or does not. That last rule exists because the catalogue "
            "evidence is ONE-DIRECTIONAL: a statement proves a translation, its ABSENCE "
            "proves nothing, since older records omit it - Robinson Crusoe, Medvídek Pú "
            "and Jurassic Park all have a Czech record with no translation note.",
    "_missing": "A book whose author is in neither list in tools/fetch-origin.py gets NO "
                "ROW. The filter then excludes it under either value and the Gaps panel "
                "names it, which is the same contract as an unfaceted read row: "
                "unclassified is not evidence of being a translation.",
    "books": books,
    "read": read,
}
io.open(os.path.join(REPO, "book-origin.json"), "w", encoding="utf-8", newline="\n").write(
    json.dumps(doc, ensure_ascii=False, indent=1) + "\n")

n = lambda d, v: sum(1 for x in d.values() if x["orig"] == v)
print(f"books: cs {n(books, 'cs')}, foreign {n(books, 'foreign')}, "
      f"no row {len(unknown)} of {len(cache['books'])}")
print(f"read:  cs {n(read, 'cs')}, foreign {n(read, 'foreign')}, no row {len(lost)}")
for k, a in unknown:
    print("  no row:", k, "-", a, "(add the author to CS_AUTHORS or FOREIGN_AUTHORS)")
for t in lost:
    print("  no read row:", t, "(add it by hand: the book has no cache entry)")
