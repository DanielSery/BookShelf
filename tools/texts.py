"""Czech texts for the shelf, written by agents from the English ones and the library's summaries.

    python tools/texts.py status
    python tools/texts.py batches <outdir> [--part shelf|series|worlds|read] [--size 60] [--sample N] [--redo]
        -> one agent per batch file, each following tools/texts-prompt.md
    python tools/texts.py lint <batch.jsonl> <written.jsonl>   # what an agent runs on its own output
    python tools/texts.py merge <written files...> [--force]
    python tools/texts.py titles                               # Czech titles that only lack accents
    python tools/texts.py check
    python tools/texts.py proof [N] [--seed S]                 # random books beside their sources

The Czech texts live in texts-cs/, one JSON object per line, sorted. The English data stays where it is:
the site build lays these files over it. `merge` refuses a text with a problem, but only warns of an unknown name: a person
decides whether it is wrong or belongs in KNOWN_NAMES. `check` looks for the same problems in everything merged,
and for missing texts and for keys the English data no longer has.
"""
import argparse
import collections
import functools
import io
import json
import os
import random
import re
import sys
import unicodedata

from similarity import workkey

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

CACHE, MEDIA, SERIES, WORLDS = "book-cache.json", "book-media.json", "book-series.json", "book-worlds.json"
SUMMARIES, TRIAGE, OUT = "book-annotations.jsonl", "book-triage.jsonl", "texts-cs"
WIDER = f"{OUT}/wider.jsonl"  # the shelf books whose blurb was written in Czech at once, without an English one
PARTS = {"shelf": ("key",), "series": ("id",), "worlds": ("world", "path"), "read": ("key",)}
LIMITS = {"blurb": (40, 330), "pitch": (120, 620), "treasure": (40, 260), "note": (0, 420), "text": (0, 900)}
ONE_SENTENCE = {"blurb", "treasure"}
MAY_BE_EMPTY = {"note", "text"}
COPIED_WORDS = 8
NAMES_WARNING = "names in neither source"

WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
ENGLISH = {"the", "of", "and", "with", "who", "his", "her", "is", "are", "was", "were", "for", "from", "that",
           "this", "which", "their", "they", "she", "by", "an", "you", "your", "what", "when", "where", "not",
           "but", "has", "have", "about", "into", "book", "story"}
ADDRESS = re.compile(r"\b(?:tě|tebe|tobě|tvůj|tvoje|tvoji|tvého|tvému|tvým|tvou|tvá|tvé|jsi|budeš|vás|vám|vámi|"
                     r"váš|vaše|vaši|vašeho|vašemu|vaším|vašich|vy|jste|budete)\b", re.I)
OWNER = re.compile(r"\b(?:čtenář\w* (?:této )?poličky|majitel\w* (?:stránky|poličky)|oblíben\w+ kni\w+ (?:čtenáře|majitele)|"
                   r"už (?:má|máte|máš) přečten\w*|skóre|bodů|hodnocení)\b", re.I)
SENTENCE_END = re.compile(r"(?:\w{4,}|\d{4}|[“‘)])[.!?…][“‘)]?\s+[„‚(]?[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ]")

# Czech forms of places, peoples and feasts whose English form shares no beginning with them.
KNOWN_NAMES = """
Německo Němec Němka Rakousko Rakušan Uhersko Maďarsko Maďar Švýcarsko Švýcar Švédsko Švéd Španělsko Španěl Řecko Řek Řekyně
Řím Říman Itálie Ital Francie Francouz Pařížan Anglie Angličan Británie Brit Irsko Skotsko Wales Nizozemsko Nizozemec Holandsko
Dánsko Dán Norsko Nor Finsko Fin Polsko Polák Rusko Rus Ruska Ukrajina Čína Číňan Číňanka Japonsko Japonec Korea Korejec Indie
Ind Indián Turecko Turek Egypt Egypťan Sýrie Írán Irák Izrael Izraelec Palestina Žid Židovka Arab Alžírsko Maroko Etiopie
Jihoafrická Afrika Afričan Afghánistán Pákistán Vietnam Austrálie Australan Kanada Kanaďan Mexiko Mexičan Kuba Chile Brazílie
Argentina Spojené Amerika Američan Američanka Evropa Evropan Asie Asiat Tichý Atlantik Středomoří Karibik Labe Vltava Dunaj
Temže Londýn Rýn Vídeň Mnichov Kolín Lipsko Drážďany Norimberk Varšava Krakov Moskva Petrohrad Kyjev Benátky Florencie Neapol Janov
Milán Řezno Brusel Kodaň Ženeva Curych Lisabon Cařihrad Istanbul Jeruzalém Peking Šanghaj Athény Trója Kartágo Osvětim Terezín
Čech Češka Čechy Česko Československo Morava Moravan Slezsko Slovensko Slovák Praha Brno Vánoce Velikonoce Bůh Bible Kristus
Ježíš Panna Slunce Země Měsíc Mars Venuše Viking Normandie Bretaň Kornvall Sicílie Sardinie Korsika Kréta Island Grónsko Sibiř
Achab Cvi Jihoameričan Aljaška Aljašce Furlansko Tunguzka Tasmánec Tasmáncům Abbé Holanďan Apoštol Genetička Kalkata Kalkaty Šifra Bělehrad Elánius Zuzana Zlopočasná Mlok Středozemě Smrť Pchjongjang Apalačských Nízkých Gdaňsk Tutanchamonovy Dobyvatelových Thajsko Popelka Popelce Kopule Škyťák Bezzubka Strugackých Východoindická Bombaj Alžběta Délský Káhira Amsterodam Hořejší Piemont Bagdád Vergilius Dostojevskij Kavkaz Balkán Srbsko Chorvatsko Bosna Rumunsko Bulharsko Albánie Litva Lotyšsko Estonsko Gruzie Arménie Katalánsko
Flandry Osmanská Sovětský Trojan Peršan Persie Babylon Mongol Tatar Sas Sasko Prusko Bavorsko Halič Pobaltí Skandinávie Seveřan Jižan
Alžír Angličanka Ardeny Aristeidés Aristeidem Arktida Australanka Bukurešť Češi Dálném Francouzka Cheirón Ježíšových Ježíšovým Jihem Jindřich
Kos Praze Ládinově Litevka Londýňan Mlynář Osman Pánduovce Sicilan Sicilanka Sověti Světakraje Šabtaj Tichomoří Turkyně Vergiliem Zéland Zeměploše
""".split()


def rows(path):
    with io.open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load(path):
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def plain(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def accents(s):
    return sum(1 for c in unicodedata.normalize("NFKD", s) if unicodedata.combining(c))


# ---------------------------------------------------------------- sources

def world_texts(world):
    """{path: English text} of one world; lines and books are named by id, links and arcs by position from 0."""
    out = {}
    for group, by_id in (("lines", True), ("books", True), ("links", False), ("arcs", False)):
        for n, x in enumerate(world.get(group) or []):
            if x.get("note"):
                out[f"{group}/{x['id'] if by_id else n}/note"] = x["note"]
    if (world.get("reading") or {}).get("note"):
        out["reading/note"] = world["reading"]["note"]
    return out


def title_words(work):
    return {w for w in work.split("~")[0].split("-") if len(w) > 3}


def summaries(books, records):
    """{cache key: the library's summary}, by the record the book is linked to, else by title and author.

    Some books are linked to the record of another volume, so a linked record whose title has no long word
    in common with the book's gives way to a record that has the book's own title and author."""
    records = [r for r in records if r.get("a")]
    by_id, by_work = {r["id"]: r for r in records if r.get("id")}, {r["k"]: r for r in records}
    out = {}
    for b in books:
        work = workkey(b.get("czTitle") or b["title"], b["author"])
        linked, own = by_id.get((b.get("cz") or {}).get("recordId")), by_work.get(work)
        if linked and own and not title_words(linked["k"]) & title_words(work):
            linked = None
        if linked or own:
            out[b["key"]] = (linked or own)["a"]
    return out


@functools.lru_cache(maxsize=1)
def sources():
    """{part: {id tuple: {"en": {field: text}, "summary", and what an agent needs to know about it}}}
    `blurbFrom` marks a shelf book without an English blurb: its Czech one is written from the summary."""
    books, media = load(CACHE)["books"], load(MEDIA)
    series, worlds = load(SERIES)["series"], load(WORLDS)["worlds"]
    accented = {r["key"]: r for r in rows(f"{OUT}/titles.jsonl")} if os.path.exists(f"{OUT}/titles.jsonl") else {}
    summary, cache = summaries(books, rows(SUMMARIES)), {b["key"]: {**b, **accented.get(b["key"], {})} for b in books}
    out = {p: {} for p in PARTS}

    def about(b):
        return {"title": b.get("czTitle") or b["title"], "original": b["title"] if b.get("czTitle") else None,
                "author": b["author"], "genre": b.get("genre"), "audience": b.get("audience")}

    for key, b in cache.items():
        en = {f: media["media"].get(key, {})[f] for f in ("blurb", "pitch", "treasure") if media["media"].get(key, {}).get(f)}
        out["shelf"][(key,)] = {**about(b), "en": en, "summary": summary.get(key),
                                **({} if "blurb" in en else {"blurbFrom": "summary"})}
    for sid in sorted(set(series) | set(media["seriesMedia"])):
        s = series.get(sid, {})
        en = {"note": s.get("note"), "treasure": media["seriesMedia"].get(sid, {}).get("treasure")}
        en = {f: t for f, t in en.items() if t}
        if en:
            members = [m for m in s.get("members", []) if m["key"] in cache]
            volumes = [cache[m["key"]] for m in members]
            out["series"][(sid,)] = {
                "title": s.get("name"), "original": s.get("nameEn"), "author": volumes[0]["author"] if volumes else None,
                "volumes": [" / ".join(filter(None, (v.get("czTitle"), v["title"]))) for v in volumes],
                "numbers": [m.get("n") for m in members], "en": en,
                "summary": "\n".join(dict.fromkeys(summary[v["key"]] for v in volumes[:4] if v["key"] in summary)) or None}
    for wid, w in worlds.items():
        titles = [" / ".join(filter(None, (b.get("cz"), b.get("en")))) for b in w["books"]]
        titles += [" / ".join(filter(None, (x.get("name"), x.get("nameEn")))) for x in w["lines"] + (w.get("arcs") or [])]
        for path, text in world_texts(w).items():
            out["worlds"][(wid, path)] = {"title": w["name"], "original": w.get("nameEn"), "author": w["author"],
                                          "volumes": titles, "en": {"text": text}, "summary": None}
    for key, m in media["readMedia"].items():
        if m.get("treasure"):
            out["read"][(key,)] = {"title": key.replace("-", " "), "en": {"treasure": m["treasure"]}}
    return out


# ---------------------------------------------------------------- problems in one text

SOUNDS = (("zh", "z"), ("sh", "s"), ("ch", "c"), ("kh", "c"), ("ck", "k"), ("ph", "f"), ("th", "t"), ("qu", "kv"),
          ("x", "ks"), ("w", "v"), ("y", "i"), ("j", "i"), ("c", "k"))


@functools.lru_cache(maxsize=None)
def sound(name):
    s = re.sub(r"[^a-z]", "", plain(name))
    for a, b in SOUNDS:
        s = s.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", s)


ENDINGS = ("ův", "ova", "ovo", "ovy", "ově", "ovu", "in", "ina", "iny", "á", "é", "ý", "í", "ou", "ých", "ým", "ými",
           "ému", "ého", "ách", "ám", "ami", "ům", "ech", "ě", "e", "i", "y", "u", "a", "o", "em")


def related(a, b):
    """Whether two spellings can be one name: Marek and Marka, Zhivago and Živaga, Sergey and Sergejovi."""
    a, b = sound(a), sound(b)
    same = len(os.path.commonprefix((a, b)))
    return same >= 2 and same >= min(len(a), len(b)) - 2


CASES = {sound(e) for e in (*ENDINGS, "ovi", "ové", "ích", "ím", "ími", "emi")}


@functools.lru_cache(maxsize=1)
def known_stems():
    out = set()
    for s in map(sound, KNOWN_NAMES):
        out |= {s, re.sub(r"[aeiou]$", "", s), re.sub(r"e([^aeiou])$", r"\1", s)}
    return out


@functools.lru_cache(maxsize=None)
def known_form(name):
    """Whether the name is a case of one in KNOWN_NAMES: Dánové of Dán, Němce of Němec, but not David or Daniel."""
    s = sound(name)
    return any(s[:n] in known_stems() and (n == len(s) or s[n:] in CASES) for n in range(2, len(s) + 1))


@functools.lru_cache(maxsize=1)
def common_words():
    """Words the library's summaries write in lower case, so a capital at the start of a sentence is no name."""
    seen = collections.Counter(w for r in rows(SUMMARIES) for w in WORD.findall(r.get("a") or "") if w[0].islower())
    words = {w for w, n in seen.items() if n > 1}
    # Other forms of the same words, as vévodova of vévoda and úhledná of úhledný, are rare in the summaries themselves.
    stems = {w[:-1] for w in words if len(w) > 5} | {w for w in words if len(w) > 4}
    return words | {s + e for s in stems for e in ENDINGS}


@functools.lru_cache(maxsize=1)
def names_seen():
    """Words the summaries write with a capital inside a sentence."""
    return {w for r in rows(SUMMARIES) for w in re.findall(r"(?<=[^\W\d_] )[^\W\d_]+", r.get("a") or "") if w[0].isupper()}


def known_text(item):
    return " ".join(filter(None, [*item["en"].values(), item.get("summary"), item.get("title"), item.get("original"),
                                  item.get("author"), *item.get("volumes", [])]))


def unknown_names(text, item, common=None, names=None):
    """Capitalised words neither source has. One that opens a sentence counts only when the summaries know it as a name."""
    common = common_words() if common is None else common
    names = names_seen() if names is None else names
    known, out = {k for k in WORD.findall(known_text(item)) if k[0].isupper()}, set()
    for m in WORD.finditer(text):
        w, before = m.group(0), text[:m.start()].rstrip(" „‚(–")
        opens = not before or before[-1] in ".!?…:“‘"
        if (w[0].isupper() and not w.isupper() and w.lower() not in common and not (opens and w not in names)
                and not known_form(w) and not any(related(w, k) for k in known)):
            out.add(w)
    return sorted(out)


def copied(text, summary):
    """The first run of COPIED_WORDS words the text shares with the library's summary."""
    a, b = ([w.lower() for w in WORD.findall(t or "")] for t in (text, summary))
    runs = {tuple(b[i:i + COPIED_WORDS]) for i in range(len(b) - COPIED_WORDS + 1)}
    return next((" ".join(a[i:i + COPIED_WORDS]) for i in range(len(a) - COPIED_WORDS + 1)
                 if tuple(a[i:i + COPIED_WORDS]) in runs), None)


def tidy(text):
    text = re.sub(r"\s+", " ", text).strip().replace("...", "…")
    return re.sub(r" [-—] |(?<=\w)—(?=\w)", " – ", text)


def problems(field, text, item, common=None, names=None):
    """Why a Czech text would be refused, or an empty list."""
    if not isinstance(text, str):
        return ["no text"]
    if not text.strip():
        return [] if field in MAY_BE_EMPTY else ["empty"]
    out, (low, high) = [], LIMITS[field]
    if not low <= len(text) <= high:
        out.append(f"length {len(text)} outside {low}-{high}")
    if field in ONE_SENTENCE and SENTENCE_END.search(text):
        out.append("more than one sentence")
    if not re.search(r"[.!?…][“‘)]?$", text):
        out.append("no full stop at the end")
    # A title in the original language is not English left in.
    bare = re.sub(r"„[^“]*“", " ", text)
    for t in sorted(filter(None, [item.get("title"), item.get("original"), *item.get("volumes", [])]), key=len, reverse=True):
        for name in t.split(" / "):
            bare = bare.replace(name, " ")
    english = sorted({w for w in WORD.findall(bare) if w in ENGLISH})
    if len(english) > 1:
        out.append(f"English left in: {', '.join(english)}")
    if len(text) > 90 and accents(bare) * 40 < len(bare):
        out.append("accents missing")
    if re.search(r"[\"”«»]", text) or text.count("„") != text.count("“") or text.count("‚") != text.count("‘"):
        out.append("quotation marks other than „…“ and ‚…‘")
    if ADDRESS.search(bare):
        out.append(f"addresses the reader: {ADDRESS.search(bare).group(0)!r}")
    if OWNER.search(bare):
        out.append(f"speaks of the owner or of scores: {OWNER.search(bare).group(0)!r}")
    run = copied(text, item.get("summary"))
    if run:
        out.append(f"copied from the summary: {run!r}")
    unknown = unknown_names(text, item, common, names)
    if unknown:
        out.append(f"{NAMES_WARNING}: {', '.join(unknown)}")
    return out


# ---------------------------------------------------------------- the files

def path_of(part):
    return f"{OUT}/{part}.jsonl"


def in_file(part, path):
    return {tuple(r[f] for f in PARTS[part]): r for r in rows(path)} if os.path.exists(path) else {}


def written(part):
    return {**in_file(part, path_of(part)), **(in_file(part, WIDER) if part == "shelf" else {})}


def write(path, records):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def save(part, records):
    """A book of the shelf stays in the file that has it; a new one goes to WIDER."""
    first = set(records)
    if part == "shelf":
        first &= set(in_file(part, path_of(part))) - set(in_file(part, WIDER))
        if len(first) < len(records) or os.path.exists(WIDER):
            write(WIDER, [records[k] for k in sorted(set(records) - first)])
    write(path_of(part), [records[k] for k in sorted(first)])


def ref(part, ident):
    return f"{part}:{'|'.join(ident)}"


def deref(text):
    part, _, rest = (text or "").partition(":")
    return part, tuple(rest.split("|"))


def fields_of(item):
    return [*(["blurb"] if item.get("blurbFrom") else []), *item["en"]]


def record(part, ident, texts, item):
    r = {**dict(zip(PARTS[part], ident)),
         **{f: texts[f] for f in fields_of(item) if not item.get("blurbFrom") or texts.get(f)}}
    if part == "shelf":
        r["src"] = "library" if item.get("blurbFrom") else "en+library" if item.get("summary") else "en"
    return r


def line_problems(line, item, common=None, names=None):
    """A book without an English blurb needs a Czech one; its other texts may wait."""
    fields = [f for f in fields_of(item) if f == "blurb" or not item.get("blurbFrom") or line.get(f)]
    extra = set(line) - {"id"} - set(fields)
    out = [f"{f}: not in the English data" for f in sorted(extra) if line[f]]
    return out + [f"{f}: {p}" for f in fields for p in problems(f, line.get(f), item, common, names)]


# ---------------------------------------------------------------- commands

def status(_):
    for part, items in sources().items():
        have = written(part)
        print(f"{part}: {sum(1 for i in items if i in have)} of {len(items)} written")


def pick(items, n, seed):
    """n of the items, the genres taking turns."""
    order = sorted(items)
    random.Random(seed).shuffle(order)
    groups = collections.defaultdict(list)
    for i in order:
        groups[items[i].get("genre")].append(i)
    out = []
    while len(out) < n and any(groups.values()):
        out += [g.pop() for _, g in sorted(groups.items(), key=lambda x: str(x[0])) if g]
    return out[:n]


def batches(a):
    items, have = sources()[a.part], {} if a.redo else written(a.part)
    todo = {i: x for i, x in items.items() if i not in have}
    order = pick(todo, a.sample, a.seed) if a.sample else sorted(todo)
    os.makedirs(a.outdir, exist_ok=True)
    for n in range(0, len(order), a.size):
        path = f"{a.outdir}/{a.part}_{n // a.size:03d}.jsonl"
        chunk = order[n:n + a.size]
        write(path, [{"id": ref(a.part, i), **{k: v for k, v in items[i].items() if v}} for i in chunk])
        print(path, len(chunk))


def lint(a):
    asked = [r["id"] for r in rows(a.batch)]
    lines = {r.get("id"): r for r in rows(a.written)}
    bad = [f"{i}: missing" for i in asked if i not in lines] + [f"{i}: not in the batch" for i in lines if i not in asked]
    for i in asked:
        part, ident = deref(i)
        if i in lines:
            line = {f: tidy(t) if isinstance(t, str) and f != "id" else t for f, t in lines[i].items()}
            bad += [f"{i}: {p}" for p in line_problems(line, sources()[part][ident])]
    print("\n".join(bad) or f"{len(asked)} lines, clean")
    return bool(bad)


def merge(a):
    have, bad, notes, kept, done = {p: written(p) for p in PARTS}, [], [], 0, collections.Counter()
    for path in a.files:
        for line in rows(path):
            part, ident = deref(line.get("id"))
            item = sources().get(part, {}).get(ident)
            if not item:
                bad.append(f"{line.get('id')}: not in the English data")
                continue
            line = {f: tidy(t) if isinstance(t, str) and f != "id" else t for f, t in line.items()}
            if item.get("blurbFrom"):
                line.update({f: have[part].get(ident, {}).get(f) for f in fields_of(item) if not line.get(f)})
            found = line_problems(line, item)
            why = [p for p in found if NAMES_WARNING not in p]
            notes += [f"{line['id']}: {p}" for p in found if p not in why]
            if why:
                bad += [f"{line['id']}: {p}" for p in why]
            elif ident in have[part] and not a.force:
                kept += 1
            else:
                have[part][ident] = record(part, ident, line, item)
                done[part] += 1
    os.makedirs(OUT, exist_ok=True)
    for part in done:
        save(part, have[part])
    print(f"merged {sum(done.values())} {dict(done)}, kept existing {kept}, problems {len(bad)}")
    print("\n".join(["  ! " + b for b in bad] + ["  ? merged, " + n for n in notes]))
    return bool(bad)


def with_accents(title, record_title):
    """The title with the record's accents, or None when they differ in more than accents."""
    title, other = (unicodedata.normalize("NFC", t) for t in (title, re.sub(r"[\s/:.;]+$", "", record_title)))
    if len(title) != len(other) or plain(title) != plain(other) or accents(other) <= accents(title):
        return None
    return "".join(o.upper() if t.isupper() else o.lower() for t, o in zip(title, other))


def same_author(a, b):
    """Whether two spellings share a surname: Kiley Reid and Reidová, Kiley."""
    a, b = ([w for w in WORD.findall(plain(x)) if len(w) > 3] for x in (a, b))
    return any(x.startswith(y) or y.startswith(x) for x in a for y in b)


def accent_fixes(books, records):
    """[{"key", "czTitle"}] for the books whose title only lacks the accents the library record has."""
    by_title = collections.defaultdict(list)
    for r in records:
        by_title[plain(re.sub(r"[\s/:.;]+$", "", r.get("t") or ""))].append(r)
    out = []
    for b in books:
        title = b.get("czTitle") or b["title"]
        found = by_title.get(plain(title), [])
        # A long title is the same book even when the record names a translator or an illustrator.
        found = [r["t"] for r in found if same_author(r.get("a") or "", b["author"])] or \
                [r["t"] for r in found if not r.get("a") or len(title.split()) > 2]
        fixed = {with_accents(title, t) for t in found}
        if None not in fixed and len(fixed) == 1:
            out.append({"key": b["key"], "czTitle": fixed.pop()})
        elif fixed - {None}:
            print(f"left alone, the records disagree: {title!r} {sorted(set(found))}", file=sys.stderr)
    return sorted(out, key=lambda r: r["key"])


def titles(_):
    fixes = accent_fixes(load(CACHE)["books"], rows(TRIAGE))
    os.makedirs(OUT, exist_ok=True)
    write(f"{OUT}/titles.jsonl", fixes)
    print(f"{len(fixes)} titles")


def check(_):
    bad, empty = [], 0
    for part, items in sources().items():
        have = written(part)
        bad += [f"{ref(part, i)}: missing" for i in items if i not in have]
        for ident, r in have.items():
            name, item = ref(part, ident), items.get(ident)
            if not item:
                bad.append(f"{name}: not in the English data")
                continue
            texts = {f: t for f, t in r.items() if f not in PARTS[part] and f != "src"}
            empty += sum(1 for t in texts.values() if not t)
            bad += [f"{name}: {p}" for p in line_problems(texts, item)]
    path = f"{OUT}/titles.jsonl"
    keys = {b["key"] for b in load(CACHE)["books"]}
    if os.path.exists(path):
        bad += [f"titles:{r['key']}: no such book" for r in rows(path) if r["key"] not in keys]
    print("\n".join(bad))
    print(f"{len(bad)} problems, {empty} notes left empty on purpose")
    return bool(bad)


def proof(a):
    items, have = sources()["shelf"], written("shelf")
    for ident in pick({i: x for i, x in items.items() if i in have}, a.n, a.seed):
        x = items[ident]
        print(f"## {ident[0]} | {x['title']} | {x['author']} | {x['genre']}\nSUMMARY {x['summary']}")
        for f in fields_of(x):
            print(f"{f} EN {x['en'].get(f)}\n{f} CS {have[ident].get(f)}")
        print()


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("status", "titles", "check"):
        sub.add_parser(name)
    s = sub.add_parser("batches")
    s.add_argument("outdir"), s.add_argument("--part", choices=PARTS, default="shelf")
    s.add_argument("--size", type=int, default=60), s.add_argument("--sample", type=int, default=0)
    s.add_argument("--seed", type=int, default=1), s.add_argument("--redo", action="store_true")
    s = sub.add_parser("lint")
    s.add_argument("batch"), s.add_argument("written")
    s = sub.add_parser("merge")
    s.add_argument("files", nargs="+"), s.add_argument("--force", action="store_true")
    s = sub.add_parser("proof")
    s.add_argument("n", type=int, nargs="?", default=60), s.add_argument("--seed", type=int, default=2)
    a = ap.parse_args()
    sys.exit(globals()[a.cmd](a))


if __name__ == "__main__":
    main()
