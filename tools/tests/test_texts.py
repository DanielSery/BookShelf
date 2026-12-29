"""python -m unittest discover -s tools/tests"""
import os
import sys
import unittest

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
