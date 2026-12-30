-- User-approved permanent caps (2026-12-30): $70 cumulative, $3.50 per Warsaw day.
-- Keep all historical costs and pending reservations; never reset the ledger.
create or replace function public.monitor_api_remaining()
returns numeric language sql stable security invoker set search_path='' as $$
 select greatest(0, least(
   70 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls),
   3.5 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls
           where created_at >= date_trunc('day',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw')
 ));
$$;
revoke all on function public.monitor_api_remaining() from public,anon,authenticated;
grant execute on function public.monitor_api_remaining() to service_role;
-- Only source preselection may use Luna in a large-packet cycle. Sol still
-- makes the final judgment. Both stages share the global ledger hard caps.
create or replace function public.monitor_api_stage_remaining(p_stage text,p_model text)
returns numeric language sql stable security invoker set search_path='' as $$
 with spend as (
   select coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
          (where created_at>=date_trunc('hour',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw'),0) as hourly,
          coalesce(sum(coalesce(cost_usd,reserve_usd)),0) as daily
   from public.api_calls
   where stage='hourly_screen'
     and created_at>=date_trunc('day',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw'
 ), final_used as (
   select exists(select 1 from public.api_calls where stage='hourly_analysis'
     and created_at>=date_trunc('hour',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw') as done
 )
 select case
   when p_stage='hourly_analysis' and p_model='gpt-6.2-sol' and not final_used.done
     then greatest(0,least(.75,public.monitor_api_remaining()))
   when p_stage='hourly_screen' and p_model='gpt-6-luna' and not final_used.done
     then greatest(0,least(.25-spend.hourly,.50-spend.daily,public.monitor_api_remaining()-.15))
   else 0 end from spend,final_used;
$$;
revoke all on function public.monitor_api_stage_remaining(text,text) from public,anon,authenticated;
grant execute on function public.monitor_api_stage_remaining(text,text) to service_role;
