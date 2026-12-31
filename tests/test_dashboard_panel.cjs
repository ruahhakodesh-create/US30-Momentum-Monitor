const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync(require('node:path').join(__dirname,'../dashboard/index.html'),'utf8');
assert(!/<svg\b|<canvas\b|id="chart"|makeTimeScale\(/.test(html),'Charts must be removed');
const script=html.split('<script>')[1].split('</script>')[0].split('let loading=false;')[0];
const elements=new Map();
const node=()=>({dataset:{},hidden:false,textContent:'',children:[],replaceChildren(){this.children=[]},append(a){this.children.push(a)}});
const document={getElementById(id){if(!elements.has(id))elements.set(id,node());return elements.get(id)},createElement(){return node()}};
const ctx=vm.createContext({document,URL,Intl,Date,JSON,Number,console});
vm.runInContext(script+'\nthis.view=makeView;this.render=render;',ctx);
const now='2026-12-22T09:00:00Z', last='2026-12-21T19:04:00Z';
const data={
  serverTime:now,
  directionalContext:{analysis_id:'a',analysis_at:last,bias:'UP',state:'BACKGROUND_INTACT',fundamental_direction:'UP',daily_mix:'MIXED',risk:'HIGH',unknown_weight:.18606879,counterevidence:true},
  signals:[{id:'a',asof:last,direction:'NO_DATA',headline:'Zweryfikowana informacja',reason:'Uzasadnienie',sources:['https://example.com/fact','javascript:alert(1)']}],
  impulse:{effectiveDirection:'NO_DATA',status:'NO_DIRECTION',suspended:false},
  run:{at:'2026-12-22T08:47:00Z',status:'BACKLOG',analysis:'NO_NEW_MATERIAL_INFORMATION',unreviewed:257,pending:154,informationCoverage:{covered_count:30,source_gap_tickers:[]}},
  latestQuote:{price:'50344.0',bar_end:'2026-12-22T08:40:00Z',symbol:'OANDA:US30USD',status:'VISION_QUOTE'},
  macro:{upcoming:[{event:'GDP',scheduled_at:'2026-12-23T13:30:00Z',source:'https://example.com/schedule'}]}
};
let v=ctx.view(data);
assert.equal(v.direction,'BRAK SYGNAŁU');assert.equal(v.directionTone,'gray');
assert.equal(v.verdict,'Brak potwierdzonego odwrócenia');
assert.equal(v.risk,'WYSOKIE');assert.equal(v.riskTone,'red');
assert.equal(v.daily,'MIESZANE');assert.equal(v.dailyTone,'gray');
assert.match(v.unknown,/18,61/);assert.equal(v.impulseValue,'NIEUSTALONY');
assert.equal(v.coverageValue,'30/30');assert.equal(v.queueValue,'411');
const selected=ctx.view({...data,run:{...data.run,unreviewed:2,selectionPending:3,pending:4,watchCount:248,unverified:22}});
assert.equal(selected.queueValue,'9');assert.match(selected.queueNote,/5 do selekcji · 4 do weryfikacji · 248 obserwowanych · 22 niepotwierdzonych/);
const grouped=ctx.view({...data,run:{...data.run,unreviewed:2,selectionPending:1,pending:20,pendingGroups:3,quotaWait:1,weightDate:'2026-12-21',watchCount:248}});
assert.equal(grouped.queueValue,'6');assert.match(grouped.queueNote,/3 do weryfikacji \(20 nagłówków\).*1 czeka na limit wyszukiwania/);assert.equal(grouped.weightDate,'Wagi: zamknięcie 21.12.2026');
assert.match(v.analysisAt,/21\.12/);assert.match(v.checkedAt,/22\.12/);
ctx.render(data);
assert.equal(elements.get('directionText').textContent,'BRAK SYGNAŁU');
assert.equal(elements.get('hero').dataset.tone,'gray');
assert.equal(elements.get('sources').children.length,1);
assert.equal(elements.get('notice').hidden,true);
v=ctx.view({...data,directionalContext:{...data.directionalContext,bias:'NEUTRAL',state:'REVERSAL_RISK'}});
assert.equal(v.verdictTone,'gray');assert.equal(v.directionTone,'gray');assert.equal(v.verdict,'Bieżące informacje podważają tło');
v=ctx.view({...data,directionalContext:{...data.directionalContext,bias:'DOWN',state:'OPPOSITE_EVIDENCE'},impulse:{effectiveDirection:'NO_DATA',suspended:true}});
assert.equal(v.direction,'WSTRZYMANY');assert.equal(v.directionTone,'gray');assert.equal(v.impulseValue,'WSTRZYMANY');
v=ctx.view({...data,run:{...data.run,status:'PAUSED',analysis:'OUTSIDE_ANALYSIS_WINDOW',informationCoverage:null}});
assert.equal(v.status,'Poza godzinami analiz');assert.equal(v.queueValue,'—');assert.match(v.notice,/wstrzymane/);
v=ctx.view({...data,run:{...data.run,status:'BUDGET_LIMIT'}});
assert.equal(v.statusTone,'red');assert.match(v.notice,/limitu API/);assert.equal(v.direction,'WSTRZYMANY');assert.equal(v.directionTone,'gray');
v=ctx.view({...data,run:{...data.run,at:'2026-12-22T07:00:00Z'}});
assert.equal(v.status,'Brak świeżego sprawdzenia');assert.equal(v.direction,'WSTRZYMANY');
v=ctx.view({...data,marketMove:{symbol:data.latestQuote.symbol,latestAt:data.latestQuote.bar_end,points:-140,pct:-140/50310}});
assert.equal(v.moveText,undefined);assert.equal(v.verdict,'Brak potwierdzonego odwrócenia');
assert.equal(v.direction,'BRAK SYGNAŁU');
v=ctx.view({...data,directionalContext:{...data.directionalContext,confirmed_direction:'UP'},impulse:{effectiveDirection:'UP',status:'ALIGNED_REACTION'}});
assert.equal(v.direction,'WZROSTOWY');assert.equal(v.directionTone,'green');
v=ctx.view({...data,directionalContext:{...data.directionalContext,confirmed_direction:'UP'},impulse:{effectiveDirection:'UP',status:'ALIGNED_REACTION'},run:{...data.run,status:'BUDGET_LIMIT'}});
assert.equal(v.direction,'WSTRZYMANY');assert.equal(v.directionTone,'gray');
v=ctx.view({...data,serverTime:'2026-12-26T11:00:00Z',run:{...data.run,status:'OK',at:'2026-12-26T10:59:00Z'}});
assert.equal(v.status,'Poza godzinami analiz');assert.equal(v.direction,'WSTRZYMANY');
for(const [date,hour,next] of [['2026-12-23','20','21'],['2026-07-22','19','20']]){
  v=ctx.view({...data,serverTime:date+'T'+hour+':03:00Z',run:{...data.run,status:'OK',at:date+'T'+hour+':02:00Z'}});
  assert.notEqual(v.status,'Poza godzinami analiz');
  v=ctx.view({...data,serverTime:date+'T'+next+':00:00Z',run:{...data.run,status:'OK',at:date+'T'+hour+':59:00Z'}});
  assert.equal(v.status,'Poza godzinami analiz');assert.equal(v.direction,'WSTRZYMANY');
}
v=ctx.view({...data,serverTime:'2026-12-25T11:00:00Z',marketHoliday:{day:'2026-12-25',name:'Boże Narodzenie'},run:{...data.run,status:'OK',at:'2026-12-25T10:59:00Z'}});
assert.equal(v.status,'Przerwa świąteczna');assert.equal(v.direction,'WSTRZYMANY');assert.equal(v.statusTone,'gray');assert.match(v.notice,/Boże Narodzenie/);
v=ctx.view({...data,directionalContext:null});
assert.equal(v.direction,'OCZEKIWANIE');assert.equal(v.unknown,'—');assert.equal(v.risk,'—');
v=ctx.view({});
assert.equal(v.quote,'—');assert.equal(v.queueValue,'—');assert.equal(v.analysisAt,'—');
v=ctx.view({...data,directionalContext:{...data.directionalContext,confirmed_direction:'UP'},impulse:{effectiveDirection:'UP',status:'ALIGNED_REACTION'},run:{...data.run,status:'BACKLOG',researchDeferred:true,highPriority:4}});
assert.equal(v.status,'Weryfikacja ograniczona');assert.equal(v.direction,'BRAK SYGNAŁU');assert.equal(v.verdict,'Ryzyko nierozstrzygnięte');
v=ctx.view({...data,directionalContext:{...data.directionalContext,combined_direction:'DOWN'}});assert.equal(v.direction,'BRAK SYGNAŁU');assert.equal(v.impulseValue,'NIEUSTALONY');
// Unconfirmed balances must not be displayed as a directional signal.
const weak={...data,directionalContext:{...data.directionalContext,bias:'NEUTRAL',state:'REVERSAL_RISK',
  daily_direction:'NO_DATA',combined_direction:'NO_DATA',confirmed_direction:'NO_DATA',unknown_weight:.1648,
  scores:{daily:{net:-.0208,unknown_bound:.1648},combined:{net:-.0034,unknown_bound:.1648}}},
  run:{...data.run,status:'OK',architecture:'hourly_information_v1'}};
v=ctx.view(weak);
assert.equal(v.direction,'BRAK SYGNAŁU');assert.equal(v.confirmationValue,'NIEUSTALONE');
assert.equal(v.directionTone,'gray');assert.equal(v.impulseValue,'NIEUSTALONY');assert.match(v.unknown,/16,48/);
assert.equal(v.verdict,'Bieżące informacje podważają tło');ctx.render(weak);
assert.equal(elements.get('confirmationValue').textContent,'NIEUSTALONE');
v=ctx.view({...weak,directionalContext:{...weak.directionalContext,scores:{daily:{net:.02},combined:{net:-.01}}}});
assert.equal(v.direction,'NIEJEDNOZNACZNY');assert.equal(v.directionTone,'gray');assert.equal(v.confirmationValue,'NIEUSTALONE');
v=ctx.view({...weak,run:{...weak.run,status:'BUDGET_LIMIT'}});
assert.equal(v.direction,'WSTRZYMANY');assert.equal(v.directionTone,'gray');assert.equal(v.confirmationValue,'NIEAKTUALNE');assert.match(v.hint,/Brak aktualnego potwierdzenia/);
v=ctx.view({...weak,directionalContext:{...weak.directionalContext,scores:{daily:{net:0},combined:{net:-.01}}}});
assert.equal(v.direction,'BRAK SYGNAŁU');
v=ctx.view({...weak,directionalContext:{...weak.directionalContext,scores:{daily:{net:.02},combined:{net:.01}}}});
assert.equal(v.direction,'BRAK SYGNAŁU');assert.equal(v.confirmationValue,'NIEUSTALONE');
v=ctx.view({...weak,directionalContext:{...weak.directionalContext,confirmed_direction:'DOWN',combined_direction:'DOWN',daily_direction:'DOWN'},impulse:{effectiveDirection:'DOWN',status:'ALIGNED_REACTION'}});
assert.equal(v.direction,'SPADKOWY');assert.equal(v.confirmationValue,'POTWIERDZONE INFORMACYJNIE');assert.equal(v.impulseValue,'SPADKOWY');
console.log('PASS clear two-horizon dashboard, actual risk, empty data, reversal warning, paused/stale/budget/live states, safe sources');

// The reported failure: a negative information balance, NO_DATA and an actual
// upward YM move. No short signal, no automatic long signal, no price prediction.
const observed={status:'OK',pct:.3761,from:'2026-12-22T07:55:00Z',to:'2026-12-22T08:55:00Z'};
const opposed={...weak,impulse:{effectiveDirection:'NO_DATA',status:'NO_DOMINANT_INDEX_EVENT',marketComparison:{status:'OPPOSITE',direction:'DOWN',observation:observed}},
  directionalContext:{...weak.directionalContext,daily_direction:'DOWN'}};
v=ctx.view(opposed);
assert.equal(v.direction,'RYNEK PRZECIWNY');
assert.equal(v.directionTone,'gray');
assert.equal(v.confirmationValue,'RYNEK NIE POTWIERDZA');
assert.match(v.hint,/spadkowy/i);
assert.match(v.hint,/\+0,38%/);
assert.equal(v.impulseValue,'NIEPOTWIERDZONY');
assert.equal(v.daily,'PRZEWAGA SPADKOWA');
assert.equal(v.verdict,'Impuls niepotwierdzony przez rynek');
v=ctx.view({...opposed,run:{...opposed.run,status:'BUDGET_LIMIT'}});
assert.equal(v.direction,'WSTRZYMANY');
v=ctx.view({...opposed,impulse:{...opposed.impulse,effectiveDirection:'DOWN'},directionalContext:{...opposed.directionalContext,confirmed_direction:'DOWN',combined_direction:'DOWN'}});
assert.equal(v.direction,'RYNEK PRZECIWNY');

// The previous policy is explicitly marked as historical until new analysis.
const revised={...weak,directionalContext:{...weak.directionalContext,scoring_method:'strength_cross_v2',signal_policy:'documented_active_v1',state:'BACKGROUND_WEAKENED',bias:'UP',
  combined_direction:'UP',combined_known_direction:'UP',confirmed_direction:'NEUTRAL',daily_direction:'DOWN',fundamental_direction:'UP',
  scores:{fundamental:{net:.3},daily:{net:-.10,unknown_bound:.02},combined:{net:.2,unknown_bound:0}}},
  impulse:{effectiveDirection:'NO_DATA',suspended:true,marketComparison:{status:'OPPOSITE',direction:'UP',window:'since_bias',observation:{...observed,pct:-.4}}}
};
v=ctx.view(revised);
assert.equal(v.direction,'OCZEKIWANIE NA NOWĄ OCENĘ');assert.equal(v.directionTone,'gray');assert.equal(v.confirmationValue,'POPRZEDNIA METODA');
assert.match(v.hint,/-10,00 pkt/);assert.match(v.fundNote,/\+30,00 pkt/);
// The primary value is the SERVER-CALCULATED session_direction, not
// a UI sign flip, price movement, active verdict or the combined score.
const current={...revised,directionalContext:{...revised.directionalContext,signal_policy:'current_pressure_v1',signal_basis:'ACTIVE',confirmed_direction:'DOWN',bias:'DOWN',session_direction:'DOWN',session_known_direction:'DOWN',state:'SESSION_CONTRARY_BACKGROUND'},
 impulse:{effectiveDirection:'DOWN',marketComparison:{status:'ALIGNED',direction:'DOWN',observation:{...observed,pct:-.4}}}};
v=ctx.view(current);
assert.equal(v.direction,'SPADKOWY');assert.equal(v.directionTone,'red');assert.equal(v.confirmationValue,'UDOKUMENTOWANY');
assert.equal(v.impulseValue,'ZGODNA');assert.equal(v.impulseTone,'green');assert.equal(v.verdict,'Przeciwstawne horyzonty');assert.match(v.hint,/-10,00 pkt/);
v=ctx.view({...current,impulse:{effectiveDirection:'NO_DATA',suspended:true,marketComparison:{status:'OPPOSITE',direction:'DOWN',observation:observed}}});
assert.equal(v.direction,'SPADKOWY');assert.equal(v.directionTone,'red');assert.equal(v.impulseValue,'PRZECIWNA');
v=ctx.view({...current,run:{...current.run,status:'BUDGET_LIMIT'}});
assert.equal(v.direction,'WSTRZYMANY');assert.equal(v.directionTone,'gray');assert.equal(v.impulseValue,'WSTRZYMANA');
const pressure={...current,directionalContext:{...current.directionalContext,signal_basis:'PRESSURE_ONLY',confirmed_direction:'NEUTRAL'}};
v=ctx.view(pressure);
assert.equal(v.direction,'SPADKOWY');assert.equal(v.confirmationValue,'BRAK MATERIALNEGO IMPULSU');assert.equal(v.impulseValue,'ZGODNA');
v=ctx.view({...pressure,impulse:null});assert.equal(v.direction,'SPADKOWY');assert.equal(v.impulseValue,'NIEDOSTĘPNA');
v=ctx.view({...pressure,impulse:{marketComparison:{status:'ALIGNED',direction:'UP',observation:observed}}});assert.equal(v.direction,'SPADKOWY');assert.equal(v.impulseValue,'NIEDOSTĘPNA');
// Exact reported 30 Dec 16:03 scores. Price data from the previous combined
// policy cannot be presented as confirmation of the newly assessed pressure.
const reported={...pressure,directionalContext:{...pressure.directionalContext,risk:'ELEVATED',scores:{fundamental:{net:.1603},daily:{net:-.0569,unknown_bound:.0306},combined:{net:.1238,unknown_bound:.0306}},unknown_weight:.0306},
 run:{...pressure.run,at:'2026-12-30T15:03:52Z'},serverTime:'2026-12-30T15:08:00Z',
 impulse:{effectiveDirection:'NEUTRAL',risk:'HIGH',marketComparison:{status:'UNAVAILABLE',direction:'DOWN'},marketObservations:{last_hour:{...observed,pct:-.13}}}};
v=ctx.view(reported);ctx.render(reported);
assert.equal(v.direction,'SPADKOWY');assert.match(v.hint,/-5,69 pkt/);assert.equal(v.impulseValue,'NIEDOSTĘPNA');assert.match(v.impulseNote,/-0,13%/);assert.equal(v.risk,'PODWYŻSZONE');assert.match(v.unknown,/3,06/);
assert.equal(elements.get('directionText').textContent,'SPADKOWY');
const up={...reported,directionalContext:{...reported.directionalContext,bias:'UP',session_direction:'UP',session_known_direction:'UP',fundamental_direction:'DOWN',combined_direction:'DOWN',state:'SESSION_CONTRARY_BACKGROUND',scores:{fundamental:{net:-.2},daily:{net:.0569,unknown_bound:.03},combined:{net:-.12}}},impulse:{marketComparison:{status:'MIXED',direction:'UP',observation:observed}}};
v=ctx.view(up);assert.equal(v.direction,'WZROSTOWY');assert.equal(v.directionTone,'green');assert.equal(v.impulseValue,'MIESZANA');
const unresolved={...reported,directionalContext:{...reported.directionalContext,bias:'NO_DATA',session_direction:'NO_DATA',state:'SESSION_UNRESOLVED',scores:{daily:{net:-.0569,unknown_bound:.0723},combined:{net:.096}}}};
v=ctx.view(unresolved);assert.equal(v.direction,'NIEUSTALONY');assert.match(v.hint,/-5,69 pkt/);assert.equal(v.directionTone,'gray');assert.equal(v.impulseValue,'BRAK KIERUNKU DO PORÓWNANIA');
const neutral={...reported,directionalContext:{...reported.directionalContext,bias:'NEUTRAL',session_direction:'NEUTRAL',session_known_direction:'NEUTRAL',state:'SESSION_NO_PRESSURE',scores:{daily:{net:0,unknown_bound:0},combined:{net:.16}}}};
v=ctx.view(neutral);assert.equal(v.direction,'NEUTRALNY');assert.equal(v.directionTone,'gray');
v=ctx.view({...reported,run:{...reported.run,status:'ERROR'}});assert.equal(v.direction,'WSTRZYMANY');
v=ctx.view({...reported,run:{...reported.run,at:'2026-12-30T08:03:00Z'}});assert.equal(v.direction,'WSTRZYMANY');
v=ctx.view({...reported,run:{...reported.run,analysis:'NO_SOURCE_DATA'}});assert.equal(v.direction,'NIEUSTALONY');
const transitioned={...reported,signals:[{id:'a',direction:'NEUTRAL',headline:'Informacje'},{id:'r',isReaction:true,direction:'NO_DATA',headline:'Sygnał wstrzymany'}]};
v=ctx.view(transitioned);assert.equal(v.latest.headline,'Informacje');assert.equal(v.direction,'SPADKOWY');
console.log('PASS current information pressure, reported 16:03 case, uncertainty, price separation, stale/budget safeguards');

// TradingView is display-only, and its instrument must remain distinct from the YM analysis input.
const widget=html.match(/<script[^>]+src="https:\/\/s3\.tradingview\.com\/external-embedding\/embed-widget-advanced-chart\.js"[^>]*>([\s\S]*?)<\/script>/);
assert.ok(widget,'TradingView chart embed is missing');
const settings=JSON.parse(widget[1]);
assert.equal(settings.symbol,'OANDA:US30USD');assert.equal(settings.interval,'5');assert.equal(settings.timezone,'Europe/Warsaw');assert.equal(settings.theme,'dark');assert.equal(settings.style,'2');assert.equal(settings.allow_symbol_change,false);assert.match(html,/nie jest notowaniem kontraktu YM/);
assert.match(html,/class="reaction-summary"/);
console.log('PASS US30 CFD display widget and reaction panel');

// A real channel outage and zero unresolved directional impact are different.
const separated={...data,run:{...data.run,status:'OK',architecture:'hourly_information_v1',informationCoverage:{covered_count:30,source_gap_tickers:[],source_limit_method:'measured_channel_redundancy_v1',limited_channel_weight:.4123,limited_channel_tickers:['CAT','HD'],source_gap_weight:0,broad_limited_channels:['broad_macro']}},directionalContext:{...data.directionalContext,scoring_method:'strength_cross_v2',signal_policy:'current_pressure_v1',state:'SESSION_CONTRARY_BACKGROUND',session_direction:'DOWN',session_known_direction:'DOWN',daily_direction:'DOWN',scores:{daily:{net:-.0706,unknown_bound:0},fundamental:{net:.05}},assessment_method:'independent_source_v1',pressure_change:{previous_at:last,delta:0,changed_tickers:[],weights_changed:false}}};
v=ctx.view(separated);assert.match(v.unknown,/0,00/);assert.match(v.sourceLimitsValue,/41,23/);assert.equal(v.sourceLimitsTone,'red');assert.match(v.sourceLimitsNote,/2\/30.*0,00.*1\./);assert.match(v.pressureChangeNote,/bilans bez zmiany.*0\/30/);
ctx.render(separated);assert.match(elements.get('sourceLimitsValue').textContent,/41,23/);assert.equal(elements.get('pressureChangeNote').hidden,false);
v=ctx.view({...separated,run:{...separated.run,informationCoverage:{covered_count:30}}});assert.equal(v.sourceLimitsValue,'—');
console.log('PASS independent assessment comparison and separate measured source limitations');

const incomplete=ctx.view({...separated,run:{...separated.run,status:'ERROR',error:'Incomplete model response hourly_analysis max_output_tokens'}});
assert.equal(incomplete.status,'Nieukończona analiza AI');assert.equal(incomplete.direction,'WSTRZYMANY');assert.match(incomplete.notice,/limit długości odpowiedzi/);assert.equal(incomplete.statusTone,'red');
console.log('PASS incomplete response is explicitly stale, not current pressure');
