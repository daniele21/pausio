/* Unit tests with DOM test doubles. These deliberately do not verify browser layout. */
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const source = readFileSync(join(__dirname,'Pausio-Atomic-Graphics.html'),'utf8').match(/<script>([\s\S]*?)<\/script>/)[1];
const sandbox = vm.createContext({console});
vm.runInContext(`
class Node {
 constructor(tag='div'){this.tag=tag;this.children=[];this.dataset={};this.style={setProperty:(k,v)=>this.style[k]=v};this.attributes={};this.classList={add:()=>{}}}
 append(...nodes){this.children.push(...nodes)}
 setAttribute(k,v){this.attributes[k]=v}
 addEventListener(){}
}
const els = new Map();
const document = {
 createElement:(tag)=>new Node(tag),
 createTextNode:(text)=>({textContent:text}),
 querySelector:(selector)=>{if(!els.has(selector))els.set(selector,new Node());return els.get(selector)},
 querySelectorAll:()=>[]
};
const window={};
const cancelAnimationFrame=()=>{};
const requestAnimationFrame=()=>1;
const matchMedia=()=>({matches:false});
`,sandbox);
vm.runInContext(source,sandbox);
vm.runInContext(`
const {catalog,motion,palette,atom,motionAt}=window.PausioAtoms;
const assert=(ok,message)=>{if(!ok)throw new Error(message)};
assert(Object.keys(catalog).length===14,'atom count');
assert(Object.keys(motion).length===3,'motion count');
for(const id of Object.keys(catalog)){const n=atom(id);assert(n.dataset.atom===id,'render '+id)}
function rejects(f){try{f();return false}catch(e){return e instanceof TypeError}}
assert(rejects(()=>atom('bad')),'unknown atom');
assert(rejects(()=>atom('constructor')),'prototype key');
assert(rejects(()=>atom('heading',{text:'x'.repeat(45)})),'length limit');
assert(rejects(()=>atom('bar',{value:1.01})),'bar limit');
assert(rejects(()=>atom('number',{text:'42 ms'})),'numeric unit separation');
assert(atom('number',{text:'−42,5'}).textContent==='−42,5','signed localized number');
assert(rejects(()=>atom('bar',{value:NaN})),'non-finite');
assert(rejects(()=>atom('tag',{text:'Ok',markup:'<script>'})),'unknown field');
assert(rejects(()=>atom('emphasis',{text:'abc',highlight:'z'})),'missing highlight');
assert(rejects(()=>atom('emphasis',{text:'a a',highlight:'a'})),'ambiguous highlight');
const attack='<img src=x onerror=alert(1)>';
const n=atom('body',{text:attack});assert(n.textContent===attack&&n.children.length===0,'text not interpreted');
const bar=atom('bar',{value:0.64});assert(bar.style['--fraction']==='64%','bar exact');
for(const [id,m] of Object.entries(motion)){
 const n=atom('heading');motionAt(n,id,-1);assert(n.style.opacity===(id==='focus'?'1':'0'),'start '+id);
 motionAt(n,id,m.duration);assert(n.style.opacity==='1','end '+id);
 const s=n.style.transform;motionAt(n,id,m.duration+500);assert(n.style.transform===s,'clamp '+id);
 assert(rejects(()=>motionAt(n,id,Infinity)),'motion finite');
}
function lum(hex){const v=hex.match(/[0-9a-f]{2}/gi).map(x=>parseInt(x,16)/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);return v[0]*.2126+v[1]*.7152+v[2]*.0722}
for(const [theme,p] of Object.entries(palette))for(const k of ['ink','secondary','accent']){
 const a=lum(p.canvas),b=lum(p[k]),ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
 assert(ratio>=4.5,theme+' '+k+' contrast '+ratio.toFixed(2));console.log(theme,k,ratio.toFixed(2)+':1')
}
console.log('PASS 14 atoms, parameter boundaries, text injection, deterministic motion, 6 contrast checks');
`,sandbox);
