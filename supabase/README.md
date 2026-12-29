# Database for reader accounts

A Supabase project keeps each reader's settings (`profiles`), ratings (`reviews`) and reading plan (`plan`).
Every reader reaches only their own rows; a visitor who is not signed in reaches nothing.

## Keys

No secret goes into this repository: not the secret key (`sb_secret_…`), not the older `service_role` key, not the
database password. The first two bypass every rule in the migration. The page uses only the publishable key
(`sb_publishable_…`), which is made to be public.

## Apply the migration

Once per project, on a database without these tables:

1. In the Supabase dashboard open the project, then **SQL Editor**, and start a new query.
2. Paste the whole of `migrations/0001_reader_data.sql` and run it. If a statement fails, stop and look at the error
   before running it again.
3. Check that the tables `profiles`, `reviews` and `plan` exist and that each has row-level security on.

A migration that has been applied is never edited; a change is a new file, `0002_….sql`.

## Google sign-in

As set up on 2026-12-29. The client secret is only at Google and in Supabase.

1. **Google Cloud console, Google Auth Platform**: one OAuth client of the type *Web application*. Its authorized redirect
   address is Supabase's, `https://czkliztxaeyvxhaadwky.supabase.co/auth/v1/callback`, never the page's. While the app is
   in testing, only the test users listed there can sign in.
2. **Supabase, Authentication, Providers, Google**: on, with the client's ID and secret.
3. **Supabase, Authentication, URL Configuration**: the Site URL is `https://danielsery.github.io/BookShelf/`. A sign-in may
   return anywhere on that host. For the page run on this computer, `http://localhost:8777/` and what is under it is allowed
   too. An address that is not allowed gets no error: the sign-in ends on the Site URL instead.

The tools return to `http://127.0.0.1:47823/`. Supabase accepts every port of 127.0.0.1 without an entry.

## Tools

`tools/account.py` reads and writes the owner's account from their computer, with the Python standard library only. It signs in
as the owner, so the same row-level security holds, and uses the publishable key from `config.js`.

| Command | What it does |
| --- | --- |
| `python tools/account.py login` | Signs in with Google in the browser, once |
| `python tools/account.py import` | Sends `book-reviews.json`, the books of `book-reading.json` and the veto markers of `book-markers.json`. Asks about each row that differs, and once the account holds reviews also about each row missing there, as it may have been deleted. Deletes nothing and can run again |
| `python tools/account.py check` | Compares every field with the account; any difference is an error |
| `python tools/account.py pull` | Renews the private copy |
| `python tools/account.py logout` | Ends the session on the server and deletes it here; the private copy stays |

The session and the private copy are in `.bookshelf` in the user's home folder, or in `BOOKSHELF_HOME`, a full path; never in the
repository. `session.json` gives access to the account, so only its own user can read it.

| File | Content |
| --- | --- |
| `reviews.json` | The reviews, in the shape of `book-reviews.json` |
| `plan.json` | The reading plan by book id |
| `hidden.json` | The hidden topics, without the `consent:` entries, which belong to the page |
| `backup/` | The files `import` read, each version. The `progress` and `notes` of `book-reading.json` are only here |

The other tools read reviews through `tools/readlog.py`. Its `SOURCE` says from where: `'repository'` until accounts open,
then `'account'`, the private copy, renewed when it is over an hour old. Offline or signed out they use the old copy and
warn with its date; without any copy they stop.

## Limits

A save over a limit fails with error code `23514`, so the page should check first.

| What | Limit |
| --- | --- |
| `reviews` per reader | 5,000 |
| `plan` per reader | 2,000 |
| `notes` | 4,000 characters |
| `title`, `author` | 300 characters each |
| `book_id` | 200 characters, starting with `c:` or `r:` |
| `logged` | 10 characters |
| `library` | 50 characters |
| `helped`, `hurt`, `removed`, `added` | 1,500 bytes each |
| `hidden_topics` | 4,000 bytes |

`rpc('delete_account')` deletes the signed-in reader with all their rows. There is no way back.

## Test

The tests run the migration in PGlite, a Postgres inside Node, so they need no Supabase project:

    cd supabase
    npm ci
    npm test
