/* Unit tests with DOM test doubles. These deliberately do not verify browser layout. */
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const source = readFileSync(join(__dirname,'Pausio-Atomic-Graphics.html'),'utf8').match(/<script>([\s\S]*?)<\/script>/)[1];
const sandbox = vm.createContext({console});
vm.runInContext(`
const created=[];
class Node {
 constructor(tag='div'){this.tag=tag;this.children=[];this.dataset={};this.style={setProperty:(k,v)=>this.style[k]=v};this.attributes={};this.classList={add:()=>{}};created.push(this)}
 append(...nodes){this.children.push(...nodes)}
 setAttribute(k,v){this.attributes[k]=v}
 addEventListener(){}
}
const els = new Map();
const document = {
 createElement:(tag)=>new Node(tag),
 createTextNode:(text)=>({textContent:text}),
 querySelector:(selector)=>{if(!els.has(selector))els.set(selector,new Node());return els.get(selector)},
 querySelectorAll:(selector)=>selector===".stage"?created.filter(n=>n.className==="stage"):[]
};
const window={};
const cancelAnimationFrame=()=>{};
const requestAnimationFrame=()=>1;
const matchMedia=()=>({matches:false});
`,sandbox);
vm.runInContext(source,sandbox);
vm.runInContext(`
const {catalog,motion,profile,palette,atom,motionAt,setTheme}=window.PausioAtoms;
const assert=(ok,message)=>{if(!ok)throw new Error(message)};
assert(Object.keys(catalog).length===14,'atom count');
assert(Object.keys(motion).length===3,'motion count');
assert(profile.fonts.display==='Plus Jakarta Sans'&&profile.fonts.body==='Inter','brand typography');
assert(profile.width===1080&&profile.height===1920&&profile.grid===8&&profile.sizes.caption===66,'social profile');
assert(profile.safeArea.top===230&&profile.safeArea.right===162&&profile.safeArea.bottom===422&&profile.safeArea.left===72,'safe area baseline');
assert(palette.dark.canvas==='#07101f'&&palette.dark.accent==='#6f9cff'&&palette.light.ink==='#081333'&&palette.light.accent==='#145bff','official signal colors');
assert(motion.reveal.duration===150&&motion.rise.duration===280&&motion.focus.duration===280,'website motion durations');
assert(document.querySelectorAll('.stage').length===17,'stage count');
for(const theme of ['dark','light']){
 setTheme(theme);
 for(const stage of document.querySelectorAll('.stage'))assert(stage.dataset.theme===theme&&stage.style['--canvas']===palette[theme].canvas&&stage.style['--accent']===palette[theme].accent&&stage.style['--accent-soft']===palette[theme].accentSoft,'theme palette applied');
}
assert(atom('number',{text:'42',tone:'neutral'}).dataset.tone==='neutral','neutral number');
assert(atom('bar',{value:.42,tone:'neutral'}).dataset.tone==='neutral','neutral bar');
assert(rejects(()=>atom('bar',{value:.42,tone:'red'})),'reject arbitrary tone');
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
function contrast(a,b){const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)}
let checks=0;
for(const [theme,p] of Object.entries(palette)){
 for(const bg of ['canvas','panel'])for(const k of ['ink','body','secondary','accent']){
  const ratio=contrast(p[bg],p[k]);assert(ratio>=4.5,theme+' '+k+' on '+bg+' contrast '+ratio.toFixed(2));checks++;
 }
 const tag=contrast(p.accent,p.accentSoft);assert(tag>=4.5,theme+' tag contrast '+tag.toFixed(2));checks++;
 for(const k of ['accent','secondary']){const ratio=contrast(p[k],p.track);assert(ratio>=3,theme+' bar '+k+' '+ratio.toFixed(2));checks++}
 console.log(theme,'canvas accent contrast',contrast(p.accent,p.canvas).toFixed(2)+':1');
}
console.log('PASS 14 atoms, parameter boundaries, text injection, deterministic motion, '+checks+' contrast checks');
`,sandbox);
