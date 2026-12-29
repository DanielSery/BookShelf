"""Assemble the published site in a folder.

    python tools/build_site.py [--out _site]

Copies the page's own files and the data files it loads, lets each module in tools/site_parts/
write its files under data/, then puts a content hash into the name of every file there and
lists them in data/manifest.json. Python standard library only: the Pages workflow installs nothing.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import pkgutil
import shutil
import sys
import tempfile
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import site_parts  # noqa: E402

# Only what is named here is published. The repository also holds raw catalogue files and
# personal notes, so a new file stays private until it is added.
PAGE_FILES = ("*.html", "*.js", "manifest.webmanifest")
PAGE_FOLDERS = ("icons", "css", "fonts", "vendor")
PAGE_DATA = (
    "book-cache.json", "book-media.json", "book-rejects.jsonl", "book-read-facets.json",
    "book-origin.json", "book-deep.jsonl", "book-similarity.json", "book-series.json",
    "book-worlds.json", "book-markers.json", "book-taste.jsonl", "book-reviews.json",
    "book-profiles.jsonl",
)

MANIFEST = "manifest.json"
CHUNKS = 64


class BuildError(Exception):
    pass


def chunk(key: str) -> str:
    """The two-digit number of the file a book is in, the same however many books there are.

    32-bit FNV-1a over the key's UTF-8 bytes, modulo CHUNKS, so that the page can compute it too.
    """
    h = 0x811C9DC5
    for byte in key.encode("utf-8"):
        h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return f"{h % CHUNKS:02d}"


def copy_page(out: Path, root: Path) -> None:
    if not (root / "index.html").is_file():
        raise BuildError(f"no index.html in {root}")
    files = [p for pattern in PAGE_FILES for p in root.glob(pattern)]
    for folder in PAGE_FOLDERS:
        files += [p for p in (root / folder).rglob("*") if p.is_file()]
    for name in PAGE_DATA:
        if not (root / name).is_file():
            raise BuildError(f"{name} is on the list of published files but does not exist")
        files.append(root / name)
    for src in files:
        dest = out / src.relative_to(root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def site_modules() -> list:
    names = sorted(m.name for m in pkgutil.iter_modules(site_parts.__path__))
    return [importlib.import_module(f"site_parts.{name}") for name in names]


def hash_names(data: Path) -> dict[str, str]:
    """Rename every file under data/ to carry its content hash, and write the manifest."""
    if (data / MANIFEST).exists():
        raise BuildError(f"data/{MANIFEST} is written by the build, not by a module")
    data.mkdir(parents=True, exist_ok=True)
    names = {}
    for path in sorted(p for p in data.rglob("*") if p.is_file()):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:10]
        hashed = path.with_name(f"{path.stem}.{digest}{path.suffix}")
        names[path.relative_to(data).as_posix()] = hashed.relative_to(data).as_posix()
        path.rename(hashed)
    (data / MANIFEST).write_text(
        json.dumps(names, ensure_ascii=False, indent=0, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    return names


def _retry(action) -> None:
    """Windows refuses to replace a file while serve.py is sending it."""
    for wait in (0.1, 0.3, 1, None):
        try:
            return action()
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def sync(built: Path, out: Path) -> None:
    """Make out equal to built, touching only what differs, as serve.py may be serving out."""
    marker = out / "data" / MANIFEST
    if out.exists() and any(out.iterdir()):
        if not marker.is_file():
            raise BuildError(f"{out} is not empty and was not made by this build; "
                             f"delete it or choose another --out")
    else:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("{}\n", encoding="utf-8")

    files = {p.relative_to(built) for p in built.rglob("*") if p.is_file()}
    # The manifest goes last: until then it must name files that still exist.
    for rel in sorted(files, key=lambda r: (r.name == MANIFEST, r)):
        src, dest = built / rel, out / rel
        if dest.is_file() and src.read_bytes() == dest.read_bytes():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        shutil.copy2(src, part)
        _retry(lambda: os.replace(part, dest))
    for path in sorted(out.rglob("*"), reverse=True):
        if path.is_dir():
            if not any(path.iterdir()):
                path.rmdir()
        elif path.relative_to(out) not in files:
            _retry(path.unlink)


def build_site(out: Path, root: Path = ROOT, modules: list | None = None) -> None:
    with tempfile.TemporaryDirectory(prefix="book-site-") as tmp:
        built = Path(tmp) / "site"
        built.mkdir()
        copy_page(built, root)
        for module in site_modules() if modules is None else modules:
            module.build(built)
        hash_names(built / "data")
        sync(built, out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "_site")
    args = ap.parse_args()
    out = args.out.resolve()
    try:
        build_site(out)
    except BuildError as err:
        print(f"build_site: {err}", file=sys.stderr)
        return 1
    files = [p for p in out.rglob("*") if p.is_file()]
    print(f"{out}: {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
