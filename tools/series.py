"""Series membership for the shelf: which candidates the viewer and /book-suggest
propose as one entry.

The reader reads a series whole and never picks single titles out of one (2026-10-25),
so a series is one decision. book-series.json holds the grouping; book-cache.json's
`series` field is only the raw catalogue value, which is often a publisher's line.

    python tools/series.py batches <outdir> [--size 170]
        -> one Sonnet agent per batch file, each following tools/series-prompt.md
    python tools/series.py merge <files...>       # rewrites book-series.json
    python tools/series.py cnb <cnb.xml.gz> <out>  # the shelf's authors in the Czech National Bibliography,
                                                  # https://aleph.nkp.cz/data/cnb.xml.gz
    python tools/series.py wikidata <out>         # their series on Wikidata, asked one request at a time
    python tools/series.py volumes <outdir> --cnb F --wikidata F [--size 20] [--ids F]
        -> found.jsonl, what these sources settle, and one Sonnet agent per batch file for the rest;
           --ids: only the series of this file, which `screen.py add` names, also those with a whole list
    python tools/series.py fill <files...> --cnb F --wikidata F   # adds the volumes that are not on the shelf
    python tools/series.py settle                 # after new books: volumes that are now on the shelf
    python tools/series.py check                  # stale or duplicate members, mistakes in the lists of volumes
"""
import argparse
import collections
import difflib
import glob
import gzip
import html
import io
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import readlog
import booklists
import screen
from booklists import book_forms, same_person, similar, title_forms

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

CACHE, REJ, OUT = "book-cache.json", "book-rejects.jsonl", "book-series.json"
PROFILES, WORLDS = "book-profiles.jsonl", "book-worlds.json"
KINDS = {"series", "universe"}
WIKIDATA = "https://www.wikidata.org/wiki/"
README = ("Which shelf candidates belong to one series, written by tools/series.py from agents following "
          "tools/series-prompt.md. The reader reads a series whole (2026-10-25), so the viewer and "
          "/book-suggest propose a `series` as ONE entry; a `universe` (shared world, standalone novels) "
          "is not grouped. book-cache.json `series` is only the raw catalogue value and is often a "
          "publisher's line. /book-screen adds a new volume here. `read` holds titles of books read "
          "before they were on the shelf; a member reviewed on the page stays in `members`, read "
          "because book-reviews.json has it. `others` are the volumes that are not on the shelf, `cs` whether one came out "
          "in Czech (missing: not known), `in` the book that contains it, `from` the sources of the list, `open` a list that "
          "may lack a volume. The `id` of a volume never changes, as ratings hang on it: a volume that came to the shelf "
          "keeps it as `was`, one with a corrected title has the first one as `idTitle`.")
ID_MAX = 150  # must match RV_ID_MAX in review.js
CZECH_MAX = 60
FOLD = str.maketrans({"ß": "ss", "œ": "oe", "Œ": "Oe", "æ": "ae", "Æ": "Ae", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L"})
ORDINALS = ("prv", "druh", "třet", "čtvrt", "pát", "šest", "sedm", "osm", "devát", "desát")
NUMERAL = r"(?:\d+|[IVXL]+)"
ORDINAL = rf"(?i:(?:{'|'.join(ORDINALS)}|\w+náct|\w+cát|\w+desát)(?:n?[íýáéa]))"
PART_WORD = r"(?i:kniha|díl|část|svazek|oddělení|sv\.)"
WORDED_LABEL = (rf"{NUMERAL}\.?\s*{PART_WORD}(?!\w)|{PART_WORD}[\s.]*(?:{NUMERAL}|{ORDINAL})(?!\w)|"
                rf"(?:{ORDINAL}\s+)+{PART_WORD}(?!\w)(?i:\s+(?:\w+ého\s+)?(?:trilogie|série|ságy|cyklu))?|{PART_WORD}(?=[\s.,:]*$)")
# "V Kůň a jeho chlapec" is part five, "V zajetí draka" and "7 dní" are titles.
PART_LABEL = re.compile(rf"\(?(?:{WORDED_LABEL}|{NUMERAL}(?=[.,:)]|\s*$|\s+[^\sa-záčďéěíňóřšťúůýž]))[\s.,:)]*")
NEXT_LABEL = re.compile(rf"\(?(?:{WORDED_LABEL})[\s.,:)]*")
LABEL_REST = re.compile(rf"(?:\S+\s+)?(?:cyklu|série|ságy|trilogie)(?!\w)|(?:a|až|pro)\s+(?:{NUMERAL}|{ORDINAL})(?!\w)")


def load(path):
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def lines(path):
    with io.open(path, encoding="utf-8") as f:
        yield from f


def surnames(author):
    return screen.surnames((author or "").translate(FOLD))


def people(author):
    return booklists.people((author or "").translate(FOLD))


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", (s or "").translate(FOLD)) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def surname(a):
    a = re.split(r",| a | and |&|;", a or "")[0]
    parts = norm(a).split("-")
    return re.sub(r"ova$", "", parts[-1]) if parts and parts[-1] else ""


def read_rows():
    return [{k: r[k] for k in ("title", "author", "score")} for r in readlog.rows()]


def batches(a):
    books = load(CACHE)["books"]
    by = collections.defaultdict(list)
    for b in books:
        by[surname(b.get("author"))].append({k: b.get(k) for k in ("key", "title", "czTitle", "author", "series")}
                                             | {"year": (b.get("cz") or {}).get("year")})
    reads = collections.defaultdict(list)
    for r in read_rows():
        for au in re.split(r",| a | and |&", r["author"]):
            reads[surname(au)].append(r)
    rejs = collections.defaultdict(list)
    for line in lines(REJ):
        if line.startswith('{"entity'):
            r = json.loads(line)
            for au in re.split(r",| a | and |&", r.get("author") or ""):
                rejs[surname(au)].append({k: r.get(k) for k in ("entity", "author", "filter")})
    groups = [{"author": s, "shelf": v, "read": reads.get(s, []), "rejected": rejs.get(s, [])[:40]}
              for s, v in sorted(by.items())]
    chunk, size, n = [], 0, 0
    for g in groups + [None]:
        if g is None or (size + len(g["shelf"]) > a.size and chunk):
            path = f"{a.outdir}/series_{n:02d}.jsonl"
            io.open(path, "w", encoding="utf-8", newline="\n").write(
                "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in chunk))
            print(path, size, "books")
            chunk, size, n = [], 0, n + 1
        if g:
            chunk.append(g)
            size += len(g["shelf"])


def merge(a):
    keys = {b["key"] for b in load(CACHE)["books"]}
    out, owner, bad = {}, {}, []
    for path in [p for f in a.files for p in sorted(glob.glob(f))]:
        for line in lines(path):
            if not line.strip():
                continue
            d = json.loads(line)
            sid = d.get("id")
            if not sid or d.get("kind") not in KINDS:
                bad.append(f"{path}: bad id/kind {sid!r} {d.get('kind')!r}")
                continue
            members = []
            for m in d.get("members") or []:
                k = m.get("key")
                if k not in keys:
                    bad.append(f"{sid}: unknown key {k!r}")
                elif k in owner and owner[k] != sid:
                    bad.append(f"{sid}: {k} already in {owner[k]}")
                else:
                    owner[k] = sid
                    members.append({"key": k, "n": m.get("n")})
            if sid in out:
                if out[sid]["kind"] != "universe" or d["kind"] != "universe":
                    bad.append(f"{sid}: duplicate id across batches, members merged")
                out[sid]["members"] += members
                out[sid]["read"] += d.get("read") or []
                out[sid]["rejected"] += d.get("rejected") or []
                continue
            out[sid] = {"name": d.get("name") or d.get("nameEn") or sid, "nameEn": d.get("nameEn") or "",
                        "kind": d["kind"], "members": members, "read": d.get("read") or [],
                        "rejected": d.get("rejected") or [], "volumes": d.get("volumes"),
                        "note": d.get("note") or ""}
    # Read-only records (a series read whole, no volume left on the shelf) and `read` lists
    # were written by hand, and ratings hang on the ids of `others`; a re-merge from agent output must not drop them.
    try:
        prev = load(OUT)["series"]
    except FileNotFoundError:
        prev = {}
    for sid, p in prev.items():
        if sid in out:
            out[sid]["read"] += [t for t in p.get("read", []) if t not in out[sid]["read"]]
            out[sid] |= {k: v for k, v in p.items() if k not in out[sid]}
            if p.get("from") or not out[sid]["volumes"]:
                out[sid]["volumes"] = p.get("volumes")
        elif p.get("read") or p.get("others") or p.get("from"):
            out[sid] = {**p, "members": [m for m in p.get("members", []) if m["key"] in keys and m["key"] not in owner]}
    was = {m["key"]: m["was"] for p in prev.values() for m in p.get("members", []) if m.get("was")}
    for s in out.values():
        for m in s["members"]:
            if m["key"] in was:
                m["was"] = was[m["key"]]
        s["members"].sort(key=lambda m: (m["n"] is None, m["n"] or 0))
    write(out)
    n_series = sum(s["kind"] == "series" for s in out.values())
    grouped = sum(len(s["members"]) for s in out.values() if s["kind"] == "series")
    print(f"{n_series} series ({grouped} shelf books), {len(out) - n_series} universes -> {OUT}")
    for b in bad:
        print("  !", b)


def cnb(a):
    """The Czech books of the shelf's authors in the Czech National Bibliography, one JSON line each."""
    wanted = {n for b in load(CACHE)["books"] for n in surnames(b.get("author"))}
    wanted |= {n for r in readlog.rows() for n in surnames(r["author"])}
    kept, total, czech = 0, 0, re.compile(rb'<controlfield tag="008">.{35}cze')
    with gzip.open(a.file, "rb") as f, io.open(a.out, "w", encoding="utf-8", newline="\n") as out:
        rest = b""
        while block := f.read(1 << 24):
            *records, rest = (rest + block).split(b"</record>")
            total += len(records)
            for marc in records:
                if not czech.search(marc):
                    continue
                r = cnb_record(marc.decode("utf-8"))
                if r and wanted & {n for x in r.get("author", []) for n in surnames(x)}:
                    out.write(json.dumps(r, ensure_ascii=False) + "\n")
                    kept += 1
    print(f"{kept} of {total} records -> {a.out}")


def cnb_record(marc):
    """A Czech printed book, or None for anything else. `series` is mostly a publisher's line, `cycle` the real series
    with the volume's number."""
    fixed = dict(re.findall(r'<controlfield tag="(\d+)">([^<]*)<', marc))
    leader = re.search(r"<leader>([^<]*)<", marc)[1]
    if leader[6:8] != "am" or fixed.get("008", "")[35:38] != "cze":
        return None
    fields = collections.defaultdict(list)
    for tag, body in re.findall(r'<datafield tag="(100|041|240|245|490|700|765|787|998)"[^>]*>(.*?)</datafield>', marc, re.S):
        fields[tag].append([(c, html.unescape(v).strip()) for c, v in re.findall(r'<subfield code="(\w)">([^<]*)<', body)])

    def sub(tag, codes):
        return [v.strip(" /:;,=") for f in fields[tag] for c, v in f if c in codes]

    def writes(field):
        roles = [v for c, v in field if c == "4"]
        return not roles or {"aut", "edt", "ant"} & set(roles)
    year = fixed["008"][7:11]
    out = {"id": fixed.get("001"), "author": [next(v for c, v in f if c == "a").strip(" ,")
                                              for f in fields["100"] + fields["700"] if writes(f) and any(c == "a" for c, _ in f)],
           "title": " : ".join(sub("245", "ab")), "part": " ".join(sub("245", "np")),
           "orig": sub("765", "t") + sub("240", "a"), "from": sub("041", "h"),
           "series": [" ; ".join(v.strip(" /:;,=") for c, v in f if c in "av") for f in fields["490"]],
           "cycle": [[re.sub(r"[ /:;,=.]+$", "", f["t"]), f.get("g")] for f in map(dict, fields["787"])
                     if "t" in f and re.match(r"Z (cyklu|série)", f.get("i", ""))],
           "year": int(year) if year.isdigit() else None,
           "doc": next(iter(re.findall(r"doc_number=(\d+)", " ".join(sub("998", "a")))), None)}
    return {k: v for k, v in out.items() if v}


def natural(author):
    """Every author first name first: the catalogue's "Nesbø, Jo" is one person, "Terry Pratchett, Stephen Baxter" two."""
    out = []
    for part in re.split(r"\s+(?:a|and|s|&)\s+|[&;/]", re.sub(r"[\[\]]|\(.*?\)", "", author or "")):
        names = [x.strip() for x in part.split(",") if x.strip()]
        if len(names) == 2 and " " not in names[0]:
            names = [f"{names[1]} {names[0]}"]
        out += [n for n in names if not re.search(r"\bpřeložil|\boriginálu\b", n)]
    return out


def sparql(query):
    request = urllib.request.Request("https://query.wikidata.org/sparql", urllib.parse.urlencode({"query": query, "format": "json"}).encode(),
                                     {"User-Agent": "SeriesVolumeLookup/1.0 (one-off book series script)"})
    for _ in range(5):
        try:
            rows = json.load(urllib.request.urlopen(request, timeout=70))["results"]["bindings"]
            return [{k: v["value"].removeprefix("http://www.wikidata.org/entity/") for k, v in r.items()} | {
                "lang": next((v["xml:lang"] for v in r.values() if "xml:lang" in v), None)} for r in rows]
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(int(e.headers.get("Retry-After") or 30))
    sys.exit("Wikidata still refuses")


def in_parts(ids, query, size):
    ids = sorted(ids)
    return [r for i in range(0, len(ids), size) for r in sparql(query % " ".join(ids[i:i + size]))]


# Films, games, translations and short stories stand in the same Wikidata series as the novels.
NOT_A_VOLUME = {"Q11424", "Q7889", "Q3331189", "Q49084", "Q24862", "Q29154550", "Q5398426", "Q21191270"}


def wikidata(a):
    """Every volume of every Wikidata series with a book of a shelf author, one JSON line for each series."""
    books = {b["key"]: b for b in load(CACHE)["books"]}
    reads = {r["title"]: r["author"] for r in readlog.rows(kind="r")}
    names = set()
    for sid, s in load(OUT)["series"].items():
        if s["kind"] == "series":
            names |= {n for x in [books[m["key"]]["author"] for m in s["members"]] + [reads.get(t) for t in s["read"]] for n in natural(x)}
    grouped = {m["key"] for s in load(OUT)["series"].values() for m in s["members"]}
    for line in lines("book-profiles.jsonl"):
        p = json.loads(line)
        if "series" in p.get("tags", {}) and p["id"][0] == "c" and p["id"][2:] not in grouped and p["id"][2:] in books:
            names |= set(natural(books[p["id"][2:]]["author"]))
    names |= {re.sub(r"(ov)á$", "", n) for n in names}
    authors = {r["a"] for r in in_parts({json.dumps(n, ensure_ascii=False) + "@" + lang for n in names for lang in ("en", "cs", "mul")},
               """SELECT DISTINCT ?a WHERE { VALUES ?name { %s } ?a rdfs:label|skos:altLabel ?name; wdt:P31 wd:Q5;
                  wdt:P106/wdt:P279* wd:Q36180 }""", 300)}
    found = {r["s"] for r in in_parts({"wd:" + x for x in authors},
             "SELECT DISTINCT ?s WHERE { VALUES ?a { %s } ?w wdt:P50 ?a; wdt:P179 ?s }", 150)}
    rows = in_parts({"wd:" + x for x in found}, """SELECT ?s ?w ?n ?t (MIN(YEAR(?d)) AS ?y) WHERE { VALUES ?s { %s } ?w p:P179 ?st.
        ?st ps:P179 ?s. OPTIONAL { ?st pq:P1545 ?n } OPTIONAL { ?w wdt:P577 ?d } OPTIONAL { ?w wdt:P31 ?t } } GROUP BY ?s ?w ?n ?t""", 80)
    drop = {r["w"] for r in rows if r.get("t") in NOT_A_VOLUME}
    rows = [r for r in rows if r["w"] not in drop]
    things = {"wd:" + r["w"] for r in rows}
    label = collections.defaultdict(dict)
    for r in in_parts(things | {"wd:" + x for x in found}, """SELECT ?w ?l WHERE { VALUES ?w { %s } { ?w rdfs:label ?l.
            FILTER(LANG(?l) IN ("cs", "en", "mul")) } UNION { ?w wdt:P1476 ?l } }""", 400):
        label[r["w"]].setdefault(r["lang"], r["l"])
    by = collections.defaultdict(dict)
    for r in in_parts(things, """SELECT ?w ?a ?l WHERE { VALUES ?w { %s } ?w wdt:P50 ?a. ?a rdfs:label ?l. FILTER(LANG(?l) IN ("en", "mul")) }""", 400):
        if r["lang"] == "en" or r["a"] not in by[r["w"]]:
            by[r["w"]][r["a"]] = r["l"]
    out = collections.defaultdict(dict)
    for r in rows:
        v = out[r["s"]].setdefault((r["w"], r.get("n")), {"id": r["w"], "n": r.get("n"), "titles": label[r["w"]], "author": sorted(set(by[r["w"]].values()))})
        if r.get("y"):
            v["year"] = min(int(r["y"]), v.get("year", 9999))
    with io.open(a.out, "w", encoding="utf-8", newline="\n") as f:
        for sid, volumes in sorted(out.items()):
            f.write(json.dumps({"id": sid, "names": label[sid], "volumes": list(volumes.values())}, ensure_ascii=False) + "\n")
    print(f"{len(names)} names, {len(authors)} authors, {len(out)} series, {sum(map(len, out.values()))} volumes -> {a.out}")


def new_id(title, author):
    """What rvNewId in review.js gives without its `r:`, so a reader who adds the book by hand gets the same id."""
    s = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", f"{title} {author}")).lower()
    s = "".join(c if unicodedata.category(c)[0] in "LN" else " " for c in s)
    return re.sub(" +", "-", s.strip())[:ID_MAX]


class Shelf:
    """The shelf's books and the read ones, as the volumes of a series are matched to them."""

    def __init__(self):
        self.series = load(OUT)["series"]
        self.books = {b["key"]: b for b in load(CACHE)["books"]}
        self.reads = {r["title"]: r for r in readlog.rows(kind="r")}
        self.owner = {m["key"]: sid for sid, s in self.series.items() for m in s["members"]}

    def loose(self):
        """Books tagged as a volume of a series that stand in no series, only in a shared world or nowhere."""
        out = []
        for line in lines(PROFILES):
            p = json.loads(line)
            key = p.get("id", "")[2:]
            if "series" in p.get("tags", {}) and p["id"][0] == "c" and key in self.books and key not in self.owner:
                out.append(key)
        return out

    def read_before(self, s):
        """The ids of the volumes read before the series was on the shelf: they stay in `others` for good."""
        return {self.reads[t]["key"] for t in s["read"] if t in self.reads}

    def authors(self, s):
        """The authors of a series, first name first, the most frequent first."""
        names = [n for m in s["members"] for n in natural(self.books[m["key"]]["author"])]
        names += [n for t in s["read"] if t in self.reads for n in natural(self.reads[t]["author"])]
        return [n for n, _ in collections.Counter(names).most_common()]


def people_of(names):
    return [p for n in names for p in people(n)]


def share_author(ours, theirs):
    return any(same_person(a, b) for a in ours for b in theirs)


def namesake(ours, theirs):
    """Blake and Bobby Charlton agree in surname and initial; a first name written out on both sides must be alike."""
    def first(name):
        words = norm(" ".join(reversed(name.split(",", 1))) if "," in name else name).split("-")
        return words[-1], words[0]
    for a in map(first, ours):
        for b in map(first, theirs):
            if people(a[0]) and re.sub("ova$", "", a[0]) == re.sub("ova$", "", b[0]) and (
                    min(len(a[1]), len(b[1])) < 3 or difflib.SequenceMatcher(None, a[1], b[1]).ratio() >= 0.6):
                return False
    return True


def number(n):
    try:
        return int(float(n)) if float(n) == int(float(n)) else float(n)
    except (TypeError, ValueError):
        return None


class Czech:
    """The Czech National Bibliography, from the file `cnb` wrote."""

    def __init__(self, path):
        self.by = collections.defaultdict(list)
        for line in lines(path) if path else ():
            r = json.loads(line)
            for n in {n for x in r.get("author", []) for n in surnames(x)}:
                self.by[n].append(r)

    def of(self, authors):
        ours = people_of(authors)
        found = {r["id"]: r for n in {p[0] for p in ours} for r in self.by.get(n, []) if share_author(ours, people_of(r["author"])) and not namesake(authors, r["author"])}
        return sorted(found.values(), key=lambda r: (r.get("year") or 0, r["id"]))


def czech_titles(r):
    """The names of one record: whole, without the subtitle, and the volume's own name in a numbered work."""
    head = r["title"].split(" : ")[0].strip(" .")
    part = own_part(r.get("part") or "")
    return [part, f"{head} {part}"] if part else [r["title"], head]


def own_part(part):
    """A part's own name without its label, empty when it has none."""
    part = re.sub(r"[\[\]]", "", part)
    rest = PART_LABEL.sub("", part, count=1) if PART_LABEL.match(part) else part
    while NEXT_LABEL.match(rest):
        rest = NEXT_LABEL.sub("", rest, count=1)
    if rest != part and LABEL_REST.match(rest):
        return ""
    rest = rest.split(" : ")[0].strip(" .,:")
    return rest[:1].upper() + rest[1:]


def part_number(r):
    """The number of a record in its series, from the part's label or else from the cycle."""
    label = re.search(rf"\d+|\b[IVXL]+\b|{ORDINAL}(?!\w)", r.get("part") or "")
    if not label:
        return next((number(g) for _, g in r.get("cycle", []) if number(g)), None)
    if label[0].isdigit():
        return int(label[0])
    if label[0].isupper():
        values = [{"I": 1, "V": 5, "X": 10, "L": 50}[c] for c in label[0]]
        return sum(-v if v < max(values[i:]) else v for i, v in enumerate(values))
    return next((i for i, o in enumerate(ORDINALS, 1) if re.fullmatch(o + "n?[íýáéa]", label[0].lower())), None)


def czech_title(r):
    part = own_part(r.get("part") or "")
    return part or " ".join([r["title"].split(" : ")[0].strip(" ."), *re.findall(r"\d+", r.get("part") or "")[:1]])


def fits(r, titles):
    """Whether a record is this book: True, False, or None when somebody has to look."""
    ours = {f for t in titles if t for f in title_forms(t)}
    theirs = {f for t in [*czech_titles(r), *r.get("orig", [])] for f in title_forms(t)}
    if ours & theirs:
        return True
    return None if any(similar(x, y) for x in ours for y in theirs) else False


def other_number(r, records, titles, n):
    """Whether a record that fits only by a title common to several volumes has another number than the wanted one."""
    head, mine = norm(r["title"].split(" : ")[0]), part_number(r)
    if own_part(r.get("part") or "") or not isinstance(n, int) or mine in (None, n):
        return False
    if not r.get("part") and not any(norm(o["title"].split(" : ")[0]) == head and part_number(o) not in (None, mine) for o in records):
        return False
    common = {f for t in czech_titles(r) for f in title_forms(t)}
    return not {f for t in r.get("orig", []) for f in title_forms(t)} & {f for t in titles if t for f in title_forms(t)} - common


def writes_in_czech(records):
    """A volume by such an author came out in Czech even if the bibliography file lacks it or names it otherwise."""
    return 2 * sum(not r.get("from") and not r.get("orig") for r in records) > len(records)


def in_czech(records, titles, year, n=None):
    """(cs, record): cs is None when the bibliography does not settle it. A translation that does not name its
    original could be any volume, so beside one `False` would be a guess."""
    answers = [(fits(r, titles), r) for r in reversed(records)]  # the newest edition has today's title
    answers = [(None if a and other_number(r, records, titles, n) else a, r) for a, r in answers]
    yes = next((r for a, r in answers if a), None)
    if yes:
        return True, yes
    unsure = any(a is None or r.get("from") and not r.get("orig") and (r.get("year") or 9999) >= (year or 0) for a, r in answers)
    return (None if unsure or not records or writes_in_czech(records) else False), None


def wikidata_series(path):
    out = [json.loads(line) for line in lines(path)] if path else []
    by_title, by_name = collections.defaultdict(set), collections.defaultdict(set)
    for i, s in enumerate(out):
        for v in s["volumes"]:
            for f in {f for t in v["titles"].values() for f in title_forms(t)}:
                by_title[f].add(i)
        for t in s["names"].values():
            by_name[series_name(t)].add(i)
    return out, by_title, by_name


def series_name(t):
    return norm(re.sub(r"\(.*?\)|\b(series|trilogy|saga|novels|universe|the|série|trilogie|sága)\b", " ", (t or "").lower()))


def on_wikidata(wd, names, books):
    """The Wikidata series that names most of these books, or one of the same name and author."""
    series, by_title, by_name = wd
    hits = collections.Counter()
    ours = people_of([n for b in books for n in natural(b["author"])])
    for b in books:
        for i in {i for f in book_forms(b)[0] for i in by_title.get(f, ())}:
            if any(share_author(ours, people_of(v["author"])) and book_forms(b)[0] & {f for t in v["titles"].values() for f in title_forms(t)}
                   for v in series[i]["volumes"]):
                hits[i] += 1
    for i in {i for t in names if series_name(t) for i in by_name.get(series_name(t), ())}:
        if any(share_author(ours, people_of(v["author"])) for v in series[i]["volumes"]):
            hits[i] += 1
    return series[max(hits, key=lambda i: (hits[i], -len(series[i]["volumes"])))] if hits else None


def wikidata_volume(v, records):
    """One volume for `fill`. The Czech label is no proof of a Czech edition, so it is never the `title`."""
    languages = collections.Counter(r["from"][0] for r in records if r.get("from"))
    english = not languages or 2 * languages["eng"] > languages.total()  # a stray record can be a namesake's or a translation of a translation
    t = v["titles"]
    own = [t[k] for k in t if k not in ("cs", "en", "mul")]
    orig = next((x for x in ([t.get("en"), t.get("mul")] if english else []) + own + [t.get("en"), t.get("mul"), t.get("cs")] if x), None)
    return {"n": number(v.get("n")), "label": t.get("cs"), "orig": orig, "names": sorted(set(t.values())), "author": ", ".join(v["author"]),
            "year": v.get("year")}


def volumes_on_wikidata(s, records):
    """The volumes of a Wikidata series as a list for `fill`."""
    out = [{**wikidata_volume(v, records), "source": WIKIDATA + v["id"]} for v in s["volumes"]]
    return sorted(out, key=lambda v: (v["n"] is None, v["n"] or 0, v["year"] or 0))


def settled(s, listed, books):
    """Whether a list numbers the volumes 1 to the known total without a gap and has every shelf book at its number.
    A year that is missing or runs backwards is mostly a mistake of the source."""
    at = collections.defaultdict(list)
    for v in listed:
        at[v["n"]].append(v)
    if None in at or any(not v["author"] or not v["orig"] for v in listed) or s["volumes"] != max((n for n in at if isinstance(n, int)), default=0) or any(len(at[n]) != 1 for n in range(1, s["volumes"] + 1)):
        return False
    years = [at[n][0]["year"] for n in range(1, s["volumes"] + 1)]
    if None in years or years != sorted(years):
        return False
    return at_their_numbers(s, listed, books)


def at_their_numbers(s, listed, books):
    """Whether a list has every shelf book of the series at its number."""
    def is_it(v, key):
        return v.get("key") == key or book_forms(books[key])[0] & {f for t in (v.get("label"), v.get("title"), v["orig"]) if t for f in title_forms(t)}
    return all(any(v["n"] == m["n"] and is_it(v, m["key"]) for v in listed) for m in s["members"])


def from_world(sid, s, world):
    """The volumes a researched world lists on this series' line."""
    line = [b for b in world["books"] if b["line"] == sid]
    by_key = {m["key"]: m["n"] for m in s["members"]}
    # A line of Discworld keeps the numbers of the whole world, its series here counts its own volumes.
    renumber = any(b.get("key") in by_key and by_key[b["key"]] != b["n"] for b in line) or min((b["n"] for b in line if b["n"]), default=1) > 1
    order = [b for b in line if b["n"] is not None]
    order.sort(key=lambda b: b["n"])
    out = []
    for b in line:
        rows = [x for x in line if x.get("read") and x["read"] == b.get("read")]
        out.append({"n": order.index(b) + 1 if renumber and b["n"] is not None else b["n"], "title": b["cz"], "orig": b["en"], "author": b.get("author") or world["author"],
                    "year": b["year"], "source": "book-worlds.json", **({"key": b["key"]} if b.get("key") else {}),
                    **({"in" if len(rows) > 1 or s.get("readWhole") else "read": b["read"]} if b.get("read") else {})})
    return out


def volumes(a):
    """What the first sources know of every series that lacks volumes: `found.jsonl` is ready for `fill`, the batches
    are for agents following tools/series-prompt.md."""
    shelf, czech, wd = Shelf(), Czech(a.cnb), wikidata_series(a.wikidata)
    worlds = {line["id"]: w for w in load(WORLDS)["worlds"].values() for line in w["lines"]}
    named = set(io.open(a.ids, encoding="utf-8").read().split()) if a.ids else set()
    if unknown := sorted(i for i in named if shelf.series.get(i, {}).get("kind") != "series"):
        sys.exit(f"{a.ids}: no such series: {', '.join(unknown)}")
    found, left = [], []
    for sid, s in shelf.series.items():
        if s["kind"] != "series" or (sid not in named if a.ids else "others" in s and s["volumes"] and not a.all):
            continue
        listed = from_world(sid, s, worlds[sid]) if sid in worlds else []
        # A named series can have a new volume that the world does not know; its old list would pass for the whole one.
        if sid in worlds and (not a.ids or at_their_numbers(s, listed, shelf.books)):
            found.append({"id": sid, "volumes": max((v["n"] for v in listed if v["n"]), default=None), "sources": ["book-worlds.json"], "list": listed})
            continue
        authors = shelf.authors(s)
        books = [shelf.books[m["key"]] for m in s["members"]]
        records = czech.of(authors)
        w = on_wikidata(wd, (s["name"], s["nameEn"]), books)
        listed = volumes_on_wikidata(w, records) if w else []
        cycle = cycle_of(s, books, records)
        known = max([v["n"] or 0 for v in listed] + [number(n) or 0 for n, _ in cycle], default=0)
        whole = {m["n"] for m in s["members"]} >= set(range(1, (s["volumes"] or 0) + 1)) and s["volumes"]
        if whole and known <= s["volumes"] and not a.ids:
            continue
        if listed and s["volumes"] and not s["read"] and settled(s, listed, shelf.books):
            for v in listed:
                v.update(next(({"key": m["key"]} for m in s["members"] if m["n"] == v["n"]), {}))
            found.append({"id": sid, "volumes": s["volumes"], "sources": [WIKIDATA + w["id"]], "list": listed})
            continue
        left.append({"author": authors, "series": brief(sid, s, shelf, w, listed), "czech": records, "cycle": cycle})
    for key in shelf.loose() if not a.ids else ():
        b = shelf.books[key]
        authors = natural(b["author"])
        records = czech.of(authors)
        w = on_wikidata(wd, (b.get("series"),), [b])
        cycles = [c for r in records if fits(r, [b["title"], b.get("czTitle")]) for c in r.get("cycle", [])]
        left.append({"author": authors, "czech": records, "cycle": [],
                     "series": {"book": key, "title": b["title"], "czTitle": b.get("czTitle"), "author": b["author"], "raw": b.get("series"),
                                **({"czechCycle": cycles[0]} if cycles else {}),
                                **({"wikidata": [w["names"].get("en") or next(iter(w["names"].values()), ""), WIKIDATA + w["id"], short(volumes_on_wikidata(w, records))]}
                                   if w else {})}})
    write_batches(a, found, left)


def cycle_of(s, books, records):
    """[(number, record)] of the bibliography's series that this one is, by its name or by a volume standing in it."""
    names = {series_name(s["name"]), series_name(s["nameEn"])} - {""}
    for r in records:
        if r.get("cycle") and any(fits(r, [b["title"], b.get("czTitle")]) for b in books):
            names |= {series_name(t) for t, _ in r["cycle"]}
    return [(g, r) for r in records for t, g in r.get("cycle", []) if series_name(t) in names]


def short(listed):
    return [[v["n"], v["orig"], v["label"] if v["label"] != v["orig"] else None, v["year"], v["source"].removeprefix(WIKIDATA)] for v in listed]


def brief(sid, s, shelf, w, listed):
    out = {"id": sid, "name": s["name"], "nameEn": s["nameEn"], "volumes": s["volumes"],
           "shelf": [{"key": m["key"], "n": m["n"], "title": shelf.books[m["key"]]["title"], "czTitle": shelf.books[m["key"]].get("czTitle")}
                     for m in s["members"]], "read": s["read"], "note": s["note"]}
    if w:
        out["wikidata"] = [w["names"].get("en") or next(iter(w["names"].values()), ""), WIKIDATA + w["id"], short(listed)]
    return {k: v for k, v in out.items() if v not in (None, [], "")}


def works_of(records):
    """{original or Czech title: record} of the author's Czech books, one for each work."""
    works = {}
    for r in records:
        key = norm((r.get("orig") or [czech_title(r)])[0])
        if key not in works or r.get("cycle") and not works[key].get("cycle"):
            works[key] = r
    return works


def czech_lines(records, cycles):
    """(the Czech books of an author, one line for each work, those of the wanted series first; how many were left out)."""
    wanted = {r["id"] for c in cycles for _, r in c}
    rows = sorted(works_of(records).values(), key=lambda r: (r["id"] not in wanted, not r.get("cycle"), r.get("year") or 0))
    return [" ".join(x for x in (r["id"], str(r.get("year") or ""), r["title"].split(" : ")[0], r.get("part"),
                                 r.get("orig") and "= " + r["orig"][0].strip(" ."), *(f"[{t} {g or ''}]" for t, g in r.get("cycle", []))) if x)
            for r in rows[:CZECH_MAX]], max(0, len(rows) - CZECH_MAX)


def write_batches(a, found, left):
    groups = collections.defaultdict(list)
    for x in left:
        groups[" ".join(surnames(x["author"][0])) if x["author"] else ""].append(x)
    chunks = [[]]
    for _, group in sorted(groups.items()):
        if chunks[-1] and sum(len(g) for g in chunks[-1]) + len(group) > a.size:
            chunks.append([])
        chunks[-1].append(group)
    with io.open(f"{a.outdir}/found.jsonl", "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in found)
    for n, chunk in enumerate(chunks if left else []):
        with io.open(f"{a.outdir}/volumes_{n:02d}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for group in chunk:
                records = {r["id"]: r for x in group for r in x["czech"]}.values()
                czech, more = czech_lines(records, [x["cycle"] for x in group])
                f.write(json.dumps({"author": group[0]["author"], "series": [x["series"] for x in group if "id" in x["series"]],
                                    "books": [x["series"] for x in group if "book" in x["series"]],
                                    "czech": czech, **({"czechMore": more} if more else {})}, ensure_ascii=False) + "\n")
    print(f"{len(found)} series from the first sources -> {a.outdir}/found.jsonl; {sum('id' in x['series'] for x in left)} series and "
          f"{sum('book' in x['series'] for x in left)} books left in {len(chunks) if left else 0} batches")


def whole_numbers(s, members=True):
    listed = [*(s["members"] if members else ()), *s.get("others", ())]
    return {v["n"] for v in listed if isinstance(v["n"], int) and v["n"] > 0}


def companions(s):
    """Shelf books numbered past the total: cards.js counts them as books beside the series, not as its volumes."""
    return [m for m in s["members"] if s["volumes"] and isinstance(m["n"], int) and m["n"] > s["volumes"]]


def adds_up(s):
    return bool(s["volumes"]) and whole_numbers(s) - {m["n"] for m in companions(s)} == set(range(1, s["volumes"] + 1))


class Refused(Exception):
    pass


class Fill:
    def __init__(self, shelf, czech, wd):
        self.shelf, self.czech = shelf, czech
        self.works = {v["id"]: (v, WIKIDATA + s["id"]) for s in wd for v in s["volumes"]}
        self.used = {e["id"]: sid for sid, s in shelf.series.items() for e in s.get("others", ())}
        self.told = []

    def book(self, name):
        """The id of a book that contains another: a shelf key, a read title, or an id already in the file."""
        if name in self.shelf.reads:
            return self.shelf.reads[name]["key"]
        if name in self.shelf.books or name in self.used:
            return name
        raise Refused(f"unknown book {name!r} in `in`")

    def entry(self, sid, item, authors, records, filed, notes, own_title=False):
        """`records` are the Czech books of the volume's author, `filed` those of the series' authors: a volume by
        somebody else can be filed under them."""
        if item.get("w"):
            if item["w"] not in self.works:
                raise Refused(f"unknown Wikidata volume {item['w']!r}")
            work, source = self.works[item["w"]]
            item = {**wikidata_volume(work, records), "source": source, **{k: v for k, v in item.items() if v is not None}}
        both = [*(r for r in filed if r not in records), *records]
        name = item.get("title") or item.get("orig")
        if not name:
            raise Refused("a volume without a title")
        if not item.get("source"):
            raise Refused(f"{name}: no source")
        if not item.get("author"):
            raise Refused(f"{name}: no author")
        if item.get("cnb"):
            record = next((r for r in both if r["id"] == item["cnb"]), None)
            if not record:
                raise Refused(f"{name}: no Czech record {item['cnb']!r} of this author")
            cs = True
        else:
            cs, record = in_czech(both, [item.get("title"), item.get("orig"), item.get("label"), *item.get("names", ())], item.get("year"), item.get("n"))
            cs = cs if records else cs or None
        if not cs and item.get("title"):
            cs = None
            notes.append(f"{name} has a Czech title and no Czech record")
        elif cs is None and item.get("cs") is False and records and not writes_in_czech(records):
            # An agent has read the author's Czech books and can say of the unsure ones that none is this volume.
            if len(works_of(records)) > CZECH_MAX:
                notes.append(f"{name}: `cs` false from a list that was cut is not taken")
            else:
                cs = False
        title = item.get("title") or (czech_title(record) if record and not own_title else None) or item["orig"]
        names = {}
        for n in natural(item["author"]):
            n = next((a for a in authors if not namesake([a], [n])), n)
            names.setdefault(re.sub("ova$", "", norm(n)), n)
        author = ", ".join(names.values())
        e = {"id": new_id(title, author), "n": item.get("n"), "title": title}
        if item.get("orig") and norm(item["orig"]) != norm(title):
            e["orig"] = item["orig"]
        e |= {"author": author, "year": item.get("year")}
        if cs is not None:
            e["cs"] = cs
        if item.get("read"):
            if item["read"] not in self.shelf.series.get(sid, {}).get("read", ()):
                raise Refused(f"{name}: {item['read']!r} is not a read title of this series")
            e["id"] = self.shelf.reads[item["read"]]["key"]
        if item.get("in"):
            e["in"] = self.book(item["in"])
        return e

    def answer(self, d):
        sid = d.get("id")
        s = self.shelf.series.get(sid)
        keys = [v["key"] for v in d.get("list") or [] if v.get("key")]
        if s is None:
            if not (d.get("name") and keys):
                raise Refused("unknown series")
            s = {"name": d["name"], "nameEn": d.get("nameEn") or "", "kind": "series", "members": [], "read": [], "rejected": [],
                 "volumes": None, "note": ""}
        elif s["kind"] != "series":
            raise Refused("a shared world, its books stand alone")
        s = json.loads(json.dumps(s))
        for k in keys:
            if k not in self.shelf.books:
                raise Refused(f"{k!r} is not on the shelf")
            if self.shelf.owner.get(k, sid) != sid:
                raise Refused(f"{k!r} already stands in {self.shelf.owner[k]}")
        number_of = {m["key"]: m["n"] for m in s["members"]}
        told = []
        for v in d.get("list") or []:
            k = v.get("key")
            if k and k not in number_of:
                s["members"].append({"key": k, "n": v.get("n")})
                told.append(f"new member {k} as volume {v.get('n')}")
            elif k and v.get("n") != number_of[k]:
                told.append(f"{k} is volume {number_of[k]} here and {v.get('n')} in the source")
        authors, records = self.shelf.authors(s), self.czech.of(self.shelf.authors(s))
        others, sources = s.get("others", []), []
        there, listed = {o["id"] for o in others}, set()
        for v in d.get("list") or []:
            if v.get("key"):
                continue
            by = v.get("author") or (", ".join(self.works[v["w"]][0]["author"]) if v.get("w") in self.works else "")
            theirs = self.czech.of(natural(by)) if by and not share_author(people_of(authors), people(by)) else records
            e = self.entry(sid, v, authors, theirs, records, told)
            if e["id"] in listed:  # "Series: One" and "Series: Two" have the same Czech title without the subtitle
                e = self.entry(sid, v, authors, theirs, records, [], own_title=True)
            if e["id"] in listed:
                raise Refused(f"{e['title']}: listed twice")
            old = next((o for o in others if o["id"] == (v.get("id") or e["id"])), None) or next(
                (o for o in others if not v.get("id") and same_entry(o, e)), None)
            listed.add(old["id"] if old else e["id"])
            sources += [v["source"]] if v.get("source") else []
            if old:
                differs = {k: x for k, x in e.items() if k != "id" and x is not None and old.get(k) != x}
                if v.get("id"):
                    differs |= {k: None for k in ("orig", "cs") if k in old and k not in e}
                told += [f"{old['title']!r}: {k} {old.get(k)!r} {'is now' if v.get('id') else 'stays, the answer has'} {x!r}" for k, x in differs.items()]
                if v.get("id"):
                    if "title" in differs or "author" in differs:
                        old.setdefault("idTitle", old["title"])
                    old.update(differs)
                    for k in [k for k, x in differs.items() if x is None]:
                        del old[k]
                continue
            if v.get("id"):
                raise Refused(f"no entry {v['id']!r} to correct")
            if e["id"] in self.used or any(o["id"] == e["id"] for o in others):
                raise Refused(f"{e['title']}: id {e['id']!r} is already used in {self.used.get(e['id'], sid)}")
            others.append(e)
        others.sort(key=lambda v: (v["n"] is None, v["n"] or 0, v["year"] or 0))
        s["members"].sort(key=lambda m: (m["n"] is None, m["n"] or 0))
        s["others"] = others
        for m in s["members"]:
            book = self.shelf.books.get(m["key"])
            for e in [e for e in others if book and e["id"] not in there and not e.get("in")]:
                if same_volume(book, e) and not disputed(s, m, book, e):
                    others.remove(e)
        s["from"] = list(dict.fromkeys(s.get("from", []) + (d.get("sources") or []) + sources))
        before = s["volumes"]
        s["volumes"] = d.get("volumes") or before or None
        if not s["volumes"] and not d.get("open"):
            s["volumes"] = max(whole_numbers(s), default=None)
        if before and s["volumes"] != before:
            told.append(f"total {before} -> {s['volumes']}")
        was_open = s.pop("open", False)
        if d.get("open") or not adds_up(s) or was_open and not d.get("volumes"):
            s["open"] = True
        elif was_open:
            told.append("the list is whole now, no longer `open`")
        if d.get("problem"):
            told.append(d["problem"])
        self.told += [f"{sid}: {t}" for t in told]
        self.used |= {e["id"]: sid for e in others}
        self.shelf.owner |= {m["key"]: sid for m in s["members"]}
        self.shelf.series[sid] = s


def fill(a):
    """Put the answers of the agents, or `found.jsonl`, into book-series.json. An answer with a mistake is refused whole."""
    shelf = Shelf()
    f = Fill(shelf, Czech(a.cnb), wikidata_series(a.wikidata)[0])
    done, refused, alone = 0, [], 0
    for path in [p for x in a.files for p in sorted(glob.glob(x))]:
        for line in filter(str.strip, lines(path)):
            d = json.loads(line)
            if d.get("none"):
                alone += 1
                print(f"  - {d.get('book')}: {d['none']}")
                continue
            try:
                f.answer(d)
                done += 1
            except Refused as e:
                refused.append(f"{d.get('id')}: {e}")
    write(shelf.series)
    for t in f.told:
        print("  *", t)
    print(f"{done} series filled, {alone} books in no series, {len(refused)} answers refused")
    for r in refused:
        print("  !", r)
    sys.exit(1 if refused else 0)


def settle(_):
    """After new books came to the shelf: a volume that is now a member leaves `others`, its id stays as `was`."""
    shelf = Shelf()
    moved, unsure = {}, []
    for sid, s in shelf.series.items():
        read = shelf.read_before(s)
        for m in s["members"]:
            for e in list(s.get("others", ())):
                if e["id"] in read or e.get("in"):
                    continue
                alike = same_volume(shelf.books[m["key"]], e) if m["key"] in shelf.books else False
                if alike and not disputed(s, m, shelf.books[m["key"]], e) and not m.get("was"):
                    m["was"] = e["id"]
                    s["others"].remove(e)
                    moved[e["id"]] = m["key"]
                elif alike or m["n"] == e["n"] and m["n"] is not None:
                    unsure.append(f"{sid}: {m['key']} is volume {m['n']}, {e['title']!r} is volume {e['n']}")
    for s in shelf.series.values():
        for e in s.get("others", ()):
            if e.get("in") in moved:
                e["in"] = moved[e["in"]]
    write(shelf.series)
    print(f"{len(moved)} volumes came to the shelf, {len(unsure)} unsure")
    for u in unsure:
        print("  ?", u)


def same_volume(book, e):
    # A shelf book often has only the name of its series as the Czech title, so the original titles decide.
    if e.get("orig") and book.get("czTitle") and norm(book["czTitle"]) != norm(book["title"]):
        return bool(title_forms(book["title"]) & title_forms(e["orig"]))
    return bool(book_forms(book)[0] & {f for t in (e["title"], e.get("orig")) if t for f in title_forms(t)})


def same_entry(old, new):
    """One volume under two titles: before and after its Czech title was found or corrected."""
    def titles(e):
        return {new_id(e[k], "") for k in ("title", "orig", "idTitle") if e.get(k)}
    return new["n"] is not None and old["n"] == new["n"] and bool(titles(old) & titles(new))


def disputed(s, m, book, e):
    # The shelf can have the original title of one volume and the Czech title of another.
    czech = norm(book.get("czTitle") or "")
    return m["n"] != e["n"] or bool(czech) and any(o is not e and czech == norm(o["title"]) for o in s["others"])


def write(series):
    doc = {"_readme": README, "schema": 1, "series": dict(sorted(series.items()))}
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")


def volume_problems(shelf):
    """(problems, what is only named: ids that rightly do not fit their title, and books that may have a wrong title or number)."""
    problems, named, used = [], [], {}
    rows = {r["key"] for r in shelf.reads.values()}
    ids = {e["id"] for s in shelf.series.values() for e in s.get("others", ())}
    lists = collections.defaultdict(list)
    for sid, s in shelf.series.items():
        if s["kind"] != "series":
            continue
        for source in s.get("from", ()):
            if source.startswith(WIKIDATA):
                lists[source].append(sid)
        numbered, read = collections.defaultdict(list), shelf.read_before(s)
        for e in s.get("others", ()):
            if isinstance(e["n"], int):
                numbered[e["n"]].append(e["title"])
        problems += [f"{sid}: volume {n} is listed as {' and as '.join(titles)}" for n, titles in numbered.items() if len(titles) > 1]
        for e in s.get("others", ()):
            if e["id"] in used:
                problems.append(f"{sid}: id {e['id']} is also used in {used[e['id']]}")
            used[e["id"]] = sid
            if e["id"] != new_id(e["title"], e["author"]):
                if e["id"] in rows or e.get("idTitle") and e["id"].startswith(new_id(e["idTitle"], "")):
                    named.append(f"{sid}: {e['title']} keeps the id {e['id']}")
                else:
                    problems.append(f"{sid}: id {e['id']} does not fit {e['title']!r} by {e['author']}")
            if "in" in e and e["in"] not in shelf.books and e["in"] not in rows and (e["in"] not in ids or e["in"] == e["id"]):
                problems.append(f"{sid}: {e['title']} is in {e['in']!r}, which is no book")
            for m in s["members"]:
                book = shelf.books.get(m["key"])
                if book and e["id"] not in read and not e.get("in") and same_volume(book, e):
                    if disputed(s, m, book, e):
                        named.append(f"{sid}: {m['key']}, volume {m['n']}, has the title of volume {e['n']}, {e['title']}")
                    else:
                        problems.append(f"{sid}: {e['title']} is on the shelf as {m['key']} (run settle)")
        if not s.get("open") and not adds_up(s):
            # A record that /book-screen or `merge` made has no `from` until its volumes are looked up.
            numbers = f"{sid}: volumes {sorted(whole_numbers(s))} of {s['volumes']}"
            if s.get("from"):
                problems.append(f"{numbers}, and not marked `open`")
            else:
                named.append(f"{numbers}, the others were never looked up (run volumes and fill)")
        named += [f"{sid}: {m['key']} is number {m['n']} of {s['volumes']}, a companion book" for m in companions(s)]
    named += [f"{' and '.join(sids)} have the same list, {source}" for source, sids in lists.items() if len(sids) > 1]
    return problems, named


def check(_):
    keys = {b["key"] for b in load(CACHE)["books"]}
    titles = {r["title"] for r in readlog.rows(kind="r")}
    doc = load(OUT)
    seen, problems = {}, []
    for sid, s in doc["series"].items():
        problems += [f"{sid}: read title {t!r} is not a read book's title" for t in s.get("read", []) if t not in titles]
        for m in s["members"]:
            if m["key"] not in keys:
                problems.append(f"{sid}: {m['key']} is not on the shelf (logged or rejected? move it to read/rejected)")
            if m["key"] in seen:
                problems.append(f"{m['key']} in both {seen[m['key']]} and {sid}")
            seen[m["key"]] = sid
    more, named = volume_problems(Shelf())
    problems += more
    print(f"{len(doc['series'])} records, {len(seen)} members, {sum(len(s.get('others', ())) for s in doc['series'].values())} other volumes, "
          f"{sum(bool(s.get('open')) for s in doc['series'].values())} open lists, {len(problems)} problems")
    for n in named:
        print("  =", n)
    for p in problems:
        print("  !", p)
    sys.exit(1 if problems else 0)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("batches")
    s.add_argument("outdir"), s.add_argument("--size", type=int, default=170)
    s = sub.add_parser("merge")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("cnb")
    s.add_argument("file"), s.add_argument("out")
    s = sub.add_parser("wikidata")
    s.add_argument("out")
    s = sub.add_parser("volumes")
    s.add_argument("outdir"), s.add_argument("--cnb"), s.add_argument("--wikidata"), s.add_argument("--size", type=int, default=20)
    s.add_argument("--all", action="store_true"), s.add_argument("--ids", metavar="FILE", help="only the series whose ids stand in this file")
    s = sub.add_parser("fill")
    s.add_argument("files", nargs="+"), s.add_argument("--cnb"), s.add_argument("--wikidata")
    sub.add_parser("settle")
    sub.add_parser("check")
    a = ap.parse_args()
    {"batches": batches, "merge": merge, "cnb": cnb, "wikidata": wikidata, "volumes": volumes, "fill": fill, "settle": settle, "check": check}[a.cmd](a)


if __name__ == "__main__":
    main()
