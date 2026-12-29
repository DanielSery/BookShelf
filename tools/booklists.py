"""Prizes and school reading lists, and the tags they give the shelf: classic, prize-winner, school-reading.

book-lists.json holds the published lists as they are and, per book, which of them it is on. No agent gives these
tags: a list says it, or the book has no such tag.

    python tools/booklists.py prizes            the winners, from Wikidata and the prize's own pages
    python tools/booklists.py schools <files>   school lists read into JSON by an agent, one file a school
    python tools/booklists.py match             put the lists on the shelf's books; run again after new books
    python tools/booklists.py ages              the age of the books on a school list, from Wikidata, then `match`

prize-winner    the book won one of the prizes, or its author the Nobel Prize
school-reading  on the lists of at least SCHOOLS_MIN schools; there is no national list, each school sets its own
classic         on a school list, and first published, or its author dead, more than CLASSIC_AGE years ago
"""
import argparse
import concurrent.futures
import datetime
import difflib
import html
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import similarity
from screen import flat, surnames

LISTS = "book-lists.json"
SCHOOLS_MIN, CLASSIC_AGE = 3, 60
UNSURE = 0.82
README = ("Published lists and the shelf's books on them, for the tags classic, prize-winner and school-reading. Written by "
          "tools/booklists.py. `lists` are the sources, `of` author marks a prize given to a person, not a book. `books` "
          "has, per book, its places on them with the year and the source address. `decided` are unsure matches a person "
          "or an agent has looked at: [book id, item, same book or not]. `aliases` are Czech titles of read books whose title "
          "is kept in English. `year` is when `match` last ran, which decides what is a classic. "
          "`ages` are first publication years, or the year the author died, with their source.")

WIKIDATA = {
    "nobel": ("Nobelova cena za literaturu", ["Q37922"]),
    "booker": ("Booker Prize", ["Q160082"]),
    "international-booker": ("International Booker Prize", ["Q2052291"]),
    "pulitzer": ("Pulitzer Prize for Fiction", ["Q833633"]),
    "hugo": ("Hugo Award for Best Novel", ["Q255032"]),
    "nebula": ("Nebula Award for Best Novel", ["Q266012"]),
    "world-fantasy": ("World Fantasy Award for Best Novel", ["Q898527"]),
    "goncourt": ("Prix Goncourt", ["Q187300"]),
    "newbery": ("Newbery Medal", ["Q622813"]),
}
OF_AUTHOR = ("nobel",)
MAGNESIA = "https://www.magnesia-litera.cz"
# A prize to a publisher or a person, not to a book.
NOT_FOR_A_BOOK = ("nakladatelsk", "přínos")


def load():
    return json.load(io.open(LISTS, encoding="utf-8"))


def save(doc):
    with io.open(LISTS, "w", encoding="utf-8", newline="\n") as f:
        json.dump({**doc, "_readme": README, "lists": sorted(doc["lists"], key=lambda x: (x["kind"], x["id"])),
                   "books": dict(sorted(doc["books"].items()))}, f, ensure_ascii=False, indent=1)
        f.write("\n")


def replace_lists(new):
    doc = load()
    doc["lists"] = [x for x in doc["lists"] if x["id"] not in {n["id"] for n in new}] + new
    save(doc)
    for x in new:
        print(f"{x['id']}: {len(x['items'])}")


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (reading lists)"})
    for _ in range(6):
        try:
            return urllib.request.urlopen(request, timeout=70).read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(min(int(e.headers.get("Retry-After") or 5), 30))
    sys.exit(f"still refused: {url}")


def sparql(query):
    found = json.loads(get("https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": query, "format": "json"})))
    return [{k: v["value"].removeprefix("http://www.wikidata.org/entity/") for k, v in row.items()}
            for row in found["results"]["bindings"]]


def labels(ids):
    """{Wikidata id: its names}, titles in the languages a shelf title can be in."""
    out, ids = {}, sorted(ids)
    for n in range(0, len(ids), 250):
        for r in sparql(f"""SELECT ?w ?l WHERE {{ VALUES ?w {{ {' '.join('wd:' + i for i in ids[n:n + 250])} }}
            {{ ?w rdfs:label ?l. FILTER(LANG(?l) IN ("en", "cs", "fr", "de", "es", "mul")) }} UNION {{ ?w wdt:P1476 ?l }} }}"""):
            names = out.setdefault(r["w"], [])
            if r["l"] not in names:
                names.append(r["l"])
    return out


def from_wikidata():
    won = {}
    for pid, (_, items) in WIKIDATA.items():
        prizes = " ".join("wd:" + i for i in items)
        won[pid] = sparql(f"""SELECT DISTINCT ?w ?a ?y WHERE {{ VALUES ?prize {{ {prizes} }}
            {{ ?w p:P166 ?s. ?s ps:P166 ?prize. ?w wdt:P50 ?a }}
            UNION {{ ?a p:P166 ?s. ?s ps:P166 ?prize. ?a wdt:P31 wd:Q5. OPTIONAL {{ ?s pq:P1686 ?w }} }}
            OPTIONAL {{ ?s pq:P585 ?d. BIND(YEAR(?d) AS ?y) }} MINUS {{ ?s wikibase:rank wikibase:DeprecatedRank }} }}""")
    name = labels({r[x] for rows in won.values() for r in rows for x in "wa" if x in r})
    out = []
    for pid, rows in won.items():
        items = {}
        for r in rows:
            thing = r["a"] if pid in OF_AUTHOR else r.get("w")
            if not thing or thing not in name:
                continue
            item = items.setdefault(thing, {"title": None, "author": [], "year": None, "source": "https://www.wikidata.org/wiki/" + thing})
            if pid not in OF_AUTHOR:
                item["title"] = name[thing]
            item["author"] += [n for n in name.get(r["a"], []) if n not in item["author"]]
            if r.get("y") and (item["year"] is None or int(r["y"]) < item["year"]):
                item["year"] = int(r["y"])
        out.append({"id": pid, "kind": "prize", "name": WIKIDATA[pid][0], **({"of": "author"} if pid in OF_AUTHOR else {}),
                    "url": "https://www.wikidata.org/wiki/" + WIKIDATA[pid][1][0], "checked": today(),
                    "items": sorted(({k: v for k, v in i.items() if v is not None} for i in items.values()),
                                    key=lambda i: (i.get("year") or 0, i["source"]))})
    return out


def text(piece):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", piece))).strip()


def magnesia_winners(page):
    """[(category, title, path of its page)] on the page of one year."""
    page = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    out = []
    for section in re.findall(r'<section class="book-category.*?</section>', page, flags=re.S):
        name = re.search(r'class="book-category__(?:info-)?name[^>]*>(.*?)</h2>', section, flags=re.S)
        for article in re.findall(r"<article.*?</article>", section, flags=re.S):
            link = re.search(r'<a href="(/knihy/[^"]+)"[^>]* title="([^"]*)"', article)
            if name and link and "winner-label" in article:
                out.append((text(name[1]), html.unescape(link[2]), link[1]))
    return out


def from_magnesia():
    years = sorted(set(re.findall(r'href="(?:\.?/)?historie/(\d{4})"', get(MAGNESIA + "/historie"))))
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        pages = dict(zip(years, pool.map(lambda y: get(f"{MAGNESIA}/historie/{y}"), years)))
        won = {}
        for year, page in pages.items():
            for category, title, path in magnesia_winners(page):
                if not any(x in category.lower() for x in NOT_FOR_A_BOOK):
                    won.setdefault(path, {"title": [title], "year": int(year), "source": MAGNESIA + path, "category": category})
        found = dict(zip(won, pool.map(lambda path: get(MAGNESIA + path), won)))
    items = []
    for path, item in won.items():
        by = re.search(r'class="book-detail__author[^>]*>(.*?)</', found[path], flags=re.S)
        items.append({**item, "author": [text(by[1])] if by else []})
    return {"id": "magnesia-litera", "kind": "prize", "name": "Magnesia Litera", "url": MAGNESIA + "/historie",
            "checked": today(), "items": items}


def today():
    return datetime.date.today().isoformat()


def prizes(a):
    replace_lists([*([] if a.only_czech else from_wikidata()), from_magnesia()])


def schools(a):
    new = []
    for path in a.files:
        x = json.load(io.open(path, encoding="utf-8"))
        new.append({**{k: x[k] for k in ("id", "kind", "name", "year", "url", "checked")},
                    "items": [{"title": [i["title"]], "author": [i["author"]] if i["author"] else []} for i in x["items"]]})
    replace_lists(new)


def bare(title):
    return re.sub(r"^(the|a|an)-(?=.)", "", flat(title))


def title_forms(title):
    """A title and the forms that mean the same book: without the part in brackets, that part alone, without `aneb`."""
    whole = title or ""
    return {bare(x) for x in (whole, re.sub(r"\(.*?\)", "", whole), *re.findall(r"\((.*?)\)", whole),
                              re.split(r",?\s+aneb\b", whole)[0])} - {""}


def before_subtitle(title):
    """Often the name of a series, so on its own it does not say which book is meant."""
    return {bare(re.split(r"\s*:\s|\s+[-–]\s+|\.\s", title or "")[0])} - {""}


def people(author):
    """[(surname, initials of the other names)] of every author."""
    out = []
    for name in re.split(r"\s+(?:a|and|s|&)\s+|[&;/]", re.sub(r"[\[\]]|\(.*?\)", "", author or "")):
        parts = [x for x in name.split(",") if flat(x)]
        if len(parts) == 2 and "-" not in flat(parts[0]):
            parts = [parts[1] + " " + parts[0]]
        out += [(surnames(x)[0], {w[0] for w in flat(x).split("-")[:-1]}) for x in parts if surnames(x)]
    return out


def same_person(a, b):
    return a[0] == b[0] and (not a[1] or not b[1] or bool(a[1] & b[1]))


def book_forms(b):
    names = [t for t in (b.get("title"), b.get("czTitle"), *(b.get("czTitleAliases") or [])) if t]
    return {f for t in names for f in title_forms(t)}, {f for t in names for f in before_subtitle(t)}, people(b.get("author"))


def item_key(item):
    return "~".join([flat((item.get("title") or [""])[0]), flat((item.get("author") or [""])[0])])


def similar(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio() >= UNSURE or min(len(a), len(b)) >= 8 and (a.startswith(b) or b.startswith(a))


def same_book(book, item):
    """True, False, or None when somebody has to look."""
    titles, short, authors = book
    theirs = {f for t in item["title"] for f in title_forms(t)}
    by = [p for a in item["author"] for p in people(a)]
    exact = titles & theirs
    if any(same_person(a, b) for a in authors for b in by):
        if exact:
            return True
        loose = (titles | short) & (theirs | {f for t in item["title"] for f in before_subtitle(t)})
        return None if loose or any(similar(x, y) for x in titles for y in theirs) else False
    names_alike = not authors or not by or any(difflib.SequenceMatcher(None, a[0], b[0]).ratio() >= 0.75 for a in authors for b in by)
    return None if exact and names_alike else False


def same_author(author, item):
    """For a prize of a person: the same full name, or None when only the surname and an initial agree."""
    ours = [x for x in re.split(r"\s*[,;&]\s*|\s+a\s+", author or "") if x.strip()]

    def whole(name):
        return (*flat(name).split("-")[:-1], *surnames(name)[:1])
    if {whole(x) for x in ours} & {whole(x) for x in item["author"]}:
        return True
    return None if any(same_person(o, t) for x in ours for o in people(x) for y in item["author"] for t in people(y)) else False


def shelf_books(aliases):
    """Every shelf and read book with the fields to match on, by its id in book-profiles.jsonl."""
    own = {"c:" + b["key"]: b for b in similarity.cache_books()}
    for r in similarity.read_rows():
        own["r:" + r["key"]] = {"title": r["title"], "author": r["author"]}
    for i, names in aliases.items():
        if i in own:
            own[i] = {**own[i], "czTitleAliases": [*(own[i].get("czTitleAliases") or []), *names]}
    return own


def tags_of(places, kinds, age, this_year):
    out = []
    schools_on = sum(kinds[p["list"]] == "school" for p in places)
    if schools_on and age is not None and age["year"] < this_year - CLASSIC_AGE:
        out.append("classic")
    if any(kinds[p["list"]] == "prize" for p in places):
        out.append("prize-winner")
    if schools_on >= SCHOOLS_MIN:
        out.append("school-reading")
    return out


def find(doc, books):
    """({book id: places on the lists}, unsure pairs nobody has decided)."""
    decided = {(b, k): yes for b, k, yes in doc["decided"]}
    forms = {i: book_forms(b) for i, b in books.items()}
    by_name, by_title = {}, {}
    for i, (titles, _, authors) in forms.items():
        for n, _ in authors:
            by_name.setdefault(n, set()).add(i)
        for t in titles:
            by_title.setdefault(t, set()).add(i)
    places, unsure = {}, []
    for x in doc["lists"]:
        for item in x["items"]:
            near = set().union(*(by_name.get(n, set()) for a in item["author"] for n, _ in people(a)),
                               *(by_title.get(f, set()) for t in item.get("title", []) for f in title_forms(t)))
            for i in sorted(near):
                same = decided.get((i, item_key(item)))
                if same is None:
                    same = same_author(books[i].get("author"), item) if x.get("of") == "author" else same_book(forms[i], item)
                if same is None:
                    unsure.append((i, x["id"], item))
                elif same and not any(p["list"] == x["id"] for p in places.get(i, [])):
                    place = {"list": x["id"], "year": item.get("year") or x.get("year"), "source": item.get("source") or x["url"]}
                    places.setdefault(i, []).append({k: v for k, v in place.items() if v})
    return places, unsure


def match(a):
    doc, books = load(), shelf_books(load()["aliases"])
    places, unsure = find(doc, books)
    kinds = {x["id"]: x["kind"] for x in doc["lists"]}
    doc["year"] = datetime.date.today().year
    doc["books"] = {i: {"tags": tags_of(p, kinds, doc["ages"].get(i), doc["year"]), "on": p} for i, p in places.items()}
    save(doc)
    count = {t: sum(t in b["tags"] for b in doc["books"].values()) for t in ("classic", "prize-winner", "school-reading")}
    print(f"{len(places)} books on a list; " + ", ".join(f"{t} {n}" for t, n in count.items()))
    seen = set()
    for i, where, item in unsure:
        if (i, item_key(item)) not in seen:
            seen.add((i, item_key(item)))
            print(json.dumps([i, item_key(item), None], ensure_ascii=False), "|", books[i].get("czTitle") or "", "|",
                  books[i]["title"], "|", books[i].get("author"), "<>", " / ".join(item.get("title", [])), "|",
                  " / ".join(item["author"][:2]), "|", where)
    print(f"{len(seen)} unsure, left out: add them to `decided` with true or false")


def ages(a):
    """The first year of every book on a school list, found by title and author on Wikidata."""
    doc, books = load(), shelf_books(load()["aliases"])
    schools_ids = {x["id"] for x in doc["lists"] if x["kind"] == "school"}
    todo = [i for i, b in doc["books"].items() if i not in doc["ages"] and any(p["list"] in schools_ids for p in b["on"])]
    for n in range(0, len(todo), 40):
        names = {i: name for i in todo[n:n + 40] if (name := (books[i].get("author") or "").split(",")[0].strip())}
        values = " ".join(f"{json.dumps(x, ensure_ascii=False)}@{lang}" for x in sorted(set(names.values())) for lang in ("cs", "en", "mul"))
        if not values:
            continue
        writers = {}
        for r in sparql(f"""SELECT DISTINCT ?name ?a ?died WHERE {{ VALUES ?name {{ {values} }} ?a rdfs:label|skos:altLabel ?name;
            wdt:P31 wd:Q5; wdt:P106/wdt:P279* wd:Q36180. OPTIONAL {{ ?a wdt:P570 ?d. BIND(YEAR(?d) AS ?died) }} }}"""):
            writers.setdefault(r["name"], {}).setdefault(r["a"], int(r["died"]) if r.get("died") else None)
        for i, name in names.items():
            found = writers.get(name, {})
            if len(found) == 1 and (died := next(iter(found.values()))):
                doc["ages"][i] = {"year": died, "died": True, "source": "https://www.wikidata.org/wiki/" + next(iter(found))}
        works = sparql(f"""SELECT ?w ?l ?a (MIN(YEAR(?d)) AS ?y) WHERE {{ VALUES ?a {{ {' '.join('wd:' + p for f in writers.values() for p in f)} }}
            ?w wdt:P50 ?a; rdfs:label|wdt:P1476 ?l. FILTER(LANG(?l) IN ("cs", "en", "mul", "fr", "de"))
            OPTIONAL {{ ?w wdt:P577 ?published }} OPTIONAL {{ ?w wdt:P571 ?written }}
            BIND(COALESCE(?published, ?written) AS ?d) FILTER(BOUND(?d)) }} GROUP BY ?w ?l ?a""")
        for i, name in names.items():
            titles = book_forms(books[i])[0]
            own = [w for w in works if w.get("y") and w["a"] in writers.get(name, {}) and title_forms(w["l"]) & titles]
            if own:
                first = min(own, key=lambda w: int(w["y"]))
                # The only record can be that of a late edition, so an earlier death of the author stands.
                if int(first["y"]) < doc["ages"].get(i, {"year": 9999})["year"]:
                    doc["ages"][i] = {"year": int(first["y"]), "source": "https://www.wikidata.org/wiki/" + first["w"]}
        save(doc)
    missing = [i for i in todo if i not in doc["ages"]]
    print(f"{len(todo) - len(missing)} of {len(todo)} books with an age; without one: {', '.join(missing)}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("prizes")
    s.add_argument("--only-czech", action="store_true", help="Magnesia Litera only")
    s = sub.add_parser("schools")
    s.add_argument("files", nargs="+")
    sub.add_parser("match")
    sub.add_parser("ages")
    a = ap.parse_args()
    {"prizes": prizes, "schools": schools, "match": match, "ages": ages}[a.cmd](a)


if __name__ == "__main__":
    main()
