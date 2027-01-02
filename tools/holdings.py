"""Which library connected to Knihovny.cz holds which book on the shelf.

    python tools/holdings.py libraries            # book-libraries.json from the portal's own list
    python tools/holdings.py run [--minutes 300] [--limit N] [--stale 25]
    python tools/holdings.py due [--stale 25]     # only the number of books a run would take now
    python tools/holdings.py estimate [--stale 25]  # the same in words, with the time it takes
    python tools/holdings.py merge FILE           # take the entries of FILE that are newer than ours
    python tools/holdings.py status               # what is looked up, and what has no entry yet
    python tools/holdings.py report               # against the print copies verified in book-cache.json

`run` takes the books without an entry first, then those whose title or author changed on the shelf,
then those not found in print again, then refreshes the libraries of known editions, the last two
only where the entry is at least --stale days old. A known edition without "y" is refreshed at any
age. It saves after every step, so it can be stopped and started again.

book-holdings.json has one line per book. A match is {"r": [record id per edition], "h": [bitset
per edition, in the order of r], "at": date}; bit i (byte i // 8, value 1 << i % 8) is library i of
book-libraries.json, which is why that file is only ever appended to. A book without a sure match
is {"miss": "none" | "unsure", "at": date}. A book not looked up yet has no entry.
"y" and "m" have one item per edition too, in the order of r: the year it came out or null, and
those of the records merged into it that belong to the two home libraries.
"e" is the record id of the e-book that libraries lend through Palmknihy. A book found only as that
has empty "r" and "h"; where it is unsure in print, "e" stands beside "miss".
"q" is a hash of the titles and the author the book was looked up with.
"""
from __future__ import annotations

import argparse
import base64
import collections
import contextlib
import datetime
import difflib
import hashlib
import html
import http.client
import json
import os
import re
import socket
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from similarity import norm  # noqa: E402

LIBRARIES, HOLDINGS, CACHE = ROOT / "book-libraries.json", ROOT / "book-holdings.json", ROOT / "book-cache.json"

SITE = "https://www.knihovny.cz"
UA = {"User-Agent": "CoCistDal/1.0 (library holdings lookup)"}
# robots.txt asks for Crawl-delay: 30. Go faster only if the operator agrees.
PACE = 30
ANSWER = 7  # seconds an answer takes, for estimates
RETRY_WAITS = (30, 120, 600)

BATCH = 48         # books in one search
SEARCH_MAX = 100   # the most records the interface returns for one search
REFRESH_IDS = 100  # editions in one refresh request; 98 were answered in full
# With ~ the portal takes any of the two.
PRINTED_OR_EBOOK = (("filter[]", '~record_format_facet_mv:"0/BOOKS/"'),
                    ("filter[]", '~record_format_facet_mv:"0/EBOOK/"'))
# The records do not show their language, but a search can be limited to one.
CZECH = ("filter[]", 'language:"Czech"')
# Some libraries leave it out. The portal answers 500 to a filter with brackets, so this takes a search of its own.
NO_LANGUAGE = ("filter[]", "-language:[* TO *]")
EDITION_FIELDS = ("id", "dedupIds", "publicationDates")
FIELDS = (*EDITION_FIELDS, "title", "authors", "formats")


class LookupFailed(Exception):
    """The portal does not answer."""


class Refused(LookupFailed):
    """The portal answers other questions, but not this one: some records make it fail with a 500."""


class LookupRunning(Exception):
    """Another lookup is going on on this computer."""


LOCK_PORT = 28457


@contextlib.contextmanager
def only_lookup():
    """One lookup at a time on this computer, as the pace of the portal holds for all of them together.

    A port and not a file: it holds between clones and Windows accounts, and goes when its process ends.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as lock:
        try:
            lock.bind(("127.0.0.1", LOCK_PORT))
        except OSError as err:
            raise LookupRunning("another lookup is running on this computer; only one may ask Knihovny.cz") from err
        yield


_last_request = 0.0


def fetch(path: str, params: list[tuple[str, str]]) -> str:
    """The answer to one request, after waiting for its turn."""
    global _last_request
    url = SITE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    for attempt, retry_wait in enumerate((*RETRY_WAITS, None)):
        time.sleep(max(0.0, _last_request + PACE - time.monotonic()))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as answer:
                return answer.read().decode("utf-8")
        except (OSError, http.client.HTTPException) as err:
            code = getattr(err, "code", None)
            if code in (400, 404, 414) or code == 500 and attempt:
                raise Refused(f"{path}: {err}") from err
            if retry_wait is None:
                raise LookupFailed(f"{path}: {err}") from err
            print(f"  {path}: {err}; again in {retry_wait} s", file=sys.stderr, flush=True)
        finally:
            _last_request = time.monotonic()
        time.sleep(retry_wait)
    raise AssertionError("unreachable")


def records(path: str, params: list[tuple[str, str]], get=fetch) -> tuple[list[dict], int]:
    answer = json.loads(get(path, params))
    if answer.get("status") != "OK":
        raise LookupFailed(f"{path}: {answer.get('statusMessage') or answer.get('status')}")
    return answer.get("records", []), answer.get("resultCount", 0)


def fields(names) -> list[tuple[str, str]]:
    return [("field[]", name) for name in names]


# --- matching ---------------------------------------------------------------------------------

NOT_A_NAME = {"jr", "ml", "st", "ed", "eds", "editor", "al", "et", "kol", "kolektiv", "ii", "script", "art",
              "de", "del", "der", "di", "da", "du", "dos", "la", "le", "el", "van", "von", "ten", "ibn"}


def stem(name: str) -> str:
    """hawkinsova -> hawkins: the shelf and the catalogue differ in using the Czech feminine form."""
    return name[:-3] if name.endswith("ova") and len(name) > 5 else name


def name_words(name: str) -> list[str]:
    """The words of one name, normalised, without initials and dates."""
    plain = re.sub(r"['’ʹ]|\d.*", "", name)
    return [stem(w) for w in norm(plain).split("-") if len(w) > 1 and w not in NOT_A_NAME]


# A retelling is not a book by the author of the original.
RETOLD_AUTHOR = re.compile(r"\b(?:podle|adapting)(?: [A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][^\s,;()]*)+(?: píše a kreslí)?")


def surnames(author: str) -> list[str]:
    """The words of our author field that may be a surname: of each person all but the first name."""
    author = RETOLD_AUTHOR.sub("", author or "")
    surname_first = re.fullmatch(r"([^\s,]+), [^,]+", author)
    if surname_first:
        return name_words(surname_first[1])
    found = []
    for person in re.split(r"[,;&()/]| a | et | and | s ", author):
        words = name_words(person)
        found += [w for w in words[1:] or words if w not in found]
    return found


def record_people(record: dict) -> list[str]:
    authors = record.get("authors") or {}
    # An empty group comes as a list, a filled one as an object keyed by the name.
    return [name for group in ("primary", "secondary", "corporate") for name in authors.get(group) or ()]


TRANSCRIPTIONS = (("kh", "ch"), ("ts", "c"), ("sh", "s"), ("zh", "z"), ("ch", "c"),
                  ("w", "v"), ("y", "i"), ("j", "i"), ("ii", "i"))


def spoken(name: str) -> str:
    """One spelling for the English and the Czech transcription: strugatsky, strugackij -> strugacki."""
    for one, other in TRANSCRIPTIONS:
        name = name.replace(one, other)
    return name


def same_name(ours: str, theirs: str) -> bool:
    ours, theirs = spoken(ours), spoken(theirs)
    return ours == theirs or (min(len(ours), len(theirs)) >= 5
                              and difflib.SequenceMatcher(None, ours, theirs).ratio() >= 0.8)


def author_agrees(ours: list[str], record: dict) -> bool | None:
    """None when the record names nobody."""
    people = record_people(record)
    if not people or not ours:
        return None
    words = {w for person in people for w in name_words(person)}
    return any(same_name(a, b) for a in ours for b in words)


VOLUME_WORDS = {"kniha", "dil", "svazek", "cast"}


def title_words(title: str) -> list[str]:
    return sorted(w for w in norm(title).split("-") if w not in VOLUME_WORDS)


def title_agrees(ours: str, theirs: str) -> str | None:
    """'sure' for our title alone, with a subtitle or in one volume with others; 'unsure' when other words follow."""
    want = norm(ours)
    if not want:
        return None
    heads = [theirs[:m.start()] for m in re.finditer(r"[:=/(\[;]", theirs)]
    if (any(norm(t) == want for t in (theirs, *heads, *theirs.split(" ; ")))
            or title_words(ours) == title_words(theirs)):
        return "sure"
    return "unsure" if norm(theirs).startswith(want + "-") else None


def lent_ebook(record: dict) -> bool:
    """Other e-book sources of the portal, such as bookport, are not loans of a library."""
    return record["id"].startswith("palmknihy.") and any("EBOOK" in f for f in record.get("formats") or ())


def judge(book: dict, record: dict) -> str | None:
    """'sure', 'unsure' or None: is this record a printed edition or a lent e-book of the book?"""
    if not (lent_ebook(record) or any("BOOKS" in f for f in record.get("formats") or ())):
        return None
    title = max((title_agrees(t, record.get("title") or "") or "" for t in book["titles"]),
                key=("", "unsure", "sure").index)
    author = author_agrees(surnames(book["author"]), record)
    if not title or author is False:
        return None
    return "sure" if title == "sure" and author else "unsure"


# --- the two files ----------------------------------------------------------------------------

def library_codes(path: Path = LIBRARIES) -> list[str]:
    return [lib["code"] for lib in json.loads(path.read_text(encoding="utf-8"))["libraries"]]


def bitset(held: set[str], codes: list[str]) -> str:
    bits = bytearray((len(codes) + 7) // 8)
    for i, code in enumerate(codes):
        if code in held:
            bits[i // 8] |= 1 << i % 8
    return base64.b64encode(bits).decode("ascii")


def holders(record: dict) -> set[str]:
    """The codes before the first dot, union catalogues such as caslin included."""
    return {i.split(".", 1)[0] for i in record.get("dedupIds") or [record["id"]]}


# The primary library is the one a cache book names no library for.
HOME = {None: "mkvalmez", "roznov": "knir"}


def year(record: dict) -> int | None:
    found = re.search(r"(?<!\d)(?:1[5-9]|20)\d\d(?!\d)", " ".join(record.get("publicationDates") or ()))
    return int(found[0]) if found else None


def home_ids(record: dict) -> list[str]:
    return [i for i in record.get("dedupIds") or [record["id"]] if i.split(".", 1)[0] in HOME.values()]


def matched(editions: list[dict], codes: list[str]) -> dict:
    """An entry; the editions most libraries hold come first."""
    known = set(codes)
    held = {r["id"]: holders(r) & known for r in editions}
    order = sorted({r["id"]: r for r in editions}.values(), key=lambda r: (-len(held[r["id"]]), r["id"]))
    return {"r": [r["id"] for r in order], "h": [bitset(held[r["id"]], codes) for r in order],
            "y": [year(r) for r in order], "m": [home_ids(r) for r in order], "at": today()}


def asked_with(book: dict) -> str:
    """Changes when the title, an alias or the author does, in more than accents and punctuation."""
    return hashlib.sha1("|".join(map(norm, (*book["titles"], book["author"]))).encode()).hexdigest()[:8]


def record_ids(entry: dict) -> list[str]:
    return [*entry.get("r", ()), *([entry["e"]] if "e" in entry else ())]


def today() -> str:
    return datetime.date.today().isoformat()


def load() -> dict[str, dict]:
    return json.loads(HOLDINGS.read_text(encoding="utf-8")) if HOLDINGS.is_file() else {}


def save(entries: dict[str, dict], path: Path | None = None) -> None:
    path = path or HOLDINGS
    lines = ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(entries[k], separators=(',', ':'))}"
                       for k in sorted(entries))
    part = path.with_name(path.name + ".part")
    part.write_text("{\n" + lines + "\n}\n", encoding="utf-8", newline="\n")
    os.replace(part, path)


def shelf() -> list[dict]:
    """The books to look up, those verified in one of the two home libraries first."""
    books = json.loads(CACHE.read_text(encoding="utf-8"))["books"]
    books.sort(key=lambda b: (b.get("cz") or {}).get("state") != "verified")
    return [{"key": b["key"], "author": b.get("author") or "", "original": b["title"],
             "titles": [b.get("czTitle") or b["title"], *b.get("czTitleAliases", [])]} for b in books]


# --- asking the portal ------------------------------------------------------------------------

def phrase(title: str) -> str:
    return '"' + " ".join(re.sub(r"[^\w\s]", " ", title).split()) + '"'


def batch_query(books: list[dict]) -> list[tuple[str, str]]:
    """The portal's advanced search: any of the groups, each a title and an author."""
    query = [("join", "OR")]
    for n, book in enumerate(books):
        names = sorted({w for name in surnames(book["author"]) for w in (name, name + "ova")})
        query += [(f"bool{n}[]", "AND"), (f"type{n}[]", "Title"),
                  (f"lookfor{n}[]", " OR ".join(phrase(t) for t in book["titles"]))]
        if names:
            query += [(f"type{n}[]", "Author"), (f"lookfor{n}[]", " OR ".join(names))]
    return query


def search_batch(books: list[dict], language: tuple[str, str], get=fetch) -> tuple[list[dict], set[str]]:
    """Every printed or e-book record in the language with the title and an author of any of the books.

    One request for each SEARCH_MAX records. Also returns the books for which the portal refused a part of the records.
    """
    search = [*batch_query(books), *PRINTED_OR_EBOOK, language, ("limit", str(SEARCH_MAX)), *fields(FIELDS)]
    found, page, pages, refused = [], 1, 1, False
    while page <= pages:
        try:
            more, count = records("/api/v1/search", search if page == 1 else [*search, ("page", str(page))], get)
            found += more
            pages = -(-count // SEARCH_MAX)
        except Refused as err:
            print(f"  {books[0]['key']} and {len(books) - 1} more, page {page}: {err}", file=sys.stderr, flush=True)
            refused = True
            if len(books) > 1:
                break
        page += 1
    whole = not refused and len({r["id"] for r in found}) >= count
    if whole or len(books) == 1:
        return found, set() if whole else {books[0]["key"]}
    half = len(books) // 2
    (left, left_unfinished), (right, right_unfinished) = (
        search_batch(part, language, get) for part in (books[:half], books[half:]))
    return left + right, left_unfinished | right_unfinished


def search_title(book: dict, get=fetch) -> tuple[list[dict], bool]:
    """The records with every word of the title, however the author is spelled; and whether that is all."""
    titles = " OR ".join("(" + " AND ".join(re.sub(r"[^\w\s]", " ", t).split()) + ")" for t in book["titles"])
    found, count = records("/api/v1/search", [
        ("lookfor", titles), ("type", "Title"), *PRINTED_OR_EBOOK, ("limit", str(SEARCH_MAX)), *fields(FIELDS)], get)
    return found, count <= len(found)


def in_any_language(book: dict) -> dict:
    """The book without its original title, so that a foreign edition does not pass for the Czech one.

    For records whose language is not known to be Czech: the portal has none or a wrong one for some Czech editions.
    A book that has no other title is on the shelf in the original.
    """
    czech = [t for t in book["titles"] if norm(t) != norm(book.get("original", ""))]
    return book | {"titles": czech or book["titles"]}


def portal_answers(get=fetch) -> bool:
    try:
        return records("/api/v1/search", [("lookfor", "Babička"), ("limit", "1"), *fields(("id",))], get)[1] > 0
    except Refused:
        return False


def look_up(books: list[dict], codes: list[str], get=fetch) -> tuple[dict[str, dict], set[str]]:
    """Entries for a few books: two searches for all, then one each for those they did not settle.

    Also returns the books whose records were not all read; without a match they are unsure.
    """
    czech, unfinished = search_batch(books, CZECH, get)
    unmarked, unmarked_unfinished = search_batch([in_any_language(b) for b in books], NO_LANGUAGE, get)
    unfinished |= unmarked_unfinished
    entries, refused = {}, set()
    for book in books:
        found = ([r for r in czech if judge(book, r)]
                 + [r for r in unmarked if judge(in_any_language(book), r)])
        if not any(judge(book, r) == "sure" and not lent_ebook(r) for r in found):
            try:
                more, complete = search_title(in_any_language(book), get)
                found += [r for r in more if judge(in_any_language(book), r)]
                if not complete:
                    unfinished.add(book["key"])
            except Refused as err:
                print(f"  {book['key']}: {err}", file=sys.stderr, flush=True)
                refused.add(book["key"])
        sure = [r for r in found if judge(book, r) == "sure"]
        printed, ebooks = [r for r in sure if not lent_ebook(r)], [r for r in sure if lent_ebook(r)]
        if printed:
            entry = matched(printed, codes)
        elif any(not lent_ebook(r) for r in found) or book["key"] in unfinished | refused:
            entry = {"miss": "unsure", "at": today()}
        elif ebooks:
            entry = matched([], codes)
        else:
            entry = {"miss": "unsure" if found else "none", "at": today()}
        if ebooks:
            entry["e"] = min(ebooks, key=lambda r: (len(r["title"]), r["id"]))["id"]
        entries[book["key"]] = entry | {"q": asked_with(book)}
    if len(refused) == len(books) and not portal_answers(get):
        raise LookupFailed("the portal refuses every search")
    return entries, unfinished | refused


def lookup(title: str, author: str) -> dict:
    """The entry of a book that need not be on the shelf."""
    return look_up([{"key": "", "titles": [title], "author": author}], library_codes())[0][""]


def editions(entry: dict) -> dict[str, dict]:
    count = len(entry.get("r", ()))
    without_years = {"y": [None] * count, "m": [[] for _ in range(count)]}
    columns = {name: (without_years | entry)[name] for name in ("r", "h", "y", "m")} if count else {}
    return {record: {name: column[n] for name, column in columns.items()} for n, record in enumerate(columns.get("r", ()))}


def all_editions(known: dict, found: dict) -> dict:
    """The r, h, y and m of both, as found where both have an edition; those most libraries hold come first."""
    both = editions(known) | editions(found)
    order = sorted(both.values(), key=lambda e: (-sum(b.bit_count() for b in base64.b64decode(e["h"])), e["r"]))
    return {name: [e[name] for e in order] for name in ("r", "h", "y", "m")}


def take(entries: dict[str, dict], found: dict[str, dict], unfinished: set[str], answered: dict[str, dict] | None = None) -> None:
    """Put what a lookup found into entries.

    An unfinished one takes neither known editions nor a known e-book of the same title away, and a finished
    one not those whose records still answer, which `answered` has as they are now. The entry
    is dated today all the same, or the workflow would start itself again for it without end.
    """
    for key, entry in found.items():
        known, still = entries.get(key, {}), (answered or {}).get(key, {})
        if entry.get("q") == known.get("q") and (key in unfinished or still):
            if key not in unfinished:
                known = still
            elif still.get("r"):
                known = known | all_editions(known, still)
            if "r" in known:
                entry = {k: v for k, v in entry.items() if k != "miss"} | all_editions(known, entry)
            if "e" in known:
                entry = {"e": known["e"]} | entry
        entries[key] = entry


def refresh(entries: dict[str, dict], keys: list[str], codes: list[str], get=fetch) -> dict[str, dict]:
    """Bring the libraries of known editions up to date.

    Returns the books with a record that is gone, each with what still answers, and leaves their entries unchanged:
    the edition may live on under the id of another library, which only a new search finds.
    """
    ids = [i for key in keys for i in record_ids(entries[key])]
    try:
        found, _ = records("/api/v1/record", [*(("id[]", i) for i in ids), *fields(EDITION_FIELDS)], get)
    except Refused:
        if len(keys) == 1:
            return {keys[0]: answering(entries[keys[0]], *halved(ids, get), codes)}
        half = len(keys) // 2
        return refresh(entries, keys[:half], codes, get) | refresh(entries, keys[half:], codes, get)
    if not found and len(keys) > 1:
        raise LookupFailed("a refresh of known records found none of them")
    by_id = {r["id"]: r for r in found}
    search_again = {}
    for key in keys:
        if all(i in by_id for i in record_ids(entries[key])):
            entries[key] |= matched([by_id[i] for i in entries[key]["r"]], codes)
        else:
            search_again[key] = answering(entries[key], by_id, set(), codes)
    return search_again


def halved(ids: list[str], get=fetch) -> tuple[dict[str, dict], set[str]]:
    """The records that answer, after the portal refused them together, and the ids it refuses alone."""
    if len(ids) == 1:
        return {}, set(ids)
    found, refused, half = {}, set(), len(ids) // 2
    for part in (ids[:half], ids[half:]):
        try:
            found |= {r["id"]: r for r in records("/api/v1/record", [*(("id[]", i) for i in part), *fields(EDITION_FIELDS)], get)[0]}
        except Refused:
            more, alone = halved(part, get)
            found, refused = found | more, refused | alone
    return found, refused


def answering(entry: dict, by_id: dict[str, dict], refused: set[str], codes: list[str]) -> dict:
    """The editions and the e-book of an entry without those that are gone; a refused one stays as it is known."""
    printed = [by_id[i] for i in entry.get("r", ()) if i in by_id]
    kept = [e for i, e in editions(entry).items() if i in refused]
    both = all_editions({name: [e[name] for e in kept] for name in ("r", "h", "y", "m")}, matched(printed, codes) if printed else {})
    return (both if both["r"] else {}) | ({"e": entry["e"]} if entry.get("e") in by_id.keys() | refused else {})


# --- commands ---------------------------------------------------------------------------------

def refresh_groups(entries: dict[str, dict], keys: list[str]):
    group, size = [], 0
    for key in keys:
        count = len(record_ids(entries[key]))
        if group and size + count > REFRESH_IDS:
            yield group
            group, size = [], 0
        group.append(key)
        size += count
    if group:
        yield group


def due(entries: dict[str, dict], books: dict[str, dict], stale: int) -> tuple[list[str], list[str]]:
    """The books to search for (new ones, changed ones, old ones not found in print), and the ones to refresh."""
    before = (datetime.date.today() - datetime.timedelta(days=stale)).isoformat()
    changed = [k for k in books if k in entries and entries[k].get("q") != asked_with(books[k])]
    same = sorted((k for k in books.keys() - set(changed) if k in entries), key=lambda k: (entries[k]["at"], k))
    old = {k for k in same if entries[k]["at"] <= before}
    missed = [k for k in same if k in old and not entries[k].get("r")]
    return ([k for k in books if k not in entries] + changed + missed,
            [k for k in same if entries[k].get("r") and (k in old or "y" not in entries[k])])


def estimate(entries: dict[str, dict], books: dict[str, dict], stale: int) -> str:
    ask, known = due(entries, books, stale)
    # A group takes two searches, and each book without a match one more.
    requests = (sum(1 for _ in refresh_groups(entries, known)) + 2 * -(-len(ask) // BATCH)
                + sum(k in entries and not entries[k].get("r") for k in ask))
    minutes = -(-requests * (PACE + ANSWER) // 60)
    time_left = f"{minutes} minutes" if minutes < 100 else f"{minutes / 60:.1f} hours"
    return f"{len(known)} books to refresh and {len(ask)} to search for, about {time_left}"


def merge(ours: dict[str, dict], others: dict[str, dict], books: dict[str, dict]) -> dict[str, dict]:
    """All entries of both; of two for one book the one for its present title, else the later one."""
    def worth(key: str, entry: dict) -> tuple[bool, str]:
        return key in books and entry.get("q") == asked_with(books[key]), entry["at"]

    return ours | {k: e for k, e in others.items() if k not in ours or worth(k, e) > worth(k, ours[k])}


@only_lookup()
def run(minutes: float, limit: int | None, stale: int) -> None:
    deadline = time.monotonic() + minutes * 60
    books = {b["key"]: b for b in shelf()}
    codes = library_codes()
    entries = {k: v for k, v in load().items() if k in books}
    ask, known = due(entries, books, stale)
    if limit is not None:
        ask = ask[:limit]
        known = known[:limit - len(ask)]

    def look_up_all(keys: list[str], answered: dict[str, dict] | None = None) -> None:
        for start in range(0, len(keys), BATCH):
            if time.monotonic() > deadline:
                return
            group = keys[start:start + BATCH]
            take(entries, *look_up([books[k] for k in group], codes), answered)
            save(entries)
            print(f"{start + len(group)}/{len(keys)} looked up", flush=True)

    look_up_all(ask)
    search_again, done = {}, 0
    for group in refresh_groups(entries, known):
        if time.monotonic() > deadline:
            break
        search_again |= refresh(entries, group, codes)
        save(entries)
        done += len(group)
        print(f"{done}/{len(known)} refreshed", flush=True)
    look_up_all(list(search_again), search_again)


def status() -> int:
    """Prints the counts; returns how many books have no entry."""
    entries, books = load(), shelf()
    kinds = collections.Counter(entries[b["key"]].get("miss", "matched") if b["key"] in entries else "no entry"
                                for b in books)
    print(f"{len(books)} books: {kinds['matched']} matched, {kinds['unsure']} unsure, "
          f"{kinds['none']} missing, {kinds['no entry']} without an entry")
    ebooks = [e for e in entries.values() if "e" in e]
    print(f"{len(ebooks)} lent as an e-book, {sum(not e.get('r') for e in ebooks)} of them not matched in print")
    dates = sorted(e["at"] for e in entries.values() if "miss" not in e)
    if dates:
        print(f"matched between {dates[0]} and {dates[-1]}")
    return kinds["no entry"]


def held_by(entry: dict, codes: list[str]) -> set[str]:
    return {code for bits in map(base64.b64decode, entry["h"]) for i, code in enumerate(codes)
            if i // 8 < len(bits) and bits[i // 8] >> i % 8 & 1}


def report() -> None:
    status()
    entries, codes = load(), library_codes()
    titles = {b["key"]: b for b in shelf()}
    seen, wrong = 0, []
    for book in json.loads(CACHE.read_text(encoding="utf-8"))["books"]:
        cz, entry = book.get("cz") or {}, entries.get(book["key"])
        if cz.get("state") != "verified" or not entry:
            continue
        seen += 1
        home = HOME[cz.get("library")]
        if "miss" in entry or home not in held_by(entry, codes):
            wrong.append((entry.get("miss") or f"not in {home}", book["key"], titles[book["key"]]))
    if seen:
        print(f"{seen - len(wrong)} of {seen} books verified in print at home agree "
              f"({(seen - len(wrong)) / seen:.1%})")
    for why, key, book in wrong:
        print(f"  {why}: {key}: {book['titles'][0]} / {book['author']}")


PUBLIC_TYPES = {"městská knihovna", "obecní knihovna", "krajská knihovna", "národní knihovna"}


def update_libraries(get=fetch) -> None:
    """Append the libraries that joined the portal; the ones already listed keep their place."""
    page = get("/Content/zapojene-knihovny-a-zdroje", [])
    listed = page[page.index("involved-libraries"):]
    listed = listed[:listed.index("<h2")]
    rows, _ = records("/api/v1/libraries/search", [
        ("filter[]", "cpk_code_search_txt:[* TO *]"), ("limit", "1000"),
        *fields(("id", "cpkCode", "town", "type"))], get)
    by_id = {row["id"]: row for row in rows}

    libraries = json.loads(LIBRARIES.read_text(encoding="utf-8"))["libraries"] if LIBRARIES.is_file() else []
    have = {library["code"] for library in libraries}
    region = None
    for heading, record, name in re.findall(r'<h3>(.*?)</h3>|<a href="/LibraryRecord/([^"]+)">(.*?)</a>', listed):
        if heading:
            region = html.unescape(heading)
            continue
        row = by_id.get(record)
        if not row:
            print(f"{html.unescape(name)} has no code yet")
        elif row["cpkCode"] not in have:
            have.add(row["cpkCode"])
            libraries.append({"code": row["cpkCode"], "name": html.unescape(name), "town": row["town"],
                              "region": region, "public": bool(PUBLIC_TYPES.intersection(row.get("type") or ()))})
            print(f"new: {html.unescape(name)}")
    lines = ",\n".join("  " + json.dumps(library, ensure_ascii=False) for library in libraries)
    LIBRARIES.write_text('{"libraries": [\n' + lines + "\n]}\n", encoding="utf-8", newline="\n")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=("libraries", "run", "due", "estimate", "merge", "status", "report"))
    ap.add_argument("file", type=Path, nargs="?", help="what to merge into book-holdings.json")
    ap.add_argument("--minutes", type=float, default=300)
    ap.add_argument("--limit", type=int, help="the most books to take")
    ap.add_argument("--stale", type=int, default=25, metavar="DAYS")
    args = ap.parse_args()
    if (args.command == "merge") != (args.file is not None):
        ap.error("merge, and only merge, takes a file")
    if args.command == "libraries":
        update_libraries()
    elif args.command == "status":
        status()
    elif args.command == "report":
        report()
    elif args.command == "due":
        ask, known = due(load(), {b["key"]: b for b in shelf()}, args.stale)
        print(len(ask) + len(known))
    elif args.command == "estimate":
        print(estimate(load(), {b["key"]: b for b in shelf()}, args.stale))
    elif args.command == "merge":
        save(merge(load(), json.loads(args.file.read_text(encoding="utf-8")), {b["key"]: b for b in shelf()}))
    else:
        try:
            run(args.minutes, args.limit, args.stale)
        except (LookupFailed, LookupRunning) as err:
            print(f"holdings: {err}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
