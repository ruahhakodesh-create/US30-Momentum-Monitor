const crypto = require('node:crypto');
const hash = s => crypto.createHash('sha256').update(s).digest();
function allowed(req) {
  const pw=process.env.DASHBOARD_PASSWORD;
  if (!pw) return false;
  const header=req.headers.authorization || '';
  if (!header.startsWith('Basic ')) return false;
  try {
    const value=Buffer.from(header.slice(6),'base64').toString('utf8');
    return crypto.timingSafeEqual(hash(value),hash('monitor:'+pw));
  } catch { return false; }
}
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
module.exports=async function handler(req,res) {
  res.setHeader('Cache-Control','private, no-store, max-age=0');
  res.setHeader('X-Content-Type-Options','nosniff');
  if (req.method!=='GET') return res.status(405).json({error:'METHOD'});
  if (!process.env.DASHBOARD_PASSWORD || !process.env.SUPABASE_URL || !process.env.SUPABASE_SECRET_KEY) {
    return res.status(503).json({error:'CONFIGURATION'});
  }
  if (!allowed(req)) return res.status(401).json({error:'AUTH'});
  try {
    const since=new Date(Date.now()-3*86400000).toISOString();
    const sigFields='id,asof,direction,strength,risk,headline,reason,sources';
    const [quotes,signals,prior,lastRun,collector]=await Promise.all([
      query('api_dashboard_quotes',{select:'captured_at,symbol,bar_end,price,status',captured_at:'gte.'+since,order:'captured_at.desc',limit:'1000'}),
      query('api_signals',{select:sigFields,asof:'gte.'+since,order:'asof.desc',limit:'1000'}),
      query('api_signals',{select:sigFields,asof:'lt.'+since,order:'asof.desc',limit:'1'}),
      query('api_monitor_runs',{select:'captured_at,status,summary',order:'captured_at.desc',limit:'1'}),
      query('collector_runs',{select:'captured_at,status,mode',order:'captured_at.desc',limit:'1'})
    ]);
    const seen=new Set(), series=[];
    for (const q of quotes) {
      const t=Date.parse(q.bar_end), v=Number(q.price), k=q.symbol+'|'+t;
      if (!q.symbol || !Number.isFinite(t) || !q.price || !Number.isFinite(v) || v<=0 || seen.has(k)) continue;
      seen.add(k);
      series.push({t,v,symbol:q.symbol,status:q.status});
    }
    series.sort((a,b)=>a.t-b.t);
    const all=[...prior,...signals].sort((a,b)=>Date.parse(a.asof)-Date.parse(b.asof));
    const s=lastRun[0]?.summary || {};
    return res.status(200).json({quotes:series,signals:all,latestQuote:quotes[0] || null,
      run:lastRun[0]?{at:lastRun[0].captured_at,status:lastRun[0].status,analysis:s.analysis||null,
        unreviewed:s.unreviewed||0,pending:s.verification_pending||0,unverified:s.unverified||0}:null,
      collector:collector[0]||null,serverTime:new Date().toISOString()});
  } catch {
    return res.status(503).json({error:'DATABASE'});
  }
};
