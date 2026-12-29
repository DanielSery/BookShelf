"""The owner's reviews, reading plan and hidden topics in their account, for the tools on this computer.

Signing in happens once, in the browser. The session and a private copy of the data live in ~/.bookshelf
(or BOOKSHELF_HOME), outside the repository: session.json, reviews.json in the shape of book-reviews.json,
plan.json, hidden.json, and backup/ with the files `import` read. tools/readlog.py reads the copy.

    python tools/account.py login
    python tools/account.py import   # the repository's reviews, books being read and vetoed topics to the account
    python tools/account.py check    # compare the two, field by field
    python tools/account.py pull     # renew the private copy
    python tools/account.py logout
"""
import argparse
import base64
import functools
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

ROOT = Path(__file__).resolve().parent.parent
REVIEWS, READING, MARKERS, CACHE = "book-reviews.json", "book-reading.json", "book-markers.json", "book-cache.json"
PORT = 47823
LOGIN_WAIT, TIMEOUT, COPY_AGE, PAGE = 600, 20, 3600, 1000
CONSENT = "consent:"
LOGIN = "python tools/account.py login"
REVIEW = {"title": "", "author": "", "score": None, "logged": None, "notes": "", "at": None, "helped": [], "hurt": [],
          "removed": [], "added": {}, "withdrawn": False}


class AccountError(Exception):
    """Its message is ready to show and never holds a key or a token."""


class SignedOut(AccountError):
    pass


class Refused(AccountError):
    def __init__(self, status, code, message):
        super().__init__(f"The server refused the request ({status}{f', {code}' if code else ''}): {message}")
        self.status = status


def home():
    path = Path(os.environ.get("BOOKSHELF_HOME") or Path.home() / ".bookshelf").expanduser()
    if not path.is_absolute() or path.resolve().is_relative_to(ROOT):
        raise AccountError("BOOKSHELF_HOME must be a full path outside the repository.")
    return path


@functools.cache
def config():
    text = (ROOT / "config.js").read_text(encoding="utf-8")
    return tuple(re.search(rf"const {name} = '([^']+)'", text).group(1) for name in ("SUPABASE_URL", "SUPABASE_KEY"))


def _read(name):
    try:
        return json.loads((home() / name).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def _own_user_only(path):
    # On Windows the mode of a file only sets read-only; who may read it is in its access list.
    if os.name == "nt":
        user = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"], check=True, capture_output=True)
    else:
        os.chmod(path, 0o600)


def _write(name, data, secret=False):
    home().mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=home(), prefix=name + ".")
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as f:
            if secret:
                _own_user_only(tmp)
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, home() / name)
    except BaseException:
        os.unlink(tmp)
        raise


def _send(method, path, body=None, token=None, prefer=None):
    url, key = config()
    headers = {"apikey": key, "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if prefer:
        headers["Prefer"] = prefer
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url + path, data, headers, method=method), timeout=TIMEOUT) as r:
            text = r.read()
            return json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        with e:
            try:
                error = json.loads(e.read())
            except (OSError, ValueError):
                error = None
        error = error if isinstance(error, dict) else {}
        raise Refused(e.code, error.get("error_code") or error.get("code"),
                      error.get("message") or error.get("msg") or "no reason given") from None
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise AccountError(f"The server did not answer ({type(getattr(e, 'reason', e)).__name__}).") from None


def _session():
    session = _read("session.json")
    if not session:
        raise SignedOut(f"You are not signed in. Run: {LOGIN}")
    return session


def _keep_session(answer):
    session = {"access_token": answer["access_token"], "refresh_token": answer["refresh_token"],
               "expires_at": time.time() + answer["expires_in"],
               "user": {"id": answer["user"]["id"], "email": answer["user"].get("email")}}
    _write("session.json", session, secret=True)
    return session


def _renew(session):
    try:
        return _keep_session(_send("POST", "/auth/v1/token?grant_type=refresh_token",
                                   {"refresh_token": session["refresh_token"]}))
    except Refused as e:
        if e.status == 429 or e.status >= 500:
            raise
        # A refresh token works once, so another tool may have renewed the session just now.
        now = _session()
        if now["refresh_token"] != session["refresh_token"]:
            return now
        raise SignedOut(f"The sign-in has expired. Run: {LOGIN}") from None


def _api(method, path, body=None, prefer=None):
    session = _session()
    if session["expires_at"] < time.time() + 60:
        session = _renew(session)
    try:
        return _send(method, path, body, session["access_token"], prefer)
    except Refused as e:
        if e.status != 401:
            raise
    return _send(method, path, body, _renew(session)["access_token"], prefer)


def _wait_for_code(url):
    answer = {}

    class Handler(BaseHTTPRequestHandler):
        # Browsers open spare connections and send nothing on them.
        timeout = 5

        def do_GET(self):
            address = urlsplit(self.path)
            query = parse_qs(address.query)
            if address.path != "/" or not ("code" in query or "error" in query):
                self.send_error(404)
                return
            answer.update({k: v[0] for k, v in query.items()})
            text = "Signed in. You can close this page." if "code" in query else "The sign-in did not work."
            body = f"<!doctype html><meta charset=utf-8><title>Book shelf</title><p>{text}</p>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            """Silent: the request line holds the sign-in code."""

    class Server(HTTPServer):
        # On Windows, address reuse would let a second login take the same port unnoticed.
        allow_reuse_address = os.name != "nt"
        timeout = 1

    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        raise AccountError(f"Port {PORT} is taken; is another login still waiting?") from None
    with server:
        print(f"Sign in with Google in the browser. If no window opens, open this address:\n{url}", flush=True)
        webbrowser.open(url)
        end = time.monotonic() + LOGIN_WAIT
        while not answer and time.monotonic() < end:
            server.handle_request()
    if "code" not in answer:
        raise AccountError(f"The sign-in did not work: {answer.get('error_description') or answer['error']}" if answer
                           else "Nobody signed in within ten minutes.")
    return answer["code"]


def login():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    code = _wait_for_code(config()[0] + "/auth/v1/authorize?" + urlencode({
        "provider": "google", "redirect_to": f"http://127.0.0.1:{PORT}/", "code_challenge": challenge,
        "code_challenge_method": "s256", "prompt": "select_account"}))
    session = _keep_session(_send("POST", "/auth/v1/token?grant_type=pkce", {"auth_code": code, "code_verifier": verifier}))
    print(f"Signed in as {session['user']['email']}.")


def logout():
    try:
        _api("POST", "/auth/v1/logout?scope=local")
    except SignedOut:
        pass
    except Refused as e:
        if e.status not in (401, 403, 404):
            raise
    (home() / "session.json").unlink(missing_ok=True)
    print("Signed out. The private copy stays.")


def _table(name, user):
    rows = []
    while page := _api("GET", f"/rest/v1/{name}?select=*&user_id=eq.{user}&order=book_id&limit={PAGE}&offset={len(rows)}"):
        rows += page
    return {r.pop("book_id"): r for r in rows}


def _fetch():
    user = _session()["user"]["id"]
    profile = _api("GET", f"/rest/v1/profiles?select=hidden_topics&user_id=eq.{user}")
    return {"user": user, "hidden": profile[0]["hidden_topics"] if profile else [],
            "reviews": _table("reviews", user), "plan": _table("plan", user)}


def _topics(hidden):
    return [t for t in hidden if not t.startswith(CONSENT)]


def _entry(row):
    """A row of the account in the shape of book-reviews.json."""
    e = {k: row[k] for k in REVIEW}
    e["added"] = dict(sorted(e["added"].items()))
    return {k: v for k, v in e.items() if v or k not in ("logged", "at", "withdrawn")}


def _review_row(book, entry):
    if extra := set(entry) - set(REVIEW):
        raise AccountError(f"{book}: the account has no place for {', '.join(sorted(extra))}.")
    row = {k: entry.get(k) or empty for k, empty in REVIEW.items()}
    return {**row, "logged": None if entry.get("logged") is None else str(entry["logged"])}


# Both sides as {(table, book id): fields}, so that import and check compare the same things.

def _in_repository():
    def load(name):
        try:
            return json.loads((ROOT / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise AccountError(f"{name} is not in the repository, so there is nothing to compare or import.") from None

    out = {("reviews", k): _review_row(k, e) for k, e in load(REVIEWS)["reviews"].items()}
    shelf = {b["key"] for b in load(CACHE)["books"]}
    for name, book in load(READING)["reading"].items():
        if book["key"] not in shelf:
            raise AccountError(f"{READING}: {name} has the key {book['key']}, which is not on the shelf.")
        if not book.get("started"):
            raise AccountError(f"{READING}: {name} has no day it was started.")
        out["plan", "c:" + book["key"]] = {"state": "reading", "started": book["started"]}
    if topics := [m["id"] for m in load(MARKERS)["markers"] if m["kind"] == "veto"]:
        out["hidden", ""] = {"topics": sorted(topics)}
    return out


def _in_account(data):
    out = {("reviews", k): {f: r[f] for f in REVIEW} for k, r in data["reviews"].items()}
    for k, r in data["plan"].items():
        day = datetime.fromisoformat(r["added_at"]).astimezone(timezone.utc).date().isoformat()
        out["plan", k] = {"state": r["state"], "started": day}
    # A list with only a consent was emptied by its reader, which is not the same as never filled.
    if data["hidden"]:
        out["hidden", ""] = {"topics": sorted(_topics(data["hidden"]))}
    return out


def _name(key):
    return key[1] or "hidden topics"


def _show_difference(key, mine, theirs):
    print(f"\n{_name(key)} differs:")
    for f in mine:
        if mine[f] != theirs[f]:
            print(f"  {f}\n    repository: {json.dumps(mine[f], ensure_ascii=False)}"
                  f"\n    account:    {json.dumps(theirs[f], ensure_ascii=False)}")


def _ask(question, yes, no):
    while True:
        try:
            answer = input(question).strip().lower()
        except EOFError:
            raise AccountError("No answer, so nothing was sent.") from None
        if answer and (yes.startswith(answer) or no.startswith(answer)):
            return yes.startswith(answer)


def _backup():
    folder = home() / "backup"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in (REVIEWS, READING, MARKERS):
        source, copy = ROOT / name, folder / name
        if copy.exists():
            if copy.read_bytes() == source.read_bytes():
                continue
            copy.rename(copy.with_stem(f"{copy.stem}.{time.strftime('%Y%m%d-%H%M%S')}"))
        shutil.copyfile(source, copy)


def _store(table, on, rows, replace):
    if rows:
        _api("POST", f"/rest/v1/{table}" + (f"?on_conflict={on}" if replace else ""), rows,
             "return=minimal" + (",resolution=merge-duplicates" if replace else ""))


def import_():
    mine = _in_repository()
    _backup()
    data = _fetch()
    theirs = _in_account(data)
    new, replaced, kept, asked = [], [], [], False
    for k in mine:
        if k not in theirs:
            # Once the account holds reviews, a missing row may be one its reader deleted there.
            send = True
            if data["reviews"]:
                asked = True
                print(f"\n{_name(k)} is only in the repository: {json.dumps(mine[k], ensure_ascii=False)}")
                send = _ask("It is new, or was deleted in the account. (s)end it or (l)eave it out? ", "send", "leave")
            (new if send else kept).append(k)
        elif mine[k] != theirs[k]:
            asked = True
            _show_difference(k, mine[k], theirs[k])
            stays = _ask("Which one stays, (r)epository or (a)ccount? ", "repository", "account")
            (replaced if stays else kept).append(k)
    if asked and _fetch() != data:
        raise AccountError("The account changed while you were answering, so nothing was sent. Run import again.")

    user, plan = data["user"], data["plan"]
    last = max((r["position"] for r in plan.values()), default=0)
    for keys, replace in ((new, False), (replaced, True)):
        rows = {"reviews": [], "plan": []}
        for table, book in keys:
            fields = mine[table, book]
            if table == "plan":
                last += 1
                fields = {"state": fields["state"], "added_at": fields["started"] + "T00:00:00+00:00",
                          "position": plan[book]["position"] if replace else last}
            if table != "hidden":
                rows[table].append({"user_id": user, "book_id": book, **fields})
        for table in rows:
            _store(table, "user_id,book_id", rows[table], replace)
        if ("hidden", "") in keys:
            consent = [t for t in data["hidden"] if t.startswith(CONSENT)]
            _store("profiles", "user_id", [{"user_id": user, "hidden_topics": consent + mine["hidden", ""]["topics"]}], True)
    print(f"{len(new)} sent, {len(replaced)} replaced, {len(kept)} left as in the account, "
          f"{len(mine) - len(new) - len(replaced) - len(kept)} were equal already.")


def check():
    mine, data = _in_repository(), _fetch()
    theirs = _in_account(data)
    # What the reader only wants to read has no counterpart in the repository.
    theirs = {k: v for k, v in theirs.items() if k in mine or k[0] != "plan" or v["state"] == "reading"}
    for table, what in (("reviews", "reviews"), ("plan", "books being read")):
        keys = [k for k in mine if k[0] == table]
        print(f"{what}: {sum(mine[k] == theirs.get(k) for k in keys)} of {len(keys)} equal")
    here, there = (set(side.get(("hidden", ""), {"topics": []})["topics"]) for side in (mine, theirs))
    print(f"hidden topics: {len(here & there)} of {len(here)} equal")
    wrong = 0
    for k in [*mine, *(k for k in theirs if k not in mine)]:
        if k not in theirs or k not in mine:
            print(f"\n{_name(k)} is only in the {'repository' if k in mine else 'account'}")
        elif mine[k] != theirs[k]:
            _show_difference(k, mine[k], theirs[k])
        else:
            continue
        wrong += 1
    if wrong:
        raise AccountError(f"\nDifferences: {wrong}.")


def pull():
    """Renews the private copy."""
    data = _fetch()
    if not data["reviews"]:
        raise AccountError("This account has no reviews. Is it the right one?")
    # The account keeps no order. Old reads carry no day, so this is the log order as far as it is known.
    books = sorted(data["reviews"], key=lambda k: (data["reviews"][k]["at"] or "", k))
    _write("plan.json", {k: {f: r[f] for f in ("state", "position", "due", "added_at")} for k, r in data["plan"].items()})
    _write("hidden.json", _topics(data["hidden"]))
    # Last, as its time says how old the whole copy is.
    _write("reviews.json", {
        "_readme": "A private copy of the reviews in the owner's account, in the shape of book-reviews.json. "
                   "Written by tools/account.py; a change made here is lost.",
        "schema": 1, "account": data["user"], "pulled": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reviews": {k: _entry(data["reviews"][k]) for k in books}})
    return len(books)


@functools.cache
def _renew_copy():
    """Once per run, so that one run sees one state and warns once."""
    old, session = _read("reviews.json"), _read("session.json")
    if old and session and old["account"] != session["user"]["id"]:
        old = None
    pulled = datetime.fromisoformat(old["pulled"]) if old else None
    if old and 0 <= (datetime.now(timezone.utc) - pulled).total_seconds() < COPY_AGE:
        return
    try:
        pull()
    except AccountError as e:
        if not old:
            raise AccountError(f"There is no copy of your reviews on this computer. {e}") from None
        print(f"Warning: using the copy of your reviews from {pulled.astimezone():%Y-%m-%d %H:%M}. {e}", file=sys.stderr)


def copy(name):
    """reviews.json, plan.json or hidden.json of the private copy, renewed first when it is over an hour old."""
    _renew_copy()
    return _read(name)


def save_ticks(changes):
    """Writes {book id: {helped, hurt, added}} to the account and returns the ids it has no review for."""
    user, missing, saved = _session()["user"]["id"], [], {}
    try:
        for book, fields in changes.items():
            # Only these three fields: the copy they were worked out from may be older than the rest of the review.
            ticks = {f: fields[f] for f in ("helped", "hurt", "added")}
            if _api("PATCH", f"/rest/v1/reviews?user_id=eq.{user}&book_id=eq.{quote(book, safe='')}&select=book_id",
                    ticks, "return=representation"):
                saved[book] = ticks
            else:
                missing.append(book)
    finally:
        # The copy passes for fresh up to an hour, so it must have the ticks even when the pull below fails.
        if saved and (old := _read("reviews.json")):
            for book in saved.keys() & old["reviews"].keys():
                old["reviews"][book].update(saved[book])
            _write("reviews.json", old)
    try:
        pull()
    except AccountError as e:
        print(f"Warning: the ticks are saved, but the private copy could not be renewed. {e}", file=sys.stderr)
    return missing


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["login", "import", "check", "pull", "logout"])
    command = ap.parse_args().command
    try:
        if command == "pull":
            print(f"{pull()} reviews in {home()}")
        else:
            {"login": login, "import": import_, "check": check, "logout": logout}[command]()
    except AccountError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
