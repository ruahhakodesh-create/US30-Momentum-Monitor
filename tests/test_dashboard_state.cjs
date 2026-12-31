// Exercise the real protected API with a mocked data transport.
const assert=require('node:assert/strict');
const handler=require('../dashboard/api/state.js');
process.env.SUPABASE_URL='https://test.invalid';
process.env.SUPABASE_SECRET_KEY='synthetic';
process.env.VERCEL_ENV='production';
Date.now=()=>Date.parse('2026-12-22T16:05:00Z');
const t0=new Date(Date.now()-3600000).toISOString();
const t1=new Date(Date.now()-1800000).toISOString();
const t2=new Date(Date.now()-900000).toISOString();
const base={id:'a',asof:t0,direction:'UP',risk:'LOW',strength:'STRONG',headline:'Fakt',reason:'Potwierdzona informacja',sources:['https://example.com']};
let context={analysis_id:'a',bias:'UP',state:'BACKGROUND_INTACT',analysis_at:t0};
let rows=[base],ctl={current:{analysis_id:'a',at:t1,transition_at:t1,effective_direction:'NO_DATA',risk:'HIGH',strength:'UNKNOWN',status:'OPPOSITE_REACTION',market_comparison:{status:'OPPOSITE',direction:'UP',observation:{status:'OK',pct:-.4,symbol:'OANDA:US30USD'}},market_observations:{last_hour:{status:'OK',pct:-.4,symbol:'OANDA:US30USD'}},suspended_until_new_analysis:true,raw_scores:{combined:{net:.3}},adjusted_scores:{combined:{net:.3}}},history:[{analysis_id:'a',asof:t1,direction:'NO_DATA',risk:'HIGH',strength:'UNKNOWN',status:'OPPOSITE_REACTION'}]};
global.fetch=async input=>{
 const u=new URL(input),table=u.pathname.split('/').at(-1);
 let value=[];
 if(table==='api_signals'&&u.searchParams.get('asof').startsWith('gte.'))value=rows;
 if(table==='market_snapshots')value=[{captured_at:'2026-12-22T15:55:00Z',payload:{quotes:{'OANDA:US30USD':{provider:'Dashboard vision (OANDA)',status:'VISION_QUOTE',close:50170,observed_at:'2026-12-22T15:55:00Z'}}}}];
 if(table==='api_price_bars'){
   assert.equal(u.searchParams.get('symbol'),'eq.YMH27.CBT');
   assert.equal(u.searchParams.get('bar_end'),'eq.2026-12-22T08:00:00.000Z');
   value=[{symbol:'YMH27.CBT',bar_end:'2026-12-22T08:00:00Z',price:'50310'}];
 }
 if(table==='api_monitor_control')value=[{key:'impulse_monitor',payload:ctl},{key:'directional_context',payload:context}];
 return {ok:true,json:async()=>value};
};
async function get(){
 let code=0,data=null;const res={setHeader(){},status(x){code=x;return this},json(x){data=x;return x}};
 await handler({method:'GET'},res);assert.equal(code,200);return data;
}
(async()=>{
 let data=await get();
 assert.equal(data.marketMove,undefined);
 assert.equal(data.latestQuote.symbol,'OANDA:US30USD');
 assert.equal(data.latestQuote.price,50170);
 assert.equal(data.signals.at(-1).direction,'NO_DATA');
 assert.equal(data.signals.at(-1).isReaction,true);
 assert.equal(data.signals.at(-1).analysisAsOf,t0);
 assert.equal(data.impulse.suspended,true);
 assert.equal(data.impulse.marketComparison.status,'OPPOSITE');
 assert.equal(data.impulse.marketObservations.last_hour.pct,-.4);
 assert.equal(data.signals[0].direction,'UP');
 assert.equal(data.directionalContext.bias,'UP');
 assert.equal(data.directionalContext.analysis_at,t0);
 // History expiry must not revive the original signal.
 ctl.history=[];data=await get();assert.equal(data.signals.at(-1).direction,'NO_DATA');
 // A new information analysis wins over stale reaction state.
 rows=[base,{...base,id:'b',asof:t2,direction:'DOWN'}];
 data=await get();assert.equal(data.signals.at(-1).direction,'DOWN');assert.equal(data.impulse,null);assert.equal(data.directionalContext,null);
 Date.now=()=>Date.parse('2026-12-25T11:00:00Z');data=await get();
 assert.equal(data.marketHoliday.name,'Boże Narodzenie');
 Date.now=()=>Date.parse('2026-12-28T08:00:00Z');data=await get();assert.equal(data.marketHoliday,null);
 console.log('PASS reaction transitions, history expiry, newer information analysis');
})().catch(e=>{console.error(e);process.exit(1)});
