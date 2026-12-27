"""Mechanics for the /book-deep skill: pick candidates, brief a dive, record what it found.

    python tools/deep.py select --genre fantasy --route cz [--limit 15]
    python tools/deep.py payload <outdir> <key> [<key> ...]
    python tools/deep.py record [--check] [--again] <dossier.json> [...]

`select` lists undived candidates best-first with their series and prereq, because
whether a volume can be read next is a judgement the cache cannot make on its own:
most rows carry no `prereq`. `payload` writes the per-book brief a dive subagent
reads. `record` validates each returned dossier and, only if every file passes,
corrects the book's markers in book-taste.jsonl and writes its line in
book-deep.jsonl; the score follows from the markers. `--again` replaces the line of
a book dived before. book-deep.jsonl keeps whatever newline it has on disk.
"""
import argparse, datetime, io, json, sys

import readlog
import similarity
import taste

DEEP, CACHE, MEDIA, PROFILES = "book-deep.jsonl", "book-cache.json", "book-media.json", "book-profiles.jsonl"
TAGS = {"exploration"}
# Must match PROFILE_TAGS and GENRE_TAGS in index.html: read from the similarity profiles, not book-cache.json.
# A book gets the tag when one of the (profile tag, tags it must not have[, least weight]) rules matches,
# or its genre is in GENRE_TAGS.
NOT_MODERN = {"ancient", "medieval", "pseudo-medieval", "early-modern", "nineteenth-century",
              "secondary-world", "space", "alien-world", "far-future"}
PROFILE_TAGS = {
    "ancient": [("ancient", set())], "medieval": [("medieval", set())],
    "medieval-fantasy": [("pseudo-medieval", set())],
    "modern-war": [("ww1", set()), ("ww2", set()), ("war-novel", NOT_MODERN)], "ww2": [("ww2", set())],
    "holocaust": [("holocaust", set())], "communist-era": [("communist-era", set())], "space": [("space", set())],
    "big-questions": [(t, set()) for t in ("memoir", "biography", "popular-science", "essays", "faith-nonfiction")],
    "true-story": [(t, set(), 2) for t in ("memoir", "biography", "history-nonfiction")] + [("true-story", set())],
    "inner-life": [("inner-life", set())],
    "first-person": [("first-person", set())],
}
GENRE_TAGS = {"ideas": "big-questions"}
NOT_INTROSPECTIVE = {"thriller", "popular-science", "for-children"}


def read(p):
    return io.open(p, encoding="utf-8", newline="").read()


def write(p, text):
    io.open(p, "w", encoding="utf-8", newline="").write(text)


def split(text):
    nl = "\r\n" if "\r\n" in text else "\n"
    return text.split(nl), nl


def books():
    return {b["key"]: b for b in json.loads(read(CACHE))["books"]}


def dossiers():
    return {d["key"]: d for d in map(json.loads, filter(str.strip, split(read(DEEP))[0])) if "key" in d}


def profile_tags(cache):
    lines, _ = split(read(PROFILES))
    profiles = (json.loads(l) for l in lines[1:] if l.strip())
    out = {}
    for p in profiles:
        if p.get("id", "").startswith("c:"):
            key, tags = p["id"][2:], p.get("tags", {})
            form = cache.get(key, {}).get("form")
            out[key] = lifted(tags) | ({"introspective"} if introspective(tags, form) else set())
    return out


# Must match isIntrospective() in index.html.
def introspective(tags, form):
    return tags.get("psychological", 0) >= 2 and (
        "inner-life" in tags or (form != "nonfiction" and not tags.keys() & NOT_INTROSPECTIVE))


def lifted(tags):
    return {c for c, rules in PROFILE_TAGS.items()
            if any(tags.get(t, 0) >= (least[0] if least else 1) and not tags.keys() & no for t, no, *least in rules)}


def fresh(route, ttl):
    if route.get("state") != "verified" or not route.get("checked"):
        return False
    age = (datetime.date.today() - datetime.date.fromisoformat(route["checked"])).days
    return age <= ttl


def select(a):
    cache = books()
    ttl = json.loads(read(CACHE))["_ttlDays"]
    ptags, themes = profile_tags(cache), TAGS | set(PROFILE_TAGS) | {"introspective"}
    reviewed = {r["key"] for r in readlog.rows(kind="c")}
    dived, pred, rows = dossiers(), taste.shelf_scores(), []
    for key, b in cache.items():
        p = pred[key]
        if p["score"] is None or key in dived or key in reviewed:
            continue
        tags = set(b.get("tags") or []) | ptags.get(key, set()) | {GENRE_TAGS.get(b.get("genre"))}
        if a.genre in themes and a.genre not in tags:
            continue
        genre = None if a.genre in themes else a.genre
        if any(v and b.get(f) != v for f, v in (("genre", genre), ("form", a.form), ("audience", a.audience))):
            continue
        cz = fresh(b.get("cz", {}), ttl.get("cz.verified", 180))
        en = fresh(b.get("enAudio", {}), ttl.get("enAudio.verified", 30))
        if not {"cz": cz, "en": en, "either": cz or en}[a.route]:
            continue
        rows.append((p["score"], key, b, p["parts"]))
    rows.sort(key=lambda r: -r[0])
    for score, key, b, parts in rows[:a.limit]:
        print(f"{score:3} {key} | {b.get('czTitle') or b.get('title')} | {b.get('author')}"
              f" | series {b.get('series')} | prereq {b.get('prereq')} | "
              + ", ".join(f"{t} {x:+.0f}" for t, x in parts[:5]))


def payload(a):
    cache, pred, marks = books(), taste.shelf_scores(), taste.load_taste()
    media, known = json.loads(read(MEDIA)).get("media", {}), similarity.notes(cache.values())
    for k in a.keys:
        b = cache[k]
        brief = {
            "key": k, "score": pred[k]["score"], "m": marks.get("c:" + k, {}).get("m", {}),
            "cache": {f: b.get(f) for f in ("title", "czTitle", "author", "series", "flags", "prereq",
                                            "genre", "form", "audience")},
            "czEdition": {f: b.get("cz", {}).get(f) for f in ("publisher", "year", "translator")},
            "blurb": media.get(k, {}).get("blurb"), "notes": known.get(k),
        }
        write(f"{a.outdir}/{k}.json", json.dumps(brief, ensure_ascii=False, indent=1))
        print(k, "->", f"{a.outdir}/{k}.json")


def problems(d, markers, marks, keys, dived, again):
    if d.get("key") not in keys:
        return ["not on the shelf"]
    m, ev, old = d.get("m") or {}, d.get("evidence") or {}, marks.get("c:" + d["key"], {}).get("m", {})
    out = ["already dived (--again replaces it)"] if d["key"] in dived and not again else []
    out += [f"unknown marker {t}" for t in {*m, *ev} if t not in markers]
    out += [f"{t} strength {s!r}" for t, s in m.items() if s not in (1, 2, 3)]
    out += [f"{t} was {old.get(t, 'not set')}, now {m.get(t, 'not set')}, without evidence"
            for t in sorted({*m, *old}) if m.get(t) != old.get(t) and t not in ev]
    out += [f"{t}: evidence without a note" for t, e in ev.items() if not e.get("note")]
    out += [f"{t} blocks the book and has no source" for t in m
            if markers.get(t, {}).get("kind") == "veto" and not (ev.get(t) or {}).get("src")]
    if not d.get("readingOrder"):
        out.append("no readingOrder")
    return out


def record(a):
    today = datetime.date.today().isoformat()
    markers, vd = taste.vocabulary()
    marks, keys, dived, before = taste.load_taste(), books().keys(), dossiers(), taste.shelf_scores()
    found = [json.loads(read(p)) for p in a.files]
    bad = False
    for d in found:
        pr = problems(d, markers, marks, keys, dived, a.again)
        print(d.get("key"), "OK" if not pr else pr)
        bad = bad or bool(pr)
    if bad or a.check:
        return 1 if bad else 0

    old = {d["key"]: marks.get("c:" + d["key"], {}).get("m", {}) for d in found}
    for d in found:
        marks["c:" + d["key"]] = {"id": "c:" + d["key"], "m": dict(sorted(d["m"].items())), "vd": vd}
    taste.save_taste(marks)
    after, added = taste.shelf_scores(), []
    for d in found:
        k = d["key"]
        added.append(json.dumps({"key": k, "at": today, "pre": {"score": before[k]["score"], "m": old[k]},
                                 "score": after[k]["score"], "m": d["m"], "evidence": d.get("evidence") or {},
                                 "readingOrder": d["readingOrder"]}, ensure_ascii=False))
        print(k, before[k]["score"] or before[k]["veto"], "->", after[k]["score"] or after[k]["veto"])
    lines, nl = split(read(DEEP))
    kept = [l for l in lines if l.strip() and json.loads(l).get("key") not in old]
    write(DEEP, nl.join(kept + added) + nl)
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--genre"), s.add_argument("--form"), s.add_argument("--audience")
    s.add_argument("--route", choices=["cz", "en", "either"], default="either")
    s.add_argument("--limit", type=int, default=15)
    s.set_defaults(fn=select)
    s = sub.add_parser("payload")
    s.add_argument("outdir"), s.add_argument("keys", nargs="+")
    s.set_defaults(fn=payload)
    s = sub.add_parser("record")
    s.add_argument("--check", action="store_true"), s.add_argument("--again", action="store_true")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=record)
    a = p.parse_args()
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
