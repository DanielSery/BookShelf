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
A review given under an r: id before its book came to the shelf counts as that of the shelf book (on_shelf).

    python tools/readlog.py        # every read book, withdrawn included
"""
import io
import json
import math
import os
import re
import sys
import unicodedata

SOURCE = "repository"
REVIEWS, MARKERS = "book-reviews.json", "book-markers.json"
# Bands as the reader drew them in the 2026-11-09 rerank; a word counts as a typical score in its band.
WORDS = {"endorse": 92, "recommend": 75, "neutral": 60, "discourage": 50, "oppose": 30}
SLUG_MAX = 150  # Must match RV_ID_MAX in review.js.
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


def slug(title, author):
    """The r: id of a book added by hand. Must match rvNewId in review.js."""
    text = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", f"{title} {author}")).lower()
    words = "".join(c if unicodedata.category(c)[0] in "LN" else " " for c in text).split()
    return "r:" + "-".join(words)[:SLUG_MAX]


def shelf_slugs(books):
    """{r: id: c: id} of the shelf books by their Czech and original title; None for an id two books share.
    Must match shelfSlugs() in data.js."""
    out = {}
    for b in books:
        for i in {slug(t, b.get("author") or "") for t in (b.get("czTitle"), b.get("title")) if t}:
            out[i] = None if i in out else "c:" + b["key"]
    return out


def on_shelf(reviews, folder=""):
    """The reviews with those of books that came to the shelf since moved to their c: ids; a review of the shelf
    book itself wins. Never written back. Must match shelfReviews() in data.js."""
    def load(name, part):
        try:
            with io.open(os.path.join(folder, name), encoding="utf-8") as f:
                return json.load(f)[part]
        except FileNotFoundError:
            return {}

    given = [i for i in reviews if i.startswith("r:")]
    if not given:
        return reviews
    series = load("book-series.json", "series").values()
    was = {"r:" + m["was"]: "c:" + m["key"] for s in series for m in s["members"] if m.get("was")}
    volumes = {"r:" + v["id"] for s in series for v in s.get("others", ())}
    titles = {t for s in series for t in s.get("read", ())}
    known = {"r:" + k for k, f in load("book-read-facets.json", "facets").items() if f.get("genre")}
    by_hand = {i for i in given if i not in {*was, *volumes, *known} and reviews[i].get("title") not in titles}
    target = {**(shelf_slugs(load("book-cache.json", "books")) if by_hand else {}), **was}
    moved = {}
    for i in sorted(given, key=lambda i: i not in was):
        if (i in was or i in by_hand) and target.get(i):
            moved.setdefault(target[i], []).append(i)
    renamed, dropped = {}, set()
    for to, old in moved.items():
        if "score" in reviews.get(to, {}):
            dropped.update(old)
        else:
            renamed[old[0]] = to
            dropped.update([to, *old[1:]])
    return {renamed.get(i, i): rv for i, rv in reviews.items() if i not in dropped}


def hidden():
    """Ids of the topics the reader never wants to be offered."""
    if SOURCE == "account":
        return _account("hidden.json")
    with io.open(MARKERS, encoding="utf-8") as f:
        return [m["id"] for m in json.load(f)["markers"] if m["kind"] == "veto"]


def rows(path=REVIEWS, kind=None, withdrawn=False):
    """Every read book, in log order as far as it is known; kind 'c' or 'r' keeps only that kind of id."""
    out = []
    for k, rv in on_shelf(doc(path)["reviews"], os.path.dirname(path)).items():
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
