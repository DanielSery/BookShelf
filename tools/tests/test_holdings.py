"""python -m unittest discover -s tools/tests"""
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build_site as bs  # noqa: E402
import holdings as h  # noqa: E402
from site_parts import holdings as part  # noqa: E402

CODES = ["mkp", "mkvalmez", "knir", "nkp", "mzk", "vkol", "kjm", "mkhk", "mkplzen"]

# Answers of /api/v1/search recorded on 2026-12-29, the lists of libraries shortened.
GIRL_ON_TRAIN = [
    {"id": "mkpv.61743", "title": "Dívka ve vlaku",
     "authors": {"primary": {"Paula Hawkins, 1972-": []}, "secondary": {"Věra Klásková, 1970-": []}, "corporate": []},
     "formats": ["0/BOOKS/"], "dedupIds": ["mkpv.61743", "vkol.SVK01-001182110", "caslin.SKC01-007184034",
                                           "mzk.MZK01-001546632", "kjm.KjmUsCat*71414107", "mkp.4284836"]},
    {"id": "vkol.SVK01-001527082", "title": "Dívka ve vlaku",
     "authors": {"primary": {"Paula Hawkins, 1972-": []}, "secondary": [], "corporate": []},
     "formats": ["0/BOOKS/"], "dedupIds": ["vkol.SVK01-001527082", "nkp.NKC01-003760166"]},
    {"id": "mkhk.2286745", "title": "Dívka ve vlaku",
     "authors": {"primary": {"Paula Hawkins, 1972-": []}, "secondary": {"Tereza Bebarová, 1975-": []}, "corporate": []},
     "formats": ["0/BLIND/", "1/BLIND/AUDIO/"], "dedupIds": ["mkhk.2286745"]},
    {"id": "mkplzen.186685", "title": "Dívka ve vlaku",
     "authors": {"primary": [], "secondary": {"Tate Taylor": []}, "corporate": []},
     "formats": ["0/VISUAL_DOCUMENTS/", "0/VIDEO/"], "dedupIds": ["mkplzen.186685"]},
    {"id": "nkp.NKC01-000160786", "title": "Dívka, moře a noc",
     "authors": {"primary": {"Jacques Sternberg, 1923-2006": []}, "secondary": [], "corporate": []},
     "formats": ["0/BOOKS/"], "dedupIds": ["nkp.NKC01-000160786", "mkp.103452"]},
]


def record(title, *people, formats=("0/BOOKS/",), ids=("mkp.1",)):
    return {"id": ids[0], "title": title, "formats": list(formats), "dedupIds": list(ids),
            "authors": {"primary": {p: [] for p in people} or [], "secondary": [], "corporate": []}}


def book(title, author, *aliases, key="k"):
    return {"key": key, "titles": [title, *aliases], "author": author}


def answering(*answers, no_language=()):
    """A stand-in for fetch: each call gets the next list of records, one for records without a language its own."""
    left = list(answers)

    def get(path, params):
        found = no_language if h.NO_LANGUAGE in params else left.pop(0)
        if isinstance(found, Exception):
            raise found
        return json.dumps({"resultCount": len(found), "records": found, "status": "OK"})
    return get


class Matching(unittest.TestCase):
    def test_what_is_the_book_and_what_is_not(self):
        cases = [
            ("sure", "Trable", "Samantha Towle", record("Trable", "Samantha Towle")),
            ("sure", "O myších a lidech", "John Steinbeck",
             record("O myších a lidech : hra o 6 obrazech", "John Steinbeck, 1902-1968")),
            ("sure", "Slepá ulička", "Joy Fieldingová", record("Slepá ulička", "Joy Fielding, 1945-")),
            ("sure", "Slepá ulička", "Joy Fielding", record("Slepá ulička", "Joy Fieldingová")),
            ("sure", "Trable", "Towle, Samantha", record("Trable", "Towle Samantha")),
            ("sure", "Piknik u cesty", "Arkadij a Boris Strugačtí", record("Piknik u cesty", "Arkadij Strugackij")),
            ("sure", "Odsouzene mesto", "Arkady and Boris Strugatsky",
             record("Odsouzené město", "Arkadij Natanovič Strugackij, 1925-1991")),
            ("sure", "Bludiště odrazů", "Sergei Lukyanenko", record("Bludiště odrazů", "Sergej Vasil'jevič Luk'janenko, 1968-")),
            ("sure", "Trable", "Mónica Gutiérrez Artero", record("Trable", "Mónica Gutiérrez")),
            ("sure", "Běh o život", "Stephen King pod pseudonymem Richard Bachman",
             record("Běh o život", "Stephen King, 1947-")),
            ("sure", "Těžké melodično", "Terry Pratchett",
             record("Muži ve zbrani ; Těžké melodično", "Terry Pratchett, 1948-2015")),
            ("sure", "Protektorát I: Rychlostní zbraň", "Megan E. O'Keefe",
             record("Protektorát. Kniha I, Rychlostní zbraň", "Megan E. O'Keefe, 1985-")),
            ("unsure", "Wynd", "James Tynion IV", record("Wynd. Kniha první, Princův let", "James Tynion, IV")),
            ("sure", "Nefritové město", "Fonda Leeová", record("Nefritové město", "Fonda Lee")),
            ("sure", "Bajky", "Jean de La Fontaine", record("Bajky", "Jean de La Fontaine, 1621-1695")),
            (None, "Bajky", "Jean de La Fontaine", record("Bajky", "Félix María de Samaniego, 1745-1801")),
            ("sure", "Melissa", "Gino, Alex", record("Melissa", "Alex Gino, 1977-")),
            (None, "Melissa", "Gino, Alex", record("Melissa", "Jan Novák", "Alex Kučera")),
            ("sure", "Železný král", "Holly Blacková, Cassandra Clareová", record("Železný král", "Cassandra Clare")),
            ("unsure", "Duna", "Frank Herbert", record("Duna Spasitel Duny", "Frank Herbert, 1920-1986")),
            ("unsure", "Trable", "Samantha Towle", record("Trable")),
            (None, "Trable", "Samantha Towle", record("Trable", "Jan Novák")),
            (None, "Trable", "Samantha Towle", record("Trable", "Samantha Towle", formats=["0/AUDIO/", "1/AUDIO/CD/"])),
            (None, "Duna", "Frank Herbert", record("Dunaj", "Frank Herbert, 1920-1986")),
            (None, "Mauglí", "podle Rudyarda Kiplinga píše a kreslí Jan Hora",
             record("Mauglí", "Rudyard Kipling, 1865-1936", "Jan Novák")),
            ("sure", "Mauglí", "podle Rudyarda Kiplinga píše a kreslí Jan Hora", record("Mauglí", "Jan Hora, 1960-")),
            (None, "Mauglí", "Jan Hora (podle Rudyarda Kiplinga)", record("Mauglí", "Rudyard Kipling, 1865-1936")),
            ("sure", "Mauglí", "Jan Hora (podle Rudyarda Kiplinga)", record("Mauglí", "Jan Hora, 1960-")),
            (None, "Krakatit", "Jan Hora (podle Karla Čapka)", record("Krakatit", "Karel Čapek, 1890-1938")),
            (None, "Moby Dick", "Lance Stahlberg (adapting Herman Melville)",
             record("Moby Dick", "Herman Melville, 1819-1891")),
        ]
        for expected, title, author, found in cases:
            with self.subTest(title=title, author=author, found=found["title"]):
                self.assertEqual(h.judge(book(title, author), found), expected)

    def test_another_czech_title_of_the_same_work_counts(self):
        self.assertEqual(h.judge(book("Jana Eyrová", "Charlotte Brontëová", "Jane Eyre"),
                                 record("Jane Eyre", "Charlotte Brontë, 1816-1855")), "sure")


class LookUp(unittest.TestCase):
    def setUp(self):
        quiet = mock.patch.object(sys, "stderr", io.StringIO())
        quiet.start()
        self.addCleanup(quiet.stop)

    def look_up(self, *answers, books=None):
        return h.look_up(books or [book("Dívka ve vlaku", "Paula Hawkinsová")], CODES, answering(*answers))[0]

    def test_every_printed_edition_keeps_its_own_libraries(self):
        # Act
        entry = self.look_up(GIRL_ON_TRAIN)["k"]

        # Assert
        self.assertEqual(entry["r"], ["mkpv.61743", "vkol.SVK01-001527082"])
        self.assertEqual([h.held_by({"h": [bits]}, CODES) for bits in entry["h"]],
                         [{"mkp", "mzk", "vkol", "kjm"}, {"vkol", "nkp"}])

    def test_misses(self):
        cases = [("none", []), ("none", [GIRL_ON_TRAIN[4]]), ("unsure", [record("Dívka ve vlaku")])]
        for expected, found in cases:
            with self.subTest(expected=expected, found=len(found)):
                entry = self.look_up(found, found)["k"]
                self.assertEqual((entry["miss"], entry["at"]), (expected, h.today()))

    def test_a_book_with_more_records_than_one_answer_holds_is_read_to_the_end(self):
        # Arrange
        pages = [[record("Babička", "Božena Němcová", ids=(f"mkp.{n}",)) for n in ids]
                 for ids in (range(100), range(100, 130))]

        def get(path, params):
            page = int(dict(params).get("page", 1))
            return json.dumps({"resultCount": 130, "records": pages[page - 1], "status": "OK"})

        # Act
        entry = h.look_up([book("Babička", "Božena Němcová")], CODES, get)[0]["k"]

        # Assert
        self.assertEqual(len(entry["r"]), 130)

    def test_a_name_spelled_another_way_is_found_by_the_title(self):
        entry = self.look_up([], [record("Dívka ve vlaku", "Paula Hawkins", ids=("knir.5",))])["k"]
        self.assertEqual(entry["r"], ["knir.5"])

    def test_a_refused_later_page_keeps_the_others(self):
        # Arrange
        first = [record("Babička", "Božena Němcová", ids=(f"mkp.{n}",)) for n in range(100)]

        def get(path, params):
            if dict(params).get("page"):
                raise h.Refused("500")
            return json.dumps({"resultCount": 130, "records": first, "status": "OK"})

        # Act
        entries, unfinished = h.look_up([book("Babička", "Božena Němcová")], CODES, get)

        # Assert
        self.assertEqual((len(entries["k"]["r"]), unfinished), (100, {"k"}))

    def test_a_refused_first_search_leaves_the_lookup_unfinished(self):
        for by_title in ([], [record("Dívka ve vlaku", "Paula Hawkins")]):
            with self.subTest(by_title=len(by_title)):
                _, unfinished = h.look_up([book("Dívka ve vlaku", "Paula Hawkinsová")], CODES,
                                          answering(h.Refused("500"), by_title))
                self.assertEqual(unfinished, {"k"})

    def test_more_records_with_the_title_than_were_read_leave_the_book_unsure(self):
        def get(path, params):
            return json.dumps({"resultCount": 300, "records": [record("Host", "Jan Novák")], "status": "OK"})
        with mock.patch.object(h, "search_batch", return_value=([], set())):
            entries, unfinished = h.look_up([book("Host", "Karel Dvořák")], CODES, get)
        self.assertEqual((entries["k"]["miss"], unfinished), ("unsure", {"k"}))

    def test_a_foreign_edition_is_not_the_czech_book(self):
        # Arrange
        stranger = book("Cizinec", "Albert Camus", "L'étranger") | {"original": "L'Étranger"}
        in_english = book("Men without women", "Ernest Hemingway") | {"original": "Men Without Women"}
        cases = [("none", stranger, record("L'étranger", "Albert Camus, 1913-1960")),
                 (None, stranger, record("Cizinec", "Albert Camus, 1913-1960")),
                 (None, in_english, record("Men without women", "Ernest Hemingway, 1899-1961"))]
        for miss, wanted, found in cases:
            with self.subTest(found=found["title"]):
                # Act: nothing in Czech, then the search in any language
                entry = self.look_up([], [found], books=[wanted])["k"]

                # Assert
                self.assertEqual(entry.get("miss"), miss)

    def test_an_edition_without_a_language_counts_unless_it_has_the_original_title(self):
        # Arrange
        wanted = book("Cizinec", "Albert Camus", "L'étranger") | {"original": "L'Étranger"}
        czech = [record("Cizinec", "Albert Camus", ids=("mkp.1",))]
        no_language = [record("Cizinec", "Albert Camus", ids=("knir.2",)),
                       record("L'étranger", "Albert Camus", ids=("mzk.3",))]

        # Act
        entries, unfinished = h.look_up([wanted], CODES, answering(czech, no_language=no_language))

        # Assert
        self.assertEqual((sorted(entries["k"]["r"]), unfinished), (["knir.2", "mkp.1"], set()))

    def test_a_refused_search_without_a_language_leaves_the_lookup_unfinished(self):
        _, unfinished = h.look_up([book("Dívka ve vlaku", "Paula Hawkinsová")], CODES,
                                  answering(GIRL_ON_TRAIN, no_language=h.Refused("500")))
        self.assertEqual(unfinished, {"k"})

    def test_an_ebook_lent_through_palmknihy(self):
        # Arrange
        def ebook(source, title="Dívka ve vlaku"):
            return record(title, "Paula Hawkins", formats=("0/EBOOK/",), ids=(source,))
        lent, printed = ebook("palmknihy.7"), record("Dívka ve vlaku", "Paula Hawkins")
        cases = [("beside print", [printed, lent], (["mkp.1"], None, "palmknihy.7")),
                 ("alone", [lent], ([], None, "palmknihy.7")),
                 ("unsure in print", [record("Dívka ve vlaku"), lent], (None, "unsure", "palmknihy.7")),
                 ("another source", [ebook("bookport.7")], (None, "none", None)),
                 ("another book", [ebook("palmknihy.7", "Dívka v ledu")], (None, "none", None))]
        for name, found, expected in cases:
            with self.subTest(name):
                # Act
                entry = self.look_up(found, found)["k"]

                # Assert
                self.assertEqual((entry.get("r"), entry.get("miss"), entry.get("e")), expected)

    def test_a_refused_search_is_split_and_spares_the_other_books(self):
        # Arrange
        books = [book("Dívka ve vlaku", "Paula Hawkinsová"), book("Trable", "Samantha Towle", key="t")]
        no = h.Refused("500")

        # Act
        entries = self.look_up(no, no, [record("Trable", "Samantha Towle")], no, books=books)

        # Assert
        self.assertEqual(entries["k"]["miss"], "unsure")
        self.assertEqual(entries["t"]["r"], ["mkp.1"])

    def test_no_entry_is_written_while_the_portal_is_down(self):
        books = [book("Dívka ve vlaku", "Paula Hawkinsová"), book("Trable", "Samantha Towle", key="t")]
        for down in ([h.LookupFailed("503")], [h.Refused("500")] * 6):
            with self.subTest(down=down), self.assertRaises(h.LookupFailed):
                self.look_up(*down, books=books)

    def test_books_the_portal_cannot_search_for_are_unsure_while_it_answers_others(self):
        # Arrange
        books = [book("Dívka ve vlaku", "Paula Hawkinsová"), book("Trable", "Samantha Towle", key="t")]
        known = [record("Babička", "Božena Němcová")]

        # Act
        entries = self.look_up(*[h.Refused("500")] * 5, known, books=books)

        # Assert
        self.assertEqual({k: e["miss"] for k, e in entries.items()}, {"k": "unsure", "t": "unsure"})


class Refresh(unittest.TestCase):
    def test_libraries_change_and_a_book_with_a_record_gone_is_searched_again(self):
        # Arrange
        one, two = h.bitset({"mkp"}, CODES), h.bitset({"mzk"}, CODES)
        entries = {"a": {"r": ["mkp.1"], "h": [one], "at": "2026-01-01"},
                   "b": {"r": ["mzk.3", "mkp.4"], "h": [two, one], "at": "2026-01-01"},
                   "c": {"r": ["mkp.4"], "h": [one], "e": "palmknihy.5", "q": "12345678", "at": "2026-01-01"}}
        before = dict(entries["b"])
        answer = [{"id": "mkp.1", "dedupIds": ["mkp.1", "knir.9", "caslin.7"]},
                  {"id": "mkp.4", "dedupIds": ["mkp.4"]}, {"id": "palmknihy.5", "dedupIds": ["palmknihy.5"]}]

        # Act
        search_again = h.refresh(entries, ["a", "b", "c"], CODES, answering(answer))

        # Assert
        self.assertEqual(search_again, ["b"])
        self.assertEqual(h.held_by(entries["a"], CODES), {"mkp", "knir"})
        self.assertEqual(entries["b"], before)
        self.assertEqual(entries["c"], {"r": ["mkp.4"], "h": [one], "e": "palmknihy.5", "q": "12345678",
                                        "at": h.today()})

    def test_a_refused_search_keeps_known_editions(self):
        # Arrange
        entries = {"known": {"r": ["mkp.1"], "h": ["AQ=="], "at": "2026-01-01"}}
        miss = {"miss": "unsure", "at": h.today()}

        # Act
        h.take(entries, {"known": miss, "new": dict(miss)}, {"known", "new"})

        # Assert
        self.assertEqual(entries, {"known": {"r": ["mkp.1"], "h": ["AQ=="], "at": h.today()}, "new": miss})

    def test_an_unfinished_lookup_keeps_print_and_ebook_each_on_its_own(self):
        printed, ebook = {"r": ["mkp.1"], "h": ["AQ=="]}, {"e": "palmknihy.7"}
        more = {"r": ["mkp.1", "mzk.3"], "h": ["AQ==", "EA=="]}
        unsure, only_ebook = {"miss": "unsure"}, {"r": [], "h": []} | ebook
        cases = [(printed, unsure | ebook, printed | ebook), (printed | ebook, more, more | ebook),
                 (printed | ebook, unsure, printed | ebook), (only_ebook, unsure, only_ebook),
                 (only_ebook, printed, printed | ebook), (unsure, printed, printed)]
        for known, found, expected in cases:
            with self.subTest(known=known, found=found):
                entries = {"k": known | {"q": "1", "at": "2026-01-01"}}
                h.take(entries, {"k": found | {"q": "1", "at": h.today()}}, {"k"})
                self.assertEqual(entries["k"], expected | {"q": "1", "at": h.today()})

    def test_a_refused_search_for_a_changed_title_does_not_keep_the_editions_of_the_old_one(self):
        entries = {"k": {"r": ["mkp.1"], "h": ["AQ=="], "q": "old", "at": "2026-01-01"}}
        miss = {"miss": "unsure", "q": "new", "at": h.today()}
        h.take(entries, {"k": miss}, {"k"})
        self.assertEqual(entries, {"k": miss})

    def test_an_empty_answer_changes_nothing(self):
        entries = {k: {"r": ["mzk.3"], "h": [""], "at": "2026-01-01"} for k in "ab"}
        with self.assertRaises(h.LookupFailed):
            h.refresh(entries, ["a", "b"], CODES, answering([]))
        self.assertEqual(entries["b"]["at"], "2026-01-01")


class Due(unittest.TestCase):
    def test_books_without_an_entry_then_old_misses_and_old_matches_oldest_first(self):
        # Arrange
        books = {k: book(k, "Jan Hora") for k in ("new", "missed", "newer", "older", "fresh", "ebook")}
        entries = {"missed": {"miss": "none", "at": "2026-01-01"}, "ebook": {"r": [], "h": [], "at": "2026-01-02"},
                   "newer": {"r": ["mkp.1"], "h": [""], "at": "2026-02-01"},
                   "older": {"r": ["mkp.2"], "h": [""], "at": "2026-01-01"},
                   "fresh": {"r": ["mkp.3"], "h": [""], "at": h.today()}}
        for key, entry in entries.items():
            entry["q"] = h.asked_with(books[key])

        # Act
        ask, known = h.due(entries, books, stale=25)

        # Assert
        self.assertEqual((ask, known), (["new", "missed", "ebook"], ["older", "newer"]))

    def test_a_changed_title_is_looked_up_again_before_the_refresh(self):
        # Arrange
        old, fixed = book("Dívka ve vlak", "Paula Hawkinsová"), book("Dívka ve vlaku", "Paula Hawkinsová")
        entries, _ = h.look_up([old], CODES, answering([record("Dívka ve vlak", "Paula Hawkins")]))
        self.assertEqual(h.due(entries, {"k": old}, stale=25), ([], []))

        # Act
        ask, known = h.due(entries, {"k": fixed}, stale=25)
        h.take(entries, *h.look_up([fixed], CODES, answering(GIRL_ON_TRAIN)))

        # Assert
        self.assertEqual((ask, known), (["k"], []))
        self.assertEqual(entries["k"]["r"], ["mkpv.61743", "vkol.SVK01-001527082"])
        self.assertEqual(h.due(entries, {"k": fixed}, stale=25), ([], []))


class Site(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        libraries = [{"code": c, "name": c, "town": "", "region": "", "public": True} for c in CODES]
        (self.root / "book-libraries.json").write_text(json.dumps({"libraries": libraries}), encoding="utf-8")

    def read(self, name):
        return json.loads((self.root / "out/data" / f"{name}.json").read_text(encoding="utf-8"))

    def test_the_files_the_page_loads(self):
        # Arrange: Rožnov holds only the second edition of the first book
        h.save({"kniha": {"r": ["nkp.1", "knir.2"], "at": "2026-12-02",
                          "h": [h.bitset({"nkp", "mkp"}, CODES), h.bitset({"knir", "mkp"}, CODES)]},
                "jina": {"r": ["mkp.3"], "h": [h.bitset({"mkp"}, CODES)], "at": "2026-12-01"},
                "jen-e-kniha": {"r": [], "h": [], "e": "palmknihy.5", "at": "2026-12-02"},
                "nejista": {"miss": "unsure", "e": "palmknihy.6", "at": "2026-11-01"}}, self.root / "book-holdings.json")

        # Act
        part.build(self.root / "out", self.root)

        # Assert
        self.assertEqual(self.read("held/knir"), ["kniha"])
        self.assertEqual(self.read("held/mkp"), ["jina", "kniha"])
        self.assertEqual(self.read("held/mzk"), [])
        self.assertEqual(self.read("popular"), {"jen-e-kniha": 0, "jina": 1, "kniha": 3})
        self.assertEqual(self.read("ebooks"), {"jen-e-kniha": "palmknihy.5", "nejista": "palmknihy.6"})
        self.assertEqual(self.read("where/" + bs.chunk("kniha"))["kniha"],
                         [{"r": "nkp.1", "l": [0, 3]}, {"r": "knir.2", "l": [0, 2]}])
        self.assertEqual(self.read("libraries")["at"], "2026-12-01")
        self.assertEqual([lib["code"] for lib in self.read("libraries")["libraries"]], CODES)

    def test_a_library_added_later_is_not_in_older_bitsets(self):
        # Arrange
        h.save({"kniha": {"r": ["mkp.1"], "h": [h.bitset({"mkp"}, CODES[:3])], "at": "2026-12-02"}},
               self.root / "book-holdings.json")

        # Act
        part.build(self.root / "out", self.root)

        # Assert
        self.assertEqual(self.read("held/mkplzen"), [])
        self.assertEqual(self.read("popular"), {"kniha": 1})


class Requests(unittest.TestCase):
    def setUp(self):
        self.now, self.slept = 1000.0, []

        def sleep(seconds):
            self.slept.append(seconds)
            self.now += seconds
        for target, name, value in ((h, "_last_request", 1000.0), (h.time, "monotonic", lambda: self.now),
                                    (h.time, "sleep", sleep), (sys, "stderr", io.StringIO())):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def answers(self, *answers):
        good = mock.MagicMock()
        good.__enter__.return_value.read.return_value = b"{}"
        errors = [good if a == 200 else urllib.error.HTTPError("", a, "", {}, None) for a in answers]
        return mock.patch.object(h.urllib.request, "urlopen", side_effect=errors)

    def test_requests_wait_for_each_other(self):
        with self.answers(200, 200):
            h.fetch("/a", [])
            h.fetch("/b", [])
        self.assertEqual(self.slept, [h.PACE, h.PACE])

    def test_an_outage_is_waited_out(self):
        with self.answers(503, 502, 200):
            self.assertEqual(h.fetch("/a", []), "{}")
        self.assertGreaterEqual(sum(self.slept), sum(h.RETRY_WAITS[:2]))

    def test_a_question_the_portal_cannot_answer_is_asked_twice_only(self):
        with self.answers(500, 500), self.assertRaises(h.Refused):
            h.fetch("/a", [])


if __name__ == "__main__":
    unittest.main()
