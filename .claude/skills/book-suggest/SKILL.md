---
name: book-suggest
description: "Pick what to read next from the already-screened shelf, or snooze a title. Reads the computed scores; it does not screen or mark books. Use when the user asks what to read next, for a book/author suggestion, or says to snooze/skip a suggestion for a while. Also use for '/book-suggest'."
allowed-tools:
  - Read
  - Edit
  - Grep
  - Bash
---

# Book suggest — pick from what is already screened

```
READ -> PICK -> PRESENT -> SNOOZE (on request)
```

The score is computed from the book's markers and tags, the same number the page shows. This skill only reads it:

| Owner | Writes |
|---|---|
| `/book-screen` | new books: markers, tags, access facts, rejects, covers |
| `index.html` | the reader's reviews in `book-reviews.json`, committed to `main` |
| **this skill** | the Snoozed list, and nothing else |

For browsing, the page is better: `./serve.ps1`, then <http://localhost:8777/>. Use this skill when the reader wants a
*decision*, "just tell me what to read", or wants to snooze something.

## Phase 1 — READ

- `python tools/taste.py scores --route cz --min 65 --limit 40 --json` — the candidates, best first, with the markers that
  drive each score. Blocked books, books without a score and books reviewed on the page are already left out. Narrow
  it with `--genre`, `--form`, `--audience`; `--route eloan` for e-loans.
- `python tools/readlog.py` — every read book, so nothing read is proposed.
- `book-series.json` — which candidates are volumes of one series (`kind: series`).
- `book-media.json`, `book-cache.json` — pitch, blurb, access and flags of the titles you shortlist (grep the key).
  A book without a pitch or blurb there has its Czech text in `texts-cs/shelf.jsonl` or `texts-cs/wider.jsonl`.
- `book-recommendations.md` — the Snoozed section, and only that.

State today's date to yourself: Snoozed and the access dates both compare dates.

## Phase 2 — PICK

Leave out anything read, anything in Snoozed whose `until` date has not passed, and anything without an access route.
A cached `none` past its `_ttlDays` is not an absence: say the access data is stale and offer `/book-screen`.

**A series is ONE candidate** (ruled 2026-10-25: "I do not read single titles from
series, so the series should be proposed as a whole"). Collapse every `kind: series`
record into one entry: its score is the mean of its volumes' scores, the same number the page shows, and a blocked
volume (`python tools/taste.py scores --blocked`) blocks the series. Never propose volume 2 alone, and never put two
volumes of one series on a shortlist.

Rank by score, then lead with whichever best matches what the reader said most recently, in this conversation or in the
notes of the latest reviews. That is the one thing the page's sort cannot do.

## Phase 3 — PRESENT

Default to **three** titles; give more if asked. Per title:

- **The score as one of the reader's five words**, never a number (ruled 2026-11-09): Endorse 85, Recommend 65, Neutral
  55, Discourage 45, Oppose below.
- **What it is**: the pitch, or the blurb, also the Czech one.
- **Why he would like it, and what may cost it**: the markers that add and take most, in plain words. If the reader
  disagrees with one of them, the marker is wrong: say so, and leave the correction to a separate request.
- **The access route**, Czech title first.

A series is labelled as one: its name (Czech first, original in brackets), how many volumes it has and how many are on
the shelf, then one line per volume with its own word and access. Say plainly when a volume is missing. **A volume
whose hard predecessor is missing** (`prereq` of kind `absent`, or `rejected` with `inherits: false`) is a high risk: lead
with it.

Argue each title from its own markers and from read books, never against the others on the shortlist. A recorded
`flag` naming a sibling volume is a fact and is fine to pass on ("read volume 1 first").

## Phase 4 — SNOOZE (on request)

Append to the Snoozed section of `book-recommendations.md`:
`- **Title** — until YYYY-MM-DD (reason)`.

Snooze is for *preference*: not right now, not in this mood. An absent access route is a dated fact in
`book-cache.json`, never a snooze. A taste objection is a line in `book-rejects.jsonl`, and `/book-screen` writes it.
