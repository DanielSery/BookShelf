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
from site_parts import books as site_books  # noqa: E402

PRINT = {"state": "verified", "edition": "print", "recordId": "1", "publisher": "Host", "year": 2020}
PROMPT = str(Path(__file__).resolve().parents[1] / "similarity-prompt.md")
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
        self.put_series()
        for target, value in ((ai_rank, {"load_works": lambda: self.works}),
                              (screen.similarity, {"cache_books": lambda: [], "PROMPT": PROMPT}),
                              (screen.readlog, {"rows": lambda **_: []}),
                              (screen.taste, {"vocabulary": lambda: (MARKERS, "vd")})):
            patch = mock.patch.multiple(target, **value)
            patch.start()
            self.addCleanup(patch.stop)

    def put_series(self, **series):
        Path("book-series.json").write_text(json.dumps({"series": series}), encoding="utf-8")

    def rated(self, *rows):
        patch = mock.patch.object(screen.readlog, "rows", lambda **_: [dict(zip(("id", "title", "author"), r)) for r in rows])
        patch.start()
        self.addCleanup(patch.stop)

    def rated_volumes(self):
        """The owner rated all four: two as volumes that are not on the shelf, one of them read before, and two single books."""
        self.put_series(pripady={"name": "Případy", "kind": "series", "members": [], "read": ["Láska"], "others": [
            {"id": "vrah-jan-novak", "n": 2, "title": "Vrah", "author": "Jan Novák"},
            {"id": "laska-eva-mala", "n": 3, "title": "Láska", "author": "Eva Malá"},
            {"id": "x", "n": 1, "title": "První", "author": "Jan Novák", "in": "vrah-jan-novak"}]})
        self.rated(("r:vrah-jan-novak", "Vrah", "Jan Novák"), ("r:laska-eva-mala", "Láska", "Eva Malá"),
                   ("r:smich-petr-bily", "Smích", "Petr Bílý"), ("r:strach-ota-cerny", "Strach", "Ota Černý"))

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

    def test_a_volume_the_owner_rated_before_it_was_here_stays_a_candidate(self):
        self.rated_volumes()
        self.assertEqual({self.crime}, self.ids())
        self.assertTrue(screen.Decided().has("Vrah", "Jan Novák"), "for the owner it is read")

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
        return quiet(screen.batches, types.SimpleNamespace(**{"popular": 4, "outdir": "out", "size": 60, "dry": False, "unmatched": False, **more}))

    def test_marked_ones_are_picked_but_not_sent_and_ones_without_an_edition_are_left_out(self):
        write("book-screened.jsonl", self.screened(self.crime, {"momentum": 1}, tagsVd="vd"))
        Path("book-series.json").write_text(json.dumps({"series": {}}), encoding="utf-8")
        write("book-popularity.jsonl", {"k": self.crime, "n": 50}, {"k": self.love, "n": 9}, {"k": self.fear, "n": 7},
              {"k": self.laugh, "miss": "none"})
        self.assertIn("1 candidates left out that have no row", self.run_it())
        picks = [l.split("\t") for l in Path("out/popular.tsv").read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual({self.crime: "marked", self.love: "to mark"},
                         {p[2]: p[5] for p in picks})
        sent = [k["id"] for k in json.loads(Path("out/wider_keys.json").read_text(encoding="utf-8")).values()]
        self.assertEqual([self.love], sent)

    def test_one_marked_before_the_newer_tags_is_sent_again(self):
        write("book-screened.jsonl", self.screened(self.crime, {"momentum": 1}))
        Path("book-series.json").write_text(json.dumps({"series": {}}), encoding="utf-8")
        write("book-popularity.jsonl", {"k": self.crime, "n": 50})
        self.run_it()
        self.assertIn("\tto mark", Path("out/popular.tsv").read_text(encoding="utf-8"))
        self.assertIn(self.crime, Path("out/wider_keys.json").read_text(encoding="utf-8"))

    def test_unmatched_ones_come_after_all_others_and_only_on_request(self):
        # Arrange
        write("book-editions.jsonl", *({"k": k, "cz": PRINT} for k in self.works))
        write("book-popularity.jsonl", {"k": self.love, "n": 1}, {"k": self.crime, "miss": "none"}, {"k": self.laugh, "r": [], "h": [], "n": 0})
        picks = lambda **more: (self.run_it(dry=True, **more), [
            l.split("\t")[1:3] for l in Path("out/popular.tsv").read_text(encoding="utf-8").splitlines()[1:]])
        # Act
        _, today = picks()
        out, full = picks(unmatched=True)
        _, one = picks(unmatched=True, popular=1)
        # Assert
        self.assertEqual([["1", self.love]], today)
        self.assertEqual([["1", self.love], ["0", self.crime], ["0", self.laugh]], full)
        self.assertEqual([["1", self.love]], one)
        self.assertIn("1 candidates not looked up yet", out)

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


class ClearFields(unittest.TestCase):
    DOC = {"series": {"jack-reacher": {"name": "Jack Reacher", "members": [{"key": "a", "n": 1}]}}}

    def clear(self, author="Lee Child", translator="Jan Novák", **facts):
        return screen.clear_fields({"author": author, "facts": facts, "cz": {"translator": translator}}, self.DOC, {"a": "Lee Child"})

    def test_a_clear_heading_fills_fields_and_an_unclear_one_leaves_them_open(self):
        for headings, fields in ((["historické romány", "anglické romány"], {"form": "novel", "audience": "adult", "genre": "historical"}),
                                 (["detektivní romány"], {"form": "novel", "audience": "adult"}),
                                 (["fantasy romány", "literatura young adult"], {"form": "novel", "audience": "ya", "genre": "fantasy"}),
                                 (["publikace pro děti", "české příběhy"], {"audience": "childrens"}),
                                 (["publikace pro mládež", "americké romány"], {"form": "novel"}),
                                 (["detektivní povídky"], {}), ([], {})):
            with self.subTest(headings):
                self.assertEqual(fields, self.clear(gf=headings))

    def test_the_original_title(self):
        for orig, title in (("The naturalist", "The naturalist"), ('"Dolls & Daggers"', "Dolls & Daggers"), ("Are you watching?", "Are you watching?"),
                            ("Nad priepasťou přoložil Lukáš Doležal", "Nad priepasťou"), ("Fatto per te doslov napsala Hana Zobačová", "Fatto per te"),
                            ("Fantóm z internetu", "Fantóm z internetu")):
            with self.subTest(orig):
                self.assertEqual(title, self.clear(orig=orig)["en"])
        for orig in ("...", "... z němčiny", "přeložila Dana Melanová", "Hon som m?ste dö", "volně", "vybral a", "a překlad Edita Kovalová",
                     "do češtiny", "[sic]", None):
            with self.subTest(orig):
                self.assertNotIn("en", self.clear(orig=orig))

    def test_a_czech_book_has_none(self):
        self.assertIsNone(self.clear(gf=["české povídky"], translator=None)["en"])
        self.assertNotIn("en", self.clear(gf=["české povídky"]))

    def test_a_series_only_when_the_shelf_knows_it_by_this_author(self):
        for value in ("Z cyklu: Jack Reacher (BB/art)", "Jack Reacher 24", "Jack Reacher ;", "Jack Reacher sv. 3"):
            with self.subTest(value):
                self.assertEqual("Jack Reacher", self.clear(series=value)["series"])
        self.assertNotIn("series", self.clear(series="Kalibr"))
        self.assertNotIn("series", self.clear(series="Jack Reacher", author="Eva Malá"))


class Codes(unittest.TestCase):
    def test_every_tag_and_marker_an_agent_gives_has_one_code(self):
        # Arrange
        tags, markers = screen.similarity.vocabulary()[0], screen.taste.vocabulary()[0]
        given = screen.similarity.given_by_agents(tags) | set(markers)
        # Act
        found = screen.codes()
        # Assert
        self.assertEqual(sorted(given), sorted(found.values()))


class Wider(Folder):
    """A batch of the short form, from the text an agent reads to the rows and the shelf."""
    BLURB = "Mladá lékařka se vrací do rodné vesnice a zjišťuje, že na ni nikdo nečeká."

    def setUp(self):
        super().setUp()
        Path("book-series.json").write_text(json.dumps({"series": {}}), encoding="utf-8")
        write("book-editions.jsonl", *({"k": k, "cz": PRINT} for k in self.works))
        write("book-catalog.jsonl", {"k": self.crime, "gf": ["detektivní romány"], "series": "Kalibr"},
              {"k": self.love, "gf": ["milostné romány", "české romány"]},
              {"k": self.laugh, "gf": ["humoristické romány"], "orig": "The laugh"}, {"k": self.fear, "gf": ["horory (romány)"], "orig": "..."})
        for name, value in (("common_words", lambda: {"mladá", "zjišťuje"}), ("names_seen", set)):
            patch = mock.patch.object(screen.texts, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        os.mkdir("out")
        quiet(screen.write_wider, screen.candidates(), "out", 60)
        self.keys = json.loads(Path("out/wider_keys.json").read_text(encoding="utf-8"))
        self.number = {k["id"]: n for n, k in self.keys.items()}

    def merge(self, lines, name="wider_000"):
        Path(f"out/{name}.out").write_text("\n".join(lines), encoding="utf-8")
        self.out = quiet(screen.merge, types.SimpleNamespace(files=[f"out/{name}.out"]))
        return {r["id"]: r for r in screen.jsonl("book-screened.jsonl")}

    def line(self, key, hidden="-", marks="usa2 lov2 ser1 cit1 mpu2", fields="g=litfic;e=Original", blurb=BLURB):
        return "|".join([self.number[key], hidden, marks, fields, blurb])

    def test_the_agent_gets_the_instructions_numbers_and_open_fields(self):
        text = Path("out/wider_000.txt").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Mark library books"))
        self.assertNotIn(self.crime, text)
        for line in ("Vrah | Jan Novák | detektivní romány | series? Kalibr | open: g e", "Láska | Eva Malá | milostné romány; české romány | open: g",
                     "Smích (= The laugh) | Petr Bílý | humoristické romány | open: g", "Strach | Ota Černý | horory (romány) | open: g e"):
            with self.subTest(line):
                self.assertIn(line + "\nO knize.", text)

    def test_codes_become_tags_markers_and_facts(self):
        row = self.merge([self.line(self.crime, "hde", fields="g=detective;e=The Killer;s=Harry Bosch;n=2;v=24")])[self.crime]
        self.assertEqual({"detective-plot": 3, "momentum": 2}, row["m"])
        self.assertEqual({"usa": 2, "love": 2, "series": 1, "big-city": 1}, row["tags"])
        self.assertEqual(("detective", "novel", "adult", "The Killer", "Harry Bosch", 2, 24, self.BLURB),
                         tuple(row[f] for f in ("genre", "form", "audience", "en", "series", "n", "volumes", "blurbCs")))
        self.assertEqual(screen.similarity.vocabulary()[1], row["tagsVd"])

    def test_the_agent_may_correct_the_original_title_of_the_catalogue(self):
        self.assertEqual("Laughter", self.merge([self.line(self.laugh, fields="g=humor;e=Laughter")])[self.laugh]["en"])

    def test_a_code_with_strength_0_is_taken_back(self):
        row = self.merge([self.line(self.crime, marks="usa2 lov2 ser1 cit1 mpu0 abc0")])[self.crime]
        self.assertEqual(({}, {"usa": 2, "love": 2, "series": 1, "big-city": 1}), (row["m"], row["tags"]))

    def test_a_publishers_line_makes_no_series_and_an_unknown_title_is_counted(self):
        rows = self.merge([self.line(self.crime, fields="g=detective"), self.line(self.love), self.line(self.laugh, fields="g=humor")])
        self.assertNotIn("series", rows[self.crime])
        self.assertNotIn("en", rows[self.love], "a Czech book, whatever the agent writes")
        self.assertEqual("The laugh", rows[self.laugh]["en"])
        self.assertIn("1 without an original title: Vrah", self.out)

    def test_the_tag_for_the_young_decides_the_audience(self):
        self.assertEqual("ya", self.merge([self.line(self.crime, marks="teen3 usa2 lov2 cit1")])[self.crime]["audience"])

    def test_refused_lines_are_named_and_written_out_to_be_sent_again(self):
        # Arrange
        cases = {"unknown code qqq2": self.line(self.crime, marks="qqq2 usa2 lov2 cit1 ser1"), "unknown code usa": self.line(self.crime, marks="usa lov2 cit1 ser1 mpu2"),
                 "unknown hidden topic usa": self.line(self.crime, "usa"), "nothing said of the hidden topics": self.line(self.crime, ""),
                 "unknown code hde3": self.line(self.crime, marks="hde3 usa2 lov2 cit1 ser1"), "unknown field 'x=1'": self.line(self.crime, fields="g=sf;x=1"),
                 "genre 'krimi'": self.line(self.crime, fields="g=krimi"), "no tags": self.line(self.crime, marks="usa2"),
                 "more than one sentence": self.line(self.crime, blurb=self.BLURB + " Zůstane tam."), "3 parts": "1|-|usa2", "unknown number '99'": "99|-|usa2|-|x"}
        for why, line in cases.items():
            with self.subTest(why):
                # Act
                rows = self.merge([line])
                # Assert
                self.assertEqual({}, rows)
                self.assertIn(why, self.out)
        self.assertIn(self.keys[self.number[self.crime]]["text"], Path("out/again.txt").read_text(encoding="utf-8"))

    def test_a_missing_line_is_asked_for_again_and_a_dropped_book_is_not(self):
        rows = self.merge([f"{self.number[self.love]}|drop|a comic", self.line(self.crime)])
        self.assertEqual("a comic", rows[self.love]["drop"])
        self.assertIn(f"{self.fear}: no line", self.out)
        again = Path("out/again.txt").read_text(encoding="utf-8")
        self.assertIn("Strach", again)
        self.assertNotIn("Láska", again)
        self.assertEqual(3, len(self.merge([self.line(self.fear, fields="g=horror")], "again")))

    def test_a_book_the_repeat_skips_stays_in_the_file_to_send_again(self):
        self.merge([self.line(self.crime)])
        self.merge([self.line(self.fear, fields="g=horror")], "again")
        self.assertIn(f"{self.love}: no line", self.out)
        again = Path("out/again.txt").read_text(encoding="utf-8")
        self.assertEqual([False, True, True, False], [t in again for t in ("Vrah", "Láska", "Smích", "Strach")])

    def test_an_answer_cannot_overwrite_the_books_of_another_batch(self):
        # Arrange
        os.mkdir("two")
        quiet(screen.write_wider, screen.candidates(), "two", 2)
        self.keys = json.loads(Path("two/wider_keys.json").read_text(encoding="utf-8"))
        self.number = {k["id"]: n for n, k in self.keys.items()}
        first, second = ([k["id"] for k in self.keys.values() if k["batch"] == b] for b in ("wider_000", "wider_001"))
        Path("two/wider_000.out").write_text("\n".join(self.line(k) for k in first), encoding="utf-8")
        run = lambda *files: quiet(screen.merge, types.SimpleNamespace(files=[f"two/{f}.out" for f in files]))
        # Act
        waiting = run("wider_000")
        Path("two/wider_001.out").write_text("\n".join(self.line(k, marks="lov3 usa1 ser1 cit1") for k in first), encoding="utf-8")
        late = run("wider_000")
        out = run("wider_000", "wider_001")
        # Assert
        rows = {r["id"]: r["tags"]["love"] for r in screen.jsonl("book-screened.jsonl")}
        self.assertEqual({k: 2 for k in first}, rows)
        self.assertIn("two/wider_001.txt: no answer yet", waiting)
        self.assertIn("two/wider_001.out: not merged yet", late)
        self.assertNotIn("not merged yet", out)
        self.assertIn("number 1 is not in wider_001.txt", out)
        self.assertEqual([self.keys[self.number[k]]["text"] in Path("two/again.txt").read_text(encoding="utf-8") for k in first + second],
                         [False, False, True, True])

    def test_a_second_batch_does_not_take_over_the_numbers_of_the_first(self):
        with self.assertRaises(SystemExit):
            screen.write_wider(screen.candidates(), "out", 60)

    def test_an_agents_classic_is_refused(self):
        row = {"id": self.love, "m": {}, "tags": {**TAGS, "classic": 3}, "genre": "romance", "form": "novel", "audience": "adult", "blurb": "A book."}
        self.assertEqual({}, self.merge([json.dumps(row)]))
        self.assertIn("tag classic comes from book-lists.json only", self.out)


class Spent(Folder):
    def test_adds_up_and_says_when_to_stop(self):
        run = lambda **more: quiet(screen.spent, types.SimpleNamespace(**{"step": "marking", "books": 0, "tokens": None, "limit": None, **more}))
        self.assertIn("60,000 of 8,000,000", run(books=120, tokens=60000))
        self.assertIn("marking: 8,010,000 of 8,000,000 tokens; stop and ask", run(step="trial, 120 a batch", tokens=7950000))
        self.assertEqual([("marking", 120, 60000), ("trial, 120 a batch", 0, 7950000)],
                         [(r["step"], r["books"], r["tokens"]) for r in screen.jsonl("book-runs.jsonl")])

    def test_another_step_has_a_limit_of_its_own_that_is_remembered(self):
        run = lambda **more: quiet(screen.spent, types.SimpleNamespace(**{"step": "series", "books": 0, "tokens": None, "limit": None, **more}))
        self.assertIn("series: 100 tokens and no limit yet", run(tokens=100))
        run(tokens=100, limit=250)
        out = run(tokens=100)
        self.assertIn("series: 300 of 250 tokens; stop and ask", out)
        self.assertIn("marking: 0 of 8,000,000", out)

    def test_a_trial_of_another_step_is_not_marking_and_the_limit_of_marking_can_be_raised(self):
        run = lambda **more: quiet(screen.spent, types.SimpleNamespace(**{"step": "marking", "books": 0, "limit": None, **more}))
        self.assertIn("trial, series: 300 of 250 tokens; stop and ask", run(step="trial, series", tokens=300, limit=250))
        self.assertIn("marking: 9,000,000 of 10,000,000 tokens\n", run(tokens=9000000, limit=10000000))


class Add(Folder):
    def setUp(self):
        super().setUp()
        os.mkdir("texts-cs")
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

    def test_a_row_from_before_the_new_tags_gets_an_old_profile_and_a_new_one_todays(self):
        write("book-screened.jsonl", self.screened(self.crime, {}), self.screened(self.love, {}, tagsVd="vd"))
        self.add(all=True)
        profiles = screen.similarity.save_profiles.call_args[0][0]
        self.assertEqual((None, "vd"), (profiles["c:vrah"].get("vd"), profiles["c:laska"].get("vd")))
        shelf = [{"id": i, "title": "T"} for i in profiles]
        os.mkdir("out")
        with mock.patch.multiple(screen.similarity, shelf=lambda: shelf, load_profiles=lambda: profiles):
            quiet(screen.similarity.batches, types.SimpleNamespace(add=True, redo=False, size=60, outdir="out", compact=False))
        self.assertEqual(["c:vrah"], [json.loads(l)["id"] for l in Path("out/profile_000.jsonl").read_text(encoding="utf-8").splitlines()])

    def test_a_czech_blurb_goes_to_the_second_file_and_passes_the_check_and_the_page(self):
        # Arrange
        blurb = Wider.BLURB
        row = self.screened(self.love, {}, blurbCs=blurb)
        del row["blurb"]
        write("book-screened.jsonl", row)
        texts = screen.texts
        # Act
        self.add(all=True)
        # Assert
        self.assertEqual([{"key": "laska", "blurb": blurb, "src": "library"}], texts.rows("texts-cs/wider.jsonl"))
        media = json.loads(Path("book-media.json").read_text(encoding="utf-8"))
        self.assertEqual({}, media["media"]["laska"])
        Path("book-media.json").write_text(json.dumps({**media, "readMedia": {}, "seriesMedia": {}}), encoding="utf-8")
        Path("book-worlds.json").write_text(json.dumps({"worlds": {}}), encoding="utf-8")
        with mock.patch.multiple(texts, common_words=lambda: {"mladá"}, names_seen=set):
            texts.sources.cache_clear()
            self.addCleanup(texts.sources.cache_clear)
            out = quiet(texts.check, None)
        self.assertIn("0 problems", out)
        page = {"books": [], "media": media["media"], "readMedia": {}, "seriesMedia": {}, "series": {}, "worlds": {}}
        site_books.apply_texts(page, Path("texts-cs"))
        self.assertEqual({"blurb": blurb}, page["media"]["laska"])

    def test_picked_takes_only_the_listed_ones(self):
        write("book-screened.jsonl", self.screened(self.crime, {}, tagsVd="vd"), self.screened(self.love, {}, tagsVd="vd"))
        Path("popular.tsv").write_text(f"genre\tlibraries\tid\nromance\t9\t{self.love}\n", encoding="utf-8")
        self.assertEqual({"Láska"}, set(self.add(all=True, picked="popular.tsv")))

    def test_picked_leaves_out_and_names_one_marked_before_the_newer_tags(self):
        write("book-screened.jsonl", self.screened(self.crime, {}), self.screened(self.love, {}, tagsVd="vd"))
        Path("popular.tsv").write_text(f"genre\tlibraries\tid\ndetective\t9\t{self.crime}\nromance\t9\t{self.love}\n", encoding="utf-8")
        self.assertEqual({"Láska"}, set(self.add(all=True, picked="popular.tsv")))
        self.assertIn("Vrah: marked before the newer tags", self.out)

    def test_a_volume_the_owner_rated_before_it_was_here_comes_for_everyone(self):
        write("book-screened.jsonl", *(self.screened(k, {}) for k in (self.crime, self.love, self.laugh)))
        self.rated_volumes()
        self.assertEqual(["Vrah"], [r["title"] for r, _ in screen.open_rows(screen.Decided(any_reader=True))])
        self.assertEqual([], screen.open_rows(screen.Decided()))
        self.assertEqual({"Vrah"}, set(self.add(all=True)))

    def test_a_rated_volume_takes_its_place_whatever_series_the_marking_pass_named(self):
        for more in ({}, {"series": "Jiná řada"}, {"series": "Případy", "n": 2}):
            with self.subTest(more):
                Path("book-cache.json").write_text(json.dumps({"books": []}), encoding="utf-8")
                write("book-screened.jsonl", self.screened(self.crime, {}, **more))
                self.rated_volumes()
                self.add(all=True)
                series = json.loads(Path("book-series.json").read_text(encoding="utf-8"))["series"]
                self.assertEqual(["pripady"], list(series))
                s = series["pripady"]
                self.assertEqual([{"key": "vrah", "n": 2, "was": "vrah-jan-novak"}], s["members"])
                self.assertEqual({"laska-eva-mala": None, "x": "vrah"}, {e["id"]: e.get("in") for e in s["others"]})
                self.assertNotIn("open", s)

    def test_a_rated_volume_under_another_number_is_left_out_and_named(self):
        write("book-screened.jsonl", self.screened(self.crime, {}, series="Případy", n=5))
        self.rated_volumes()
        self.assertEqual({}, self.add(all=True))
        self.assertIn("Vrah: the owner rated volume 2 of Případy, Vrah; which one this is needs a look", self.out)

    def test_a_rated_volume_with_another_original_title_and_no_number_is_left_out_and_named(self):
        for en, orig, here in (("Blood", "Murder", False), ("Murder", "Murder", True), (None, "Murder", True), ("Murder", None, True)):
            with self.subTest(en=en, orig=orig):
                Path("book-cache.json").write_text(json.dumps({"books": []}), encoding="utf-8")
                write("book-screened.jsonl", self.screened(self.crime, {}, en=en))
                self.put_series(pripady={"name": "Případy", "kind": "series", "members": [], "read": [], "others": [
                    {"id": "vrah-jan-novak", "n": 2, "title": "Vrah", "author": "Jan Novák", **({"orig": orig} if orig else {})}]})
                self.rated(("r:vrah-jan-novak", "Vrah", "Jan Novák"))
                self.assertEqual({"Vrah"} if here else set(), set(self.add(all=True)))
                self.assertEqual(not here, "Vrah: the owner rated volume 2 of Případy, Vrah; which one this is needs a look" in self.out)

    def test_a_run_that_failed_can_be_repeated_for_a_rated_volume(self):
        write("book-screened.jsonl", self.screened(self.crime, {}))
        self.rated_volumes()
        before = Path("book-series.json").read_text(encoding="utf-8")
        for target, name in ((screen.taste, "save_taste"), (screen.similarity, "save_profiles"), (screen.texts, "save")):
            with self.subTest(name), mock.patch.object(target, name, side_effect=OSError), self.assertRaises(OSError):
                self.add(all=True)
            self.assertEqual(before, Path("book-series.json").read_text(encoding="utf-8"))
        self.assertEqual({"Vrah"}, set(self.add(all=True)))

    def series_after(self, n, **series):
        self.put_series(**series)
        write("book-screened.jsonl", self.screened(self.crime, {}, series="Případy", n=n, volumes=9))
        self.add(all=True)
        return json.loads(Path("book-series.json").read_text(encoding="utf-8"))["series"]["pripady"]

    def test_a_new_series_has_no_total_and_an_open_list(self):
        s = self.series_after(1)
        self.assertEqual((True, None, [{"key": "vrah", "n": 1}]), (s["open"], s["volumes"], s["members"]))
        self.assertIn("1 series whose list of volumes is not confirmed, the ids for `series.py volumes --ids`:\npripady\n", self.out)

    def test_a_volume_opens_the_list_only_when_the_list_lacks_its_number(self):
        known = {"name": "Případy", "kind": "series", "members": [], "read": [], "volumes": 2,
                 "others": [{"id": "a", "n": 1, "title": "První"}, {"id": "b", "n": 2, "title": "Druhý"}]}
        for n, is_open in ((2, False), (3, True), (None, True)):
            with self.subTest(n):
                Path("book-cache.json").write_text(json.dumps({"books": []}), encoding="utf-8")
                s = self.series_after(n, pripady=known)
                self.assertEqual((is_open, 2), (s.get("open", False), s["volumes"]))
                self.assertEqual(is_open, "not confirmed" in self.out)

    def test_a_shared_world_gets_no_list(self):
        s = self.series_after(None, pripady={"name": "Případy", "kind": "universe", "members": [], "read": [], "volumes": None})
        self.assertNotIn("open", s)


if __name__ == "__main__":
    unittest.main()
