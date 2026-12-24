"""Write book-spines.json: the colour and page count each book's spine is drawn with on the shelf view.

Run from the repo root:  python tools/spines.py

For every candidate (book-media.json `media`) and read book (`readMedia`) it takes
  c  the main colour of the cover the GitHub Pages copy shows: coverOL where `cover` is on
     obalkyknih.cz, which that copy cannot load (index.html coverSrc);
  p  the page count from book-catalog.jsonl, matched on title and author.
A book with neither is left out; the page draws it in its genre's colour at a standard thickness.

Covers are downloaded once into a cache under the system temp folder, so a rerun only
fetches covers that changed.
"""
import collections
import concurrent.futures
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.request

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "book-cache.json")
MEDIA = os.path.join(ROOT, "book-media.json")
REVIEWS = os.path.join(ROOT, "book-reviews.json")
CATALOG = os.path.join(ROOT, "book-catalog.jsonl")
OUT = os.path.join(ROOT, "book-spines.json")
COVERS = os.path.join(tempfile.gettempdir(), "bookshelf-covers")
UA = {"User-Agent": "book-shelf/1.0 (personal reading list)"}

README = (
    "Spine colour (c, the main colour of the cover the GitHub Pages copy shows) and page count "
    "(p, from book-catalog.jsonl) for the shelf view, keyed like book-media.json's media and "
    "readMedia. Fully regenerable: run tools/spines.py. A book with neither is left out."
)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def load_catalog():
    by_title = collections.defaultdict(list)
    for line in io.open(CATALOG, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("pages") and "~" in r.get("k", ""):
            t, a = r["k"].split("~", 1)
            by_title[t].append((a, r["pages"]))
    return by_title


def pages_of(by_title, titles, author):
    """The exact author first, then the surname within the catalogue's author.

    Keys are cut like fetch-annotations.py workkey(): title to 48 characters, author to 32.
    """
    a = norm(author)[:32]
    surname = a.split("-")[-1] if a else ""
    for t in titles:
        rows = by_title.get(norm(t)[:48])
        if not rows:
            continue
        exact = [p for ra, p in rows if ra == a]
        named = [p for ra, p in rows if surname and surname in ra.split("-")]
        hit = exact or named
        if hit:
            return sorted(hit)[len(hit) // 2]
    return None


def shown_cover(m):
    cover = m.get("cover") or ""
    return m.get("coverOL") if "obalkyknih.cz" in cover else cover or None


def fetch(url):
    path = os.path.join(COVERS, hashlib.sha1(url.encode()).hexdigest() + ".img")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                data = r.read()
            break
        except Exception as e:
            if attempt == 2:
                print(f"  cover failed: {url}: {e}", file=sys.stderr)
                return None
            time.sleep(2 + 3 * attempt)
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)
    time.sleep(0.15)
    return data


def main_colour(data):
    """The most common colour of the cover's middle, skipping near-white and near-black when anything else is there.

    The middle, because scans carry white or dark borders that would win on area alone.
    """
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None
    w, h = img.size
    if w < 10 or h < 10:
        return None
    img = img.crop((w // 10, h // 10, w - w // 10, h - h // 10))
    img.thumbnail((48, 72))
    q = img.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()
    counts = sorted(q.getcolors(), reverse=True)
    rgb = [tuple(pal[3 * i:3 * i + 3]) for _, i in counts]
    plain = [c for c in rgb if 28 < sum(c) / 3 < 232]
    r, g, b = (plain or rgb)[0]
    return f"#{r:02x}{g:02x}{b:02x}"


def main():
    os.makedirs(COVERS, exist_ok=True)
    cache = {b["key"]: b for b in json.load(io.open(CACHE, encoding="utf-8"))["books"]}
    media = json.load(io.open(MEDIA, encoding="utf-8"))
    reviews = json.load(io.open(REVIEWS, encoding="utf-8"))["reviews"]
    by_title = load_catalog()

    def titles_and_author(ns, key):
        if ns == "media":
            b = cache.get(key, {})
            return [t for t in (b.get("czTitle"), b.get("title")) if t], b.get("author") or ""
        rv = reviews.get("r:" + key, {})
        t = rv.get("title") or ""
        # Read titles carry the original in brackets: "Ozvěna věcí budoucích (An Echo of Things to Come)".
        return [x for x in [re.sub(r"\s*\(.*\)\s*$", "", t), *re.findall(r"\(([^)]*)\)", t), t] if x], rv.get("author") or ""

    urls = {shown_cover(m) for ns in ("media", "readMedia") for m in (media.get(ns) or {}).values()} - {None}
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for i, _ in enumerate(pool.map(fetch, sorted(urls)), 1):
            if i % 200 == 0:
                print(f"covers: {i} of {len(urls)}", flush=True)

    out, colours, page_hits = {}, 0, 0
    for ns in ("media", "readMedia"):
        rows = media.get(ns) or {}
        out[ns] = {}
        for key, m in sorted(rows.items()):
            entry = {}
            url = shown_cover(m)
            data = url and fetch(url)
            colour = data and main_colour(data)
            if colour:
                entry["c"] = colour
                colours += 1
            p = pages_of(by_title, *titles_and_author(ns, key))
            if p:
                entry["p"] = p
                page_hits += 1
            if entry:
                out[ns][key] = entry

    lines = ["{", f' "_readme": {json.dumps(README, ensure_ascii=False)},', ' "schema": 1,']
    for n, ns in enumerate(("media", "readMedia")):
        rows = out[ns]
        lines.append(f' "{ns}": {{')
        lines += [f'  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}' + ("," if j < len(rows) - 1 else "")
                  for j, (k, v) in enumerate(rows.items())]
        lines.append(" }" + ("," if n == 0 else ""))
    lines.append("}")
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    total = sum(len(media.get(ns) or {}) for ns in ("media", "readMedia"))
    print(f"{total} books: {colours} with a cover colour, {page_hits} with a page count -> {os.path.basename(OUT)}")


if __name__ == "__main__":
    main()
