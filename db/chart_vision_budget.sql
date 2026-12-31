-- Share the existing hourly screening allowance. Do not change global
-- lifetime or daily caps. One bounded image read per Warsaw hourly slot.
create or replace function public.monitor_api_stage_remaining(p_stage text,p_model text)
returns numeric language sql stable set search_path='' as $$
 with spend as (
   select coalesce(sum(coalesce(cost_usd,reserve_usd)) filter
          (where created_at>=date_trunc('hour',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw'),0) as hourly,
          coalesce(sum(coalesce(cost_usd,reserve_usd)),0) as daily
   from public.api_calls
   where stage in ('hourly_screen','chart_read')
     and created_at>=date_trunc('day',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw'
 ), final_used as (
   select exists(select 1 from public.api_calls where stage='hourly_analysis'
     and created_at>=date_trunc('hour',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw') as done
 ), chart_used as (
   select exists(select 1 from public.api_calls where stage='chart_read'
     and created_at>=date_trunc('hour',now() at time zone 'Europe/Warsaw') at time zone 'Europe/Warsaw') as done
 )
 select case
   when p_stage='hourly_analysis' and p_model='gpt-6.2-sol' and not final_used.done
     then greatest(0,least(.75,public.monitor_api_remaining()))
   when p_stage='hourly_screen' and p_model='gpt-6-luna' and not final_used.done
     then greatest(0,least(.25-spend.hourly,.50-spend.daily,public.monitor_api_remaining()-.15))
   when p_stage='chart_read' and p_model='gpt-6.2-sol' and not final_used.done and not chart_used.done
     then greatest(0,least(.04,.25-spend.hourly,.50-spend.daily,public.monitor_api_remaining()-.15))
   else 0 end from spend,final_used,chart_used;
$$;
