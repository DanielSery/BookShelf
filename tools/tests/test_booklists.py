"""python -m unittest discover -s tools/tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import booklists as bl  # noqa: E402


def same(title, author, item_title, item_author, cz=None):
    return bl.same_book(bl.book_forms({"title": title, "czTitle": cz, "author": author}),
                        {"title": item_title if isinstance(item_title, list) else [item_title], "author": [item_author] if item_author else []})


class Match(unittest.TestCase):
    def test_the_same_book(self):
        for found in [same("The Left Hand of Darkness", "Ursula K. Le Guinová", ["Left Hand of Darkness", "x"], "Ursula K. Le Guin"),
                      same("Life of Pi", "Yann Martel", "Pí a jeho život", "Y. Martel", cz="Pí a jeho život"),
                      same("Výdech (Exhalation)", "Ted Chiang", "Exhalation", "Ted Chiang"),
                      same("Já, Finis", "Dvořák, Václav", "Já, Finis", "Václav Dvořák"),
                      same("Hobit aneb Cesta tam a zase zpátky", "J. R. R. Tolkien", "Hobit", "John Ronald Reuel Tolkien")]:
            self.assertIs(found, True)

    def test_an_unsure_one_is_left_to_somebody_who_looks(self):
        for found in [same("Dune: The Duke of Caladan", "Brian Herbert", "Duna", "Frank Herbert", cz="Duna"),
                      same("Dune: House Atreides", "Frank Herbert", "Dune", "Frank Herbert"),
                      same("White Nights", "Fyodor Dostoevsky", "White Nights", "Fjodor Dostojevskij"),
                      same("Povídky z druhé kapsy", "Karel Čapek", "Povídky z jedné kapsy", "K. Čapek"),
                      same("Beowulf", "", "Beowulf", "")]:
            self.assertIsNone(found)

    def test_another_book(self):
        for found in [same("Matka", "Karel Čapek", "Matka", "Maxim Gorkij"), same("Emma", "Jane Austen", "Pýcha a předsudek", "Jane Austen")]:
            self.assertIs(found, False)

    def test_a_prize_of_a_person_needs_the_full_name(self):
        for expected, author in [(True, "Olga Tokarczuková"), (None, "O. Tokarczuk"), (False, "Jan Tokarczuk")]:
            with self.subTest(author=author):
                self.assertIs(bl.same_author(author, {"author": ["Olga Tokarczuk"]}), expected)

    def test_places_and_decisions(self):
        # Arrange
        item = {"title": ["Duna"], "author": ["Frank Herbert"], "year": 1966, "source": "https://w/1"}
        school = {"title": ["Solaris"], "author": ["S. Lem"]}
        doc = {"decided": [], "lists": [{"id": "hugo", "kind": "prize", "url": "https://h", "items": [item]},
                                        {"id": "s1", "kind": "school", "url": "https://s", "year": "2025/26", "items": [school, school]}]}
        books = {"c:duna": {"title": "Duna", "author": "Brian Herbert"}, "c:solaris": {"title": "Solaris", "author": "Stanisław Lem"}}
        # Act
        places, unsure = bl.find(doc, books)
        doc["decided"] = [["c:duna", bl.item_key(item), True]]
        after, none = bl.find(doc, books)
        # Assert
        self.assertEqual(places, {"c:solaris": [{"list": "s1", "year": "2025/26", "source": "https://s"}]})
        self.assertEqual([(i, where) for i, where, _ in unsure], [("c:duna", "hugo")])
        self.assertEqual((after["c:duna"], none), ([{"list": "hugo", "year": 1966, "source": "https://w/1"}], []))


class Tags(unittest.TestCase):
    def test_rules(self):
        kinds = {"hugo": "prize", "s1": "school", "s2": "school", "s3": "school"}
        for expected, on, age in [(["prize-winner"], ["hugo"], {"year": 1800}), ([], ["s1", "s2"], None), ([], ["s1"], {"year": 2010}),
                                  (["classic"], ["s1"], {"year": 1965}), ([], ["s1"], {"year": 1966}),
                                  (["classic", "school-reading"], ["s1", "s2", "s3"], {"year": 1900}),
                                  (["prize-winner", "school-reading"], ["hugo", "s1", "s2", "s3"], None)]:
            with self.subTest(on=on, age=age):
                self.assertEqual(bl.tags_of([{"list": x} for x in on], kinds, age, 2026), expected)


class Magnesia(unittest.TestCase):
    def test_only_winners_are_read(self):
        # Arrange
        def article(slug, title, won):
            return (f'<article class="x"><a href="/knihy/{slug}" class="book-cover__link" title="{title}">'
                    f'{"<span class=winner-label>Vítěz</span>" if won else ""}</a></article>')
        page = ('<section class="book-category s"><!--[--><h2 class="book-category__name s">Litera za prózu</h2>'
                + article("a", "A &amp; B", True) + article("c", "C", False) + "</section>")
        # Act / Assert
        self.assertEqual(bl.magnesia_winners(page), [("Litera za prózu", "A & B", "/knihy/a")])


class RealLists(unittest.TestCase):
    def test_every_place_names_a_known_list_and_a_source(self):
        # Arrange
        doc = bl.load()
        lists = {x["id"]: x["kind"] for x in doc["lists"]}
        # Act / Assert
        self.assertGreaterEqual(list(lists.values()).count("school"), 10)
        for i, b in doc["books"].items():
            self.assertTrue(all(p["list"] in lists and p["source"].startswith("https://") for p in b["on"]), i)
            self.assertEqual(b["tags"], bl.tags_of(b["on"], lists, doc["ages"].get(i), doc["year"]), i)


if __name__ == "__main__":
    unittest.main()
