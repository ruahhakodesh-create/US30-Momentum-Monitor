-- Permanent user-authorized 3 USD/day; at most 1 USD/day for non-analysis stages.
-- The 09:00-21:00 Warsaw gate is in monitor/analysis_window.py. No extra intraday pacing cap.
-- Keep decision/roster/direct-document verification outside the routine subcap.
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
  )
  select greatest(0,least(
    public.monitor_api_remaining(),
    case when p_stage='analysis' and p_model='gpt-6.2-sol' then 1
      else least(1.00-spend.nonanalysis,
        case when p_stage in ('materiality_gate','fundamental_filter','roster','roster_format','verify_primary','verify_sec')
             then 1 else .80-spend.routine end,
        case when p_stage in ('classify','triage') then .15-spend.discovery else 1 end,
        case when p_stage in ('verify_primary','verify_sec') then .10-spend.direct_verification
             when p_stage like 'verify%' then .65-spend.verification else 1 end)
    end
  )) from spend;
$$;
revoke all on function public.monitor_api_stage_remaining(text,text) from public,anon,authenticated;
grant execute on function public.monitor_api_stage_remaining(text,text) to service_role;

-- All callers, including the previous deployed code, pass through this lock.
-- Keep original RPC signature, hard daily and lifetime caps and ACL.
create or replace function public.monitor_reserve_api(p_stage text,p_model text,p_reserve numeric)
returns uuid language plpgsql security invoker set search_path='' as $$
declare v_id uuid;
begin
  perform pg_catalog.pg_advisory_xact_lock(80913873);
  if p_reserve is null or p_reserve <= 0 or p_reserve > 1 then raise exception 'Invalid reserve'; end if;
  if public.monitor_api_stage_remaining(p_stage,p_model)<p_reserve then return null; end if;
  insert into public.api_calls(stage,model,reserve_usd) values(p_stage,p_model,p_reserve) returning id into v_id;
  return v_id;
end $$;
revoke all on function public.monitor_reserve_api(text,text,numeric) from public,anon,authenticated;
grant execute on function public.monitor_reserve_api(text,text,numeric) to service_role;
