"""python -m unittest discover -s tools/tests"""
import contextlib
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_rank  # noqa: E402

fe = importlib.import_module("fetch-editions")

PRIMARY, SECOND = "https://katalog.mekvalmez.cz", "https://katalog.knir.cz"
WISHES, LESSONS_LOAN = "6a9abfb9-f5d2-4ea6-b00d-4e1b0f07e8c7", "019f63d5-bc8d-708b-9114-9460f091f3c6"
LESSONS, PASSENGER = "019fff38-f7ad-744b-9c8a-7f6db11f97ae", "27a3aaac-0218-4efb-8952-99725abd33d1"


def record(rid, name, by, publisher, year, person, d8=None, fond="standard"):
    """An answer of 2026-12-29, cut to the fields the tool reads."""
    marc = [{"code": "d8", "text": d8}, {"code": "d337", "text": "bez média n rdamedia"}] if d8 else []
    return {"id": rid, "name": name, "responsibilityStatement": {"text": by}, "publishers": [{"text": publisher}],
            "publicationStartYear": {"value": year}, "primaryAuthors": [{"text": person}], "fond": {"fondType": fond},
            "fields": marc}


RECORDS = {r["id"]: r for r in (
    record(WISHES, "100 přání", "Erica Bertelegniová ; [z italského originálu ... přeložila Zdeňka Strigaro]", "Jota", 2014,
           "Bertelegni, Erica,", "141204s2014----xr ||||c||||||||||f|cze|d"),
    record(LESSONS_LOAN, "Lekce randění", None, "Jota", 2026, "Sorensenová, Karla", fond="eloan"),
    record(LESSONS, "Lekce randění", "Karla Sorensenová ; překlad Petra Florianová", "Jota", 2026, "Sorensen, Karla",
           "260720s2026----xr ||||g||||||||||f|cze|d"),
    record(PASSENGER, "Pasažér 23", "Sebastian Fitzek ; z německého originálu Passagier 23: Psychothriller přeložila "
           "Martina Nováková", "ANAG", 2021, "Fitzek, Sebastian,", "210728s2021----xr ||||g||||||||||f|cze||"))}


def copy(department="Rožnov"):
    return [{"discarded": False, "loanCategory": {"text": "domů"}, "department": {"text": department},
             "status": {"text": "Zpracováno/Sklad"}}]


OLD = ['{"k": "a~b",  "cz": {"state": "none"}}', '{"k": "z~z", "cz": {"state":"verified"}}']


class Works(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.triage, self.notes = [], []
        self.titles, self.answers, self.asked = {}, {}, []
        self.old = ('{"_readme": "x"}\r\n' + "".join(l + "\r\n" for l in OLD)).encode()
        Path("book-editions.jsonl").write_bytes(self.old)
        for patch in (mock.patch.object(ai_rank, "load_works", lambda: self.titles), mock.patch.object(fe.time, "sleep"),
                      mock.patch.object(fe.urllib.request, "urlopen", self.urlopen)):
            patch.start()
            self.addCleanup(patch.stop)

    def urlopen(self, request, timeout):
        url = urllib.parse.unquote(request.full_url)
        self.asked.append(url)
        for part, found in self.answers.items():
            if part in url:
                if isinstance(found, Exception):
                    raise found
                return io.BytesIO(json.dumps(found).encode())
        if "/api/search" in url:
            return io.BytesIO(b'{"result": {"content": []}}')
        raise urllib.error.HTTPError(url, 404, "ItemNotFoundException", None, None)

    def work(self, title, author, knir=None, primary=None, note=None, lib=None):
        key = fe.workkey(title, author)
        self.titles[key] = {"t": title, "a": author}
        self.triage.append({"t": title, "a": author, **({"knir": knir} if knir else {}),
                            **({"primary": primary} if primary else {})})
        if note:
            self.notes.append({"k": key, "id": note, **({"lib": lib} if lib else {})})
        return key

    def has(self, base, rid, copies=None):
        self.answers[f"{base}/api/records/{rid}"] = RECORDS[rid]
        if copies is not None:
            self.answers[f"{base}/api/exemplars?document={rid}"] = copies

    def run_it(self, stops=False):
        for path, rows in (("book-triage.jsonl", self.triage), ("book-annotations.jsonl", self.notes)):
            Path(path).write_text("".join(json.dumps(r) + "\n" for r in [{"_readme": "x"}, *rows]), encoding="utf-8")
        Path("keys.txt").write_text("".join(k + "\n" for k in self.titles), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) if stops else contextlib.nullcontext():
            fe.works("keys.txt", "book-editions.jsonl")
        lines = Path("book-editions.jsonl").read_text(encoding="utf-8").splitlines()[1:]
        return {json.loads(l)["k"]: json.loads(l) for l in lines}

    def test_the_copy_in_the_primary_library_goes_first(self):
        key = self.work("100 přání", "Erica Bertelegniová", knir="f57b8166", primary=WISHES, note=WISHES)
        self.has(PRIMARY, WISHES)
        self.assertEqual({"k": key, "cz": {"state": "verified", "publisher": "Jota", "year": 2014,
                                           "translator": "Zdeňka Strigaro", "recordId": WISHES, "edition": "print"}},
                         self.run_it()[key])
        self.assertEqual([f"{PRIMARY}/api/records/{WISHES}"], self.asked)

    def test_a_copy_only_roznov_has_is_marked_as_such(self):
        key = self.work("Pasažér 23", "Sebastian Fitzek", knir=PASSENGER, note=PASSENGER, lib="roznov")
        self.has(SECOND, PASSENGER, copy())
        self.assertEqual({"state": "verified", "library": "roznov", "publisher": "ANAG", "year": 2021,
                          "translator": "Martina Nováková", "recordId": PASSENGER, "edition": "print", "branches": ["Rožnov"]},
                         self.run_it()[key]["cz"])

    def test_the_branch_that_lends_the_only_copy_is_kept(self):
        key = self.work("Pasažér 23", "Sebastian Fitzek", knir=PASSENGER)
        self.has(SECOND, PASSENGER, copy("Hutisko Solanec"))
        self.assertEqual(["Hutisko Solanec"], self.run_it()[key]["cz"]["branches"])

    def test_the_primary_is_searched_before_a_copy_in_roznov_counts(self):
        key = self.work("100 přání", "Erica Bertelegniová", knir=PASSENGER)
        self.has(SECOND, PASSENGER, copy())
        self.answers[f"{PRIMARY}/api/search"] = {"result": {"content": [RECORDS[WISHES]]}}
        cz = self.run_it()[key]["cz"]
        self.assertEqual((None, WISHES), (cz.get("library"), cz["recordId"]))

    def test_the_record_of_the_summary_goes_before_a_newer_one_of_the_same_title(self):
        newer = {**RECORDS[WISHES], "id": "newer", "publicationStartYear": {"value": 2020}}
        key = self.work("100 přání", "Erica Bertelegniová", primary="newer", note=WISHES)
        self.has(PRIMARY, WISHES)
        self.answers[f"{PRIMARY}/api/records/newer"] = newer
        row = self.run_it()[key]
        self.assertEqual(WISHES, row["cz"]["recordId"])
        self.assertIn("another print edition: Jota 2020", row["alts"][0])

    def test_a_work_without_an_author_does_not_take_the_book_of_one(self):
        key = self.work("100 přání", "")
        self.answers["/api/search"] = {"result": {"content": [RECORDS[WISHES]]}}
        self.assertEqual("none", self.run_it()[key]["cz"]["state"])

    def test_more_hits_than_one_answer_holds_are_narrowed_by_the_author(self):
        key = self.work("Pasažér 23", "Sebastian Fitzek")
        self.answers[f"{SECOND}/api/search?q=pasazer 23 fitzek&"] = {"result": {"content": [RECORDS[PASSENGER]]}}
        self.answers[f"{SECOND}/api/search?q=pasazer 23&"] = {"result": {"content": [RECORDS[LESSONS]], "totalElements": 300}}
        self.answers[f"{SECOND}/api/exemplars"] = copy()
        self.assertEqual(PASSENGER, self.run_it()[key]["cz"]["recordId"])

    def test_hits_that_stay_too_many_leave_no_row(self):
        key = self.work("Pasažér 23", "Sebastian Fitzek")
        self.answers["/api/search"] = {"result": {"content": [RECORDS[LESSONS]], "totalElements": 3000}}
        self.assertNotIn(key, self.run_it(stops=True))

    def test_a_name_the_catalogue_spells_with_another_letter_is_the_same_author(self):
        spelled = {**RECORDS[WISHES], "responsibilityStatement": {"text": "Jo Nesbø ; z norštiny přeložila Kateřina Krištůfková"}}
        for ours in ("Jo Nesbo", "Jo Nesbø"):
            with self.subTest(ours):
                key = self.work("100 přání", ours, knir=PASSENGER)
                self.has(SECOND, PASSENGER, copy())
                self.answers[f"{PRIMARY}/api/search?q=100 prani nesbo&"] = {"result": {"content": [spelled]}}
                self.answers[f"{PRIMARY}/api/search?q=100 prani&"] = {"result": {"content": [], "totalElements": 300}}
                cz = self.run_it()[key]["cz"]
                self.assertEqual((None, WISHES), (cz.get("library"), cz["recordId"]))

    def test_a_name_is_also_asked_for_as_it_is_stored(self):
        key = self.work("100 přání", "Yrsa Sigurðardóttir")
        spelled = {**RECORDS[WISHES], "responsibilityStatement": {"text": "Yrsa Sigurðardóttir"}}
        self.answers[f"{PRIMARY}/api/search?q=100 prani sigurðardottir&"] = {"result": {"content": [spelled]}}
        self.answers[f"{PRIMARY}/api/search?q=100 prani&"] = {"result": {"content": [], "totalElements": 300}}
        self.assertEqual(WISHES, self.run_it()[key]["cz"]["recordId"])

    def test_a_print_nobody_lends_does_not_end_the_search_in_roznov(self):
        key = self.work("Pasažér 23", "Sebastian Fitzek")
        lost = {**RECORDS[PASSENGER], "id": "lost"}
        self.answers[f"{SECOND}/api/search?q=pasazer 23 fitzek&"] = {"result": {"content": [lost, RECORDS[PASSENGER]]}}
        self.answers[f"{SECOND}/api/search?q=pasazer 23&"] = {"result": {"content": [lost], "totalElements": 300}}
        self.answers[f"{SECOND}/api/exemplars?document=lost"] = copy("Středisko, ztracené knihy")
        self.answers[f"{SECOND}/api/exemplars?document={PASSENGER}"] = copy()
        self.assertEqual(PASSENGER, self.run_it()[key]["cz"]["recordId"])

    def test_a_printed_copy_in_roznov_beats_an_e_loan(self):
        key = self.work("Lekce randění", "Karla Sorensenová", note=LESSONS_LOAN)
        self.has(PRIMARY, LESSONS_LOAN)
        self.has(SECOND, LESSONS, copy())
        self.answers[f"{SECOND}/api/search"] = {"result": {"content": [RECORDS[PASSENGER], RECORDS[LESSONS]]}}
        self.assertEqual(("roznov", LESSONS), tuple(self.run_it()[key]["cz"][f] for f in ("library", "recordId")))

    def test_an_id_the_catalogue_no_longer_has_is_searched_by_title(self):
        key = self.work("100 přání", "Erica Bertelegniová", note="gone")
        self.answers[f"{PRIMARY}/api/search?q=100 prani&"] = {"result": {"content": [RECORDS[PASSENGER], RECORDS[WISHES]]}}
        self.assertEqual(WISHES, self.run_it()[key]["cz"]["recordId"])

    def test_a_title_without_a_copy_to_borrow_gets_a_row_and_is_not_asked_for_again(self):
        key = self.work("Pasažér 23", "Sebastian Fitzek", knir=PASSENGER)
        self.has(SECOND, PASSENGER, copy("Středisko, ztracené knihy"))
        self.assertEqual("none", self.run_it()[key]["cz"]["state"])
        asked = len(self.asked)
        self.run_it()
        self.assertEqual(asked, len(self.asked))

    def test_an_answer_that_failed_leaves_no_row(self):
        for path in ("/api/records/", "/api/exemplars"):
            for err in (urllib.error.HTTPError("u", 500, "error", None, None), TimeoutError()):
                with self.subTest(path, err=err):
                    self.titles, self.triage, self.answers = {}, [], {}
                    key = self.work("Pasažér 23", "Sebastian Fitzek", knir=PASSENGER)
                    self.has(SECOND, PASSENGER, copy())
                    self.answers = {path: err, **self.answers} if path == "/api/records/" else {**self.answers,
                                    f"{SECOND}/api/exemplars?document={PASSENGER}": err}
                    self.assertNotIn(key, self.run_it(stops=True))
                    self.assertEqual(self.old, Path("book-editions.jsonl").read_bytes())

    def test_rows_that_are_there_stay_to_the_byte(self):
        key = self.work("Pasažér 23", "Sebastian Fitzek", knir=PASSENGER)
        self.titles["a~b"] = {"t": "a", "a": "b"}
        self.has(SECOND, PASSENGER, copy())
        self.assertEqual(["a~b", key, "z~z"], list(self.run_it()))
        lines = Path("book-editions.jsonl").read_bytes().split(b"\r\n")
        self.assertEqual(self.old.split(b"\r\n"), [l for l in lines if key.encode() not in l])


if __name__ == "__main__":
    unittest.main()
