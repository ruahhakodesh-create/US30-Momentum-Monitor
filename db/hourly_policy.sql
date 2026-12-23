-- Single hourly, tool-free Sol inference. All earlier paid stages disabled.
-- Temporary Warsaw-date trial: Dec 23 $4.50/day, Dec 24 $5.00/day, $16.50 cumulative.
-- Outside the trial, original $1.44 daily and $10 cumulative caps apply automatically.
create or replace function public.monitor_api_remaining()
returns numeric language sql stable security invoker set search_path='' as $$
 select greatest(0, least(
   (case when (now() at time zone 'Europe/Warsaw')::date in (date '2026-12-23', date '2026-12-24') then 16.50 else 10 end) - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls),
   (case (now() at time zone 'Europe/Warsaw')::date when date '2026-12-23' then 4.50 when date '2026-12-24' then 5.00 else 1.44 end) - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls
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
 then greatest(0,least(.75,public.monitor_api_remaining())) else 0 end;
$$;
revoke all on function public.monitor_api_stage_remaining(text,text) from public,anon,authenticated;
grant execute on function public.monitor_api_stage_remaining(text,text) to service_role;
