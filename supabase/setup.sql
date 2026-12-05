-- Run this once in Supabase: Dashboard -> SQL Editor -> New query -> paste -> Run.
--
-- One row per user. The whole expense book (expenses, budgets, income, recurring
-- rules, settings) is stored as JSON in the "data" column.

create table if not exists public.expense_data (
  user_id uuid primary key references auth.users (id) on delete cascade,
  data    jsonb not null default '{}'::jsonb
);

-- Row Level Security: the database itself makes sure users only touch their own row.
alter table public.expense_data enable row level security;

grant select, insert, update, delete on public.expense_data to authenticated;

create policy "Users can read their own data"
  on public.expense_data for select to authenticated
  using ((select auth.uid()) = user_id);

create policy "Users can create their own data"
  on public.expense_data for insert to authenticated
  with check ((select auth.uid()) = user_id);

create policy "Users can update their own data"
  on public.expense_data for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

create policy "Users can delete their own data"
  on public.expense_data for delete to authenticated
  using ((select auth.uid()) = user_id);
