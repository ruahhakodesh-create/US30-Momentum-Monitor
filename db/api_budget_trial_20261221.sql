-- HISTORICAL ONLY: superseded by db/api_budget_remaining.sql and db/api_budget_policy.sql. Do not apply to production.
-- One-off user-authorized trial on 2026-12-21 UTC; automatically expires at midnight UTC.
-- Lifetime cap 10 USD unchanged. Only on the trial date, limited additional research can resolve the verified-analysis backlog; normal caps resume automatically.
create or replace function public.monitor_api_remaining()
returns numeric language sql stable security invoker set search_path='' as $$
  select greatest(0, least(
    10 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls),
    (case when (now() at time zone 'UTC')::date=date '2026-12-21' then 2 else 1 end) - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls
           where created_at >= date_trunc('day',now() at time zone 'UTC') at time zone 'UTC')
  ));
$$;
revoke all on function public.monitor_api_remaining() from public,anon,authenticated;
grant execute on function public.monitor_api_remaining() to service_role;

-- UTC day, project-local estimated spend (including unresolved reservations).
-- Keep 70 cents of the daily allocation unavailable to non-analysis calls.
-- Within the remainder, protect decision/roster capacity and pace background
-- discovery so overnight noise cannot exhaust the whole day's research budget.
create or replace function public.monitor_api_stage_remaining(p_stage text,p_model text)
returns numeric language sql stable security invoker set search_path='' as $$
  with spend as (
    select
      coalesce(sum(coalesce(cost_usd,reserve_usd)),0) as daily,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where not (stage='analysis' and model='gpt-6.2-sol')),0) as nonanalysis,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where not (stage='analysis' and model='gpt-6.2-sol')
         and stage not in ('materiality_gate','fundamental_filter','roster','roster_format','verify_primary','verify_sec')),0) as routine,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where stage in ('classify','triage')),0) as discovery,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where stage like 'verify%' and stage not in ('verify_primary','verify_sec')),0) as verification,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where stage in ('verify_primary','verify_sec')),0) as direct_verification
    from public.api_calls
    where created_at >= date_trunc('day',now() at time zone 'UTC') at time zone 'UTC'
  ), caps as (
    select case when (now() at time zone 'UTC')::date=date '2026-12-21' then .635
                when extract(hour from now() at time zone 'UTC')<8 then .08
                when extract(hour from now() at time zone 'UTC')<13 then .14 else .20 end as routine,
           case when (now() at time zone 'UTC')::date=date '2026-12-21' then .545
                when extract(hour from now() at time zone 'UTC')<8 then .05
                when extract(hour from now() at time zone 'UTC')<13 then .10 else .15 end as verification
  )
  select greatest(0,least(
    public.monitor_api_remaining(),
    case when p_stage='analysis' and p_model='gpt-6.2-sol' then 1
      else least((case when (now() at time zone 'UTC')::date=date '2026-12-21' then .70 else .30 end)-spend.nonanalysis,
        case when p_stage in ('materiality_gate','fundamental_filter','roster','roster_format','verify_primary','verify_sec')
             then 1 else caps.routine-spend.routine end,
        case when p_stage in ('classify','triage') then (case when (now() at time zone 'UTC')::date=date '2026-12-21' then .085 else .065 end)-spend.discovery else 1 end,
        case when p_stage in ('verify_primary','verify_sec') then .045-spend.direct_verification
             when p_stage like 'verify%' then caps.verification-spend.verification else 1 end)
    end
  )) from spend cross join caps;
$$;
revoke all on function public.monitor_api_stage_remaining(text,text) from public,anon,authenticated;
grant execute on function public.monitor_api_stage_remaining(text,text) to service_role;

