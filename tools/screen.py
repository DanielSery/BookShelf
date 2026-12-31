"""New books, from the library's own summaries to the shelf.

One agent pass over the summaries says what each book is and has (tools/screen-prompt.md). The score is
arithmetic from that, so nothing is researched and no estimate is written. Every title an agent
has seen keeps its line in book-screened.jsonl, so it is never sent again, and when the reader's
reviews move the scores `add` can pick up a book that fell short before.

    python tools/screen.py batches <outdir> [--genre sf,fantasy] [--cls ideas,litfic] [--not-cls childrens]
                                            [--match REGEX] [--ranked 4 | 3-3] [--random] [--size 60] [--limit 600]
        -> one agent per batch file, each following tools/screen-prompt.md
    python tools/screen.py merge <files...>          # into book-screened.jsonl
    python tools/screen.py list [--min 65]           # screened books by score, not on the shelf
    python tools/screen.py add [<id> ...] [--min 65] [--dry]
        -> puts the books at --min or more on the shelf, and the blocked ones into book-rejects.jsonl

For any reader, without the owner's taste (no blocks, no floor, the most widely held first):

    python tools/screen.py editions <file>             # candidates without a row in book-editions.jsonl, to be found
                                                       # by `python tools/fetch-editions.py works <file>`
    python tools/screen.py popularity [--minutes 600]  # libraries per title, into book-popularity.jsonl; resumable
    python tools/screen.py batches <outdir> --popular 4000 [--unmatched] [--dry]
        -> <outdir>/popular.tsv with every pick, and <outdir>/wider_NNN.txt for those not marked yet: the instructions
           of tools/wider-prompt.md and the books, one file for one agent, which writes wider_NNN.out beside it;
           --unmatched fills up with titles that no library was found for, after all others
    python tools/screen.py merge <outdir>/wider_*.out  # refused lines go to <outdir>/again.txt, to be sent once more
    python tools/screen.py spent [--step marking --books 120 --tokens 60000]
        -> notes what a batch cost in book-runs.jsonl, and shows what all of them cost
    python tools/screen.py add --all [--picked <outdir>/popular.tsv] [--dry]
        -> every marked title without a `drop` reason, or only the picked ones that have the newer tags
"""
import argparse
import datetime
import importlib
import io
import json
import os
import random
import re
import sys
import time

import ai_rank
import holdings
import readlog
import similarity
import taste
import texts

fold = importlib.import_module("fetch-editions").fold

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

SCREENED, REJECTS, EDITIONS, ORIGIN, SERIES = ("book-screened.jsonl", "book-rejects.jsonl", "book-editions.jsonl",
                                               "book-origin.json", "book-series.json")
POPULARITY = "book-popularity.jsonl"
NO_ORIGINAL = "no original title"
WIDER_SIZE = 120
RECORD_URL = {None: "https://katalog.mekvalmez.cz/records/", "roznov": "https://katalog.knir.cz/records/"}
GENRE = {"sf", "fantasy", "litfic", "historical", "testimony", "allegory", "thriller", "ideas",
         "detective", "romance", "humor", "horror", "family"}
FORM = {"novel", "novella", "stories", "nonfiction", "verse"}
AUDIENCE = {"adult", "ya", "childrens"}
FACTS = ("en", "series", "n", "volumes", "manyAuthors", "genre", "form", "audience", "blurb", "blurbCs", "pitch", "drop")
README = {"_readme": "Every library title an agent has screened, by work key: taste markers `m`, profile `tags` and "
                     "the facts a shelf entry needs. `drop` says why a title is no candidate. `blurbCs` is a Czech blurb, "
                     "`tagsVd` the digest of the tag vocabulary; a row without one was marked before the tags of "
                     "2026-12-29. Written by tools/screen.py merge; its `add` puts the good ones on the shelf.", "schema": 1}
RUNS, TOKEN_LIMIT = "book-runs.jsonl", 8_000_000
MARKING_STEPS = {"marking", "trial, 120 a batch", "trial, 60 a batch", "trial, today's way", "trial, 120 corrected once",
                 "trial, second agent", "trial, 120 final"}
RUNS_README = {"_readme": "What the agents' runs for the new books cost, one line a batch: date, step, books, tokens as the run "
                          "reports them. Written by tools/screen.py spent. The marking "
                          "and its trial stop at 8 million together and ask; any other step has a `limit` of its own.",
               "schema": 1}
WIDER_PROMPT, WIDER_KEYS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wider-prompt.md"), "wider_keys.json"
WIDER_FIELDS = {"g": "genre", "f": "form", "e": "en", "s": "series", "n": "n", "v": "volumes", "m": "manyAuthors"}
POPULARITY_README = {
    "_readme": "How many libraries hold a title that is not on the shelf, by work key: `n`, beside the whole entry of "
               "the lookup in the shape of book-holdings.json (`r`, `h`, `e`, `q`, `at`, or `miss`). `tries`: how often "
               "the portal did not give all records, so the entry may be wrong. Written by tools/screen.py "
               "popularity, which asks for each title once, and again only for those.", "schema": 1}
# By the librarian's genre heading, or the keywords of a title without one; the first that fits counts, so a detective
# story for children is a children's book.
POPULAR = {g: re.compile(rx, re.I) for g, rx in (
    ("childrens", r"pro děti"), ("ya", r"pro mládež|young adult|dívčí"), ("detective", r"detektiv|krimin"),
    ("horror", r"horor"), ("thriller", r"thriller|špion"), ("humor", r"humoris|satiric"),
    ("romance", r"milostn|erotick"), ("family", r"pro ženy|rodinn"))}
_NOT_PROSE = re.compile(r"komiks|manga|leporel|říkad|čtenářské hry|pracovní|obráz|obrazov|omalov|hádank|poezie|první čtení"
                        r"|příručk|kuchař|učebnic", re.I)
_PROSE = re.compile(r"příběh|román|próz|novel", re.I)
_SOUND = re.compile(r"audiokni|kompaktní d|mluvené slovo|zvukov", re.I)
CHILDRENS_NOVEL_PAGES = 150  # shorter ones are mostly picture books and first readers
RETRY_PAUSE = 600
SHELF_STALE = 365  # days; entries that merely got old do not hold `popularity` up
MAX_TRIES = 3  # the portal never gives all records of some titles
_SF = re.compile(r"sci|v[ěe]deckofant|fantastick|robot|kosmick|utopi|dystop", re.I)
_FANTASY = re.compile(r"fantasy|poh[áa]dk|magi|[čc]arod[ěe]j|draci|dr[áa][čc]|mytolog", re.I)


# What a heading says of a book nearly always: at least 95 % of the 3,400 titles marked by 2026-12-30 that carry it.
# Thriller (92 %), detective (none on the shelf then), short stories and novellas were not clear enough.
_NOVEL, _NO_NOVEL = re.compile(r"román", re.I), re.compile(r"povídk|novel[yi]|biograf|antolog|mluven|próz|příběh", re.I)
_YOUNG = re.compile(r"dět|mládež|young|dívčí|pohádk|příběhy|fantasy|škol", re.I)
_CRIME_OR_LOVE = re.compile(r"detektiv|thriller|milostn", re.I)
_CLEAR_AUDIENCE = (("ya", re.compile(r"young adult|dívčí", re.I), re.compile(r"děti", re.I)),
                   ("childrens", re.compile(r"pro děti", re.I), re.compile(r"mládež|young", re.I)))
_MIXED = r"histor|thriller|detektiv|horor|humor|milostn|pro ženy|psycholog|satir"
_CLEAR_GENRE = (("fantasy", re.compile(r"fantasy", re.I), re.compile(_MIXED + r"|vědecko|sci", re.I)),
                ("sf", re.compile(r"vědecko-fantast|sci-fi", re.I), re.compile(_MIXED + r"|fantasy", re.I)),
                ("historical", re.compile(r"historické romány", re.I),
                 re.compile(_MIXED.replace("histor|", "") + r"|fantasy|vědecko|děti|mládež", re.I)))
_CZECH = re.compile(r"\bčesk[éý]\b", re.I)
# "Nad priepasťou přoložil Lukáš Doležal": the original title ends where the credit starts.
_CREDIT = re.compile(r"(?:\ba\s+)?\b(?:překl|přel|přol|převe?d|převy|vybral|volně\b|adaptovan|doslov|s přihl|ze?\s+\w+[čš]t?iny\b"
                     r"|do\s+(?:\w+[čš]tiny|\w+ého jazyka)\b)", re.I)
_NO_ORIGINAL = re.compile(r"^\W*sic\W*$|\w\?\w", re.I)


def jsonl(path):
    if not os.path.exists(path):
        return []
    return [r for r in (json.loads(l) for l in io.open(path, encoding="utf-8") if l.strip()) if "_readme" not in r]


def flat(s):
    return similarity.norm((s or "").replace("ß", "ss"))


def surnames(author):
    """The last name of every author, de-feminised: the catalogue writes Le Guinová, the shelf Le Guin.
    "Black, Holly" is one person written surname first; "Amie Kaufmanová, Jay Kristoff" is two."""
    out = []
    for part in re.split(r"\s+(?:a|and|s|&)\s+|[&;]", author or ""):
        names = [x for x in part.split(",") if flat(x)]
        if len(names) == 2 and "-" not in flat(names[0]):
            names = names[:1]
        for x in names:
            n = flat(x).split("-")[-1]
            out.append(next((n[:-len(e)] for e in ("ova", "ove", "ovi") if n.endswith(e) and len(n) > len(e) + 2), n))
    return out


class Decided:
    """What is on the shelf, read or rejected, matched on title and author; `Czech (Original)` counts as both.
    With `any_reader`, a reject by the owner's taste does not count, nor a volume of a series that the owner rated
    while it was not on the shelf."""

    def __init__(self, any_reader=False):
        self.keys, self.pairs, self.titles, self.authors, self.series = set(), set(), set(), set(), set()
        for b in similarity.cache_books():
            self.keys.add(b["key"])
            for t in (b.get("czTitle"), b.get("title")):
                self.note(t, b.get("author"))
        volumes, self.rated = off_shelf_volumes() if any_reader else {}, {}
        for r in readlog.rows(withdrawn=True):
            if r["id"] not in volumes or r["title"] in volumes[r["id"]]:
                self.note(r["title"], r["author"])
            else:
                self.rated[r["id"]] = r["title"]
        for r in jsonl(REJECTS):
            if any_reader and (r.get("filter") or "").startswith("axis:"):
                continue
            if r.get("level") == "author" and r.get("author"):
                self.authors.update(surnames(fold(r["author"])))
            elif r.get("level") == "series" and r.get("author"):
                self.series.update((flat(fold(r["entity"])), a) for a in surnames(fold(r["author"])))
            elif r.get("level") == "title":
                self.note(r["entity"], r.get("author"))
                if r.get("key"):
                    self.keys.add(r["key"])

    def note(self, title, author):
        for x in title_names(title):
            self.titles.add(x)
            self.pairs.update((x, a) for a in surnames(fold(author)))

    def has(self, title, author):
        t, names = flat(fold(title)), surnames(fold(author))
        if not names:
            return t in self.titles
        return any(a in self.authors or (t, a) in self.pairs
                   or any(a == sa and len(sn) > 4 and t.startswith(sn) for sn, sa in self.series) for a in names)


def title_names(title):
    """`Czech (Original)` as a whole and both its parts."""
    title = fold(title)
    return {flat(x) for x in [title, *re.split(r"[()]", title)]} - {""}


def rated_volumes(doc, rated, r):
    """[(series, entry)] of the volumes in `others` that the owner rated, `rated` {r: id: title}, and that this book can be."""
    names, by = title_names(r["title"]) | title_names(r.get("en")), set(surnames(fold(r["author"])))
    return [(s, e) for s in doc["series"].values() for e in s.get("others", ())
            if "r:" + e["id"] in rated and by & set(surnames(fold(e["author"])))
            and any(names & title_names(t) for t in (rated["r:" + e["id"]], e["title"], e.get("orig")))]


def may_be(r, e):
    """By the number, else by the original titles: the Czech title can be only the name of the series."""
    if r.get("n") is not None:
        return r["n"] == e["n"]
    return not (r.get("en") and e.get("orig")) or bool(title_names(r["en"]) & title_names(e["orig"]))


def off_shelf_volumes():
    """{r: id of a volume that is not on the shelf: the titles the owner had read of its series before}"""
    doc = json.load(io.open(SERIES, encoding="utf-8"))
    return {"r:" + e["id"]: s.get("read", ()) for s in doc["series"].values() for e in s.get("others", ())}


def print_here(cz):
    """A print copy of the book itself in Valašské Meziříčí or Rožnov: a retelling or a comic is `edition: adapt`."""
    return cz.get("state") == "verified" and cz.get("edition") == "print" and cz.get("library") in RECORD_URL


def genres_of(facts, cls):
    words = " ".join([str(x) for x in (facts.get("gf") or []) + (facts.get("kw") or [])])
    out = {g for g, rx in (("sf", _SF), ("fantasy", _FANTASY)) if rx.search(words)}
    return out or ({"sf", "fantasy"} if cls == "sf-fantasy" else set())


def popular_genre(facts):
    """The genre a widely read title counts to, or None when its heading fits none of them.
    Without a heading its keywords count."""
    headings = " ".join(map(str, facts.get("gf") or facts.get("kw") or []))
    if _NOT_PROSE.search(" ".join([headings, *map(str, facts.get("kw") or [])])):
        return None
    genre = next((g for g, rx in POPULAR.items() if rx.search(headings)), None)
    if genre == "childrens" and not (_PROSE.search(headings) and (facts.get("pages") or 0) >= CHILDRENS_NOVEL_PAGES):
        return None
    return genre


def candidates():
    """Titles in the popular genres that are not on the shelf, read or dropped, whatever the owner's taste says of them.
    A row from before the newer tags (no `tagsVd`) counts as not marked.
    Of a title under two keys the marked one stays, else the one with a print copy on record."""
    markers, _ = taste.vocabulary()
    decided, works = Decided(any_reader=True), ai_rank.load_works()
    facts = {r["k"]: r for r in jsonl(ai_rank.CATALOG)}
    editions = {r["k"]: r["cz"] for r in jsonl(EDITIONS)}
    summaries = {r["k"]: r["a"] for r in jsonl(similarity.SUMMARIES)}
    screened = {r["id"]: r for r in jsonl(SCREENED)}
    out = []
    for k, w in works.items():
        f, r, cz = facts.get(k, {}), screened.get(k), editions.get(k)
        genre, marked = popular_genre(f), bool(r and r.get("tagsVd") and not missing(r, markers))
        if (not genre or (r or {}).get("drop") or not (marked or summaries.get(k)) or (cz and not print_here(cz))
                or (not cz and (w["cls"].startswith("edition-") or _SOUND.search(" ".join(f.get("gf") or f["kw"]))))):
            continue
        out.append({"id": k, "genre": genre, "title": w["t"], "author": w["a"], "cz": cz, "facts": f,
                    "summary": summaries.get(k), "marked": marked})
    out.sort(key=lambda c: (not c["marked"], not c["cz"], c["id"]))
    kept = []
    for c in out:
        if not decided.has(c["title"], c["author"]):
            decided.note(c["title"], c["author"])
            kept.append(c)
    return kept


def save_popularity(rows):
    with io.open(POPULARITY + ".part", "w", encoding="utf-8", newline="\n") as f:
        for r in [POPULARITY_README, *(rows[k] for k in sorted(rows))]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(POPULARITY + ".part", POPULARITY)


def in_print():
    """The candidates with a print copy on record; `add` can put no others on the shelf."""
    found = candidates()
    unknown = sum(not c["cz"] for c in found)
    if unknown:
        print(f"{unknown} candidates left out that have no row in {EDITIONS}; `editions` lists them")
    return [c for c in found if c["cz"]]


def editions_to_find(a):
    keys = [c["id"] for c in candidates() if not c["cz"]]
    with io.open(a.file, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(k + "\n" for k in keys)
    print(f"{a.file}: {len(keys)} candidates without a row in {EDITIONS}")


def popularity(a):
    try:
        with holdings.only_lookup():
            count_libraries(a)
    except holdings.LookupRunning as err:
        sys.exit(f"popularity: {err}")


def count_libraries(a):
    # The years of the shelf's editions are filled in last, and only due() tells that some are missing.
    if holdings.status() or any(holdings.due(holdings.load(), {b["key"]: b for b in holdings.shelf()}, SHELF_STALE)):
        sys.exit("The lookup of the shelf is not finished; pull main when it is, then start this again.")
    rows, codes = {r["k"]: r for r in jsonl(POPULARITY)}, holdings.library_codes()
    pool = in_print()
    again = [c for c in pool if 0 < rows.get(c["id"], {}).get("tries", 0) < MAX_TRIES]
    todo = [c for c in pool if c["id"] not in rows] + again
    print(f"{len(todo)} titles to look up, {len(again)} of them again; {len(rows)} known", flush=True)
    deadline, failed, at = time.monotonic() + a.minutes * 60, 0, 0
    while at < len(todo) and time.monotonic() < deadline:
        group = todo[at:at + holdings.BATCH]
        try:
            found, unfinished = holdings.look_up([{"key": c["id"], "titles": [c["title"]], "author": c["author"]} for c in group],
                                                 codes)
        except holdings.LookupFailed as err:
            failed += 1
            if failed == 5:
                raise
            print(f"{err}; trying again later", flush=True)
            time.sleep(RETRY_PAUSE)
            continue
        failed, at = 0, at + len(group)
        entries = {k: {f: v for f, v in rows[k].items() if f not in ("k", "n", "tries")} for k in found if k in rows}
        holdings.take(entries, found, unfinished)
        for k, entry in entries.items():
            tries = {"tries": rows.get(k, {}).get("tries", 0) + 1} if k in unfinished else {}
            rows[k] = {"k": k, **({"n": len(holdings.held_by(entry, codes))} if "h" in entry else {}), **entry, **tries}
        save_popularity(rows)
        print(f"{at}/{len(todo)} looked up", flush=True)


def shares(n, have):
    """n places split evenly between the genres; what a small genre cannot fill goes to the others."""
    out = dict.fromkeys(have, 0)
    while n > 0 and (free := [g for g in have if out[g] < have[g]]):
        each = max(1, n // len(free))
        for g in free:
            more = min(each, have[g] - out[g], n)
            out[g] += more
            n -= more
    return out


def batch_line(k, title, author, facts, cz, summary):
    return {"id": k, "title": title, "author": author, "orig": facts.get("orig"), "series": facts.get("series"),
            "heading": facts.get("gf"), "keywords": facts.get("kw"), "year": cz.get("year"),
            "publisher": cz.get("publisher"), "summary": summary}


def clear_fields(c, doc, authors):
    """What the catalogue says of a candidate, without the fields it leaves open: `en` is None for a book written in Czech."""
    f, out = c["facts"], {}
    headings = " ; ".join(map(str, f.get("gf") or []))
    words = " ; ".join([headings, *map(str, f.get("kw") or [])])
    novel = _NOVEL.search(headings) or not headings and _CRIME_OR_LOVE.search(words)
    if novel and not _NO_NOVEL.search(words):
        out["form"] = "novel"
    if novel and not _YOUNG.search(words):
        out["audience"] = "adult"
    out.update({"audience": a for a, rx, no in _CLEAR_AUDIENCE if rx.search(headings) and not no.search(headings)})
    out.update({"genre": g for g, rx, no in _CLEAR_GENRE if rx.search(headings) and not no.search(headings)})
    orig = re.sub(r"^[\s.…\"]+|[\s/:;,\"\]]+$", "", _CREDIT.split(f.get("orig") or "", maxsplit=1)[0])
    if any(x.isalpha() for x in orig) and not _NO_ORIGINAL.search(orig):
        out["en"] = orig
    elif _CZECH.search(headings) and not (c["cz"] or {}).get("translator"):
        out["en"] = None
    name = series_name(f.get("series"))
    if name and (s := series_of(doc, {"series": name, "author": c["author"]}, authors, strict=True)):
        out["series"] = s.get("nameEn") or s["name"]
    return out


def series_name(value):
    """The name in a catalogue's series field: "Z cyklu: Jack Reacher (BB/art)" and "Jack Reacher 24" are Jack Reacher."""
    name = re.sub(r"\s*\([^)]*\)\s*$", "", re.sub(r"^\s*Z cyklu:\s*", "", value or "")).strip(" ;,")
    return re.sub(r"[\s,;:]+(?:sv\.?|svazek|díl)?\s*\d{1,3}\.?(?:\s*svazek)?$", "", name)


def codes():
    """{code: tag or marker} of tools/wider-prompt.md."""
    text = io.open(WIDER_PROMPT, encoding="utf-8").read().split("## Hidden topics", 1)[1]
    return dict(re.findall(r"\b([a-z]{3,4})=([a-z][a-z0-9-]+)", text))


def wider_text(n, c, clear):
    """The two lines an agent sees of a book."""
    f = c["facts"]
    headings = "; ".join(map(str, f.get("gf") or []))
    headings = "; ".join(filter(None, [headings, *(str(k) for k in f.get("kw") or [] if str(k) not in headings)]))
    title = c["title"] + (f" (= {clear['en']})" if clear.get("en") else "")
    series = f"series: {clear['series']}" if clear.get("series") else f"series? {f['series'].strip(' ;')}" if f.get("series") else ""
    if clear.get("series") and re.search(r"\d", f["series"]):
        series += f" ({f['series'].strip(' ;')})"
    left = " ".join(x for x in "gfe" if WIDER_FIELDS[x] not in clear)
    return (" | ".join(filter(None, [f"{n}. {title}", c["author"], headings, series, left and f"open: {left}"]))
            + "\n" + re.sub(r"\s+", " ", c["summary"] or ""))


def write_wider(rows, outdir, size):
    """One text file a batch with all an agent needs, and beside them what the numbers stand for."""
    path = f"{outdir}/{WIDER_KEYS}"
    if os.path.exists(path):
        sys.exit(f"{path} is there already, and answers to it may still come; take a new folder")
    doc = json.load(io.open(SERIES, encoding="utf-8"))
    authors = {b["key"]: b["author"] for b in similarity.cache_books()}
    rows, keys = sorted(rows, key=lambda c: flat(c["author"])), {}
    for at in range(0, len(rows), size):
        batch = f"wider_{at // size:03d}"
        for n, c in enumerate(rows[at:at + size], at + 1):
            clear = clear_fields(c, doc, authors)
            keys[str(n)] = {"id": c["id"], "batch": batch, "clear": clear, "text": wider_text(n, c, clear)}
        write_wider_file(f"{outdir}/{batch}.txt", [k["text"] for k in keys.values() if k["batch"] == batch])
        print(f"{outdir}/{batch}.txt", min(size, len(rows) - at))
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(keys, ensure_ascii=False, indent=1) + "\n")


def write_wider_file(path, books):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(io.open(WIDER_PROMPT, encoding="utf-8").read() + "\n# Books\n\n" + "\n".join(books) + "\n")


def asked_for(folder, batch, keys):
    """The numbers of the books in a batch's file."""
    path = f"{folder}/{batch}.txt"
    lines = set(io.open(path, encoding="utf-8").read().split("\n")) if os.path.exists(path) else set()
    return {n for n, k in keys.items() if k["text"].split("\n")[0] in lines}


def decode(line, keys, names, markers):
    """(the marks of one line of a wider batch in the shape of tools/screen-prompt.md, what is wrong with it)"""
    n, *parts = [p.strip() for p in line.strip().split("|", 4)]
    if n not in keys:
        return {}, [f"unknown number {n[:40]!r}"]
    d, bad = {"id": keys[n]["id"], "m": {}, "tags": {}}, []
    if parts[:1] == ["drop"]:
        return {"id": d["id"], "drop": " ".join(parts[1:])}, [] if any(parts[1:]) else ["no reason to drop it"]
    if len(parts) != 4:
        return d, [f"{len(parts) + 1} parts instead of 5"]
    hidden, marks, fields, d["blurbCs"] = parts
    if not hidden:
        bad.append("nothing said of the hidden topics")
    for x in hidden.split() if hidden != "-" else []:
        t = names.get(x.rstrip("123"))
        if markers.get(t, {}).get("kind") == "veto":
            d["m"][t] = 3
        else:
            bad.append(f"unknown hidden topic {x}")
    for x in marks.split() if marks != "-" else []:
        found = re.fullmatch(r"([a-z]+)([0123])", x)
        if found and found[2] == "0":  # how an agent takes back a code it has already written
            continue
        t = names.get(found[1]) if found else None
        if not t or markers.get(t, {}).get("kind") == "veto":
            bad.append(f"unknown code {x}")
        else:
            d["m" if t in markers else "tags"][t] = int(found[2])
    given = {}
    for x in fields.split(";") if fields not in ("-", "") else []:
        f, _, v = (y.strip() for y in x.partition("="))
        if f not in WIDER_FIELDS or not v:
            bad.append(f"unknown field {x.strip()!r}")
        elif f in "nv" and not re.fullmatch(r"\d+(?:\.\d+)?", v):
            bad.append(f"{WIDER_FIELDS[f]} {v!r} is no number")
        else:
            given[WIDER_FIELDS[f]] = (float(v) if "." in v else int(v)) if f in "nv" else v == "1" if f == "m" else v
    if given.get("en") == "cs":
        given["en"] = None
    clear = dict(keys[n]["clear"])
    if clear.get("en") and given.get("en"):  # the agent corrects the catalogue, whose original titles have slips
        del clear["en"]
    d.update({**given, **clear})
    young = next((a for t, a in (("for-children", "childrens"), ("for-teens", "ya")) if t in d["tags"]), None)
    d["audience"] = young or d.get("audience") or "adult"
    if not young and d["audience"] != "adult":
        d["tags"]["for-children" if d["audience"] == "childrens" else "for-teens"] = 3
    return d, bad


def write_batches(rows, outdir, size):
    rows.sort(key=lambda r: flat(r["author"]))
    for n in range(0, len(rows), size):
        path = f"{outdir}/screen_{n // size:03d}.jsonl"
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            for r in rows[n:n + size]:
                f.write(json.dumps({x: v for x, v in r.items() if v}, ensure_ascii=False) + "\n")
        print(path, min(size, len(rows) - n))


def popular_batches(a):
    known = {r["k"]: r for r in jsonl(POPULARITY)}
    held = {k: r.get("n") or 0 for k, r in known.items()}
    by_genre, unmatched = {g: [] for g in POPULAR}, {g: [] for g in POPULAR}
    waiting, unsure = 0, 0
    for c in in_print():
        waiting += c["id"] not in known
        unsure += "tries" in known.get(c["id"], {})
        if c["id"] in held:
            (by_genre if held[c["id"]] else unmatched)[c["genre"]].append(c)
    share = shares(a.popular, {g: len(cs) for g, cs in by_genre.items()})
    os.makedirs(a.outdir, exist_ok=True)
    picks = []
    print(f"{'genre':10} {'held':>6} {'picked':>6}  libraries")
    for g, cs in by_genre.items():
        cs.sort(key=lambda c: (-held[c["id"]], c["id"]))
        got = cs[:share[g]]
        picks += got
        print(f"{g:10} {len(cs):6} {len(got):6}  " + (f"{held[got[0]['id']]} to {held[got[-1]['id']]}" if got else "-"))
    if a.unmatched:
        share = shares(a.popular - len(picks), {g: len(cs) for g, cs in unmatched.items()})
        rest = [c for g, cs in unmatched.items() for c in sorted(cs, key=lambda c: c["id"])[:share[g]]]
        picks += rest
        print(f"{len(rest)} of {sum(map(len, unmatched.values()))} picked that no library was found for")
    path = f"{a.outdir}/popular.tsv"
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("genre\tlibraries\tid\ttitle\tauthor\tstate\n")
        for c in picks:
            f.write("\t".join([c["genre"], str(held[c["id"]]), c["id"], c["title"], c["author"],
                               "marked" if c["marked"] else "to mark"]) + "\n")
    todo = [c for c in picks if not c["marked"]]
    if not a.dry:
        write_wider(todo, a.outdir, a.size or WIDER_SIZE)
    print(f"{path}: {len(picks)} picked, {sum(c['marked'] for c in picks)} of them marked already, {len(todo)} to mark")
    if waiting:
        print(f"{waiting} candidates not looked up yet, so this is not the final pick")
    if unsure:
        print(f"{unsure} candidates whose records the portal did not all give: their count is missing or may be too low")


def batches(a):
    if a.popular:
        return popular_batches(a)
    markers, _ = taste.vocabulary()
    decided, works = Decided(), ai_rank.load_works()
    facts = {r["k"]: r for r in jsonl(ai_rank.CATALOG)}
    editions = {r["k"]: r["cz"] for r in jsonl(EDITIONS)}
    summaries = {r["k"]: r["a"] for r in jsonl(similarity.SUMMARIES)}
    seen, ranks = {r["id"] for r in jsonl(SCREENED) if not missing(r, markers)}, ai_rank.load_store() if a.ranked else {}
    want_genre, want_cls, no_cls = ({x for x in (v or "").split(",") if x} for v in (a.genre, a.cls, a.not_cls))
    low, high = (int(x) for x in (a.ranked.split("-") if "-" in a.ranked else (a.ranked, 5))) if a.ranked else (0, 5)
    rows, left_out = [], {"no Czech print here": 0, "no summary": 0}
    for k, w in works.items():
        f, guess = facts.get(k, {}), ranks.get(k, {}).get("s") or 0
        if (k in seen or w["skip"] or ai_rank.heading_veto(f.get("gf") or []) or decided.has(w["t"], w["a"])
                or (want_genre and not want_genre & genres_of(f, w["cls"])) or (want_cls and w["cls"] not in want_cls)
                or w["cls"] in no_cls or not low <= guess <= high
                or (a.match and not re.search(a.match, " ".join([w["t"], w["a"], summaries.get(k, "")]), re.I))):
            continue
        cz = editions.get(k, {})
        if not print_here(cz):
            left_out["no Czech print here"] += 1
            continue
        if not summaries.get(k) and guess < 4:
            left_out["no summary"] += 1
            continue
        decided.note(w["t"], w["a"])
        rows.append((w["rank"], batch_line(k, w["t"], w["a"], f, cz, summaries.get(k))))
    rows.sort(key=lambda r: -r[0])
    if a.random:
        random.Random(1).shuffle(rows)
    rows = [r for _, r in rows[:a.limit]]
    os.makedirs(a.outdir, exist_ok=True)
    if not a.dry:
        write_batches(rows, a.outdir, a.size or 60)
    print(f"{len(rows)} titles to screen; left out: " + ", ".join(f"{n} with {why}" for why, n in left_out.items()))


def missing(r, markers):
    """What a shelf entry still needs from the agent; nothing for a dropped title."""
    if r.get("drop"):
        return []
    return ((["tags"] if len(r.get("tags") or {}) < similarity.MIN_TAGS else [])
            + ([] if r.get("blurb") or r.get("blurbCs") else ["blurb"]))


def problems(d, markers, tags, works):
    out = []
    if d.get("id") not in works:
        return ["unknown id"]
    if d.get("drop"):
        return out
    out += [f"unknown marker {t}" for t in d.get("m") or {} if t not in markers]
    allowed = similarity.given_by_agents(tags)
    out += [f"tag {t} comes from book-lists.json only" if t in tags else f"unknown tag {t}"
            for t in d.get("tags") or {} if t not in allowed]
    out += [f"strength {v!r} of {t}" for x in ("m", "tags") for t, v in (d.get(x) or {}).items() if v not in (1, 2, 3)]
    out += [f"{f} {d.get(f)!r}" for f, ok in (("genre", GENRE), ("form", FORM), ("audience", AUDIENCE)) if d.get(f) not in ok]
    return out + [f"no {x}" for x in missing(d, markers)]


def save(rows):
    with io.open(SCREENED, "w", encoding="utf-8", newline="\n") as f:
        for r in [README, *(rows[k] for k in sorted(rows))]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_marks(paths):
    """({id: row}, {(file, number, or line of a book not asked for): why refused}, notes) of what agents wrote, in either form."""
    markers, vd = taste.vocabulary()
    tags, tags_vd = similarity.vocabulary()
    works, summaries = ai_rank.load_works(), {r["k"]: r["a"] for r in jsonl(similarity.SUMMARIES)}
    names, rows, refused, notes, today = codes(), {}, {}, [], datetime.date.today().isoformat()
    for path in paths:
        folder, batch = os.path.dirname(path) or ".", os.path.splitext(os.path.basename(path))[0]
        known, seen = f"{folder}/{WIDER_KEYS}", set()
        keys = json.load(io.open(known, encoding="utf-8")) if os.path.exists(known) else {}
        asked = asked_for(folder, batch, keys)
        for at, line in enumerate(io.open(path, encoding="utf-8"), 1):
            if not line.strip():
                continue
            if line.lstrip().startswith("{"):
                d, bad, n = json.loads(line), [], f"line {at}"
            else:
                n = line.split("|")[0].strip()
                if n in keys and n not in asked:
                    refused[path, f"line {at}"] = f"number {n} is not in {batch}.txt"
                    continue
                d, bad = decode(line, keys, names, markers)
                seen.add(n)
            w = works.get(d.get("id"))
            if not bad:
                bad = problems(d, markers, tags, works)
            if w and d.get("blurbCs"):
                d["blurbCs"] = texts.tidy(d["blurbCs"])
                item = {"title": w["t"], "original": d.get("en"), "author": w["a"], "en": {}, "summary": summaries.get(d["id"])}
                found = texts.problems("blurb", d["blurbCs"], item)
                bad += [f"blurb: {p}" for p in found if texts.NAMES_WARNING not in p]
                notes += [f"{w['t']}: {p}" for p in found if texts.NAMES_WARNING in p]
            if bad:
                refused[path, n] = f"{d.get('id')}: {'; '.join(bad)}"
                continue
            if "blurbCs" in d and "en" not in d:
                notes.append(f"{w['t']}: {NO_ORIGINAL}")
            rows[d["id"]] = {"id": d["id"], "title": w["t"], "author": w["a"],
                             **({} if d.get("drop") else {"m": d.get("m") or {}, "tags": d.get("tags") or {}}),
                             **{f: d[f] for f in FACTS if d.get(f)}, "vd": vd, "tagsVd": tags_vd, "at": today}
        refused.update({(path, n): f"{keys[n]['id']}: no line" for n in keys if n in asked - seen})
    return rows, refused, notes


def merge(a):
    new, refused, notes = read_marks(a.files)
    rows = {**{r["id"]: r for r in jsonl(SCREENED)}, **new}
    save(rows)
    print(f"merged {len(new)}, refused {len(refused)}")
    for why in refused.values():
        print("  !", why)
    untitled = [x for x in notes if x.endswith(NO_ORIGINAL)]
    for x in notes:
        if x not in untitled:
            print("  ? merged,", x)
    if untitled:
        print(f"{len(untitled)} without an original title: " + ", ".join(x[:-len(NO_ORIGINAL) - 2] for x in untitled))
    for folder in sorted({os.path.dirname(path) or "." for path in a.files}):
        if not os.path.exists(f"{folder}/{WIDER_KEYS}"):
            continue
        keys = json.load(io.open(f"{folder}/{WIDER_KEYS}", encoding="utf-8"))
        # again.txt holds one list for the whole folder: what an earlier merge put there and is still open stays in it.
        numbers = asked_for(folder, "again", keys) | {n for path, n in refused if (os.path.dirname(path) or ".") == folder}
        books = [k["text"] for n, k in keys.items() if n in numbers and not rows.get(k["id"], {}).get("tagsVd")]
        if books:
            write_wider_file(f"{folder}/again.txt", books)
            print(f"{folder}/again.txt: {len(books)} to send once more; the answer goes to again.out")
        for batch in sorted({k["batch"] for n, k in keys.items() if n not in numbers and not rows.get(k["id"], {}).get("tagsVd")}):
            print(f"{folder}/{batch}.out: not merged yet" if os.path.exists(f"{folder}/{batch}.out") else f"{folder}/{batch}.txt: no answer yet")


def spent(a):
    rows = jsonl(RUNS)
    if a.tokens:
        rows.append({"date": datetime.date.today().isoformat(), "step": a.step, "books": a.books, "tokens": a.tokens,
                     **({"limit": a.limit} if a.limit else {})})
        with io.open(RUNS, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in [RUNS_README, *rows])
    for step in dict.fromkeys(r["step"] for r in rows):
        books, tokens = (sum(r[x] for r in rows if r["step"] == step) for x in ("books", "tokens"))
        print(f"{step:24} {books:6} books {tokens:9,} tokens")
    totals, limits = {"marking": 0}, {"marking": TOKEN_LIMIT}
    for r in rows:
        name = "marking" if r["step"] in MARKING_STEPS else r["step"]
        totals[name] = totals.get(name, 0) + r["tokens"]
        if r.get("limit"):
            limits[name] = r["limit"]
    for name, total in totals.items():
        limit = limits.get(name)
        print(f"{name}: {total:,} of {limit:,} tokens" + ("; stop and ask the user up to what number to go on" if total >= limit else "")
              if limit else f"{name}: {total:,} tokens and no limit yet; ask the user for one and give it with --limit")


def open_rows(decided):
    """Screened titles that are still candidates, best first."""
    predict = taste.predictor()
    rows = [(r, predict(r["m"], r["tags"])) for r in jsonl(SCREENED)
            if not r.get("drop") and not decided.has(r["title"], r["author"]) and not decided.has(r.get("en"), r["author"])]
    return sorted(rows, key=lambda x: -(x[1]["score"] or 0))


def listing(a):
    for r, p in open_rows(Decided()):
        if p["veto"] or (p["score"] or 0) >= a.min:
            print(f"{p['veto'] or p['score']} {r['id']} | {r['title']} | {r.get('en') or ''} | "
                  f"{r.get('series') or ''} {r.get('n') or ''} | {', '.join(f'{t} {x:+.0f}' for t, x in p['parts'][:5])}")


def series_of(doc, r, authors, strict=False):
    """The shelf's record of this book's series: by name and a shared author, else by name alone where the book or
    the record is known to be of a series with several authors. With `strict`, only by a shared author."""
    names, by = {flat(r["series"])} - {""}, set(surnames(r["author"]))
    named = [s for s in doc["series"].values() if names & {flat(s["name"]), flat(s.get("nameEn"))}]
    of = {id(s): [x for x in (set(surnames(authors.get(m["key"]))) for m in s["members"]) if x] for s in named}
    if strict:
        return next((s for s in named if any(by & x for x in of[id(s)])), None)
    shared = [s for s in named if not s["members"] or any(by & x for x in of[id(s)])]
    several = [s for s in named if r.get("manyAuthors") or any(not x & y for x in of[id(s)] for y in of[id(s)])]
    return next(iter(shared + several), None)


def cannot_start(doc, r, authors, adding):
    """Why the reader could not start this book's series, or None."""
    if not r.get("series") or r.get("n") and r["n"] <= 1:
        return None
    s = series_of(doc, r, authors)
    if s and (s.get("read") or any(m.get("n") == 1 for m in s["members"])):
        return None
    if any(x.get("series") == r["series"] and x.get("n") == 1
           and (r.get("manyAuthors") or set(surnames(x["author"])) & set(surnames(r["author"]))) for x in adding):
        return None
    return (f"volume {r['n']}" if r.get("n") else f"in the series {r['series']} without a volume number") + ", and volume 1 is not here"


def add(a):
    decided, today = Decided(any_reader=a.all), datetime.date.today().isoformat()
    editions = {r["k"]: r["cz"] for r in jsonl(EDITIONS)}
    ids = set(a.ids)
    if a.picked:
        ids.update(l.split("\t")[2] for l in io.open(a.picked, encoding="utf-8").read().splitlines()[1:])
    rows = [(r, p) for r, p in open_rows(decided) if not (a.ids or a.picked) or r["id"] in ids]
    good = [r for r, p in rows if a.all or not p["veto"] and p["score"] is not None and p["score"] >= a.min]
    vetoed = [] if a.all else [(r, p) for r, p in rows if p["veto"]]
    score = {r["id"]: p["veto"] or ("-" if p["score"] is None else p["score"]) for r, p in rows}
    markers, vd = taste.vocabulary()
    cache = json.load(io.open(similarity.CACHE, encoding="utf-8"))
    media = json.load(io.open(similarity.MEDIA, encoding="utf-8"))
    origin = json.load(io.open(ORIGIN, encoding="utf-8"))
    doc = json.load(io.open(SERIES, encoding="utf-8"))
    marks, profiles, czech = taste.load_taste(), similarity.load_profiles(), texts.written("shelf")
    veto_of = lambda m: any(markers.get(t, {}).get("kind") == "veto" for t in m)

    authors = {b["key"]: b["author"] for b in cache["books"]}
    open_before, now_blocked = {k for k in authors if not veto_of(marks.get("c:" + k, {}).get("m", {}))}, set()

    def left_out(r):
        if not print_here(editions.get(r["id"], {})):
            return "no Czech print here"
        if missing(r, markers):
            return "no " + " and no ".join(missing(r, markers)) + "; batches sends it again"
        if a.picked and not r.get("tagsVd"):
            return "marked before the newer tags; mark it again first"
        return None

    ready, added, unconfirmed = [r for r in good if not left_out(r)], 0, set()
    for r in good:
        cz = editions.get(r["id"], {})
        why = left_out(r) or (None if a.all else cannot_start(doc, r, authors, ready)) or (
            "already here under another title or spelling"
            if decided.has(r["title"], r["author"]) or decided.has(r.get("en"), r["author"]) else None)
        volume = rated_volumes(doc, decided.rated, r) if decided.rated and not why else []
        if len(volume) > 1 or volume and not may_be(r, volume[0][1]):
            why = "the owner rated " + " or ".join(f"volume {e['n']} of {s['name']}, {e['title']}" for s, e in volume) + "; which one this is needs a look"
        if why:
            print(f"  ~ {score[r['id']]} {r['title']}: {why}")
            continue
        stem = flat(r["title"])[:44].strip("-")
        by = (surnames(r["author"]) or ["2"])[0]
        tries = [stem, f"{stem[:43 - len(by)]}-{by}", *(f"{stem[:41]}-{n}" for n in range(2, 99))]
        key = next(k for k in tries if k not in decided.keys)
        authors[key] = r["author"]
        decided.keys.add(key)
        for t in filter(None, (r["title"], r.get("en"))):
            decided.note(t, r["author"])
        title = r.get("en") or r["title"]
        cache["books"].append({
            "key": key, "title": title, "author": r["author"],
            "cz": {**{f: v for f, v in cz.items() if v not in (None, "")}, "checked": today,
                   "recordUrl": RECORD_URL[cz.get("library")] + cz["recordId"], "recordChecked": today, "publisherSource": "katalog"},
            "enAudio": {"state": "unchecked"},
            "genre": r["genre"], "form": r["form"], "audience": r["audience"], "audienceSource": "hand",
            **({"czTitle": r["title"]} if r["title"] != title else {}), **({"series": r["series"]} if r.get("series") else {})})
        media["media"][key] = {f: r[f] for f in ("blurb", "pitch") if r.get(f)}
        if r.get("blurbCs"):
            czech[key,] = {"key": key, "blurb": r["blurbCs"], "src": "library"}
        if cz.get("translator"):
            origin["books"][key] = {"orig": "foreign", "src": "translator"}
        marks["c:" + key] = {"id": "c:" + key, "m": dict(sorted(r["m"].items())), "vd": vd}
        profiles["c:" + key] = {"id": "c:" + key, "tags": dict(sorted(r["tags"].items(), key=lambda x: (-x[1], x[0]))),
                                **({"vd": r["tagsVd"]} if r.get("tagsVd") else {})}
        if volume:
            # The rating hangs on the id of the volume, so the book takes it over whatever series the marking pass named.
            s, e = volume[0]
            s["others"].remove(e)
            s["members"].append({"key": key, "n": e["n"], "was": e["id"]})
            for x in (x for o in doc["series"].values() for x in o.get("others", ()) if x.get("in") == e["id"]):
                x["in"] = key
        elif r.get("series"):
            s = series_of(doc, r, authors) or doc["series"].setdefault(
                next(i for i in [flat(r["series"]), f"{flat(r['series'])}-{by}"] if i not in doc["series"]), {"name": r["series"], "nameEn": r["series"], "kind": "series", "members": [], "read": [],
                                    "rejected": [], "volumes": None, "note": ""})
            if s.get("kind") != "universe" and (r.get("n") is None or all(e["n"] != r["n"] for e in s.get("others", ()))):
                s["open"] = True
                unconfirmed.add(next(i for i, x in doc["series"].items() if x is s))
        if volume or r.get("series"):
            before = [m["key"] for m in s["members"] if m["key"] in authors and m["key"] != key]
            if veto_of(r["m"]) and any(k in open_before for k in before) and not any(
                    veto_of(marks.get("c:" + k, {}).get("m", {})) for k in before):
                now_blocked.add(s["name"])
            if all(m["key"] != key for m in s["members"]):
                s["members"].append({"key": key, "n": r.get("n")})
            s["members"].sort(key=lambda m: (m["n"] is None, m["n"] or 0))
        added += 1
        print(f"  + {score[r['id']]} {key}")
    for r, p in vetoed:
        print(f"  x {r['title']}: {markers[p['veto']]['label']}")
    print(f"{added} added, {len(vetoed)} rejected, {len(rows) - len(good) - len(vetoed)} below {a.min}")
    if now_blocked:
        print(f"{len(now_blocked)} series on the shelf get a first blocked volume, so the owner no longer sees them: "
              + ", ".join(sorted(now_blocked)))
    if unconfirmed:
        print(f"{len(unconfirmed)} series whose list of volumes is not confirmed, the ids for `series.py volumes --ids`:\n"
              + "\n".join(sorted(unconfirmed)))
    if a.dry:
        return
    doc["series"] = dict(sorted(doc["series"].items()))
    taste.save_taste(marks)
    similarity.save_profiles(profiles)
    texts.save("shelf", czech)
    # Last the series and the cache: a rated volume in `members` and a book in the cache count as here, so a run that
    # failed before these two can simply be repeated.
    for path, d in ((similarity.MEDIA, media), (ORIGIN, origin), (SERIES, doc), (similarity.CACHE, cache)):
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=1) + "\n")
    with io.open(REJECTS, "a", encoding="utf-8", newline="\n") as f:
        for r, p in vetoed:
            f.write(json.dumps({"entity": r["title"], "key": flat(r["title"])[:44].strip("-"), "level": "title",
                                "author": r["author"], "filter": markers[p["veto"]]["axis"],
                                "why": f"Blocked by the marker \"{markers[p['veto']]['label']}\".", "at": today,
                                "source": "screen"}, ensure_ascii=False) + "\n")
    if added:
        print("\nNext: python tools/series.py settle, volumes and fill\n"
              f"      python tools/fetch-library.py {today}      (covers)\n"
              "      python tools/similarity.py build           (map; about 3 minutes)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("batches")
    s.add_argument("outdir"), s.add_argument("--genre"), s.add_argument("--cls"), s.add_argument("--match")
    s.add_argument("--not-cls"), s.add_argument("--random", action="store_true", help="a random pick, not the best first")
    s.add_argument("--ranked", help="only titles the old quick ranking gave this or more, or a range; 4 and 5 need no summary")
    s.add_argument("--size", type=int, help=f"titles a batch; 60, with --popular {WIDER_SIZE}"), s.add_argument("--limit", type=int, default=600)
    s.add_argument("--popular", type=int, metavar="N", help="the N most widely held for any reader; ignores the other filters")
    s.add_argument("--unmatched", action="store_true", help="with --popular: also titles looked up without a library, after all others")
    s.add_argument("--dry", action="store_true", help="only the counts, and with --popular the list of picks")
    s = sub.add_parser("editions")
    s.add_argument("file")
    s = sub.add_parser("popularity")
    s.add_argument("--minutes", type=float, default=600)
    s = sub.add_parser("merge")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("spent")
    s.add_argument("--step", default="marking"), s.add_argument("--books", type=int, default=0), s.add_argument("--tokens", type=int)
    s.add_argument("--limit", type=int, help=f"tokens the user allowed for this step; marking has {TOKEN_LIMIT:,}, its trial included")
    s = sub.add_parser("list")
    s.add_argument("--min", type=int, default=65)
    s = sub.add_parser("add")
    s.add_argument("ids", nargs="*"), s.add_argument("--min", type=int, default=65), s.add_argument("--dry", action="store_true")
    s.add_argument("--all", action="store_true", help="every marked title without a drop reason: no blocks, no floor")
    s.add_argument("--picked", metavar="TSV", help="only the titles of a popular.tsv, marked with the newer tags")
    a = ap.parse_args()
    {"batches": batches, "editions": editions_to_find, "popularity": popularity, "merge": merge, "spent": spent,
     "list": listing, "add": add}[a.cmd](a)


if __name__ == "__main__":
    main()
