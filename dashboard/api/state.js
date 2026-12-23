async function query(table, params) {
  const base=process.env.SUPABASE_URL, key=process.env.SUPABASE_SECRET_KEY;
  if (!base || !key) throw Error('configuration');
  const headers={apikey:key};
  if (!key.startsWith('sb_secret_')) headers.Authorization='Bearer '+key;
  const url=base.replace(/\/$/,'')+'/rest/v1/'+table+'?'+new URLSearchParams(params);
  const response=await fetch(url,{headers,signal:AbortSignal.timeout(12000),cache:'no-store'});
  if (!response.ok) throw Error('database');
  return response.json();
}
const warsawParts=new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Warsaw',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
function localParts(t){return Object.fromEntries(warsawParts.formatToParts(new Date(t)).filter(p=>p.type!=='literal').map(p=>[p.type,Number(p.value)]))}
function dateKey(p){return [p.year,p.month,p.day].join('-')}
async function sessionMove(quote,at){
  const t=Date.parse(quote?.bar_end),price=Number(quote?.price);
  if(!quote?.symbol||quote.status!=='OK'||!Number.isFinite(t)||t>at||!Number.isFinite(price)||price<=0)return null;
  const local=localParts(t),today=localParts(at);
  if(dateKey(local)!==dateKey(today)||local.hour<9)return null;
  // Same local day, same dated contract, exact completed 09:00 bar.
  const localUTC=Date.UTC(local.year,local.month-1,local.day,local.hour,local.minute,local.second);
  const offset=localUTC-Math.floor(t/1000)*1000;
  const baselineAt=Date.UTC(local.year,local.month-1,local.day,9)-offset;
  try{
    const rows=await query('api_price_bars',{select:'symbol,bar_end,price',symbol:'eq.'+quote.symbol,bar_end:'eq.'+new Date(baselineAt).toISOString(),limit:'1'});
    const row=rows[0],base=Number(row?.price);
    if(row?.symbol!==quote.symbol||Date.parse(row.bar_end)!==baselineAt||!Number.isFinite(base)||base<=0)return null;
    return {symbol:quote.symbol,baselineAt:row.bar_end,latestAt:quote.bar_end,baseline:base,latest:price,points:price-base,pct:price/base-1};
  }catch{return null}
}
module.exports=async function handler(req,res) {
  res.setHeader('Cache-Control','private, no-store, max-age=0');
  res.setHeader('X-Content-Type-Options','nosniff');
  if (req.method!=='GET') return res.status(405).json({error:'METHOD'});
  if (!process.env.SUPABASE_URL || !process.env.SUPABASE_SECRET_KEY) {
    return res.status(503).json({error:'CONFIGURATION'});
  }
  // Vercel Authentication is configured for ALL deployments, including production domains.
  // Do not disable project Deployment Protection or add public exceptions for this API.
  if (!['preview','production'].includes(process.env.VERCEL_ENV)) return res.status(403).json({error:'PROTECTED_DEPLOYMENT_ONLY'});
  try {
    const since=new Date(Date.now()-3*86400000).toISOString();
    const sigFields='id,asof,direction,strength,risk,headline,reason,sources';
    const [quotes,signals,prior,lastRun,collector,macro]=await Promise.all([
      query('api_dashboard_quotes',{select:'captured_at,symbol,bar_end,price,status',captured_at:'gte.'+since,order:'captured_at.desc',limit:'1000'}),
      query('api_signals',{select:sigFields,asof:'gte.'+since,order:'asof.desc',limit:'1000'}),
      query('api_signals',{select:sigFields,asof:'lt.'+since,order:'asof.desc',limit:'1'}),
      query('api_monitor_runs',{select:'captured_at,status,summary',order:'captured_at.desc',limit:'1'}),
      query('collector_runs',{select:'captured_at,status,mode,summary',order:'captured_at.desc',limit:'1'}),
      query('api_monitor_control',{select:'key,payload',key:'in.(macro_release_watch,macro_watch_calendar,impulse_monitor,directional_context)',limit:'4'})
    ]);
    const seen=new Set(), series=[];
    for (const q of quotes) {
      const t=Date.parse(q.bar_end), v=Number(q.price), k=q.symbol+'|'+t;
      if (!q.symbol || !Number.isFinite(t) || !q.price || !Number.isFinite(v) || v<=0 || seen.has(k)) continue;
      seen.add(k);
      series.push({t,v,symbol:q.symbol,status:q.status});
    }
    series.sort((a,b)=>a.t-b.t);
    const raw=[...prior,...signals].sort((a,b)=>Date.parse(a.asof)-Date.parse(b.asof));
    const base=raw.at(-1), reaction=macro.find(x=>x.key==='impulse_monitor')?.payload||{};
    const current=reaction.current?.analysis_id===base?.id?reaction.current:null;
    const context=macro.find(x=>x.key==='directional_context')?.payload||null;
    const joinedContext=context?.analysis_id===base?.id?context:null;
    const byId=new Map(raw.map(x=>[x.id,x]));
    const all=[...raw];
    const transitions=[...(reaction.history||[])];
    // Keep an active suspension visible even if its transition is older
    // than the chart history retention. Never override a newer Sol analysis.
    if(current&&base&&current.transition_at&&
       ['effective_direction','risk','strength'].some(k=>current[k]!==base[k==='effective_direction'?'direction':k])&&
       !transitions.some(x=>x.analysis_id===base.id&&x.asof===current.transition_at)){
      transitions.push({analysis_id:base.id,asof:current.transition_at,direction:current.effective_direction,risk:current.risk,strength:current.strength,status:current.status,event_key:current.event_key,current_pct:current.current_pct});
    }
    const reasonLabels={POSSIBLY_ABSORBED:'Możliwe częściowe zdyskontowanie impulsu',OPPOSITE_REACTION:'Reakcja kontraktu przeciwna do przesłanki',RETRACED_REACTION:'Znaczna część pierwszej reakcji została cofnięta',ALIGNED_REACTION:'Zaobserwowano reakcję zgodną z przesłanką',CONTINUING_REACTION:'Dalsza zgodna reakcja kontraktu'};
    for(const x of transitions){
      const b=byId.get(x.analysis_id),t=Date.parse(x.asof);
      if(!b||!Number.isFinite(t)||t<Date.parse(b.asof))continue;
      const next=raw.find(y=>Date.parse(y.asof)>Date.parse(b.asof));
      if(next&&t>=Date.parse(next.asof))continue;
      const note=reasonLabels[x.status]||'Ocena dostępności i reakcji kontraktu';
      all.push({...b,id:'reaction:'+b.id+':'+x.asof,asof:x.asof,direction:x.direction,risk:x.risk,strength:x.strength,
        isReaction:true,analysisAsOf:b.asof,headline:x.direction==='NO_DATA'&&b.direction!=='NO_DATA'?'Sygnał wstrzymany — kontrola reakcji YM':note,
        reason:note+'. Obserwacja ceny nie dowodzi przyczyny ruchu. Ostatnia ocena informacyjna: '+b.reason});
    }
    all.sort((a,b)=>Date.parse(a.asof)-Date.parse(b.asof)||Number(!!a.isReaction)-Number(!!b.isReaction));
    const s=lastRun[0]?.summary || {};
    const watch=macro.find(x=>x.key==='macro_release_watch')?.payload||{};
    const cal=macro.find(x=>x.key==='macro_watch_calendar')?.payload||{};
    const upcoming=(cal.entries||[]).filter(x=>Date.parse(x.scheduled_at)>Date.now()).sort((a,b)=>Date.parse(a.scheduled_at)-Date.parse(b.scheduled_at)).slice(0,4).map(x=>({event:x.event,scheduled_at:x.scheduled_at,source:x.source}));
    const marketMove=await sessionMove(quotes[0],Date.now());
    return res.status(200).json({quotes:series,signals:all,latestQuote:quotes[0] || null,marketMove,
      run:lastRun[0]?{at:lastRun[0].captured_at,status:lastRun[0].status,analysis:s.analysis||null,
        architecture:s.architecture||null,packetDocuments:s.packet_documents??null,packetHeadlines:s.packet_headlines??null,packetOmitted:s.packet_omitted??null,unreviewed:s.unreviewed||0,selectionPending:s.selection_pending??null,watchCount:s.watch_count??null,pending:s.verification_pending||0,unverified:s.unverified||0,pendingGroups:s.pending_groups??null,quotaWait:s.verification_quota_wait??null,weightDate:s.weight_date??null,weightSource:s.weight_source??null,highPriority:s.high_priority_groups??null,budgetDeferred:!!(s.blocking_budget??s.budget_deferred),researchDeferred:!!s.research_deferred,budgetPolicy:s.budget_policy||null,informationCoverage:s.information_coverage||null,macroReserve:s.macro_budget_reserve||0,error:s.error||null,materiality:s.materiality_gate?{action:s.materiality_gate.action||null,reason:s.materiality_gate.reason||null,basis:s.materiality_gate.basis||null,heldCount:s.materiality_gate.held_count||0,cached:!!s.materiality_gate.cached}:null}:null,
      directionalContext:joinedContext,
      impulse:current?{at:current.at,status:current.status,raw:current.raw_scores||null,adjusted:current.adjusted_scores||null,effectiveDirection:current.effective_direction||null,initialPct:current.initial_pct??null,currentPct:current.current_pct??null,factor:current.factor??null,symbol:current.symbol||null,eventTime:current.event_time||null,suspended:!!current.suspended_until_new_analysis}:null,
      collector:collector[0]?{captured_at:collector[0].captured_at,status:collector[0].status,mode:collector[0].mode}:null,
      macro:{calendarAt:cal.at||null,calendarHealth:cal.health||{},upcoming,watch:{target:watch.target||null,status:watch.status||null,events:watch.events||0,completed_at:watch.completed_at||null}},serverTime:new Date().toISOString()});
  } catch {
    return res.status(503).json({error:'DATABASE'});
  }
};
