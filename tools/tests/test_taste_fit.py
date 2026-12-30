"""python -m unittest discover -s tools/tests"""
import json
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import similarity as sm  # noqa: E402
import taste  # noqa: E402

PAGE = """
const fs = require('fs'), vm = require('vm');
const page = vm.createContext({ given: JSON.parse(fs.readFileSync(0, 'utf8')) });
vm.runInContext(fs.readFileSync('estimate.js', 'utf8'), page);
console.log(vm.runInContext(`(() => {
  const model = tasteModel(given.markers, given.taste, given.tags, { reviews: given.reviews });
  const fit = tasteFit(model, given.scored);
  return JSON.stringify(Object.fromEntries(Object.keys(given.tags).map(id => [id, tasteEstimate(model, fit, id)])));
})()`, page));
"""


def made_up(seed):
    """Markers, tags and reviews of 90 books, 40 of them scored, by a reader who does not exist."""
    r = random.Random(seed)
    markers = [{"id": f"m{n}", "label": f"M{n}", "kind": "graded", "prior": (2, 0, -2, 0)[n % 4], **({"shape": [0.2, 0.5, 1]} if n == 3 else {})}
               for n in range(12)] + [{"id": "never", "label": "Never", "kind": "veto"}]
    tags = [t for t in sm.vocabulary()[0] if t not in sm.UNSCORED][:40]
    some = lambda names, k: {t: r.randint(1, 3) for t in r.sample(names, k)}
    ids = [f"c:{n:02d}" for n in range(90)]
    marks = {i: some([m["id"] for m in markers[:-1]], r.randint(0, 5)) for i in ids}
    for i in r.sample(ids, 6):
        marks[i]["never"] = 2
    graded = {i: sorted(set(m) - {"never"}) for i, m in marks.items()}
    ticks = lambda i: dict(zip(("helped", "hurt"), [[t] for t in r.sample(graded[i], min(2, len(graded[i])))]))
    reviews = {i: {"helped": [], "hurt": [], **ticks(i), "added": some(["m1", "m2"], 1), "removed": ["m5"]}
               for i in r.sample(ids[:40], 15)}
    reviews.update({i: {**ticks(i), "withdrawn": n < 5} for n, i in enumerate(ids[40:50])})
    return {"markers": markers, "taste": marks, "tags": {i: some(tags, r.randint(0, 9)) for i in ids}, "reviews": reviews,
            "scored": [{"id": i, "score": r.choice([92, 75, 60, 50, 30, None])} for i in ids[:40]]}


def tool_scores(given):
    with mock.patch.object(taste, "vocabulary", lambda: ({m["id"]: m for m in given["markers"]}, "")), \
            mock.patch.object(taste, "load_taste", lambda: {i: {"m": m} for i, m in given["taste"].items()}), \
            mock.patch.object(taste, "load_reviews", lambda: {"reviews": given["reviews"]}), \
            mock.patch.object(sm.readlog, "rows", lambda: given["scored"]), \
            mock.patch.object(sm, "load_profiles", lambda: {i: {"tags": t} for i, t in given["tags"].items()}):
        predict = taste.predictor()
    return {i: predict(given["taste"][i], given["tags"][i]) for i in given["tags"]}


class Fit(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_and_the_tool_give_the_same_estimate(self):
        for seed in range(3):
            # Arrange
            given = made_up(seed)
            # Act
            ran = subprocess.run(["node", "-e", PAGE], input=json.dumps(given), capture_output=True, text=True, cwd=ROOT, encoding="utf-8")
            self.assertEqual(ran.returncode, 0, ran.stderr)
            page, tool = json.loads(ran.stdout), tool_scores(given)
            # Assert
            self.assertGreater(len({t["score"] for t in tool.values()}), 10)
            for i, t in tool.items():
                with self.subTest(seed=seed, book=i):
                    p = page[i] or {}
                    self.assertEqual((p.get("points"), p.get("veto")), (t["score"], t["veto"]))
                    self.assertEqual({x["id"] for x in p.get("parts", [])}, {x[0] for x in t["parts"]})

    def test_the_tool_gives_no_estimate_before_five_rated_books(self):
        for rated, some in [(0, False), (4, False), (5, True)]:
            with self.subTest(rated=rated):
                # Arrange
                given = made_up(0)
                open_books = [i for i, m in given["taste"].items() if "never" not in m]
                given["reviews"], given["scored"] = {}, [{"id": i, "score": 75} for i in open_books[:rated]]
                # Act / Assert
                self.assertEqual(any(t["score"] is not None for t in tool_scores(given).values()), some)

    def test_the_settings_are_the_same(self):
        # Act
        page = (ROOT / "estimate.js").read_text(encoding="utf-8")
        # Assert
        self.assertIn(f"TASTE_LAM = {taste.LAM}, TASTE_LAM_TAGS = {taste.LAM_TAGS}, TASTE_RELAX = {taste.RELAX};", page)
        self.assertIn(f"TASTE_MIN_EVIDENCE = {taste.MIN_EVIDENCE};", page)
        self.assertIn(f"TASTE_MIN_RATED = {taste.MIN_RATED};", page)

    def test_a_rating_from_before_the_shelf_gives_the_same_estimates_and_counts_once(self):
        # Arrange
        given = made_up(1)
        moved = next(i for i, rv in given["reviews"].items() if rv.get("added") and rv.get("helped"))
        scores = {r["id"]: r["score"] for r in given["scored"]}
        stored = {i: {**rv, "logged": scores.get(i)} for i, rv in {**{i: {} for i in scores}, **given["reviews"]}.items() if scores.get(i) is not None}
        stored = {i: {**rv, "score": "neutral", "title": i} for i, rv in stored.items()}
        stored[moved]["score"] = "endorse"
        before = {("r:kdysi" if i == moved else i): rv for i, rv in stored.items()}
        series = {"s": {"kind": "series", "members": [{"key": moved[2:], "n": 1, "was": "kdysi"}], "read": []}}

        def scored(reviews):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sm.readlog, "doc", lambda *_: {"reviews": reviews}):
                (Path(tmp) / "book-series.json").write_text(json.dumps({"series": series}), encoding="utf-8")
                real = sm.readlog.on_shelf
                with mock.patch.object(sm.readlog, "on_shelf", lambda r, _="": real(r, tmp)):
                    rows, loaded = sm.readlog.rows(), taste.load_reviews()["reviews"]
            return [r["id"] for r in rows], tool_scores({**given, "reviews": loaded, "scored": rows})
        # Act
        (ids, old), (_, now) = scored(before), scored(stored)
        # Assert
        self.assertEqual(ids, list(stored))
        self.assertEqual(old, now)
        self.assertNotEqual(old, scored({i: rv for i, rv in stored.items() if i != moved})[1])

    def test_a_sensitive_topic_never_counts(self):
        # Act
        sensitive = {t for t, (_, _, group) in sm.vocabulary()[0].items() if group == "Sensitive"}
        # Assert
        self.assertTrue(sensitive)
        self.assertLessEqual(sensitive, sm.UNSCORED)


if __name__ == "__main__":
    unittest.main()
