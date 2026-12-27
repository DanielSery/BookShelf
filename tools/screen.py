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
"""
import argparse
import datetime
import io
import json
import os
import random
import re
import sys

import ai_rank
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
RECORD_URL = "https://katalog.mekvalmez.cz/records/"
GENRE = {"sf", "fantasy", "litfic", "historical", "testimony", "allegory", "thriller", "ideas"}
FORM = {"novel", "novella", "stories", "nonfiction", "verse"}
AUDIENCE = {"adult", "ya", "childrens"}
FACTS = ("en", "series", "n", "volumes", "manyAuthors", "genre", "form", "audience", "blurb", "pitch", "drop")
README = {"_readme": "Every library title an agent has screened, by work key: taste markers `m`, profile `tags` and "
                     "the facts a shelf entry needs. `drop` says why a title is no candidate. Written by "
                     "tools/screen.py merge; its `add` puts the good ones on the shelf.", "schema": 1}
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
    """What is on the shelf, read or rejected, matched on title and author; `Czech (Original)` counts as both."""

    def __init__(self):
        self.keys, self.pairs, self.titles, self.authors, self.series = set(), set(), set(), set(), set()
        for b in similarity.cache_books():
            self.keys.add(b["key"])
            for t in (b.get("czTitle"), b.get("title")):
                self.note(t, b.get("author"))
        for r in readlog.rows(withdrawn=True):
            self.note(r["title"], r["author"])
        for r in jsonl(REJECTS):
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
    """A print copy of the book itself in Valašské Meziříčí: a retelling or a comic is `edition: adapt`."""
    return cz.get("state") == "verified" and cz.get("edition") == "print" and not cz.get("library")


def genres_of(facts, cls):
    words = " ".join([str(x) for x in (facts.get("gf") or []) + (facts.get("kw") or [])])
    out = {g for g, rx in (("sf", _SF), ("fantasy", _FANTASY)) if rx.search(words)}
    return out or ({"sf", "fantasy"} if cls == "sf-fantasy" else set())


def batches(a):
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
        rows.append((w["rank"], {"id": k, "title": w["t"], "author": w["a"], "orig": f.get("orig"), "series": f.get("series"),
                                 "heading": f.get("gf"), "keywords": f.get("kw"), "year": cz.get("year"),
                                 "publisher": cz.get("publisher"), "summary": summaries.get(k)}))
    rows.sort(key=lambda r: -r[0])
    if a.random:
        random.Random(1).shuffle(rows)
    rows = [r for _, r in rows[:a.limit]]
    rows.sort(key=lambda r: flat(r["author"]))
    os.makedirs(a.outdir, exist_ok=True)
    for n in range(0, len(rows), a.size):
        path = f"{a.outdir}/screen_{n // a.size:03d}.jsonl"
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            for r in rows[n:n + a.size]:
                f.write(json.dumps({x: v for x, v in r.items() if v}, ensure_ascii=False) + "\n")
        print(path, min(a.size, len(rows) - n))
    print(f"{len(rows)} titles to screen; left out: " + ", ".join(f"{n} with {why}" for why, n in left_out.items()))


def missing(r, markers):
    """What a shelf entry still needs from the agent; nothing for a dropped or blocked title."""
    if r.get("drop") or any(markers.get(t, {}).get("kind") == "veto" for t in r.get("m") or {}):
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
    decided, today = Decided(), datetime.date.today().isoformat()
    editions = {r["k"]: r["cz"] for r in jsonl(EDITIONS)}
    rows = [(r, p) for r, p in open_rows(decided) if not a.ids or r["id"] in a.ids]
    good = [r for r, p in rows if not p["veto"] and p["score"] is not None and p["score"] >= a.min]
    vetoed = [(r, p) for r, p in rows if p["veto"]]
    score = {r["id"]: p["score"] for r, p in rows}
    markers, vd = taste.vocabulary()
    _, tags_vd = similarity.vocabulary()
    cache = json.load(io.open(similarity.CACHE, encoding="utf-8"))
    media = json.load(io.open(similarity.MEDIA, encoding="utf-8"))
    origin = json.load(io.open(ORIGIN, encoding="utf-8"))
    doc = json.load(io.open(SERIES, encoding="utf-8"))
    marks, profiles = taste.load_taste(), similarity.load_profiles()

    authors = {b["key"]: b["author"] for b in cache["books"]}

    def left_out(r):
        if not print_here(editions.get(r["id"], {})):
            return "no Czech print here"
        if missing(r, markers):
            return "no " + " and no ".join(missing(r, markers)) + "; batches sends it again"
        return None

    ready, added = [r for r in good if not left_out(r)], 0
    for r in good:
        cz = editions.get(r["id"], {})
        why = left_out(r) or cannot_start(doc, r, authors, ready) or (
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
                   "recordUrl": RECORD_URL + cz["recordId"], "recordChecked": today, "publisherSource": "katalog"},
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
            if all(m["key"] != key for m in s["members"]):
                s["members"].append({"key": key, "n": r.get("n")})
            s["members"].sort(key=lambda m: (m["n"] is None, m["n"] or 0))
        added += 1
        print(f"  + {score[r['id']]} {key}")
    for r, p in vetoed:
        print(f"  x {r['title']}: {markers[p['veto']]['label']}")
    print(f"{added} added, {len(vetoed)} rejected, {len(rows) - len(good) - len(vetoed)} below {a.min}")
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
    s = sub.add_parser("merge")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("list")
    s.add_argument("--min", type=int, default=65)
    s = sub.add_parser("add")
    s.add_argument("ids", nargs="*"), s.add_argument("--min", type=int, default=65), s.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    {"batches": batches, "merge": merge, "list": listing, "add": add}[a.cmd](a)


if __name__ == "__main__":
    main()
