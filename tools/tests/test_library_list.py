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
         edition="1. vyd."):
    return MARC.format(
        id="x" + doc, doc=doc, year=year, author=author, publisher=publisher, pages=pages, genre=genre, edition=edition,
        title="".join(f'<subfield code="{c}">{v}</subfield>' for c, v in title),
        orig="".join(f'<datafield tag="765" ind1="0" ind2=" "><subfield code="t">{o}</subfield></datafield>\n' for o in orig))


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


def nobody_known():
    books = ll.screen.Decided.__new__(ll.screen.Decided)
    books.keys, books.pairs, books.titles, books.authors, books.series = set(), set(), set(), set(), set()
    return books


def build(portal, records=(), shelf=(), wider=(), marked=None):
    known = nobody_known(), marked or {}, nobody_known()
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
                            ("ca 300 s.", 300), ("321 + [2] s. ; 21 cm", 323), ("356 [2] s.", 358), ("269 - [1] s ; 8°", 270), ("136 nečíslovaných stran", 136), ("1 CD (5 hod.)", None), ("3 svazky ; 21 cm", None)):
            self.assertEqual(ll.page_count(text), pages, text)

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
        self.assertIsNone(self.out(**old, marked={"mkp.1": "shelf"}))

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
        self.assertTrue(shelf.pairs and not shelf.authors)


if __name__ == "__main__":
    unittest.main()
