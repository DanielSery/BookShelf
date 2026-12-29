"""The libraries and which books each holds, from the two files tools/holdings.py keeps.

    data/libraries.json     {"at": oldest date of a matched book, "libraries": [...],
                            "missed": [key of a book looked up without a sure match, ...]}
    data/held/<code>.json   [book key, ...] that this library holds in any edition
    data/ebooks.json        {book key: record id of the e-book libraries lend through Palmknihy}
    data/popular.json       {book key: number of libraries that hold it in print}; a key that is not here is unknown
    data/where/<nn>.json    {book key: [{"r": record id, "l": [index in libraries, ...], "y": year,
                            "m": [record id at a home library, merged into r, ...]}, ...]}; unknown y or m left out

Standard library only, so it does not import tools/holdings.py.
"""
import base64
import json
from pathlib import Path

from build_site import CHUNKS, chunk

ROOT = Path(__file__).resolve().parents[2]


def indexes(bits: str) -> list[int]:
    return [8 * n + i for n, byte in enumerate(base64.b64decode(bits)) for i in range(8) if byte >> i & 1]


def build(out: Path, root: Path = ROOT) -> None:
    libraries = json.loads((root / "book-libraries.json").read_text(encoding="utf-8"))["libraries"]
    entries = json.loads((root / "book-holdings.json").read_text(encoding="utf-8"))
    matched = {key: entry for key, entry in entries.items() if "miss" not in entry}

    held = {library["code"]: [] for library in libraries}
    popular, where = {}, {f"{n:02d}": {} for n in range(CHUNKS)}
    for key, entry in matched.items():
        editions = [{"r": record, "l": indexes(bits)} for record, bits in zip(entry["r"], entry["h"], strict=True)]
        for name in ("y", "m"):
            for edition, value in zip(editions, entry[name], strict=True) if name in entry else ():
                if value:
                    edition[name] = value
        anywhere = sorted({i for edition in editions for i in edition["l"]})
        for i in anywhere:
            held[libraries[i]["code"]].append(key)
        popular[key] = len(anywhere)
        where[chunk(key)][key] = editions

    files = {"libraries": {"at": min((e["at"] for e in matched.values()), default=None), "libraries": libraries,
                           "missed": [key for key, entry in entries.items() if "miss" in entry]},
             "ebooks": {key: entry["e"] for key, entry in entries.items() if "e" in entry},
             "popular": popular}
    files |= {f"held/{code}": keys for code, keys in held.items()}
    files |= {f"where/{number}": books for number, books in where.items()}
    for name, content in files.items():
        path = out / "data" / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
