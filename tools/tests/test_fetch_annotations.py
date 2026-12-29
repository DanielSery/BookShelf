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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

fa = importlib.import_module("fetch-annotations")

NOT_USED = "8af323ab-094f-4b58-9bfe-e8409fa22d80"
SHORTENED = "e5e9dac6-94be-4554-bc8c-9439ed6412e2"
REPLACED = "a5214816-ad41-4b62-a3c7-f5c6826158c5"


def record(rid, name, by, text):
    """One record as the library's search returns it, cut to the fields the tool reads."""
    return {"id": rid, "name": name, "responsibilityStatement": {"value": by, "text": by}, "detailTableRows": [
        {"columns": [{"content": "Anotace"},
                     {"content": f'<span class="field_a fieldtype-d520-a" title="Text poznámky">{text}</span>'}]}]}


ANSWER = [
    record(NOT_USED, "Kapitánova dcera", "Leah Fleming ; [přeložila Dagmar Šišková]",
           "Krátce po třicetileté válce je v bavorském městě Schongau vytažen z řeky umírající chlapec."),
    record(SHORTENED, "Malí bohové", "Terry Pratchett ; [z anglických originálů ... přeložil Jan Kantůrek]",
           "Malí bohové - Prostý mladík Bruta je vyvolený. Jeho Bůh k němu promluvil, aby svrhl mocnou a zkorumpovanou "
           "církev a zabránil náboženské válce. Dámy a pánové - V den letního slunovratu v Lancre bude horká noc."),
    record(REPLACED, "In memoriam", "Alice Winnová ; přeložila Jitka Jeníková",
           "Příběh zakázané lásky během druhé světové války."),
    record("d4476ad6-6d2e-431c-b16d-1253fb61c92c", "Metro 2034", "Dmitrij Gluchovskij ; [přeložil Rudolf Řežábek]",
           "Píše se rok 2034. Před mnoha lety jaderná válka zpustošila převážnou část světa."),
]
EXPECTED = {
    "mali-bohove~terry-pratchett": fa.CORRECTED[SHORTENED][2],
    "in-memoriam~alice-winnova": fa.CORRECTED[REPLACED][2],
    "metro-2034~dmitrij-gluchovskij": "Píše se rok 2034. Před mnoha lety jaderná válka zpustošila převážnou část světa.",
}


class FetchAnnotations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.rows("book-triage.jsonl", [{"t": r["name"], "a": r["responsibilityStatement"]["text"].split(" ; ")[0]}
                                        for r in ANSWER])
        Path("book-cache.json").write_text('{"books": []}', encoding="utf-8")

    def rows(self, name, rows):
        lines = [json.dumps(r, ensure_ascii=False) for r in [{"_readme": ""}, *rows]]
        Path(name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def fetch(self, run, *args, answer=ANSWER):
        """{work: summary} after a run, with every search answered by the same page."""
        def get(q, page):
            return {"result": {"content": answer if page == 1 else []}}
        with mock.patch.object(fa, "get", get), mock.patch.object(fa.time, "sleep"), \
                mock.patch.object(fa.urllib.request, "urlopen", side_effect=AssertionError("network")), \
                contextlib.redirect_stdout(io.StringIO()):
            run(*args)
        lines = Path("out.jsonl").read_text(encoding="utf-8").splitlines()
        return {r["k"]: r["a"] for r in map(json.loads, lines[1:])}

    def test_from_triage(self):
        self.assertEqual(EXPECTED, self.fetch(fa.from_triage, "out.jsonl"))

    def test_from_pull_files(self):
        self.rows("full.jsonl", [{"q": "bohove"}])
        self.assertEqual(EXPECTED, self.fetch(fa.main, ".", "out.jsonl"))

    def test_a_summary_on_file_follows_the_list(self):
        # Arrange
        self.rows("out.jsonl", [{"k": "kapitanova-dcera~leah-fleming", "a": "Krátce po válce.", "id": NOT_USED},
                                {"k": "in-memoriam~alice-winnova", "a": "Druhá světová válka. " * 20, "id": REPLACED}])

        # Act, Assert
        self.assertEqual({"in-memoriam~alice-winnova": fa.CORRECTED[REPLACED][2]},
                         self.fetch(fa.from_triage, "out.jsonl", answer=[]))

    def test_another_volume_does_not_replace_the_linked_record(self):
        # Arrange
        Path("book-cache.json").write_text('{"books": [{"cz": {"recordId": "one"}}, {"cz": null}]}', encoding="utf-8")
        self.rows("book-triage.jsonl", [{"t": "Prašina", "a": "Vojtěch Matocha"}, {"t": "Dílna", "a": "Jan Nový"}])
        self.rows("out.jsonl", [{"k": "prasina~vojtech-matocha", "a": "První díl.", "id": "one"},
                                {"k": "dilna~jan-novy", "a": "Krátké.", "id": "x"}])

        # Act
        got = self.fetch(fa.from_triage, "out.jsonl", answer=[
            record("two", "Prašina", "Vojtěch Matocha", "Druhý díl, o kterém je tu delší text."),
            record("y", "Dílna", "Jan Nový", "Delší text o dílně.")])

        # Assert
        self.assertEqual({"prasina~vojtech-matocha": "První díl.", "dilna~jan-novy": "Delší text o dílně."}, got)

    def test_each_line_of_the_list_says_what_is_done(self):
        for rid, (done, why, text) in fa.CORRECTED.items():
            with self.subTest(rid):
                self.assertIn(done, ("not used", "shortened", "replaced"))
                self.assertTrue(why)
                self.assertEqual(done == "not used", not text)
                self.assertLessEqual(len(text), fa.TRUNC)


if __name__ == "__main__":
    unittest.main()
