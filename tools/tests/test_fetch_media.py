"""python -m unittest discover -s tools/tests"""
import contextlib
import copy
import importlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

fm = importlib.import_module("fetch-media")

CZECH = "https://cache.obalkyknih.cz/file/cover/%d/preview510"

# Results of openlibrary.org/search.json recorded on 2026-12-30, the lists of names and ISBNs shortened.
UNLEASHED = {"author_name": ["Scott Reintgen"], "cover_i": 8808981, "isbn": ["0399556869"], "title": "Nyxia Unleashed",
             "editions": {"docs": [{"title": "Nyxia Unleashed", "subtitle": "The Nyxia Triad",
                                    "isbn": ["9780718187385"]}]}}
NYXIA_TRIAD = {"author_name": ["Scott Reintgen"], "cover_i": 8770378, "isbn": ["9780718188825"],
               "title": "Nyxia: The Nyxia Triad",
               "editions": {"docs": [{"title": "Nyxia: The Nyxia Triad", "cover_i": 8770378,
                                      "isbn": ["9780718188825"]}]}}
NYXIA = {"author_name": ["Reintgen  Scott"], "cover_i": 13650248, "isbn": ["9781524771003"], "title": "Nyxia",
         "editions": {"docs": [{"title": "Nyxia", "cover_i": 13650248, "isbn": ["9781524771003"]}]}}
NO_SHOW = {"author_alternative_name": ["Beth O'Learly", "Beth O'leary"], "author_name": ["Beth O'Leary"],
           "cover_i": 13145488, "isbn": ["8491297375"], "title": "The No-Show",
           "editions": {"docs": [{"title": "Tres Citas con Carter", "cover_i": 13145488, "isbn": ["9788491297376"]}]}}
TRI_RANDE = {"author_alternative_name": ["Beth O'leary", "Beth O'Learly"], "author_name": ["Beth O'Leary"],
             "cover_i": 15615174, "isbn": ["8026723880"], "title": "TRI RANDE",
             "editions": {"docs": [{"title": "TRI RANDE", "cover_i": 15615174, "isbn": ["9788026723882"]}]}}
CLEANING_WOMEN = {"author_name": ["Lucia Berlin"], "cover_i": 9136995, "isbn": ["9781250094735"],
                  "title": "A manual for cleaning women",
                  "editions": {"docs": [{"title": "A manual for cleaning women", "subtitle": "selected stories",
                                         "cover_i": 11355386, "isbn": ["9780374202392"]}]}}
PUNISHMENT = {"author_alternative_name": ["Fyador Dostoevsky", "Fyodor Dostoyevsky", "Fjodor Dostojevskij"],
              "author_name": ["Фёдор Достоевский"], "cover_i": 9411873, "isbn": ["9781537345857"],
              "title": "Преступление и наказание",
              "editions": {"docs": [{"title": "Zločin a trest", "subtitle": "román o 6 dílech"}]}}
PUNISHMENT_BY_ANOTHER = {"author_name": ["František Bláha"], "title": "Zločin a trest", "cover_i": 1,
                         "editions": {"docs": [{"title": "Zločin a trest"}]}}

BOOKS = {
    "nyxia": fm.book(["Nyxia"], "Scott Reintgen"),
    "tri-rande": fm.book(["Tři rande", "The No-Show"], "Beth O'Leary"),
    "manual": fm.book(["Manuál pro uklízečky", "A Manual for Cleaning Women: Selected Stories"], "Lucia Berlinová"),
    "zlocin": fm.book(["Zločin a trest"], "Fjodor Michajlovič Dostojevskij"),
}


class OpenLibrary:
    """Answers each search with the same recorded results; fails for the searches that name a book of `failing`."""

    def __init__(self, *docs, failing=()):
        self.docs, self.failing, self.asked = docs, failing, []

    def __call__(self, query, editions=False, several=False):
        self.asked.append((query, editions))
        if any(title in query for title in self.failing):
            raise fm.SearchFailed("HTTP Error 503")
        docs = copy.deepcopy(self.docs)
        if not editions:
            for doc in docs:
                doc.pop("editions", None)
        return {"numFound": len(docs), "docs": list(docs)}


def quiet(call, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return call(*args, **kwargs)


class MatchingTest(unittest.TestCase):
    def test_another_volume_by_the_same_author_is_not_taken(self):
        self.assertEqual([], fm.pictures(BOOKS["nyxia"], [UNLEASHED]))

    def test_the_title_alone_comes_before_the_title_with_a_subtitle(self):
        covers = fm.pictures(BOOKS["nyxia"], [UNLEASHED, NYXIA_TRIAD, NYXIA])

        self.assertEqual([13650248, 8770378], list(dict.fromkeys(cover for cover, _ in covers)))

    def test_the_czech_title_comes_before_the_original_one(self):
        self.assertEqual((15615174, "9788026723882"), fm.pictures(BOOKS["tri-rande"], [NO_SHOW, TRI_RANDE])[0])

    def test_a_subtitle_kept_apart_belongs_to_the_title(self):
        self.assertEqual(11355386, fm.pictures(BOOKS["manual"], [CLEANING_WOMEN])[0][0])

    def test_a_translation_is_found_by_its_edition_and_another_name_of_the_author(self):
        self.assertEqual([(9411873, "9781537345857")], fm.pictures(BOOKS["zlocin"], [PUNISHMENT]))

    def test_the_same_title_by_another_or_an_unnamed_author_is_not_taken(self):
        unnamed = {k: v for k, v in PUNISHMENT_BY_ANOTHER.items() if k != "author_name"}

        self.assertEqual([], fm.pictures(BOOKS["zlocin"], [PUNISHMENT_BY_ANOTHER, unnamed]))

    def test_small_differences_between_editions_do_not_matter(self):
        for ours, theirs, author in (
                ("Jonathan Strange & Mr Norrell", "Jonathan Strange and Mr. Norrell", "Susanna Clarke"),
                ("Jonathan Strange and Mr Norrell", "Jonathan Strange & Mr. Norrell", "Susanna Clarke"),
                ("The Tyrant's Law", "The Tyrants Law", "Daniel Abraham"),
                ("The Narrow Road Between Desires", "Narrow Road Between Desires", "Patrick Rothfuss"),
                ("China: The Novel", "China", "Edward Rutherfurd")):
            with self.subTest(ours):
                result = {"author_name": [author], "cover_i": 1, "title": theirs}
                self.assertTrue(fm.pictures(fm.book([ours], author), [result]))

    def test_a_note_in_brackets_is_left_out_but_not_the_number_of_a_volume(self):
        self.assertEqual(["Der Vorleser (The Reader)", "Der Vorleser"],
                         fm.book(["Der Vorleser (The Reader)"], "")["titles"])
        self.assertEqual(["Lost Moon (Apollo 13)", "Lost Moon"], fm.book(["Lost Moon (Apollo 13)"], "")["titles"])
        self.assertEqual(["Opowieści (tom 2)"], fm.book(["Opowieści (tom 2)"], "")["titles"])
        self.assertEqual(["Gravity Squid (Space Wars 2)"],
                         fm.book(["Gravity Squid (Space Wars 2)"], "", "Space Wars")["titles"])

    def test_the_name_of_the_series_is_not_enough_for_one_of_its_volumes(self):
        volume = {"author_name": ["Cassandra Clare"], "cover_i": 1, "title": "The Mortal Instruments: City of Glass"}
        whole = {**volume, "cover_i": 2, "title": "The Mortal Instruments"}
        ours = fm.book(["Nástroje smrti", "The Mortal Instruments"], "Cassandra Clare", "The Mortal Instruments #1")

        self.assertEqual([2], [cover for cover, _ in fm.pictures(ours, [volume, whole])])

    def test_titles_without_latin_letters_are_not_all_the_same(self):
        other = {"author_name": ["Vladimir Sorokin"], "cover_i": 1, "title": "День опричника"}

        self.assertEqual([], fm.pictures(fm.book(["Метель (The Blizzard)"], "Vladimir Sorokin"), [other]))

    def test_letters_that_do_not_decompose_do_not_break_a_name(self):
        for author, clause in (("Nesbø, Jo", "nesb*"), ("Czesław Miłosz", "milo*"), ("Leszek Kołakowski", "kola*")):
            with self.subTest(author):
                ours = fm.book(["X"], author)
                self.assertIn("author:(%s)" % clause, fm.query([ours]))
                self.assertTrue(fm.pictures(ours, [{"author_name": [author], "cover_i": 1, "title": "X"}]))


class WithPictures(unittest.TestCase):
    """The sizes are those of the covers of The Overnight Guest, a "No image available", and of Conclave."""

    def setUp(self):
        self.known = {}
        patcher = mock.patch.object(fm, "picture",
                                    lambda cover: {"width": 329, "height": 500, **self.known.get(cover, {})})
        patcher.start()
        self.addCleanup(patcher.stop)

    def placeholder(self, cover):
        self.known[cover] = {"width": 60, "height": 40}


class LookUpTest(unittest.TestCase):
    def test_several_books_share_a_search_and_only_those_not_found_ask_for_editions(self):
        library = OpenLibrary(NYXIA, TRI_RANDE, PUNISHMENT)

        found = fm.look_up({k: BOOKS[k] for k in ("nyxia", "tri-rande", "zlocin")}, library)

        self.assertEqual({"nyxia": 13650248, "tri-rande": 15615174, "zlocin": 9411873},
                         {key: covers[0][0] for key, covers in found.items()})
        self.assertEqual([False, True], [editions for _, editions in library.asked])
        self.assertNotIn("Nyxia", library.asked[1][0])

    def test_a_failed_search_is_halved_and_leaves_out_only_the_book_it_fails_for(self):
        found = fm.look_up(BOOKS, OpenLibrary(NYXIA, TRI_RANDE, CLEANING_WOMEN, failing=["Zločin"]))

        self.assertEqual({"nyxia", "tri-rande", "manual"}, found.keys())

    def test_the_search_keeps_apostrophes_and_leaves_out_the_subtitle(self):
        query = fm.query([fm.book(["Angela’s Ashes: A Memoir"], "Frank McCourt")])

        self.assertIn('"Angela\'s Ashes"', query)

    def test_the_search_asks_with_and_without_and(self):
        self.assertEqual({'"Pride and Prejudice"', '"Pride Prejudice"'}, fm.phrases("Pride & Prejudice"))

    def test_a_single_letter_is_asked_for_only_as_a_whole_title(self):
        self.assertEqual({'"D A Tale of Two Worlds"'}, fm.phrases("D: A Tale of Two Worlds"))
        self.assertEqual({'"V"'}, fm.phrases("V."))

    def test_a_book_without_an_author_is_not_asked_for(self):
        library = OpenLibrary(NYXIA)

        self.assertEqual({"x": []}, fm.look_up({"x": fm.book(["Nyxia"], "")}, library))
        self.assertEqual([], library.asked)


class FillTest(WithPictures):
    def setUp(self):
        super().setUp()
        self.saves = 0

    def save(self):
        self.saves += 1

    def fill(self, bucket, keys, library):
        quiet(fm.fill, bucket, [(k, BOOKS[k]) for k in keys], "2026-12-30", "test", False, self.save, library)

    def test_a_failed_request_leaves_the_rows_as_they_were(self):
        bucket = {"nyxia": {"cover": CZECH % 1}, "tri-rande": {"blurb": "x"}}
        before = copy.deepcopy(bucket)

        self.fill(bucket, bucket, OpenLibrary(failing=["title"]))

        self.assertEqual(before, bucket)

    def test_a_czech_cover_gets_a_copy_or_null_and_nothing_else_changes(self):
        bucket = {"nyxia": {"cover": CZECH % 1, "isbn": "1"}, "manual": {"cover": CZECH % 2},
                  "zlocin": {"cover": CZECH % 3, "coverOL": None}}

        self.fill(bucket, bucket, OpenLibrary(NYXIA))

        self.assertEqual({"nyxia": {"cover": CZECH % 1, "isbn": "1", "coverOL": fm.OL_COVER % 13650248},
                          "manual": {"cover": CZECH % 2, "coverOL": None},
                          "zlocin": {"cover": CZECH % 3, "coverOL": None}}, bucket)

    def test_a_row_without_a_cover_gets_one_or_a_note(self):
        bucket = {}

        self.fill(bucket, ["nyxia", "manual"], OpenLibrary(NYXIA))

        self.assertEqual({"cover": fm.OL_COVER % 13650248, "isbn": "9781524771003"}, bucket["nyxia"])
        self.assertIsNone(bucket["manual"]["cover"])
        self.assertIn("2026-12-30", bucket["manual"]["coverNote"])

    def test_a_placeholder_is_passed_over(self):
        self.placeholder(13650248)
        bucket = {"nyxia": {"cover": CZECH % 1}}

        self.fill(bucket, bucket, OpenLibrary(NYXIA, NYXIA_TRIAD))

        self.assertEqual(fm.OL_COVER % 8770378, bucket["nyxia"]["coverOL"])

    def test_a_wide_cover_is_not_a_placeholder(self):
        self.known = {10184928: {"width": 500, "height": 333}, 94111: {"width": 0, "height": 0}}

        self.assertTrue(fm.is_cover(10184928))
        self.assertTrue(fm.is_cover(94111))

    def test_a_failed_look_at_the_picture_leaves_the_row_as_it_was(self):
        bucket = {"nyxia": {"cover": CZECH % 1}}

        with mock.patch.object(fm, "picture", side_effect=fm.SearchFailed("HTTP Error 503")):
            self.fill(bucket, bucket, OpenLibrary(NYXIA))

        self.assertEqual({"nyxia": {"cover": CZECH % 1}}, bucket)

    def test_neighbouring_books_whose_search_fails_do_not_stop_the_run(self):
        keys = [f"b{n}" for n in range(fm.BATCH)]
        wanted = [(k, fm.book(["Gone" if n < 3 else "Nyxia"], "Scott Reintgen")) for n, k in enumerate(keys)]
        bucket = {k: {"cover": CZECH % 1} for k in keys}

        quiet(fm.fill, bucket, wanted, "2026-12-30", "test", False, self.save, OpenLibrary(NYXIA, failing=["Gone"]))

        self.assertEqual(keys[3:], [k for k in keys if "coverOL" in bucket[k]])

    def test_the_run_stops_after_several_failures_in_a_row_and_keeps_what_it_saved(self):
        keys = [f"b{n}" for n in range(3 * fm.BATCH)]
        wanted = [(k, fm.book(["Nyxia" if n < fm.BATCH else "Gone"], "Scott Reintgen")) for n, k in enumerate(keys)]
        bucket = {k: {"cover": CZECH % 1} for k in keys}
        library = OpenLibrary(NYXIA, failing=["Gone"])

        with self.assertRaises(fm.Stopped):
            quiet(fm.fill, bucket, wanted, "2026-12-30", "test", False, self.save, library)

        self.assertEqual(keys[:fm.BATCH], [k for k in keys if "coverOL" in bucket[k]])
        self.assertEqual(1, self.saves)
        self.assertEqual(fm.MAX_FAILURES, sum(query.count("title:(") == 1 for query, _ in library.asked))


class RecheckTest(WithPictures):
    def test_a_picture_that_fits_stays_and_another_is_replaced_or_removed(self):
        ours, other = fm.OL_COVER % 8770378, fm.OL_COVER % 15179814
        bucket = {"nyxia": {"cover": ours, "isbn": "1"},
                  "tri-rande": {"cover": CZECH % 1, "coverOL": other},
                  "manual": {"cover": CZECH % 2, "coverOL": other},
                  "zlocin": {"cover": other, "isbn": "2"}}

        quiet(fm.recheck, bucket, list(BOOKS.items()), "2026-12-30", lambda: None,
              OpenLibrary(NYXIA, NYXIA_TRIAD, TRI_RANDE))

        self.assertEqual({"cover": ours, "isbn": "1"}, bucket["nyxia"])
        self.assertEqual({"cover": CZECH % 1, "coverOL": fm.OL_COVER % 15615174}, bucket["tri-rande"])
        self.assertEqual({"cover": CZECH % 2, "coverOL": None}, bucket["manual"])
        self.assertEqual({"cover": None, "isbn": "2", "coverNote": fm.no_cover_note("2026-12-30")}, bucket["zlocin"])


    def test_a_placeholder_is_replaced_even_when_it_is_listed_under_the_book(self):
        self.placeholder(13650248)
        bucket = {"nyxia": {"cover": fm.OL_COVER % 13650248}}

        quiet(fm.recheck, bucket, [("nyxia", BOOKS["nyxia"])], "2026-12-30", lambda: None,
              OpenLibrary(NYXIA, NYXIA_TRIAD))

        self.assertEqual({"cover": fm.OL_COVER % 8770378}, bucket["nyxia"])


    def test_a_picture_of_an_edition_the_search_does_not_show_stays(self):
        self.known = {15158712: {"olid": "OL28647487M"}, 15179814: {"olid": "OL61398565M"}}
        editions = {"OL28647487M": {"author_name": ["Frederick Forsyth"], "title": "Fox", "cover_i": 12335071,
                                    "editions": {"docs": [{"title": "The Fox", "cover_i": 15158712}]}},
                    "OL61398565M": {"author_name": ["Rezacova Sara"], "title": "SLEEPARALIS", "cover_i": 15179814}}

        def library(query, editions_too=False):
            docs = [doc for olid, doc in editions.items() if olid in query]
            return {"numFound": len(docs), "docs": docs}

        bucket = {key: {"cover": fm.OL_COVER % cover} for key, cover in (("fox", 15158712), ("other", 15179814))}
        fox = fm.book(["Liška", "The Fox"], "Frederick Forsyth")

        quiet(fm.recheck, bucket, [("fox", fox), ("other", fox)], "2026-12-30", lambda: None, library)

        self.assertEqual({"cover": fm.OL_COVER % 15158712}, bucket["fox"])
        self.assertIsNone(bucket["other"]["cover"])


class FetchTest(unittest.TestCase):
    def ask(self, error):
        with mock.patch.object(fm.urllib.request, "urlopen", side_effect=error), \
                mock.patch.object(fm.time, "sleep"):
            return fm.fetch("title:x")

    def test_a_refusal_ends_the_run_and_a_failure_does_not(self):
        for code, raised in ((403, fm.Stopped), (429, fm.Stopped), (503, fm.SearchFailed)):
            with self.subTest(code=code), self.assertRaises(raised):
                self.ask(urllib.error.HTTPError("", code, "", {}, None))
        with self.assertRaises(fm.SearchFailed):
            self.ask(TimeoutError())

    def test_a_picture_open_library_no_longer_has_is_no_cover(self):
        fm.picture.cache_clear()
        self.addCleanup(fm.picture.cache_clear)

        def look(code):
            error = urllib.error.HTTPError("", code, "", {}, None)
            with mock.patch.object(fm.urllib.request, "urlopen", side_effect=error), \
                    mock.patch.object(fm.time, "sleep"):
                return fm.is_cover(1)

        self.assertRaises(fm.SearchFailed, look, 503)
        self.assertFalse(look(404))


class CopiesOnlyTest(WithPictures):
    def test_only_the_missing_copies_change_in_the_file(self):
        media = {"schema": 2, "fetched": "2026-12-01",
                 "media": {"nyxia": {"cover": CZECH % 1}, "gap": {"blurb": "x"}, "gone": {"cover": None}},
                 "readMedia": {"r": {}}, "rejectMedia": {"j": {}}, "seriesMedia": {"s": {"treasure": "t"}}}
        cache = {"books": [{"key": "nyxia", "title": "Nyxia", "author": "Scott Reintgen"},
                           {"key": "gap", "title": "Gap", "author": "A. Uthor"}]}
        with tempfile.TemporaryDirectory() as folder:
            paths = {name: str(Path(folder, name)) for name in ("CACHE", "MEDIA")}
            for name, content in (("CACHE", cache), ("MEDIA", media)):
                Path(paths[name]).write_text(json.dumps(content), encoding="utf-8")
            with mock.patch.multiple(fm, **paths), \
                    mock.patch.object(fm, "fetch", OpenLibrary(NYXIA)), \
                    mock.patch.object(sys, "argv", ["fetch-media.py", "2026-12-30", "--copies-only"]):
                quiet(fm.main)
            written = json.loads(Path(paths["MEDIA"]).read_text(encoding="utf-8"))

        expected = copy.deepcopy(media)
        expected["media"]["nyxia"]["coverOL"] = fm.OL_COVER % 13650248
        self.assertEqual(expected, written)


if __name__ == "__main__":
    unittest.main()
