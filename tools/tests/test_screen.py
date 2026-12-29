"""python -m unittest discover -s tools/tests"""
import contextlib
import io
import json
import os
import socket
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_rank  # noqa: E402
import holdings  # noqa: E402
import screen  # noqa: E402

PRINT = {"state": "verified", "edition": "print", "recordId": "1", "publisher": "Host", "year": 2020}
MARKERS = {"detective-plot": {"id": "detective-plot", "label": "detective", "kind": "veto", "axis": "axis:detective"},
           "momentum": {"id": "momentum", "label": "momentum", "kind": "graded", "prior": 5}}
TAGS = {"usa": 2, "love": 2, "series": 1, "big-city": 1}


def work(title, author, cls="unknown"):
    return ai_rank.workkey(title, author), {"t": title, "a": author, "cls": cls, "skip": False, "rank": 0}


def write(path, *rows):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in [{"_readme": "x"}, *rows]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


class Folder(unittest.TestCase):
    """A data folder of its own: four works, no shelf and no reviews."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.works = dict([work("Vrah", "Jan Novák"), work("Láska", "Eva Malá"), work("Smích", "Petr Bílý"),
                           work("Strach", "Ota Černý")])
        self.crime, self.love, self.laugh, self.fear = self.works
        write("book-catalog.jsonl", {"k": self.crime, "kw": ["detektivní"]}, {"k": self.love, "gf": ["milostné romány"]},
              {"k": self.laugh, "gf": ["humoristické romány"]}, {"k": self.fear, "gf": ["horory (romány)"]})
        write("book-editions.jsonl", *({"k": k, "cz": PRINT} for k in (self.crime, self.love, self.laugh)))
        write("book-annotations.jsonl", *({"k": k, "a": "O knize."} for k in self.works))
        write("book-screened.jsonl")
        write("book-rejects.jsonl")
        for target, value in ((ai_rank, {"load_works": lambda: self.works}),
                              (screen.similarity, {"cache_books": lambda: []}),
                              (screen.readlog, {"rows": lambda **_: []}),
                              (screen.taste, {"vocabulary": lambda: (MARKERS, "vd")})):
            patch = mock.patch.multiple(target, **value)
            patch.start()
            self.addCleanup(patch.stop)

    def screened(self, key, m, **more):
        w = self.works[key]
        return {"id": key, "title": w["t"], "author": w["a"], "m": m, "tags": TAGS, "blurb": "A book.", "genre": "detective",
                "form": "novel", "audience": "adult", **more}


def quiet(call, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        call(*args)
    return out.getvalue()


class PopularGenre(unittest.TestCase):
    def test_the_heading_decides(self):
        for headings, genre in ((["české romány", "detektivní romány"], "detective"), (["romány pro ženy"], "family"),
                                (["thrillery (romány)", "americké romány"], "thriller"), (["dívčí romány"], "ya"),
                                (["české romány"], None), ([], None)):
            with self.subTest(headings):
                self.assertEqual(genre, screen.popular_genre({"gf": headings}))

    def test_the_keywords_decide_only_without_a_heading(self):
        self.assertEqual("detective", screen.popular_genre({"gf": [], "kw": ["detektivní", "povídky"]}))
        self.assertIsNone(screen.popular_genre({"gf": ["české romány"], "kw": ["detektivní"]}))
        self.assertIsNone(screen.popular_genre({"kw": ["humoristický", "komiksy"]}))

    def test_a_childrens_book_must_be_a_novel(self):
        story = {"gf": ["publikace pro děti", "detektivní příběhy"]}
        self.assertEqual("childrens", screen.popular_genre({**story, "pages": 200}))
        self.assertIsNone(screen.popular_genre({**story, "pages": 60}))
        self.assertIsNone(screen.popular_genre(story))
        self.assertIsNone(screen.popular_genre({"gf": ["publikace pro děti", "komiksy", "příběhy"], "pages": 200}))


class Shares(unittest.TestCase):
    def test_no_genre_takes_all_places(self):
        self.assertEqual({"a": 5, "b": 5}, screen.shares(10, {"a": 900, "b": 20}))

    def test_places_a_small_genre_cannot_fill_go_to_the_others(self):
        self.assertEqual({"a": 5, "b": 1, "c": 4}, screen.shares(10, {"a": 900, "b": 1, "c": 20}))

    def test_no_more_than_there_are(self):
        self.assertEqual({"a": 2, "b": 0}, screen.shares(10, {"a": 2, "b": 0}))


class PrintHere(unittest.TestCase):
    def test_both_home_libraries_count(self):
        self.assertTrue(screen.print_here(PRINT))
        self.assertTrue(screen.print_here({**PRINT, "library": "roznov"}))
        self.assertFalse(screen.print_here({**PRINT, "edition": "adapt"}))
        self.assertFalse(screen.print_here({}))


class Missing(unittest.TestCase):
    def test_a_blocked_title_needs_tags_and_a_blurb_too(self):
        self.assertEqual(["tags", "blurb"], screen.missing({"m": {"detective-plot": 3}}, MARKERS))

    def test_a_dropped_title_needs_nothing(self):
        self.assertEqual([], screen.missing({"drop": "a textbook"}, MARKERS))


class Candidates(Folder):
    def ids(self):
        return {c["id"] for c in screen.candidates()}

    def test_a_reject_by_taste_stays_a_candidate_and_one_for_access_does_not(self):
        write("book-rejects.jsonl",
              {"level": "title", "entity": "Vrah", "author": "Jan Novák", "filter": "axis:detective"},
              {"level": "author", "entity": "all", "author": "Eva Malá", "filter": "axis:infidelity"},
              {"level": "title", "entity": "Smích", "author": "Petr Bílý", "filter": "access"})
        self.assertEqual({self.crime, self.love, self.fear}, self.ids())

    def test_a_dropped_title_and_one_known_to_have_no_print_copy_are_left_out(self):
        write("book-screened.jsonl", {"id": self.love, "title": "Láska", "author": "Eva Malá", "drop": "a guide"})
        write("book-editions.jsonl", {"k": self.crime, "cz": PRINT}, {"k": self.laugh, "cz": {"state": "none"}})
        self.assertEqual({self.crime, self.fear}, self.ids())

    def test_a_book_stored_under_two_spellings_of_its_author_counts_once(self):
        twice = dict([work("Království", "Jo Nesbø"), work("Království", "Jo Nesbo")])
        self.works.update(twice)
        write("book-catalog.jsonl", *({"k": k, "gf": ["thrillery"]} for k in twice))
        write("book-annotations.jsonl", *({"k": k, "a": "O knize."} for k in twice))
        self.assertEqual(1, len(self.ids()))

    def test_those_without_an_edition_row_are_listed_for_the_lookup(self):
        quiet(screen.editions_to_find, types.SimpleNamespace(file="keys.txt"))
        self.assertEqual([self.fear], Path("keys.txt").read_text(encoding="utf-8").split())


class PopularBatches(Folder):
    def run_it(self, **more):
        return quiet(screen.batches, types.SimpleNamespace(**{"popular": 4, "outdir": "out", "size": 60, "dry": False, **more}))

    def test_marked_ones_are_picked_but_not_sent_and_ones_without_an_edition_are_left_out(self):
        write("book-screened.jsonl", self.screened(self.crime, {"momentum": 1}))
        write("book-popularity.jsonl", {"k": self.crime, "n": 50}, {"k": self.love, "n": 9}, {"k": self.fear, "n": 7},
              {"k": self.laugh, "miss": "none"})
        self.assertIn("1 candidates left out that have no row", self.run_it())
        picks = [l.split("\t") for l in Path("out/popular.tsv").read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual({self.crime: "marked", self.love: "to mark"},
                         {p[2]: p[5] for p in picks})
        sent = [json.loads(l)["id"] for l in Path("out/screen_000.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([self.love], sent)

    def test_says_what_the_pick_does_not_cover(self):
        write("book-popularity.jsonl", {"k": self.love, "miss": "unsure", "tries": 1})
        out = self.run_it(dry=True)
        self.assertIn("2 candidates not looked up yet", out)
        self.assertIn("1 candidates whose records the portal did not all give", out)

    def test_dry_writes_the_list_only(self):
        write("book-popularity.jsonl", {"k": self.love, "n": 9})
        self.assertIn("2 candidates not looked up yet", self.run_it(dry=True))
        self.assertEqual(["popular.tsv"], os.listdir("out"))


class Popularity(Folder):
    def setUp(self):
        super().setUp()
        self.asked, self.unfinished = [], set()
        write("book-editions.jsonl", *({"k": k, "cz": PRINT} for k in self.works))

        def look_up(books, codes):
            self.asked += [b["key"] for b in books]
            return {b["key"]: {"miss": "none", "at": "2026-12-30", "q": "1"} if b["key"] == self.fear else
                    holdings.matched([{"id": "mkp.1", "dedupIds": ["mkp.1", "knir.2"]}], codes) | {"q": "1", "later": [2020]} for b in books}, self.unfinished

        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]  # not the real one, which a lookup on this computer may hold
        for name, value in (("LOCK_PORT", port), ("status", lambda: 0), ("load", dict), ("shelf", list),
                            ("due", lambda *_: ([], [])), ("library_codes", lambda: ["mkp", "knir", "nkp"]), ("look_up", look_up)):
            patch = mock.patch.object(holdings, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_each_title_is_asked_for_once_and_keeps_the_whole_entry(self):
        for _ in range(2):
            quiet(screen.popularity, types.SimpleNamespace(minutes=1))
        self.assertEqual(sorted(self.works), sorted(self.asked))
        rows = {r["k"]: r for r in screen.jsonl("book-popularity.jsonl")}
        self.assertEqual(2, rows[self.love]["n"])
        self.assertLessEqual({"k", "n", "r", "h", "at", "q"}, set(rows[self.love]))
        self.assertEqual([2020], rows[self.love]["later"], "a field the lookup gains later is kept")
        self.assertEqual(("none", "2026-12-30", "1"), tuple(rows[self.fear][f] for f in ("miss", "at", "q")))
        self.assertNotIn("n", rows[self.fear])

    def test_a_title_the_portal_did_not_answer_in_full_is_asked_for_again_a_few_times(self):
        self.unfinished = {self.love}
        for _ in range(5):
            quiet(screen.popularity, types.SimpleNamespace(minutes=1))
        self.assertEqual(screen.MAX_TRIES, self.asked.count(self.love))
        self.assertEqual(1, self.asked.count(self.crime))

    def test_a_full_answer_ends_the_tries(self):
        for self.unfinished in ({self.love}, set(), set()):
            quiet(screen.popularity, types.SimpleNamespace(minutes=1))
        self.assertEqual(2, self.asked.count(self.love))
        self.assertNotIn("tries", {r["k"]: r for r in screen.jsonl("book-popularity.jsonl")}[self.love])

    def test_asks_only_for_titles_with_a_printed_copy(self):
        write("book-editions.jsonl", {"k": self.love, "cz": PRINT}, {"k": self.crime, "cz": {"state": "none"}})
        quiet(screen.popularity, types.SimpleNamespace(minutes=1))
        self.assertEqual([self.love], self.asked)

    def test_ends_without_a_request_while_another_lookup_runs(self):
        with holdings.only_lookup(), self.assertRaises(SystemExit) as end:
            screen.popularity(types.SimpleNamespace(minutes=1))
        self.assertIn("another lookup is running", str(end.exception.code))
        self.assertEqual([], self.asked)

    def test_holds_the_lock_while_it_asks(self):
        def look_up(books, codes):
            with self.assertRaises(holdings.LookupRunning), holdings.only_lookup():
                pass
            self.asked += books
            return {}, set()

        with mock.patch.object(holdings, "look_up", look_up):
            quiet(screen.popularity, types.SimpleNamespace(minutes=1))
        self.assertEqual(4, len(self.asked))

    def test_does_not_start_before_the_first_lookup_is_finished(self):
        for name, unfinished in (("status", lambda: 12), ("due", lambda *_: ([], ["a book without years"]))):
            with self.subTest(name), mock.patch.object(holdings, name, unfinished), self.assertRaises(SystemExit):
                quiet(screen.popularity, types.SimpleNamespace(minutes=1))
        self.assertEqual([], self.asked)


class Add(Folder):
    def setUp(self):
        super().setUp()
        for path, doc in (("book-cache.json", {"books": []}), ("book-media.json", {"media": {}}),
                          ("book-origin.json", {"books": {}}), ("book-series.json", {"series": {}})):
            Path(path).write_text(json.dumps(doc), encoding="utf-8")
        write("book-editions.jsonl", {"k": self.crime, "cz": {**PRINT, "library": "roznov"}}, {"k": self.love, "cz": PRINT},
              {"k": self.laugh, "cz": PRINT})
        write("book-screened.jsonl", self.screened(self.crime, {"detective-plot": 3}), self.screened(self.love, {"momentum": 1}),
              {"id": self.laugh, "title": "Smích", "author": "Petr Bílý", "drop": "a textbook"})
        score = lambda m, tags: ({"score": None, "veto": "detective-plot", "parts": []} if "detective-plot" in m
                                 else {"score": 40, "veto": None, "parts": []})
        for target, value in ((screen.taste, {"predictor": lambda: score, "load_taste": dict, "save_taste": mock.Mock()}),
                              (screen.similarity, {"vocabulary": lambda: ({}, "vd"), "load_profiles": dict,
                                                   "save_profiles": mock.Mock()})):
            patch = mock.patch.multiple(target, **value)
            patch.start()
            self.addCleanup(patch.stop)

    def add(self, **more):
        self.out = quiet(screen.add, types.SimpleNamespace(**{"ids": [], "min": 65, "dry": False, "all": False, "picked": None, **more}))
        return {b["czTitle"] if "czTitle" in b else b["title"]: b
                for b in json.loads(Path("book-cache.json").read_text(encoding="utf-8"))["books"]}

    def test_all_takes_blocked_and_low_ones_but_no_dropped_one(self):
        shelf = self.add(all=True)
        self.assertEqual({"Vrah", "Láska"}, set(shelf))
        self.assertEqual("https://katalog.knir.cz/records/1", shelf["Vrah"]["cz"]["recordUrl"])
        self.assertEqual([], screen.jsonl("book-rejects.jsonl"))
        self.assertEqual({"detective-plot": 3}, screen.taste.save_taste.call_args[0][0]["c:vrah"]["m"])

    def test_the_owners_way_keeps_its_floor_and_its_blocks(self):
        self.assertEqual({}, self.add())
        self.assertEqual(["Vrah"], [r["entity"] for r in screen.jsonl("book-rejects.jsonl")])

    def test_names_the_series_a_blocked_volume_hides_from_the_owner(self):
        Path("book-cache.json").write_text(json.dumps({"books": [{"key": "prvni", "title": "První", "author": "Jan Novák"}]}),
                                           encoding="utf-8")
        Path("book-series.json").write_text(json.dumps(
            {"series": {"pripady": {"name": "Případy", "members": [{"key": "prvni", "n": 1}]}}}), encoding="utf-8")
        write("book-screened.jsonl", self.screened(self.crime, {"detective-plot": 3}, series="Případy", n=2))
        self.add(all=True)
        self.assertIn("1 series on the shelf get a first blocked volume, so the owner no longer sees them: Případy", self.out)

    def test_picked_takes_only_the_listed_ones(self):
        Path("popular.tsv").write_text(f"genre\tlibraries\tid\nromance\t9\t{self.love}\n", encoding="utf-8")
        self.assertEqual({"Láska"}, set(self.add(all=True, picked="popular.tsv")))


if __name__ == "__main__":
    unittest.main()
