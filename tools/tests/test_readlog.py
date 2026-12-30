"""python -m unittest discover -s tools/tests"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import readlog  # noqa: E402

SERIES = {"nadace": {"kind": "series", "members": [{"key": "nadace", "n": 1}, {"key": "nadace-a-rise", "n": 2, "was": "foundation-and-empire"}],
                     "read": ["Nadace #9"], "others": [{"id": "druha-nadace-isaac-asimov", "n": 3, "title": "Druhá Nadace"}]}}
BOOKS = [{"key": "nadace-a-rise", "title": "Foundation and Empire", "czTitle": "Nadace a říše", "author": "Isaac Asimov"},
         {"key": "slepota", "title": "Ensaio sobre a cegueira", "czTitle": "Slepota", "author": "José Saramago"},
         {"key": "deti", "title": "Děti", "author": "A. Autor"}, {"key": "deti-2", "title": "Kinder", "czTitle": "Děti", "author": "A. Autor"},
         {"key": "druha", "title": "Druhá Nadace", "author": "Isaac Asimov"}, {"key": "stara", "title": "Stará", "author": "B"}]
SLUGS = [("Slepota", "José Saramago"), ("  Kdo, s koho? ", "Ø. Žluťoučký"), ("1984", "Orwell"), ("Ⅳ ½ — „Ách“", ""), ("Война и мир", "Лев Толстой"), ("dlouhý " * 40, "A")]


class Rows(unittest.TestCase):
    def rows(self, reviews, series=SERIES, **asked):
        with tempfile.TemporaryDirectory() as tmp:
            files = {"book-series.json": {"series": series}, "book-cache.json": {"books": BOOKS}, "book-read-facets.json": {"facets": {"stara-b": {"genre": "sf"}}},
                     "book-reviews.json": {"reviews": reviews}}
            for name, content in files.items():
                (Path(tmp) / name).write_text(json.dumps(content), encoding="utf-8")
            return [(r["id"], r["score"]) for r in readlog.rows(str(Path(tmp) / "book-reviews.json"), **asked)]

    def test_a_volume_that_came_to_the_shelf_counts_as_the_shelf_book(self):
        # Arrange
        given = {"c:nadace": {"score": "neutral"}, "r:foundation-and-empire": {"score": "endorse"}}
        # Act / Assert
        self.assertEqual(self.rows(given), [("c:nadace", 60), ("c:nadace-a-rise", 92)])
        self.assertEqual(self.rows(given, kind="r"), [])

    def test_without_was_the_ids_stay(self):
        given = {"c:nadace": {"score": "neutral"}, "r:foundation-and-empire": {"score": "endorse"}}
        self.assertEqual(self.rows({**given, "r:foundation-and-empire": {"score": "endorse", "title": "x"}}, series={}), [("c:nadace", 60), ("r:foundation-and-empire", 92)])

    def test_a_review_of_the_shelf_book_itself_wins(self):
        self.assertEqual(self.rows({"r:foundation-and-empire": {"score": "endorse"}, "c:nadace-a-rise": {"score": "oppose"}}), [("c:nadace-a-rise", 30)])

    def test_a_book_added_by_hand_is_found_by_either_title(self):
        for i in ("r:slepota-jose-saramago", "r:ensaio-sobre-a-cegueira-jose-saramago"):
            self.assertEqual(self.rows({i: {"score": None}}), [("c:slepota", None)], i)

    def test_was_comes_before_a_book_added_by_hand(self):
        given = {"r:nadace-a-rise-isaac-asimov": {"score": "oppose"}, "r:foundation-and-empire": {"score": "endorse"}}
        self.assertEqual(self.rows(given), [("c:nadace-a-rise", 92)])

    def test_an_id_of_two_books_of_a_volume_of_a_read_book_or_of_none_stays(self):
        given = {i: {"score": "neutral", "title": t} for i, t in (("r:deti-a-autor", "Děti"), ("r:druha-nadace-isaac-asimov", "Druhá Nadace"),
                                                               ("r:stara-b", "Stará"), ("r:nikde-nikdo", "Nikde"))}
        self.assertEqual(self.rows(given), [(i, 60) for i in given])
        self.assertEqual(self.rows({"r:slepota-jose-saramago": {"score": "neutral", "title": "Nadace #9"}}), [("r:slepota-jose-saramago", 60)])

    def test_the_log_itself_is_never_changed(self):
        # Arrange
        given = {"r:slepota-jose-saramago": {"score": "neutral"}}
        # Act
        self.rows(given)
        # Assert
        self.assertEqual(list(given), ["r:slepota-jose-saramago"])


class Slug(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_and_the_tool_give_the_same_id(self):
        # Arrange
        source = {f: (ROOT / f).read_text(encoding="utf-8") for f in ("review.js", "labels.js")}
        code = "\n".join([re.search(r"^const RV_ID_MAX.*?;", source["review.js"], re.M)[0], re.search(r"^const plain = .*?;$", source["labels.js"], re.M)[0],
                          re.search(r"^function rvNewId.*?^}", source["review.js"], re.M | re.S)[0],
                          f"process.stdout.write(JSON.stringify({json.dumps(SLUGS)}.map(([t, a]) => rvNewId(t, a))))"])
        # Act
        page = json.loads(subprocess.run(["node", "-e", code], capture_output=True, check=True).stdout)
        # Assert
        self.assertEqual(page, [readlog.slug(t, a) for t, a in SLUGS])
        self.assertEqual(page[0], "r:slepota-jose-saramago")


if __name__ == "__main__":
    unittest.main()
