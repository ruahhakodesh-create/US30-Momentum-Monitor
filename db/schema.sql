-- Applied to Supabase on 2026-12-11. For new installations only.
create table public.fundamental_daily (day date not null,ticker text not null,captured_at timestamptz not null,payload jsonb not null,primary key(day,ticker));
create table public.daily_context (day date primary key,captured_at timestamptz not null,payload jsonb not null);
create table public.market_snapshots (bucket timestamptz primary key,captured_at timestamptz not null,payload jsonb not null);
create table public.market_events (id text primary key,first_seen timestamptz not null,published_at timestamptz,payload jsonb not null);
create index market_events_seen_idx on public.market_events(first_seen desc);
create table public.forecasts (id uuid primary key default gen_random_uuid(),created_at timestamptz not null default now(),asof timestamptz not null,horizon text not null check(horizon in ('1H','2H','7D','14D')),direction text not null check(direction in ('UP','DOWN','NEUTRAL','INSUFFICIENT_DATA')),target_at timestamptz not null,baseline_symbol text,baseline_price numeric,evidence jsonb not null,evaluated_at timestamptz,outcome jsonb,check(target_at>asof));
create index forecasts_asof_idx on public.forecasts(asof desc);
create table public.collector_runs (id text primary key,captured_at timestamptz not null,mode text not null,status text not null,summary jsonb not null);
alter table public.fundamental_daily enable row level security;
alter table public.daily_context enable row level security;
alter table public.market_snapshots enable row level security;
alter table public.market_events enable row level security;
alter table public.forecasts enable row level security;
alter table public.collector_runs enable row level security;
revoke all on public.fundamental_daily,public.daily_context,public.market_snapshots,public.market_events,public.forecasts,public.collector_runs from public,anon,authenticated;
grant select,insert,update,delete on public.fundamental_daily,public.daily_context,public.market_snapshots,public.market_events,public.collector_runs to service_role;
grant select,insert,update on public.forecasts to service_role;
create function public.monitor_storage_bytes() returns bigint language sql stable security invoker set search_path='' as $$select pg_catalog.pg_database_size(pg_catalog.current_database())$$;
revoke all on function public.monitor_storage_bytes() from public,anon,authenticated;
grant execute on function public.monitor_storage_bytes() to service_role;
create function public.monitor_retention() returns void language sql security invoker set search_path='' as $$
delete from public.market_snapshots where bucket<now()-interval '30 days';
delete from public.collector_runs where captured_at<now()-interval '90 days';
update public.market_events set payload=payload-'snippet' where first_seen<now()-interval '90 days' and payload ? 'snippet';
update public.fundamental_daily set payload=payload-'sec_evidence'-'news' where day<current_date-90 and (payload ? 'sec_evidence' or payload ? 'news');
$$;
revoke all on function public.monitor_retention() from public,anon,authenticated;
grant execute on function public.monitor_retention() to service_role;

-- Applied to Supabase on 2026-12-18; independent continuity monitor.
-- Hourly momentum state, independent of price forecasts.
create table public.momentum_states (
  slot_at timestamptz primary key,
  asof timestamptz not null,
  created_at timestamptz not null default now(),
  direction text check (direction in ('UP','DOWN','NEUTRAL')),
  status text not null check (status in ('ESTABLISHED','CONTINUATION','STRENGTHENING','WEAKENING','REVERSAL_RISK','REVERSAL_CONFIRMED','NEUTRAL','NO_DATA','MARKET_CLOSED')),
  strength text check (strength in ('WEAK','MODERATE','STRONG')),
  reversal_risk text check (reversal_risk in ('LOW','ELEVATED','HIGH')),
  baseline_symbol text,
  baseline_price numeric check (baseline_price > 0),
  baseline_bar_end timestamptz check (baseline_bar_end <= asof),
  forecast_id uuid unique references public.forecasts(id) on delete set null,
  evidence jsonb not null check (jsonb_typeof(evidence) = 'object'),
  check ((status in ('NO_DATA','MARKET_CLOSED') and direction is null and strength is null and reversal_risk is null)
      or (status not in ('NO_DATA','MARKET_CLOSED') and direction is not null and strength is not null and reversal_risk is not null and baseline_symbol is not null and baseline_price is not null and baseline_bar_end is not null)),
  check (status <> 'NEUTRAL' or direction = 'NEUTRAL'),
  check (status not in ('ESTABLISHED','CONTINUATION','STRENGTHENING','WEAKENING','REVERSAL_CONFIRMED') or direction in ('UP','DOWN'))
);
alter table public.momentum_states enable row level security;
revoke all on public.momentum_states from public,anon,authenticated;
grant select,insert on public.momentum_states to service_role;
