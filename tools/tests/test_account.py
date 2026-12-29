"""python -m unittest discover -s tools/tests"""
import base64
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import account  # noqa: E402
import readlog  # noqa: E402

USER, KEY = "user-1", "public-key"
DEFAULTS = {"profiles": {"library": None, "hidden_topics": []}, "reviews": dict(account.REVIEW), "plan": {"due": None}}

REVIEWS = {
    "r:dune": {"title": "Dune", "author": "Frank Herbert", "score": "endorse", "logged": "9.5", "notes": "Písek a „koření“",
               "helped": ["big-idea"], "hurt": [], "added": {"zeal": 1, "big-idea": 3}},
    "r:rur": {"title": "R.U.R.", "author": "Karel Čapek", "score": None, "withdrawn": True, "notes": "", "helped": [],
              "hurt": [], "added": {}},
    "c:half-a-king": {"title": "Půl krále", "author": "Joe Abercrombie", "score": "recommend", "notes": "",
                      "at": "2026-12-27", "helped": [], "hurt": [], "removed": ["slow"], "added": {}},
}
READING = {"451-stupnu": {"key": "fahrenheit-451", "title": "451", "started": "2026-09-03", "progress": "", "notes": ""}}
MARKERS = [{"id": "sad-end", "kind": "veto"}, {"id": "ghosts", "kind": "veto"}, {"id": "big-idea", "kind": "graded"}]


class FakeSupabase:
    def __init__(self):
        self.tables = {"profiles": {}, "reviews": {}, "plan": {}}
        self.access, self.refresh, self.issued, self.challenge = set(), set(), 0, None
        self.writes, self.requests, self.max_rows, self.down = [], 0, 1000, False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.requests += 1
                if fake.down:
                    self.close_connection = True
                    return
                status, answer = fake.answer(self.command, urlsplit(self.path), self.headers, json.loads(body or b"null"))
                data = b"" if answer is None else json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = handle_any

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def new_session(self):
        self.issued += 1
        access, refresh = f"access-secret-{self.issued}", f"refresh-secret-{self.issued}"
        self.access.add(access), self.refresh.add(refresh)
        return {"access_token": access, "refresh_token": refresh, "expires_in": 3600,
                "user": {"id": USER, "email": "reader@example.com"}}

    def answer(self, method, address, headers, body):
        query = {k: v[0] for k, v in parse_qs(address.query).items()}
        token = (headers.get("Authorization") or "").removeprefix("Bearer ")
        if headers.get("apikey") != KEY:
            return 401, {"message": "Invalid API key"}
        if address.path == "/auth/v1/token":
            if query["grant_type"] == "pkce":
                digest = base64.urlsafe_b64encode(hashlib.sha256(body["code_verifier"].encode()).digest()).rstrip(b"=")
                good = body["auth_code"] == "the-code" and digest.decode() == self.challenge
            else:
                good = body["refresh_token"] in self.refresh
                self.refresh.discard(body["refresh_token"])
            return (200, self.new_session()) if good else (400, {"error_code": "refresh_token_not_found", "msg": "Invalid"})
        if token not in self.access:
            return 401, {"code": "PGRST303", "message": "JWT expired"}
        if address.path == "/auth/v1/logout":
            self.access.discard(token), self.refresh.clear()
            return 204, None
        return self.table(method, address.path.rsplit("/", 1)[1], query, headers.get("Prefer") or "", body)

    def table(self, method, name, query, prefer, body):
        rows = self.tables[name]
        if method == "GET":
            found = [r for _, r in sorted(rows.items()) if r["user_id"] == query["user_id"].removeprefix("eq.")]
            start = int(query.get("offset", 0))
            return 200, found[start:start + min(int(query.get("limit", 1000)), self.max_rows)]
        self.writes.append((method, name, body))
        if method == "PATCH":
            row = rows.get(query["book_id"].removeprefix("eq."))
            if row:
                row.update(body)
            return 200, [{"book_id": row["book_id"]}] if row else []
        keys = [r.get("book_id", r["user_id"]) for r in body]
        if "merge-duplicates" not in prefer and any(k in rows for k in keys):
            return 409, {"code": "23505", "message": "duplicate key value violates unique constraint"}
        for k, r in zip(keys, body):
            rows[k] = json.loads(json.dumps({**DEFAULTS[name], **rows.get(k, {}), **r}))
        return 201, None


class AccountTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        self.root, self.home = folder / "repo", folder / "home"
        self.root.mkdir()
        self.fake = FakeSupabase()
        self.addCleanup(self.fake.close)
        self.save(reviews=REVIEWS)
        self.put("book-reading.json", {"reading": READING})
        self.put("book-markers.json", {"markers": MARKERS})
        self.put("book-cache.json", {"books": [{"key": "fahrenheit-451"}, {"key": "half-a-king"}]})
        for patch in (mock.patch.dict(os.environ, BOOKSHELF_HOME=str(self.home)), mock.patch.object(account, "ROOT", self.root),
                      mock.patch.object(account, "config", lambda: (self.fake.url, KEY))):
            patch.start()
            self.addCleanup(patch.stop)
        account._renew_copy.cache_clear()
        self.addCleanup(account._renew_copy.cache_clear)

    def put(self, name, data):
        (self.root / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def save(self, reviews):
        self.put("book-reviews.json", {"schema": 1, "reviews": reviews})

    def sign_in(self):
        account._keep_session(self.fake.new_session())

    def run_quietly(self, fn, *answers):
        """The printed text, with `answers` typed at the questions."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("builtins.input", side_effect=[*answers, EOFError]):
            fn()
        return out.getvalue()

    def imported(self):
        self.sign_in()
        self.run_quietly(account.import_)

    def next_run(self):
        account._renew_copy.cache_clear()

    def age_copy(self, **age):
        copy = json.loads((self.home / "reviews.json").read_text(encoding="utf-8"))
        copy["pulled"] = (datetime.now(timezone.utc) - timedelta(**age)).isoformat()
        (self.home / "reviews.json").write_text(json.dumps(copy), encoding="utf-8")


class Import(AccountTest):
    def test_everything_arrives_and_check_agrees(self):
        self.imported()
        out = self.run_quietly(account.check)
        self.assertIn("reviews: 3 of 3 equal", out)
        self.assertIn("books being read: 1 of 1 equal", out)
        self.assertIn("hidden topics: 2 of 2 equal", out)
        plan = self.fake.tables["plan"]["c:fahrenheit-451"]
        self.assertEqual((plan["state"], plan["added_at"][:10]), ("reading", "2026-09-03"))

    def test_a_second_import_writes_nothing(self):
        self.imported()
        self.fake.writes.clear()
        out = self.run_quietly(account.import_)
        self.assertEqual(self.fake.writes, [])
        self.assertIn("0 sent, 0 replaced, 0 left", out)

    def test_a_row_deleted_in_the_account_comes_back_only_when_asked_for(self):
        self.imported()
        del self.fake.tables["reviews"]["r:rur"], self.fake.tables["plan"]["c:fahrenheit-451"]
        out = self.run_quietly(account.import_, "l", "s")
        self.assertIn("r:rur is only in the repository", out)
        self.assertNotIn("r:rur", self.fake.tables["reviews"])
        self.assertIn("c:fahrenheit-451", self.fake.tables["plan"])

    def test_a_row_changed_on_both_sides_is_asked_about(self):
        self.imported()
        for answer, notes in (("a", "in the account"), ("r", "in the repository")):
            with self.subTest(answer):
                self.fake.tables["reviews"]["r:dune"]["notes"] = "in the account"
                self.save({**REVIEWS, "r:dune": {**REVIEWS["r:dune"], "notes": "in the repository"}})
                out = self.run_quietly(account.import_, answer)
                self.assertIn("in the account", out)
                self.assertIn("in the repository", out)
                self.assertEqual(self.fake.tables["reviews"]["r:dune"]["notes"], notes)

    def test_without_an_answer_nothing_is_sent(self):
        self.imported()
        self.fake.tables["reviews"]["r:dune"]["score"] = "oppose"
        self.save({**REVIEWS, "r:new": REVIEWS["r:dune"]})
        with self.assertRaisesRegex(account.AccountError, "nothing was sent"):
            self.run_quietly(account.import_)
        self.assertNotIn("r:new", self.fake.tables["reviews"])

    def test_a_change_made_during_the_question_is_not_lost(self):
        self.imported()
        row = self.fake.tables["reviews"]["r:dune"]
        row["notes"] = "first"

        def answer(_):
            row["notes"] = "second"
            return "r"

        with mock.patch("builtins.input", answer), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(account.AccountError, "changed while"):
                account.import_()
        self.assertEqual(row["notes"], "second")

    def test_consent_stays_and_does_not_count(self):
        self.sign_in()
        self.fake.tables["profiles"][USER] = {"user_id": USER, "library": "X", "hidden_topics": ["consent:2026-12-29", "ghosts"]}
        self.run_quietly(account.import_, "r")
        self.assertEqual(self.fake.tables["profiles"][USER],
                         {"user_id": USER, "library": "X", "hidden_topics": ["consent:2026-12-29", "ghosts", "sad-end"]})
        self.run_quietly(account.check)

    def test_a_planned_book_being_read_keeps_its_place(self):
        self.sign_in()
        self.fake.tables["plan"]["c:fahrenheit-451"] = {
            "user_id": USER, "book_id": "c:fahrenheit-451", "state": "want", "position": 7.5, "due": "2027-01-10",
            "added_at": "2026-09-03T08:00:00+00:00"}
        self.run_quietly(account.import_, "r")
        row = self.fake.tables["plan"]["c:fahrenheit-451"]
        self.assertEqual((row["state"], row["position"], row["due"]), ("reading", 7.5, "2027-01-10"))

    def test_a_book_that_is_not_on_the_shelf_stops_it(self):
        self.put("book-reading.json", {"reading": {"x": {"key": "x", "started": "2026-09-03"}}})
        self.sign_in()
        with self.assertRaisesRegex(account.AccountError, "not on the shelf"):
            account.import_()
        self.assertEqual(self.fake.writes, [])

    def test_a_field_without_a_place_stops_it(self):
        self.save({"r:dune": {**REVIEWS["r:dune"], "mood": "sad"}})
        self.sign_in()
        with self.assertRaisesRegex(account.AccountError, "no place for mood"):
            account.import_()

    def test_the_originals_are_kept_in_every_version(self):
        self.imported()
        first = (self.root / "book-reviews.json").read_bytes()
        self.save({**REVIEWS, "r:new": REVIEWS["r:dune"]})
        self.run_quietly(account.import_, "s")
        copies = {p.read_bytes() for p in (self.home / "backup").glob("book-reviews*.json")}
        self.assertEqual(copies, {first, (self.root / "book-reviews.json").read_bytes()})


class Check(AccountTest):
    def test_any_difference_is_an_error(self):
        def change(table, key, **fields):
            return lambda: self.fake.tables[table][key].update(fields)

        for name, spoil in {
            "a field": change("reviews", "c:half-a-king", removed=[]),
            "a missing review": lambda: self.fake.tables["reviews"].pop("r:rur"),
            "a review only in the account": lambda: self.fake.tables["reviews"].update(
                {"r:x": {**account.REVIEW, "user_id": USER, "book_id": "r:x"}}),
            "the day a book was started": change("plan", "c:fahrenheit-451", added_at="2026-09-04T00:00:00+00:00"),
            "a topic": change("profiles", USER, hidden_topics=["ghosts"]),
        }.items():
            with self.subTest(name):
                for table in self.fake.tables.values():
                    table.clear()
                self.imported()
                spoil()
                with self.assertRaisesRegex(account.AccountError, "Differences: 1"):
                    self.run_quietly(account.check)

    def test_a_book_wanted_in_the_account_is_no_difference(self):
        self.imported()
        self.fake.tables["plan"]["c:x"] = {"user_id": USER, "book_id": "c:x", "state": "want", "position": 9, "due": None,
                                           "added_at": "2026-12-01T00:00:00+00:00"}
        self.run_quietly(account.check)


class Session(AccountTest):
    def expire(self, **changes):
        session = {**account._session(), "expires_at": time.time() - 1, **changes}
        account._write("session.json", session, secret=True)

    def test_an_expired_token_is_renewed(self):
        self.imported()
        self.expire()
        self.assertEqual(account.pull(), 3)
        self.assertEqual(account._session()["access_token"], "access-secret-2")

    def test_a_token_the_server_no_longer_takes_is_renewed(self):
        self.imported()
        self.fake.access.clear()
        self.assertEqual(account.pull(), 3)

    def test_an_expired_session_asks_for_a_new_sign_in(self):
        self.imported()
        self.expire()
        self.fake.refresh.clear()
        with self.assertRaisesRegex(account.SignedOut, "expired.*login") as caught:
            account.pull()
        self.assertNotIn("secret", str(caught.exception))

    def test_a_session_another_tool_has_just_renewed_is_used(self):
        self.imported()
        old = account._session()
        account._renew(old)
        self.assertEqual(account._renew(old)["access_token"], "access-secret-2")

    def test_only_its_user_can_read_the_session(self):
        self.sign_in()
        path = self.home / "session.json"
        if os.name == "nt":
            out = account.subprocess.run(["icacls", str(path)], capture_output=True, text=True).stdout
            self.assertEqual(out.count(":("), 1, out)
            self.assertIn(os.environ["USERNAME"] + ":(F)", out)
        else:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_the_private_folder_is_never_in_the_repository(self):
        for path in ("private", str(self.root), str(self.root / "private")):
            with self.subTest(path), mock.patch.dict(os.environ, BOOKSHELF_HOME=path):
                with self.assertRaisesRegex(account.AccountError, "outside the repository"):
                    account.home()
        with mock.patch.dict(os.environ, BOOKSHELF_HOME="~/shelf"):
            self.assertEqual(account.home(), Path.home() / "shelf")

    def test_logout_ends_the_session_on_the_server_too(self):
        self.imported()
        self.run_quietly(account.logout)
        self.assertEqual(self.fake.access, set())
        self.assertFalse((self.home / "session.json").exists())

    def test_logout_without_a_network_keeps_the_session_to_end_it_later(self):
        self.sign_in()
        with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as gone:
            nobody = f"http://127.0.0.1:{gone.server_port}"
        with mock.patch.object(account, "config", lambda: (nobody, KEY)):
            with self.assertRaisesRegex(account.AccountError, "did not answer"):
                account.logout()
        self.assertTrue((self.home / "session.json").exists())


class Login(AccountTest):
    def login(self, query):
        def browser(url):
            asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
            self.fake.challenge = asked["code_challenge"]

            def visit():
                for path in ("favicon.ico", query):
                    try:
                        urllib.request.urlopen(asked["redirect_to"] + path, timeout=5).close()
                    except urllib.error.HTTPError as e:
                        e.close()

            threading.Thread(target=visit, daemon=True).start()

        with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as free:
            port = free.server_port
        with mock.patch.object(account, "PORT", port), mock.patch.object(account.webbrowser, "open", browser):
            return self.run_quietly(account.login)

    def test_the_browser_brings_the_code(self):
        out = self.login("?code=the-code")
        self.assertIn("Signed in as reader@example.com", out)
        self.assertNotIn("secret", out)
        self.assertEqual(account._session()["user"]["id"], USER)

    def test_a_refusal_is_told(self):
        with self.assertRaisesRegex(account.AccountError, "did not work: denied"):
            self.login("?error=access_denied&error_description=denied")
        self.assertFalse((self.home / "session.json").exists())


class Copy(AccountTest):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(readlog, "SOURCE", "account")
        patch.start()
        self.addCleanup(patch.stop)

    def warning(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(len(readlog.rows(withdrawn=True)), 3)
        return err.getvalue()

    def test_the_log_is_the_same_as_from_the_repository(self):
        self.imported()
        with mock.patch.object(readlog, "SOURCE", "repository"), mock.patch.object(readlog, "MARKERS", self.root / "book-markers.json"):
            log, hidden = readlog.rows(self.root / "book-reviews.json", withdrawn=True), readlog.hidden()
        by_id = lambda rows: sorted(rows, key=lambda r: r["id"])
        self.assertEqual(by_id(readlog.rows(withdrawn=True)), by_id(log))
        self.assertEqual(sorted(readlog.hidden()), sorted(hidden))
        self.assertEqual(readlog.doc()["reviews"]["c:half-a-king"], REVIEWS["c:half-a-king"])
        self.assertEqual(list(readlog.doc()["reviews"]["r:dune"]["added"]), ["big-idea", "zeal"])

    def test_every_page_of_a_long_log_is_read(self):
        self.imported()
        self.fake.max_rows = 2
        self.assertEqual(len(readlog.rows(withdrawn=True)), 3)

    def test_a_fresh_copy_is_used_without_the_server(self):
        self.imported()
        readlog.rows()
        self.next_run()
        asked = self.fake.requests
        self.assertEqual(self.warning(), "")
        self.assertEqual(self.fake.requests, asked)

    def test_an_old_copy_is_renewed(self):
        self.imported()
        readlog.rows()
        self.age_copy(hours=2)
        self.next_run()
        self.fake.tables["reviews"]["r:dune"]["score"] = "oppose"
        self.fake.tables["reviews"]["r:dune"]["logged"] = None
        self.assertEqual({r["id"]: r["score"] for r in readlog.rows()}["r:dune"], 30)

    def test_an_old_copy_without_a_network_or_session_is_used_with_a_warning(self):
        self.imported()
        readlog.rows()
        self.age_copy(days=3)
        date = f"{datetime.now() - timedelta(days=3):%Y-%m-%d}"
        self.fake.down = True
        self.next_run()
        self.assertIn(date, self.warning())
        (self.home / "session.json").unlink()
        self.next_run()
        self.assertRegex(self.warning(), f"{date}.*not signed in")

    def test_a_missing_copy_is_an_error(self):
        with self.assertRaisesRegex(account.AccountError, "no copy.*not signed in"):
            readlog.rows()
        self.sign_in()
        self.fake.down = True
        for read in (readlog.rows, readlog.hidden, readlog.doc):
            with self.assertRaisesRegex(account.AccountError, "no copy.*did not answer"):
                read()

    def test_an_empty_account_is_an_error(self):
        self.sign_in()
        with self.assertRaisesRegex(account.AccountError, "no reviews"):
            readlog.rows()

    def test_the_copy_of_another_account_is_not_used(self):
        self.imported()
        readlog.rows()
        self.next_run()
        account._write("session.json", {**account._session(), "user": {"id": "user-2", "email": None}}, secret=True)
        with self.assertRaisesRegex(account.AccountError, "no reviews"):
            readlog.rows()

    def test_a_missing_repository_file_is_an_error_too(self):
        with mock.patch.object(readlog, "SOURCE", "repository"), self.assertRaises(FileNotFoundError):
            readlog.rows(self.root / "missing.json")


class MergeTicks(AccountTest):
    def merge(self):
        import taste
        ticks = self.root / "ticks.jsonl"
        ticks.write_text(json.dumps({"id": "r:dune", "helped": [], "hurt": ["big-idea"], "added": {"big-idea": 2}}), encoding="utf-8")
        with mock.patch.object(taste, "vocabulary", lambda: ({m["id"]: m for m in MARKERS}, "")), \
             mock.patch.object(taste.similarity, "shelf", lambda: [{"id": "r:dune"}]):
            return self.run_quietly(lambda: taste.merge_ticks(SimpleNamespace(files=[ticks])))

    def test_ticks_go_to_the_account_and_leave_the_rest_of_the_review(self):
        self.imported()
        with mock.patch.object(readlog, "SOURCE", "account"), mock.patch.object(readlog, "REVIEWS", self.root / "none.json"):
            readlog.rows()
            self.fake.tables["reviews"]["r:dune"]["notes"] = "typed on the phone"
            self.merge()
            row = self.fake.tables["reviews"]["r:dune"]
            self.assertEqual((row["hurt"], row["added"], row["notes"]), (["big-idea"], {"big-idea": 2}, "typed on the phone"))
            self.assertEqual(readlog.doc()["reviews"]["r:dune"]["hurt"], ["big-idea"])
        self.assertFalse((self.root / "none.json").exists())

    def test_the_copy_has_the_ticks_when_it_cannot_be_renewed(self):
        self.imported()
        err = io.StringIO()
        with mock.patch.object(readlog, "SOURCE", "account"), contextlib.redirect_stderr(err):
            readlog.rows()
            with mock.patch.object(account, "pull", side_effect=account.AccountError("The server did not answer.")):
                self.merge()
            self.next_run()
            self.assertEqual(readlog.doc()["reviews"]["r:dune"]["hurt"], ["big-idea"])
        self.assertIn("the ticks are saved", err.getvalue())

    def test_ticks_go_to_the_repository_file_while_it_is_the_source(self):
        path = self.root / "book-reviews.json"
        with mock.patch.object(readlog, "REVIEWS", path), mock.patch.object(readlog.doc, "__defaults__", (path,)):
            self.merge()
        saved = json.loads(path.read_text(encoding="utf-8"))["reviews"]
        self.assertEqual(saved["r:dune"]["hurt"], ["big-idea"])
        self.assertEqual(saved["r:rur"], REVIEWS["r:rur"])


if __name__ == "__main__":
    unittest.main()
