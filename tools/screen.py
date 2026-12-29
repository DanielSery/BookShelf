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
    python tools/screen.py batches <outdir> --popular 4000 [--dry]
        -> <outdir>/popular.tsv with every pick, and the batch files of those not marked yet
    python tools/screen.py add --all [--picked <outdir>/popular.tsv] [--dry]
        -> every marked title without a `drop` reason, or only the picked ones
"""
import argparse
import datetime
import io
import json
import os
import random
import re
import sys
import time
import urllib.request

import ai_rank
import holdings
import readlog
import similarity
import taste

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

SCREENED, REJECTS, EDITIONS, ORIGIN, SERIES = ("book-screened.jsonl", "book-rejects.jsonl", "book-editions.jsonl",
                                               "book-origin.json", "book-series.json")
POPULARITY = "book-popularity.jsonl"
RECORD_URL = {None: "https://katalog.mekvalmez.cz/records/", "roznov": "https://katalog.knir.cz/records/"}
GENRE = {"sf", "fantasy", "litfic", "historical", "testimony", "allegory", "thriller", "ideas",
         "detective", "romance", "humor", "horror", "family"}
FORM = {"novel", "novella", "stories", "nonfiction", "verse"}
AUDIENCE = {"adult", "ya", "childrens"}
FACTS = ("en", "series", "n", "volumes", "manyAuthors", "genre", "form", "audience", "blurb", "pitch", "drop")
README = {"_readme": "Every library title an agent has screened, by work key: taste markers `m`, profile `tags` and "
                     "the facts a shelf entry needs. `drop` says why a title is no candidate. Written by "
                     "tools/screen.py merge; its `add` puts the good ones on the shelf.", "schema": 1}
POPULARITY_README = {
    "_readme": "How many libraries hold a title that is not on the shelf, by work key: `n`, beside the whole entry of "
               "the lookup in the shape of book-holdings.json (`r`, `h`, `e`, `q`, `at`, or `miss`). `tries`: how often "
               "the portal did not give all records, so the entry may be wrong. Written by tools/screen.py "
               "popularity, which asks for each title once, and again only for those.", "schema": 1}
# By the librarian's genre heading; the first that fits counts, so a detective story for children is a children's book.
POPULAR = {g: re.compile(rx, re.I) for g, rx in (
    ("childrens", r"pro děti"), ("ya", r"pro mládež|young adult|dívčí"), ("detective", r"detektiv|krimin"),
    ("horror", r"horor"), ("thriller", r"thriller|špion"), ("humor", r"humoris|satiric"),
    ("romance", r"milostn|erotick"), ("family", r"pro ženy|rodinn"))}
_NOT_PROSE = re.compile(r"komiks|manga|leporel|říkad|čtenářské hry|pracovní|obráz|obrazov|omalov|hádank|poezie|první čtení"
                        r"|příručk|kuchař|učebnic", re.I)
_PROSE = re.compile(r"příběh|román|próz|novel", re.I)
_SOUND = re.compile(r"audiokni|kompaktní d|mluvené slovo|zvukov", re.I)
CHILDRENS_NOVEL_PAGES = 150  # shorter ones are mostly picture books and first readers
WORKFLOW_RUNS = "https://api.github.com/repos/DanielSery/BookShelf/actions/workflows/holdings.yml/runs?per_page=1"
REFRESH_CHECK = 600
MAX_TRIES = 3  # the portal never gives all records of some titles
_SF = re.compile(r"sci|v[ěe]deckofant|fantastick|robot|kosmick|utopi|dystop", re.I)
_FANTASY = re.compile(r"fantasy|poh[áa]dk|magi|[čc]arod[ěe]j|draci|dr[áa][čc]|mytolog", re.I)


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
    With `any_reader`, a reject by the owner's taste does not count."""

    def __init__(self, any_reader=False):
        self.keys, self.pairs, self.titles, self.authors, self.series = set(), set(), set(), set(), set()
        for b in similarity.cache_books():
            self.keys.add(b["key"])
            for t in (b.get("czTitle"), b.get("title")):
                self.note(t, b.get("author"))
        for r in readlog.rows(withdrawn=True):
            self.note(r["title"], r["author"])
        for r in jsonl(REJECTS):
            if any_reader and (r.get("filter") or "").startswith("axis:"):
                continue
            if r.get("level") == "author" and r.get("author"):
                self.authors.update(surnames(r["author"]))
            elif r.get("level") == "series" and r.get("author"):
                self.series.update((flat(r["entity"]), a) for a in surnames(r["author"]))
            elif r.get("level") == "title":
                self.note(r["entity"], r.get("author"))
                if r.get("key"):
                    self.keys.add(r["key"])

    def note(self, title, author):
        for x in {flat(x) for x in [title or "", *re.split(r"[()]", title or "")]} - {""}:
            self.titles.add(x)
            self.pairs.update((x, a) for a in surnames(author))

    def has(self, title, author):
        t, names = flat(title), surnames(author)
        if not names:
            return t in self.titles
        return any(a in self.authors or (t, a) in self.pairs
                   or any(a == sa and len(sn) > 4 and t.startswith(sn) for sn, sa in self.series) for a in names)


def print_here(cz):
    """A print copy of the book itself in Valašské Meziříčí or Rožnov: a retelling or a comic is `edition: adapt`."""
    return cz.get("state") == "verified" and cz.get("edition") == "print" and cz.get("library") in RECORD_URL


def genres_of(facts, cls):
    words = " ".join([str(x) for x in (facts.get("gf") or []) + (facts.get("kw") or [])])
    out = {g for g, rx in (("sf", _SF), ("fantasy", _FANTASY)) if rx.search(words)}
    return out or ({"sf", "fantasy"} if cls == "sf-fantasy" else set())


def popular_genre(facts):
    """The genre a widely read title counts to, or None when its heading fits none of them."""
    headings = " ".join(facts.get("gf") or [])
    if _NOT_PROSE.search(" ".join([headings, *map(str, facts.get("kw") or [])])):
        return None
    genre = next((g for g, rx in POPULAR.items() if rx.search(headings)), None)
    if genre == "childrens" and not (_PROSE.search(headings) and (facts.get("pages") or 0) >= CHILDRENS_NOVEL_PAGES):
        return None
    return genre


def candidates(no_heading=None):
    """Titles in the popular genres that are not on the shelf, read or dropped, whatever the owner's taste says of them.
    Of a title under two keys the marked one stays, else the one with a print copy on record. The list `no_heading`
    receives the titles that only a keyword puts in one of the genres."""
    markers, _ = taste.vocabulary()
    decided, works = Decided(any_reader=True), ai_rank.load_works()
    facts = {r["k"]: r for r in jsonl(ai_rank.CATALOG)}
    editions = {r["k"]: r["cz"] for r in jsonl(EDITIONS)}
    summaries = {r["k"]: r["a"] for r in jsonl(similarity.SUMMARIES)}
    screened = {r["id"]: r for r in jsonl(SCREENED)}
    out = []
    for k, w in works.items():
        f, r, cz = facts.get(k, {}), screened.get(k), editions.get(k)
        genre = popular_genre(f)
        by_keyword = no_heading is not None and not f.get("gf") and popular_genre({**f, "gf": f.get("kw")})
        if (not (genre or by_keyword) or (r or {}).get("drop") or not (r or summaries.get(k)) or (cz and not print_here(cz))
                or (not cz and (w["cls"].startswith("edition-") or _SOUND.search(" ".join(f.get("gf") or f["kw"]))))):
            continue
        if by_keyword:
            if not decided.has(w["t"], w["a"]):
                no_heading.append(k)
            continue
        out.append({"id": k, "genre": genre, "title": w["t"], "author": w["a"], "cz": cz, "facts": f,
                    "summary": summaries.get(k), "marked": bool(r and not missing(r, markers))})
    out.sort(key=lambda c: (not c["marked"], not c["cz"], c["id"]))
    kept = []
    for c in out:
        if not decided.has(c["title"], c["author"]):
            decided.note(c["title"], c["author"])
            kept.append(c)
    return kept


def lookup_running():
    """Whether GitHub is asking the portal now, as it does each month: both at once would ask twice as often as it wants."""
    try:
        with urllib.request.urlopen(urllib.request.Request(WORKFLOW_RUNS, headers=holdings.UA), timeout=30) as r:
            runs = json.load(r)["workflow_runs"]
    except (OSError, ValueError, KeyError) as err:
        print(f"cannot tell whether the lookup on GitHub runs: {err}", flush=True)
        return True
    return bool(runs) and runs[0]["status"] != "completed"


def save_popularity(rows):
    with io.open(POPULARITY + ".part", "w", encoding="utf-8", newline="\n") as f:
        for r in [POPULARITY_README, *(rows[k] for k in sorted(rows))]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(POPULARITY + ".part", POPULARITY)


def in_print(no_heading=None):
    """The candidates with a print copy on record; `add` can put no others on the shelf."""
    found = candidates(no_heading)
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
    if holdings.status():
        sys.exit("The first lookup of the shelf is not finished; pull main when it is, then start this again.")
    rows, codes = {r["k"]: r for r in jsonl(POPULARITY)}, holdings.library_codes()
    pool = in_print()
    again = [c for c in pool if 0 < rows.get(c["id"], {}).get("tries", 0) < MAX_TRIES]
    todo = [c for c in pool if c["id"] not in rows] + again
    print(f"{len(todo)} titles to look up, {len(again)} of them again; {len(rows)} known", flush=True)
    deadline, checked, failed, at = time.monotonic() + a.minutes * 60, None, 0, 0
    while at < len(todo) and time.monotonic() < deadline:
        if checked is None or time.monotonic() - checked >= REFRESH_CHECK:
            if lookup_running():
                print("waiting for the lookup on GitHub", flush=True)
                time.sleep(REFRESH_CHECK)
                continue
            checked = time.monotonic()
        group = todo[at:at + holdings.BATCH]
        try:
            found, unfinished = holdings.look_up([{"key": c["id"], "titles": [c["title"]], "author": c["author"]} for c in group],
                                                 codes)
        except holdings.LookupFailed as err:
            failed += 1
            if failed == 5:
                raise
            print(f"{err}; trying again later", flush=True)
            time.sleep(REFRESH_CHECK)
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
    held = {k: r["n"] for k, r in known.items() if r.get("n")}
    by_genre = {g: [] for g in POPULAR}
    waiting, unsure, no_heading = 0, 0, []
    for c in in_print(no_heading):
        waiting += c["id"] not in known
        unsure += "tries" in known.get(c["id"], {})
        if c["id"] in held:
            by_genre[c["genre"]].append(c)
    share = shares(a.popular, {g: len(cs) for g, cs in by_genre.items()})
    os.makedirs(a.outdir, exist_ok=True)
    picks = []
    print(f"{'genre':10} {'held':>6} {'picked':>6}  libraries")
    for g, cs in by_genre.items():
        cs.sort(key=lambda c: (-held[c["id"]], c["id"]))
        got = cs[:share[g]]
        picks += got
        print(f"{g:10} {len(cs):6} {len(got):6}  " + (f"{held[got[0]['id']]} to {held[got[-1]['id']]}" if got else "-"))
    path = f"{a.outdir}/popular.tsv"
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("genre\tlibraries\tid\ttitle\tauthor\tstate\n")
        for c in picks:
            f.write("\t".join([c["genre"], str(held[c["id"]]), c["id"], c["title"], c["author"],
                               "marked" if c["marked"] else "to mark"]) + "\n")
    todo = [batch_line(c["id"], c["title"], c["author"], c["facts"], c["cz"], c["summary"])
            for c in picks if not c["marked"]]
    if not a.dry:
        write_batches(todo, a.outdir, a.size)
    print(f"{path}: {len(picks)} picked, {sum(c['marked'] for c in picks)} of them marked already, {len(todo)} to mark")
    if waiting:
        print(f"{waiting} candidates not looked up yet, so this is not the final pick")
    if unsure:
        print(f"{unsure} candidates whose records the portal did not all give: their count is missing or may be too low")
    print(f"{len(no_heading)} titles left out that have no genre heading, only a keyword of one of these genres")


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
        write_batches(rows, a.outdir, a.size)
    print(f"{len(rows)} titles to screen; left out: " + ", ".join(f"{n} with {why}" for why, n in left_out.items()))


def missing(r, markers):
    """What a shelf entry still needs from the agent; nothing for a dropped title."""
    if r.get("drop"):
        return []
    return (["tags"] if len(r.get("tags") or {}) < similarity.MIN_TAGS else []) + ([] if r.get("blurb") else ["blurb"])


def problems(d, markers, tags, works):
    out = []
    if d.get("id") not in works:
        return ["unknown id"]
    if d.get("drop"):
        return out
    out += [f"unknown marker {t}" for t in d.get("m") or {} if t not in markers]
    out += [f"unknown tag {t}" for t in d.get("tags") or {} if t not in tags]
    out += [f"strength {v!r} of {t}" for x in ("m", "tags") for t, v in (d.get(x) or {}).items() if v not in (1, 2, 3)]
    out += [f"{f} {d.get(f)!r}" for f, ok in (("genre", GENRE), ("form", FORM), ("audience", AUDIENCE)) if d.get(f) not in ok]
    return out + [f"no {x}" for x in missing(d, markers)]


def save(rows):
    with io.open(SCREENED, "w", encoding="utf-8", newline="\n") as f:
        for r in [README, *(rows[k] for k in sorted(rows))]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def merge(a):
    markers, vd = taste.vocabulary()
    tags, _ = similarity.vocabulary()
    works, rows = ai_rank.load_works(), {r["id"]: r for r in jsonl(SCREENED)}
    ok, refused, today = 0, [], datetime.date.today().isoformat()
    for path in a.files:
        for line in io.open(path, encoding="utf-8"):
            if not line.strip():
                continue
            d = json.loads(line)
            bad = problems(d, markers, tags, works)
            if bad:
                refused.append(f"{d.get('id')}: {'; '.join(bad)}")
                continue
            rows[d["id"]] = {"id": d["id"], "title": works[d["id"]]["t"], "author": works[d["id"]]["a"],
                             **({} if d.get("drop") else {"m": d.get("m") or {}, "tags": d.get("tags") or {}}),
                             **{f: d[f] for f in FACTS if d.get(f)}, "vd": vd, "at": today}
            ok += 1
    save(rows)
    print(f"merged {ok}, refused {len(refused)}")
    for r in refused:
        print("  !", r)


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


def series_of(doc, r, authors):
    """The shelf's record of this book's series: by name and a shared author, else by name alone where the book or
    the record is known to be of a series with several authors."""
    names, by = {flat(r["series"])} - {""}, set(surnames(r["author"]))
    named = [s for s in doc["series"].values() if names & {flat(s["name"]), flat(s.get("nameEn"))}]
    of = {id(s): [x for x in (set(surnames(authors.get(m["key"]))) for m in s["members"]) if x] for s in named}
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
    _, tags_vd = similarity.vocabulary()
    cache = json.load(io.open(similarity.CACHE, encoding="utf-8"))
    media = json.load(io.open(similarity.MEDIA, encoding="utf-8"))
    origin = json.load(io.open(ORIGIN, encoding="utf-8"))
    doc = json.load(io.open(SERIES, encoding="utf-8"))
    marks, profiles = taste.load_taste(), similarity.load_profiles()
    veto_of = lambda m: any(markers.get(t, {}).get("kind") == "veto" for t in m)

    authors = {b["key"]: b["author"] for b in cache["books"]}
    open_before, now_blocked = {k for k in authors if not veto_of(marks.get("c:" + k, {}).get("m", {}))}, set()

    def left_out(r):
        if not print_here(editions.get(r["id"], {})):
            return "no Czech print here"
        if missing(r, markers):
            return "no " + " and no ".join(missing(r, markers)) + "; batches sends it again"
        return None

    ready, added = [r for r in good if not left_out(r)], 0
    for r in good:
        cz = editions.get(r["id"], {})
        why = left_out(r) or (None if a.all else cannot_start(doc, r, authors, ready)) or (
            "already here under another title or spelling"
            if decided.has(r["title"], r["author"]) or decided.has(r.get("en"), r["author"]) else None)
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
        if cz.get("translator"):
            origin["books"][key] = {"orig": "foreign", "src": "translator"}
        marks["c:" + key] = {"id": "c:" + key, "m": dict(sorted(r["m"].items())), "vd": vd}
        profiles["c:" + key] = {"id": "c:" + key, "tags": dict(sorted(r["tags"].items(), key=lambda x: (-x[1], x[0]))),
                                "vd": tags_vd}
        if r.get("series"):
            s = series_of(doc, r, authors) or doc["series"].setdefault(
                next(i for i in [flat(r["series"]), f"{flat(r['series'])}-{by}"] if i not in doc["series"]), {"name": r["series"], "nameEn": r["series"], "kind": "series", "members": [], "read": [],
                                    "rejected": [], "volumes": r.get("volumes"), "note": ""})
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
    if a.dry:
        return
    doc["series"] = dict(sorted(doc["series"].items()))
    for path, d in ((similarity.MEDIA, media), (ORIGIN, origin), (SERIES, doc)):
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=1) + "\n")
    taste.save_taste(marks)
    similarity.save_profiles(profiles)
    # Last: a book in the cache counts as added, so a run that failed before this can simply be repeated.
    with io.open(similarity.CACHE, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(cache, ensure_ascii=False, indent=1) + "\n")
    with io.open(REJECTS, "a", encoding="utf-8", newline="\n") as f:
        for r, p in vetoed:
            f.write(json.dumps({"entity": r["title"], "key": flat(r["title"])[:44].strip("-"), "level": "title",
                                "author": r["author"], "filter": markers[p["veto"]]["axis"],
                                "why": f"Blocked by the marker \"{markers[p['veto']]['label']}\".", "at": today,
                                "source": "screen"}, ensure_ascii=False) + "\n")
    if added:
        print(f"\nNext: python tools/fetch-library.py {today}      (covers)\n"
              "      python tools/similarity.py build           (map; about 3 minutes)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("batches")
    s.add_argument("outdir"), s.add_argument("--genre"), s.add_argument("--cls"), s.add_argument("--match")
    s.add_argument("--not-cls"), s.add_argument("--random", action="store_true", help="a random pick, not the best first")
    s.add_argument("--ranked", help="only titles the old quick ranking gave this or more, or a range; 4 and 5 need no summary")
    s.add_argument("--size", type=int, default=60), s.add_argument("--limit", type=int, default=600)
    s.add_argument("--popular", type=int, metavar="N", help="the N most widely held for any reader; ignores the other filters")
    s.add_argument("--dry", action="store_true", help="only the counts, and with --popular the list of picks")
    s = sub.add_parser("editions")
    s.add_argument("file")
    s = sub.add_parser("popularity")
    s.add_argument("--minutes", type=float, default=600)
    s = sub.add_parser("merge")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("list")
    s.add_argument("--min", type=int, default=65)
    s = sub.add_parser("add")
    s.add_argument("ids", nargs="*"), s.add_argument("--min", type=int, default=65), s.add_argument("--dry", action="store_true")
    s.add_argument("--all", action="store_true", help="every marked title without a drop reason: no blocks, no floor")
    s.add_argument("--picked", metavar="TSV", help="only the titles of a popular.tsv")
    a = ap.parse_args()
    {"batches": batches, "editions": editions_to_find, "popularity": popularity, "merge": merge, "list": listing, "add": add}[a.cmd](a)


if __name__ == "__main__":
    main()
