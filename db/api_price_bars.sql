create table public.api_price_bars (
  symbol text not null,
  bar_end timestamptz not null,
  price numeric not null check(price > 0),
  captured_at timestamptz not null,
  primary key(symbol,bar_end)
);
alter table public.api_price_bars enable row level security;
revoke all on public.api_price_bars from public,anon,authenticated;
grant select,insert,update,delete on public.api_price_bars to service_role;
create index api_price_bars_time_idx on public.api_price_bars(bar_end desc);
create or replace view public.api_dashboard_quotes with (security_invoker=true) as
select captured_at, payload->'dated_contracts'->>'YM=F' as symbol,
       payload->'quotes'->(payload->'dated_contracts'->>'YM=F')->>'bar_end' as bar_end,
       payload->'quotes'->(payload->'dated_contracts'->>'YM=F')->>'close' as price,
       payload->'quotes'->(payload->'dated_contracts'->>'YM=F')->>'status' as status
from public.market_snapshots
union all
select bar_end,symbol,bar_end::text,price::text,'OBSERVED'::text
from public.api_price_bars;
revoke all on public.api_dashboard_quotes from public,anon,authenticated;
grant select on public.api_dashboard_quotes to service_role;
