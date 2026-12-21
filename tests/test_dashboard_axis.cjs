// Run actual dashboard script in a minimal DOM, without network or secrets.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const code=fs.readFileSync('dashboard/index.html','utf8').split('<script>')[1].split('</script>')[0];
class Node {
 constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.style={};this.events={};this.clientWidth=1280;this.clientHeight=500;this.textContent='';}
 setAttribute(k,v){this.attrs[k]=String(v)}
 append(n){this.children.push(n)}
 replaceChildren(){this.children=[]}
 addEventListener(k,f){this.events[k]=f}
 getBoundingClientRect(){return {left:0,top:0}}
}
const nodes={};
const ctx=vm.createContext({document:{getElementById:id=>nodes[id]??=new Node(id),createElementNS:(_,tag)=>new Node(tag),createElement:tag=>new Node(tag)},ResizeObserver:class{observe(){}},fetch:()=>new Promise(()=>{}),setInterval:()=>{},Intl,URL,console});
vm.runInContext(code,ctx);
const fri=Date.parse('2026-12-18T21:00:00Z'),sun=Date.parse('2026-12-20T23:00:00Z'),minute=60000;
const q=[{t:fri-10*minute,v:50000,symbol:'YM'},{t:fri,v:50010,symbol:'YM'},{t:sun,v:50050,symbol:'YM'},{t:sun+10*minute,v:50070,symbol:'YM'}];
ctx.fixture={quotes:q,signals:[{id:'a',asof:new Date(fri).toISOString(),direction:'NO_DATA'}],serverTime:new Date(sun+10*minute).toISOString()};
const result=vm.runInContext('makeTimeScale(fixture.quotes[0].t,fixture.quotes.at(-1).t,fixture.quotes)',ctx);
assert.equal(result.gaps.length,1);
assert.equal(result.total,35*minute);
assert.equal(result.forward(sun)-result.forward(fri),15*minute);
for(const p of q)assert.equal(result.inverse(result.forward(p.t)),p.t);
vm.runInContext('data=fixture;render()',ctx);
let paths=nodes.svg.children.filter(n=>n.tag==='path');
assert.equal(paths.filter(n=>n.attrs.class==='market').length,1);
assert.equal((paths.find(n=>n.attrs.class==='market').attrs.d.match(/M/g)||[]).length,2);
assert.equal(paths.filter(n=>n.attrs.class==='signal').length,0);
assert.ok(nodes.svg.children.some(n=>n.textContent==='AI: brak wiarygodnego kierunku'));
assert.equal(nodes.gapLegend.hidden,false);
ctx.fixture.signals=[{id:'a',asof:new Date(fri).toISOString(),direction:'UP',headline:'Test'}, {id:'b',asof:new Date(sun).toISOString(),direction:'DOWN',headline:'Test'}];
vm.runInContext('data=fixture;render()',ctx);
paths=nodes.svg.children.filter(n=>n.tag==='path');
assert.equal(paths.filter(n=>n.attrs.class==='signal').length,2);
assert.equal(nodes.svg.children.filter(n=>n.attrs.class==='marker').length,2);
assert.ok(paths.every(n=>!/NaN|Infinity/.test(n.attrs.d)));
console.log('PASS session timeline, real gaps, NO_DATA and directional trace');
