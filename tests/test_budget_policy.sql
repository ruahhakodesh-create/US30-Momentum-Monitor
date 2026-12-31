-- Only for disposable CI PostgreSQL, NEVER production. Recreate exact relevant
-- ledger schema and use real functions, with no external API calls.
create role anon;
create role authenticated;
create role service_role;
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
grant select,insert,update on public.api_calls to service_role;
\ir ../db/api_budget_remaining.sql
\ir ../db/api_budget_policy.sql
do $$
declare reserved_id uuid;
begin
  if public.monitor_api_remaining()<>3 then raise exception 'Initial daily budget'; end if;
  if public.monitor_api_stage_remaining('analysis','gpt-6.2-sol')<>1 then raise exception 'Initial Sol availability'; end if;
  if public.monitor_api_stage_remaining('verify','gpt-6-luna')<>.65 then raise exception 'Verify cap'; end if;
  if public.monitor_reserve_api('verify','gpt-6-luna',.66) is not null then raise exception 'Verify overspend'; end if;
  if public.monitor_reserve_api('classify','gpt-6-luna',.16) is not null then raise exception 'Discovery overspend'; end if;
  if public.monitor_reserve_api('verify_primary','gpt-6-luna',.11) is not null then raise exception 'Direct verification overspend'; end if;
  insert into public.api_calls(stage,model,reserve_usd,cost_usd)
    values('verify','gpt-6-luna',.65,.65),('triage','gpt-6-luna',.15,.15),
          ('verify_primary','gpt-6-luna',.10,.10),('materiality_gate','gpt-6-luna',.10,.10);
  if public.monitor_api_stage_remaining('materiality_gate','gpt-6-luna')<>0 then raise exception 'Nonanalysis cap'; end if;
  if public.monitor_reserve_api('analysis','gpt-6-luna',.01) is not null then raise exception 'Wrong model bypass'; end if;
  if public.monitor_api_remaining()<>2 then raise exception 'Lost Sol allocation'; end if;
  -- Five real-size settled Sol analyses remain possible even after the
  -- complete Luna allowance was consumed. The sixth can reserve safely;
  -- a competing seventh reservation must not exceed the daily cap.
  for i in 1..5 loop
    reserved_id:=public.monitor_reserve_api('analysis','gpt-6.2-sol',.65);
    if reserved_id is null then raise exception 'Realistic Sol reserve rejected at %',i; end if;
    update public.api_calls set cost_usd=.25,status='COMPLETED' where api_calls.id=reserved_id;
  end loop;
  if public.monitor_reserve_api('analysis','gpt-6.2-sol',.65) is null then raise exception 'Sixth realistic reserve rejected'; end if;
  if public.monitor_reserve_api('analysis','gpt-6.2-sol',.11) is not null then raise exception 'Global ledger cap bypass'; end if;
end $$;
truncate public.api_calls;
do $$
begin
  insert into public.api_calls(stage,model,reserve_usd,cost_usd)
    values('verify','gpt-6-luna',.65,.65),('classify','gpt-6-luna',.15,.15);
  if public.monitor_api_stage_remaining('verify','gpt-6-luna')<>0 then raise exception 'Routine gate'; end if;
  if public.monitor_reserve_api('verify_primary','gpt-6-luna',.05) is null then raise exception 'No direct priority'; end if;
  if public.monitor_reserve_api('materiality_gate','gpt-6-luna',.05) is null then raise exception 'No decision priority'; end if;
end $$;
truncate public.api_calls;
do $$
begin
  insert into public.api_calls(created_at,stage,model,reserve_usd,cost_usd)
    select now()-interval '2 days','analysis','gpt-6.2-sol',1,1 from generate_series(1,9);
  insert into public.api_calls(created_at,stage,model,reserve_usd,cost_usd)
    values(now()-interval '2 days','analysis','gpt-6.2-sol',.75,.75);
  if public.monitor_api_stage_remaining('analysis','gpt-6.2-sol')<>.25 then raise exception 'Lifetime cap'; end if;
  if public.monitor_reserve_api('analysis','gpt-6.2-sol',.26) is not null then raise exception 'Lifetime cap bypass'; end if;
  if has_function_privilege('anon','public.monitor_api_stage_remaining(text,text)','execute') or
     has_function_privilege('authenticated','public.monitor_reserve_api(text,text,numeric)','execute') then raise exception 'Unexpected public budget access'; end if;
end $$;
select 'PASS isolated PostgreSQL budget tests (3 USD/day)' as result;
-- Verify the same cache billing correction used in production, including
-- a real saved usage example and a still-unsettled call.
truncate public.api_calls;
insert into public.api_calls(stage,model,reserve_usd,cost_usd,status,usage) values
 ('analysis','gpt-6.2-sol',.69042,.255758,'COMPLETED','{"input_tokens":89569,"output_tokens":7662,"search_calls":0,"input_tokens_details":{"cached_tokens":0,"cache_write_tokens":80426,"cache_write_tokens_details":{"ttl_30m_tokens":80426,"ttl_12h_tokens":0}}}'),
 ('analysis','gpt-6.2-sol',.3,null,'RESERVED',null);
\ir ../db/api_billing_reconcile.sql
\ir ../db/api_billing_reconcile.sql
do $$
begin
  if (select cost_usd from public.api_calls where status='COMPLETED')<>.295971 then raise exception 'Incorrect cache settlement'; end if;
  if (select (usage->>'legacy_cost_usd')::numeric from public.api_calls where status='COMPLETED')<>.255758 then raise exception 'Lost prior cost'; end if;
  if not exists(select 1 from public.api_calls where status='RESERVED' and cost_usd is null and reserve_usd=.3) then raise exception 'Modified unresolved reservation'; end if;
  if public.monitor_api_remaining()<>2.404029 then raise exception 'Repriced ledger not reflected in budget'; end if;
end $$;
select 'PASS audited cache billing reconciliation' as result;

-- New cost-first policy. This fixture is isolated from production.
truncate public.api_calls;
\ir ../db/cost_first_policy.sql
do $$
declare reserved_id uuid;
begin
  if public.monitor_api_remaining()<>1.25 then raise exception 'Daily cap'; end if;
  if public.monitor_api_stage_remaining('analysis','gpt-6.2-sol')<>.60 then raise exception 'Full baseline reserve'; end if;
  reserved_id:=public.monitor_reserve_api('analysis','gpt-6.2-sol',.60);
  if reserved_id is null then raise exception 'Initial Sol denied'; end if;
  update public.api_calls set cost_usd=.30,status='COMPLETED' where id=reserved_id;
  if public.monitor_reserve_api('analysis','gpt-6.2-sol',.01) is not null then raise exception 'Second Sol allowed'; end if;
  if public.monitor_reserve_api('analysis_incremental','gpt-6-luna',.24) is null then raise exception 'Lost cheap decision reserve'; end if;
  if public.monitor_reserve_api('analysis_incremental','gpt-6-luna',.001) is not null then raise exception 'Incremental cap'; end if;
  if public.monitor_reserve_api('triage','gpt-6-luna',.13) is null then raise exception 'Discovery cap'; end if;
  if public.monitor_reserve_api('triage','gpt-6-luna',.001) is not null then raise exception 'Discovery cap bypass'; end if;
  if public.monitor_reserve_api('verify_exa','gpt-6-luna',.12) is null then raise exception 'Indirect reserve'; end if;
  if public.monitor_reserve_api('verify','gpt-6-luna',.001) is not null then raise exception 'Indirect cap bypass'; end if;
  if public.monitor_reserve_api('verify_primary','gpt-6-luna',.06) is null then raise exception 'Lost primary source reserve'; end if;
  if public.monitor_reserve_api('materiality_gate','gpt-6-luna',.10) is null then raise exception 'Decision gate reserve'; end if;
  if public.monitor_api_remaining()<>.30 then raise exception 'Incorrect ledger accounting'; end if;
end $$;
truncate public.api_calls;
do $$
begin
  insert into public.api_calls(stage,model,reserve_usd,cost_usd)
    select 'verify','gpt-6-luna',.01,.001 from generate_series(1,3);
  if public.monitor_reserve_api('verify','gpt-6-luna',.01) is null then raise exception 'Fourth search blocked by time of day'; end if;
  if public.monitor_reserve_api('verify','gpt-6-luna',.01) is not null then raise exception 'Fifth native search allowed'; end if;
  insert into public.api_calls(stage,model,reserve_usd,cost_usd)
    values('macro_pre_release','gpt-6-luna',.01,.001);
  if public.monitor_reserve_api('macro_pre_release','gpt-6-luna',.01) is not null then raise exception 'Repeated consensus search'; end if;
  if public.monitor_reserve_api('verify_format','gpt-6-luna',.01) is null then raise exception 'Search formatting incorrectly blocked'; end if;
  insert into public.api_calls(created_at,stage,model,reserve_usd,cost_usd)
    values(now()-interval '2 days','analysis','gpt-6.2-sol',9.95,9.95);
  if public.monitor_api_remaining()>.05 then raise exception 'Lifetime cap'; end if;
end $$;
select 'PASS cost-first budget policy' as result;

truncate public.api_calls;
\ir ../db/hourly_policy.sql
do $$
declare
  trial_day date := (now() at time zone 'Europe/Warsaw')::date;
  daily_cap numeric := case trial_day when date '2026-12-23' then 4.50 when date '2026-12-24' then 5.00 else 1.44 end;
  lifetime_cap numeric := case when trial_day in (date '2026-12-23',date '2026-12-24') then 16.50 else 10 end;
begin
  if public.monitor_api_remaining()<>daily_cap then raise exception 'Hourly global cap'; end if;
  if public.monitor_api_stage_remaining('hourly_analysis','gpt-6.2-sol')<>.75 then raise exception 'Hourly allowance'; end if;
  if public.monitor_reserve_api('verify','gpt-6-luna',.001) is not null then raise exception 'Paid research permitted'; end if;
  if public.monitor_reserve_api('hourly_analysis','gpt-6-luna',.001) is not null then raise exception 'Luna allowed'; end if;
  if public.monitor_reserve_api('hourly_analysis','gpt-6.2-sol',.751) is not null then raise exception 'Per-call limit'; end if;
  if public.monitor_reserve_api('hourly_analysis','gpt-6.2-sol',.02) is null then raise exception 'Hourly reservation refused'; end if;
  if public.monitor_reserve_api('hourly_analysis','gpt-6.2-sol',.001) is not null then raise exception 'Second hourly call allowed'; end if;
  if public.monitor_api_remaining()<>daily_cap-.02 then raise exception 'Hourly accounting'; end if;
  insert into public.api_calls(created_at,stage,model,reserve_usd,cost_usd)
    values(now()-interval '2 days','analysis','gpt-6.2-sol',lifetime_cap-.27,lifetime_cap-.27);
  if public.monitor_api_remaining()<>.25 then raise exception 'Hourly lifetime cap'; end if;
end $$;
select 'PASS single hourly Sol and guarded date-dependent budget' as result;

-- Overflow screening is a bounded pre-processing stage, never a second
-- directional model call. Retain the global and per-call protections.
truncate public.api_calls;
\ir ../db/hourly_overflow_policy.sql
do $$
begin
  if public.monitor_api_remaining()<>3.5 then raise exception 'Daily cap not 3.50 USD'; end if;
  if public.monitor_api_stage_remaining('hourly_screen','gpt-6-luna')<>.25 then raise exception 'Overflow allowance'; end if;
  if public.monitor_reserve_api('hourly_screen','gpt-6.2-sol',.01) is not null then raise exception 'Wrong screening model'; end if;
  if public.monitor_reserve_api('hourly_screen','gpt-6-luna',.26) is not null then raise exception 'Screening cap bypass'; end if;
  if public.monitor_reserve_api('hourly_screen','gpt-6-luna',.1) is null then raise exception 'Screening declined'; end if;
  if public.monitor_api_stage_remaining('hourly_screen','gpt-6-luna')<>.15 then raise exception 'Screening ledger'; end if;
  if public.monitor_reserve_api('hourly_analysis','gpt-6.2-sol',.2) is null then raise exception 'Final assessment declined'; end if;
  if public.monitor_reserve_api('hourly_screen','gpt-6-luna',.01) is not null then raise exception 'Screening after final call'; end if;
  if public.monitor_reserve_api('hourly_analysis','gpt-6.2-sol',.01) is not null then raise exception 'Duplicate final call'; end if;
end $$;
select 'PASS bounded overflow stage and one Sol assessment' as result;

-- Current cumulative cap includes all previous ledger entries.
truncate public.api_calls;
do $$
begin
  insert into public.api_calls(created_at,stage,model,reserve_usd,cost_usd)
    values(now()-interval '2 days','hourly_analysis','gpt-6.2-sol',69.8,69.8);
  if public.monitor_api_remaining()<>.2 then raise exception 'Current cumulative cap'; end if;
  if public.monitor_reserve_api('hourly_analysis','gpt-6.2-sol',.21) is not null then raise exception 'Current cumulative cap bypass'; end if;
end $$;
select 'PASS 70 USD cumulative cap and 3.50 USD daily cap' as result;


-- Visual observations share (not raise) the existing screening and global caps.
truncate public.api_calls;
\ir ../db/chart_vision_budget.sql
do $$
begin
  if public.monitor_api_remaining()<>3.5 then raise exception 'Chart changed global cap'; end if;
  if public.monitor_api_stage_remaining('chart_read','gpt-6.2-sol')<>.04 then raise exception 'Chart allowance'; end if;
  if public.monitor_reserve_api('chart_read','gpt-6-luna',.01) is not null then raise exception 'Wrong chart model'; end if;
  if public.monitor_reserve_api('chart_read','gpt-6.2-sol',.041) is not null then raise exception 'Chart cap bypass'; end if;
  if public.monitor_reserve_api('chart_read','gpt-6.2-sol',.03) is null then raise exception 'Chart reservation refused'; end if;
  if public.monitor_reserve_api('chart_read','gpt-6.2-sol',.001) is not null then raise exception 'Duplicate chart read'; end if;
  if public.monitor_api_stage_remaining('hourly_screen','gpt-6-luna')<>.22 then raise exception 'Chart not sharing screen allowance'; end if;
  if public.monitor_api_stage_remaining('hourly_analysis','gpt-6.2-sol')<>.75 then raise exception 'Chart reduced final call cap'; end if;
  if public.monitor_api_remaining()<>3.47 then raise exception 'Chart not charged to daily ledger'; end if;
end $$;
select 'PASS chart reading within existing global and screening caps' as result;
