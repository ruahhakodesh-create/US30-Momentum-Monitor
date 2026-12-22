-- Cost-first policy: calendar day in Warsaw, reservations included.
-- No increased lifetime allowance; existing locked reserve RPC enforces it.
create or replace function public.monitor_api_remaining()
returns numeric language sql stable security invoker set search_path='' as $$
  select greatest(0, least(
    10 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls),
    1.25 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls
           where created_at >= date_trunc('day',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw')
  ));
$$;
revoke all on function public.monitor_api_remaining() from public,anon,authenticated;
grant execute on function public.monitor_api_remaining() to service_role;

create or replace function public.monitor_api_stage_remaining(p_stage text,p_model text)
returns numeric language sql stable security invoker set search_path='' as $$
  with spend as (
    select
      count(*) filter (where stage='analysis' and model='gpt-6.2-sol') as full_count,
      count(*) filter (where stage='verify') as native_count,
      count(*) filter (where stage='macro_pre_release') as consensus_count,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where stage='analysis_incremental'),0) as incremental,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where stage in ('classify','triage')),0) as discovery,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where stage like 'verify%' or stage like 'macro_pre_release%'),0) as verification,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where (stage like 'verify%' and stage not in ('verify_primary','verify_sec'))
          or stage like 'macro_pre_release%'),0) as indirect_verification,
      coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
        (where not (stage='analysis' and model='gpt-6.2-sol')
         and stage not in ('analysis_incremental','classify','triage')
         and stage not like 'verify%' and stage not like 'macro_pre_release%'),0) as other
    from public.api_calls
    where created_at >= date_trunc('day',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw'
  ), quota as (
    select greatest(1,least(4,1+floor((extract(hour from now() at time zone 'Europe/Warsaw')-9)/3))) as native_released
  )
  select greatest(0,least(
    public.monitor_api_remaining(),
    case
      when p_stage='analysis' and p_model='gpt-6.2-sol' then
        case when full_count=0 then .60 else 0 end
      when p_stage='analysis_incremental' and p_model='gpt-6-luna' then .24-incremental
      when p_stage in ('analysis','analysis_incremental') then 0
      when p_stage in ('classify','triage') then .13-discovery
      when p_stage in ('verify_primary','verify_sec') then .18-verification
      when p_stage like 'verify%' or p_stage like 'macro_pre_release%' then
        case when p_stage='verify' and native_count>=native_released then 0
             when p_stage='macro_pre_release' and consensus_count>=1 then 0
             else least(.18-verification,.12-indirect_verification) end
      else .10-other
    end
  )) from spend cross join quota;
$$;
revoke all on function public.monitor_api_stage_remaining(text,text) from public,anon,authenticated;
grant execute on function public.monitor_api_stage_remaining(text,text) to service_role;
