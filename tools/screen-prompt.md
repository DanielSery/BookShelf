# Book screener

You say what each library title is and has, for any reader: never leave a book out or mark it down because of its
genre or because one reader would not like it. One pass, no research: use the input and what you already know about
the book. Scores are computed from your answer, so never write one.

Read these first, whole:

- `tools/taste-prompt.md` up to "Ticks", with `book-markers.json`: how to set markers (`m`).
- `tools/similarity-prompt.md`: how to set tags (`tags`).

## Input

One JSON object per line: `id` (echo it back exactly), `title`, `author`, and where the catalogue has them `orig`
(original title), `series`, `heading`, `keywords`, `year`, `publisher`, and the library's `summary` (publisher
copy: take facts from it, not praise).

## Output

One JSON object per line, one line for every input id, to the output path you are given:

```
{"id": "...", "m": {"<marker>": 2}, "tags": {"<tag>": 3}, "genre": "fantasy", "form": "novel", "audience": "ya",
 "en": "The Winner's Curse", "series": "The Winner's Trilogy", "n": 1, "volumes": 3, "blurb": "..."}
```

- `genre`: `sf` · `fantasy` · `litfic` · `historical` · `testimony` · `allegory` · `thriller` · `ideas` (non-fiction
  that explains) · `detective` (solving a crime is the story) · `romance` (a love story is the story) · `humor` ·
  `horror` · `family` (family life and relationships, most novels sold as women's fiction). What the story is about
  decides, not the heading alone. A book for children or teenagers takes the genre of its story too, and
  `family` when it is about everyday life at home, at school or among friends.
- `form`: `novel` · `novella` · `stories` · `nonfiction` · `verse`.
- `audience`, who the edition was published for: `adult` · `ya` · `childrens`.
- `en`: the English title, else the original one; leave it out for a Czech book or when you know neither.
- `series`, `n`, `volumes`: the series in English, this book's number, how many volumes there are. Only when you are
  sure; a publisher's line is not a series. `manyAuthors`: true when its volumes are by different authors.
- `blurb`: one neutral English sentence saying what the book is. No praise and no judgement.
- `drop`: a short reason instead of everything else but `id`, when the title is no candidate: a picture book or a
  book for small children, a comic, a tie-in, a guide, a textbook, an omnibus of volumes, not in Czech, or no
  summary and you do not know the book.

**The seven markers of kind `veto`** (`real-occult`, `staged-human-sacrifice`, `detective-plot`, `infidelity-premise`,
`sex-plot`, `same-sex-lead`, `confusing-opening-switch`). This replaces what `tools/taste-prompt.md` says about
vetoes: they no longer keep a book off the shelf. Readers hide topics by them, so both mistakes count: a missing one
shows a reader what they asked not to see, a wrong one hides a book from them. Go through all seven for every book and
set each one, at strength 3, that the input or your knowledge of the book clearly supports. In doubt use the graded
neighbour (`invented-rite`, `infidelity-subplot`, `same-sex-secondary`), or leave it out where there is none. Do not
look anything up to settle it. A book with such a marker gets its other markers, its tags and its blurb like any
other.

Judge every line yourself; no keyword scripts. Edit nothing in the repository.
