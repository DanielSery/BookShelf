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
