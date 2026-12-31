"""python -m unittest discover -s tools/tests"""
import contextlib
import copy
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import series as se  # noqa: E402

BOOKS = [{"key": "krev-elfu", "title": "Krew elfów", "czTitle": "Krev elfů", "author": "Andrzej Sapkowski"},
         {"key": "cas-opovrzeni", "title": "Czas pogardy", "czTitle": "Čas opovržení", "author": "Sapkowski, Andrzej"},
         {"key": "samotar", "title": "Samotář", "author": "Jan Novák"}]
READS = {"r:posledni-prani-andrzej-sapkowski": {"title": "Poslední přání", "author": "Andrzej Sapkowski", "score": "endorse"},
         "r:witcher-6-7": {"title": "Witcher #6-7", "author": "Andrzej Sapkowski", "score": "endorse"}}
WITCHER = {"name": "Zaklínač", "nameEn": "The Witcher", "kind": "series",
           "members": [{"key": "krev-elfu", "n": 3}], "read": ["Poslední přání", "Witcher #6-7"], "rejected": ["Paní jezera"],
           "volumes": 7, "note": "numbered by story", "readWhole": True}
WORLD = {"name": "Svět", "nameEn": "World", "kind": "universe", "members": [], "read": [], "rejected": [], "volumes": None, "note": ""}
CNB = [{"id": "nkc1", "author": ["Sapkowski, Andrzej"], "title": "Zaklínač.", "part": "II. Meč osudu : povídky", "orig": ["Miecz przeznaczenia"],
        "from": ["pol"], "year": 2000},
       {"id": "nkc2", "author": ["Sapkowski, Andrzej"], "title": "Husitská trilogie", "part": "1 Narrenturm", "orig": ["Narrenturm"], "from": ["pol"],
        "cycle": [["Husitská trilogie", "1"]], "year": 2003},
       {"id": "nkc3", "author": ["Sapkowski, Adam"], "title": "Zahrada", "year": 2003}]


def volume(n, orig, **more):
    return {"n": n, "orig": orig, "author": "Andrzej Sapkowski", "year": 1990 + n, "source": "https://example.org/witcher", **more}


ANSWER = {"id": "witcher", "volumes": 7, "sources": ["https://example.org/witcher"], "list": [
    volume(1, "Ostatnie życzenie", title="Poslední přání", read="Poslední přání"), volume(2, "Miecz przeznaczenia"),
    {"key": "krev-elfu", "n": 3}, volume(4, "Czas pogardy", title="Čas opovržení"), volume(5, "Chrzest ognia"),
    volume(6, "Wieża Jaskółki", **{"in": "Witcher #6-7"}), volume(7, "Pani Jeziora", **{"in": "Witcher #6-7"})]}


class InAFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.put("book-cache.json", {"books": BOOKS})
        self.put("book-reviews.json", {"reviews": READS})
        self.put("book-series.json", {"series": {"witcher": WITCHER, "world": WORLD}})
        Path("cnb.jsonl").write_text("".join(json.dumps(r) + "\n" for r in CNB), encoding="utf-8")

    def put(self, name, doc):
        Path(name).write_text(json.dumps(doc), encoding="utf-8")

    def series(self):
        return json.loads(Path("book-series.json").read_text(encoding="utf-8"))["series"]

    def run_tool(self, command, *answers, wikidata=None):
        """(exit code, what it printed)"""
        Path("answers.jsonl").write_text("".join(json.dumps(x) + "\n" for x in answers), encoding="utf-8")
        out, code = io.StringIO(), 0
        with contextlib.redirect_stdout(out):
            try:
                command(SimpleNamespace(files=["answers.jsonl"], cnb="cnb.jsonl", wikidata=wikidata))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def change(self, sid, do):
        doc = {"series": self.series()}
        do(doc["series"][sid])
        self.put("book-series.json", doc)


class Ids(unittest.TestCase):
    def test_the_same_as_the_page_gives(self):
        cases = [("Čas opovržení", "Andrzej Sapkowski"), ("  1984: Román!", "George Orwell"), ("Ёлка — ½ “x”", "Łukasz Ω"), ("a" * 200, "b"), ("a" * 149 + " b", "c"),
                 ("Straße", "J. R. R. Tolkien")]
        source = {f: (ROOT / f).read_text(encoding="utf-8") for f in ("labels.js", "review.js")}
        code = "\n".join([re.search(r"^const plain = .*$", source["labels.js"], re.M)[0], re.search(r"^const RV_ID_MAX = .*$", source["review.js"], re.M)[0],
                          re.search(r"^function rvNewId.*?^}", source["review.js"], re.M | re.S)[0],
                          f"process.stdout.write(JSON.stringify({json.dumps(cases)}.map(([t, a]) => rvNewId(t, a))))"])
        page = json.loads(subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8", check=True).stdout)
        self.assertEqual(page, ["r:" + se.new_id(*c) for c in cases])


class Bibliography(unittest.TestCase):
    MARC = ('<record><leader>     nam a22        4500</leader><controlfield tag="001">nkc1</controlfield>'
            '<controlfield tag="008">040101s2003    xr            000 1 cze d</controlfield>'
            '<datafield tag="100" ind1="1" ind2=" "><subfield code="a">Sapkowski, Andrzej,</subfield><subfield code="4">aut</subfield></datafield>'
            '<datafield tag="245" ind1="1" ind2="0"><subfield code="a">Zaklínač.</subfield><subfield code="n">II.,</subfield>'
            '<subfield code="p">Meč osudu /</subfield></datafield>'
            '<datafield tag="700" ind1="1" ind2=" "><subfield code="a">Komárek, Stanislav</subfield><subfield code="4">trl</subfield></datafield>'
            '<datafield tag="765" ind1=" " ind2=" "><subfield code="t">Miecz przeznaczenia</subfield></datafield>'
            '<datafield tag="787" ind1=" " ind2=" "><subfield code="i">Z cyklu:</subfield><subfield code="t">Zaklínač</subfield>'
            '<subfield code="g">2</subfield></datafield>')

    def test_a_record(self):
        self.assertEqual(se.cnb_record(self.MARC), {"id": "nkc1", "author": ["Sapkowski, Andrzej"], "title": "Zaklínač.", "part": "II. Meč osudu",
                                                    "orig": ["Miecz przeznaczenia"], "cycle": [["Zaklínač", "2"]], "year": 2003})

    def test_only_printed_czech_books(self):
        self.assertIsNone(se.cnb_record(self.MARC.replace("cze d", "slo d")))
        self.assertIsNone(se.cnb_record(self.MARC.replace("nam a22", "nim a22")))

    def test_the_volume_s_own_title(self):
        for part, title in (("II. Meč osudu : povídky", "Meč osudu"), ("2 Spáleniště: zkouška", "Spáleniště: zkouška"),
                            ("Kniha první Příslib krve", "Příslib krve"), ("1984", "Dílo 1984"), ("Vražedná léčba", "Vražedná léčba"),
                            ("První díl románového cyklu Milenec z temnot", "Milenec z temnot"), ("Dvacátý první díl románového cyklu Lassiter", "Lassiter"),
                            ("(3) Zimní naděje", "Zimní naděje"), ("[Morgawr]", "Morgawr"), ("1. Část", "Dílo 1"), ("Kniha druhá", "Dílo"),
                            ("V Kůň a jeho chlapec", "Kůň a jeho chlapec"), ("V zajetí draka", "V zajetí draka"), ("7 dní", "7 dní"),
                            ("Kniha posledního soudu", "Kniha posledního soudu"), ("1. díl, 2. část Průmysl", "Průmysl"), ("hodina draka", "Hodina draka"),
                            ("2. hodina draka", "Hodina draka"), ("Díl 1. a 2.", "Dílo 1"), ("Šestnáctý díl", "Dílo")):
            self.assertEqual(se.czech_title({"title": "Dílo.", "part": part}), title)

    def test_not_in_czech_is_never_a_guess(self):
        known = {"title": "Jiná", "orig": ["Other"], "from": ["eng"], "year": 2010}
        self.assertIs(se.in_czech([known], ["Missing"], 2000)[0], False)
        self.assertIs(se.in_czech([known], ["Others"], 2000)[0], None)
        self.assertIs(se.in_czech([known], ["Other"], 2000)[0], True)
        self.assertIsNone(se.in_czech([], ["Missing"], 2000)[0])
        nameless = {"title": "Cizí", "from": ["eng"], "year": 2010}
        self.assertIsNone(se.in_czech([known, nameless], ["Missing"], 2000)[0])
        self.assertIs(se.in_czech([known, nameless], ["Missing"], 2015)[0], False)

    def test_a_czech_writer_s_volume_is_never_out_of_czech(self):
        own = {"title": "Vlastní", "year": 2010}
        self.assertIsNone(se.in_czech([own], ["Hořící andělé"], 2006)[0])

    def test_the_number_of_a_part(self):
        for part, n in (("Díl druhý", 2), ("XIV. Noc", 14), ("Svazek 9", 9), ("Šestnáctý díl", None), ("Noc", None)):
            self.assertEqual(se.part_number({"part": part}), n)

    def test_a_title_common_to_several_volumes_needs_the_number(self):
        parts = [{"title": "Příběh kovu", "part": p, "year": 2018 + n} for n, p in ((1, "1"), (2, "Díl druhý"))]
        cycle = [{"title": "Příběh kovu", "cycle": [["Kov", str(n)]], "year": 2018 + n} for n in (1, 2)]
        for records in (parts, cycle):
            for n in (1, 2):
                self.assertEqual(se.in_czech(records, ["Příběh kovu"], 2018, n), (True, records[n - 1]))
            self.assertEqual(se.in_czech(records, ["Příběh kovu"], 2018, 3), (None, None))
        named = {"title": "Zaklínač", "part": "2", "orig": ["Miecz przeznaczenia"], "from": ["pol"]}
        self.assertIs(se.in_czech([named], ["Miecz przeznaczenia"], 1992, 1)[0], True)

    def test_a_long_list_says_how_much_it_lacks(self):
        records = [{"id": str(n), "title": f"Kniha {n}"} for n in range(se.CZECH_MAX + 5)]
        rows, more = se.czech_lines(records, [])
        self.assertEqual((len(rows), more), (se.CZECH_MAX, 5))

    def test_one_name_in_two_spellings(self):
        for a, b in (("Otfried Preussler", "Otfried Preußler"), ("Henri Loevenbruck", "Henri Lœvenbruck"), ("Stanislaw Lem", "Lem, Stanisław")):
            self.assertFalse(se.namesake([a], [b]))
            self.assertTrue(se.share_author(se.people_of([a]), se.people_of([b])))
        self.assertEqual(se.natural("Jenny Colganová, z anglického originálu The kitchen přeložila Dana Vlčková"), ["Jenny Colganová"])

    def test_a_namesake_is_another_author(self):
        self.assertTrue(se.namesake(["Blake Charlton"], ["Charlton, Bobby"]))
        for name in ("Charlton, B.", "Charlton, Blake", "Blake Charltonová"):
            self.assertFalse(se.namesake(["Blake Charlton"], [name]))


class Filling(InAFolder):
    def test_adds_the_volumes_and_loses_nothing(self):
        code, out = self.run_tool(se.fill, ANSWER)
        self.assertEqual(code, 0, out)
        s = self.series()
        self.assertEqual({k: v for k, v in s["witcher"].items() if k not in ("others", "from")}, WITCHER)
        self.assertEqual(s["world"], WORLD)
        self.assertEqual(s["witcher"]["from"], ["https://example.org/witcher"])
        by = {e["n"]: e for e in s["witcher"]["others"]}
        self.assertEqual(sorted(by), [1, 2, 4, 5, 6, 7])
        self.assertEqual(by[1]["id"], "posledni-prani-andrzej-sapkowski")
        self.assertEqual(by[2], {"id": "mec-osudu-andrzej-sapkowski", "n": 2, "title": "Meč osudu", "orig": "Miecz przeznaczenia",
                                 "author": "Andrzej Sapkowski", "year": 1992, "cs": True})
        self.assertIs(by[5]["cs"], False)
        self.assertEqual(by[6]["in"], "witcher-6-7")

    def test_a_second_time_changes_nothing(self):
        self.run_tool(se.fill, ANSWER)
        once = self.series()
        self.assertEqual(self.run_tool(se.fill, ANSWER)[0], 0)
        self.assertEqual(self.series(), once)

    def test_a_shelf_book_listed_without_its_key_is_not_added(self):
        answer = {**ANSWER, "list": [v for v in ANSWER["list"] if v.get("key") != "krev-elfu"]
                  + [{"n": 3, "orig": "Krew elfów", "author": "Andrzej Sapkowski", "year": 1994, "source": "https://a"}]}
        self.run_tool(se.fill, answer)
        self.assertNotIn(3, [e["n"] for e in self.series()["witcher"]["others"]])

    def test_volumes_that_differ_only_in_the_subtitle_are_all_kept(self):
        records = [{"id": f"nkc1{n}", "author": ["Sapkowski, Andrzej"], "title": f"Škola : {t}", "year": 2010 + n} for n, t in ((1, "začátek"), (2, "druhý rok"))]
        Path("cnb.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        answer = {"id": "skola", "name": "Škola", "volumes": 3, "sources": ["https://a"], "list": [
            volume(1, "Škola: Začátek"), volume(2, "Škola: Druhý rok"), {"key": "krev-elfu", "n": 3}]}
        self.change("witcher", lambda s: s.update(members=[]))
        for _ in range(2):
            code, out = self.run_tool(se.fill, answer)
            self.assertEqual(code, 0, out)
            self.assertEqual([(e["n"], e["title"]) for e in self.series()["skola"]["others"]], [(1, "Škola"), (2, "Škola: Druhý rok")])
        answer["list"].append(volume(4, "Škola: Druhý rok"))
        self.assertIn("listed twice", self.run_tool(se.fill, answer)[1])

    def test_a_list_with_a_gap_is_open(self):
        self.run_tool(se.fill, {**ANSWER, "list": ANSWER["list"][:5]})
        self.assertIs(self.series()["witcher"]["open"], True)
        self.run_tool(se.fill, ANSWER)
        self.assertNotIn("open", self.series()["witcher"])

    def test_names_a_changed_total(self):
        _, out = self.run_tool(se.fill, {**ANSWER, "volumes": 8, "open": True})
        self.assertIn("witcher: total 7 -> 8", out)
        self.assertEqual(self.series()["witcher"]["volumes"], 8)

    def test_a_corrected_title_keeps_its_id(self):
        self.run_tool(se.fill, ANSWER)
        self.run_tool(se.fill, {"id": "witcher", "list": [volume(5, "Chrzest ognia", title="Křest ohněm", id="chrzest-ognia-andrzej-sapkowski")]})
        e = next(e for e in self.series()["witcher"]["others"] if e["n"] == 5)
        self.assertEqual((e["id"], e["title"], e["idTitle"]), ("chrzest-ognia-andrzej-sapkowski", "Křest ohněm", "Chrzest ognia"))
        code, out = self.run_tool(se.check)
        self.assertIn("Křest ohněm keeps the id", out)

    def test_a_volume_whose_title_changed_is_not_added_again(self):
        self.run_tool(se.fill, ANSWER)
        once = self.series()
        code, out = self.run_tool(se.fill, {"id": "witcher", "list": [volume(5, "Chrzest ognia", title="Křest ohněm")]})
        self.assertEqual((code, self.series()), (0, once))
        self.assertIn("title 'Chrzest ognia' stays, the answer has 'Křest ohněm'", out)

    def test_a_correction_changes_every_field(self):
        self.run_tool(se.fill, ANSWER)
        _, out = self.run_tool(se.fill, {"id": "witcher", "list": [volume(5, "Chrzest ognia", id="chrzest-ognia-andrzej-sapkowski", year=1999)]})
        e = next(e for e in self.series()["witcher"]["others"] if e["n"] == 5)
        self.assertEqual((e["year"], "idTitle" in e), (1999, False))
        self.assertIn("year 1995 is now 1999", out)
        self.run_tool(se.fill, {"id": "witcher", "list": [volume(5, "Chrzest ognia", id="chrzest-ognia-andrzej-sapkowski", author="Jan Novák")]})
        self.assertEqual(self.run_tool(se.check)[0], 0)

    def test_an_open_list_stays_open_until_an_answer_has_a_total(self):
        self.run_tool(se.fill, {**ANSWER, "open": True})
        self.run_tool(se.fill, {"id": "witcher", "list": [volume(5, "Chrzest ognia")]})
        self.assertIs(self.series()["witcher"]["open"], True)
        self.assertIn("no longer `open`", self.run_tool(se.fill, ANSWER)[1])
        self.assertNotIn("open", self.series()["witcher"])

    def one(self, **more):
        self.put("book-series.json", {"series": {"witcher": WITCHER}})
        code, out = self.run_tool(se.fill, {"id": "witcher", "volumes": 7, "open": True, "list": [volume(5, "Chrzest ognia", **more)]})
        self.assertEqual(code, 0, out)
        return self.series()["witcher"]["others"][0], out

    def test_only_the_bibliography_says_that_a_volume_came_out_in_czech(self):
        self.assertIs(self.one()[0]["cs"], False)
        self.assertIs(self.one(cs=True)[0]["cs"], False)
        e, out = self.one(title="Křest ohněm")
        self.assertNotIn("cs", e)
        self.assertIn("has a Czech title and no Czech record", out)

    def test_a_czech_title_that_equals_the_original(self):
        self.assertNotIn("cs", self.one(title="Chrzest ognia")[0])

    def test_a_correction_takes_away_what_no_longer_holds(self):
        self.one()
        _, out = self.run_tool(se.fill, {"id": "witcher", "list": [volume(5, "Chrzest ognia", title="Křest ohněm", id="chrzest-ognia-andrzej-sapkowski")]})
        self.assertNotIn("cs", self.series()["witcher"]["others"][0])
        self.assertIn("cs False is now None", out)

    def test_authors_of_one_surname_are_all_kept(self):
        for given, kept in (("A. Strugatsky, B. Strugatsky",) * 2, ("Frank Herbert, Brian Herbert",) * 2,
                            ("Henri Loevenbruck, Henri Lœvenbruck", "Henri Loevenbruck"), ("A. Sapkowski, Jan Novák", "Andrzej Sapkowski, Jan Novák")):
            self.assertEqual(self.one(author=given)[0]["author"], kept)

    def test_an_agent_settles_only_a_list_it_saw_whole(self):
        def records(count):
            rows = [{"id": "x", "author": ["Sapkowski, Andrzej"], "title": "Cizí", "from": ["pol"], "year": 2020}]
            rows += [{"id": str(n), "author": ["Sapkowski, Andrzej"], "title": t, "orig": [t], "from": ["pol"], "year": 2000}
                     for n, t in enumerate(f"{chr(97 + i % 26) * 9} {i}" for i in range(count))]
            Path("cnb.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        records(5)
        self.assertNotIn("cs", self.one()[0])
        self.assertIs(self.one(cs=False)[0]["cs"], False)
        records(se.CZECH_MAX + 5)
        e, out = self.one(cs=False)
        self.assertNotIn("cs", e)
        self.assertIn("from a list that was cut", out)

    def test_a_wikidata_volume(self):
        works = [{"id": "Q1", "n": "5", "titles": {"en": "Baptism of Fire", "pl": "Chrzest ognia", "cs": "Křest ohněm"}, "author": ["Andrzej Sapkowski"], "year": 1996},
                 {"id": "Q2", "n": "6", "titles": {"en": "Garden"}, "author": ["Adam Sapkowski"], "year": 1997},
                 {"id": "Q3", "n": "7", "titles": {"en": "Coins"}, "author": ["Jan Novák"], "year": 1998},
                 {"id": "Q4", "n": "4", "titles": {"en": "Watch Us", "fr": "Regardez-nous"}, "author": ["Leïla Slimani"], "year": 2022}]
        extra = [{"id": "n1", "author": ["Novák, Jan"], "title": "Mince", "orig": ["Coins"], "from": ["eng"], "year": 1999},
                 {"id": "n2", "author": ["Sapkowski, Andrzej"], "title": "Zahrádka", "orig": ["Garden"], "from": ["eng"], "year": 1999},
                 {"id": "n3", "author": ["Slimani, Leïla"], "title": "Koukejte", "orig": ["Regardez-nous"], "from": ["fre"], "year": 2023},
                 {"id": "n4", "author": ["Slimani, Leïla"], "title": "Jiná", "orig": ["Another"], "from": ["eng"], "year": 2020}]
        Path("cnb.jsonl").write_text("".join(json.dumps(r) + "\n" for r in CNB + extra), encoding="utf-8")
        Path("wd.jsonl").write_text(json.dumps({"id": "Q9", "names": {}, "volumes": works}) + "\n", encoding="utf-8")
        code, out = self.run_tool(se.fill, {"id": "witcher", "volumes": 7, "open": True, "list": [{"w": w["id"], "n": int(w["n"])} for w in works]}, wikidata="wd.jsonl")
        self.assertEqual(code, 0, out)
        by = {e["n"]: e for e in self.series()["witcher"]["others"]}
        self.assertEqual((by[5]["title"], by[5]["cs"]), ("Chrzest ognia", False))
        self.assertEqual((by[6]["title"], by[6]["cs"]), ("Zahrádka", True))
        self.assertEqual((by[7]["title"], by[7]["author"], by[7]["cs"]), ("Mince", "Jan Novák", True))
        self.assertEqual((by[4]["title"], by[4]["orig"], by[4]["cs"]), ("Koukejte", "Regardez-nous", True))

    def test_a_new_record_and_a_book_that_joins_one(self):
        new = {"id": "samotari", "name": "Samotáři", "nameEn": "Samotáři", "volumes": 2, "sources": ["https://example.org/n"],
               "list": [{"key": "samotar", "n": 1}, {"n": 2, "orig": "Samotář se vrací", "author": "Jan Novák", "year": 2020, "source": "https://example.org/n"}]}
        self.assertEqual(self.run_tool(se.fill, new, {"book": "x", "none": "stands alone"})[0], 0)
        s = self.series()["samotari"]
        self.assertEqual((s["note"], s["kind"], s["members"], s["volumes"]), ("", "series", [{"key": "samotar", "n": 1}], 2))

    def test_refuses_a_wrong_answer_whole(self):
        before = self.series()
        for wrong, why in ((dict(ANSWER, id="unknown"), "unknown series"), (dict(ANSWER, id="world"), "shared world"),
                           (dict(ANSWER, list=[volume(2, "Miecz", source=None)]), "no source"),
                           (dict(ANSWER, list=[volume(2, "Miecz", author="")]), "no author"),
                           (dict(ANSWER, list=[volume(2, "Miecz", w="Q1")]), "unknown Wikidata volume"),
                           (dict(ANSWER, list=[volume(2, "Miecz", cnb="nkc3")]), "no Czech record"),
                           (dict(ANSWER, list=[volume(2, "Miecz", **{"in": "nothing"})]), "unknown book"),
                           (dict(ANSWER, list=[{"key": "nothing", "n": 2}]), "not on the shelf")):
            code, out = self.run_tool(se.fill, copy.deepcopy(wrong))
            self.assertEqual(code, 1)
            self.assertIn(why, out)
            self.assertEqual(self.series(), before)

    def test_refuses_an_id_used_in_another_series(self):
        other = {"name": "Jiná", "nameEn": "Other", "kind": "series", "members": [{"key": "samotar", "n": 1}], "read": [], "rejected": [], "volumes": None, "note": ""}
        self.put("book-series.json", {"series": {"witcher": WITCHER, "world": WORLD, "jina": other}})
        code, out = self.run_tool(se.fill, ANSWER, {"id": "jina", "list": [volume(2, "Chrzest ognia")]})
        self.assertEqual(code, 1)
        self.assertIn("already used in witcher", out)
        self.assertEqual(self.series()["jina"], other)


class Settling(InAFolder):
    def setUp(self):
        super().setUp()
        self.run_tool(se.fill, ANSWER)

    def test_a_volume_that_came_to_the_shelf(self):
        self.change("witcher", lambda s: s["members"].append({"key": "cas-opovrzeni", "n": 4}))
        self.change("witcher", lambda s: s["others"].append({**s["others"][0], "id": "x", "n": None, "title": "x", "in": "cas-opovrzeni-andrzej-sapkowski"}))
        before = self.series()["witcher"]
        self.run_tool(se.settle)
        after = self.series()["witcher"]
        self.assertEqual(after["members"][-1], {"key": "cas-opovrzeni", "n": 4, "was": "cas-opovrzeni-andrzej-sapkowski"})
        self.assertEqual([e["n"] for e in after["others"]], [1, 2, 5, 6, 7, None])
        self.assertEqual(after["others"][-1]["in"], "cas-opovrzeni")
        self.assertEqual({k: v for k, v in after.items() if k not in ("members", "others")},
                         {k: v for k, v in before.items() if k not in ("members", "others")})

    def test_an_unsure_one_is_named_and_stays(self):
        self.change("witcher", lambda s: s["members"].append({"key": "cas-opovrzeni", "n": 5}))
        before = self.series()
        _, out = self.run_tool(se.settle)
        self.assertEqual(self.series(), before)
        self.assertIn("cas-opovrzeni is volume 5, 'Čas opovržení' is volume 4", out)
        self.assertIn("cas-opovrzeni is volume 5, 'Chrzest ognia' is volume 5", out)

    def test_one_rated_while_it_was_not_here_takes_its_rating_along(self):
        self.put("book-reviews.json", {"reviews": {**READS, "r:cas-opovrzeni-andrzej-sapkowski": {
            "title": "Čas opovržení", "author": "Andrzej Sapkowski", "score": "endorse"}}})
        self.change("witcher", lambda s: s["members"].append({"key": "cas-opovrzeni", "n": 4}))
        self.run_tool(se.settle)
        after = self.series()["witcher"]
        self.assertEqual("cas-opovrzeni-andrzej-sapkowski", after["members"][-1].get("was"))
        self.assertNotIn(4, [e["n"] for e in after["others"]])
        self.assertEqual(["c:cas-opovrzeni"], [r["id"] for r in se.readlog.rows(kind="c")])

    def test_a_read_one_stays(self):
        self.put("book-cache.json", {"books": BOOKS + [{"key": "prani", "title": "Poslední přání", "author": "Andrzej Sapkowski"}]})
        self.change("witcher", lambda s: s["members"].append({"key": "prani", "n": 1}))
        before = self.series()
        self.run_tool(se.settle)
        self.assertEqual(self.series(), before)


class Looking(InAFolder):
    """What `volumes` looks up; no source knows any volume."""

    def setUp(self):
        super().setUp()
        whole = {**WITCHER, "members": [{"key": "krev-elfu", "n": 1}, {"key": "cas-opovrzeni", "n": 2}], "read": [], "volumes": 2, "others": []}
        self.put("book-series.json", {"series": {"whole": whole, "bare": {**whole, "volumes": None, "members": [{"key": "samotar", "n": 1}]},
                                                 "world": WORLD}})
        self.put("book-worlds.json", {"worlds": {}})
        self.put("book-profiles.jsonl", {"id": "c:samotar", "tags": {}})
        Path("wd.jsonl").write_text("", encoding="utf-8")

    def looked_up(self, *ids, **more):
        Path("ids.txt").write_text("\n".join(ids), encoding="utf-8")
        for old in Path().glob("volumes_*.jsonl"):
            old.unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            se.volumes(SimpleNamespace(**{"outdir": ".", "cnb": "cnb.jsonl", "wikidata": "wd.jsonl", "size": 20, "all": False,
                                          "ids": "ids.txt" if ids else None, **more}))
        groups = [json.loads(l) for p in sorted(Path().glob("volumes_*.jsonl")) for l in p.read_text(encoding="utf-8").splitlines()]
        return {s["id"] for g in groups for s in g["series"]}, {b["book"] for g in groups for b in g["books"]}

    def test_only_the_named_series_also_a_whole_one(self):
        self.assertEqual(({"whole"}, set()), self.looked_up("whole"))

    def test_without_ids_those_that_lack_a_total_and_loose_books(self):
        self.put("book-profiles.jsonl", {"id": "c:samotar", "tags": {"series": 1}})
        self.assertEqual(({"bare"}, set()), self.looked_up())
        self.change("bare", lambda s: s.update(members=[{"key": "krev-elfu", "n": 1}]))
        self.assertEqual(({"bare"}, {"samotar"}), self.looked_up())
        self.assertEqual(({"bare"}, set()), self.looked_up("bare"))

    def test_a_named_series_of_a_researched_world_with_a_volume_the_world_lacks(self):
        line = lambda n, key: {"line": "whole", "n": n, "cz": key, "en": key, "year": 2000 + n, "key": key}
        for books, settled in (([line(1, "krev-elfu"), line(2, "cas-opovrzeni")], True), ([line(1, "krev-elfu")], False)):
            with self.subTest(settled):
                self.put("book-worlds.json", {"worlds": {"w": {"author": "Andrzej Sapkowski", "lines": [{"id": "whole"}], "books": books}}})
                self.assertEqual(set() if settled else {"whole"}, self.looked_up("whole")[0])
                self.assertEqual(settled, bool(Path("found.jsonl").read_text(encoding="utf-8")))

    def test_an_unknown_id_or_a_shared_world_stops_it(self):
        with self.assertRaises(SystemExit) as end:
            self.looked_up("whole", "nothing", "world")
        self.assertIn("no such series: nothing, world", str(end.exception.code))


class Merging(InAFolder):
    def setUp(self):
        super().setUp()
        self.run_tool(se.fill, ANSWER)

    def test_keeps_what_the_volumes_part_wrote(self):
        self.change("witcher", lambda s: s["members"][0].update(was="old-id"))
        before = self.series()["witcher"]
        self.run_tool(se.merge, {"id": "witcher", "name": "Zaklínač", "nameEn": "The Witcher", "kind": "series", "note": "numbered by story",
                                 "members": [{"key": "krev-elfu", "n": 3}], "read": WITCHER["read"], "rejected": WITCHER["rejected"], "volumes": 5})
        self.assertEqual(self.series()["witcher"], before)

    def test_keeps_a_record_no_agent_named(self):
        self.change("witcher", lambda s: s.update(read=[]))
        before = self.series()["witcher"]
        self.run_tool(se.merge, {"id": "samotari", "name": "Samotáři", "kind": "series", "members": [{"key": "samotar", "n": 1}]})
        self.assertEqual(self.series()["witcher"], before)


class Checking(InAFolder):
    def setUp(self):
        super().setUp()
        self.run_tool(se.fill, ANSWER)

    def problems(self, do):
        self.change("witcher", do)
        code, out = self.run_tool(se.check)
        self.assertEqual(code, 1)
        return out

    def test_a_whole_series_is_fine_and_a_read_id_is_named(self):
        code, out = self.run_tool(se.check)
        self.assertEqual(code, 0, out)
        self.assertNotIn("keeps the id", out)
        self.change("witcher", lambda s: s["others"][0].update(title="Přání"))
        code, out = self.run_tool(se.check)
        self.assertEqual(code, 0, out)
        self.assertIn("Přání keeps the id posledni-prani-andrzej-sapkowski", out)

    def test_an_id_used_twice(self):
        self.assertIn("is also used in witcher", self.problems(lambda s: s["others"].append(s["others"][1])))

    def test_an_id_that_does_not_fit(self):
        self.assertIn("does not fit 'Jiný meč'", self.problems(lambda s: s["others"][1].update(title="Jiný meč")))

    def test_a_volume_that_is_also_a_member(self):
        self.assertIn("Čas opovržení is on the shelf as cas-opovrzeni", self.problems(lambda s: s["members"].append({"key": "cas-opovrzeni", "n": 4})))

    def test_a_rated_volume_that_is_also_a_member(self):
        self.put("book-reviews.json", {"reviews": {**READS, "r:cas-opovrzeni-andrzej-sapkowski": {
            "title": "Čas opovržení", "author": "Andrzej Sapkowski", "score": "endorse"}}})
        self.assertIn("Čas opovržení is on the shelf as cas-opovrzeni (run settle)",
                      self.problems(lambda s: s["members"].append({"key": "cas-opovrzeni", "n": 4})))

    def test_a_member_with_the_name_of_another_volume(self):
        self.put("book-cache.json", {"books": BOOKS + [{"key": "vez", "title": "Wieża Jaskółki", "czTitle": "Čas opovržení", "author": "Andrzej Sapkowski"}]})
        self.change("witcher", lambda s: s["members"].append({"key": "vez", "n": 6}))
        self.assertEqual(self.run_tool(se.check)[0], 0)

    def test_a_book_with_the_original_title_of_another_volume(self):
        self.put("book-cache.json", {"books": BOOKS + [{"key": "spatny", "title": "Chrzest ognia", "czTitle": "Čas opovržení", "author": "Andrzej Sapkowski"}]})
        self.change("witcher", lambda s: s["members"].append({"key": "spatny", "n": 5}))
        before = self.series()
        code, out = self.run_tool(se.check)
        self.assertEqual(code, 0, out)
        self.assertIn("spatny, volume 5, has the title of volume 5", out)
        self.run_tool(se.settle)
        self.assertEqual(self.series(), before)

    def test_in_a_book_that_is_not_there(self):
        self.assertIn("is in 'nowhere', which is no book", self.problems(lambda s: s["others"][1].update({"in": "nowhere"})))

    def test_volumes_that_do_not_add_up(self):
        self.assertIn("witcher: volumes [3] of 7, and not marked `open`", self.problems(lambda s: s.pop("others")))
        self.change("witcher", lambda s: s.update(open=True))
        self.assertEqual(self.run_tool(se.check)[0], 0)

    def test_a_new_record_without_its_volumes_is_only_named(self):
        self.change("witcher", lambda s: [s.pop("others"), s.pop("from")])
        code, out = self.run_tool(se.check)
        self.assertEqual(code, 0, out)
        self.assertIn("the others were never looked up", out)

    def test_a_companion_book_is_numbered_past_the_total(self):
        self.change("witcher", lambda s: s["members"].append({"key": "samotar", "n": 8}))
        code, out = self.run_tool(se.check)
        self.assertEqual(code, 0, out)
        self.assertIn("samotar is number 8 of 7, a companion book", out)

    def test_a_volume_listed_under_two_titles(self):
        twice = {"id": "krest-ohnem-andrzej-sapkowski", "n": 5, "title": "Křest ohněm", "author": "Andrzej Sapkowski", "year": 1996}
        self.assertIn("volume 5 is listed as Chrzest ognia and as Křest ohněm", self.problems(lambda s: s["others"].append(twice)))

    def test_two_series_with_one_wikidata_list(self):
        self.change("witcher", lambda s: s["from"].append(se.WIKIDATA + "Q9"))
        self.put("book-series.json", {"series": {**self.series(), "second": {**self.series()["witcher"], "members": [], "others": [], "read": [], "open": True}}})
        self.assertIn("witcher and second have the same list", self.run_tool(se.check)[1])


if __name__ == "__main__":
    unittest.main()
