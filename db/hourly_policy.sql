-- Single hourly, tool-free Sol inference. All earlier paid stages disabled.
-- Existing overall lifetime ceiling remains; daily cap is for all calls today.
create or replace function public.monitor_api_remaining()
returns numeric language sql stable security invoker set search_path='' as $$
 select greatest(0, least(
   10 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls),
   1.44 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls
           where created_at >= date_trunc('day',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw')
 ));
$$;
revoke all on function public.monitor_api_remaining() from public,anon,authenticated;
grant execute on function public.monitor_api_remaining() to service_role;
create or replace function public.monitor_api_stage_remaining(p_stage text,p_model text)
returns numeric language sql stable security invoker set search_path='' as $$
 select case when p_stage='hourly_analysis' and p_model='gpt-6.2-sol'
     and not exists(select 1 from public.api_calls where stage='hourly_analysis'
          and created_at>=date_trunc('hour',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw')
 then greatest(0,least(.12,public.monitor_api_remaining())) else 0 end;
$$;
revoke all on function public.monitor_api_stage_remaining(text,text) from public,anon,authenticated;
grant execute on function public.monitor_api_stage_remaining(text,text) to service_role;
