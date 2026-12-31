---
name: book-screen
description: "Put new books on the shelf: pick unscreened titles from the library catalogue, mark them in one agent pass over the library's summaries, and add the ones whose computed score is good. Use when the user asks to find new books, screen a genre, theme or author, refresh access links, or fill gaps in the database. Also use for '/book-screen'."
allowed-tools:
  - Read
  - Edit
  - Write
  - Grep
  - Bash
  - Agent
---

# Book screen — put new books on the shelf

```
PICK -> MARK (one agent pass) -> ADD -> COVERS AND MAP -> REPORT
```

**The score is computed, never written.** An agent says what a book is and what in it moves the reader
(markers and tags); the page and `tools/taste.py` turn that into the same number with weights fitted from
the reader's reviews. No web research, no written estimate and no look-up of blocking rules for a new book
(agreed 2026-12-27, after a test on 100 books: marking from the library summary alone moved the score by 6.8
points on average, against 5.9 for marking twice from full research notes, at under a tenth of the cost).
What it gives up: of 30 books blocked after research, the summary alone caught 17.

`book-estimates.jsonl` is a frozen archive of the old research notes. Nothing writes to it.

## The steps

1. **Pick.** `python tools/screen.py batches <scratchdir>` writes titles with a print copy in Valašské Meziříčí or
   Rožnov and a library summary that are not on the shelf, read, rejected or screened before. Narrow it with `--genre sf,fantasy`,
   `--cls ideas,testimony-allegory` (classes of `book-triage.jsonl`) or `--match <regex>` over title, author and
   summary; `--ranked 4` takes the titles the old quick ranking rated well, `--ranked 3-3 --random` a random part of its middling ones. Say how many titles that is before starting on more than about 600.
2. **Mark.** One agent per batch file, in parallel, each told only: follow `tools/screen-prompt.md`, the input path, the
   output path. About 60 titles a batch. Then `python tools/screen.py merge <outputs>`; send back what it refuses.
   Every screened title keeps its line in `book-screened.jsonl`, also the poor ones.
3. **Add.** `python tools/screen.py add --dry`, then without `--dry`. It takes scores of 65 or more (`--min`; the floor of Recommend, set by the reader 2026-12-27), leaves out a
   later volume when the shelf lacks the first, and records a clearly blocked title in `book-rejects.jsonl`. After the
   reader has reviewed more books, `add` alone can find more: the stored markers are scored again with the new weights.
4. **Series, covers, pitches and map.** First the volumes: `python tools/series.py settle`, or a volume that came to the shelf
   stands in its series twice. `add` marks a series `open` when its list of volumes is not confirmed, and prints the ids: put
   them into a file for `python tools/series.py volumes <scratchdir> --cnb F --wikidata F --ids <file>` (both sources come from
   its commands `cnb` and `wikidata`), one agent per batch with `tools/series-prompt.md`, then `fill` with `found.jsonl` and the
   answers. A list confirmed whole is no longer `open`. Then `python tools/fetch-library.py <today>` (record link and Czech cover),
   `python tools/fetch-media.py <today>` (Open Library cover for the published page), `python tools/fetch-origin.py`,
   `python tools/pitch.py batches <scratchdir> --min 65` with `tools/pitch-prompt.md`, then the lists:
   `python tools/booklists.py match`, `ages` and `match` again. When `python tools/similarity.py status` reports books on an
   older vocabulary, `similarity.py batches <scratchdir> --add` with `tools/similarity-prompt.md` and `merge --add`. Last
   `python tools/similarity.py build` in the background. The treasure line of `tools/tips.py` is no longer written, as no page shows it.
5. **Check.** `python tools/series.py check`, `python tools/taste.py status` and `python tools/similarity.py status` report
   nothing missing.
6. **Report** what was added with its score word (Endorse 85, Recommend 65, Neutral 55, Discourage 45), what was
   blocked and why, and what was left out: later volumes, titles without a summary.
   Never let a bounded pass read as a complete one.

## Books for any reader

The steps above pick for the owner: a floor of 65, and blocked titles are rejected. To pick what most libraries hold,
whatever the owner's taste says, in detective stories, thrillers, romance, humour, family and women's novels, horror,
and novels for teenagers and children (by the genre heading, or by the keywords of a title without one):

1. **Find the printed editions.** `python tools/screen.py editions <scratchdir>/keys.txt`, then
   `python tools/fetch-editions.py works <scratchdir>/keys.txt`: about half an hour for 5,000 titles, and a stopped run
   goes on where it was. Repeat both until no candidate is without a row in `book-editions.jsonl`; a title without a
   printed copy gets a row that says so.
2. **Count the libraries.** `python tools/screen.py popularity --minutes 600` in the background, again until nothing is
   left. It asks for each title once, 30 seconds a request, and keeps the whole answer in `book-popularity.jsonl`. It does
   not start before the lookup of the shelf is finished: on the newest main `python tools/holdings.py status` shows no book
   without an entry and `python tools/holdings.py due --stale 365` prints 0. Only one lookup may run on this computer, so it
   ends with a message when another one is going on. The computer must stay on and awake.
3. **Pick.** `python tools/screen.py batches <scratchdir> --popular 4000 --dry` prints the share of each genre and lists
   the picks with their library counts in `popular.tsv`. Without `--dry` it also writes the batches, `wider_NNN.txt`.
   `--unmatched` also takes titles that were looked up and not found in any library, as 0 libraries and after all others; use it
   only to bring in the rest of the candidates.
4. **Mark, the cheaper way.** Each `wider_NNN.txt` holds all an agent needs: the instructions of `tools/wider-prompt.md` and
   the books, without what the catalogue already says. One Opus agent per file, told only: read this file once, whole (`Read` with
   `allow_large: true`), write the result with one `Write` to `wider_NNN.out` beside it, read and run nothing else, answer
   `done`. It writes short codes and one Czech sentence a book: no English blurb, no `pitch` and no `treasure`, so the card
   shows the Czech blurb alone. Then `python tools/screen.py merge <scratchdir>/wider_*.out`. The books of refused and missing
   lines go to `again.txt`: one more agent for that file, which writes `again.out`, and merge that. Repeat until merge names no
   `again.txt` and no batch without an answer.
   **Count every run**, also a repeated one: `python tools/screen.py spent --step marking --books <n> --tokens <n>`, with the
   tokens the agent's run reports, notes it in `book-runs.jsonl`. The marking of the first
   9,279 books may cost 8 million, its trial included: then stop after the running batch and ask the user up to what number to
   go on. Any other step (`series`, a later round of books) needs a number of its own from the user: name it with `--step` and
   give the number with `--limit`.
5. **Add.** `python tools/screen.py add --all --picked <scratchdir>/popular.tsv`, first with `--dry`. Without `--picked`
   it takes every marked title, also those the owner's floor left out. Only a `drop` reason keeps a title off; blocking
   markers are stored with the book, for the readers who hide that topic. The Czech blurbs go to `texts-cs/wider.jsonl`.
   Rows marked before the newer tags are marked again in steps 3 and 4; `add --picked` leaves out and names one that was not.
   A volume the owner rated before it was here takes its place in its series and its rating; one whose number does not fit is
   left out and named.
6. Series, covers, lists, map and check as in steps 4 and 5 above, without pitches, and `python tools/texts.py check`.

**Shelf books without a score** ("not enough known" on the page): `python tools/taste.py batches <scratchdir> --thin`
writes them out, to be marked again with `tools/taste-prompt.md` and `python tools/taste.py merge <outputs>`.

**A reject the reader gives** ("not this one, because…") is a line in `book-rejects.jsonl`: `entity`, `level` (`author`,
`series`, `title` or `category`), `author`, `filter` (the axis id, or `access`), `why`, `at`, `source`. Scope it as
narrowly as the reason: an objection to *Earthsea* must not sink Le Guin.

## Getting new records from the catalogue

The steps above use what earlier sweeps pulled (`book-triage.jsonl`, `book-annotations.jsonl`, `book-editions.jsonl`,
`book-catalog.jsonl`). Sweep again when those run dry or the last `sweeps` entry in `book-cache.json` is older than
about two months: pull, `python tools/triage.py`, `python tools/fetch-annotations.py --from-triage`,
`python tools/fetch-editions.py <scratchdir>`, and add a `sweeps` entry with the queries, counts and what was not reached.
That last sweep writes `book-editions.jsonl` anew from Valašské Meziříčí only: put the rows it lost back from git, all of
Rožnov's among them.

## Triage — every pulled record gets a row

**`triage.py` is destructive on any run that is not a full re-pull, and its guard
does not catch that** (found 2026-08-27). It rebuilds `book-triage.jsonl` from
*only* the slice files present in the scratch dir, and the scratch dir does not
survive a session — so running it after a new one-slice sweep replaces 16,564 rows
from six earlier slices with the few thousand from yours. The empty-write guard
added on 2026-08-26 fires only when it reads *nothing*; one slice present is not
empty, so it writes happily. **So: run it only when you have just re-pulled every
slice in `SLICES`. Otherwise append your rows** — load the file, keep the header
and existing rows, dedupe new ones on `(t, a, y)`, and give them a new `src`. That
is what the 2026-08-27 kids-heading sweep did (6,174 appended, 605 already
present), and it is the only safe pattern for an incremental sweep.

**Author strings from MARC are inverted, and every join in `triage.py` assumed
they were not** (fixed 2026-08-27). `surname()` took the last token of the name,
which is right for `responsibilityStatement` ("Rick Riordan") and turns every
authority heading into a *first* name ("Riordan, Rick" → `rick`). A slice built
from MARC field 100-a therefore joined against nothing: `read_authors()`,
`rejected_authors()` and `known_authors()` all silently missed, and the 2026-08-27
kids slice carried 16 already-read rows where it should have had 97. The cost
landed downstream — already-read books reached a model pass, and **all five of its
top scores were books already in the log.** `surname()` now splits on the comma
when there is one, which is unambiguous because natural order never contains one.
**Whenever you build a slice from a new field, check one known-read author's
classification before spending anything on it** — one grep would have caught this.

**A new slice may need its own band logic, because `classify()` encodes the
default queue policy rather than the truth.** Its `childrens` class returns band
`X`, which is right when children's books are being kept *out* of the queue and
exactly wrong when they are the target — the 2026-08-27 screen would have
auto-dropped its entire pool. When a sweep deliberately targets an auto-dropped
class, set the band from the sweep's own filter and record what it means; `conf`
stays `auto` either way.

**Tier-1 classes go stale, and two of them drop by SURNAME** (found 2026-10-24).
`book-triage.jsonl` is a snapshot: its `rejected` class still carried *Kolo času* and
*Jméno větru* months after no reject row matched them, so 37 print rows sat dropped by
rejects that no longer existed. And `rejected_authors()` / `read_authors()` key on the
surname alone, so one author-level row or one read author drops every namesake: a wrong
"Anthony Ryan — access" row hid all of his Host print, and Pierce Brown, Andy Weir and
Suzanne Collins hide every Brown, Weir and Collins on the shelf. **Before trusting a
`rejected` or `already-read` drop, re-check it against the current files** — import
`tools/triage.py` and call `rejected_titles()` / `rejected_authors()` on the row.

**A tier-1 `drop` is not a reject.** It means *not pursued, low confidence,
revisit on request*. Only `book-rejects.jsonl` kills a title, and only by naming
the axis. This distinction is what lets triage be cheap: it never has to justify
itself, so it can be wrong without silently excluding anything.

**Never quote a tier-1 band as a prediction.** `A?` means "a regex thought this
might be worth twenty minutes", nothing more.

## Where to sweep

**Name-first searching only ever confirms books already thought of** (learned
2026-08-26). If every candidate comes from the Authors table plus your own recall
of famous genre fiction, the pool inherits exactly those blind spots, and
everything the library holds in Czech translation that never got famous in English
stays invisible. A sweep on 2026-08-26 found four proposable titles that eleven
prior name-first passes had all missed, including the single strongest
worldbuilding case in the catalogue (*Děti času*).

The catalogue **is sweepable** — see the parameters under Access. Two axes
actually yield:

- **Publisher-scoped, because Czech imprints sort themselves by audience.**
  Adult/translated SF-F: *Triton* / *Planeta9*, *Laser-books*, *Argo*, *Baronet*,
  *Návrat*, *Polaris*, *Host*. Skip for this reader: *Fragment*, *CooBoo*,
  *Dobrovský*, *Mystery Press* and *Slovart* romantasy (crude sexual content is
  central there, not incidental), and *Crew* (manga — wrong format, not a
  judgement).
- **Theme keywords tied to the profile, not the genre** — `první kontakt`,
  `kolonizace vesmíru`, `utopie`, `totalitní`, `svědectví`, `vzpomínky`.

**What does not work:** genre terms (`fantasy`, `science fiction`) sorted
`-REZS_ROK`. That returns the library's current intake, which is overwhelmingly
YA, romantasy and manga — ~1000 records scanned for almost nothing usable. Sort
`REZS_ROK` (oldest first) or scope by publisher to reach the canon instead.

### Completeness — the catalogue is fully enumerable (found 2026-08-26)

**Every sweep before this date was keyword-first, so it could only ever find
records somebody had tagged.** That is a real blind spot and it is now a *choice*,
not a limit:

- **`q=` (empty) returns the whole catalogue** — 109,269 records, 1093 pages at
  `pageSize=100`. Deep pagination genuinely works: page 1093 returns the 69-record
  tail, and 1200 returns HTTP 500 because it is past the end, not because of a
  result cap. So there is no 10k ceiling to work around.
- **Nationality-of-prose headings are applied far more systematically than genre
  tags**, and they are the right axis for this reader, because almost every
  candidate ever proposed is Anglophone fiction in Czech translation:
  `anglicka proza` 4,129 · `americka proza` 2,796 · `ceska proza` 8,803 ·
  `romany` 12,440. The first two together are 6,925 records / 70 pages and cover
  the translated shelf **regardless of whether anyone tagged the book "fantasy"**.
  That pass found 2,721 authors no genre sweep had ever surfaced.

**Prefer a heading sweep over a genre sweep** when the goal is coverage rather
than a quick top-up. Genre terms are for targeting; nationality headings are for
completeness.

**One category breaks that rule, and it is the children's shelf** (found
2026-08-27). `literatura pro deti a mladez` enumerates cleanly at 6,779 records
and yielded twenty proposable crossover titles — but the *best* of the crossover
canon is not in it, because a library files a book by who borrows it, and once a
children's book becomes an adult classic it moves to the adult prose shelf.
*Nekonečný příběh*, *Momo*, *Sofiin svět*, *Alenka*, *Medvídek Pú*, *Zlodějka
knih*, *Robinson Crusoe*, *Huckleberry Finn* and *Chlapec v pruhovaném pyžamu*
were **all absent** from the heading and were recovered only by a named-canon pass
afterwards. So for a *crossover* target the heading sweep and the name-first pass
are complements, not alternatives: the heading finds what is shelved as children's,
the names find what outgrew the shelf. Run both, and say which found what.
The same pass also established that a named-canon query is the only way to prove a
famous title is *absent* — the sole Richard Adams holding is *Příběhy z Kamenitého
vrchu*, which is the *Tales from Watership Down* sequel, so "Adams is held"
would have been the wrong conclusion from a surname match.

## Access

The reader always borrows from the same library: Městská knihovna Valašské
Meziříčí, catalogue at https://katalog.mekvalmez.cz/. Check every candidate's
access yourself — never ask the user to check or wait for them to report back.

**Check the cache first.** For each candidate, look it up in `book-cache.json` and
honour the TTLs in `_ttlDays`:

| Cached state | TTL | On a hit within TTL | On expiry |
|---|---|---|---|
| `cz: verified` | 180 days | trust it; library holdings don't vanish | re-query the catalogue |
| `cz: none` | 90 days | trust it | re-query |

**A cached `none` is a dated fact, not a property of the book.** *Mistborn* was
cached "no audio exists" on 2026-08-19 and again on 2026-08-22, and the identical
query returned a full three-part reading on 2026-08-26. Never report a book as
unavailable from a cache entry older than its TTL, and never let a stale `none`
keep a book off the list.

### Route 1 — Czech print from the library

```
curl -sL -A "Mozilla/5.0" --get --data-urlencode "q=<title without diacritics> <author surname>" \
  --data-urlencode "pageSize=100" "https://katalog.mekvalmez.cz/api/search"
```

Read `result.content[].name` plus `responsibilityStatement.text` — that field
distinguishes a translation, a comic adaptation and an audio edition.
`result.totalElements` / `totalPages` give the real hit count.

- **Strip the diacritics.** A query whose first significant word carries one
  returns zero hits: `Tři mušketýři`, `Půl krále`, `Jurský park`, `Temná hmota` all
  came back empty while the books are on the shelf. Author surname alone also
  works. Never treat a diacritic query's `NO HITS` as absence.
- **Working parameters** (corrected 2026-08-26 — the old note had the names wrong
  and wrongly concluded the API returns 10 hits only): `pageNumber` and `pageSize`
  work, `pageSize` up to **100** (150+ → HTTP 500). `page` / `size` do 500.
  **`pageNumber` is 1-based** (added 2026-08-27): `pageNumber=0` returns HTTP 500,
  which reads as a broken parameter rather than an off-by-one and cost a whole
  68-page pull before it was diagnosed. Page 1 through `totalPages` inclusive.
- **The MARC detail is in the search response, and it is worth parsing.** Every
  record carries `detailTableRows`, whose labelled fields include *Hlavní záhlaví -
  osobní jméno* (the authority-controlled author, far cleaner than splitting
  `responsibilityStatement`), *Rejstříkový termín - žánr/forma*, *Rejstříkový termín
  - klíčová slova*, *Anotace* and *Fyzický popis*. Two of those are strong cheap
  filters: the genre/form term separates `leporela` / `komiksy` / `manga` /
  `populárně-naučné` / `pracovní sešity` from actual prose, and the page count in
  *Fyzický popis* is **the cheapest picture-book discriminator there is** — 1,142 of
  6,779 children's records are under 100 pages. **But it cuts exactly at Little
  Prince length**, so a short canonical title has to be recovered by name; the
  2026-08-27 pass had to treat its own under-100 bucket as an unreviewed gap.
  `sorting` takes `relevance`, `PNAZEV`, `REZS_AUTOR`, `REZS_ROK` (oldest first),
  `-REZS_ROK` (newest first). `q` supports boolean `AND` and trailing wildcards.

  **Parse it as `columns`, not as `label`/`value`** (cost a whole pass 2026-08-31).
  The shape is `detailTableRows[].columns[0].content` = the label, `columns[1].content`
  = the value **as HTML** needing tag-stripping and `html.unescape`. There are no
  `label` or `value` keys, so a parser that reads them returns an empty dict for every
  record and **fails silently** — 52 records read as annotation-free when 40 carried a
  real Czech summary. Labels repeat (the same term twice, once per language), so
  concatenate rather than overwrite.
- **Check the edition, not just the title.** An audiobook-only publisher (Témbr,
  OneHotBook, Tympanum) can mean the catalogue carries no print copy.
- **An ENGLISH-language print holding is not a route, and the publisher list missed it**
  (found 2026-08-31). The rule is Czech print *or* a free English **audiobook**; English
  *print* fails, because English text breaks immersion. `triage.classify()` detects a
  foreign edition from `FOREIGN_PUB` alone, and that list held `"tor books"` while this
  catalogue writes the imprint as plain **`Tor`** — so two English Tor editions were
  classed `print`, became `cz.state: verified`, and reached a promotion agent as readable.
  The word-start-only matching in `_BOUNDARY` was the dodge that hid it (bare `"tor"`
  would have caught Torst and Pistorius). Fixed with a `_WHOLE` tuple that matches at
  **both** ends. **The general rule: when a needle is both a whole publisher name and a
  fragment of a Czech one, it needs two boundaries, not one** — and the record's own
  `angličtina` keyword is a second signal worth checking before trusting a route.
- **A library e-loan is its own route, and it looks exactly like print** (found
  2026-10-24). `fond.fondType == "eloan"` (fond *eKnihy a eAudio*, eReading) carries the
  print book's publisher, page count and ISBN, and nothing else on the record says
  e-book. Read as print, 11 such books reached the shelf as verified. The reader screens
  e-loan-only books but keeps them apart (ruled 2026-10-24), so such a book is
  `cz.state: eloan` with the e-loan record as `recordId`/`recordUrl`, and the viewer hides
  it unless the Access filter names e-loans. Print always wins the route. Two more tells: an
  e-loan has **no** `responsibilityStatement` (the author is only in `primaryAuthors`, so
  every e-loan row reached `book-triage.jsonl` with an empty author — `aCat` carries the
  recovered one), and `GET /api/exemplars?document=<id>` returns `[]` for it while a real
  holding lists its physical copies.
- **A second library, Rožnov pod Radhoštěm, fills the primary's gaps** (ruled 2026-10-25:
  "pull books that are in different library if they are not at the primary one", kept a
  filterable source). Catalogue `https://katalog.knir.cz`, the same Portaro API. A route
  there carries `cz.library: "roznov"`, its `recordUrl` points at that catalogue, and
  `cz.branches` lists the buildings with a borrowable copy. **Never route there when the
  primary holds print** — check the primary first, including under an author-keyed work
  (three e-loan works on 2026-10-25 had primary print under `title~author`). Confirm a
  physical copy with `api/exemplars?document=<id>` and ignore the department
  "Středisko, ztracené knihy", which is where lost copies sit. `tools/second-library.py`
  does it: `pull` the monographs, `routes` for books with no primary print, `triage` for
  works the primary's sweeps never returned. `tools/fetch-library.py` skips these routes,
  because it would re-search the primary with the other library's record id.
- **The other fields, verified against a live record 2026-08-26:**
  `publishers[0].text` (the whole "V Praze : Odeon, 2008" string), 
  `publicationStartYear.value`, `isbns[0].text`, and `id` — the record UUID, which
  is the borrow link. Flat `publisher` / `year` keys do not exist, and reading them
  returns empty strings that look like missing data.
- **Match `čtou` as well as `čte`.** A two-narrator record says "čtou Josef Somr a
  Magdalena Sidonová", and a singular-only pattern read Hrabal's *Pábitelé* — held
  in this library solely as a Popron audiobook — as print. Use `čt[eo]u?`, `načet`
  and the audio publisher list together.
- **Unavailable, don't retry:** facet values come back empty and `requestedFacets`
  500s; the CSV/XLS export (`/export?target=…&object=…`, capped at 400 records)
  returns HTTP 504 even with a session cookie.

Existence is the bar — this confirms the catalogue *carries* the title, not
real-time loan status, and that is fine.

**Record the borrow link, not just the fact.** Every Czech-print hit gets
`cz.recordId` and `cz.recordUrl` so the viewer app can link straight to the
catalogue record:

```
python tools/fetch-library.py <today YYYY-MM-DD> [book-key] [--force]
```

That tool also pulls the **Czech edition cover** — `api/files/<record.cover.id>`
returns a `source` pointing at obalkyknih.cz — which beats the Open Library
cover, because it is the edition actually on the shelf.

Three facts about it, all verified 2026-08-26 rather than guessed:

- The record page is `https://katalog.mekvalmez.cz/records/<uuid>`. The route was
  read out of the catalogue's own SvelteKit route manifest
  (`_bundle_/immutable/entry/app.*.js` contains `records/[recordId]`).
  **Probing URLs proves nothing here** — the server returns the same 113 KB SPA
  shell for every path, including nonsense ones, so every candidate route
  "worked".
- `recordId` is the search record's `id` (a UUID), not `directoryId`:
  `api/records/<uuid>` resolves, while a bogus UUID and the directoryId both
  return `ItemNotFoundException`.
- **Match on the publisher, not only the title.** *Pilíře země* matched the
  Témbr **audio** edition ahead of the Knižní klub print one, with nothing in
  the title or responsibility statement to tell them apart. Témbr, OneHotBook,
  Tympanum, Audiotéka, K. E. Macan and Supraphon are audio imprints and are
  penalised. A wrong borrow link is worse than none, so an ambiguous match is
  left unlinked and reported.
- **Read back every link it writes for a title with many print editions**
  (2026-08-27). `pick()` scores title, surname and audio-ness only, so when a
  classic is held in eight print printings it has nothing left to choose with and
  reports a confident match anyway — 0 unmatched, 5 of 30 rows pointing at the
  wrong edition. It linked *Záhada hlavolamu* to a 1985 Munich émigré printing
  rather than the Albatros 2019 one, *V šeru dávných věků* to 1972 rather than the
  Burian 2024, and *Bylo nás pět* to 1994 rather than 2016. All are real print
  records, so nothing is *broken* — but the row then describes one edition and links
  another, which is the same silent-disagreement failure the publisher/year note
  above was written for. Diff `cz.recordId` against the edition the row claims and
  repoint by hand, stamping `cz.linkCheck` so the next `--force` run does not undo it.
- **The newest print record of a classic is often not the novel** (2026-11-10).
  `resolve()` prefers the newest print edition, and for *Tajuplný ostrov* both newer
  holdings were retellings that classified as print: Albatros 2014 reads "podle románu
  Julese Verna volně vypráví Ondřej Neff" (now caught by `ADAPT_RS`), and Sun 2018 is a
  69-page illustrated adaptation, which nothing catches because `classify()` never sees
  the page count. Read *Fyzický popis* on the chosen record; a novel under ~80 pages is
  an adaptation.
- **`fetch-library.py` failed to write** three times in nineteen runs with `OSError: [Errno 22]` on Windows; the file
  was left intact and a rerun succeeded, but check the JSON loads before going on.

## Covers and blurbs

`book-media.json` carries a cover URL and a neutral blurb per key, in three
namespaces because the viewer app's three tabs are keyed differently:
`media` by cache key, `readMedia` by a read book's `r:` id in `book-reviews.json`,
`rejectMedia` by a slug of `entity + author`. Regenerable: if it is missing or
stale, refetch rather than hand-writing it.

```
python tools/fetch-media.py <today YYYY-MM-DD>
```

Idempotent and additive — it fills only missing covers, keeps existing blurbs,
drops entries for keys no longer in the cache, and prints the keys that still
need a blurb. Run it after every screening pass; it refuses to guess the date.

- **Cover** — Open Library, several books in one search, by the Czech or the
  original title and the author. A picture is taken only when both surely fit, by
  the rules of `tools/holdings.py`; no cover is better than that of another book.
  A null cover with a `coverNote` is a gap, not an error — the app draws a
  typographic placeholder. A failed request leaves the row for the next run.
- **Open Library copy** — a `cover` on obalkyknih.cz (the Czech edition from
  `fetch-library.py`) also gets `coverOL` from the same search. obalkyknih.cz
  serves only registered library catalogues, so the GitHub Pages copy of the
  viewer shows `coverOL` instead. `null` means Open Library had none that fits;
  `--retry-missing` searches again. `--copies-only` finds just the missing copies,
  `--recheck` replaces or removes pictures of another book.
- **Blurb** — one neutral sentence saying *what the book is*. Authored, not
  scraped. It must not contain the judgement of whether the reader would like it.
