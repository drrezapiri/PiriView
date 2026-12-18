-- exact account lookup for a signed-in project Administrator.
-- The desktop app stores a service-scoped UUID and username in its local Batch
-- catalogue. This function never receives project or clinical information.
create function public.resolve_team_account(candidate text)
returns table (user_id uuid, username text, display_name text)
language sql stable security definer set search_path = ''
as $$
    select p.id, p.username, p.display_name
    from public.profiles as p
    join auth.users as u on u.id = p.id
    where (select auth.uid()) is not null
      and u.email_confirmed_at is not null
      and candidate is not null
      and length(btrim(candidate)) between 1 and 254
      and candidate !~ '[[:cntrl:]]'
      and (
          (position('@' in candidate) > 0 and lower(u.email) = lower(btrim(candidate)))
          or
          (position('@' in candidate) = 0 and p.username_normalized = lower(btrim(candidate)))
      )
    limit 1;
$$;

revoke all on function public.resolve_team_account(text) from public, anon, authenticated;
grant execute on function public.resolve_team_account(text) to authenticated;
