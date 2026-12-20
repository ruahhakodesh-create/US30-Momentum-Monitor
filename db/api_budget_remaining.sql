create function public.monitor_api_remaining()
returns numeric language sql stable security invoker set search_path='' as $$
  select greatest(0, least(
    10 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls),
    1 - (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls
           where created_at >= date_trunc('day',now() at time zone 'UTC') at time zone 'UTC')
  ));
$$;
revoke all on function public.monitor_api_remaining() from public,anon,authenticated;
grant execute on function public.monitor_api_remaining() to service_role;
