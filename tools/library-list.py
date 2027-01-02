"""Every Czech novel the libraries on Knihovny.cz hold, by how many of them hold it: book-library-list.jsonl.

    python tools/library-list.py ask --raw DIR [--minutes 300]   # the records of the portal, 100 a request; resumable
    python tools/library-list.py status --raw DIR                # which slices are read, and whether their counts agree
    python tools/library-list.py bibliography --raw DIR          # the fiction of the Czech National Bibliography (CC0)
    python tools/library-list.py merge --raw DIR                 # merges both into the list; asks nobody anything
    python tools/library-list.py report --raw DIR                # the numbers of the list
    python tools/library-list.py complete --raw DIR              # adds the editions of the list to the entries of the
        # same books in book-holdings.json and book-popularity.jsonl, and lists the rows it leaves undecided; repeatable

DIR stands outside the repository and keeps the answers, so that merging can be repeated without asking again.
"""
from __future__ import annotations

import argparse
import collections
import datetime
import difflib
import functools
import gzip
import html
import itertools
import json
import os
import re
import statistics
import sys
import time
import urllib.request
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import booklists  # noqa: E402
import holdings  # noqa: E402
import screen  # noqa: E402
import series  # noqa: E402
import similarity  # noqa: E402

# --- asking the portal --------------------------------------------------------------------------

SEARCH = "/api/v1/search"
PRINTED = ("filter[]", 'record_format_facet_mv:"0/BOOKS/"')
# The type Genre searches the headings and keywords of all merged records, in any case and number of the word, but an
# answer shows only those of one of them. So the question a record answers is what tells a novel, and it is kept.
QUESTIONS = {"novel": "romány OR novely", "story": "příběhy -romány -novely"}
FIELDS = (*holdings.FIELDS, "shortTitle", "subTitle", "titleSection", "physicalDescriptions", "publishers", "edition",
          "summary", "subjects", "subjectsExtended", "series", "cnb", "isbns")
YEAR = "publishDate_facet_mv"
FIRST_YEAR, FIRST_DECADE = 1950, 1900
# Equal titles have no fixed order, so a page can repeat what another one had; a second reading in another order
# finds what the first one missed.
ORDERS = ("title_sort_cz", "author_sort_cz")
RETRY_PAUSE = 600
MAX_FAILURES = 5


def slices(this_year: int | None = None) -> dict[str, list[tuple[str, str]]]:
    """Small enough that no slice needs deep pages; a record with two years is in both. A name starts with the question."""
    last = (this_year or datetime.date.today().year) + 1
    one_year = {str(y): [holdings.CZECH, ("filter[]", f'{YEAR}:"{y}"')] for y in range(last, FIRST_YEAR - 1, -1)}
    older = {f"{y}s": [holdings.CZECH, ("filter[]", f"{YEAR}:[{y} TO {y + 9}]")]
             for y in range(FIRST_YEAR - 10, FIRST_DECADE - 1, -10)}
    parts = one_year | older | {
        "oldest": [holdings.CZECH, ("filter[]", f"{YEAR}:[0 TO {FIRST_DECADE - 1}]")],
        "no-year": [holdings.CZECH, ("filter[]", f"-{YEAR}:[* TO *]")],
        "no-language": [holdings.NO_LANGUAGE]}
    return {f"{kind}-{name}": [("lookfor", words), ("type", "Genre"), PRINTED, *filters]
            for kind, words in QUESTIONS.items() for name, filters in parts.items()}


def page_file(raw: Path, name: str, order: int, page: int) -> Path:
    return raw / "asked" / f"{name}.{order}.{page:04}.json"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(text, encoding="utf-8", newline="\n")
    os.replace(part, path)


def read_page(filters, order: int, page: int, get=holdings.fetch, limit: int = holdings.SEARCH_MAX) -> dict:
    """One page; the portal can fail on a single record, so a refused page is asked for in smaller ones."""
    try:
        records, count = holdings.records(SEARCH, [
            *filters, ("sort", ORDERS[order]), ("limit", str(limit)), ("page", str(page)),
            *holdings.fields(FIELDS)], get)
        return {"resultCount": count, "records": records}
    except holdings.Refused:
        if limit == 1:
            return {"resultCount": 0, "records": [], "refused": 1}
    parts = []
    for n in range(10):
        parts.append(read_page(filters, order, (page - 1) * 10 + n + 1, get, limit // 10))
        if n == 1 and not any(p["records"] for p in parts) and not holdings.portal_answers(get):
            raise holdings.LookupFailed("the portal refuses every search")
    refused = sum(p.get("refused", 0) for p in parts)
    return {"resultCount": max(p["resultCount"] for p in parts), "records": [r for p in parts for r in p["records"]],
            **({"refused": refused} if refused else {})}


def pages_of(count: int) -> int:
    return max(1, -(-count // holdings.SEARCH_MAX))


@functools.lru_cache(maxsize=None)
def page_facts(path: Path) -> tuple[int, frozenset[str], int]:
    """A page never changes once it is written."""
    answer = json.loads(path.read_text(encoding="utf-8"))
    return answer["resultCount"], frozenset(r["id"] for r in answer["records"]), answer.get("refused", 0)


def progress(raw: Path, name: str) -> dict:
    """What is on disk of a slice: the portal's count, the different records read, and the next (order, page) or None."""
    ids, count, refused = set(), 0, 0
    for order in range(len(ORDERS)):
        page = 1
        while (path := page_file(raw, name, order, page)).is_file():
            told, found, failed = page_facts(path)
            count = told or count  # a page whose records were all refused says 0
            ids |= found
            refused += failed
            page += 1
        if page == 1 or page <= pages_of(count):
            return {"count": count, "read": len(ids), "refused": refused, "next": (order, page)}
        if len(ids) >= count and (count or not refused):
            break
    return {"count": count, "read": len(ids), "refused": refused, "next": None}


def ask(raw: Path, minutes: float, get=holdings.fetch) -> bool:
    """Reads on where the last run stopped; True when every slice is read."""
    deadline, failures = time.monotonic() + minutes * 60, 0
    for name, filters in slices().items():
        while (at := progress(raw, name)["next"]) and time.monotonic() < deadline:
            try:
                answer = read_page(filters, *at, get)
            except holdings.LookupFailed as err:
                failures += 1
                if failures == MAX_FAILURES:
                    raise
                print(f"{name}: {err}; trying again later", flush=True)
                time.sleep(RETRY_PAUSE)
                continue
            failures = 0
            write(page_file(raw, name, *at), json.dumps(answer, ensure_ascii=False, separators=(",", ":")))
            print(f"{name}: page {at[1]} of {pages_of(answer['resultCount'])}, order {at[0] + 1}, "
                  f"{len(answer['records'])} records", flush=True)
        if at:
            return False
    return True


def status(raw: Path) -> None:
    unread, short, records = [], [], 0
    for name in slices():
        p = progress(raw, name)
        records += p["read"]
        if p["next"]:
            unread.append(name)
        elif p["read"] != p["count"] or p["refused"]:
            short.append(f"{name}: {p['read']} of {p['count']}, {p['refused']} refused")
    print(f"{len(slices()) - len(unread)} of {len(slices())} slices read, {records} records; not read to the end: "
          f"{', '.join(unread) or 'none'}")
    print("counts that do not agree: " + ("; ".join(short) or "none"))

# --- the Czech National Bibliography --------------------------------------------------------------

BIBLIOGRAPHY = "https://aleph.nkp.cz/data/cnb.xml.gz"
CZECH_TEXT = re.compile(rb'<controlfield tag="008">.{35}cze')
# 821.111-31 is a novel in the class marks of the bibliography, 821.111-3 any prose.
PROSE_MARK = re.compile(r"\b82\S*-3")
NUMBERING = re.compile(r"\d+|[ivxl]+|dil|kniha|svazek|cast|serie")
FEW = 4  # libraries give a book a number of their own when this many times as many give none
NEW_TITLE_YEARS = 5  # a publisher does not give a book another title sooner
STORY_HEADING = re.compile(r"román|novel[ay]|příběh|próz", re.I)


def marc_fields(marc: str, tags: str) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """[(tag, second indicator, [(code, value)])]"""
    return [(tag, second, [(c, html.unescape(v).strip()) for c, v in re.findall(r'<subfield code="(\w)">([^<]*)<', body)])
            for tag, second, body in re.findall(
                rf'<datafield tag="({tags})" ind1="." ind2="(.)">(.*?)</datafield>', marc, re.S)]


def bibliography_record(marc: str) -> dict | None:
    """A Czech printed book in the shape of series.cnb_record, with what the list needs besides. `author` holds only who
    wrote this book, `source` the author of the work it retells."""
    record = series.cnb_record(marc)
    if not record:
        return None
    found = marc_fields(marc, "015|080|100|250|260|264|300|520|650|655|700")

    def sub(tag, codes, second=None):
        return [v for t, s, f in found if t == tag and (second is None or s in second) for c, v in f if c in codes]

    people = collections.defaultdict(list)
    for tag, _, field in found:
        name = next((v.strip(" ,") for c, v in field if c == "a"), None)
        if tag in ("100", "700") and name:
            roles = [v for c, v in field if c == "4"] or ["aut" if tag == "100" else ""]
            for role in roles if tag == "100" or "trl" not in roles else ["trl"]:
                people[role].append(name)
    title = {c: v for _, _, f in marc_fields(marc, "245") for c, v in reversed(f)}
    head, rest = title.get("a", ""), title.get("b", "").strip(" /:;,=")
    if head.endswith(";"):  # two works in one volume
        head, rest = f"{head} {rest}", ""
    return {k: v for k, v in {
        **record, "author": people["aut"] or people["edt"], "source": people["ant"], "head": head.strip(" /:;,="), "sub": rest,
        "cnb": next(iter(sub("015", "a")), None), "marks": sub("080", "a"), "gf": sub("655", "a", " 7"),
        "kw": sub("650", "a", " 7"), "pages": " ".join(sub("300", "a")),
        "publisher": next((v.strip(" /:;,=[]") for v in sub("260", "b") + sub("264", "b")), None),
        "reprint": any(re.search(r"dotisk", v, re.I) for v in sub("250", "ab")), "summary": bool(sub("520", "a")),
    }.items() if v}


def bibliography_records(stream, wanted: set[str]):
    """The fiction of the bibliography, and every record whose number is wanted, from its unpacked XML."""
    rest = b""
    while block := stream.read(1 << 24):
        *records, rest = (rest + block).split(b"</record>")
        for marc in records:
            if not CZECH_TEXT.search(marc):
                continue
            text = marc.decode("utf-8", "replace")
            number = re.search(r"doc_number=(\d+)", text)
            if (not (number and number[1] in wanted)
                    and not any(STORY_HEADING.search(v) if tag == "655" else PROSE_MARK.search(v)
                                for tag, _, f in marc_fields(text, "080|655") for c, v in f if c == "a")):
                continue
            if record := bibliography_record(text):
                yield record


def national_numbers(record: dict) -> set[str]:
    # The other catalogues of the National Library, as SLK01, number their records on their own.
    return {i.removeprefix("nkp.NKC01-") for i in record.get("dedupIds") or [record["id"]] if i.startswith("nkp.NKC01-")}


def asked(raw: Path) -> dict[str, dict]:
    """Every record of the portal, by its id, with the question that found it."""
    found = {}
    for path in sorted((raw / "asked").glob("*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["records"]:
            found.setdefault(r["id"], r | {"found": path.name.split("-")[0]})
    return found


def bibliography(raw: Path) -> None:
    wanted = {n for r in asked(raw).values() for n in national_numbers(r)}
    with urllib.request.urlopen(urllib.request.Request(BIBLIOGRAPHY, headers=holdings.UA), timeout=120) as answer:
        lines = [json.dumps(r, ensure_ascii=False) + "\n" for r in bibliography_records(gzip.GzipFile(fileobj=answer), wanted)]
    write(raw / "bibliography.jsonl", "".join(lines))
    print(f"{len(lines)} records of the bibliography, {len(wanted)} asked for by number")

# --- one record -----------------------------------------------------------------------------------

PICTURES = re.compile(r"komiks|\bgrafick\w+ román|manga|leporel|omalov|obrázkové (?:knihy|publikace|seriály)|samolepk|vystřihov", re.I)
# A subtitle that says what kind of book it is, not which one.
PLAIN_SUBTITLE = re.compile(r"román|příb[ěe]h|thriller|detektiv|novel|povíd|kniha|histor|humor|pohádk|origin|přel|vyprávěn"
                            r"|bestseller|beletri|fantas|sci|krimi|horor|drama|kronik|obraz|zpověď|deník|čten|děl[oa]\b|spis"
                            r"|próz|trilogi|sága|série|cyklus|případ|vydán|podle|pro (?:děti|mládež|dívky|ženy)", re.I)
MANY_PARTS = re.compile(r"(?<!\d)\d{1,2}\.?\s*(?:[-–+&]|a)\s*\d{1,2}(?!\d)|souborn|trilogi|omnibus|tetralogi", re.I)


def page_count(text: str) -> int | None:
    """468 for "[8], 460 s. : il. ; 21 cm" and 189 for "63, 63, 63 s."; None for discs and for volumes without pages."""
    alone = re.match(r"\s*(?:ca\s*)?(\d+)\s*(?:;|:|$)", text)
    runs = [alone[1]] if alone else re.findall(
        r"((?:\[?\d+\]?\s*[,+\-–\s]\s*)*\[?\d+\]?)\s*(?:nečíslovan\w*\s+)?(?:s\b|str\b|stran|strán)", text)
    total = 0
    for run in runs:
        for first, last in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", run):
            first, last = int(first), int(last or 0)
            total += last - first + 1 if last > first else first + last
    return total or None


def years_of(texts) -> list[int]:
    return sorted({int(y) for y in re.findall(r"(?<!\d)(?:1[5-9]|20)\d\d(?!\d)", " ".join(texts))})


@functools.lru_cache(maxsize=None)
def words(title: str) -> str:
    """The same for two titles that holdings.title_agrees calls sure."""
    return "-".join(holdings.title_words(title))


@functools.lru_cache(maxsize=None)
def unnumbered(title: str) -> str:
    return "-".join(w for w in words(title).split("-") if not NUMBERING.fullmatch(w))


def natural(name: str) -> str:
    """"Irving, John," and "John Irving, 1942-" -> John Irving."""
    name = re.sub(r"^([^,\d]+), \d{4}[-–\d]* ([^\W\d][^,\d]*)$", r"\1 \2", name)  # "Lucinda, 1965-2021 Riley"
    parts = [p.strip() for p in re.sub(r"[\[\]]|\(.*?\)|,?\s*(?:asi )?\d.*", "", name).split(",") if p.strip()]
    return " ".join(re.sub(r"(?<=\w\w)\.$", "", p) for p in reversed(parts[:2]))


def split_title(head: str, sub: str, section: str) -> dict:
    """head, sub, name (a volume's own), number and all (several works in one volume)."""
    everything = " ".join(x for x in (head, sub, section) if x)
    many = bool(re.search(r"\w\s+[;/]\s+\w", re.sub(r"\[.*?\]", "", f"{head} : {sub}")) or MANY_PARTS.search(section)
                or not section and re.search(r"souborn|trilogi|omnibus|tetralogi", head, re.I))
    head = re.split(r"\s*=|\s+[;/]\s|[(\[]", head)[0].strip(" .,:/") or head
    section = re.split(r"\s=\s", section)[0].strip(" /.,")
    number, name = series.part_number({"part": re.sub(r"(?<!\d)\d{4}(?!\d)", "", section)}), series.own_part(section) if section else ""
    name = re.sub(r"[\s.,]+(?:\d+|[IVXL]+)$", "", name) if re.search(r"[^\W\d]{2}", name) else ""
    ending = re.fullmatch(r"(.*[^\W\d].*?)[\s.,]+(\d{1,2})\.?", head)
    if ending and number is None:
        head, number = ending[1], int(ending[2])
    if words(name) == words(head):
        name = ""
    sub = re.split(r"\s=\s", re.sub(r"\[.*?\]", "", sub))[0].strip(" /.,:")
    return {"all": words(everything) if many else None, "head": head, "sub": sub, "name": name, "number": number or None}


def headings_of(record: dict) -> list[str]:
    return list(dict.fromkeys(h for group in record.get("subjects") or () for h in group))


def portal_node(record: dict) -> dict:
    title, sub, section = record.get("title") or "", record.get("subTitle") or "", record.get("titleSection") or ""
    head = title.removesuffix(section.strip(" /")).strip(" .,") if section else title
    head, _, rest = head.partition(" : ")
    authors = record.get("authors") or {}
    return {**split_title(head, sub or rest, section), "title": title, "ids": [record["id"]], "held": holdings.holders(record),
            "authors": persons(natural(a) for a in authors.get("primary") or authors.get("secondary") or ()),
            "named": bool(authors.get("primary")), "orig": [], "years": years_of(record.get("publicationDates") or ()),
            "pages": [n for t in record.get("physicalDescriptions") or () if (n := page_count(t))],
            "headings": headings_of(record), "publisher": next(iter(record.get("publishers") or ()), "").strip(" ,:;[]"),
            "series": [x["name"] for x in record.get("series") or () if x.get("name")], "editions": [], "cycle": [],
            "summary": bool(record.get("summary")), "found": record.get("found")}


def bibliography_node(record: dict) -> dict:
    title = ". ".join(x for x in (" : ".join(x for x in (record.get("head"), record.get("sub")) if x), record.get("part")) if x)
    year = [record["year"]] if record.get("year") else []
    publisher = record.get("publisher") or ""
    edition = [] if record.get("reprint") else [(record.get("year"), similarity.norm(publisher))]
    return {**split_title(record.get("head") or "", record.get("sub") or "", record.get("part") or ""), "title": title,
            "ids": [], "held": set(), "authors": persons(natural(a) for a in record.get("author") or record.get("source") or ()),
            "named": "author" in record or "source" in record, "retold": "source" in record and "author" not in record,
            "source": [natural(a) for a in record.get("source", ())],
            "orig": list({booklists.bare(o): o for o in record.get("orig", ())}.values()), "years": year,
            "pages": [n for n in [page_count(record.get("pages") or "")] if n],
            "headings": [*record.get("gf", ()), *record.get("kw", ())], "genres": record.get("gf", []),
            "publisher": publisher, "series": record.get("series", []), "editions": edition,
            "cycle": [(similarity.norm(t), str(n)) for t, n in record.get("cycle", ()) if n],
            "summary": bool(record.get("summary")), "marks": record.get("marks", [])}


def joined(node: dict, known: list[dict]) -> dict:
    """A record of the portal together with those of the bibliography merged into it, whose fields are the better ones."""
    if not known:
        return node
    best = known[-1]
    told = any(STORY_HEADING.search(h) or PICTURES.search(h) for h in best["genres"])
    lists = {k: [x for n in (*known, node) for x in n[k]] for k in ("orig", "years", "pages", "series", "editions", "cycle")}
    lists["orig"] = list({booklists.bare(o): o for o in lists["orig"]}.values())
    return {**best, **lists, "ids": node["ids"], "held": node["held"], "summary": any(n["summary"] for n in (*known, node)),
            "found": node["found"], "named": best["named"] or node["named"],
            "retold": best["retold"] and not (node["named"] and writers_of(node, best["source"])),
            "authors": authors_of(node, best), "spellings": [*node["authors"], *best["authors"]],
            "headings": list(dict.fromkeys([*best["headings"], *(() if told else node["headings"])]))}


def authors_of(node: dict, best: dict) -> list[str]:
    """The portal names one author, the bibliography all, but sometimes also under other spellings."""
    if not node["named"] or not best["named"]:
        return (best if best["named"] else node)["authors"]
    first = writers_of(node, best["source"])
    return first if first and best["retold"] else persons([*first, *best["authors"]])


def writers_of(node: dict, source: list[str]) -> list[str]:
    """Without the author of the work the book retells."""
    return [a for a in node["authors"] if not any(same_person(a, s) for s in source)]


# --- which records are one book -------------------------------------------------------------------

PLAIN_LETTERS = str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "æ": "ae", "Æ": "Ae", "ß": "ss",
                               "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ı": "i"})


@functools.lru_cache(maxsize=None)
def name_parts(name: str) -> tuple[str, ...]:
    """The words of a name with the surname last, as holdings.same_name wants them."""
    found = [w for w in holdings.norm(re.sub(r"['’ʹ´`]\s*", "", name).translate(PLAIN_LETTERS)).split("-") if w not in ("", "jr", "ml", "sr", "st")]
    return tuple(holdings.stem(w) for w in found)


SHORT_NAMES = {"mike": "michael", "rick": "richard", "dick": "richard", "bob": "robert", "bill": "william", "wm": "william", "jim": "james",
               "joe": "joseph", "tony": "anthony", "dave": "david", "andy": "andrew", "nick": "nicholas", "chuck": "charles", "kate": "katherine",
               "liz": "elizabeth", "beth": "elizabeth", "pepa": "josef", "tonda": "antonin", "judith": "judita", "edith": "edita"}


def first_names_fit(a: str, b: str) -> bool:
    # Jevgenij and Evgenij, Catherine and Katherine, Hannah and Hana
    a, b = (re.sub(r"^ie", "e", holdings.spoken(SHORT_NAMES.get(x, x))).replace("c", "k").removesuffix("h") or x for x in (a, b))
    if min(len(a), len(b)) < 2:
        return a[:1] == b[:1]
    if a + "a" == b or b + "a" == a:  # Jan and Jana
        return False
    if a.startswith(b) or b.startswith(a):
        return True
    if (a[-1] == "a" and b[-1] not in "aeiy") or (b[-1] == "a" and a[-1] not in "aeiy"):  # Pavel and Pavla, but not Anne and Anna
        return False
    return a[0] == b[0] and difflib.SequenceMatcher(None, a, b).ratio() >= 0.65


@functools.lru_cache(maxsize=None)
def same_person(ours: str, theirs: str) -> bool:
    a, b = name_parts(ours), name_parts(theirs)
    if not a or not b:
        return False
    if sorted(a) == sorted(b) or min(len(a), len(b)) == 1 and set(a) & set(b):
        return True
    surname = any(holdings.same_name(a[-1], w) for w in b[1:] or b) or any(holdings.same_name(b[-1], w) for w in a[1:] or a)
    return surname and (len(a) == 1 or len(b) == 1 or first_names_fit(a[0], b[0]) or a[0] in b[:-1] and len(a[0]) > 1
                        or b[0] in a[:-1] and len(b[0]) > 1)


def persons(names) -> list[str]:
    """Each person once."""
    out = []
    for name in names:
        if not any(same_person(name, other) for other in out):
            out.append(name)
    return out


def writer(people: tuple[str, ...]) -> list[str]:
    """The surname and the initial of the first author, to look up what may be by one author."""
    parts = name_parts(people[0]) if people else ()
    return [f"{holdings.spoken(parts[-1])} {parts[0][:1]}"] if parts else []


@functools.lru_cache(maxsize=None)
def authors_agree(ours: tuple[str, ...], theirs: tuple[str, ...]) -> bool | None:
    """None when one of them names nobody."""
    return any(same_person(a, b) for a in ours for b in theirs) if ours and theirs else None


def one_print(a: dict, b: dict, apart: int = 3) -> bool:
    return bool(set(a["years"]) & set(b["years"])) and any(abs(p - q) <= apart for p in a["pages"] for q in b["pages"])


def alike(a: str, b: str) -> bool:
    """Two spellings of one title, but not two that differ in a number."""
    numbers = [re.findall(r"\d+|\b[ivxl]{2,}\b", t) for t in (a, b)]
    return a == b or (numbers[0] == numbers[1] and min(len(a), len(b)) >= 6
                      and difflib.SequenceMatcher(None, a, b).ratio() >= 0.9)


def other_originals(a: dict, b: dict) -> bool:
    """Both name their original title, and the titles have nothing in common."""
    ours, theirs = ([booklists.bare(o) for o in n["orig"]] for n in (a, b))
    return bool(ours and theirs) and not any(
        x in y or y in x or difflib.SequenceMatcher(None, x, y).ratio() >= 0.6 for x in ours for y in theirs)


class Books:
    """Records grouped into books, the certain matches first; what is doubtful is kept apart and noted."""

    def __init__(self, nodes: list[dict]):
        self.nodes, self.parent, self.doubts = nodes, list(range(len(nodes))), {}
        self.names, self.numbers, self.wholes, self.members, self.alone = [], [], [], [], []
        for i, n in enumerate(nodes):
            # Those named second in a catalogue are mostly translators.
            n["people"] = tuple(n["authors"]) if n["named"] else ()
            n["drawn"] = bool(PICTURES.search(" ; ".join(n["headings"])))
            self.members.append([i])
        self.name_volumes()
        self.complete_authors()
        for n in nodes:
            self.alone.append(set(n["people"]) if len(n["people"]) == 1 else set())  # who is named as the only author
            self.names.append({words(n["name"])} if n["name"] else set())
            self.numbers.append({n["number"]} if n["number"] is not None else set())
            self.wholes.append({words(f"{n['head']} {n['name']}")} if n["name"] else set())
        self.by_title()
        self.by_original()
        self.by_print()
        self.by_spelling()

    def of(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = i = self.parent[self.parent[i]]
        return i

    def doubt(self, a: int, b: int, why: str) -> None:
        self.doubts.setdefault((min(a, b), max(a, b)), why)

    def unite(self, a: int, b: int, other_titles: bool = False) -> bool:
        a, b = self.of(a), self.of(b)
        if a == b:
            return True
        names, numbers = (self.names[a], self.names[b]), (self.numbers[a], self.numbers[b])
        if authors_agree(tuple(sorted(self.alone[a])), tuple(sorted(self.alone[b]))) is False:
            self.doubt(a, b, "other authors")
            return False
        # A series and its volume can stand the other way round.
        if not other_titles and not self.wholes[a] & self.wholes[b]:
            if all(names) and not any(alike(x, y) for x in names[0] for y in names[1]):
                self.doubt(a, b, "volumes with other names")
                return False
            if all(numbers) and not numbers[0] & numbers[1] and not all(names):
                return False
        if len(self.members[a]) < len(self.members[b]):
            a, b = b, a
        self.parent[b] = a
        self.names[a] |= self.names[b]
        self.numbers[a] |= self.numbers[b]
        self.wholes[a] |= self.wholes[b]
        self.members[a] += self.members[b]
        self.alone[a] |= self.alone[b]
        return True

    def blocks(self, keys_of) -> list[list[int]]:
        found = collections.defaultdict(list)
        for i, n in enumerate(self.nodes):
            for key in keys_of(n):
                found[key, n["drawn"], n.get("retold", False)].append(i)
        return [found[k] for k in sorted(found) if len(found[k]) > 1]

    def by_author(self, block: list[int]) -> tuple[list[list[int]], list[int]]:
        """The records of each author in a block, and those that name nobody."""
        groups, nobody = [], []
        # A record with both the author and who retold the book comes last, so that it does not join the two.
        for i in sorted(block, key=lambda i: len(self.nodes[i]["people"]) > 1):
            n = self.nodes[i]
            if not n["people"]:
                nobody.append(i)
                continue
            homes = [g for who in reversed(n["people"]) for g in groups if authors_agree(self.nodes[g[0]]["people"], (who,))]
            home = next((g for g in homes if any(one_print(n, self.nodes[j]) for j in g)), homes[0] if homes else None)
            for other in homes:
                if other is not homes[0]:
                    self.doubt(homes[0][0], other[0], "one record names both authors")
            home.append(i) if home else groups.append([i])
        return groups, nobody

    def complete_authors(self) -> None:
        """Gives the records of a book by two authors that name only one of them the other one too. Most printings of such
        a book are also recorded with both; an original has many of its own besides those of its retelling."""
        for block in self.blocks(self.title_keys):
            nodes = [self.nodes[i] for i in block]
            several = sorted((n for n in nodes if len(n["people"]) > 1), key=lambda n: -len(n["held"]))
            for full in several:
                team = [n for n in several if all(authors_agree((who,), n["people"]) for who in full["people"])]
                found, whole = [], True
                for who in full["people"]:
                    single = [n for n in nodes if len(n["people"]) == 1 and same_person(n["people"][0], who)]
                    shared = [n for n in single if any(one_print(n, o) for o in team)]
                    whole &= 2 * sum(len(n["held"]) or 1 for n in shared) >= sum(len(n["held"]) or 1 for n in single)
                    found += single
                for n in found if whole else ():
                    n["spellings"] = [*n.get("spellings", n["authors"])]
                    n["authors"], n["people"] = full["authors"], full["people"]

    def turn_round(self) -> None:
        """"Hradba západu. 5, Dobrodružství kapitána Báthoryho" becomes volume "Hradba západu" of the series.

        The name of a series stands after several titles, and these are of different lengths.
        """
        heads, names = collections.defaultdict(dict), collections.defaultdict(set)
        for n in self.nodes:
            for who in writer(n["people"]) if n["name"] and not n["all"] else ():
                head, name = unnumbered(n["head"]), unnumbered(n["name"])
                names[who, head].add(name)
                if n["pages"]:
                    heads[who, name].setdefault(head, n["pages"][0])
        for n in self.nodes:
            for who in writer(n["people"]) if n["name"] and not n["all"] else ():
                head, name = unnumbered(n["head"]), unnumbered(n["name"])
                lengths = heads[who, name].values()
                if head != name and len(lengths) > len(names[who, head]) and max(lengths) - min(lengths) > 2:
                    n["head"], n["name"] = re.sub(r"[\s(]*\d+[\s).]*$", "", n["name"]), n["head"]

    def name_volumes(self) -> None:
        """In a series the subtitle is the name of a volume: "Dynastie Morlandů : levoboček" beside others with a number.

        One that stands under several titles of the author is the name of the series.
        """
        self.turn_round()
        heads = collections.defaultdict(set)
        for n in self.nodes:
            for name in writer(n["people"]):
                heads[name, unnumbered(n["sub"])].add(words(n["head"]))
        for block in self.blocks(lambda n: [] if n["all"] else [words(n["head"])]):
            for group in self.by_author(block)[0]:
                nodes = [self.nodes[i] for i in group]
                of_series = {words(n["sub"]) for n in nodes
                             if any(len(heads[name, unnumbered(n["sub"])]) > 1 for name in writer(n["people"]))}
                subs = {words(n["sub"]) for n in nodes if not PLAIN_SUBTITLE.search(n["sub"])} - of_series - {"", words(nodes[0]["head"])}
                numbered = len({n["number"] for n in nodes if n["number"] is not None}) > 1 or any(n["name"] for n in nodes)
                for n in nodes:
                    if not n["name"] and words(n["sub"]) in subs and (numbered or len(subs) > 1):
                        n["name"] = n["sub"]
                numbers = {n["number"] for n in nodes} - {None}
                second = sum(len(n["held"]) for n in nodes if n["number"] == 2)
                # A second volume can be as long as the first within a page or two, unless only a few libraries count it so.
                volume = len(numbers) > 1 or second * FEW > sum(len(n["held"]) for n in nodes if n["number"] is None)
                self.settle_numbers([n for n in nodes if not n["name"]], 1 if volume else 3)

    @staticmethod
    def settle_numbers(nodes: list[dict], apart: int) -> None:
        """Volumes of different lengths give their number to the records without one. Any other number is that of a
        publisher's series, and a record without it shows that the book needs none."""
        numbered, plain = [n for n in nodes if n["number"] is not None], [n for n in nodes if n["number"] is None]
        volumes = any(a["number"] != b["number"] and a["pages"] and b["pages"] and abs(a["pages"][0] - b["pages"][0]) > 3
                      for a in numbered for b in numbered)
        if volumes:
            for n in plain:
                numbers = {o["number"] for o in numbered if one_print(n, o)}
                if len(numbers) == 1:
                    n["number"] = numbers.pop()
        else:
            for n in numbered:
                if any(one_print(n, o, apart) for o in plain):
                    n["number"] = None

    @staticmethod
    def title_keys(n: dict) -> set[str]:
        head = words(n["head"])
        if n["all"]:
            return {"all " + n["all"]}
        if n["name"]:
            return {words(n["name"]), words(f"{n['head']} {n['name']}")} - {""}
        if n["number"] is not None:
            return {f"{head} #{n['number']}"}
        # Nothing is left of the title "Kniha", a word for a volume.
        return {head, words(f"{n['head']} {n['sub']}")} - {""} or {similarity.norm(n["head"])}

    def by_title(self) -> None:
        for block in self.blocks(self.title_keys):
            groups, nobody = self.by_author(block)
            for group in groups:
                firsts = []
                for i in group:
                    # Only the name of a volume can be all that two titles have in common.
                    home = next((j for j in firsts if words(self.nodes[j]["head"]) == words(self.nodes[i]["head"])
                                 or not other_originals(self.nodes[j], self.nodes[i])), None)
                    if home is None:
                        firsts.append(i)
                    else:
                        self.unite(home, i)
                for i in firsts[1:]:
                    self.doubt(firsts[0], i, "one title, other original titles")
            for at, i in enumerate(nobody):
                n = self.nodes[i]
                same = ([j for g in groups for j in g if authors_agree(tuple(n["authors"]), self.nodes[j]["people"])]
                        or [j for g in groups for j in g if one_print(n, self.nodes[j])
                            and words(n["head"]) == words(self.nodes[j]["head"])])
                if same:
                    self.unite(same[0], i)
                elif groups:
                    self.doubt(i, max(groups, key=len)[0], "one names no author")
                else:
                    for j in nobody[:at]:
                        if authors_agree(tuple(n["authors"]), tuple(self.nodes[j]["authors"])) is not False:
                            self.unite(j, i)
                            break
                    else:
                        if at:
                            self.doubt(nobody[0], i, "neither names an author")
        numbered = collections.defaultdict(list)
        for i, n in enumerate(self.nodes):
            if n["number"] is not None and not n["name"] and not n["all"]:
                numbered[words(n["head"])].append(i)
        for i, n in enumerate(self.nodes):
            if n["number"] is None and not n["name"] and not n["all"]:
                for j in numbered.get(words(n["head"]), ()):
                    if authors_agree(n["people"], self.nodes[j]["people"]) and (
                            self.nodes[j]["number"] == 1 or set(n["years"]) & set(self.nodes[j]["years"])):
                        self.doubt(self.of(i), self.of(j), "a volume or the whole")

    def titles(self, book: int) -> set[str]:
        return {words(self.nodes[i]["name"] or self.nodes[i]["head"]) for i in self.members[book]}

    def side_by_side(self, a: int, b: int) -> str | None:
        """Why two titles with one original title may still be two books."""
        ours, theirs = [self.nodes[i] for i in self.members[a]], [self.nodes[i] for i in self.members[b]]
        titles = self.titles(a), self.titles(b)
        if any(len(n["orig"]) > 1 for n in (*ours, *theirs)):
            return "a record names more than one original title"
        names = self.names[a], self.names[b]
        same_name = any(alike(x, y) for x in names[0] for y in names[1])
        if self.numbers[a] and self.numbers[b] and not self.numbers[a] & self.numbers[b] and not same_name:
            return "two numbers"
        if all(names) and not same_name and {words(n["head"]) for n in ours} & {words(n["head"]) for n in theirs}:
            return "volumes with other names"
        if any(alike(x, y) for x in titles[0] for y in titles[1]):
            return None
        if bool(self.numbers[a]) != bool(self.numbers[b]):
            return "one is a numbered volume"
        pairs = {frozenset((x, y)) for x in titles[0] for y in titles[1]}
        if pairs & self.in_one_volume:
            return "both titles stand in one volume"
        cycles = [{c for n in book for c in n["cycle"]} for book in (ours, theirs)]
        if {name for name, _ in cycles[0]} & {name for name, _ in cycles[1]} and not cycles[0] & cycles[1]:
            return "two volumes of one series"
        if any(x["publisher"] and similarity.norm(x["publisher"]) == similarity.norm(y["publisher"])
               and x["years"] and y["years"] and abs(x["years"][0] - y["years"][0]) <= NEW_TITLE_YEARS
               for x in ours for y in theirs):
            return "one publisher had both titles at once"
        return None

    def by_original(self) -> None:
        self.in_one_volume = set()
        for n in self.nodes:
            if n["all"]:
                titles = [words(t) for t in re.split(r"\s+[;/:]\s+|\.\s+", n["title"])]
                self.in_one_volume |= {frozenset((x, y)) for x in titles for y in titles if x and y and x != y}
        for block in self.blocks(lambda n: [] if n["all"] else {booklists.bare(o) for o in n["orig"]} - {""}):
            for group in self.by_author(block)[0]:
                for i in group[1:]:
                    a, b = self.of(group[0]), self.of(i)
                    if a == b:
                        continue
                    if self.names[a] and self.names[b] and len(self.nodes[i]["orig"]) > 1:
                        continue  # two volumes, each named with the original title of the series
                    if why := self.side_by_side(a, b):
                        self.doubt(a, b, why)
                    else:
                        self.unite(a, b, other_titles=True)

    def by_print(self) -> None:
        """One printing under two forms of its title: "Architekti světů. 2, Oči prázdnoty" and "Oči prázdnoty. 2, Architekti světů"."""
        found, titles = collections.defaultdict(list), collections.defaultdict(dict)
        for i, n in enumerate(self.nodes):
            title = frozenset(unnumbered(n["title"]).split("-")) - {""}
            for name in writer(n["people"]) if title and n["pages"] else ():
                titles[name].setdefault(title, n["pages"][0])
                for year in set(n["years"]):
                    found[name, year, n["drawn"], n.get("retold", False)].append((i, title))

        @functools.lru_cache(maxsize=None)
        def of_series(name: str, title: frozenset[str]) -> bool:
            longer = [(other - title, pages) for other, pages in titles[name].items() if title < other]
            return any(not x & y and abs(p - q) > 2 for at, (x, p) in enumerate(longer) for y, q in longer[at + 1:])

        for (name, *_), block in found.items():
            for at, (i, title) in enumerate(block):
                for j, other in block[at + 1:]:
                    if not (title <= other or other <= title) or not authors_agree(self.nodes[i]["people"], self.nodes[j]["people"]):
                        continue
                    a, b = self.of(i), self.of(j)
                    apart = min(abs(p - q) for p in self.nodes[i]["pages"] for q in self.nodes[j]["pages"])
                    if a == b or apart > (0 if title != other else 1 if bool(self.numbers[a]) != bool(self.numbers[b]) else 2):
                        continue
                    if title != other and (self.nodes[i]["all"] or self.nodes[j]["all"] or of_series(name, min(title, other, key=len))):
                        self.doubt(a, b, "a volume or the whole series")
                    elif self.numbers[a] and self.numbers[b] and not self.numbers[a] & self.numbers[b]:
                        self.doubt(a, b, "one printing with two numbers")
                    else:
                        self.unite(a, b, other_titles=title == other)

    def by_spelling(self) -> None:
        """Titles of one author that differ in a letter or two are only noted."""
        found = collections.defaultdict(set)
        for i, n in enumerate(self.nodes):
            if not n["all"]:
                for name in writer(n["people"]):
                    found[name, words(n["name"] or n["head"])[:3]].add(self.of(i))
        for block in found.values():
            books = sorted(block)
            for at, a in enumerate(books):
                for b in books[at + 1:]:
                    if any(x != y and alike(x, y) for x in self.titles(a) for y in self.titles(b)):
                        self.doubt(a, b, "nearly the same title")

    def groups(self) -> dict[int, list[dict]]:
        return {i: [self.nodes[m] for m in self.members[i]] for i in range(len(self.nodes)) if self.parent[i] == i}

    def doubtful(self) -> dict[tuple[int, int], str]:
        out = {}
        for (a, b), why in self.doubts.items():
            a, b = sorted((self.of(a), self.of(b)))
            if a != b:
                out.setdefault((a, b), why)
        return out

# --- the list -------------------------------------------------------------------------------------

LIST = ROOT / "book-library-list.jsonl"
SINCE, PAGES = 2000, 100
NOVEL = re.compile(r"román(?!t)|novel[ay]", re.I)
STORY, YOUNG = re.compile(r"příběh|próz", re.I), re.compile(r"pro (?:děti|mládež)|young adult|dívčí", re.I)
SOUND = re.compile(r"audiokni|mluvené slovo|zvukov", re.I)
# A book about novels has them among its keywords.
ABOUT_BOOKS = re.compile(r"^(?:studie|monografie|kolektivní monografie|literárněvědné|učebnice|příručky|interpretace|rozbory|eseje"
                         r"|sborníky|bibliografie|slovníky|katalogy|přehledy|metodické|populárně-naučné|naučné|informační"
                         r"|literatura faktu|čtenářské deníky|rozhovory)", re.I)
# Series of thin booklets sold at newsstands, found by looking through the names in the data. Series of ordinary
# paperbacks, as those of Harlequin, are not here.
BOOKLETS = re.compile(
    r"^\W*(?:(?:knihovnička )?večer[yů] pod lampou|kvpl|(?:knihovnička )?rodokaps|kr\b|\dx (?:výběr )?western|g\.\s?f\.? ?unger|(?:pohotovost|ordinace|primář)\b"
    r"|dr\.? (?:norden|stefan frank)|doktor (?:norden|winter)|chirurg barbara|dětská sestra angelika|na stopě hrůzy|kabinet hrůzy"
    r"|western[- ](?:bestseller|star)|colorado western|texas[- ]marshal|jack slade|dostavník|dobrodružný weekend|zlatá růže"
    r"|silvia\b|veronika \(moba|sissi\b|vampýra\b|šlechtické romance|zámeck[éý] (?:lásky|román)|s knížecí korunkou|na výsluní"
    r"|pouta lásky|mateřská láska|(?:růžová|modrá) řada|hedwiga courths|frieda birkner|inspektor martin rust|g-man jerry)", re.I)
BOOKLET_PAGES = 100
README = {"_readme": "Every Czech novel at least one library on Knihovny.cz holds, the most widely held first. `k` key made of title "
                     "and author, `t` title, `o` original title, `a` author, `y` years of the editions, `p` pages, `g` genre "
                     "headings, `r` record ids on Knihovny.cz, `n` libraries, `e` editions in the Czech National Bibliography, "
                     "`l` lists of book-lists.json it is on, `s` 0 when neither source has a summary, `on` shelf (on the page or read "
                     "before) or wider (among the candidates of tools/screen.py), `out` why it does not come onto the page, `maybe` "
                     "the first record id of books that may be the same one. A field that is missing is unknown or empty. "
                     "A book with `out` has only t, a, y, p, n and one of its record ids. "
                     "Written by tools/library-list.py merge.", "schema": 1}


def common(values) -> list:
    return [v for v, _ in collections.Counter(values).most_common()]


def is_novel(nodes: list[dict], pages: int | None) -> bool:
    headings = [h for n in nodes for h in n["headings"]]
    genres = [h for n in nodes for h in n.get("genres", ())]
    if any(NOVEL.search(h) for h in genres):
        return True
    if any(map(ABOUT_BOOKS.search, headings)):
        return False
    if any(n.get("found") == "novel" for n in nodes) or any(NOVEL.search(h) for h in headings):
        return True
    text = " ; ".join(headings)
    return bool(STORY.search(text) and YOUNG.search(text) and (pages or 0) >= screen.CHILDRENS_NOVEL_PAGES)


def left_out(nodes: list[dict]) -> str | None:
    """Why a book does not come onto the page. A value nobody gives leaves nothing out."""
    years, pages = [y for n in nodes for y in n["years"]], [p for n in nodes for p in n["pages"]]
    headings = " ; ".join(h for n in nodes for h in n["headings"])
    if all(n["drawn"] for n in nodes):
        return "pictures"
    if not pages and SOUND.search(headings):
        return "no printed text"
    if not is_novel(nodes, max(pages, default=None)):
        return "no novel"
    booklets = [any(map(BOOKLETS.search, n["series"])) for n in nodes]
    if any(booklets) and all(b or max(n["pages"], default=0) < BOOKLET_PAGES for b, n in zip(booklets, nodes)):
        return "booklet"
    if years and max(years) < SINCE:
        return f"no edition since {SINCE}"
    if pages and max(pages) < PAGES:
        return f"under {PAGES} pages"
    return None


class Known:
    """Books to look up by title and author; unlike screen.Decided it tells Chris Ryan from Anthony Ryan."""

    def __init__(self):
        self.writers = collections.defaultdict(set)

    def note(self, title: str | None, author: str | None) -> None:
        for name in screen.title_names(title):
            self.writers[name].update(series.natural(author))

    def has(self, title: str, author: str) -> str | None:
        """The author under whom the title is known."""
        return next((other for other in sorted(self.writers.get(screen.flat(screen.fold(title)), ())) if same_person(author, other)), None)


def marked(groups: dict[int, list[dict]], names: dict[int, list[tuple[str, str]]], known: tuple) -> dict[int, set[str]]:
    """The marks each book has by its record ids and by its titles. A retelling or a namesake can have them too, so of
    several books the one whose authors fit best has the mark."""
    shelf, known_ids, wider = known
    fits = collections.defaultdict(dict)
    for i, group in groups.items():
        people, authors = {a for n in group for a in people_of(n)}, main_authors(group)

        def fit(writers: list[str]) -> int:
            if any(same_person(a, b) for a in people for b in writers):
                return 3 if all(authors_agree((a,), tuple(writers)) for a in authors) else 2
            return int(any(holdings.same_name(x, y) for a in people for b in writers for x in name_parts(a)[-1:] for y in name_parts(b)))

        for entry in {known_ids[r] for n in group for r in n["ids"] if r in known_ids}:
            fits[entry][i] = fit(series.natural(entry[2]))
        for mark, books in (("shelf", shelf), ("wider", wider)):
            for title, author in names[i]:
                if other := books.has(title, author):
                    title = screen.flat(screen.fold(title))
                    fits[mark, title, other][i] = fit(list(books.writers[title]))
    marks = collections.defaultdict(set)
    for (mark, _, _), books in fits.items():
        for i, fit in books.items():
            if fit == max(books.values()):
                marks[i].add(mark)
    return marks


def people_of(node: dict) -> set[str]:
    source = () if node.get("retold") else node.get("source", ())
    return {a for a in (*node["authors"], *node.get("spellings", ())) if not any(same_person(a, s) for s in source)} or {*node["authors"]}


def known_books() -> tuple[Known, dict[str, tuple[str, str, str]], Known]:
    """The shelf with the books read before, record ids with (mark, key, author), and the candidates; no reject counts."""
    shelf, wider, ids, writers = Known(), Known(), {}, {}
    for book in similarity.cache_books():
        writers[book["key"]] = book.get("author") or ""
        for title in (book.get("czTitle"), book.get("title"), *(book.get("czTitleAliases") or ())):
            shelf.note(title, book.get("author"))
    for book in screen.readlog.rows(withdrawn=True):
        shelf.note(book["title"], book["author"])
    candidates = {c["id"]: c for c in screen.candidates()}
    for c in candidates.values():
        wider.note(c["title"], c["author"])
    for row in screen.jsonl(screen.POPULARITY):
        if row["k"] in candidates:
            ids |= dict.fromkeys(row.get("r", ()), ("wider", row["k"], candidates[row["k"]]["author"] or ""))
    for key, entry in holdings.load().items():
        ids |= dict.fromkeys(entry.get("r", ()), ("shelf", key, writers.get(key, "")))
    return shelf, ids, wider


def title_of(nodes: list[dict]) -> str:
    n = max(nodes, key=lambda n: (len(n["held"]), n["years"][-1:] or [0]))
    if n["all"]:
        return n["title"].strip(" /.,")
    number, held = n["number"], collections.Counter()
    for o in nodes:
        held[o["number"]] += 0 if o["name"] else len(o["held"])
    # Its volumes stand here together with the whole, or the first volume is the book.
    if number and not n["name"] and held[None] and (len(held) > 2 or number == 1 and held[None] > held[1]):
        number = None
    title = n["head"] + (f" {number}" if number is not None else "")
    return f"{title}: {n['name']}" if n["name"] else title


def main_authors(nodes: list[dict]) -> list[str]:
    """The authors most libraries name: a single record can add who retold the book."""
    named = [n for n in nodes if n["named"] and n["authors"]] or nodes[:1]
    held = collections.Counter()
    for n in named:
        held[frozenset(name_parts(a)[-1:] for a in n["authors"])] += len(n["held"])
    return max(named, key=lambda n: held[frozenset(name_parts(a)[-1:] for a in n["authors"])])["authors"]


def usual_names(authors: list[str], nodes: list[dict]) -> list[str]:
    """Each author as most records spell them: Jo Nesbø, not Jo Nesbo or Jo."""
    spelled = collections.Counter(a for n in nodes for a in n.get("spellings", n["authors"]))
    return persons(max((s for s in spelled if same_person(s, a)), default=a,
                       key=lambda s: (len(name_parts(s)) > 1, spelled[s], sum(not c.isascii() for c in s), s)) for a in authors)


def titles_of(node: dict, alone: bool) -> list[str]:
    """Under which titles the book may be known; a later volume has the title of the series only when it is `alone`."""
    if node["all"]:
        return [node["title"]]
    if node["name"]:
        return [node["name"], f"{node['head']} {node['name']}"]
    titles = [node["head"] if node["number"] is None else f"{node['head']} {node['number']}"]
    if node["sub"]:
        titles.append(f"{node['head']}: {node['sub']}")
    if node["number"] == 1 or node["number"] and alone:
        titles.append(node["head"])
    return titles


def nodes_of(portal: dict[str, dict], records: list[dict]) -> list[dict]:
    """The records of the portal, each with those of the bibliography merged into it, then the rest of the bibliography."""
    by_number = {r["doc"]: r for r in records if "doc" in r}
    nodes, used = [], set()
    for record in portal.values():
        own = sorted(national_numbers(record) & by_number.keys())
        used.update(own)
        nodes.append(joined(portal_node(record), [bibliography_node(by_number[n]) for n in own]))
    return nodes + [bibliography_node(r) for r in records if r.get("doc") not in used]


def held_groups(books: Books, codes: list[str]) -> dict[int, list[dict]]:
    return {i: group for i, group in books.groups().items() if any(n["held"] & set(codes) for n in group)}


def names_of(nodes: list[dict], groups: dict[int, list[dict]]) -> dict[int, list[tuple[str, str]]]:
    """The titles with the authors each book may be known under."""
    others = collections.defaultdict(list)
    for n in nodes:
        for who in writer(n["people"]) if n["number"] in (None, 1) and not n["name"] else ():
            others[who, words(n["head"])].append(n)

    def alone(n: dict) -> bool:
        """No first volume is known, and a record without a number can be this one."""
        return all(o["number"] is None and set(o["years"]) & set(n["years"])
                   for who in writer(n["people"]) for o in others[who, words(n["head"])])

    printed = {words(t) for group in groups.values() for n in group if not n["drawn"] for t in (n["head"], n["name"])}
    # A comic made of a novel is not the novel.
    return {i: [(t, a) for t, a in {(t, a) for n in group for t in titles_of(n, alone(n)) for a in people_of(n)}
                if not only_drawn(group) or words(t) not in printed] for i, group in groups.items()}


def only_drawn(nodes: list[dict]) -> bool:
    return all(n["drawn"] for n in nodes)


def build(portal: dict[str, dict], records: list[dict], codes: list[str], known=None, lists=None) -> tuple[list[dict], list[dict]]:
    """The lines of the list, and the doubtful pairs."""
    nodes = nodes_of(portal, records)
    books = Books(nodes)
    rows, groups = {}, held_groups(books, codes)
    names = names_of(nodes, groups)
    marks_of = marked(groups, names, known or known_books())
    for i, group in groups.items():
        held = set().union(*(n["held"] for n in group)) & set(codes)
        group.sort(key=lambda n: -len(n["held"]))
        authors = main_authors(group)
        title, author = title_of(group), ", ".join(usual_names(authors, group))
        ids = [r for n in group for r in n["ids"]]
        on = next((mark for mark in ("shelf", "wider") if mark in marks_of[i]), None)
        pages = [p for n in group for p in n["pages"]]
        editions = {e for n in group for e in n["editions"]}
        genres = common(h for n in group for h in (n.get("genres") or n["headings"]) if NOVEL.search(h) or STORY.search(h)
                        or YOUNG.search(h))
        rows[i] = {k: v for k, v in {
            "k": similarity.workkey(title, author), "t": title, "o": next(iter(common(o for n in group for o in n["orig"])), None),
            "a": author, "y": sorted({y for n in group for y in n["years"]}), "p": round(statistics.median(pages)) if pages else None,
            "g": genres[:5], "r": ids, "n": len(held), "e": len(editions), "l": (lists or {}).get(i),
            "s": None if any(n["summary"] for n in group) else 0, "on": on, "out": None if on else left_out(group),
        }.items() if v or k == "s" and v == 0}
    if lists is None:
        found = {i: {"title": r.get("o"), "czTitle": r["t"], "author": r.get("a")} for i, r in rows.items() if not only_drawn(groups[i])}
        for i, places in booklists.find(booklists.load(), found)[0].items():
            rows[i]["l"] = sorted({p["list"] for p in places})
    pairs = []
    for (a, b), why in books.doubtful().items():
        if a in rows and b in rows:
            pairs.append({"why": why, "books": [{k: rows[x].get(k) for k in ("t", "o", "a", "y", "r", "n")} for x in (a, b)]})
            rows[a].setdefault("maybe", []).append(rows[b]["r"][0])
            rows[b].setdefault("maybe", []).append(rows[a]["r"][0])
    return sorted(rows.values(), key=lambda r: (-r["n"], r["k"], r["r"][0])), pairs


def lines_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


LEFT_OUT_FIELDS = ("t", "a", "y", "p", "r", "n", "out")


def shortened(row: dict) -> dict:
    """A book that does not come onto the page takes less room: the file stays under 20 MB."""
    return {**{k: row[k] for k in LEFT_OUT_FIELDS if k in row}, "r": row["r"][:1]} if "out" in row else row


def merge(raw: Path) -> None:
    rows, pairs = build(asked(raw), lines_of(raw / "bibliography.jsonl"), holdings.library_codes())
    write(LIST, "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in [README, *map(shortened, rows)]))
    write(raw / "doubtful.jsonl", "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in pairs))
    print(f"{len(rows)} books, {len(pairs)} doubtful pairs; {LIST.stat().st_size / 1e6:.1f} MB")


# --- the libraries a lookup missed ----------------------------------------------------------------

def flat(title: str) -> str:
    return screen.flat(screen.fold(title))


def series_names(groups: dict[int, list[dict]]) -> set[tuple[str, str]]:
    """Names that stand with different volumes, each with its writer. Catalogues write series and volume either way round."""
    seen = collections.defaultdict(lambda: collections.defaultdict(lambda: (set(), set())))
    for i, group in groups.items():
        for n in group:
            for who in writer(n["people"]) if n["name"] and not n["all"] else ():
                for title, other in ((n["head"], n["name"]), (n["name"], n["head"])):
                    for spelling in {words(title), unnumbered(title)}:
                        others, numbers = seen[who, spelling][i]
                        others.add(unnumbered(other))
                        numbers.update({n["number"]} - {None})
    return {name for name, books in seen.items()
            if any(a[0].isdisjoint(b[0]) or a[1] and b[1] and a[1].isdisjoint(b[1]) for a, b in itertools.combinations(books.values(), 2))}


def people_in(author: str) -> tuple[str, ...]:
    """Some books pretend that their author only translated them, so that is how ours names the author."""
    return tuple(series.natural(author) or series.natural(re.sub(r".*přeložila? ", "", author)))


def own_names(row: dict, group: list[dict], names: list[tuple[str, str]], of_series: set[tuple[str, str]]) -> dict[str, list[str]]:
    """The titles that mean this book and no other volume or comic, each with its authors."""
    authors = tuple(series.natural(row.get("a", "")))
    writers = {who for n in group for who in writer(n["people"])}
    if not writers or only_drawn(group) or all(PICTURES.search(n["title"]) for n in group):
        return {}
    found = collections.defaultdict(list)
    for title, author in names:
        if authors_agree((author,), authors) and (flat(title) == flat(row["t"])
                                                  or not any((who, words(title)) in of_series for who in writers)):
            found[flat(title)].append(author)
            if " : " in title:
                found[flat(title.split(" : ")[0])].append(author)
    return found


COLLECTION = re.compile(r"\b(?:a|i) (?:jin[éý]|další|ostatní)\b|\bvýbor\b|\b(?:povíd|pohád)(?:ky|ek)\b", re.I)


def same_title(node: dict, titles: set[str]) -> bool:
    """Is this record of a matched row the book by its own title? A row can have another volume or another book among its records."""
    own = {flat(t) for t in (*titles_of(node, False), node["title"])}
    if own & titles or node["all"]:
        return bool(own & titles)
    everything = set(words(node["title"]).split("-"))
    numbers = set() if node["name"] else {w for w in everything if re.fullmatch(r"\d\d?", w)} - {"1"}
    return any(everything >= set(words(t).split("-")) >= numbers
               or any(alike(o, t) or t.endswith("-" + o) or t.startswith(o + "-aneb-") for o in own) for t in titles)


def later_part(node: dict, titles: list[str], group: list[dict], place: int | None) -> bool:
    """Is this record only a later part of the book? Its number can also be the place of the whole book in a series."""
    number, ours = node["number"] or 1, {flat(t) for t in titles}
    if number == 1 or node["name"] and unnumbered(node["head"]) or node["all"] or flat(node["title"]) in ours:
        return False
    if any(str(number) in re.findall(r"\d+", t) or series.part_number({"part": t}) == number for t in titles):
        return False
    if any(re.fullmatch(re.escape(flat(node["head"])) + "-[a-z]+", t) for t in ours):
        return False  # "Bylo nás 5" is "Bylo nás pět"
    in_series = number == place or any(n["number"] == number and flat(n["name"]) in ours and unnumbered(n["head"])
                    or str(number) in {c for _, c in n["cycle"]} for n in group)
    return not in_series or bool(re.search(r"\d/[2-9]\b", node["title"]))


def records_of(titles: list[str], group: list[dict], place: int | None = None) -> tuple[list[str], list[str]]:
    """The records of a matched row that are the book: by their title, or by the original title of those that are; and the others.

    place: the number of the book in its series, where it is known."""
    ours, whole = {flat(t) for t in titles}, [n for n in group if not later_part(n, titles, group, place)]
    originals = {booklists.bare(o) for o in (*titles, *(o for n in whole if same_title(n, ours) for o in n["orig"]))}
    translated = {flat(t) for n in whole if not n["all"] and not COLLECTION.search(n["title"])
                  and originals & {booklists.bare(o) for o in n["orig"]} for t in titles_of(n, False)}
    fit, other = [], []
    for n in group:
        own = n in whole and (same_title(n, ours) or translated & {flat(t) for t in titles_of(n, False)})
        (fit if own else other).extend(n["ids"])
    return fit, other


class Entries:
    """The entries of one data file, found by title and author; `books` has the titles and the author of each key."""

    def __init__(self, entries: dict[str, dict], books: dict[str, tuple[list[str], str]], places: dict[str, int] | None = None):
        self.entries, self.books, self.places = entries, books, places or {}
        self.by_title, self.by_record = collections.defaultdict(set), collections.defaultdict(set)
        for key in entries.keys() & books.keys():
            for title in books[key][0]:
                self.by_title[flat(title)].add(key)
            for record in entries[key].get("r", ()):
                self.by_record[record].add(key)

    def fitting(self, row: dict, names: dict[str, list[str]]) -> set[str]:
        """Those of the title and the author; of several the ones that have a record of the row already."""
        authors = tuple(series.natural(row.get("a", "")))
        fit = set()
        for title, people in names.items():
            for key in self.by_title.get(title, ()):
                ours = people_in(self.books[key][1])
                if authors_agree(ours, authors) and authors_agree(ours, tuple(people)):
                    fit.add(key)
        return fit & self.linked(row) or fit

    def linked(self, row: dict) -> set[str]:
        return {key for record in row["r"] for key in self.by_record.get(record, ())}


def with_records(entry: dict, records: list[dict], codes: list[str], day: str) -> dict:
    """The entry with the records it lacks as further editions; nothing of it goes away."""
    known = set(entry.get("r", ()))
    missing = [r for r in records if known.isdisjoint((r["id"], *r.get("dedupIds", ())))]
    if not missing:
        return entry
    editions = holdings.all_editions(entry, holdings.matched(missing, codes))
    return {**editions, **{k: v for k, v in entry.items() if k not in editions and k != "miss"},
            **({"at": day} if "miss" in entry else {})}


def assign(rows: list[dict], names: list[dict[str, list[str]]], files: list[Entries]) -> tuple[list[dict[str, list[dict]]], list[tuple[dict, str]]]:
    """For each file the rows of each book in it, and the rows left undecided with the reason."""
    found, undecided = [], {}
    fits = [[entries.fitting(row, own) for row, own in zip(rows, names, strict=True)] for entries in files]
    for entries, fit in zip(files, fits, strict=True):
        taken = collections.defaultdict(list)
        for n, keys in enumerate(fit):
            if len(keys) == 1:
                taken[next(iter(keys))].append(rows[n])
            elif keys:
                undecided[n] = "fits " + ", ".join(sorted(keys))
        for key, own in taken.items():
            # Beside a book without a number a first volume is a part of it, or a comic in parts.
            titles = {flat(t) for t in entries.books[key][0]}
            if any(flat(r["t"]) in titles for r in own):
                parts = [r for r in own if flat(r["t"]) in {f"{t}-1" for t in titles}]
                taken[key] = [r for r in own if r not in parts]
                undecided |= {n: f"the first volume of {key}?" for n, r in enumerate(rows) if r in parts}
        found.append(taken)
    for n, row in enumerate(rows):
        if not any(fit[n] for fit in fits):
            linked = sorted({key for entries in files for key in entries.linked(row)})
            undecided[n] = ("no author" if not row.get("a") else
                            f"another title or author than {', '.join(linked)}" if linked else "no book of this title and author")
    return found, [(rows[n], why) for n, why in sorted(undecided.items())]


def popularity_entries(works: dict[str, dict]) -> Entries:
    rows = {r["k"]: r for r in screen.jsonl(screen.POPULARITY)}
    return Entries(rows, {k: ([works[k]["t"]], works[k]["a"]) for k in rows if k in works})


def shelf_entries() -> Entries:
    cache = json.loads(holdings.CACHE.read_text(encoding="utf-8"))["books"]
    places = {b["key"]: int(place[1]) for b in cache if (place := re.search(r"#(\d+)$", b.get("series") or ""))}
    return Entries(holdings.load(), {b["key"]: (holdings.in_any_language(b)["titles"], b["author"]) for b in holdings.shelf()}, places)


def completed(entries: Entries, taken: dict[str, list[dict]], group_of: dict[str, list[dict]], portal: dict[str, dict], codes: list[str],
              day: str) -> tuple[dict[str, dict], list[tuple[str, str]]]:
    """The entries that change, and the records of matched rows that are perhaps another book, each with the key."""
    out, others = {}, []
    for key, rows in taken.items():
        records = []
        for row in rows:
            fit, other = records_of(entries.books[key][0], group_of[row["r"][0]], entries.places.get(key))
            records += [portal[r] for r in fit]
            others += [(key, r) for r in other if r not in entries.entries[key].get("r", ())]
        entry = with_records(entries.entries[key], records, codes, day)
        if entry is not entries.entries[key]:
            out[key] = entry
    return out, others


def complete(raw: Path) -> None:
    portal, codes = asked(raw), holdings.library_codes()
    nodes = nodes_of(portal, lines_of(raw / "bibliography.jsonl"))
    groups = held_groups(Books(nodes), codes)
    names, of_series = names_of(nodes, groups), series_names(groups)
    number_of = {r: i for i, group in groups.items() for n in group for r in n["ids"]}
    rows = [r for r in screen.jsonl(LIST) if "on" in r]
    own = [own_names(r, groups[i], names[i], of_series) for r in rows for i in [number_of[r["r"][0]]]]
    group_of = {r: groups[i] for r, i in number_of.items()}
    day = datetime.date.fromtimestamp(min(p.stat().st_mtime for p in (raw / "asked").glob("*.json"))).isoformat()
    works = screen.ai_rank.load_works()
    with holdings.only_lookup():
        shelf, wider = shelf_entries(), popularity_entries(works)
        (on_shelf, among_wider), undecided = assign(rows, own, [shelf, wider])
        new_shelf, others = completed(shelf, on_shelf, group_of, portal, codes, day)
        new_wider, more = completed(wider, among_wider, group_of, portal, codes, day)
        new_wider = {k: {"k": k, "n": len(holdings.held_by(e, codes)), **{f: v for f, v in e.items() if f not in ("k", "n")}}
                     for k, e in new_wider.items()}
        if new_shelf:
            holdings.save(shelf.entries | new_shelf)
        if new_wider:
            screen.save_popularity(wider.entries | new_wider)
    for row, why in undecided:
        print(f"undecided: {row['t']} / {row.get('a', '?')} ({row['n']}, {row['r'][0]}): {why}")
    for key, record in others + more:
        print(f"not taken: {portal[record]['title']} ({record}): perhaps another book than {key}")
    for name, before, after in ((holdings.HOLDINGS.name, shelf.entries, new_shelf), (screen.POPULARITY, wider.entries, new_wider)):
        gains = [len(holdings.held_by(e, codes)) - len(holdings.held_by({"h": (), **before[k]}, codes)) for k, e in after.items()]
        print(f"{name}: {len(after)} books got editions, {sum(g > 0 for g in gains)} of them libraries, "
              f"{sum(g >= 20 for g in gains)} of them 20 or more")
    print(f"{len(undecided)} rows left undecided, {len(others + more)} records not taken")


# --- the numbers -----------------------------------------------------------------------------------

STEP, TOKENS = 5000, 600  # books in one step of the plan; tokens a book when no trial is on record
HELD_BY = (1, 2, 3, 5, 10, 20)


def tokens_per_book() -> tuple[int, str]:
    trial = [r for r in screen.jsonl(screen.RUNS) if r["step"] == "trial, 120 final"]
    if not trial:
        return TOKENS, "an estimate"
    return round(sum(r["tokens"] for r in trial) / sum(r["books"] for r in trial)), "from the trial"


def report() -> None:
    rows = screen.jsonl(LIST)
    novels = [r for r in rows if r.get("out") != "no novel"]
    new = [r for r in novels if "on" not in r]
    left = [r for r in new if "out" not in r]
    print(f"{len(novels)} novels in the libraries, {sum(r.get('on') == 'shelf' for r in rows)} of them on the page or read, "
          f"{sum(r.get('on') == 'wider' for r in rows)} among the candidates; {len(new)} are neither")
    for reason, count in collections.Counter(r["out"] for r in rows if "out" in r).most_common():
        print(f"  left out, {reason}: {count}")
    print(f"{len(left)} books remain; held by at least " + ", ".join(f"{n}: {sum(r['n'] >= n for r in left)}" for n in HELD_BY))
    print(f"  without a summary in either source: {sum(r.get('s') == 0 for r in left)}")
    print(f"  perhaps the same as another one: {sum('maybe' in r for r in left)}")
    each, source = tokens_per_book()
    print(f"  {-(-len(left) // STEP)} steps of {STEP}, {len(left) * each / 1e6:.1f} million tokens at {each} a book, {source}")
    entries = holdings.load()
    codes = holdings.library_codes()
    by_id = {i: r for r in rows for i in r["r"]}
    print("libraries here and in book-holdings.json:")
    pairs = [(by_id[e["r"][0]], len(holdings.held_by(e, codes)), key) for key, e in sorted(entries.items())
             if e.get("r") and e["r"][0] in by_id]
    for row, count, key in pairs[::max(1, len(pairs) // 20)][:20]:
        print(f"  {row['n']:3} {count:3}  {key}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=("ask", "status", "bibliography", "merge", "report", "complete"))
    ap.add_argument("--raw", type=Path, required=True, help="the folder of the raw answers, outside the repository")
    ap.add_argument("--minutes", type=float, default=300)
    args = ap.parse_args()
    if args.raw.resolve().is_relative_to(ROOT):
        ap.error("--raw must stand outside the repository")
    if args.command == "status":
        status(args.raw)
    elif args.command == "bibliography":
        bibliography(args.raw)
    elif args.command == "merge":
        merge(args.raw)
    elif args.command == "report":
        report()
    else:
        try:
            if args.command == "complete":
                complete(args.raw)
                return 0
            with holdings.only_lookup():
                print("all slices are read" if ask(args.raw, args.minutes) else "stopped for now; start it again to go on")
        except (holdings.LookupFailed, holdings.LookupRunning) as err:
            print(f"library-list: {err}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
