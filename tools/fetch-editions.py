"""Resolve the Czech print route for every work OFFLINE, so no promotion agent ever
queries the catalogue.

WHY THIS EXISTS — measured 2026-08-27. A promotion agent ran Step 3 of
`tools/promote-prompt.md` itself:

    curl ... --data-urlencode "q=Ruze pro Algernon" --data-urlencode "pageSize=40"

Three hits came back in **111,276 bytes**: ~24 kB of `detailTableRows`, `fields`,
`exports` and `recordStatusTransitions` per record, to carry the ~200 bytes that
decide the route. That response lands in the agent's context and is re-sent on every
subsequent turn of the batch. A twelve-edition author query is a quarter of a
megabyte. Over 1,011 queued books this was the single largest line item in the
13.4k-tokens-per-book measured on the 14-batch run of 2026-08-26 — and none of it is
judgement, so none of it needs a model.

The same bulk endpoint `tools/fetch-annotations.py` already sweeps also returns
`id`, `publishers`, `publicationStartYear`, `isbns` and `responsibilityStatement`.
That script kept only the longest `Anotace` per work and threw the rest away. This
one keeps every edition, classifies it, and picks the route.

    python tools/fetch-editions.py <scratchdir> [--out book-editions.jsonl]
    python tools/fetch-editions.py works <file of work keys>   # only adds rows, from both libraries; resumable

`<scratchdir>` holds the original pull files, whose `q` field is replayed so the
join with `book-triage.jsonl` and `book-annotations.jsonl` cannot drift. ~253
requests, about two minutes, fully regenerable — an input, not a judgement.

WHAT IS AND IS NOT DECIDED HERE. Mechanical facts are: which holdings exist, which
are audio / foreign-language / e-book / a retelling, the record UUID, the publisher,
the year, and the named translator. A genuine judgement is *which* of two complete
translations a reader should prefer; those go to `alts` as facts, and the agent
still owns that call. What is gone is the fetching, not the choosing.
"""
import json, io, os, re, sys, time, collections, http.client, importlib
import urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import triage as T

UA = {"User-Agent": "Mozilla/5.0 (book-shelf/1.0 personal reading list)"}
BASE = "https://katalog.mekvalmez.cz/api/search"
SLICES = ("full.jsonl", "cat.jsonl", "pov.jsonl", "proza.jsonl", "cz.jsonl",
          "sweep.jsonl", "sw2.jsonl")
MAX_EDS = 8
SAVE_EVERY = 30

# Audio and adaptation tells that live in the responsibility statement rather than in
# the publisher name. Tympanum prints nothing, but Argo and Albatros both issue audio
# and comics alongside their print lists, so the publisher alone cannot decide it.
AUDIO_RS = re.compile(r"\bčte\b|\bčtou\b|načet|nahrál|zvukov|interpret|"
                      r"\bread by\b|audiokniha", re.I)
# `volně vypráv` catches Ondřej Neff's Albatros 2014 Tajuplný ostrov, "podle románu
# Julese Verna volně vypráví", which classified as print and became the route.
ADAPT_RS = re.compile(r"zkrácen|zkráceno|převyprávěl|převyprávěn|adaptac|adaptoval|"
                      r"volně podle|volně vypráv|podle stejnojmenn|komiks|"
                      r"pro (?:děti|mládež) upravil|upravil pro", re.I)
# `kresl` was here and matched 93 rows, almost none of them adaptations: it fires on
# the AUTHOR NAME "Kresley Cole", on the title "Kordelie a kreslozemci", and on any
# illustrated edition of a full text - it made the 2007 Argo prose Hobit an
# adaptation. Comics are caught by `komiks` and `adaptac|adaptoval` instead, which is
# what correctly catches the Wenzl/Dixon graphic-novel Hobit. Likewise a bare
# `upravil` is usually a reviser or an editor of a complete text, so only the
# explicit "upravil pro deti" forms count.
ADAPT_NAME = re.compile(r"\(komiks\)|komiksov|pro nejmenší|převyprávěn", re.I)
TRANSLATOR = re.compile(r"(?:přeložil[aiy]?|přeloženo|přel\.|překlad|z\s+\S+\s+přeložil[aiy]?)"
                        r"\s*:?\s*([^;.]{2,60})", re.I)


def norm(s):
    return re.sub(r"[^a-z0-9]+", "-", T.strip(s)).strip("-")


def workkey(t, a):
    """Must stay identical to fetch-annotations.workkey — it is the join key into
    book-annotations.jsonl and ai_rank.load_works()."""
    return f"{norm(t)[:48]}~{norm(a)[:32]}"


def imprint(pub):
    """`V Praze : Knizni klub, 2000` -> `Knizni klub`, accents intact.

    The year carries copyright and approximation marks in this catalogue -
    `Supraphon, p1988`, `Tympanum, [c2011]`, `Argo, [2014?]` - so the trailing chunk
    has to be matched from the punctuation onward, not from the digits."""
    s = re.split(r"\s*:\s*", pub or "")[-1]
    s = re.sub(r"[,;]?\s*[\[\(]?\s*(?:[pc©]|cop\.)?\s*(?:19|20)\d\d.*$", "", s)
    return s.strip(" ,.;[]()")


def author_of(rec):
    a = re.split(r"\s*;\s*", (rec.get("responsibilityStatement") or {}).get("text") or "")[0]
    return re.sub(r"^(napsal\w*|text|příběh:?|scénář:?)\s+", "", a.strip(), flags=re.I)


def classify(name, pub, rs, fond=None):
    p = T.strip(pub)
    if T.pub_has(p, T.AUDIO_PUB) or AUDIO_RS.search(rs):
        return "audio"
    if T.pub_has(p, T.FOREIGN_PUB):
        return "foreign"
    # A library e-loan (fond "eKnihy a eAudio") copies the print book's publisher, pages
    # and ISBN, so only the fond tells it apart. Read as print, 11 e-loan-only books
    # reached the shelf as "Czech print" before 2026-10-24.
    if (fond or {}).get("fondType") == "eloan":
        return "eloan"
    if T.pub_has(p, T.EBOOK_PUB):
        return "ebook"
    if ADAPT_RS.search(rs) or ADAPT_NAME.search(name):
        return "adapt"
    return "print"


def translator(rs):
    m = TRANSLATOR.search(rs or "")
    if not m:
        return None
    t = re.sub(r"\s+", " ", m.group(1)).strip(" ,.[]()")
    return t or None


def get(q, page):
    url = BASE + "?" + urllib.parse.urlencode(
        {"q": q, "pageSize": 100, "pageNumber": page}, quote_via=urllib.parse.quote)
    for _ in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=45) as r:
                return json.load(r)
        except Exception:
            time.sleep(2)
    return None


def resolve(eds):
    """Pick the route. Prefer a full print translation, newest first; fall back to a
    retelling only when nothing else is in Czech, because a children's retelling of an
    adult novel is a different book and the agent must be told which it got. A library
    e-loan comes last and gets its own state: the reader screens e-loan-only books but
    keeps them out of the default shelf (ruled 2026-10-24)."""
    for kinds, state in ((("print",), "verified"), (("adapt",), "verified"), (("eloan",), "eloan")):
        pool = [e for e in eds if e["kind"] in kinds]
        if pool:
            best = max(pool, key=lambda e: (e["y"] or 0, e["tr"] is not None))
            return {"state": state, "publisher": best["pub"], "year": best["y"],
                    "translator": best["tr"], "recordId": best["id"],
                    "edition": best["kind"]}
    return {"state": "none", "publisher": None, "year": None, "translator": None,
            "recordId": None, "edition": None}


def alts(eds, route):
    """Facts for the agent's `flags`, never judgements. Names other editions, which
    is exactly what `flags` is for."""
    out = []
    others = [e for e in eds if e["id"] != route.get("recordId")]
    for kind, label in (("print", "another print edition"), ("adapt", "a retelling or comics adaptation"),
                        ("audio", "an audio edition"), ("foreign", "a foreign-language edition"),
                        ("eloan", "a library e-loan"), ("ebook", "an e-book edition")):
        g = [e for e in others if e["kind"] == kind]
        if not g:
            continue
        bits = ", ".join(f"{e['pub']} {e['y']}" + (f", {e['tr']}" if e["tr"] else "")
                         for e in sorted(g, key=lambda e: -(e["y"] or 0))[:3])
        out.append(f"The catalogue also holds {label}: {bits}.")
    return out


def main(scratch, out):
    queries = collections.Counter()
    for fn in SLICES:
        p = os.path.join(scratch, fn)
        if os.path.exists(p):
            for l in io.open(p, encoding="utf-8"):
                queries[json.loads(l).get("q", "")] += 1
    if not queries:
        sys.exit(f"no pull files in {scratch!r}; expected any of {', '.join(SLICES)}")
    print(f"{len(queries)} queries, "
          f"{sum((v + 99) // 100 + 1 for v in queries.values())} pages to fetch")

    store, seen = {}, 0
    for q, n in queries.most_common():
        pages = (n + 99) // 100 + 1
        for page in range(1, pages + 1):
            d = get(q, page)
            recs = ((d or {}).get("result") or {}).get("content") or []
            if not recs:
                break
            for c in recs:
                name = c.get("name") or ""
                k = workkey(name, author_of(c))
                rs = (c.get("responsibilityStatement") or {}).get("text") or ""
                pub = ((c.get("publishers") or [{}])[0].get("text")) or ""
                ed = {"id": c.get("id") or "", "pub": imprint(pub),
                      "y": ((c.get("publicationStartYear") or {}).get("value")),
                      "tr": translator(rs), "kind": classify(name, pub, rs, c.get("fond"))}
                seen += 1
                if not ed["id"]:
                    continue
                cur = store.setdefault(k, {})
                cur[ed["id"]] = ed
            time.sleep(0.25)
        print(f"  {q[:36]!r:38s} pages<={pages}  works so far {len(store)}", flush=True)

    rows, nroute = [], 0
    for k in sorted(store):
        eds = sorted(store[k].values(),
                     key=lambda e: (e["kind"] != "print", -(e["y"] or 0)))[:MAX_EDS]
        route = resolve(eds)
        nroute += route["state"] == "verified"
        r = {"k": k, "cz": route}
        a = alts(eds, route)
        if a:
            r["alts"] = a
        rows.append(r)

    with io.open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({
            "_readme": "Resolved Czech print route per WORK, keyed like book-annotations.jsonl. "
                       "Written by tools/fetch-editions.py and fully regenerable in about two "
                       "minutes. Exists so a promotion agent never runs a catalogue query: one "
                       "such query returned 111 kB for 200 bytes of signal.",
            "schema": 1,
            "_kinds": "print | adapt (retelling, comics, abridgement - a different book) | "
                      "audio | foreign | eloan (the library's own e-loan fond; routed as "
                      "state `eloan` only when nothing is in print, and kept off the default "
                      "shelf - reader 2026-10-24) | ebook (an e-book imprint outside that fond)",
            "_isnot": "A JUDGEMENT. `cz` is the mechanical pick - newest full print translation. "
                      "Choosing between two complete translations is the agent's call, and the "
                      "alternatives are listed in `alts` as facts for `flags`.",
        }, ensure_ascii=False) + "\n")
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nrecords seen {seen} | works {len(rows)} | "
          f"with a Czech print route {nroute} ({nroute * 100 // max(1, len(rows))}%)")
    print(f"-> {out}")


def fill(out, minscore=4):
    """Query the promotion queue's remaining works by title, and merge.

    The bulk sweep replays the ORIGINAL pull queries, so it inherits their coverage
    gap: 182 queued works were never returned by any of them, and have no annotation
    either. Those are few enough to query one at a time - still offline, still zero
    agent tokens - which is the whole point of resolving access here rather than in a
    promotion agent."""
    sys.path.insert(0, "tools")
    import ai_rank as A
    rows = [json.loads(l) for l in io.open(out, encoding="utf-8") if l.strip()]
    head, have = rows[0], {r["k"]: r for r in rows[1:]}
    wk, store = A.load_works(), A.load_store()
    todo = [(k, w) for k, w in wk.items()
            if (r := store.get(k)) and not r.get("done") and not w["skip"]
            and r.get("s", 0) >= minscore and k not in have]
    print(f"{len(todo)} queued works with no route; querying by title")

    added = 0
    for i, (k, w) in enumerate(todo, 1):
        # Diacritics must go: a query whose first significant word carries one returns
        # zero hits from this catalogue, which is how Tri musketyri hid on the shelf.
        d = get(re.sub(r"[^a-z0-9 ]+", " ", T.strip(w["t"]))[:70].strip(), 1)
        recs = ((d or {}).get("result") or {}).get("content") or []
        eds = {}
        for c in recs:
            name, aut = c.get("name") or "", author_of(c)
            if workkey(name, aut) != k:
                continue
            rs = (c.get("responsibilityStatement") or {}).get("text") or ""
            pub = ((c.get("publishers") or [{}])[0].get("text")) or ""
            if c.get("id"):
                eds[c["id"]] = {"id": c["id"], "pub": imprint(pub),
                                "y": ((c.get("publicationStartYear") or {}).get("value")),
                                "tr": translator(rs), "kind": classify(name, pub, rs, c.get("fond"))}
        if eds:
            e = sorted(eds.values(), key=lambda x: (x["kind"] != "print", -(x["y"] or 0)))[:MAX_EDS]
            route = resolve(e)
            r = {"k": k, "cz": route}
            a = alts(e, route)
            if a:
                r["alts"] = a
            have[k] = r
            added += 1
        time.sleep(0.25)
        if i % 25 == 0:
            print(f"  {i}/{len(todo)}  resolved {added}", flush=True)

    with io.open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(head, ensure_ascii=False) + "\n")
        for k in sorted(have):
            f.write(json.dumps(have[k], ensure_ascii=False) + "\n")
    print(f"\nresolved {added} of {len(todo)} | works now {len(have)}\n-> {out}")


class NoAnswer(Exception):
    """The catalogue did not answer, which says nothing about the book."""


def answer(path, params=None, base=BASE.removesuffix("/api/search")):
    """One answer of a library's catalogue after the usual pause, None for a record it does not have."""
    url = base + path + ("?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote) if params else "")
    for wait in (5, 20, None):
        time.sleep(0.25)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=45) as r:
                return json.load(r)
        except (OSError, ValueError, http.client.HTTPException) as err:
            if getattr(err, "code", None) == 404:
                return None
            if wait is None:
                raise NoAnswer(f"{url}: {err}") from err
        time.sleep(wait)


def fold(s):
    """Nesbø as Nesbo: the catalogues write both. T.strip() keeps such letters, and the stored keys depend on that."""
    return T.strip(s).translate(str.maketrans(
        {"ø": "o", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe", "ß": "ss"}))


def second_library():
    SL = importlib.import_module("second-library")
    # Its own api() turns a failed answer into None, which route_for() reads as "no copy".
    SL.api = lambda path, params=None, base=SL.BASE: answer(path, params, base)
    return SL


def edition(SL, rec):
    """A record as resolve() takes it. Language and carrier are in the MARC fields, which classify() does not see."""
    rs, pub = (rec.get("responsibilityStatement") or {}).get("text") or "", (rec.get("publishers") or [{}])[0].get("text") or ""
    row = SL.compact(rec)
    kind = classify(rec.get("name") or "", pub, rs, rec.get("fond"))
    if kind == "print" and not SL.is_print(row):
        kind = "foreign" if row.get("media") in (None, "n") else "audio" if row["media"] == "s" else "ebook"
    return {"id": rec["id"], "pub": imprint(pub), "y": (rec.get("publicationStartYear") or {}).get("value"),
            "tr": translator(rs), "kind": kind, "row": row}


def by_ids(SL, ids, base):
    recs = [answer(f"/api/records/{i}", base=base) for i in ids]
    return [edition(SL, r) for r in recs if r and not r.get("deleted")]


def by_title(SL, title, author, base, enough):
    """The records of the work a title search finds, those without an author only for a work without one.
    Hits are left unread only when `enough` accepts the records found so far."""
    plain = lambda x: re.sub(r"[^a-z0-9 ]+", " ", fold(x)).strip()  # diacritics must go, as in fill()
    found = {}

    def search(words, page=1, last=1):
        """Whether every hit for these words was read, up to the last page."""
        d = answer("/api/search", {"q": words, "pageSize": 100, "pageNumber": page}, base)
        if d is None:
            raise NoAnswer(f"{base}: the search is gone")
        recs = d["result"]["content"]
        for e in (edition(SL, r) for r in recs if r.get("id")):
            if (norm(fold(e["row"]["t"]))[:48] == norm(fold(title))[:48]
                    and T.surname(fold(SL.author_of(e["row"]))) == T.surname(fold(author))):
                found[e["id"]] = e
        if d["result"].get("totalElements", 0) <= 100 * (page - 1) + len(recs):
            return True
        return page < last and search(words, page + 1, last)

    words = plain(title)[:70].strip()
    if not search(words) and not enough(found.values()):
        # The catalogues write both Hawkins and Hawkinsová, and find only the form asked for; nor do they find ð or æ by d or ae.
        names = ({plain(author).split()[-1], plain(T.surname(fold(author))), re.findall(r"\w+", T.strip(author))[-1]}
                 if plain(author) else ())
        read_all = [search(f"{words} {n}", last=10) for n in sorted(names)]
        if not (names and all(read_all)) and not enough(found.values()):
            raise NoAnswer(f"{base}: too many hits for {title!r}")
    return list(found.values())


def find(SL, title, author, own, primary_ids, second_ids):
    """The row of one work: the primary's print copy, else one that can be borrowed in Rožnov, else what the primary has.
    The record `own`, which the summary was taken from, goes before newer ones: volumes can share a title and an author.
    The primary is searched by title before Rožnov is, as the ids of its records are older than its newest books."""
    primary_base = BASE.removesuffix("/api/search")
    is_print = lambda eds: [e for e in eds if e["kind"] == "print"]
    lent = lambda eds: SL.route_for([e["row"] for e in is_print(eds)])
    eds = by_ids(SL, primary_ids, primary_base)
    if not is_print(eds):
        eds += by_title(SL, title, author, primary_base, is_print)
    if not is_print(eds):
        known = by_ids(SL, second_ids, SL.BASE)
        route = (lent([e for e in known if e["id"] == own]) or lent(known)
                 or lent(by_title(SL, title, author, SL.BASE, lent)))
        if route:
            return {"cz": route}
    eds = list({e["id"]: e for e in eds}.values())
    route = resolve([e for e in is_print(eds) if e["id"] == own] or eds)
    others = alts(eds, route)
    return {"cz": route, **({"alts": others} if others else {})}


def add_rows(out, rows):
    """Put new rows between the old ones, which stay as they are to the byte."""
    with io.open(out, encoding="utf-8", newline="") as f:
        lines = list(f)  # not splitlines(), which also breaks at rarer characters inside a row
    nl = "\r\n" if lines[0].endswith("\r\n") else "\n"
    keyed = [(json.loads(l)["k"], l) for l in lines[1:]]
    known = {k for k, _ in keyed}
    keyed += [(k, json.dumps({"k": k, **r}, ensure_ascii=False) + nl) for k, r in rows.items() if k not in known]
    keyed.sort(key=lambda x: x[0])
    with io.open(out + ".part", "w", encoding="utf-8", newline="") as f:
        f.write(lines[0] + "".join(l for _, l in keyed))
    os.replace(out + ".part", out)


def works(path, out):
    """Resolve the works whose keys the file lists, one a line, in both libraries' catalogues."""
    import ai_rank as A
    SL = second_library()
    rows = lambda p: [r for r in (json.loads(l) for l in io.open(p, encoding="utf-8") if l.strip()) if "_readme" not in r]
    known, titles = {r["k"] for r in rows(out)}, A.load_works()
    primary, second, own = collections.defaultdict(list), collections.defaultdict(list), {}
    for r in rows(SL.TRIAGE):
        k = workkey(r["t"], r["a"])
        primary[k] += [r["primary"]] if r.get("primary") else []
        second[k] += [r["knir"]] if r.get("knir") else []
    for r in rows(SL.ANNOT):
        if r.get("id"):
            (second if r.get("lib") == SL.LIBRARY else primary)[r["k"]].append(r["id"])
            own[r["k"]] = r["id"]
    keys = [k for k in dict.fromkeys(io.open(path, encoding="utf-8").read().split()) if k in titles]
    todo = [k for k in keys if k not in known]
    print(f"{len(keys)} works, {len(todo)} without a row", flush=True)

    def one(k):
        try:
            return find(SL, titles[k]["t"], titles[k]["a"], own.get(k), list(dict.fromkeys(primary[k])),
                        list(dict.fromkeys(second[k])))
        except NoAnswer as err:
            print(f"  ! {k}: {err}", flush=True)
            return None

    failed, stat = 0, collections.Counter()
    with ThreadPoolExecutor(3) as ex:
        for n in range(0, len(todo), SAVE_EVERY):
            group = todo[n:n + SAVE_EVERY]
            found = {k: r for k, r in zip(group, ex.map(one, group)) if r}
            add_rows(out, found)
            failed += len(group) - len(found)
            stat.update((r["cz"]["edition"] or "nothing") + (" in Rožnov" if r["cz"].get("library") else "")
                        for r in found.values())
            print(f"  {n + len(group)}/{len(todo)}  {dict(stat)}", flush=True)
            if not found:
                sys.exit("no title of this group could be settled; start it again later")
    print(f"{sum(stat.values())} rows added; {failed} works not answered for, which the next run asks for again")


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    o = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "book-editions.jsonl"
    if a and a[0] == "fill":
        fill(o)
    elif len(a) > 1 and a[0] == "works":
        works(a[1], o)
    elif a:
        main(a[0], o)
    else:
        sys.exit("usage: python tools/fetch-editions.py <scratchdir>|fill|works <file of work keys> [--out FILE]")
