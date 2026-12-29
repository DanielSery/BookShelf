create table public.profiles (
  user_id uuid primary key references auth.users (id) on delete cascade,
  library text check (char_length(library) between 1 and 50),
  hidden_topics text[] not null default '{}' check (octet_length(hidden_topics::text) <= 4000),
  created_at timestamptz not null default now()
);

create table public.reviews (
  user_id uuid not null references auth.users (id) on delete cascade,
  book_id text not null check (book_id ~ '^[cr]:.' and char_length(book_id) <= 200),
  score text check (score in ('endorse', 'recommend', 'neutral', 'discourage', 'oppose')),
  logged text check (char_length(logged) <= 10),
  title text not null default '' check (char_length(title) <= 300),
  author text not null default '' check (char_length(author) <= 300),
  notes text not null default '' check (char_length(notes) <= 4000),
  helped text[] not null default '{}' check (octet_length(helped::text) <= 1500),
  hurt text[] not null default '{}' check (octet_length(hurt::text) <= 1500),
  added jsonb not null default '{}' check (jsonb_typeof(added) = 'object' and octet_length(added::text) <= 1500),
  removed text[] not null default '{}' check (octet_length(removed::text) <= 1500),
  at date,
  withdrawn boolean not null default false,
  primary key (user_id, book_id)
);

create table public.plan (
  user_id uuid not null references auth.users (id) on delete cascade,
  book_id text not null check (book_id ~ '^[cr]:.' and char_length(book_id) <= 200),
  state text not null check (state in ('want', 'reading')),
  position double precision not null,
  due date,
  added_at timestamptz not null default now(),
  primary key (user_id, book_id)
);

-- Without a cap on rows, the length limits alone would not stop one account from filling the database.
create function public.enforce_row_cap() returns trigger
language plpgsql
set search_path = ''
as $$
declare
  cap constant bigint := tg_argv[0];
  reader uuid;
  held bigint;
begin
  for reader in select distinct user_id from inserted order by user_id loop
    -- Parallel inserts do not see each other's uncommitted rows, so they must count one after another.
    perform pg_advisory_xact_lock(hashtextextended(reader::text, tg_relid::bigint));
    execute format('select count(*) from %I.%I where user_id = $1', tg_table_schema, tg_table_name)
      into held using reader;
    if held > cap then
      raise exception 'A reader can keep at most % rows in %', cap, tg_table_name using errcode = 'check_violation';
    end if;
  end loop;
  return null;
end;
$$;

create trigger reviews_row_cap after insert on public.reviews
  referencing new table as inserted
  for each statement execute function public.enforce_row_cap('5000');

create trigger plan_row_cap after insert on public.plan
  referencing new table as inserted
  for each statement execute function public.enforce_row_cap('2000');

alter table public.profiles enable row level security;
alter table public.reviews enable row level security;
alter table public.plan enable row level security;

create policy "Readers reach only their own profile" on public.profiles
  for all to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

create policy "Readers reach only their own reviews" on public.reviews
  for all to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

create policy "Readers reach only their own plan" on public.plan
  for all to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

create function public.delete_account() returns void
language sql
security definer
set search_path = ''
as $$
  delete from auth.users where id = auth.uid();
$$;

-- Older Supabase projects grant everything in public to anon and authenticated by default, newer ones nothing.
revoke all on public.profiles, public.reviews, public.plan from public, anon, authenticated;
grant select, insert, update, delete on public.profiles, public.reviews, public.plan to authenticated;
revoke all on function public.delete_account(), public.enforce_row_cap() from public, anon, authenticated;
grant execute on function public.delete_account() to authenticated;
