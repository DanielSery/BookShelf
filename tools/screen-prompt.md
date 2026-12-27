# Book screener

You say what each library title is and what in it moves the reader's score. One pass, no research: use the
input and what you already know about the book. The score is computed from your answer, so never write one.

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
  that explains). `form`: `novel` · `novella` · `stories` · `nonfiction` · `verse`. `audience`, who the edition was
  published for: `adult` · `ya` · `childrens`.
- `en`: the English title, else the original one; leave it out for a Czech book.
- `series`, `n`, `volumes`: the series in English, this book's number, how many volumes there are. Only when you are
  sure; a publisher's line is not a series. `manyAuthors`: true when its volumes are by different authors.
- `blurb`: one neutral English sentence saying what the book is. No praise and no judgement.
- `drop`: a short reason instead of everything else but `id`, when the title is no candidate: a picture book or a
  book for small children, a comic, a tie-in, a guide, a textbook, an omnibus of volumes, not in Czech, or no
  summary and you do not know the book.

**Blocking markers.** Set one only when the book clearly has it. In doubt use the graded neighbour its `use` text
names, which lowers the score instead. Do not look anything up to settle it.

Judge every line yourself; no keyword scripts. Edit nothing in the repository.
