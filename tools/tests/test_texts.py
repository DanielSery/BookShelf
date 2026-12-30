"""python -m unittest discover -s tools/tests"""
import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import texts

COMMON = {"město", "muž", "moře", "hledá", "každý"}
NAMES = {"Zdislava"}
ITEM = {"title": "Kronika", "original": "The Chronicle of the Sea", "author": "Jana Nová", "volumes": [],
        "summary": "Mladý Marek Dvořák se po letech vrací do města u moře a hledá tam svého ztraceného bratra Karla.",
        "en": {"blurb": "Marek returns to his town by the sea and looks for his brother.", "treasure": "The sea."}}


def found(text, field="blurb", item=ITEM):
    return texts.problems(field, text, item, COMMON, NAMES)


class Problems(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual([], found("Marek přijíždí po letech domů k moři, aby zjistil, co se stalo s Karlem."))

    def test_each_problem_is_named(self):
        cases = {
            "length": "Krátký text.",
            "more than one sentence": "Marek přijíždí po letech domů k moři. Hledá tam ztraceného bratra.",
            "no full stop": "Marek přijíždí po letech domů k moři a hledá ztraceného bratra",
            "English left in": "Marek přijíždí po letech domů k moři and looks for the ztraceného bratra.",
            "accents missing": "Marek se vraci po letech domu k mori, aby zjistil, co se stalo s jeho bratrem, "
                               "o kterem uz nikdo nemluvi.",
            "quotation marks": 'Marek přijíždí domů k moři, kterému se tu říká "Velká voda".',
            "addresses the reader": "Marek přijíždí domů k moři a jeho hledání vás nepustí ani na chvíli.",
            "copied from the summary": "Marek se po letech vrací do města u moře a hledá tam pravdu.",
            "names in neither source": "Marek přijíždí po letech domů k moři, kde na něj čeká Zdislava.",
        }
        for problem, text in cases.items():
            with self.subTest(problem):
                self.assertIn(problem, "; ".join(found(text)))

    def test_pitch_may_have_more_sentences(self):
        text = "Marek přijíždí po letech domů k moři. Hledá tam ztraceného bratra, o kterém už ve městě nikdo nemluví. " \
               "Každý si ale pamatuje něco jiného."
        self.assertEqual([], found(text, "pitch"))

    def test_original_title_is_not_english_left_in(self):
        self.assertEqual([], found("Marek přijíždí domů k moři a píše tam knihu The Chronicle of the Sea."))

    def test_only_notes_may_be_empty(self):
        self.assertEqual([], found("", "note"))
        self.assertEqual(["empty"], found("", "blurb"))


class Names(unittest.TestCase):
    def test_declined_and_respelled_names_are_related(self):
        for a, b in (("Marka", "Marek"), ("Živaga", "Zhivago"), ("Sergejovi", "Sergey"), ("Olze", "Olga"),
                     ("Darrowa", "Darrow")):
            with self.subTest(a):
                self.assertTrue(texts.related(a, b))

    def test_other_names_are_not(self):
        for a, b in (("Zdislava", "Karel"), ("Marta", "Petr"), ("Robert", "Roland")):
            with self.subTest(a):
                self.assertFalse(texts.related(a, b))

    def test_known_names_in_other_cases(self):
        for name in ("Dánové", "Dána", "Němce", "Řekové", "Říma", "Labem", "Marsu", "Amerikou", "Praze"):
            with self.subTest(name):
                self.assertTrue(texts.known_form(name))

    def test_names_that_only_begin_like_a_known_one(self):
        for name in ("David", "Daniel", "Richard", "Laura", "Magda", "Martin", "Norbert"):
            with self.subTest(name):
                self.assertFalse(texts.known_form(name))
                self.assertEqual([name], texts.unknown_names(f"Potká ho {name}.", {"en": {}}, COMMON, NAMES))

    def test_word_that_opens_a_sentence(self):
        self.assertEqual([], texts.unknown_names("Naordinuje mu moře.", ITEM, COMMON, NAMES))
        self.assertEqual(["Zdislava"], texts.unknown_names("Mlčí. Zdislava čeká.", ITEM, COMMON, NAMES))

    def test_unknown_word_inside_a_sentence(self):
        self.assertEqual(["Bořivoj"], texts.unknown_names("Potká ho Bořivoj.", ITEM, COMMON, NAMES))


class Tidy(unittest.TestCase):
    def test_dashes_dots_and_spaces(self):
        self.assertEqual("Dům – starý – mlčí…", texts.tidy(" Dům - starý—mlčí... "))


class Lines(unittest.TestCase):
    def test_field_without_english_is_refused(self):
        line = {"id": "shelf:x", "blurb": "Marek přijíždí po letech domů k moři, aby našel Karla.",
                "treasure": "Moře, které v každé kapitole vypadá trochu jinak.", "pitch": "Navíc."}
        self.assertEqual(["pitch: not in the English data"], texts.line_problems(line, ITEM, COMMON, NAMES))

    def test_record_keeps_the_order_of_the_contract(self):
        r = texts.record("shelf", ("x",), {"treasure": "T.", "blurb": "B."}, ITEM)
        self.assertEqual(["key", "blurb", "treasure", "src"], list(r))
        self.assertEqual("en+library", r["src"])


class CzechOnly(unittest.TestCase):
    BLURB = "Marek přijíždí po letech domů k moři, aby zjistil, co se stalo s Karlem."

    def test_a_book_without_english_texts_needs_a_blurb_and_nothing_else(self):
        item = {**ITEM, "en": {}, "blurbFrom": "summary"}
        self.assertEqual([], texts.line_problems({"blurb": self.BLURB}, item, COMMON, NAMES))
        self.assertEqual(["blurb: no text"], texts.line_problems({}, item, COMMON, NAMES))
        self.assertEqual(["pitch: not in the English data"],
                         texts.line_problems({"blurb": self.BLURB, "pitch": "Navíc."}, item, COMMON, NAMES))

    def test_an_english_text_added_later_may_wait_and_never_costs_the_blurb(self):
        # Arrange
        item = {**ITEM, "en": {"pitch": "A man looks for his brother.", "treasure": "The sea."}, "blurbFrom": "summary"}
        pitch = {"pitch": "Marek se vrací k moři a ptá se po bratrovi, jenže každý ve městě mlčí. Čím déle hledá, tím víc se bojí, "
                          "že ho nikdo nechce najít a že pravdu znal od začátku."}
        self.addCleanup(os.chdir, os.getcwd())
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            os.mkdir("texts-cs")
            texts.write("texts-cs/wider.jsonl", [{"key": "x", "blurb": self.BLURB, **pitch, "src": "library"}])
            texts.write("new.jsonl", [{"id": "shelf:x", "treasure": "Moře, které v každé kapitole vypadá trochu jinak."}])
            # Act
            with mock.patch.multiple(texts, sources=lambda: {"shelf": {("x",): item}}, common_words=lambda: COMMON, names_seen=lambda: NAMES), \
                    contextlib.redirect_stdout(io.StringIO()):
                texts.merge(types.SimpleNamespace(files=["new.jsonl"], force=True))
            found = texts.rows("texts-cs/wider.jsonl")
            os.chdir("..")
        # Assert
        self.assertEqual([], texts.line_problems({"blurb": self.BLURB}, item, COMMON, NAMES))
        self.assertEqual([{"key": "x", "blurb": self.BLURB, **pitch, "treasure": "Moře, které v každé kapitole vypadá trochu jinak.", "src": "library"}], found)

    def test_a_key_stays_in_its_file_and_a_new_one_goes_to_the_second(self):
        self.addCleanup(os.chdir, os.getcwd())
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            os.mkdir("texts-cs")
            texts.write("texts-cs/shelf.jsonl", [{"key": "a", "blurb": "A."}])
            texts.write("texts-cs/wider.jsonl", [{"key": "b", "blurb": "B."}])
            texts.save("shelf", {**texts.written("shelf"), ("c",): {"key": "c", "blurb": "C."}, ("b",): {"key": "b", "blurb": "B2."}})
            first, second = (texts.rows(f"texts-cs/{f}.jsonl") for f in ("shelf", "wider"))
            os.chdir("..")
        self.assertEqual([{"key": "a", "blurb": "A."}], first)
        self.assertEqual([{"key": "b", "blurb": "B2."}, {"key": "c", "blurb": "C."}], second)


class Summaries(unittest.TestCase):
    RECORDS = [{"id": "1", "k": "beh-o-zivot~stephen-king", "a": "Běh."},
               {"id": "2", "k": "hrrr-na-ne~terry-pratchett", "a": "Dvojkniha."},
               {"k": "posledni-kontinent~terry-pratchett", "a": "Kontinent."},
               {"id": "3", "k": "divoke-labute~jung-changova", "a": "Labutě."},
               {"k": "divoke-labute~jung-chang", "a": "Mao."}, {"id": "4", "k": "erik~terry-pratchett"}]

    def found(self, *books):
        books = [{"key": k, "title": t, "author": a, "cz": {"recordId": r}} for k, t, a, r in books]
        return texts.summaries(books, self.RECORDS)

    def test_books_that_share_a_record_all_get_its_summary(self):
        self.assertEqual({"a": "Běh.", "b": "Běh."}, self.found(
            ("a", "Beh o zivot", "Richard Bachman", "1"), ("b", "Běh o život", "Stephen King", "1")))

    def test_own_summary_wins_over_the_record_of_another_volume(self):
        self.assertEqual({"a": "Kontinent."}, self.found(("a", "Poslední kontinent", "Terry Pratchett", "2")))

    def test_linked_record_of_the_same_title_wins(self):
        self.assertEqual({"a": "Labutě."}, self.found(("a", "Divoké labutě", "Jung Chang", "3")))

    def test_record_without_a_summary(self):
        self.assertEqual({}, self.found(("a", "Erik", "Terry Pratchett", "4")))


class Worlds(unittest.TestCase):
    def test_paths(self):
        world = {"lines": [{"id": "a", "note": "A"}, {"id": "b"}], "books": [{"id": "b1", "note": "B"}],
                 "links": [{"note": "L"}], "arcs": [{}, {"note": "R"}], "reading": {"note": "O"}}
        self.assertEqual({"lines/a/note": "A", "books/b1/note": "B", "links/0/note": "L", "arcs/1/note": "R",
                          "reading/note": "O"}, texts.world_texts(world))


class Titles(unittest.TestCase):
    def test_accents_come_from_the_record_and_capitals_from_the_shelf(self):
        self.assertEqual("Před očima Západu", texts.with_accents("Pred ocima Zapadu", "Před očima západu /"))

    def test_other_differences_are_left_alone(self):
        self.assertIsNone(texts.with_accents("Dokonala", "Dokonalá partie"))
        self.assertIsNone(texts.with_accents("Dokonalá", "Dokonala"))

    def test_only_books_that_lack_accents_are_listed(self):
        books = [{"key": "a", "title": "Perfect", "czTitle": "Dokonala", "author": "Cecelia Ahern"},
                 {"key": "b", "title": "Smrtelni bohove", "author": "David Senk"},
                 {"key": "c", "title": "Moře", "author": "Jan Novák"},
                 {"key": "d", "title": "Fingersmith", "czTitle": "Zlodejka", "author": "Sarah Waters"},
                 {"key": "e", "title": "Kour", "author": "Dan Vyleta"}]
        records = [{"t": "Zlodějka /", "a": "Sarah Watersová"}, {"t": "Kouř", "a": "Eva Malá"},
                   {"t": "Dokonalá", "a": "Cecelia Ahern"}, {"t": "Smrtelní bohové", "a": ""}, {"t": "Moře", "a": "Jan Novák"}]
        self.assertEqual([{"key": "a", "czTitle": "Dokonalá"}, {"key": "b", "czTitle": "Smrtelní bohové"},
                          {"key": "d", "czTitle": "Zlodějka"}],
                         texts.accent_fixes(books, records))


if __name__ == "__main__":
    unittest.main()
