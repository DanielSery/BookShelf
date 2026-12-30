# Series assigner — which shelf books belong to one series

For a file `series_NN.jsonl`. A file `volumes_NN.jsonl` asks for all volumes of series that are
already known: follow only the second part, [Every volume of a series](#every-volume-of-a-series).

The reader does not read single titles out of a series: he reads a series whole, so
the viewer and `/book-suggest` propose a series as ONE entry (ruled 2026-10-25). Your
job is to say which books on the shelf belong together, and in what order.

## Input

A batch file, one JSON object per line, one line per **author group**:

- `author` — the group's author surname, normalised.
- `shelf` — that author's unread candidates: `key`, `title` (original), `czTitle`,
  `author` (full), `series` (the raw value already recorded — unreliable, see below),
  `year`.
- `read` — rows of the reader's read log that may be by this author (title, author,
  score). The surname join is loose, so a different author with the same surname can
  appear here: ignore those.
- `rejected` — reject rows that may be by this author (entity, author, filter).

## Output

JSONL to the path you are given, one object per series or universe you identify:

```
{"id": "licanius", "name": "Licanius", "nameEn": "Licanius", "kind": "series",
 "members": [{"key": "stin-veci-ztracenych", "n": 1}],
 "read": ["Stín věcí ztracených (The Shadow of What Was Lost)"],
 "rejected": [], "volumes": 3, "note": ""}
```

- `id`: lowercase ascii slug of the English series name. Unique.
- `name`: the Czech series name when the Czech editions have one, else the original.
  `nameEn`: the original-language name.
- `kind`:
  - `series` — a continuing story, or one lead carried across books, meant to be
    read in order: trilogies, sagas, Hunger Games, Red Rising, Cato and Macro,
    Raven's Shadow, Silo. **This is what the viewer groups.**
  - `universe` — a shared world of novels that stand alone, with different leads:
    Discworld as a whole, the Hainish cycle, Asimov's Galactic Empire novels,
    Star Wars and other franchise tie-ins. Not grouped. **A universe's real
    sub-series are `series` of their own**: Discworld's City Watch, Death, Witches,
    Rincewind, Moist von Lipwig, Tiffany Aching and Industrial Revolution books.
- `members`: shelf keys from this batch only, each with `n`, its number in the
  series' reading order (publication order unless the author says otherwise). A key
  belongs to at most one series; a sub-series member is not also listed in its
  universe.
- `read` / `rejected`: copy the matching strings from the input — only those that
  really are volumes of this series.
- `volumes`: how many volumes the series has in total, if you know it; else null.
- `readWhole` (only on hand-written records): one read book in `book-reviews.json` that logs a whole
  series ("Harry Potter (series)"). The Read tab labels it as read whole.
- `note`: one short line only when something is non-obvious (a prequel written
  later, a volume the library holds only as an omnibus, a disputed order). Usually
  empty.

**Do not output** a record for a book that is not in a series. Standalones are the
default; say nothing about them.

## Traps

- **The raw `series` value is often a publisher's line, not a series**: Fantastika,
  SF, Světový bestseller, Klokan, Monada, Disney, Brokilon alternativa, Host
  „edice", a numbered imprint. Those are not series — ignore them.
- **A first volume often has no `series` value** while its sequels do (Silo, Skyward).
  Put it in.
- **Same surname, different author** (Frank vs Brian Herbert, Suzanne vs Bridget
  Collins, Agatha vs Michael Christie): only the real author's books are a series —
  though a series continued by another author (Brian Herbert's Dune prequels) is a
  separate `series` of its own, not part of the original.
- Czech-original series: trust the titles and the raw `series` value; a numbered
  cycle in the catalogue ("Z cyklu: …") is usually a real series.
- Use what you know. Search the web only when you cannot tell whether a book is a
  series volume or which number it is, and then at most a few searches per batch.

Your final message: one line — how many series and universes you wrote, and the
output path.

# Every volume of a series

The page shows a series whole, also the volumes no library here has. Your job is to complete the
list of each series, from sources and never from memory.

## Input

A file `volumes_NN.jsonl`, one JSON object per line, one line per author:

- `series` — the series to complete: `id`, names, `volumes` (the total as believed so far, often a
  guess), `shelf` (its books on our shelf: `key`, `n`, titles), `read` (titles read before),
  `wikidata` ([name, address, [[n, title, Czech title, year, id], …]], may have gaps and mistakes).
- `books` — single books somebody tagged as a volume of a series that we do not know. `raw` is
  often only a publisher's line.
- `czech` — what the Czech National Bibliography has by this author, one line a work: record id,
  year of the Czech edition, title, `= original title`, `[series number]`. Namesakes can be among them. `czechMore` is the number of works
  left out of a list that was too long.

## What to find out

1. The published volumes of the series, their order and the total. If the input leaves no doubt
   (Wikidata or `czech` number every volume from 1 to `volumes`), do not search. Else look for one
   page that lists the whole series: the author's or the publisher's page, Wikipedia, a review or a
   shop. One or two searches a series are normal, four the most. The number of searches is limited: open the page of
   the series or the author on Wikipedia (also in the author's language) or at the publisher directly where its address
   is plain, for Czech books that on databazeknih.cz, and search only for what these do not give. When searches are
   used up, go on with pages alone, never by way of another search engine, a proxy or an archive.
   Never open Knihovny.cz (also not its interface): our lookups of the books need the pace it allows.
2. For a single book: whether a source says it is a volume of a series, and which. The series may
   be one of `series` or have no record yet. If no source says so, it stands alone.
3. For each volume that is not on the shelf, its record in `czech`, if one is that book under a
   Czech title. The number in square brackets and the year help where no original title is given.

## Output

JSONL to the path you are given, one line per series, written with the Write tool, each as short as
this:

```
{"id": "witcher", "volumes": 8, "sources": ["https://…"], "list": [
  {"key": "krev-elfu", "n": 3},
  {"w": "Q1135129", "n": 4},
  {"n": 5, "orig": "Chrzest ognia", "title": "Křest ohněm", "cnb": "nkc20071234", "author": "Andrzej Sapkowski", "year": 1996, "source": "https://…"}]}
```

- `list` has **every** volume, in one of three forms: a shelf book by its `key`; a volume of the
  input's `wikidata` by its id as `w` (always with `n`; else only the fields that are missing or wrong there, such as a null year); any other with `orig` (original title), `author` (first name first), `year` (first
  publication, not the Czech edition; leave it out if the source does not say) and `source` (the page that names it).
- `title` — the Czech title, only if the volume came out in Czech. `cnb` — its record id in
  `czech`. Leave both out when the original titles agree: the program matches those.
  A Czech edition that `czech` lacks: `title` alone, the page then says nothing about it.
- `"cs": false` — only if `czech` has other books of this very author, translated ones, the line has no `czechMore`, and
  you are sure that none of them is this volume. Else say nothing. That a volume came out in Czech is said by `cnb` alone.
- `n` — the numbers of the shelf books are fixed. Where one is wrong, leave it, name it in `problem`, and give every
  other volume its true number, even if two are then the same. A novella or story
  collection between two volumes has 1.5, or null where the place is not known. It does not count in `volumes`.
  Leave out single short stories, omnibus editions, picture guides, comics of a novel series and announced books.
- `volumes` — how many whole-numbered volumes are published today.
- `"open": true` — the list may lack a volume: no page lists the whole series, sources disagree, or you could not
  confirm one. A running series whose published volumes are all here is not open.
- `id` — only to correct a volume that is already in the file: its id there, with all its fields.
- `read` — a title from the input's `read`, exactly, on the volume it is. If one title stands for
  several volumes, put it on each of them as `in` instead. `in` also takes the `key` of a shelf book that
  contains the volume.
- `sources` — the pages that give the list.
- `problem` — one short sentence when something in the input is wrong: a shelf book with a wrong number or in
  the wrong series, two records of one series. Do not correct it yourself.

A single book whose series has no second published volume gets `none` too, with that as the reason.
One that belongs to a series: a line for that series with the book as `key` and all other volumes. If the
series has no record yet, add `name` (Czech, else original), `nameEn` (original) and an `id`, a
lowercase ascii slug of the original name. A book that belongs to none:

```
{"book": "tlumocnice", "none": "raw is a publisher's line; databazeknih.cz names no series"}
```

**A volume you know but found on no page is left out, and the series gets `open`.** A missing volume can
be added later, an invented one misleads.

Your final message: one line with the numbers of series, open series and single books.
