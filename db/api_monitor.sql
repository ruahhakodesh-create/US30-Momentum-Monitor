-- Event-driven API monitor. No access for anonymous or authenticated clients.
create table public.api_event_reviews (
  event_key text primary key,
  event_id text not null,
  published_at timestamptz,
  status text not null check(status in ('candidate','irrelevant','duplicate','verified','unverified','processed')),
  payload jsonb not null check(jsonb_typeof(payload)='object'),
  updated_at timestamptz not null default now()
);
create index api_event_reviews_status_idx on public.api_event_reviews(status,updated_at);
create table public.api_signals (
  id text primary key,
  asof timestamptz not null,
  direction text not null check(direction in ('UP','DOWN','NEUTRAL','NO_DATA')),
  strength text not null check(strength in ('WEAK','MODERATE','STRONG','UNKNOWN')),
  risk text not null check(risk in ('LOW','ELEVATED','HIGH','UNKNOWN')),
  headline text not null,
  reason text not null,
  sources jsonb not null,
  evidence jsonb not null,
  created_at timestamptz not null default now()
);
create index api_signals_asof_idx on public.api_signals(asof desc);
create table public.api_calls (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz not null default now(),
  stage text not null,
  model text not null,
  reserve_usd numeric not null check(reserve_usd>0),
  cost_usd numeric check(cost_usd>=0),
  status text not null default 'RESERVED',
  usage jsonb
);
create table public.api_monitor_runs (
  id text primary key,
  captured_at timestamptz not null default now(),
  status text not null,
  summary jsonb not null
);
create table public.api_monitor_control (
  key text primary key,
  payload jsonb not null,
  updated_at timestamptz not null default now()
);
alter table public.api_event_reviews enable row level security;
alter table public.api_signals enable row level security;
alter table public.api_calls enable row level security;
alter table public.api_monitor_runs enable row level security;
alter table public.api_monitor_control enable row level security;
revoke all on public.api_event_reviews,public.api_signals,public.api_calls,public.api_monitor_runs,public.api_monitor_control from public,anon,authenticated;
grant select,insert,update on public.api_event_reviews,public.api_signals,public.api_calls,public.api_monitor_runs,public.api_monitor_control to service_role;
create function public.monitor_reserve_api(p_stage text,p_model text,p_reserve numeric)
returns uuid language plpgsql security invoker set search_path='' as $$
declare v_id uuid;
begin
  perform pg_catalog.pg_advisory_xact_lock(80913873);
  if p_reserve <= 0 or p_reserve > 1 then raise exception 'Invalid reserve'; end if;
  if (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls) + p_reserve > 10
     or (select coalesce(sum(coalesce(cost_usd,reserve_usd)),0) from public.api_calls where created_at >= date_trunc('day',now() at time zone 'UTC') at time zone 'UTC') + p_reserve > 1
  then return null; end if;
  insert into public.api_calls(stage,model,reserve_usd) values(p_stage,p_model,p_reserve) returning id into v_id;
  return v_id;
end $$;
revoke all on function public.monitor_reserve_api(text,text,numeric) from public,anon,authenticated;
grant execute on function public.monitor_reserve_api(text,text,numeric) to service_role;
create view public.api_dashboard_quotes with (security_invoker=true) as
select captured_at, payload->'dated_contracts'->>'YM=F' as symbol,
       payload->'quotes'->(payload->'dated_contracts'->>'YM=F')->>'bar_end' as bar_end,
       payload->'quotes'->(payload->'dated_contracts'->>'YM=F')->>'close' as price,
       payload->'quotes'->(payload->'dated_contracts'->>'YM=F')->>'status' as status
from public.market_snapshots;
revoke all on public.api_dashboard_quotes from public,anon,authenticated;
grant select on public.api_dashboard_quotes to service_role;
