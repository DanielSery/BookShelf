"""python -m unittest discover -s tools/tests"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build_site as bs  # noqa: E402


def writer(files):
    def build(out):
        for name, text in files.items():
            path = out / "data" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    return SimpleNamespace(build=build)


def listing(folder):
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


class TempFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / "_site"


class RealSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name) / "_site"
        bs.build_site(cls.out)
        cls.files = listing(cls.out)

    def test_only_allowed_files_are_published(self):
        # Assert
        outside = {f for f in self.files
                   if f not in bs.PAGE_DATA
                   and f.split("/")[0] not in (*bs.PAGE_FOLDERS, "data")
                   and not re.fullmatch(r"[\w-]+\.(html|js)|manifest\.webmanifest", f)}
        self.assertEqual(outside, set())
        self.assertEqual({f for f in self.files if f.startswith("book-")}, set(bs.PAGE_DATA))

    def test_copies_are_the_same_as_the_sources(self):
        # Assert
        for name in ("sw.js", "map.js", "manifest.webmanifest", *bs.PAGE_DATA):
            self.assertEqual((self.out / name).read_bytes(), (bs.ROOT / name).read_bytes(), name)

    def test_index_html_differs_from_its_source_only_by_the_hashes(self):
        # Act
        html = (self.out / "index.html").read_bytes().decode("utf-8")
        plain = re.sub(r'<script type="application/json" id="page-files">.*?</script>\n', "", html)
        plain = re.sub(r'\?v=[0-9a-f]{10}"', '"', plain)

        # Assert
        self.assertEqual(plain.encode("utf-8"), (bs.ROOT / "index.html").read_bytes())

    def test_the_page_lists_every_file_of_its_version_with_its_hash(self):
        # Act
        html = (self.out / "index.html").read_text(encoding="utf-8")
        # The same pattern as in sw.js.
        listed = json.loads(re.search(
            r'<script type="application/json" id="page-files">(.*?)</script>', html, re.S)[1])
        links = dict(re.findall(r'(?:src|href)="([\w./-]+)\?v=([0-9a-f]{10})"', html))

        # Assert
        self.assertEqual(set(listed), {f for f in self.files if not f.startswith("data/")}
                         - {"index.html", "sw.js", *bs.PAGE_DATA})
        for name, digest in listed.items():
            self.assertEqual(digest, bs.content_hash(self.out / name), name)
        self.assertEqual(links, {name: listed[name] for name in links})
        self.assertEqual(set(links), set(re.findall(
            r'<(?:script|link)\b[^>]*?(?:src|href)="([\w./-]+\.(?:js|css))', html)))
        self.assertIn("app.js", links)
        self.assertIn("css/base.css", links)

    def test_every_data_file_the_page_loads_is_published(self):
        # Act
        loaded = set()
        for page in [*bs.ROOT.glob("*.html"), *bs.ROOT.glob("*.js")]:
            loaded |= set(re.findall(r"""get\(['"](book-[\w-]+\.jsonl?)['"]""",
                                     page.read_text(encoding="utf-8")))

        # Assert
        self.assertEqual(loaded - self.files, set())

    def test_every_local_file_index_html_names_is_published(self):
        # Act
        html = (bs.ROOT / "index.html").read_text(encoding="utf-8")
        named = set(re.findall(r"""<(?:script|link|img)\b[^>]*?\b(?:src|href)="([\w./-]+)[?"]""", html))

        # Assert
        self.assertIn("map.js", named, "the pattern no longer finds the scripts")
        self.assertEqual(named - self.files, set())


class Generated(TempFolder):
    def test_names_carry_the_content_hash_and_the_manifest_lists_them(self):
        # Act
        bs.build_site(self.out, modules=[writer({"list.json": "[1]", "held/a.json": "[2]"})])

        # Assert
        names = json.loads((self.out / "data/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(names), {"list.json", "held/a.json"})
        self.assertRegex(names["held/a.json"], r"^held/a\.[0-9a-f]{10}\.json$")
        self.assertEqual((self.out / "data" / names["list.json"]).read_text(encoding="utf-8"), "[1]")
        self.assertFalse((self.out / "data/list.json").exists())

    def test_the_hash_follows_the_content_and_old_files_go(self):
        # Arrange
        def names():
            return json.loads((self.out / "data/manifest.json").read_text(encoding="utf-8"))
        bs.build_site(self.out, modules=[writer({"a.json": "1", "b.json": "1", "old/c.json": "1"})])
        before = names()

        # Act
        bs.build_site(self.out, modules=[writer({"a.json": "1", "b.json": "2"})])

        # Assert
        after = names()
        self.assertEqual(after["a.json"], before["a.json"])
        self.assertNotEqual(after["b.json"], before["b.json"])
        self.assertEqual(listing(self.out / "data"), {"manifest.json", *after.values()})
        self.assertFalse((self.out / "data/old").exists())

    def test_a_module_may_not_write_the_manifest(self):
        with self.assertRaises(bs.BuildError):
            bs.build_site(self.out, modules=[writer({"manifest.json": "{}"})])

    def test_a_folder_of_other_files_is_left_alone(self):
        # Arrange
        self.out.mkdir()
        (self.out / "notes.txt").write_text("mine", encoding="utf-8")

        # Act
        with self.assertRaises(bs.BuildError):
            bs.build_site(self.out, modules=[])

        # Assert
        self.assertEqual(listing(self.out), {"notes.txt"})

    def test_a_failing_module_leaves_the_last_site(self):
        # Arrange
        bs.build_site(self.out, modules=[writer({"a.json": "1"})])
        before = listing(self.out)

        # Act
        with self.assertRaises(ZeroDivisionError):
            bs.build_site(self.out, modules=[SimpleNamespace(build=lambda out: 1 / 0)])

        # Assert
        self.assertEqual(listing(self.out), before)


class HashLinks(TempFolder):
    def site(self, **pages):
        (self.tmp / "a.js").write_text("1", encoding="utf-8")
        for name, body in pages.items():
            (self.tmp / f"{name}.html").write_text(f"<head></head>{body}", encoding="utf-8")

    def test_another_page_gets_the_hashes_too_and_its_own_is_listed(self):
        # Arrange
        self.site(index="", more='<script src="a.js"></script>')

        # Act
        bs.hash_links(self.tmp)

        # Assert
        more = self.tmp / "more.html"
        self.assertIn(f'src="a.js?v={bs.content_hash(self.tmp / "a.js")}"', more.read_text(encoding="utf-8"))
        self.assertIn(f'"more.html": "{bs.content_hash(more)}"', (self.tmp / "index.html").read_text(encoding="utf-8"))

    def test_a_link_to_a_missing_script_stops_the_build(self):
        # Arrange
        self.site(index='<script src="gone.js"></script>')

        # Act, Assert
        with self.assertRaisesRegex(bs.BuildError, "gone.js"):
            bs.hash_links(self.tmp)


class Chunk(unittest.TestCase):
    def test_known_values(self):
        # The page computes the same numbers, so a change here breaks it.
        self.assertEqual(bs.chunk(""), "05")
        self.assertEqual(bs.chunk("a"), "44")

    def test_the_shelf_spreads_evenly(self):
        # Arrange
        books = json.loads((bs.ROOT / "book-cache.json").read_text(encoding="utf-8"))["books"]
        sizes = {}

        # Act
        for book in books:
            nn = bs.chunk(book["key"])
            sizes[nn] = sizes.get(nn, 0) + 1

        # Assert
        self.assertEqual(len(sizes), bs.CHUNKS)
        self.assertLess(max(sizes.values()), 2 * len(books) / bs.CHUNKS)


if __name__ == "__main__":
    unittest.main()
