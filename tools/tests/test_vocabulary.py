"""python -m unittest discover -s tools/tests"""
import argparse
import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import similarity as sm  # noqa: E402
import taste  # noqa: E402

BASE = {"space": 3, "adventure": 2, "love": 1, "tense": 1}


class Vocabulary(unittest.TestCase):
    def test_every_tag_has_a_known_group_and_the_ruler_line_is_none(self):
        # Act
        tags, _ = sm.vocabulary()
        # Assert
        self.assertNotIn("---", tags)
        self.assertEqual({group for _, _, group in tags.values()}, set(sm.GROUP_W))
        self.assertLessEqual({*sm.UNSCORED, *sm.SPOILER, *sm.NOT_SIMILAR}, set(tags))
        czech = [cs for _, cs, _ in tags.values()]
        self.assertEqual(len(czech), len(set(czech)))

    def test_the_adding_pass_lists_the_tags_it_may_add(self):
        # Arrange
        tags, _ = sm.vocabulary()
        # Act
        section = io.open(sm.PROMPT, encoding="utf-8").read().split("## Adding tags")[1].split("## Vocabulary")[0]
        listed = set(re.findall(r"`([a-z-]+)`", section)) - {"have"}
        # Assert
        self.assertEqual(listed, sm.UNSCORED & sm.given_by_agents(tags))

    def test_weight_in_the_similarity(self):
        # Act / Assert
        for tag, group, expected in [("series", "Telling", 0), ("unreliable-narrator", "Telling", 0), ("suicide", "Sensitive", 0),
                                     ("classic", "Lists", 0), ("third-person", "Telling", 0.5), ("dragons", "Kind", 1.2)]:
            with self.subTest(tag=tag):
                self.assertEqual(sm.tag_weight(tag, group), expected)

    def test_a_row_says_only_what_is_special(self):
        # Act / Assert
        self.assertEqual(sm.tag_row("space", "space", "vesmír", "Setting"), ["space", "space", "vesmír", "Setting"])
        self.assertEqual(sm.tag_row("dragons", "d", "draci", "Kind")[4], {"scored": False})
        self.assertEqual(sm.tag_row("child-death", "d", "smrt", "Sensitive")[4], {"spoiler": True, "scored": False})


class Passes(unittest.TestCase):
    def merge(self, line, profiles, add):
        """The profiles after merging one line of an agent."""
        kept = {}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.jsonl"
            path.write_text(json.dumps(line), encoding="utf-8")
            with mock.patch.object(sm, "shelf", lambda: [{"id": "c:a"}]), mock.patch.object(sm, "load_profiles", lambda: profiles), \
                    mock.patch.object(sm, "save_profiles", kept.update), redirect_stdout(io.StringIO()):
                sm.merge(argparse.Namespace(files=[str(path)], add=add))
        return kept

    def test_an_adding_pass_only_adds_new_tags(self):
        # Arrange
        had = {"c:a": {"id": "c:a", "tags": dict(BASE), "vd": "old"}}
        # Act
        got = self.merge({"id": "c:a", "tags": {"space": 1, "magic": 3, "dragons": 2, "classic": 3, "nonsense": 1}}, had, add=True)
        # Assert
        self.assertEqual(got["c:a"]["tags"], {**BASE, "dragons": 2})
        self.assertEqual(got["c:a"]["vd"], sm.vocabulary()[1])

    def test_a_book_without_new_tags_counts_as_done(self):
        # Act
        got = self.merge({"id": "c:a", "tags": {}}, {"c:a": {"id": "c:a", "tags": dict(BASE), "vd": "old"}}, add=True)
        # Assert
        self.assertEqual((got["c:a"]["tags"], got["c:a"]["vd"]), (BASE, sm.vocabulary()[1]))

    def test_new_tags_do_not_count_into_the_limits(self):
        # Arrange
        tags, _ = sm.vocabulary()
        scored = [t for t in tags if t not in sm.UNSCORED]
        full = {t: 1 for t in scored[:sm.MAX_TAGS]}
        # Act / Assert
        self.assertIn("c:a", self.merge({"id": "c:a", "tags": {**full, "dragons": 1}}, {}, add=False))
        self.assertEqual(self.merge({"id": "c:a", "tags": {**full, scored[sm.MAX_TAGS]: 1}}, {}, add=False), {})
        self.assertEqual(self.merge({"id": "c:a", "tags": {"space": 3, "dragons": 1, "ghosts": 1, "gothic": 1}}, {}, add=False), {})

    def test_a_list_tag_is_never_stored(self):
        # Arrange
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sm, "PROFILES", str(Path(tmp) / "profiles.jsonl")):
            # Act
            sm.save_profiles({"c:a": {"id": "c:a", "tags": {**BASE, "since-renamed": 1, "classic": 3}, "vd": "x"}})
            # Assert
            self.assertEqual(sm.load_profiles(), {"c:a": {"id": "c:a", "tags": {**BASE, "since-renamed": 1}, "vd": "x"}})

    def test_an_agent_never_sees_the_readers_notes(self):
        # Act / Assert
        self.assertEqual(sm.batch_line({"id": "r:x", "title": "X", "notes": "Loved it"}), {"id": "r:x", "title": "X"})
        self.assertEqual(sm.batch_line({"id": "c:x", "title": "X", "notes": "Summary"}), {"id": "c:x", "title": "X", "notes": "Summary"})


class Scores(unittest.TestCase):
    def test_an_unscored_tag_changes_no_score(self):
        # Arrange
        markers = {"up": {"id": "up", "kind": "graded", "prior": 5}, "down": {"id": "down", "kind": "graded", "prior": -5}}
        marks = {f"c:{n}": {"m": {"up": n % 3 + 1, "down": (n + 1) % 3 + 1}} for n in range(9)}
        rows = [{"id": f"c:{n}", "score": 40 + 6 * n} for n in range(9)]
        plain = {f"c:{n}": {"tags": {"space": n % 3 + 1, "love": 1}} for n in range(9)}
        more = {i: {"tags": {**p["tags"], "dragons": 3, "suicide": 2, "third-person": 1}} if i > "c:4" else p for i, p in plain.items()}

        def scores(profiles):
            with mock.patch.object(taste, "vocabulary", lambda: (markers, "")), mock.patch.object(taste, "load_taste", lambda: marks), \
                    mock.patch.object(taste, "load_reviews", lambda: {"reviews": {}}), \
                    mock.patch.object(sm.readlog, "rows", lambda: rows), mock.patch.object(sm, "load_profiles", lambda: profiles):
                predict = taste.predictor()
                return [predict(marks[i]["m"], profiles[i]["tags"]) for i in marks]
        # Act / Assert
        self.assertEqual(scores(more), scores(plain))


if __name__ == "__main__":
    unittest.main()
