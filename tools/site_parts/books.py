"""The shelf for the page: a small list with what the lists, search, filters and scores need, and the rest
in files the page loads when a screen needs them.

    data/list.json          one array per field, all in the same book order
    data/details/<nn>.json  texts, edition, notes and record links; a whole series is in one file
    data/search.json        the words of each book's description, for the search field
    data/similar.json       profile vectors and authors, for the similar lists
    data/worlds.json        the researched worlds, for the author map
    data/volumes.json       the ids of the volumes that are not on the shelf, by series

The Czech texts of texts-cs/ are laid over the English ones first (apply_texts).
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from build_site import CHUNKS, ROOT, chunk

# Bits of the `flags` arrays. Must match FLAG in data.js.
SIMILAR, AUTHOR_MAP, SIMILAR_AUTHORS, TIPS, NO_COVER, NO_BLURB = 1, 2, 4, 8, 16, 32

LONG_SERIES = 4  # volumes

TEXTS = ("blurb", "pitch", "treasure")
COVERS = (  # Must match COVER_URL in data.js.
    ("o", re.compile(r"https://cache\.obalkyknih\.cz/file/cover/(\d+)/preview510")),
    ("l", re.compile(r"https://covers\.openlibrary\.org/b/id/(\d+)-M\.jpg")),
)
VOLUME = ("id", "n", "title", "orig", "author", "cs", "in")
EDITION = ("recordUrl", "year", "translator", "publisher", "edition", "isbn", "branches")


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def _by_id(path: Path, field: str) -> dict[str, dict]:
    return {r["id"]: r[field] for r in _rows(path) if r.get("id")}


def with_lists(profiles: dict[str, dict], listed: dict[str, dict]) -> dict[str, dict]:
    """The profiles with the tags of book-lists.json, which no agent gives."""
    return {**profiles, **{i: {**profiles.get(i, {}), **dict.fromkeys(b["tags"], 3)} for i, b in listed.items() if b["tags"]}}


def load_shelf(root: Path) -> dict:
    media, origin = _load(root / "book-media.json"), _load(root / "book-origin.json")
    cache = _load(root / "book-cache.json")
    return {
        "books": cache["books"], "ttl": cache.get("_ttlDays", {}),
        "media": media["media"], "readMedia": media["readMedia"], "seriesMedia": media["seriesMedia"],
        "origin": origin["books"], "readOrigin": origin["read"],
        "readFacets": _load(root / "book-read-facets.json")["facets"],
        "series": _load(root / "book-series.json")["series"],
        "worlds": _load(root / "book-worlds.json")["worlds"],
        "sim": _load(root / "book-similarity.json"),
        "markers": _load(root / "book-markers.json")["markers"],
        "reviews": _load(root / "book-reviews.json")["reviews"],
        "taste": _by_id(root / "book-taste.jsonl", "m"),
        "profiles": with_lists(_by_id(root / "book-profiles.jsonl", "tags"), _load(root / "book-lists.json")["books"]),
    }


def apply_texts(shelf: dict, folder: Path) -> None:
    """Lay the Czech texts over the English ones, in place. A missing file or line leaves the English text.

    A book with a line takes all its texts from there, so that a card never mixes two languages.
    An empty note is written on purpose: it hides the English one.
    """
    media, books = shelf["media"], {b["key"]: b for b in shelf["books"]}
    for r in _rows(folder / "titles.jsonl"):
        if r["key"] in books:
            books[r["key"]]["czTitle"] = r["czTitle"]
    for r in _rows(folder / "shelf.jsonl") + _rows(folder / "wider.jsonl"):
        if r["key"] in media:
            kept = {f: v for f, v in media[r["key"]].items() if f not in TEXTS}
            media[r["key"]] = {**kept, **{f: r[f] for f in TEXTS if r.get(f)}}
    for r in _rows(folder / "read.jsonl"):
        if r["key"] in shelf["readMedia"]:
            shelf["readMedia"][r["key"]].update({f: r[f] for f in TEXTS if r.get(f)})
    for r in _rows(folder / "series.jsonl"):
        if "note" in r and r["id"] in shelf["series"]:
            shelf["series"][r["id"]]["note"] = r["note"]
        if r.get("treasure"):
            shelf["seriesMedia"].setdefault(r["id"], {})["treasure"] = r["treasure"]
    for r in _rows(folder / "worlds.jsonl"):
        place = _world_place(shelf["worlds"].get(r["world"]), r["path"])
        if place is not None:
            place["note"] = r["text"]


def _world_place(world: dict | None, path: str) -> dict | None:
    """What a path of worlds.jsonl names: lines/<id>/note, books/<id>/note, links/<n>/note, arcs/<n>/note, reading/note."""
    group, *at = path.split("/")[:-1]
    if world is None:
        return None
    if not at:
        return world.get(group)
    for n, x in enumerate(world.get(group) or []):
        if at[0] == (str(x["id"]) if group in ("lines", "books") else str(n)):
            return x
    return None


def read_titles(reviews: dict) -> dict[str, str]:
    """{key: title} of the books read before they were on the shelf. Must match readRows in data.js."""
    return {i[2:]: r.get("title") or "" for i, r in reviews.items()
            if i.startswith("r:") and "score" in r and not r.get("withdrawn")}


def grouping(shelf: dict) -> tuple[dict[str, str], dict[str, str]]:
    """{book key: series id} and {read key: series id}, for the series the page shows as one entry."""
    keys = {b["key"] for b in shelf["books"]}
    by_title = {title: key for key, title in read_titles(shelf["reviews"]).items()}
    series_of, read_series_of = {}, {}
    for sid, s in shelf["series"].items():
        if s["kind"] != "series":
            continue
        series_of.update({m["key"]: sid for m in s["members"] if m["key"] in keys})
        read_series_of.update({by_title[t]: sid for t in s["read"] if t in by_title})
        read_series_of.update({v["id"]: sid for v in s.get("others", ()) if v["id"] in by_title.values()})
    return series_of, read_series_of


def _numbers(s: dict) -> list:
    """The volume number of every shelf and read book of a series, None where it is not known."""
    own = {t.lower() for t in (s["name"], s.get("nameEn")) if t}
    numbers = [m["n"] for m in s["members"]]
    for title in s["read"]:
        m = re.match(r"(.*?)\s*#(\d+)(?:\s*[-–]\s*(\d+))?", title)
        if m and m[1].lower() in own:
            numbers += range(int(m[2]), int(m[3] or m[2]) + 1)
        else:
            numbers.append(None)
    return numbers


def volume_count(s: dict) -> int:
    """The volumes of a series, without the novellas and story collections numbered between two of them."""
    numbers = _numbers(s)
    whole = {n for n in numbers if n is not None and n == int(n)}
    known = int(max([s.get("volumes") or 0, *whole]))
    return known if s.get("volumes") else max(known, len(whole) + numbers.count(None))


def series_size(s: dict) -> int:
    """How many books the author map draws for a series without a researched world, unknown volumes included.

    Must match mapWorldFromSeries in map.js.
    """
    if s["kind"] == "universe":
        return len(s["members"]) + len(s["read"])
    numbers = _numbers(s)
    volumes = s.get("volumes") or 0
    if None in numbers:
        return max(len(numbers), volumes)
    last = int(max([volumes, *numbers]))
    return len(numbers) + sum(n not in numbers for n in range(1, last + 1))


def map_flags(shelf: dict) -> dict[str, int]:
    """{entry: SIMILAR | SIMILAR_AUTHORS | AUTHOR_MAP}, so that a card can draw its links without similar.json.

    An entry is c:<key>, r:<key>, s:<series> or rs:<series read volumes>, as in map.js. A volume has the bits of its series.
    """
    series_of, read_series_of = grouping(shelf)
    titles, keys = read_titles(shelf["reviews"]), {b["key"] for b in shelf["books"]}

    def entry(i: str) -> str:
        sid = (series_of if i[0] == "c" else read_series_of).get(i[2:])
        return i if sid is None else ("s:" if i[0] == "c" else "rs:") + sid

    ids = [b["id"] if b["id"][2:] in (keys if b["id"][0] == "c" else titles) else None for b in shelf["sim"]["books"]]
    author_of, members = {}, {}
    for a in shelf["sim"]["authors"]:
        members[a["name"]] = {entry(ids[i]) for i in a["books"] if ids[i]}
        author_of.update({e: a["name"] for e in members[a["name"]]})

    of_line, of_key, of_read, size = {}, {}, {}, {}
    for wid, w in shelf["worlds"].items():
        size[wid] = sum(b.get("count") or 1 for b in w["books"])
        of_line.update({line["id"]: wid for line in w["lines"]})
        of_key.update({b["key"]: wid for b in w["books"] if b.get("key")})
        of_read.update({b["read"]: wid for b in w["books"] if b.get("read")})
        if w["author"] in members:
            members[w["author"]].add("w:" + wid)
    for sid, s in shelf["series"].items():
        if sid in of_line:
            continue
        size["s:" + sid] = series_size(s)
        for m in s["members"]:
            of_key.setdefault(m["key"], "s:" + sid)
        for t in s["read"]:
            of_read.setdefault(t, "s:" + sid)

    def world(e: str) -> str | None:
        kind, i = e.split(":", 1)
        if kind in ("s", "rs"):
            return of_line.get(i, "s:" + i)
        return i if kind == "w" else of_key.get(i) if kind == "c" else of_read.get(titles[i])

    mapped = {}
    for name, entries in members.items():
        worlds = [world(e) for e in entries]
        mapped[name] = worlds.count(None) + sum(size[w] for w in set(worlds) - {None}) > 1
    out = {}
    for i in filter(None, ids):
        name = author_of.get(entry(i))
        out[i] = out[entry(i)] = SIMILAR | (SIMILAR_AUTHORS if name else 0) | (AUTHOR_MAP if mapped.get(name) else 0)
    return out


def cover_code(url: str | None) -> str | None:
    for letter, pattern in COVERS:
        m = pattern.fullmatch(url or "")
        if m:
            return letter + m[1]
    return url or None


def _columns(rows: list[dict]) -> dict[str, list]:
    return {name: [r[name] for r in rows] for name in rows[0]} if rows else {"key": []}


def book_list(shelf: dict) -> dict:
    flags = map_flags(shelf)
    tag_at = {t[0]: i for i, t in enumerate(shelf["sim"]["tags"])}
    marker_at = {m["id"]: i for i, m in enumerate(shelf["markers"])}
    dates = sorted({b["cz"]["checked"] for b in shelf["books"] if b["cz"].get("checked")})
    series_of, read_series_of = grouping(shelf)

    def tags(own: list[str] | None, sid: str | None) -> list[str] | None:
        long = sid is not None and volume_count(shelf["series"][sid]) >= LONG_SERIES
        return [*(own or []), "long-series"] if long else own

    # Each pair is one number, in the order of the source: the page adds the points up in that order.
    def weighted(at: dict[str, int], weights: dict[str, int] | None) -> list[int] | None:
        return None if weights is None else [at[t] * 3 + w - 1 for t, w in weights.items() if t in at]

    def common(i: str, media: dict) -> dict:
        gaps = (NO_COVER if not media.get("cover") and not media.get("coverNote") else 0) | (0 if media.get("blurb") else NO_BLURB)
        return {
            "cover": cover_code(media.get("cover")), "coverOL": cover_code(media.get("coverOL")),
            "markers": weighted(marker_at, shelf["taste"].get(i)), "profile": weighted(tag_at, shelf["profiles"].get(i)),
            "flags": flags.get(i, 0) | (TIPS if media.get("treasure") else 0) | gaps,
        }

    def book(b: dict) -> dict:
        cz, key = b["cz"], b["key"]
        before = [p["ref"] for p in b.get("prereq", []) if p.get("need") == "hard" and p.get("kind") in ("absent", "rejected")]
        return {
            "key": key, "title": b["title"], "czTitle": b.get("czTitle"), "author": b["author"], "series": b.get("series"),
            "genre": b.get("genre"), "form": b.get("form"), "audience": b.get("audience"),
            "origin": shelf["origin"].get(key, {}).get("orig"), "tags": tags(b.get("tags"), series_of.get(key)),
            "cz": cz.get("state"), "library": cz.get("library"),
            "checked": dates.index(cz["checked"]) if cz.get("checked") else None,
            "czEdition": 1 if b.get("czEdition") else 0, "english": (b.get("enText") or {}).get("level"),
            "before": before or None, **common("c:" + key, shelf["media"].get(key, {})),
        }

    def read(key: str) -> dict:
        facets = shelf["readFacets"].get(key, {})
        return {"key": key, **{f: facets.get(f) for f in ("genre", "form", "audience")},
                "tags": tags(facets.get("tags"), read_series_of.get(key)),
                "origin": shelf["readOrigin"].get(key, {}).get("orig"), **common("r:" + key, shelf["readMedia"].get(key, {}))}

    def series(sid: str, s: dict) -> dict:
        tips = TIPS if shelf["seriesMedia"].get(sid, {}).get("treasure") else 0
        return {
            "id": sid, "kind": s["kind"], "name": s["name"], "nameEn": s.get("nameEn"), "volumes": s.get("volumes"),
            "members": [[m["key"], m["n"]] for m in s["members"]], "read": s["read"], "readWhole": 1 if s.get("readWhole") else 0,
            "flags": flags.get("s:" + sid, 0) | tips, "readFlags": flags.get("rs:" + sid, 0) | tips,
            # The ids that readers could rate these books under before they came to the shelf.
            "was": {m["key"]: m["was"] for m in s["members"] if m.get("was")} or None,
        }

    return {
        "ttl": {k[3:]: days for k, days in shelf["ttl"].items() if k.startswith("cz.")}, "dates": dates,
        "markers": [{f: m[f] for f in ("id", "label", "kind", "prior", "shape", "topic") if f in m} for m in shelf["markers"]],
        "tags": [[i, label, group, *more] for i, _, label, group, *more in shelf["sim"]["tags"]],
        "books": _columns([book(b) for b in shelf["books"]]),
        "read": _columns([read(k) for k in read_keys(shelf)]),
        "series": _columns([series(sid, s) for sid, s in shelf["series"].items()]),
    }


def read_keys(shelf: dict) -> list[str]:
    return sorted({*read_titles(shelf["reviews"]), *shelf["readMedia"], *shelf["readFacets"]})


def _filled(fields: dict) -> dict:
    return {k: v for k, v in fields.items() if v not in (None, "", [], {})}


def details(shelf: dict) -> dict[str, dict]:
    """{nn: the texts and editions of its books}. A series card needs all its volumes, so they share its file."""
    series_of, read_series_of = grouping(shelf)
    out = {f"{n:02d}": {"books": {}, "read": {}, "series": {}} for n in range(CHUNKS)}

    def text(media: dict) -> dict:
        return _filled({f: media.get(f) for f in (*TEXTS, "isbn")})

    for b in shelf["books"]:
        key = b["key"]
        czed, copy = b.get("czEdition") or {}, b.get("enCopy") or {}
        out[chunk(series_of.get(key, key))]["books"][key] = _filled({
            "media": text(shelf["media"].get(key, {})), "cz": _filled({f: b["cz"].get(f) for f in EDITION}),
            "czEdition": _filled({f: czed.get(f) for f in ("title", "year", "source")}),
            "enCopy": _filled({f: copy.get(f) for f in ("recordUrl", "library", "year")}), "flags": b.get("flags"),
        })
    for key in read_keys(shelf):
        out[chunk(read_series_of.get(key, key))]["read"][key] = _filled({"media": text(shelf["readMedia"].get(key, {}))})
    for sid, s in shelf["series"].items():
        found = _filled({"note": s.get("note"), "treasure": shelf["seriesMedia"].get(sid, {}).get("treasure"),
                         "others": [_filled({f: v.get(f) for f in VOLUME}) for v in s.get("others", ())], "open": 1 if s.get("open") else None})
        if found:
            out[chunk(sid)]["series"][sid] = found
    return out


def volumes(series: dict) -> dict[str, list[str]]:
    """{series: ids of its volumes that are not on the shelf}"""
    return {sid: [v["id"] for v in s["others"]] for sid, s in series.items() if s.get("others")}


def plain(text: str) -> str:
    """Must match plain() in labels.js."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not "\u0300" <= c <= "\u036f").lower()


def search_words(shelf: dict) -> dict[str, str]:
    """{key: the words of its blurb and pitch}. The page looks for a part of a word, so one inside another is left out."""
    out = {}
    for b in shelf["books"]:
        media = shelf["media"].get(b["key"], {})
        words = sorted(set(plain(f"{media.get('blurb') or ''} {media.get('pitch') or ''}").split()))
        out[b["key"]] = " ".join(w for w in words if not any(w in other for other in words if other != w))
    return out


def similar(sim: dict) -> dict:
    return {
        "tags": [t[:4] for t in sim["tags"]], "facets": sim["facets"],
        "books": [{"id": b["id"], "v": [pair[:2] for pair in b["v"]]} for b in sim["books"]],
        "authors": [{"name": a["name"], "books": a["books"]} for a in sim["authors"]],
    }


def worlds(found: dict) -> dict:
    return {wid: {**w, "books": [{k: v for k, v in b.items() if k != "rejected"} for b in w["books"]]} for wid, w in found.items()}


def build(out: Path, root: Path = ROOT) -> None:
    shelf = load_shelf(root)
    apply_texts(shelf, root / "texts-cs")
    files = {
        "list.json": book_list(shelf), "search.json": search_words(shelf),
        "similar.json": similar(shelf["sim"]), "worlds.json": worlds(shelf["worlds"]), "volumes.json": volumes(shelf["series"]),
        **{f"details/{nn}.json": d for nn, d in details(shelf).items()},
    }
    for name, content in files.items():
        path = out / "data" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
