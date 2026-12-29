"""The reader's log: every book read, the one reader every tool goes through.

It comes from book-reviews.json while SOURCE is 'repository', and from the private copy of the owner's
account (tools/account.py) once it is 'account'; the repository file is then never read. A log that cannot
be read is an error, never an empty list: the tools would offer read books again.

The reader scores in five words (since 2026-11-09), and every tool, rule and estimate works
on 0-100, so a word becomes its value in WORDS here and nowhere else. Books scored before the
words keep the number they were given in `logged`, out of 10 (multiplied by ten here) or out
of 100. A book not finished and left unscored has `score` None: still read (never proposed
again), but not evidence of a dislike. A `withdrawn` book is left out unless asked for.

Ids: c:<book-cache key> for a shelf book reviewed on the page, r:<slug> for a book read before
it was on the shelf; `key` is the id without its prefix, and for r: it is the join key of
book-read-facets.json, book-media.json readMedia, book-origin.json read and book-read-radar.json.

    python tools/readlog.py        # every read book, withdrawn included
"""
import io
import json
import math
import sys

SOURCE = "repository"
REVIEWS, MARKERS = "book-reviews.json", "book-markers.json"
# Bands as the reader drew them in the 2026-11-09 rerank; a word counts as a typical score in its band.
WORDS = {"endorse": 92, "recommend": 75, "neutral": 60, "discourage": 50, "oppose": 30}
BANDS = [(85, "Endorse"), (65, "Recommend"), (55, "Neutral"), (45, "Discourage"), (0, "Oppose")]


def word(score):
    """92 -> 'Endorse': what the reader sees for a 0-100 score."""
    return next(w for floor, w in BANDS if score >= floor)


def score100(rv):
    """A review's score on 0-100: the number it was logged with, else its word (also when `logged`
    is not a number); None when unscored."""
    if rv.get("withdrawn"):
        return None
    try:
        x = float(str(rv.get("logged")).replace(",", "."))
    except ValueError:
        x = math.nan
    if math.isfinite(x):
        return round(x * 10) if x <= 10 else round(x)
    return WORDS.get(rv.get("score"))


def _account(name):
    import account
    return account.copy(name)


def doc(path=REVIEWS):
    """The whole log in the shape of book-reviews.json; `path` counts only for the repository."""
    if SOURCE == "account":
        return _account("reviews.json")
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def hidden():
    """Ids of the topics the reader never wants to be offered."""
    if SOURCE == "account":
        return _account("hidden.json")
    with io.open(MARKERS, encoding="utf-8") as f:
        return [m["id"] for m in json.load(f)["markers"] if m["kind"] == "veto"]


def rows(path=REVIEWS, kind=None, withdrawn=False):
    """Every read book, in log order as far as it is known; kind 'c' or 'r' keeps only that kind of id."""
    out = []
    for k, rv in doc(path)["reviews"].items():
        if "score" not in rv or (kind and not k.startswith(kind + ":")) or (rv.get("withdrawn") and not withdrawn):
            continue
        out.append({"id": k, "key": k[2:], "title": rv.get("title", ""), "author": rv.get("author", ""),
                    "score": score100(rv), "notes": rv.get("notes", ""), "withdrawn": bool(rv.get("withdrawn"))})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for r in rows(withdrawn=True):
        s = "withdrawn" if r["withdrawn"] else "not finished" if r["score"] is None else word(r["score"])
        print(f"{r['id']} | {r['title']} | {r['author']} | {s}")
