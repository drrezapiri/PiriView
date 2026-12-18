-- account identity only. No imaging or Batch data is stored here.
create table public.profiles (
    id uuid primary key references auth.users(id) on delete cascade,
    username text not null,
    username_normalized text generated always as (lower(btrim(username))) stored,
    display_name text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint profile_username_valid check (
        length(btrim(username)) between 1 and 64
        and username = btrim(username)
        and position('@' in username) = 0
        and username !~ '[[:cntrl:]]'
    ),
    constraint profile_display_name_valid check (
        length(btrim(display_name)) between 1 and 128
        and display_name !~ '[[:cntrl:]]'
    )
);

create unique index profiles_username_normalized_unique
    on public.profiles (username_normalized);

-- The server uses the database's own normalization rule for login lookup.
-- It is deliberately unavailable to clients, including authenticated users.
create function public.find_login_user(candidate text)
returns uuid language sql stable security definer set search_path = ''
as $$
    select id from public.profiles
    where username_normalized = lower(btrim(candidate))
    limit 1;
$$;
revoke all on function public.find_login_user(text) from public, anon, authenticated;
grant execute on function public.find_login_user(text) to service_role;

alter table public.profiles enable row level security;
create policy "Read own profile" on public.profiles
    for select to authenticated using ((select auth.uid()) = id);
create policy "Complete own pre-migration profile" on public.profiles
    for insert to authenticated with check ((select auth.uid()) = id);
revoke all on public.profiles from public, anon;
grant select, insert on public.profiles to authenticated;

create function public.create_account_profile()
returns trigger language plpgsql security definer set search_path = ''
as $$
begin
    insert into public.profiles (id, username, display_name)
    values (new.id, btrim(new.raw_user_meta_data->>'username'),
            btrim(new.raw_user_meta_data->>'display_name'));
    return new;
end;
$$;

revoke all on function public.create_account_profile() from public, anon, authenticated;
create trigger create_account_profile_on_signup
    after insert on auth.users for each row execute function public.create_account_profile();
