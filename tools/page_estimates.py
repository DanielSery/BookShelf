"""Build book-estimates-page.jsonl: the few fields of book-estimates.jsonl the published page needs.

The notes and dependencies are about nine tenths of book-estimates.jsonl, and the page shows none of them.
On this PC the page reads book-estimates.jsonl itself, so only the published site can fall behind.

    python tools/page_estimates.py build
    python tools/page_estimates.py check     exit 1 when the built file is out of date
"""
import io
import json
import sys

EST, OUT = "book-estimates.jsonl", "book-estimates-page.jsonl"
FIELDS = ("key", "t", "est", "blocked", "depth", "risks")
README = {"_readme": "The fields of book-estimates.jsonl the published page needs. Built by "
                     "tools/page_estimates.py build; never edit it by hand."}


def rows(path):
    return [json.loads(l) for l in io.open(path, encoding="utf-8") if l.strip()]


def wanted():
    return [README] + [{k: r[k] for k in FIELDS if k in r} for r in rows(EST) if "key" in r]


def build():
    want = wanted()
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in want)
    print(f"wrote {OUT}: {len(want) - 1} books")


def check():
    try:
        have = rows(OUT)
    except FileNotFoundError:
        have = None
    if have != wanted():
        sys.exit(f"{OUT} is out of date: run python tools/page_estimates.py build")
    print(f"{OUT} is up to date")


if __name__ == "__main__":
    commands = {"build": build, "check": check}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
