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
  latestQuote:{price:'50344.0',bar_end:'2026-12-22T08:40:00Z',symbol:'YMH27.CBT',status:'OK'},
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

// Revised scoring: show the combined direction on the primary panel even if
// the daily pressure or observed reaction points the other way.
const revised={...weak,directionalContext:{...weak.directionalContext,scoring_method:'strength_cross_v2',state:'BACKGROUND_WEAKENED',bias:'UP',
  combined_direction:'UP',combined_known_direction:'UP',confirmed_direction:'UP',daily_direction:'DOWN',fundamental_direction:'UP',
  scores:{fundamental:{net:.3},daily:{net:-.1},combined:{net:.2,unknown_bound:0}}},
  impulse:{effectiveDirection:'NO_DATA',suspended:true,marketComparison:{status:'OPPOSITE',direction:'UP',observation:{...observed,pct:-.4}}}
};
v=ctx.view(revised);
assert.equal(v.direction,'WZROSTOWY');
assert.equal(v.confirmationValue,'RYNEK NIE POTWIERDZA');
assert.equal(v.verdict,'Osłabienie kierunku');
assert.equal(v.impulseValue,'PRZECIWNA');
assert.match(v.hint,/\+20,00 pkt/);
assert.match(v.fundNote,/\+30,00 pkt/);
assert.match(v.dailyNote,/−10,00 pkt|-10,00 pkt/);
v=ctx.view({...revised,run:{...revised.run,status:'BUDGET_LIMIT'}});
assert.equal(v.direction,'WSTRZYMANY');
const partialCross={...revised,directionalContext:{...revised.directionalContext,combined_direction:'NO_DATA',confirmed_direction:'NO_DATA',combined_known_direction:'DOWN',state:'REVERSAL_RISK',scores:{...revised.directionalContext.scores,combined:{net:-.0316,unknown_bound:.0455}}},impulse:{effectiveDirection:'NO_DATA',marketComparison:{status:'OPPOSITE',direction:'DOWN',observation:observed}}};
v=ctx.view(partialCross);
assert.equal(v.direction,'PRZEWAGA SPADKOWA');
assert.equal(v.directionTone,'gray');
assert.equal(v.confirmationValue,'RYNEK NIE POTWIERDZA');
assert.match(v.hint,/Brak potwierdzenia/);
v=ctx.view({...revised,directionalContext:{...revised.directionalContext,combined_direction:'NEUTRAL',combined_known_direction:'NEUTRAL',confirmed_direction:'NEUTRAL'},impulse:{marketComparison:{status:'NO_INFORMATION_BIAS',observation:observed}}});
assert.equal(v.direction,'NEUTRALNY');assert.equal(v.confirmationValue,'BRAK PRZEWAGI');
assert.equal(v.impulseValue,'BRAK KIERUNKU DO WERYFIKACJI');
v=ctx.view({...revised,impulse:{effectiveDirection:'UP',marketComparison:{status:'ALIGNED',direction:'DOWN',observation:observed}}});
assert.equal(v.confirmationValue,'NIEZWERYFIKOWANA CENĄ');
console.log('PASS revised combined direction, independent price validation, uncertainty');
