"""python -m unittest discover -s tools/tests"""
import contextlib
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import holdings  # noqa: E402

ll = importlib.import_module("library-list")

# Answers of /api/v1/search recorded on 2026-12-31, the lists of libraries shortened.
DYNASTY_20 = {
    "id": "mkclk.241722", "dedupIds": ["mkclk.241722", "mkjar.109384", "mkhnm.64013"], "publicationDates": ["2003"],
    "title": "Dynastie Morlandů. 20. díl", "shortTitle": "Dynastie Morlandů. 20. díl", "titleSection": "20. díl /",
    "authors": {"primary": {"Cynthia Harrod-Eagles, 1948-": []}, "secondary": {"Jana Pacnerová, 1955-": []}, "corporate": []},
    "physicalDescriptions": ["462 s. ; 21 cm"], "publishers": ["Knižní klub,"], "summary": ["V Londýně znovunalezená"],
    "subjects": [["rodinné ságy"], ["láska"], ["romány historické"]], "series": []}
DYNASTY_21 = {
    **DYNASTY_20, "id": "mkturnov.76296", "dedupIds": ["mkturnov.76296", "mkmil.19351"],
    "title": "Dynastie Morlandů : levoboček. 21.", "shortTitle": "Dynastie Morlandů : levoboček. 21.",
    "subTitle": "levoboček /", "titleSection": "21. /", "physicalDescriptions": ["495 s."]}

MARC = """<record><leader>     nam a22      a 4500</leader><controlfield tag="001">{id}</controlfield>
<controlfield tag="008">830406s{year}    xr     e      000 f cze</controlfield>
<datafield tag="015" ind1=" " ind2=" "><subfield code="a">cnb{doc}</subfield></datafield>
<datafield tag="100" ind1="1" ind2=" "><subfield code="a">{author},</subfield><subfield code="4">aut</subfield></datafield>
<datafield tag="245" ind1="1" ind2="0">{title}<subfield code="c">někdo</subfield></datafield>
<datafield tag="250" ind1=" " ind2=" "><subfield code="a">{edition}</subfield></datafield>
<datafield tag="260" ind1=" " ind2=" "><subfield code="b">{publisher},</subfield></datafield>
<datafield tag="300" ind1=" " ind2=" "><subfield code="a">{pages} s. ;</subfield></datafield>
<datafield tag="655" ind1=" " ind2="7"><subfield code="a">{genre}</subfield></datafield>
{orig}<datafield tag="998" ind1=" " ind2=" "><subfield code="a">http://aleph.nkp.cz/F/?doc_number={doc}&amp;x</subfield></datafield>
</record>"""


def marc(doc, title, *orig, author="West, Nathanael", year=2000, publisher="Odeon", pages=200, genre="americké romány",
         edition="1. vyd.", source=None):
    retold = (f'<datafield tag="700" ind1="1" ind2=" "><subfield code="a">{source},</subfield><subfield code="4">ant</subfield></datafield>\n'
              if source else "")
    return MARC.format(
        id="x" + doc, doc=doc, year=year, author=author, publisher=publisher, pages=pages, genre=genre, edition=edition,
        title="".join(f'<subfield code="{c}">{v}</subfield>' for c, v in title),
        orig=retold + "".join(f'<datafield tag="765" ind1="0" ind2=" "><subfield code="t">{o}</subfield></datafield>\n' for o in orig))


def bibliography(*texts, wanted=frozenset()):
    return list(ll.bibliography_records(io.BytesIO("".join(texts).encode("utf-8")), set(wanted)))


# The records of the National Library behind the pair a trial joined on 2026-12-30.
WEST = (marc("000004045", [("a", "Přítelkyně osamělých srdcí ;"), ("b", "Den kobylek /")], "Day of the Locust",
             "Miss Lonelyhearts", year=1982),
        marc("000093322", [("a", "Přítelkyně osamělých srdcí /")], "Miss Lonelyhearts", year=1995, pages=77),
        marc("000138790", [("a", "Den kobylek /")], "Day of the locust", year=1996, publisher="Aurora"),
        marc("000152620", [("a", "Požár Hollywoodu /")], "Miss Lonelyhearts", "Day of the locust", year=1968),
        marc("002660712", [("a", "Den kobylek /")], "Day of the locust", year=2014, publisher="Volvox Globator"))


def record(title, author="Jan Novák", ids=("mkp.1",), year="2010", pages="250 s.", genres=("české romány",), **more):
    return {"id": ids[0], "dedupIds": list(ids), "title": title, "publicationDates": [year] if year else [],
            "authors": {"primary": {author: []} if author else [], "secondary": [], "corporate": []},
            "physicalDescriptions": [pages] if pages else [], "publishers": ["Argo,"], "subjects": [[g] for g in genres], **more}


CODES = ["mkp", "mkclk", "mkjar", "mkhnm", "mkturnov", "mkmil", "nkp", "knir"]


def build(portal, records=(), shelf=(), wider=(), marked=None):
    known = ll.Known(), marked or {}, ll.Known()
    for books, titles in ((known[0], shelf), (known[2], wider)):
        for title, author in titles:
            books.note(title, author)
    return ll.build({r["id"]: r for r in portal}, list(records), CODES, known, lists={})


def by_title(portal, records=(), **kw):
    return {r["t"]: r for r in build(portal, records, **kw)[0]}


class Portal:
    """Answers like the search: `slices` holds the ids of each slice, by a word of its filter."""

    def __init__(self, slices, refused=()):
        self.slices, self.refused, self.asked = slices, set(refused), []

    def __call__(self, path, params):
        query = dict(p for p in params if not p[0].endswith("[]"))
        self.asked.append(params)
        if query.get("lookfor") == "Babička":
            return json.dumps({"status": "OK", "resultCount": 1, "records": [{"id": "x"}]})
        filters = " ".join(v for k, v in params if k == "filter[]")
        ids = next((v for k, v in self.slices.items() if k in filters), [])
        limit, page = int(query["limit"]), int(query["page"])
        got = ids[(page - 1) * limit:page * limit]
        if self.refused & set(got):
            raise holdings.Refused("500")
        return json.dumps({"status": "OK", "resultCount": len(ids), **({"records": [{"id": i} for i in got]} if got else {})})


class Asking(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.raw = Path(folder.name)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(ll, "slices", lambda: {"novel-2003": [("filter[]", 'year:"2003"')], "story-2002": [("filter[]", 'year:"2002"')]}).start()

    def ask(self, get, minutes=5):
        with contextlib.redirect_stdout(io.StringIO()):
            return ll.ask(self.raw, minutes, get)

    def test_reads_every_page_of_every_slice(self):
        get = Portal({"2003": [f"a.{n}" for n in range(250)], "2002": ["b.1"]})
        self.assertTrue(self.ask(get))
        self.assertEqual(len(ll.asked(self.raw)), 251)
        self.assertEqual(len(get.asked), 4)

    def test_goes_on_where_it_stopped(self):
        get = Portal({"2003": [f"a.{n}" for n in range(250)], "2002": ["b.1"]})
        ll.write(ll.page_file(self.raw, "novel-2003", 0, 1),
                 json.dumps({"resultCount": 250, "records": [{"id": f"a.{n}"} for n in range(100)]}))
        self.assertTrue(self.ask(get))
        self.assertEqual(len(get.asked), 3)
        self.assertEqual(len(ll.asked(self.raw)), 251)

    def test_stops_when_the_time_is_up(self):
        self.assertFalse(self.ask(Portal({"2003": ["a.1"]}), minutes=0))
        self.assertEqual(ll.asked(self.raw), {})

    def test_reads_a_slice_in_another_order_when_pages_repeated_records(self):
        ids = [f"a.{n}" for n in range(150)]

        def get(path, params):
            page = int(dict(params)["page"])
            repeats = ("sort", ll.ORDERS[0]) in params and 'year:"2003"' in str(params)
            got = ids[:100] if repeats and page == 2 else ids[(page - 1) * 100:page * 100]
            return json.dumps({"status": "OK", "resultCount": 150, "records": [{"id": i} for i in got]})

        self.assertTrue(self.ask(get))
        self.assertEqual(ll.progress(self.raw, "novel-2003"), {"count": 150, "read": 150, "refused": 0, "next": None})

    def test_a_record_that_makes_the_portal_fail_costs_only_itself(self):
        get = Portal({"2003": [f"a.{n}" for n in range(100)]}, refused=["a.57"])
        self.assertTrue(self.ask(get))
        self.assertEqual(len(ll.asked(self.raw)), 99)
        self.assertEqual(ll.progress(self.raw, "novel-2003")["refused"], 2)  # once in each order

    def test_a_page_refused_as_a_whole_does_not_end_its_slice(self):
        get = Portal({"2003": [f"a.{n}" for n in range(250)]}, refused=[f"a.{n}" for n in range(100, 200)])
        self.assertTrue(self.ask(get))
        self.assertEqual(len(ll.asked(self.raw)), 150)
        self.assertEqual(ll.progress(self.raw, "novel-2003"), {"count": 250, "read": 150, "refused": 200, "next": None})

    def test_a_portal_that_refuses_everything_stops_the_run(self):
        def get(path, params):
            raise holdings.Refused("403")

        with mock.patch.object(ll.time, "sleep") as sleep, self.assertRaises(holdings.LookupFailed):
            self.ask(get)
        self.assertEqual(sleep.call_count, ll.MAX_FAILURES - 1)
        self.assertEqual(ll.asked(self.raw), {})


class Records(unittest.TestCase):
    def test_pages(self):
        for text, pages in (("462 s. ; 21 cm", 462), ("63, 63, 63 s.", 189), ("285 ; 21 cm", 285), ("[8], 460 stran : il.", 468),
                            ("ca 300 s.", 300), ("321 + [2] s. ; 21 cm", 323), ("356 [2] s.", 358), ("269 - [1] s ; 8°", 270), ("136 nečíslovaných stran", 136),
                            ("699-1354 s.", 656), ("60–120 s.", 61), ("1 CD (5 hod.)", None), ("3 svazky ; 21 cm", None)):
            self.assertEqual(ll.page_count(text), pages, text)

    def test_names(self):
        for name, plain in (("Irving, John,", "John Irving"), ("John Irving, 1942-", "John Irving"), ("Owen, Steve.", "Steve Owen"),
                            ("Tolkien, J. R. R.", "J. R. R. Tolkien"), ("Lucinda, 1965-2021 Riley", "Lucinda Riley")):
            self.assertEqual(ll.natural(name), plain)
        self.assertEqual(ll.persons(["Jo Nesbø", "Jo Nesbo", "Jana Jašová"]), ["Jo Nesbø", "Jana Jašová"])

    def test_one_person_or_two(self):
        for a, b in (("J. R. R. Tolkien", "John Ronald Reuel Tolkien"), ("Arkadij Strugackij", "Arkady Strugatsky"), ("Liu Cixin", "Cixin Liu"),
                     ("Joanne K. Rowlingová", "J. K. Rowling"), ("Chris Carter", "Christopher Carter"), ("Lucinda", "Lucinda Riley"),
                     ("Anne Jacobs", "Anna Jacobsová"), ("Mike Byrne", "Michael Byrne"), ("Jevgenij Vodolazkin", "Evgenii Vodolazkin"),
                     ("Catherine Bybee", "Katherine Bybee"), ("Judith McNaught", "Judita McNaughtová"), ("Hannah Kentová", "Hana Kent")):
            self.assertTrue(ll.same_person(a, b), (a, b))
        for a, b in (("Jan Novák", "Petr Novák"), ("Jan Novák", "Jana Nováková"), ("Dulce Maria Cardoso", "Marie Nováková"),
                     ("Chris Ryan", "Anthony Ryan"), ("Brian Herbert", "Frank Herbert"), ("Pavel Novák", "Pavla Nováková")):
            self.assertFalse(ll.same_person(a, b), (a, b))

    def test_the_author_is_spelled_as_in_most_records(self):
        rows, _ = build([record("Vlci", "Jo Nesbo"), record("Vlci", "Jo Nesbø", ids=("mkp.2",)), record("Vlci", "Jo Nesbø", ids=("mkp.3",))])
        self.assertEqual([r["a"] for r in rows], ["Jo Nesbø"])

    def test_a_book_with_its_volumes_and_the_whole_has_no_number(self):
        nodes = [{"all": None, "head": "Tři mušketýři", "name": "", "number": n, "held": set(held), "years": []}
                 for n, held in ((1, "abc"), (2, "ab"), (None, "a"))]
        self.assertEqual(ll.title_of(nodes), "Tři mušketýři")
        self.assertEqual(ll.title_of(nodes[:1] + nodes[2:]), "Tři mušketýři 1")

    def test_a_number_zero_and_a_volume_named_as_the_series_are_dropped(self):
        self.assertIsNone(ll.split_title("Church", "", "0")["number"])
        self.assertIsNone(ll.split_title("Church 0", "", "")["number"])
        self.assertEqual(ll.split_title("Carmen", "", "Carmen")["name"], "")

    def test_only_fiction_and_the_wanted_numbers_are_taken_from_the_bibliography(self):
        cookbook = marc("000000009", [("a", "Polévky /")], genre="kuchařské recepty")
        self.assertEqual([r["head"] for r in bibliography(WEST[2], cookbook)], ["Den kobylek"])
        self.assertEqual(len(bibliography(WEST[2], cookbook, wanted={"000000009"})), 2)


class Merging(unittest.TestCase):
    def test_volumes_of_a_series_stay_books_of_their_own(self):
        rows = by_title([DYNASTY_20, DYNASTY_21])
        self.assertEqual(sorted(r["n"] for r in rows.values()), [2, 3])

    def test_a_library_is_counted_once_for_all_editions(self):
        rows, _ = build([record("Vlci", ids=("mkp.1", "mkjar.1", "caslin.9")), record("Vlci : román", ids=("mkp.2", "nkp.NKC01-7"), year="2015")])
        self.assertEqual([(r["n"], r["y"], len(r["r"])) for r in rows], [(3, [2010, 2015], 2)])

    def test_the_same_title_of_another_author_is_another_book(self):
        self.assertEqual(len(build([record("Vlci"), record("Vlci", "Petra Malá", ids=("mkp.2",))])[0]), 2)

    def test_a_namesake_is_another_author(self):
        self.assertEqual(len(build([record("Návrat"), record("Návrat", "Petr Novák", ids=("mkp.2",))])[0]), 2)

    def test_a_retelling_is_another_book_than_its_original(self):
        records = bibliography(marc("000000001", [("a", "Drákula /")], author="Owen, Steve", source="Stoker, Bram", pages=68),
                               marc("000000002", [("a", "Drákula /")], author="Stoker, Bram", pages=400))
        rows, _ = build([record("Drákula", "Steve Owen", ("nkp.NKC01-000000001",), pages="68 s."),
                         record("Drákula", "Bram Stoker, 1847-1912", ("nkp.NKC01-000000002",), pages="400 s.")],
                        records, shelf=[("Drákula", "Bram Stoker")])
        self.assertEqual({r["a"]: (r["p"], r.get("on")) for r in rows}, {"Steve Owen": (68, None), "Bram Stoker": (400, "shelf")})

    def test_a_record_with_both_writers_does_not_join_the_original_with_its_retelling(self):
        both = {"primary": {"Daniel Defoe": [], "Josef Věromír Pleva": []}, "secondary": [], "corporate": []}
        for year, pages, home in (("2001", "300 s.", "Josef Věromír Pleva"), ("2010", "400 s.", "Daniel Defoe")):
            rows, _ = build([record("Robinson Crusoe", ids=("mkp.1",), authors=both, year=year, pages=pages),
                             record("Robinson Crusoe", "Daniel Defoe", ("mkp.2", "mkjar.2"), year="2010", pages="400 s."),
                             record("Robinson Crusoe", "Josef Věromír Pleva", ("mkp.3", "mkjar.3"), year="1956", pages="258 s.")])
            self.assertEqual({r["a"]: len(r["r"]) for r in rows}, {"Daniel Defoe": 1, "Josef Věromír Pleva": 1, home: 2})

    def test_a_book_by_two_authors_is_one_book_when_some_records_name_only_one(self):
        both = {"primary": {"Thomas Scortia": [], "Frank Robinson": []}, "secondary": [], "corporate": []}
        rows, _ = build([record("Ponorka", ids=("mkp.1",), authors=both), record("Ponorka", "Thomas Scortia", ("mkjar.2",)),
                         record("Ponorka", "Frank Robinson", ("mkmil.3",))])
        self.assertEqual([(r["a"], r["n"]) for r in rows], [("Thomas Scortia, Frank Robinson", 3)])

    def test_an_author_is_not_given_the_writer_of_a_retelling(self):
        both = {"primary": {"Jules Verne": [], "Ondřej Neff": []}, "secondary": [], "corporate": []}
        rows, _ = build([record("Tajuplný ostrov", ids=("mkp.1",), authors=both, year="2009"),
                         record("Tajuplný ostrov", "Jules Verne", ("mkjar.2", "mkmil.2"), year="1970", pages="530 s.")])
        self.assertEqual(rows[0]["a"], "Jules Verne")

    def test_a_short_retelling_that_names_both_writers_is_left_out(self):
        both = {"primary": {"Mark Twain": [], "Jana Eislerová": []}, "secondary": [], "corporate": []}
        rows, _ = build([record("Tom Sawyer", "Mark Twain", ("mkp.1",), pages="300 s."), record("Tom Sawyer", "Jana Eislerová", ("mkjar.2",), pages="55 s."),
                         record("Tom Sawyer", ids=("mkmil.3",), authors=both, pages="55 s.")],
                        shelf=[("Tom Sawyer", "Mark Twain")], marked={"mkmil.3": ("shelf", "tom-sawyer", "Mark Twain")})
        self.assertEqual({r["p"]: (r.get("on"), r.get("out")) for r in rows}, {300: ("shelf", None), 55: (None, "under 100 pages")})

    def test_the_translator_is_no_author(self):
        text = marc("000000001", [("a", "Den kobylek /")], source="Novák, Jan").replace('<subfield code="4">ant', '<subfield code="4">aut</subfield><subfield code="4">trl')
        self.assertEqual(bibliography(text)[0]["author"], ["West, Nathanael"])

    def test_a_retelling_under_the_name_of_the_original_author_is_not_on_the_shelf(self):
        records = bibliography(marc("000000001", [("a", "Tři mušketýři /")], author="Vogel, Malvina G.", source="Dumas, Alexandre", pages=112))
        portal = [record("Tři mušketýři", "Alexandre Dumas, 1802-1870", ("nkp.NKC01-000000001",), pages="112 s.")]
        rows, _ = build(portal, records, shelf=[("Tři mušketýři", "Alexandre Dumas")])
        self.assertEqual([(r["a"], r.get("on")) for r in rows], [("Malvina G. Vogel", None)])

    def test_a_retelling_joins_when_only_one_record_is_linked_to_the_bibliography(self):
        retold = marc("000000001", [("a", "Tom Sawyer /")], author="Twain, Mark", pages=55).replace(">aut<", ">ant<")
        rows, _ = build([record("Tom Sawyer", "Jana Eislerová", ("nkp.NKC01-000000001",), pages="55 s."),
                         record("Tom Sawyer", "Jana Eislerová", ("mkp.2",), pages="55 s.")], bibliography(retold))
        self.assertEqual([(r["a"], r["n"]) for r in rows], [("Jana Eislerová", 2)])

    def test_two_records_without_an_author(self):
        helpers = [{"primary": [], "secondary": {name: []}, "corporate": []} for name in ("Petr Kotrle", "Eva Malá")]
        rows, _ = build([record("Bing", authors=helpers[0]), record("Bing", ids=("mkjar.2",), authors=helpers[0], year="1999")])
        self.assertEqual([r["n"] for r in rows], [2])
        rows, pairs = build([record("Bing", authors=helpers[0]), record("Bing", ids=("mkjar.2",), authors=helpers[1])])
        self.assertEqual((len(rows), [p["why"] for p in pairs]), (2, ["neither names an author"]))

    def test_a_record_that_names_only_the_translator_joins_the_printing_of_its_length(self):
        translator = {"primary": [], "secondary": {"Petr Kotrle": []}, "corporate": []}
        rows, _ = build([record("Kód horečky", "James Dashner"), record("Kód horečky", ids=("mkjar.2",), authors=translator)])
        self.assertEqual([(r["a"], r["n"]) for r in rows], [("James Dashner", 2)])
        rows, pairs = build([record("Kód horečky", "James Dashner"), record("Kód horečky", ids=("mkjar.2",), year="1999", authors=translator)])
        self.assertEqual((len(rows), [p["why"] for p in pairs]), (2, ["one names no author"]))

    def test_a_subtitle_equal_to_the_title_is_no_volume(self):
        rows = by_title([record("Carmen : Carmen"), record("Carmen : Karmen", ids=("mkp.2",), pages="90 s.", year="1999")])
        self.assertNotIn("Carmen: Carmen", rows)

    def test_another_translation_joins_by_the_original_title(self):
        records = bibliography(marc("000000001", [("a", "Žena cestovatele časem /")], "Time traveler's wife", year=2004),
                               marc("000000002", [("a", "Zakletý v čase /")], "Time traveler's wife", year=2015))
        portal = [record("Žena cestovatele časem", "Nathanael West", ("nkp.NKC01-000000001",)),
                  record("Zakletý v čase", "Nathanael West", ("nkp.NKC01-000000002", "mkp.8"))]
        rows, _ = build(portal, records)
        self.assertEqual([(r["n"], r["e"], r["o"]) for r in rows], [(2, 2, "Time traveler's wife")])

    def test_two_novels_of_one_volume_do_not_become_one(self):
        numbers = ("000004045", "000093322", "000138790", "000152620", "002660712")
        titles = ("Přítelkyně osamělých srdcí ; Den kobylek", "Přítelkyně osamělých srdcí", "Den kobylek", "Požár Hollywoodu", "Den kobylek")
        portal = [record(t, "Nathanael West, 1903-1940", (f"nkp.NKC01-{n}",)) for t, n in zip(titles, numbers)]
        rows, _ = build(portal, bibliography(*WEST))
        self.assertEqual(sorted((r["t"], len(r["r"])) for r in rows),
                         [("Den kobylek", 2), ("Požár Hollywoodu", 1), ("Přítelkyně osamělých srdcí", 1),
                          ("Přítelkyně osamělých srdcí ; Den kobylek", 1)])

    def test_a_wrong_original_title_is_only_noted_when_one_publisher_had_both(self):
        records = bibliography(marc("000000001", [("a", "Přítelkyně osamělých srdcí /")], "Miss Lonelyhearts", year=1995),
                               marc("000000002", [("a", "Den kobylek /")], "Miss Lonelyhearts", year=1996))
        portal = [record("Přítelkyně osamělých srdcí", "Nathanael West", ("nkp.NKC01-000000001",)),
                  record("Den kobylek", "Nathanael West", ("nkp.NKC01-000000002",))]
        rows, pairs = build(portal, records)
        self.assertEqual((len(rows), [p["why"] for p in pairs]), (2, ["one publisher had both titles at once"]))
        self.assertEqual({r["maybe"][0] for r in rows}, {r["r"][0] for r in rows})

    def test_one_printing_joins_when_the_series_and_the_volume_changed_places(self):
        rows, _ = build([record("Architekti světů. 2, Oči prázdnoty", titleSection="2, Oči prázdnoty"),
                         record("Oči prázdnoty. 2, Architekti světů", ids=("mkjar.2",), titleSection="2, Architekti světů")])
        self.assertEqual([r["n"] for r in rows], [2])

    def test_a_record_with_only_the_name_of_the_series_does_not_join_its_volumes(self):
        rows, pairs = build([record("Temné vody. Jed", titleSection="Jed", pages="357 s."),
                             record("Temné vody. Špaček", ids=("mkjar.2",), titleSection="Špaček", pages="254 s."),
                             record("Temné vody", ids=("mkmil.3",), pages="357 s."), record("Temné vody", ids=("mkmil.4",), pages="254 s.")])
        self.assertEqual(len({r["t"] for r in rows} & {"Temné vody: Jed", "Temné vody: Špaček"}), 2)
        self.assertTrue(pairs)

    def test_one_volume_of_a_trilogy_is_not_the_whole(self):
        rows, _ = build([record("This man trilogie. 3, Zpověď", titleSection="3, Zpověď"),
                         record("Husitská epopej. VI, 1461-1471", ids=("mkp.2",), titleSection="VI, 1461-1471"),
                         record("Labyrint. 1-3", ids=("mkp.3",), titleSection="1-3")])
        self.assertEqual({r["t"] for r in rows}, {"This man trilogie 3: Zpověď", "Husitská epopej 6", "Labyrint. 1-3"})
        self.assertIsNone(ll.split_title("Poldark", "", "Zatmění : z let 1794-1795")["number"])

    def test_a_series_named_after_the_volume_does_not_join_the_volumes(self):
        series = "Dobrodružství kapitána Báthoryho"
        rows, _ = build([record(f"Hradba západu. 5, {series}", titleSection=f"5, {series}", pages="502 s."),
                         record(f"Železný půlměsíc. 4, {series}", ids=("mkjar.2",), titleSection=f"4, {series}", pages="323 s."),
                         record(f"{series}. 4, Železný půlměsíc", ids=("mkmil.3",), titleSection="4, Železný půlměsíc", pages="330 s.")])
        self.assertEqual({r["t"]: r["n"] for r in rows}, {f"{series} 5: Hradba západu": 1, f"{series} 4: Železný půlměsíc": 2})

    def test_a_numbered_series_in_the_subtitle_does_not_join_the_volumes(self):
        rows, _ = build([record("Hrabě pro Elizu : elegantní příležitosti (2)", pages="300 s."),
                         record("Vévoda pro Dianu : elegantní příležitosti (1)", ids=("mkp.2",), pages="328 s."),
                         record("Elegantní příležitosti. 1, Vévoda pro Dianu", ids=("mkjar.3",), titleSection="1, Vévoda pro Dianu", pages="328 s.")])
        self.assertEqual(sorted(r["n"] for r in rows), [1, 2])

    def test_a_title_that_is_a_word_for_a_volume(self):
        self.assertEqual([r["n"] for r in build([record("Kniha"), record("Kniha", ids=("mkjar.2",))])[0]], [2])

    def test_the_original_title_of_a_series_does_not_join_its_volumes(self):
        records = bibliography(marc("000000001", [("a", "Lhář."), ("n", "Kniha třetí /")], "Kłamca", year=2013),
                               marc("000000002", [("a", "Lhář."), ("n", "Kniha čtvrtá /")], "Kłamca", year=2013),
                               marc("000000003", [("a", "Hunger games."), ("p", "Aréna smrti /")], "Hunger games", year=2010),
                               marc("000000004", [("a", "Hunger games."), ("p", "Síla vzdoru /")], "Hunger games", year=2022))
        portal = [record(t, "Jan Novák", (f"nkp.NKC01-00000000{n}",)) for n, t in enumerate(("Lhář", "Lhář", "Hunger games", "Hunger games"), 1)]
        self.assertEqual(len(build(portal, records)[0]), 4)

    def test_a_record_without_the_number_goes_to_the_volume_of_its_length(self):
        rows, _ = build([record("Lhář. 3", titleSection="3", pages="237 s."), record("Lhář", ids=("mkjar.2",), pages="237 s."),
                         record("Lhář. 4", ids=("mkmil.3",), titleSection="4", pages="330 s."), record("Lhář", ids=("mkhnm.4",), pages="330 s.")])
        self.assertEqual(sorted((r["t"], r["n"]) for r in rows), [("Lhář 3", 2), ("Lhář 4", 2)])

    def test_the_number_of_a_publishers_series_is_dropped(self):
        rows, _ = build([record("Vlci. 27", titleSection="27"), record("Vlci", ids=("mkjar.2",))])
        self.assertEqual([(r["t"], r["n"]) for r in rows], [("Vlci", 2)])

    def test_a_number_is_dropped_within_three_pages_only_when_there_is_no_other_volume(self):
        plain = record("Vlci", ids=("mkp.1", "mkclk.1", "mkhnm.1", "nkp.1"), pages="165 s.")
        second = record("Vlci. 2", ids=("mkjar.2",), titleSection="2", pages="163 s.")
        self.assertEqual([r["n"] for r in build([plain, second])[0]], [5])
        self.assertEqual(len(build([record("Vlci", pages="165 s."), second])[0]), 2)
        seventh = record("Vlci. 7", ids=("mkjar.2",), titleSection="7", pages="163 s.")
        self.assertEqual([r["n"] for r in build([record("Vlci", pages="165 s."), seventh])[0]], [2])
        fourth = record("Vlci. 4, Zahrada", ids=("mkmil.3",), titleSection="4, Zahrada", pages="101 s.")
        self.assertEqual({r["t"] for r in build([plain, second, fourth])[0]}, {"Vlci", "Vlci 2", "Vlci 4: Zahrada"})

    def test_years_in_the_title_do_not_hide_the_number(self):
        parts = "Druhý díl, léta 1921-1945", "Třetí díl, léta 1945-1961"
        self.assertEqual([ll.split_title("Šikmý kostel", "", p)["number"] for p in parts], [2, 3])

    def test_volumes_of_one_length_stay_apart(self):
        self.assertEqual(len(build([record("Vlci. 1", titleSection="1"), record("Vlci. 2", ids=("mkp.2",), titleSection="2")])[0]), 2)

    def test_only_the_national_catalogue_shares_its_numbers_with_the_bibliography(self):
        self.assertEqual(ll.national_numbers({"id": "x", "dedupIds": ["nkp.SLK01-000000001", "nkp.NKC01-000000002", "mkp.3"]}), {"000000002"})

    def test_editions_are_counted_without_reprints(self):
        title = [("a", "Den kobylek /")]
        records = bibliography(marc("000000001", title, year=1996), marc("000000002", title, year=1996),
                               marc("000000003", title, year=1998, edition="1. vyd., dotisk"),
                               marc("000000004", title, year=2014), marc("000000005", title, year=2014, publisher="Argo"))
        rows, _ = build([record("Den kobylek", "Nathanael West", year="1996")], records)
        self.assertEqual((rows[0]["e"], rows[0]["y"]), (3, [1996, 1998, 2014]))


class LeavingOut(unittest.TestCase):
    def out(self, **kw):
        known = {k: kw.pop(k) for k in ("shelf", "wider", "marked") if k in kw}
        return build([record("Vlci", **kw)], **known)[0][0].get("out")

    def test_each_filter(self):
        self.assertIsNone(self.out())
        self.assertEqual(self.out(year="1999"), "no edition since 2000")
        self.assertEqual(self.out(pages="99 s."), "under 100 pages")
        self.assertEqual(self.out(genres=("české romány", "komiksy")), "pictures")
        self.assertEqual(self.out(genres=("české romány", "audioknihy"), pages="1 CD (5 hod.)"), "no printed text")
        self.assertEqual(self.out(genres=("české příběhy",)), "no novel")
        self.assertEqual(self.out(genres=("české romány", "studie")), "no novel")
        self.assertEqual(self.out(series=[{"name": "Večery pod lampou"}]), "booklet")

    def test_the_question_tells_a_novel_when_the_shown_headings_do_not(self):
        self.assertIsNone(self.out(genres=("dark romance",), found="novel"))
        self.assertEqual(self.out(genres=("dark romance",), found="story"), "no novel")
        self.assertEqual(self.out(genres=("literatura faktu",), found="novel"), "no novel")

    def test_a_story_for_children_counts_when_it_is_long_enough(self):
        genres = ("české příběhy", "publikace pro děti")
        self.assertIsNone(self.out(genres=genres, pages="180 s."))
        self.assertEqual(self.out(genres=genres, pages="120 s."), "no novel")

    def test_the_headings_of_the_portal_count_when_the_bibliography_has_no_genre(self):
        records = bibliography(marc("000000001", [("a", "Vlci /")], author="Novák, Jan", genre="psi"), wanted={"000000001"})
        rows, _ = build([record("Vlci", ids=("nkp.NKC01-000000001",), pages="200 s.", genres=("české příběhy", "publikace pro děti"))], records)
        self.assertNotIn("out", rows[0])

    def test_a_graphic_novel_is_pictures(self):
        self.assertEqual(self.out(genres=("grafické romány",)), "pictures")
        self.assertIsNone(self.out(genres=("biografické romány",)))

    def test_a_missing_value_leaves_nothing_out(self):
        self.assertIsNone(self.out(year=None, pages=None))

    def test_ordinary_series_are_no_booklets(self):
        for name in ("2x detektivní román", "3x (Odeon)", "Veronika", "Veronika (Albatros)", "Desire"):
            self.assertIsNone(self.out(series=[{"name": name}]), name)
        for name in ("6x Western ;", "3x výběr Western Star", "Veronika (MOBA)"):
            self.assertEqual(self.out(series=[{"name": name}]), "booklet", name)

    def test_a_left_out_book_takes_a_short_line(self):
        row = {"k": "vlci~jan-novak", "t": "Vlci", "r": ["mkp.1", "mkp.2"], "n": 2, "g": ["české romány"]}
        self.assertEqual(ll.shortened(row), row)
        self.assertEqual(ll.shortened({**row, "out": "booklet"}), {"t": "Vlci", "r": ["mkp.1"], "n": 2, "out": "booklet"})

    def test_one_long_or_new_edition_is_enough(self):
        rows, _ = build([record("Vlci", year="1970", pages="90 s."), record("Vlci", ids=("mkp.2",), year="2001", pages="140 s.")])
        self.assertNotIn("out", rows[0])

    def test_no_filter_touches_the_shelf_or_the_candidates(self):
        old = {"year": "1960", "pages": "50 s."}
        self.assertIsNone(self.out(**old, shelf=[("Vlci", "Jan Novák")]))
        self.assertIsNone(self.out(**old, wider=[("Vlci", "Jan Novák")]))
        self.assertIsNone(self.out(**old, marked={"mkp.1": ("shelf", "vlci", "Jan Novák")}))

    def test_a_later_volume_is_not_on_the_shelf_with_the_first(self):
        first = record("Pán ledové zahrady", year="2007")
        second = record("Pán ledové zahrady. 2", ids=("mkp.2",), year="2008", pages="473 s.", titleSection="2")
        shelf = [("Pán ledové zahrady", "Jan Novák")]
        self.assertEqual({r["t"]: r.get("on") for r in build([first, second], shelf=shelf)[0]},
                         {"Pán ledové zahrady": "shelf", "Pán ledové zahrady 2": None})
        self.assertEqual([r.get("on") for r in build([second], shelf=shelf)[0]], ["shelf"])

    def test_a_comic_made_of_a_shelf_book_is_pictures(self):
        rows, _ = build([record("Duna"), record("Duna", ids=("mkp.2",), genres=("komiksy",))], shelf=[("Duna", "Jan Novák")])
        self.assertEqual({r["r"][0]: (r.get("on"), r.get("out")) for r in rows}, {"mkp.1": ("shelf", None), "mkp.2": (None, "pictures")})

    def test_a_record_id_marks_the_book_whose_author_fits_best(self):
        known = "shelf", "vyvrhel", "Anthony Ryan"
        rows, _ = build([record("Vyvrhel", "Anthony Ryan"), record("Vyvrhel", "Chris Ryan", ids=("mkp.2",))],
                        marked={"mkp.1": known, "mkp.2": known})
        self.assertEqual({r["a"]: r.get("on") for r in rows}, {"Anthony Ryan": "shelf", "Chris Ryan": None})
        rows, _ = build([record("Vlci", "Tilly Bagshawe")], marked={"mkp.1": ("shelf", "vlci", "Sidney Sheldon")})
        self.assertEqual(rows[0]["on"], "shelf")

    def test_a_book_no_known_library_holds_is_not_in_the_list(self):
        self.assertEqual(build([record("Vlci", ids=("caslin.1",))])[0], [])


class KnownBooks(unittest.TestCase):
    def test_a_rejected_author_stays_in(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(ROOT)
        with mock.patch.object(ll.screen, "candidates", return_value=[]):
            shelf, ids, wider = ll.known_books()
        rejected = [r for r in ll.screen.jsonl(ll.screen.REJECTS) if r.get("level") == "author"]
        self.assertIn("George R. R. Martin", {r["author"] for r in rejected})
        rows = ll.build({"mkp.1": record("Hrdinové z jiné knihy", "George R. R. Martin")}, [], CODES, (shelf, ids, wider), lists={})[0]
        self.assertEqual([(r.get("on"), r.get("out")) for r in rows], [(None, None)])
        self.assertTrue(shelf.writers)


# Answers of /api/v1/search recorded on 2026-12-31, the lists of libraries shortened.
def recorded(ids, title, section, author, year, pages, sub="", translator="Pavel Černovský"):
    return {"id": ids[0], "dedupIds": list(ids), "publicationDates": [year], "title": title, "shortTitle": title, "subTitle": sub,
            "titleSection": section, "authors": {"primary": {author: []}, "secondary": {translator: []}, "corporate": []},
            "formats": ["0/BOOKS/"], "physicalDescriptions": [pages], "publishers": ["Host,"], "subjects": [["fantasy"], ["anglické romány"]],
            "series": []}


MOC = [recorded(("mkostrov.864337", "mkp.719978"), "Věrní a padlí. Kniha první, Moc", "Kniha první, Moc /", "John Gwynne, 1968-", "2023",
                "661 stran ; 22 cm"),
       recorded(("mktri.1652315", "knir.533248"), "Moc : věrní a padlí. Kniha první", "Kniha první,", "John Gwynne, 1968-", "2023",
                "661 stran ; 22 cm", "věrní a padlí."),
       recorded(("mkkolin.457415", "mkjar.136920"), "Moc. Kniha první", "Kniha první /", "John Gwynne, 1968-", "2023", "661 stran ; 22 cm")]
ODVAHA = [recorded(("slavoj.67239", "mkmil.413225"), "Věrní a padlí. Kniha druhá, Odvaha", "Kniha druhá, Odvaha /", "John Gwynne, 1968-",
                   "2024", "685 stran ; 22 cm"),
          recorded(("mktri.1880881", "mkhnm.1097957"), "Odvaha : věrní a padlí. Kniha druhá", "Kniha druhá /", "John Gwynne, 1968-",
                   "2024", "685 stran ; 22 cm", "věrní a padlí.")]
CLONA = [recorded(("mkchot.214145", "mkp.62244"), "Clona", "", "Samuel Bjork, 1969-", "2019", "362 stran ; 21 cm",
                  translator="Daniela Mrázová, 1976-")]


class Completing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.raw = self.dir / "raw"
        (self.raw / "asked").mkdir(parents=True)

    def patch(self, owner, name, value):
        patcher = mock.patch.object(owner, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def complete(self, portal, shelf=(), wider=(), records=()):
        """shelf and wider: (key, title, author, entry), on the shelf also the series."""
        page = self.raw / "asked" / "novel-2023.0.0001.json"
        page.write_text(json.dumps({"resultCount": len(portal), "records": portal}), encoding="utf-8")
        day = 1798700000  # 2026-12-31
        os.utime(page, (day, day))
        ll.write(self.raw / "bibliography.jsonl", "".join(json.dumps(r) + "\n" for r in records))
        rows = [r | {"on": "wider"} for r in ll.build({r["id"]: r for r in portal}, list(records), CODES, (ll.Known(), {}, ll.Known()), {})[0]]
        ll.write(self.dir / "list.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        (self.dir / "cache.json").write_text(json.dumps({"books": [{"key": k, "title": t, "author": a, "series": "".join(s)}
                                                               for k, t, a, _, *s in shelf]}), encoding="utf-8")
        self.patch(ll, "LIST", self.dir / "list.jsonl")
        self.patch(holdings, "HOLDINGS", self.dir / "holdings.json")
        self.patch(holdings, "CACHE", self.dir / "cache.json")
        self.patch(holdings, "library_codes", lambda: CODES)
        self.patch(holdings, "only_lookup", contextlib.nullcontext)
        self.patch(ll.screen, "POPULARITY", str(self.dir / "popularity.jsonl"))
        self.patch(ll.screen.ai_rank, "load_works", lambda: {k: {"t": t, "a": a} for k, t, a, _ in wider})
        holdings.save({k: e for k, _, _, e, *_ in shelf})
        ll.screen.save_popularity({k: {"k": k, **e} for k, _, _, e in wider})
        return self.again()

    def again(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ll.complete(self.raw)
        return holdings.load(), {r["k"]: r for r in ll.screen.jsonl(ll.screen.POPULARITY)}, out.getvalue()

    def held(self, entry):
        return holdings.held_by(entry, CODES) if "h" in entry else set()

    def test_a_title_behind_the_name_of_its_series_gets_its_editions_and_no_other_volume(self):
        # Arrange: the lookup found the one record that has the title alone
        entry = holdings.matched(MOC[2:], CODES) | {"at": "2026-12-29", "q": "1", "e": "palmknihy.1"}

        # Act
        shelf, _, _ = self.complete(MOC + ODVAHA, shelf=[("moc", "Moc", "John Gwynne", entry)])

        # Assert
        self.assertEqual(sorted(shelf["moc"]["r"]), sorted(r["id"] for r in MOC))
        self.assertEqual(self.held(shelf["moc"]), {"mkjar", "mkp", "knir"})
        self.assertEqual({k: shelf["moc"][k] for k in ("at", "q", "e")}, {"at": "2026-12-29", "q": "1", "e": "palmknihy.1"})
        self.assertEqual(shelf["moc"]["m"][shelf["moc"]["r"].index("mktri.1652315")], ["knir.533248"])

    def test_a_miss_that_gets_an_edition_has_the_day_of_the_answers(self):
        miss = {"miss": "unsure", "at": "2026-12-30", "q": "1", "tries": 2}
        _, wider, _ = self.complete(CLONA, wider=[("clona~samuel-bj-rk", "Clona", "Samuel Bjørk", miss)])
        self.assertEqual(wider["clona~samuel-bj-rk"], {
            "k": "clona~samuel-bj-rk", "n": 1, "r": ["mkchot.214145"], "h": [holdings.bitset({"mkp"}, CODES)], "y": [2019], "m": [[]],
            "at": "2026-12-31", "q": "1", "tries": 2})

    def test_a_book_in_both_files_gets_its_editions_in_both_and_a_second_run_changes_nothing(self):
        miss = {"miss": "none", "at": "2026-12-30", "q": "1"}
        shelf, wider, _ = self.complete(CLONA, shelf=[("clona", "Clona", "Samuel Bjørk", miss)],
                                        wider=[("clona~samuel-bj-rk", "Clona", "Samuel Bjørk", miss)])
        self.assertEqual((shelf["clona"]["r"], wider["clona~samuel-bj-rk"]["r"]), (["mkchot.214145"],) * 2)
        files = [Path(f).read_bytes() for f in (holdings.HOLDINGS, ll.screen.POPULARITY)]
        self.again()
        self.assertEqual([Path(f).read_bytes() for f in (holdings.HOLDINGS, ll.screen.POPULARITY)], files)

    def test_two_books_that_fit_are_left_and_listed(self):
        miss = {"miss": "none", "at": "2026-12-30", "q": "1"}
        shelf, _, out = self.complete(CLONA, shelf=[(k, "Clona", "Samuel Bjørk", miss) for k in ("clona", "clona-bjork")])
        self.assertEqual(shelf, {"clona": miss, "clona-bjork": miss})
        self.assertIn("fits clona, clona-bjork", out)

    def test_of_two_books_that_fit_the_one_with_a_record_of_the_row_is_it(self):
        miss = {"miss": "none", "at": "2026-12-30", "q": "1"}
        known = holdings.matched(MOC[2:], CODES)
        shelf, _, _ = self.complete(MOC, shelf=[("moc", "Moc", "John Gwynne", known), ("moc-gwynne", "Moc", "John Gwynne", miss)])
        self.assertEqual((len(shelf["moc"]["r"]), shelf["moc-gwynne"]), (3, miss))

    def test_what_is_doubtful_is_left_and_listed(self):
        miss = {"miss": "none", "at": "2026-12-30", "q": "1"}
        nobody = {**CLONA[0], "authors": {"primary": [], "secondary": {"Daniela Mrázová, 1976-": []}, "corporate": []}}
        comic = {**CLONA[0], "subjects": [["komiksy"]]}
        omnibus = {**CLONA[0], "title": "Clona ; Sova", "shortTitle": "Clona ; Sova"}
        cases = {"an unknown author": ([nobody], "Clona", "Samuel Bjørk"), "another author": (CLONA, "Clona", "Petr Novák"),
                 "no author on the shelf": (CLONA, "Clona", ""), "a comic": ([comic], "Clona", "Samuel Bjørk"),
                 "an omnibus": ([omnibus], "Clona", "Samuel Bjørk"), "another volume": (ODVAHA, "Moc", "John Gwynne"),
                 "a book named as the series": (MOC + ODVAHA, "Věrní a padlí", "John Gwynne")}
        for name, (portal, title, author) in cases.items():
            with self.subTest(name):
                shelf, _, out = self.complete(portal, shelf=[("k", title, author, miss)])
                self.assertEqual(shelf, {"k": miss})
                self.assertIn("undecided: ", out)

    def test_a_book_named_as_a_series_gets_no_volume_also_when_a_word_of_the_name_looks_like_a_numeral(self):
        miss = {"miss": "none", "at": "2026-12-30", "q": "1"}
        volumes = [record("Láska v Galway. 1, Moc", "John Gwynne", ids=("mkp.1",), titleSection="1, Moc"),
                   record("Odvaha. 2. díl, Láska v Galway", "John Gwynne", ids=("mkp.2",), titleSection="2. díl, Láska v Galway")]
        shelf, _, _ = self.complete(volumes, shelf=[("k", "Láska v Galway", "John Gwynne", miss)])
        self.assertEqual(shelf, {"k": miss})

    def test_a_number_the_shelf_gives_the_book_in_its_series_does_not_make_a_part(self):
        miss = {"miss": "none", "at": "2026-12-30", "q": "1"}
        portal = [record("Prevítovy první krůčky : prevítem snadno a rychle. Kniha druhá", "Simon Brett", ids=("mkp.1",),
                         subTitle="prevítem snadno a rychle.", titleSection="Kniha druhá")]
        for series, editions in (("Prevít #2", ["mkp.1"]), ("Prevít #3", None), ("Prevít", None)):
            with self.subTest(series):
                shelf, _, _ = self.complete(portal, shelf=[("k", "Prevítovy první krůčky: prevítem snadno a rychle", "Simon Brett", miss, series)])
                self.assertEqual(shelf["k"].get("r"), editions)

    def test_an_edition_known_under_another_id_is_not_added_again(self):
        known = holdings.matched([{**CLONA[0], "id": "mkp.62244"}], CODES)
        shelf, _, _ = self.complete(CLONA, shelf=[("clona", "Clona", "Samuel Bjørk", known)])
        self.assertEqual(shelf["clona"], known)


class RecordsOfABook(unittest.TestCase):
    """The list can have another book among the records of a row."""

    def taken(self, titles, *nodes):
        """nodes: (title, original titles, the section of the title)."""
        group = [{**ll.portal_node(record(t, ids=(t,), titleSection="".join(section))), "orig": orig} for t, orig, *section in nodes]
        return ll.records_of(titles, group)[0]

    def test_another_translation_counts_by_the_original_title(self):
        nodes = ("Vdovou proti své vůli", ["Reluctant widow"]), ("Elinor", ["The reluctant widow"])
        self.assertEqual(self.taken(["Vdovou proti své vůli"], *nodes), ["Vdovou proti své vůli", "Elinor"])
        self.assertEqual(self.taken(["Reviver"], ("Oživovatel", ["Reviver"])), ["Oživovatel"])

    def test_a_collection_with_the_original_title_of_all_collections_does_not(self):
        self.assertEqual(self.taken(["Ortel"], ("Ortel", ["Erzählungen"]), ("Proměna a jiné povídky", ["Erzählungen"])), ["Ortel"])

    def test_another_book_or_volume_does_not(self):
        self.assertEqual(self.taken(["Lásky černého barona"], ("Lásky černého barona", []), ("Černí baroni", [])), ["Lásky černého barona"])
        self.assertEqual(self.taken(["Historky z Tinderu, aneb, Láska"], ("Historky z Tinderu 2 aneb Láska", [])), [])

    def test_a_later_part_alone_does_not_unless_the_book_is_that_part(self):
        whole = "Hrabě Monte Christo", ["Le comte"]
        for section in ("Díl druhý", "2. díl"):
            with self.subTest(section):
                part = f"Hrabě Monte Christo. {section}", ["Le comte"], section
                self.assertEqual(self.taken(["Hrabě Monte Christo"], whole, part), ["Hrabě Monte Christo"])
                for ours in ("Hrabě Monte Christo 2", part[0]):
                    self.assertEqual(self.taken([ours], part), [part[0]])

    def test_a_number_in_a_series_or_in_the_title_does_not_make_a_part(self):
        volume = "Věrní a padlí. Kniha druhá, Odvaha", [], "Kniha druhá, Odvaha"
        numbered = "Odvaha. Kniha druhá", [], "Kniha druhá"
        self.assertEqual(self.taken(["Odvaha"], volume, numbered), [volume[0], numbered[0]])
        self.assertEqual(self.taken(["Odvaha"], numbered), [])
        self.assertEqual(self.taken(["Bylo nás pět"], ("Bylo nás pět", ["Five"]), ("Bylo nás 5", ["Five"])), ["Bylo nás pět", "Bylo nás 5"])

    def test_a_part_whose_volumes_stand_in_the_place_of_a_series_is_a_part(self):
        part = {**ll.portal_node(record("Tři mušketýři. Díl II", titleSection="Díl II")), "orig": []}
        volumes = {**part, "ids": ["mkp.2"], "head": "+II", "name": "Tři mušketýři", "title": "Tři mušketýři. Díl II., svazek I.+II."}
        self.assertEqual(ll.records_of(["Tři mušketýři"], [part, volumes])[0], [])

    def test_a_title_spelled_or_shortened_another_way_does(self):
        for ours, theirs in (("Dolores Claiborneová", "Dolores Claibornová"), ("Jatka č. 5, aneb, Křížová výprava dětí", "Jatka č. 5"),
                             ("Star Wars: Dědic impéria", "Dědic impéria")):
            with self.subTest(theirs):
                self.assertEqual(self.taken([ours], (theirs, [])), [theirs])


if __name__ == "__main__":
    unittest.main()
