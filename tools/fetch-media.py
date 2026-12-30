"""Refill book-media.json — cover URLs for everything the viewer app renders.

Run from the repo root:  python tools/fetch-media.py 2026-08-26

Three namespaces, because the app has three tabs and their rows are keyed
differently:

  media       candidates  — keyed by the book key in book-cache.json
  readMedia   read books  — keyed by their r: id in book-reviews.json (a slug of the title)
  rejectMedia exclusions  — keyed by a slug of entity+author in book-rejects.jsonl

Idempotent and additive: existing covers and hand-written blurbs are preserved,
only missing covers are fetched, and entries whose source row is gone are
dropped. Blurbs are never fetched — they are authored, and a candidate without
one is reported so /book-screen can write it.

One search asks for several books, by title and the beginning of the author's name,
as Open Library may spell the rest another way. The books not found are searched once
more by the titles of the editions, which takes Open Library much longer. A cover is taken only when title and
author both fit, by the rules of holdings.py: no cover is better than that of
another book.

A row whose lookup came back empty is left with cover=null and a coverNote, and
later runs skip it: the note SETTLES the row. Pass --retry-missing to search for
those again, once Open Library has had time to gain the cover. A row whose request
failed stays as it was, and the next run asks again.

A cover on obalkyknih.cz (the Czech edition, written by fetch-library.py) also
gets coverOL, an Open Library cover of the same work. obalkyknih.cz serves only
registered library catalogues, so the GitHub Pages copy of the viewer shows
coverOL instead. coverOL=null settles the row the same way a coverNote does.

Two options work on candidates alone and change nothing else in the file:
  --copies-only  find the missing coverOL of the Czech covers
  --recheck      search the books that show an Open Library picture again, and
                 replace or remove a picture that is of another book
With either, --limit N takes only N books, spread over the file.
"""
import argparse
import functools
import http.client
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import holdings
import readlog

UA = {"User-Agent": "CoCistDal/1.0 (book cover lookup)"}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "book-cache.json")
MEDIA = os.path.join(ROOT, "book-media.json")
REVIEWS = os.path.join(ROOT, "book-reviews.json")
REJECTS = os.path.join(ROOT, "book-rejects.jsonl")
OL_COVER = "https://covers.openlibrary.org/b/id/%d-M.jpg"
OL_SEARCH = "https://openlibrary.org/search.json"
OL_FIELDS = "key,title,subtitle,author_name,author_alternative_name,cover_i,isbn"
# Without the keys Open Library leaves the editions out.
OL_EDITIONS = ",editions,editions.key,editions.title,editions.subtitle,editions.cover_i,editions.isbn"
PACE = 1.1          # seconds between requests; Open Library allows 1 a second without an e-mail address
FAILURE_WAIT = 10
BATCH = 20          # books in one search
EDITION_BATCH = 5   # with their editions; Open Library gives up on a search after 10 seconds
SEARCH_MAX = 1000   # results in one search
EDITION_MAX = 200   # with their editions
MAX_FAILURES = 6    # failed searches for a single book in a row that end the run

# Entity strings that name a body of work rather than a book — look the author
# up instead of trying to search for "34 collections".
VAGUE = ("holdings", "short fiction", "collected fiction", "other titles",
         "non-fiction", "remaining", "religion treated", "titles on", "collections",
         "authors:")

# Notes in brackets without which the title would be that of another book.
VOLUME = re.compile(r"#|\b(tom|díl|kniha|svazek|část|book|vol|volume|part|omnibus|selection)\b", re.I)
PLAIN = str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D",
                       "þ": "th", "Þ": "Th", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ß": "ss", "ı": "i"})


def slug(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:60]


def clean_title(s):
    s = re.sub(r"\([^)]*\)", " ", s)          # (series), (#2-5), (Hranicaruv ucen)
    s = s.split(" / ")[0]
    s = re.sub(r"\b(series|saga|full series|trilogy)\b", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" ,#-")


class SearchFailed(Exception):
    """Open Library did not answer; nothing is known about the books asked for."""


class Stopped(Exception):
    """Open Library refuses, or keeps failing: do not go on asking."""


_last_request = 0.0


def request(url):
    """The JSON answer to one request, after waiting for its turn."""
    global _last_request
    time.sleep(max(0.0, _last_request + PACE - time.monotonic()))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
            return json.load(r)
    except (OSError, http.client.HTTPException, ValueError) as err:
        if getattr(err, "code", None) in (401, 403, 429):
            raise Stopped("Open Library refuses: %s" % err) from err
        time.sleep(FAILURE_WAIT)
        raise SearchFailed(str(err)) from err
    finally:
        _last_request = time.monotonic()


def fetch(query, editions=False):
    """The answer to one search."""
    fields, limit = (OL_FIELDS + OL_EDITIONS, EDITION_MAX) if editions else (OL_FIELDS, SEARCH_MAX)
    answer = request(OL_SEARCH + "?" + urllib.parse.urlencode({"q": query, "fields": fields, "limit": limit}))
    if "docs" not in answer:
        raise SearchFailed("an answer without results")
    return answer


@functools.lru_cache(maxsize=None)
def picture(cover_i):
    """What Open Library knows of a picture: its size and the edition or work it belongs to; None when it is gone."""
    try:
        return request("https://covers.openlibrary.org/b/id/%d.json" % cover_i)
    except SearchFailed as err:
        if getattr(err.__cause__, "code", None) == 404:
            return None
        raise


def is_cover(cover_i):
    """Not a "No image available" or a logo: Open Library has those as covers too, wide and at most 320 pixels."""
    known = picture(cover_i)
    if known is None:
        return False
    width, height = known.get("width") or 0, known.get("height") or 0
    return not height < width <= 320


def first_cover(covers):
    return next(((cover, isbn) for cover, isbn in covers if is_cover(cover)), (None, None))


def giving_up(get):
    """The same search, which ends the run when too many fail in a row.

    A failed search for several books does not count: it may only be too much for Open Library.
    """
    failures = 0

    def search(query, editions=False, several=False):
        nonlocal failures
        try:
            answer = get(query, editions)
        except SearchFailed as err:
            if several:
                raise
            failures += 1
            if failures == MAX_FAILURES:
                raise Stopped("%d searches in a row failed, the last with: %s" % (failures, err)) from err
            raise
        failures = 0
        return answer
    return search


def book(titles, author, series=None):
    """A book to look up: its titles, the preferred one first, each also without its note in brackets."""
    def without_note(m):
        numbered = re.search(r"\b\d{1,2}\b", m[0])
        return m[0] if numbered and (series or VOLUME.search(m[0])) else " "

    known = []
    for t in titles:
        for form in (t or "", re.sub(r"\([^)]*\)", without_note, t or "")):
            form = " ".join(form.split())
            if form and form not in known:
                known.append(form)
    return {"titles": known, "author": plain_letters(author or ""),
            "series": re.sub(r"\s*#\d+$", "", series or "")}


def plain_letters(name):
    """ø, ł and the like as plain letters: holdings.norm() would split the name there."""
    return name.translate(PLAIN)


def author_clause(author):
    """Any surname of the author, by its first letters: Masteron, Lindsayová and Strugackij are found too."""
    names = [w[:4] + "*" if len(w) > 4 else w for w in holdings.surnames(author)]
    # Open Library keeps the apostrophe, surnames() drops it.
    names += ['"%s"' % w.replace("’", "'") for w in re.findall(r"\w+['’]\w+", author)]
    either = " OR ".join(names)
    return "(author:(%s) OR author_alternative_name:(%s))" % (either, either)


def phrases(title):
    """The title as Open Library may have it, without a subtitle too, as it keeps that apart.

    The apostrophes stay: it does not find Angela's Ashes as "Angela s Ashes". A search skips an &.
    """
    title = title.replace("’", "'").replace("&", " and ")
    forms = (title, re.split(r"[:/(]", title)[0])
    plain = {" ".join(re.sub(r"[^\w\s']", " ", form).split()) for form in forms}
    plain |= {re.sub(r"\b[Aa]nd ", "", form) for form in plain}
    # A single letter, as in "D: A Tale of Two Worlds", is more than one search can take.
    long = {form for form in plain if len(form) > 1}
    return {'"%s"' % form for form in long or plain if form}


def query(wanted):
    groups = []
    for b in wanted:
        titles = " OR ".join(sorted({form for t in b["titles"] for form in phrases(t)}))
        groups.append("(title:(%s) AND %s)" % (titles, author_clause(b["author"])))
    return " OR ".join(groups)


def same_form(title):
    """The title without what differs between editions of one book: an article, an apostrophe, & for and."""
    title = re.sub(r"['’]", "", title.replace("&", " and "))
    title = re.sub(r":\s*(a|the) novel$", "", title, flags=re.I)
    return re.sub(r"^(the|an|a) (?=\w)", "", title.strip(), flags=re.I)


def full_titles(record):
    title, subtitle = record.get("title") or "", record.get("subtitle")
    return [same_form(t) for t in ([title, "%s: %s" % (title, subtitle)] if subtitle else [title])]


def fit(b, doc):
    """How well a result fits the book, lower is better; None when it is not surely the book.

    An edition is judged by its own title too, as the work often has only the original one.
    """
    people = [plain_letters(name) for name in
              (*(doc.get("author_name") or ()), *(doc.get("author_alternative_name") or ()))]
    if not holdings.author_agrees(holdings.surnames(b["author"]), {"authors": {"primary": people}}):
        return None
    editions = (doc.get("editions") or {}).get("docs") or []
    series = holdings.norm(same_form(b["series"]))
    ranks = []
    for by_edition, record in [(0, e) for e in editions] + [(1, doc)]:
        for theirs in full_titles(record):
            for n, ours in enumerate(map(same_form, b["titles"])):
                exact = holdings.norm(ours) == holdings.norm(theirs) != ""
                # What follows the name of a series is the title of any of its volumes.
                if exact or (holdings.norm(ours) != series and holdings.title_agrees(ours, theirs) == "sure"):
                    ranks.append((not exact, n, by_edition))
    return min(ranks, default=None)


def pictures(b, docs):
    """The covers of the results that fit, best first, as (cover id, ISBN)."""
    found = []
    for doc in docs:
        rank = fit(b, doc)
        if rank is None:
            continue
        editions = (doc.get("editions") or {}).get("docs") or []
        records = [*editions, doc] if rank[2] == 0 else [doc, *editions]
        found += [(rank, n, r["cover_i"], (r.get("isbn") or [None])[0])
                  for n, r in enumerate(records) if (r.get("cover_i") or 0) > 0]
    return [(cover, isbn) for _, _, cover, isbn in sorted(found, key=lambda f: f[:2])]


def results(wanted, get, editions=False):
    """The covers for each of the books, {key: covers}; without the books whose search failed.

    Asks for fewer at a time when one search is too much for Open Library.
    """
    if not wanted:
        return {}
    try:
        answer = get(query(wanted.values()), editions, several=len(wanted) > 1)
        if len(wanted) == 1 or answer.get("numFound", 0) <= len(answer["docs"]):
            return {key: pictures(b, answer["docs"]) for key, b in wanted.items()}
    except SearchFailed:
        if len(wanted) == 1:
            return {}
    pairs = list(wanted.items())
    half = len(pairs) // 2
    return {**results(dict(pairs[:half]), get, editions), **results(dict(pairs[half:]), get, editions)}


def look_up(wanted, get):
    """The covers that fit each of the books, {key: [(cover id, ISBN)]}; without those whose search failed."""
    known = {key: b for key, b in wanted.items() if holdings.surnames(b["author"])}
    found = results(known, get)
    left = [key for key, covers in found.items() if not covers]
    for key in left:
        del found[key]
    for i in range(0, len(left), EDITION_BATCH):
        found.update(results({key: known[key] for key in left[i:i + EDITION_BATCH]}, get, editions=True))
    return {**found, **{key: [] for key in wanted if key not in known}}


def belongs(cover_i, b, get):
    """Whether the edition or work Open Library keeps the picture for is the book.

    A search shows only one picture of a work, so a right one may be missing there.
    """
    olid = picture(cover_i).get("olid") or ""
    if not re.fullmatch(r"OL\d+[MW]", olid):
        return False
    field = "edition_key:%s" if olid.endswith("M") else 'key:"/works/%s"'
    return any(fit(b, doc) is not None for doc in get(field % olid, True)["docs"])


def by_author(author, get):
    """The covers of any books of the author, for a row that names no single book."""
    names = holdings.surnames(author)
    if not names:
        return []
    return [(d["cover_i"], (d.get("isbn") or [None])[0]) for d in get(author_clause(author))["docs"]
            if (d.get("cover_i") or 0) > 0
            and holdings.author_agrees(
                names, {"authors": {"primary": [plain_letters(a) for a in d.get("author_name") or ()]}})]


def ask(todo, settle, save, get=None):
    """Look the books up, settle and save each batch. Returns the keys whose search failed.

    todo: {key: book}; a book without titles stands for its author.
    """
    get = giving_up(get or fetch)
    titled = [(k, b) for k, b in todo.items() if b["titles"]]
    unanswered = []
    for i in range(0, len(titled), BATCH):
        batch = dict(titled[i:i + BATCH])
        found = look_up(batch, get)
        unanswered += batch.keys() - found.keys()
        for key, covers in found.items():
            try:
                settle(key, covers)
            except SearchFailed:
                unanswered.append(key)
        save()
        print("  %d of %d books" % (i + len(batch), len(titled)), flush=True)
    for key, b in todo.items():
        if not b["titles"]:
            try:
                settle(key, by_author(b["author"], get))
            except SearchFailed:
                unanswered.append(key)
    save()
    return unanswered


def wants_ol_copy(rec, retry):
    if "obalkyknih.cz" not in (rec.get("cover") or ""):
        return False
    return "coverOL" not in rec or (retry and rec["coverOL"] is None)


def no_cover_note(today):
    return "no cover on Open Library that fits title and author (%s)" % today


def drop_gone(bucket, wanted, label):
    """Removes the entries whose source row is gone."""
    gone = bucket.keys() - {k for k, _ in wanted}
    for k in gone:
        del bucket[k]
    if gone:
        print("%-12s dropped %d" % (label, len(gone)))


def fill(bucket, wanted, today, label, retry, save, get=None):
    """wanted: list of (key, book), the book None for a row that names a group."""
    todo, settled = {}, 0
    for key, b in wanted:
        rec = bucket.setdefault(key, {})
        if rec.get("cover"):
            if b and wants_ol_copy(rec, retry):
                todo[key] = b
        elif rec.get("coverNote") and not retry:
            settled += 1
        elif b:
            todo[key] = b
        else:
            rec["cover"] = None
            rec["coverNote"] = "names a group, not a book — no cover to fetch"
    counts = dict.fromkeys(("fetched", "missing", "copies", "no copy"), 0)

    def settle(key, covers):
        rec = bucket[key]
        cover_i, isbn = first_cover(covers)
        if rec.get("cover"):
            rec["coverOL"] = OL_COVER % cover_i if cover_i else None
            counts["copies" if cover_i else "no copy"] += 1
        elif cover_i:
            rec["cover"] = OL_COVER % cover_i
            rec.pop("coverNote", None)
            if isbn and not rec.get("isbn"):
                rec["isbn"] = isbn
            counts["fetched"] += 1
        else:
            rec["cover"] = None
            rec["coverNote"] = no_cover_note(today)
            counts["missing"] += 1

    try:
        unanswered = ask(todo, settle, save, get)
    finally:
        print("%-12s %d rows | fetched %d | no cover %d | settled %d"
              " | Open Library copy of a Czech cover: %d found, %d none"
              % (label, len(wanted), counts["fetched"], counts["missing"], settled,
                 counts["copies"], counts["no copy"]), flush=True)
    if unanswered:
        print("  not answered, asked again by the next run: %d" % len(unanswered))


def shown_field(rec):
    """The field with the Open Library picture that the published page shows."""
    return next((f for f in ("cover", "coverOL") if "covers.openlibrary.org" in (rec.get(f) or "")), None)


def recheck(bucket, wanted, today, save, get=None):
    """Search the books of the Open Library pictures again; replace or remove a picture of another book."""
    todo = {key: b for key, b in wanted if shown_field(bucket.get(key, {}))}
    kept, replaced, removed = [], [], []

    def settle(key, covers):
        rec = bucket[key]
        field = shown_field(rec)
        shown = int(re.search(r"/id/(\d+)-", rec[field])[1])
        if is_cover(shown) and (shown in dict(covers) or belongs(shown, todo[key], get or fetch)):
            kept.append(key)
            return
        cover_i, _ = first_cover(covers)
        if cover_i:
            rec[field] = OL_COVER % cover_i
            replaced.append(key)
        else:
            rec[field] = None
            if field == "cover":
                rec["coverNote"] = no_cover_note(today)
            removed.append(key)

    try:
        unanswered = ask(todo, settle, save, get)
    finally:
        print("recheck: %d kept | %d replaced | %d removed" % (len(kept), len(replaced), len(removed)), flush=True)
    if unanswered:
        print("  not answered, left as they were: %d" % len(unanswered))


def spread(rows, limit):
    """At most `limit` of the rows, evenly over the list."""
    if not limit or limit >= len(rows):
        return rows
    return [rows[i * len(rows) // limit] for i in range(limit)]


def write(data):
    part = MEDIA + ".part"
    with io.open(part, "w", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    for wait in (1, 5, None):
        try:
            return os.replace(part, MEDIA)
        except OSError:
            # Windows refuses while another program, such as the virus scanner, reads the file.
            if wait is None:
                raise
            time.sleep(wait)


def read_rows():
    return [(r["key"], r["title"], r["author"]) for r in readlog.rows(REVIEWS, kind="r")]


def main():
    parser = argparse.ArgumentParser(description="Refill book-media.json with covers.")
    parser.add_argument("today", help="today's date as YYYY-MM-DD; this script must not guess it")
    parser.add_argument("--retry-missing", action="store_true")
    parser.add_argument("--copies-only", action="store_true")
    parser.add_argument("--recheck", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    today, retry = args.today, args.retry_missing
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", today):
        parser.error("pass today's date as YYYY-MM-DD — this script must not guess it")
    if args.limit and not (args.copies_only or args.recheck):
        parser.error("--limit goes with --copies-only or --recheck")

    cache = json.load(io.open(CACHE, encoding="utf-8"))
    try:
        data = json.load(io.open(MEDIA, encoding="utf-8"))
    except FileNotFoundError:
        data = {"schema": 1}
    media = data.setdefault("media", {})
    read_media = data.setdefault("readMedia", {})
    reject_media = data.setdefault("rejectMedia", {})

    candidates = [(b["key"], book([b.get("czTitle"), *b.get("czTitleAliases", []), b.get("title")],
                                  b.get("author"), b.get("series"))) for b in cache["books"]]

    def save():
        write(data)

    if args.copies_only or args.recheck:
        if args.recheck:
            rows = [(k, b) for k, b in candidates if shown_field(media.get(k, {}))]
            recheck(media, spread(rows, args.limit), today, save)
        if args.copies_only:
            rows = [(k, b) for k, b in candidates if wants_ol_copy(media.get(k, {}), retry)]
            fill(media, spread(rows, args.limit), today, "candidates", retry, save)
        return

    reads = [(key, book([clean_title(title)], author)) for key, title, author in read_rows()]

    rejects = []
    skipped_bulk = 0
    for line in io.open(REJECTS, encoding="utf-8").readlines()[1:]:
        r = json.loads(line)
        # A heading veto is a bulk mechanical exclusion written by
        # tools/screen-headings.py, not a book anybody looked at, and there are ~1,200
        # of them against ~160 rows a model or the reader actually decided. Fetching
        # covers for them would ask Open Library about the population it is worst at
        # (Czech-language titles), to illustrate rows nobody needs to recognise by
        # their cover.
        if (r.get("source") or "").startswith("catalogue-heading"):
            skipped_bulk += 1
            continue
        author = r.get("author") or ""
        key = slug(r["entity"] + "-" + author)
        ent, level = r["entity"], r["level"]
        vague = (ent.startswith("(") or ent[:1].isdigit()
                 or any(v in ent.lower() for v in VAGUE))
        if level == "category" or not author or author.startswith("("):
            rejects.append((key, None))
        elif vague or level == "author":
            rejects.append((key, book([], author)))
        else:
            rejects.append((key, book([clean_title(ent)], author)))

    for bucket, wanted, label in ((media, candidates, "candidates"), (read_media, reads, "read"),
                                  (reject_media, rejects, "rejected")):
        drop_gone(bucket, wanted, label)
        fill(bucket, wanted, today, label, retry, save)
    if skipped_bulk:
        print("%-12s %d rows | heading vetoes, no cover fetched by design"
              % ("bulk", skipped_bulk))

    data["fetched"] = today
    data["schema"] = 2
    data["_readme"] = (
        "Cover URLs and neutral blurbs for everything the viewer app renders. Three "
        "namespaces because the tabs are keyed differently: `media` by book-cache.json key, "
        "`readMedia` by the r: id in book-reviews.json, `rejectMedia` by a slug of "
        "entity+author in book-rejects.jsonl. Fully regenerable: run tools/fetch-media.py. "
        "Kept out of book-cache.json so a cover refresh never has to reserialise that "
        "hand-formatted file. Blurbs say what the book IS; whether the reader would like it "
        "is book-estimates.jsonl's `why` and must not be duplicated here. `coverOL` is an Open Library cover for a row whose `cover` is "
        "on obalkyknih.cz, which serves only registered library catalogues; the GitHub "
        "Pages copy of the viewer shows it instead, and null means Open Library had none.")
    data["_null_cover"] = (
        "null with a coverNote is a SETTLED row, not a gap: the search already ran on "
        "the date in the note and Open Library had nothing, so the app draws a "
        "typographic placeholder and its Gaps panel does not count it - re-running this "
        "script cannot clear it, and reporting it would name a shortfall the reader can "
        "do nothing about. Later runs skip it too; --retry-missing searches again. "
        "'names a group, not a book' means the row covers an author or a category, so "
        "there is no single cover that would be honest. null with NO coverNote is the "
        "real gap: a row nothing has looked up yet.")
    save()

    noblurb = [k for k, _ in candidates if not media[k].get("blurb")]
    if noblurb:
        print("NO BLURB (write one in /book-screen Phase 6):", ", ".join(noblurb))


if __name__ == "__main__":
    try:
        main()
    except Stopped as stop:
        sys.exit("STOPPED: %s. The finished batches are saved; the next run goes on from there." % stop)
