"""python -m unittest discover -s tools/tests"""
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_site as bs  # noqa: E402
from site_parts import books as sb  # noqa: E402


def book(key, title, author="A", **more):
    return {"key": key, "title": title, "author": author, "genre": "sf", "form": "novel", "audience": "adult",
            "cz": {"state": "verified", "checked": "2026-08-26", "recordUrl": f"https://k/{key}", "year": 2014}, **more}


def series(name, members=(), read=(), kind="series", **more):
    return {"name": name, "nameEn": "", "kind": kind, "members": [{"key": k, "n": n} for k, n in members],
            "read": list(read), "volumes": None, "note": "", **more}


def shelf():
    """Two volumes of one series, two single books, one read book."""
    return {
        "books": [book("dva", "Two"), book("jedna", "One"), book("sam", "Alone", "B"), book("svet", "World", "C")],
        "ttl": {"cz.verified": 180, "_note": "n"},
        "media": {"dva": {"blurb": "English two.", "pitch": "Pitch two.", "treasure": "Gem.",
                          "cover": "https://cache.obalkyknih.cz/file/cover/12/preview510"},
                  "jedna": {"blurb": "English one."}, "sam": {"coverNote": "none"},
                  "svet": {"cover": "https://covers.openlibrary.org/b/id/34-M.jpg"}},
        "readMedia": {"old": {"treasure": "Old gem."}}, "seriesMedia": {"cykl": {"treasure": "Series gem."}},
        "origin": {"sam": {"orig": "cs"}}, "readOrigin": {}, "readFacets": {"old": {"genre": "sf"}},
        "series": {"cykl": series("Cyklus", [("jedna", 1), ("dva", 2)], note="English note.")},
        "worlds": {"w": {"name": "W", "author": "C", "lines": [{"id": "l1", "note": "Line."}], "links": [{"note": "Link."}],
                         "books": [{"id": "b1", "key": "svet", "rejected": "x"}, {"id": "b2"}], "reading": {"note": "Why."}}},
        "sim": {"tags": [["space", "space", "vesmír", "Setting"], ["magic", "magic", "magie", "Theme"]], "facets": ["aud:adult"],
                "books": [{"id": i, "x": 1, "y": 2, "v": [[0, 0.5, 3]]} for i in ("c:jedna", "c:dva", "c:sam", "c:svet", "r:old")],
                "authors": [{"name": "A", "books": [0, 1]}, {"name": "B", "books": [2]}, {"name": "C", "books": [3]}]},
        "markers": [{"id": "veto", "label": "V", "kind": "veto", "use": "long"}, {"id": "up", "label": "U", "kind": "graded", "prior": 5}],
        "reviews": {"r:old": {"title": "Old", "score": "recommend"}, "r:gone": {"title": "Gone", "score": None, "withdrawn": True}},
        "taste": {"c:dva": {"up": 2, "veto": 1}, "c:jedna": {}}, "profiles": {"c:dva": {"magic": 3, "space": 1}},
    }


class Texts(unittest.TestCase):
    def lay(self, **files):
        with tempfile.TemporaryDirectory() as tmp:
            for name, lines in files.items():
                (Path(tmp) / f"{name}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
            found = shelf()
            sb.apply_texts(found, Path(tmp))
        return found

    def test_without_the_folder_the_english_texts_stay(self):
        # Act
        found = shelf()
        sb.apply_texts(found, Path("no-such-folder"))
        # Assert
        self.assertEqual(found, shelf())

    def test_a_book_takes_all_its_texts_from_its_line(self):
        # Act
        media = self.lay(shelf=[{"key": "dva", "blurb": "Česky.", "src": "en"}, {"key": "nowhere", "blurb": "x"}])["media"]
        # Assert
        self.assertEqual(media["dva"], {"blurb": "Česky.", "cover": "https://cache.obalkyknih.cz/file/cover/12/preview510"})
        self.assertEqual(media["jedna"], {"blurb": "English one."})
        self.assertNotIn("nowhere", media)

    def test_a_book_with_a_czech_blurb_only_shows_it_from_the_second_file(self):
        # Act
        media = self.lay(shelf=[{"key": "dva", "blurb": "Česky."}], wider=[{"key": "sam", "blurb": "Sám.", "src": "library"}])["media"]
        # Assert
        self.assertEqual((media["dva"]["blurb"], media["sam"]), ("Česky.", {"coverNote": "none", "blurb": "Sám."}))

    def test_titles_and_read_books(self):
        # Act
        found = self.lay(titles=[{"key": "sam", "czTitle": "Sám"}], read=[{"key": "old", "treasure": "Starý."}])
        # Assert
        self.assertEqual(found["books"][2]["czTitle"], "Sám")
        self.assertEqual(found["readMedia"]["old"]["treasure"], "Starý.")

    def test_an_empty_series_note_hides_the_english_one_and_a_missing_one_does_not(self):
        # Act
        empty = self.lay(series=[{"id": "cykl", "note": ""}])
        missing = self.lay(series=[{"id": "cykl", "treasure": "Poklad."}])
        # Assert
        self.assertEqual((empty["series"]["cykl"]["note"], empty["seriesMedia"]["cykl"]["treasure"]), ("", "Series gem."))
        self.assertEqual((missing["series"]["cykl"]["note"], missing["seriesMedia"]["cykl"]["treasure"]), ("English note.", "Poklad."))

    def test_world_notes_go_to_the_place_their_path_names(self):
        # Act
        paths = {"lines/l1/note": "1", "books/b2/note": "2", "links/0/note": "3", "reading/note": "4", "arcs/0/note": "5"}
        world = self.lay(worlds=[{"world": "w", "path": p, "text": t} for p, t in paths.items()]
                         + [{"world": "gone", "path": "reading/note", "text": "x"}])["worlds"]["w"]
        # Assert
        self.assertEqual([world["lines"][0]["note"], world["books"][1]["note"], world["links"][0]["note"], world["reading"]["note"]],
                         ["1", "2", "3", "4"])
        self.assertNotIn("arcs", world)


class List(unittest.TestCase):
    def test_one_array_per_field(self):
        # Act
        found = sb.book_list(shelf())
        rows = found["books"]
        # Assert
        self.assertEqual({len(column) for column in rows.values()}, {4})
        self.assertEqual(rows["cover"], ["o12", None, None, "l34"])
        self.assertEqual(rows["markers"], [[1 * 3 + 1, 0], [], None, None])
        self.assertEqual(rows["profile"], [[1 * 3 + 2, 0], None, None, None])
        self.assertEqual((found["ttl"], found["dates"], rows["checked"]), ({"verified": 180}, ["2026-08-26"], [0] * 4))
        self.assertEqual(found["read"]["key"], ["old"])

    def test_no_texts_and_no_record_links(self):
        # Act
        text = json.dumps(sb.book_list(shelf()))
        # Assert
        for part in ("English", "Pitch", "gem", "https://k/", "note", "long"):
            self.assertNotIn(part, text)

    def test_flags(self):
        # Act
        found = sb.book_list(shelf())
        # Assert
        both = sb.SIMILAR | sb.SIMILAR_AUTHORS
        self.assertEqual(found["books"]["flags"], [
            both | sb.AUTHOR_MAP | sb.TIPS, both | sb.AUTHOR_MAP | sb.NO_COVER,
            both | sb.NO_BLURB, both | sb.AUTHOR_MAP | sb.NO_BLURB])
        self.assertEqual(found["read"]["flags"], [sb.SIMILAR | sb.TIPS | sb.NO_COVER | sb.NO_BLURB])
        self.assertEqual(found["series"]["flags"], [both | sb.AUTHOR_MAP | sb.TIPS])

    def test_only_books_that_block_reading_come_before(self):
        # Arrange
        found = shelf()
        found["books"][0]["prereq"] = [{"ref": "X", "need": "hard", "kind": "absent"}, {"ref": "Y", "need": "soft", "kind": "absent"},
                                       {"ref": "Z", "need": "hard", "kind": "read"}]
        # Act / Assert
        self.assertEqual(sb.book_list(found)["books"]["before"], [["X"], None, None, None])


    def test_tags_carry_what_the_page_must_know_of_them(self):
        # Arrange
        found = shelf()
        found["sim"]["tags"].append(["child-death", "death of a child", "smrt dítěte", "Sensitive", {"spoiler": True, "scored": False}])
        # Act / Assert
        self.assertEqual(sb.book_list(found)["tags"], [["space", "vesmír", "Setting"], ["magic", "magie", "Theme"],
                                                       ["child-death", "smrt dítěte", "Sensitive", {"spoiler": True, "scored": False}]])
        self.assertEqual({len(t) for t in sb.similar(found["sim"])["tags"]}, {4})

    def test_a_long_series_comes_from_the_series_data(self):
        # Arrange
        found = shelf()
        found["books"][0]["tags"] = ["exploration"]
        # Act
        short = sb.book_list(found)["books"]["tags"]
        found["series"]["cykl"]["volumes"] = sb.LONG_SERIES
        found["series"]["cykl"]["read"] = ["Old"]
        long = sb.book_list(found)
        # Assert
        self.assertEqual(short, [["exploration"], None, None, None])
        self.assertEqual(long["books"]["tags"], [["exploration", "long-series"], ["long-series"], None, None])
        self.assertEqual(long["read"]["tags"], [["long-series"]])

    def test_tags_from_published_lists_join_the_profile(self):
        # Act
        found = sb.with_lists({"c:a": {"magic": 1}, "c:b": {"space": 2}},
                              {"c:a": {"tags": ["classic"]}, "c:b": {"tags": []}, "c:new": {"tags": ["prize-winner"]}})
        # Assert
        self.assertEqual(found, {"c:a": {"magic": 1, "classic": 3}, "c:b": {"space": 2}, "c:new": {"prize-winner": 3}})


class SeriesSize(unittest.TestCase):
    def test_counts_the_books_and_the_gaps(self):
        for expected, s in [
            (1, series("X", [("a", 1)])),
            (3, series("X", [("a", 3)])),
            (5, series("X", [("a", 1)], volumes=5)),
            (4, series("X", [("a", 5)], read=["X #1-3"], volumes=4) | {"members": [{"key": "a", "n": 4}]}),
            (6, series("X", [("a", 1)], read=["Another (X #2)"], volumes=6)),
            (2, series("X", [("a", None), ("b", None)], kind="universe", volumes=9)),
        ]:
            with self.subTest(s=s):
                self.assertEqual(sb.series_size(s), expected)


class VolumeCount(unittest.TestCase):
    def test_counts_whole_volumes_only(self):
        for expected, s in [
            (3, series("X", [("a", 1), ("b", 2), ("c", 3), ("d", 3.5)], volumes=3)),
            (3, series("X", [("a", 1), ("b", 1.5)], volumes=3)),
            (3, series("X", [("a", 1), ("b", 1.5), ("c", 2), ("d", 3), ("e", 3.5)])),
            (4, series("X", [("a", 4)])),
            (4, series("X", [("a", 1), ("b", None)], read=["X #2-3"])),
            (3, series("X", [("a", 1), ("b", None)], read=["Another (X #2)", "X #3"], volumes=3)),
        ]:
            with self.subTest(s=s):
                self.assertEqual(sb.volume_count(s), expected)


class Details(unittest.TestCase):
    def test_a_series_is_in_one_file_and_other_books_in_the_file_of_their_key(self):
        # Act
        files = sb.details(shelf())
        # Assert
        home = files[bs.chunk("cykl")]
        self.assertLessEqual({"jedna", "dva"}, set(home["books"]))
        self.assertEqual(home["series"]["cykl"], {"note": "English note.", "treasure": "Series gem."})
        self.assertIn("sam", files[bs.chunk("sam")]["books"])
        self.assertIn("old", files[bs.chunk("old")]["read"])
        self.assertEqual(sorted(k for f in files.values() for k in f["books"]), ["dva", "jedna", "sam", "svet"])
        self.assertEqual(home["books"]["dva"], {
            "media": {"blurb": "English two.", "pitch": "Pitch two.", "treasure": "Gem."},
            "cz": {"recordUrl": "https://k/dva", "year": 2014}})


class Volumes(unittest.TestCase):
    def setUp(self):
        self.shelf = shelf()
        self.shelf["series"] |= {"cykl": series("Cyklus", [("jedna", 1)], ["Old"], open=True, volumes=4, others=[
            {"id": "three-a", "n": 3, "title": "Tři", "orig": "Three", "author": "A", "year": 1999, "cs": False},
            {"id": "gone-a", "n": None, "title": "Gone", "author": "A", "year": 1999, "in": "dva"}]), "jiny": series("Jiný", [("sam", 1)])}
        self.shelf["series"]["cykl"]["members"].append({"key": "dva", "n": 2, "was": "two-a"})

    def test_the_volumes_are_in_the_details_and_their_ids_in_a_file_of_their_own(self):
        # Act
        files = sb.details(self.shelf)
        # Assert
        self.assertEqual(files[bs.chunk("cykl")]["series"]["cykl"], {"treasure": "Series gem.", "open": 1, "others": [
            {"id": "three-a", "n": 3, "title": "Tři", "orig": "Three", "author": "A", "cs": False}, {"id": "gone-a", "title": "Gone", "author": "A", "in": "dva"}]})
        self.assertNotIn("jiny", files[bs.chunk("jiny")]["series"])
        self.assertEqual(sb.volumes(self.shelf["series"]), {"cykl": ["three-a", "gone-a"]})

    def test_the_list_only_gains_the_earlier_ids_as_its_last_field(self):
        # Act
        listed = sb.book_list(self.shelf)["series"]
        # Assert
        self.assertEqual(list(listed)[-1], "was")
        self.assertEqual(listed["was"], [{"dva": "two-a"}, None])
        self.assertEqual(listed["members"][0], [["jedna", 1], ["dva", 2]])

    def test_a_volume_rated_before_the_shelf_belongs_to_its_series(self):
        # Arrange
        self.shelf["reviews"]["r:three-a"] = {"title": "Tři", "score": "recommend"}
        # Act / Assert
        self.assertEqual(sb.grouping(self.shelf)[1], {"old": "cykl", "three-a": "cykl"})


class Others(unittest.TestCase):
    def test_search_words_keep_every_part_of_a_word(self):
        # Arrange
        found = shelf()
        found["media"]["dva"] = {"blurb": "Žena, ženatý a les.", "pitch": "Lesem jde", "treasure": "Skarb"}
        # Act
        words = sb.search_words(found)["dva"].split()
        # Assert
        self.assertEqual(words, ["jde", "les.", "lesem", "zena,", "zenaty"])
        self.assertEqual(sb.search_words(found)["sam"], "")

    def test_similar_and_worlds_leave_out_what_the_page_does_not_use(self):
        # Act / Assert
        self.assertEqual(sb.similar(shelf()["sim"])["books"][0], {"id": "c:jedna", "v": [[0, 0.5]]})
        source = shelf()["worlds"]
        self.assertEqual(sb.worlds(source)["w"]["books"][0], {"id": "b1", "key": "svet"})
        self.assertEqual(source, shelf()["worlds"])


class RealShelf(unittest.TestCase):
    def test_every_book_has_its_details_and_the_list_stays_small(self):
        # Arrange
        with tempfile.TemporaryDirectory() as tmp:
            # Act
            sb.build(Path(tmp))
            data = Path(tmp) / "data"
            text = (data / "list.json").read_bytes()
            files = [json.loads(p.read_text(encoding="utf-8")) for p in (data / "details").iterdir()]
        # Assert
        listed = json.loads(text)["books"]["key"]
        self.assertEqual(sorted(listed), sorted(k for f in files for k in f["books"]))
        self.assertLess(len(gzip.compress(text, 6)) / len(listed), 110, "bytes a book: 8,000 books must stay under 900 kB")


if __name__ == "__main__":
    unittest.main()
