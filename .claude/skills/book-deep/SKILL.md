---
name: book-deep
description: "Deep-dive candidates one at a time until enough of them hold a good predicted score: read the opening from an authorized excerpt, read the critical reader reviews, and correct the book's taste markers from those sources. Takes a filter (genre, form, audience, access route), a target count and a dive budget. Use when the user asks for a deep dive, a deeper or verified recommendation, or 'find me N good <genre> books'. Also use for '/book-deep'."
allowed-tools:
  - Read
  - Write
  - Edit
  - Grep
  - Bash
  - Agent
  - WebSearch
  - WebFetch
---

# Book deep — check a book's markers against its sources

```
SELECT -> DIVE (parallel) -> RECORD -> STOP? -> (loop) -> PRESENT
```

**Why this exists.** A shelf book's score is computed from its taste markers, and those come from one pass over a
library summary. The summary says little about how the book opens, who disliked it and why, or what is on the page
that the reader avoids. A dive reads those sources and corrects the markers; the score follows by itself. No range
and no estimate is written (agreed 2026-12-27).

**What it does not fix.** The weights come from the reader's reviews, so a dive cannot correct a wrong weight. A
dived score is still a prediction from second-hand evidence.

## Ownership

`tools/deep.py record` writes `book-taste.jsonl` (the dived book's markers) and `book-deep.jsonl` (one line per dived
book: the evidence for each marker, and the markers and score before). Nothing else. A volume that must be read first and
is missing is `/book-screen`'s job: say so and stop there.

## Arguments

- **Filter**: any of `genre` (sf · fantasy · litfic · historical · testimony ·
  allegory · thriller · ideas, or the tag `exploration`, which matches `tags` instead, or one of
  `ancient` · `medieval` · `medieval-fantasy` · `modern-war` · `ww2` · `holocaust` ·
  `communist-era` · `space` · `big-questions` (memoir, biography, popular science, essays,
  faith non-fiction, and every `ideas` book) · `true-story` (memoir, biography or history as a main
  strand, and novels whose own story happened) · `inner-life` (books carried by a character's own
  thoughts and feelings, told from inside, not by events; fiction or true) · `introspective`
  (states of mind are the subject; manuals out, and thrillers unless they are also `inner-life`) ·
  `first-person` (told in the first person, wholly or in part), which match the similarity profile in `book-profiles.jsonl`
  by the rules in `PROFILE_TAGS` of `tools/deep.py`), `form`,
  `audience`, matched against `book-cache.json`.
  Several genres means one independent run per genre, each with its own target.
- **Route**: `cz` — Czech print verified in the library (what the reader means by
  "hard cover" or "paper") — `en`, or `either` (default).
- **Target**: how many good books to find. Default 3.
- **Budget**: the most dives per run. Default 8. Hitting it is a result, not a
  failure: report what was found.

`dive <title>` instead dives that one book, whatever its rank, and skips Phase 4. A
book already dived is dived again only this way (`record --again`).

**Good** means a score of 80 or more after the dive.

## Phase 1 — SELECT

`python tools/deep.py select --genre fantasy --route cz` lists the undived candidates with a score, best first, with what
drives each score. Leave out what is in Snoozed, and skip a volume whose earlier volume is unread: check `prereq` and
also `series` and `flags`, because most cache rows carry no `prereq`. Dive the earliest unread volume instead.

Dive in batches: the first batch is the target size, each later one the shortfall, never more than the budget.

## Phase 2 — DIVE

One `general-purpose` subagent per book, all of a batch in parallel, in the background.
`python tools/deep.py payload <scratch>/deep <key>...` writes one brief per book: its markers and score, the cache entry, the
Czech edition, the blurb and the notes so far. The prompt names that file, tells the subagent to follow "The dive"
below, and adds anything worth checking first. The subagent writes **one file only**, its JSON at
`<scratch>/deep/out/<key>.json`.

### The dive (subagent instructions)

**Read first:** `tools/taste-prompt.md` and `book-markers.json`: what each marker means and its strengths.

**Gather, at minimum:**

1. **The opening, from text.** An authorized excerpt of the first chapter: a
   publisher's excerpt page, the author's site, a Reactor/Tor excerpt, a
   Czech publisher's *ukázka*, Google Books. Does the first strand hold the reader before the book switches, and does he
   have the context to read the first scene? Without an excerpt, mark an opening marker only when several
   readers describe the opening the same way.
2. **The critical voices.** Goodreads 1-3 star reviews, and the comments on
   databazeknih.cz (`?c=all`, every page) and cbdb.cz: why people stopped, and where.
3. **The facts the markers key on.** Plot summaries and content notes: how power is conferred in the world, an
   investigation as the plot, sexual content (volume, explicitness, crudeness), infidelity, a same-sex relationship and
   whether a lead has it, a one-sided competence contrast between the sexes, faith and prophecy, the ending.
4. **The praise, as carefully as the complaints.** Half the recorded misses were books predicted too low. Set the
   positive markers a consistent reception supports.

**Return** exactly one JSON object:

```json
{"key": "...", "m": {"rootable-lead": 3, "early-stall": 1}, "readingOrder": "standalone",
 "evidence": {"early-stall": {"note": "Three reviewers put it down in the first 60 pages.", "src": ["https://..."]}}}
```

- `m` is the book's whole new marker set, not only the changes.
- `evidence` has an entry for every marker you add, change or remove, and for any you confirmed: a note of one to three
  sentences, with a short quote where there is one, and the URLs it rests on. A note without a source says it is
  from memory.
- A blocking marker needs a source and a clear case. In doubt use the graded neighbour its `use` text names.
- `readingOrder`: standalone, volume 1, or which volume comes first.

## Phase 3 — RECORD

`python tools/deep.py record <scratch>/deep/out/*.json` checks every file and refuses the whole call if one fails
(`--check` only checks). It prints the score before and after. Send a failing one back to its subagent (SendMessage)
instead of patching it. **Read the evidence of every blocking marker yourself** before recording.

## Phase 4 — STOP?

Count the good books. Under target and under budget: take the next batch and go back to Phase 2. Otherwise stop.

## Phase 5 — PRESENT

The good books first, each with its score as a word (the bands in `/book-suggest`), the two or three markers that moved
it most since before the dive, and the library route, whose record you have just checked is still there. Then every
other book dived, one line each: the word before and after, and the marker that kept it out. Say plainly when the
run hit its budget short of the target. These are predictions: never present one as more than that.
