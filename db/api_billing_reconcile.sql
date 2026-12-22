-- Reprice settled legacy OpenAI calls from saved provider usage. No new API
-- calls, budget changes, deletions or changes to unresolved reservations.
-- Standard model rates documented 2026-12-22; only these two models.
-- Preserve the prior recorded cost and mark each reconciled call once.
with locked as materialized (select pg_catalog.pg_advisory_xact_lock(80913873)), measured as materialized (
  select a.id, a.model, a.cost_usd,
    case when jsonb_typeof(a.usage->'input_tokens')='number' then (a.usage->>'input_tokens')::numeric end as inp,
    case when jsonb_typeof(a.usage->'output_tokens')='number' then (a.usage->>'output_tokens')::numeric end as outp,
    case when jsonb_typeof(a.usage->'input_tokens_details'->'cached_tokens')='number' then (a.usage->'input_tokens_details'->>'cached_tokens')::numeric end as hit,
    case when jsonb_typeof(a.usage->'input_tokens_details'->'cache_write_tokens')='number' then (a.usage->'input_tokens_details'->>'cache_write_tokens')::numeric end as wr,
    case when jsonb_typeof(a.usage->'input_tokens_details'->'cache_write_tokens_details'->'ttl_30m_tokens')='number' then (a.usage->'input_tokens_details'->'cache_write_tokens_details'->>'ttl_30m_tokens')::numeric end as wr30,
    case when jsonb_typeof(a.usage->'input_tokens_details'->'cache_write_tokens_details'->'ttl_12h_tokens')='number' then (a.usage->'input_tokens_details'->'cache_write_tokens_details'->>'ttl_12h_tokens')::numeric end as wr12,
    case when jsonb_typeof(a.usage->'search_calls')='number' then (a.usage->>'search_calls')::numeric end as searches
  from public.api_calls a cross join locked
  where a.model in ('gpt-6.2-sol','gpt-6-luna') and a.status in ('COMPLETED','INCOMPLETE','INVALID_JSON')
    and a.cost_usd is not null and a.usage->>'billing_method' is null
), priced as (
  select id,cost_usd,round(((case when model='gpt-6.2-sol' then 2 else .1 end)
      *(case when inp>272000 then 2 else 1 end)
      *(inp-hit-wr + wr30*1.25 + wr12*2.5 + hit*(case when model='gpt-6.2-sol' then .05 else .1 end))
      + outp*(case when model='gpt-6.2-sol' then 10 else .5 end)*(case when inp>272000 then 1.5 else 1 end))/1000000+searches*.01,6) as corrected
  from measured
  where least(inp,outp,hit,wr,wr30,wr12,searches)>=0 and hit+wr<=inp and wr30+wr12=wr
    and inp=trunc(inp) and outp=trunc(outp) and hit=trunc(hit) and wr=trunc(wr)
    and wr30=trunc(wr30) and wr12=trunc(wr12) and searches=trunc(searches)
), changed as (
 update public.api_calls a set cost_usd=p.corrected,
   usage=a.usage||jsonb_build_object('billing_method','standard_cache_v1','legacy_cost_usd',p.cost_usd)
 from priced p where a.id=p.id and a.usage->>'billing_method' is null
 returning a.cost_usd as new_cost,p.cost_usd as legacy_cost
)
select count(*) as reconciled,coalesce(sum(new_cost-legacy_cost),0) as cost_delta_usd from changed;
