"""python -m unittest discover -s tools/tests"""
import contextlib
import io
import json
import socket
import subprocess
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

# Answers of /api/v1/record recorded on 2026-12-29, the lists of merged records shortened.
ODYSSEY = [
    {"id": "mkjihlava.490824", "publicationDates": ["2016"],
     "dedupIds": ["mkjihlava.490824", "nkp.NKC01-002842799", "mkp.4294845",
                  "mkvalmez.38ea0f34-83d8-4d77-bf91-bdb0e3e994ed", "mzk.MZK01-001550530"]},
    {"id": "knir.e7e852e9-67c0-4103-9fee-f8394d0a08ac", "publicationDates": ["1959"],
     "dedupIds": ["knir.e7e852e9-67c0-4103-9fee-f8394d0a08ac"]},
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

    def test_each_edition_keeps_its_own_year_and_home_records(self):
        # Arrange: the edition most libraries hold is the last found, and comes twice
        editions = [record("Trable", "Samantha Towle", ids=ids) | dates for ids, dates in (
            (("mkp.1",), {}), (("mzk.2", "knir.7", "mkvalmez.8"), {"publicationDates": ["1999"]}),
            (("knir.3", "mkp.4", "nkp.5", "caslin.6"), {"publicationDates": ["[2016]", "2017"]}))]

        # Act
        entry = self.look_up([*editions, editions[2]], books=[book("Trable", "Samantha Towle")])["k"]

        # Assert
        self.assertEqual(list(zip(entry["r"], entry["y"], entry["m"], strict=True)),
                         [("knir.3", 2016, ["knir.3"]), ("mzk.2", 1999, ["knir.7", "mkvalmez.8"]), ("mkp.1", None, [])])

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

    def test_books_with_more_records_than_one_answer_holds_are_read_on_together(self):
        # Arrange
        books = [book("Babička", "Božena Němcová", key="a"), book("Host", "Karel Dvořák", key="b")]
        every = ([record("Babička", "Božena Němcová", ids=(f"mkp.{n}",)) for n in range(120)]
                 + [record("Host", "Karel Dvořák", ids=(f"knir.{n}",)) for n in range(10)])
        asked = []

        def get(path, params):
            if h.NO_LANGUAGE in params:
                return json.dumps({"resultCount": 0, "records": [], "status": "OK"})
            page = int(dict(params).get("page", 1))
            asked.append(page)
            return json.dumps({"resultCount": 130, "records": every[100 * page - 100:100 * page], "status": "OK"})

        # Act
        entries, unfinished = h.look_up(books, CODES, get)

        # Assert
        self.assertEqual((asked, unfinished), ([1, 2], set()))
        self.assertEqual((len(entries["a"]["r"]), len(entries["b"]["r"])), (120, 10))

    def test_books_whose_records_do_not_all_come_are_asked_for_one_by_one(self):
        # Arrange: a second page is refused, or repeats records of the first one
        books = [book("Babička", "Božena Němcová", key="a"), book("Host", "Karel Dvořák", key="b")]
        found = {"Babička": [record("Babička", "Božena Němcová", ids=(f"mkp.{n}",)) for n in range(100)],
                 "Host": [record("Host", "Karel Dvořák", ids=("knir.1",))]}

        for refused in (True, False):
            def get(path, params):
                asked = dict(params)
                if h.NO_LANGUAGE in params:
                    return json.dumps({"resultCount": 0, "records": [], "status": "OK"})
                if "lookfor1[]" in asked:
                    if refused and "page" in asked:
                        raise h.Refused("500")
                    return json.dumps({"resultCount": 101, "records": found["Babička"], "status": "OK"})
                one = found["Babička" if ("lookfor0[]", '"Babička"') in params else "Host"]
                return json.dumps({"resultCount": len(one), "records": one, "status": "OK"})

            with self.subTest(refused=refused), mock.patch.object(sys, "stderr", io.StringIO()):
                # Act
                entries, unfinished = h.look_up(books, CODES, get)

                # Assert
                self.assertEqual(unfinished, set())
                self.assertEqual((len(entries["a"]["r"]), entries["b"]["r"]), (100, ["knir.1"]))

    def test_a_name_spelled_another_way_is_found_by_the_title(self):
        entry = self.look_up([], [record("Dívka ve vlaku", "Paula Hawkins", ids=("knir.5",))])["k"]
        self.assertEqual(entry["r"], ["knir.5"])

    def test_a_refused_later_page_keeps_the_others(self):
        # Arrange
        every = [record("Babička", "Božena Němcová", ids=(f"mkp.{n}",)) for n in range(230)]

        def get(path, params):
            page = int(dict(params).get("page", 1))
            if page == 2:
                raise h.Refused("500")
            return json.dumps({"resultCount": 230, "records": every[100 * page - 100:100 * page], "status": "OK"})

        # Act
        entries, unfinished = h.look_up([book("Babička", "Božena Němcová")], CODES, get)

        # Assert
        self.assertEqual((len(entries["k"]["r"]), unfinished), (130, {"k"}))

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


def patched_records(get):
    """h.records with another way to ask; its default was bound when the module was read."""
    real = h.records
    return lambda path, params, _get=None: real(path, params, get)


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
        self.assertEqual(search_again, {"b": {"r": ["mkp.4"], "h": [one], "y": [None], "m": [[]]}})
        self.assertEqual(h.held_by(entries["a"], CODES), {"mkp", "knir"})
        self.assertEqual(entries["b"], before)
        self.assertEqual(entries["c"], {"r": ["mkp.4"], "h": [one], "y": [None], "m": [[]], "e": "palmknihy.5",
                                        "q": "12345678", "at": h.today()})

    def test_a_refresh_brings_the_years_and_the_home_records(self):
        # Arrange: the answer comes in another order than the entry has
        ids = [r["id"] for r in ODYSSEY]
        entries = {"k": {"r": ids, "h": ["", ""], "at": "2026-01-01"}}

        # Act
        search_again = h.refresh(entries, ["k"], CODES, answering(ODYSSEY[::-1]))

        # Assert
        self.assertEqual(search_again, {})
        by_id = dict(zip(entries["k"]["r"], zip(entries["k"]["y"], entries["k"]["m"], strict=True), strict=True))
        self.assertEqual(by_id, {
            "mkjihlava.490824": (2016, ["mkvalmez.38ea0f34-83d8-4d77-bf91-bdb0e3e994ed"]),
            "knir.e7e852e9-67c0-4103-9fee-f8394d0a08ac": (1959, ["knir.e7e852e9-67c0-4103-9fee-f8394d0a08ac"])})

    def test_a_refused_search_keeps_known_editions(self):
        # Arrange
        known = {"r": ["mkp.1"], "h": ["AQ=="], "y": [1999], "m": [["knir.2"]]}
        entries = {"known": known | {"at": "2026-01-01"}}
        miss = {"miss": "unsure", "at": h.today()}

        # Act
        h.take(entries, {"known": miss, "new": dict(miss)}, {"known", "new"})

        # Assert
        self.assertEqual(entries, {"known": known | {"at": h.today()}, "new": miss})

    def test_an_unfinished_lookup_that_finds_as_many_editions_keeps_the_known_one_it_missed(self):
        # Arrange: mkp.1 stood on the refused page
        bits = [h.bitset(set(CODES[:n]), CODES) for n in range(4)]
        entries = {"k": {"r": ["mkp.1", "mzk.3"], "h": [bits[2], bits[1]], "y": [1999, 2003], "m": [["knir.2"], []]}}
        found = {"r": ["mzk.3", "nkp.5"], "h": [bits[3], bits[1]], "y": [2003, 2020], "m": [[], []], "at": h.today()}

        # Act
        h.take(entries, {"k": found}, {"k"})

        # Assert: the libraries of mzk.3 as found now
        self.assertEqual(entries["k"], {"r": ["mzk.3", "mkp.1", "nkp.5"], "h": [bits[3], bits[2], bits[1]],
                                        "y": [2003, 1999, 2020], "m": [[], ["knir.2"], []], "at": h.today()})

    def test_an_unfinished_lookup_never_pairs_the_years_with_other_editions(self):
        # Arrange: two known editions, of which the refused search still finds the second
        old = {"r": ["mkp.1", "mzk.3"], "h": ["AQ==", "EA=="]}
        fewer = {"r": ["mzk.3"], "h": ["EA=="], "y": [2003], "m": [["knir.9"]]}
        complete = old | {"y": [1999, None], "m": [["knir.2"], []]}
        cases = [("known", complete, fewer, old | {"y": [1999, 2003], "m": [["knir.2"], ["knir.9"]]}),
                 ("known", complete, {"miss": "unsure"}, complete),
                 ("never known", old, fewer, old | {"y": [None, 2003], "m": [[], ["knir.9"]]}),
                 ("never known", old, {"miss": "unsure"}, old | {"y": [None, None], "m": [[], []]})]
        for name, known, found, expected in cases:
            with self.subTest(name, found=found):
                wanted = book("Trable", "Samantha Towle")
                same = {"q": h.asked_with(wanted), "at": h.today()}
                entries = {"k": known | same}

                # Act
                h.take(entries, {"k": found | same}, {"k"})

                # Assert: and the book is not due again without end
                self.assertEqual(entries["k"], expected | same)
                self.assertEqual(h.due(entries, {"k": wanted}, stale=25), ([], []))

    def test_an_unfinished_lookup_keeps_print_and_ebook_each_on_its_own(self):
        printed, ebook = {"r": ["mkp.1"], "h": ["AQ=="], "y": [1999], "m": [[]]}, {"e": "palmknihy.7"}
        more = {"r": ["mkp.1", "mzk.3"], "h": ["AQ==", "EA=="], "y": [1999, 2003], "m": [[], []]}
        unsure, only_ebook = {"miss": "unsure"}, {"r": [], "h": [], "y": [], "m": []} | ebook
        cases = [(printed, unsure | ebook, printed | ebook), (printed | ebook, more, more | ebook),
                 (printed | ebook, unsure, printed | ebook), (only_ebook, unsure, only_ebook),
                 (only_ebook, printed, printed | ebook), (unsure, printed, printed)]
        for known, found, expected in cases:
            with self.subTest(known=known, found=found):
                entries = {"k": known | {"q": "1", "at": "2026-01-01"}}
                h.take(entries, {"k": found | {"q": "1", "at": h.today()}}, {"k"})
                self.assertEqual(entries["k"], expected | {"q": "1", "at": h.today()})

    def test_a_refresh_with_a_record_gone_keeps_the_editions_that_still_answer(self):
        # Arrange: the search by title finds neither the first volume behind the name of its series nor the record that is gone
        wanted = book("Moc", "John Gwynne")
        behind_series = {"id": "mkp.1", "dedupIds": ["mkp.1", "knir.2"], "publicationDates": ["2023"]}
        found_again = record("Moc", "John Gwynne", ids=("mzk.8", "nkp.5")) | {"publicationDates": ["2025"]}
        entry = {"r": ["mkp.1", "vkol.9"], "h": [h.bitset({"mkp"}, CODES), h.bitset({"vkol"}, CODES)], "y": [2023, 2025],
                 "m": [[], []], "at": "2026-01-01", "q": h.asked_with(wanted)}
        for name, answers, editions in (("found again", [found_again], ["mkp.1", "mzk.8"]), ("not found", [], ["mkp.1"])):
            with self.subTest(name):
                entries, sent = {"k": dict(entry)}, []
                replies = answering([behind_series], answers, [])

                def get(path, params):
                    sent.append(path)
                    return replies(path, params)

                # Act
                with mock.patch.object(h, "shelf", return_value=[wanted]), mock.patch.object(h, "load", return_value=entries), \
                        mock.patch.object(h, "save") as save, mock.patch.object(h, "library_codes", return_value=CODES), \
                        mock.patch.object(h, "LOCK_PORT", free_port()), mock.patch.object(h, "records", patched_records(get)), \
                        contextlib.redirect_stdout(io.StringIO()):
                    h.run(1, None, 25)

                # Assert: with the libraries the record has now
                saved = save.call_args[0][0]["k"]
                self.assertEqual(saved["r"], editions)
                self.assertNotIn("miss", saved)
                self.assertEqual(saved["at"], h.today())
                self.assertLessEqual({"mkp", "knir"}, h.held_by(saved, CODES))
                self.assertNotIn("vkol", h.held_by(saved, CODES))

    def test_a_record_that_makes_the_portal_fail_stays_as_it_is_known_and_spares_the_others(self):
        # Arrange: mkp.2 is gone
        old = h.bitset({"nkp"}, CODES)
        entries = {"k": {"r": ["mkp.1", "mkp.2", "mzk.3", "nkp.5"], "h": [old] * 4, "at": "2026-01-01"}}

        def get(path, params):
            ids = [v for k, v in params if k == "id[]"]
            if "mzk.3" in ids:
                raise h.Refused("500")
            return json.dumps({"resultCount": len(ids), "records": [{"id": i, "dedupIds": [i]} for i in ids if i != "mkp.2"],
                               "status": "OK"})

        # Act
        still = h.editions(h.refresh(entries, ["k"], CODES, get)["k"])

        # Assert
        self.assertEqual(sorted(still), ["mkp.1", "mzk.3", "nkp.5"])
        self.assertEqual((still["mzk.3"]["h"], still["mkp.1"]["h"]), (old, h.bitset({"mkp"}, CODES)))

    def test_a_portal_that_refuses_every_record_takes_nothing_away(self):
        known = {"r": ["mkp.1", "vkol.9"], "h": [h.bitset({"mkp"}, CODES)] * 2, "y": [1, 2], "m": [[], []], "e": "palmknihy.1"}
        entries = {"k": known | {"at": "2026-01-01"}}
        self.assertEqual(h.refresh(entries, ["k"], CODES, mock.Mock(side_effect=h.Refused("500"))), {"k": known})

    def test_an_unfinished_search_keeps_the_gone_record_and_the_new_libraries_of_the_others(self):
        one, two = h.bitset({"mkp"}, CODES), h.bitset({"mkp", "knir"}, CODES)
        known = {"r": ["mkp.1", "vkol.9"], "h": [one, one], "y": [1, 2], "m": [[], []], "q": "1", "at": "2026-01-01"}
        entries = {"k": known}
        h.take(entries, {"k": {"miss": "unsure", "q": "1", "at": h.today()}}, {"k"},
               {"k": {"r": ["mkp.1"], "h": [two], "y": [1], "m": [[]]}})
        self.assertEqual(entries["k"], known | {"h": [two, one], "at": h.today()})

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


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class OneAtATime(unittest.TestCase):
    def setUp(self):
        # Not the real port, which a lookup going on on this computer holds.
        patch = mock.patch.object(h, "LOCK_PORT", free_port())
        patch.start()
        self.addCleanup(patch.stop)

    def other_lookup(self):
        code = (f"import sys; sys.path.insert(0, {str(h.TOOLS)!r}); import holdings as h; h.LOCK_PORT = {h.LOCK_PORT}\n"
                "with h.only_lookup():\n    print('running', flush=True)\n    sys.stdin.read()")
        other = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(other.communicate)
        self.addCleanup(other.kill)
        self.assertEqual(other.stdout.readline().strip(), "running")
        return other

    def test_a_second_lookup_is_refused_without_a_request_until_the_first_one_is_gone(self):
        # Arrange
        other = self.other_lookup()

        # Act, Assert
        with (mock.patch.object(h, "fetch", side_effect=AssertionError("asked")),
              mock.patch.object(sys, "argv", ["holdings.py", "run"]), mock.patch.object(sys, "stderr", io.TextIOWrapper(io.BytesIO())),
              mock.patch.object(sys, "stdout", io.TextIOWrapper(io.BytesIO()))):
            self.assertEqual(h.main(), 1)
            sys.stderr.seek(0)
            self.assertIn("another lookup is running", sys.stderr.read())
        other.kill()
        other.wait()
        with h.only_lookup():
            pass

    def test_the_lock_can_be_taken_again_after_a_failed_lookup(self):
        for _ in range(2):
            with self.assertRaises(h.LookupFailed), h.only_lookup():
                raise h.LookupFailed("503")


class Due(unittest.TestCase):
    def test_books_without_an_entry_then_old_misses_and_old_matches_oldest_first(self):
        # Arrange
        books = {k: book(k, "Jan Hora") for k in ("new", "missed", "newer", "older", "fresh", "ebook")}
        entries = {"missed": {"miss": "none", "at": "2026-01-01"}, "ebook": {"r": [], "h": [], "at": "2026-01-02"},
                   "newer": {"r": ["mkp.1"], "h": [""], "y": [None], "m": [[]], "at": "2026-02-01"},
                   "older": {"r": ["mkp.2"], "h": [""], "y": [None], "m": [[]], "at": "2026-01-01"},
                   "fresh": {"r": ["mkp.3"], "h": [""], "y": [None], "m": [[]], "at": h.today()}}
        for key, entry in entries.items():
            entry["q"] = h.asked_with(books[key])

        # Act
        ask, known = h.due(entries, books, stale=25)

        # Assert
        self.assertEqual((ask, known), (["new", "missed", "ebook"], ["older", "newer"]))

    def test_nothing_is_due_after_a_run_over_entries_of_the_older_format(self):
        # Arrange: without years, one record gone; only an e-book; not found in print
        books = [book("Dívka ve vlaku", "Paula Hawkinsová", key="girl"), book("Trable", "Samantha Towle", key="gone"),
                 book("Babička", "Božena Němcová", key="ebook"), book("Host", "Jan Hora", key="missed")]
        entries = {"girl": {"r": ["mkpv.61743"], "h": [""]}, "gone": {"r": ["mkp.404"], "h": [""]},
                   "ebook": {"r": [], "h": [], "e": "palmknihy.1"}, "missed": {"miss": "none"}}
        for one in books:
            entries[one["key"]] |= {"q": h.asked_with(one), "at": h.today()}
        girl = GIRL_ON_TRAIN[0] | {"publicationDates": ["2015"]}
        answer = answering([girl], [record("Trable", "Samantha Towle")])

        look_up, refresh = h.look_up, h.refresh

        def recorded_look_up(books, codes):
            return look_up(books, codes, answer)

        def recorded_refresh(entries, keys, codes):
            return refresh(entries, keys, codes, answer)

        self.assertEqual(h.due(entries, {b["key"]: b for b in books}, stale=25), ([], ["girl", "gone"]))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "book-holdings.json"
            h.save(entries, path)
            with (mock.patch.object(h, "HOLDINGS", path), mock.patch.object(h, "shelf", lambda: books),
                  mock.patch.object(h, "library_codes", lambda: CODES),
                  mock.patch.object(h, "LOCK_PORT", free_port()), mock.patch.object(h, "look_up", recorded_look_up),
                  mock.patch.object(h, "refresh", recorded_refresh), mock.patch.object(sys, "stdout", io.StringIO())):
                # Act
                h.run(minutes=1, limit=None, stale=25)
                entries = h.load()

        # Assert
        self.assertEqual(h.due(entries, {b["key"]: b for b in books}, stale=25), ([], []))
        self.assertEqual((entries["girl"]["y"], entries["gone"]["r"]), ([2015], ["mkp.1"]))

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

    def test_the_estimate_counts_the_books_and_the_time_of_both_kinds(self):
        # Arrange: 150 matched books take two requests, 13 without a match two groups of two and one each
        books = {str(n): book(f"Kniha {n}", "Jan Hora") for n in range(163)}
        entries = {k: ({"r": [f"mkp.{k}"], "h": [""], "y": [None], "m": [[]]} if int(k) < 150 else {"miss": "none"})
                   | {"at": "2026-01-01", "q": h.asked_with(b)} for k, b in books.items()}

        # Act, Assert
        with mock.patch.multiple(h, PACE=30, ANSWER=10, BATCH=12):
            self.assertEqual(h.estimate(entries, books, stale=7),
                             "150 books to refresh and 13 to search for, about 13 minutes")


class Merge(unittest.TestCase):
    def test_every_entry_stays_and_the_later_one_of_a_book_wins(self):
        ours = {"a": {"miss": "none", "at": "2026-12-02"}, "b": {"miss": "none", "at": "2026-12-02"},
                "ours": {"miss": "none", "at": "2026-12-01"}}
        others = {"a": {"r": ["mkp.1"], "at": "2026-12-03"}, "b": {"r": ["mkp.2"], "at": "2026-12-01"},
                  "theirs": {"r": ["mkp.3"], "at": "2026-12-01"}}

        self.assertEqual(h.merge(ours, others, {}),
                         {"a": others["a"], "b": ours["b"], "ours": ours["ours"], "theirs": others["theirs"]})

    def test_the_entry_for_the_present_title_wins_even_when_it_is_older(self):
        books = {"k": book("Dívka ve vlaku", "Paula Hawkinsová")}
        present = {"r": ["mkp.1"], "at": "2026-12-01", "q": h.asked_with(books["k"])}
        former = {"miss": "none", "at": "2026-12-02", "q": "0"}

        self.assertEqual(h.merge({"k": present}, {"k": former}, books), {"k": present})
        self.assertEqual(h.merge({"k": former}, {"k": present}, books), {"k": present})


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
                "nejista": {"miss": "unsure", "e": "palmknihy.6", "at": "2026-11-01"},
                "zadna": {"miss": "none", "at": "2026-11-01"}}, self.root / "book-holdings.json")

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
        self.assertEqual(self.read("libraries")["missed"], ["nejista", "zadna"])
        self.assertEqual([lib["code"] for lib in self.read("libraries")["libraries"]], CODES)

    def test_years_and_home_records_follow_their_edition_and_unknown_ones_are_left_out(self):
        # Arrange
        h.save({"kniha": {"r": ["nkp.1", "mkp.2"], "h": [h.bitset({"nkp"}, CODES), h.bitset({"mkp"}, CODES)],
                          "y": [None, 2016], "m": [["knir.3"], []], "at": "2026-12-02"}},
               self.root / "book-holdings.json")

        # Act
        part.build(self.root / "out", self.root)

        # Assert
        self.assertEqual(self.read("where/" + bs.chunk("kniha"))["kniha"],
                         [{"r": "nkp.1", "l": [3], "m": ["knir.3"]}, {"r": "mkp.2", "l": [0], "y": 2016}])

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
