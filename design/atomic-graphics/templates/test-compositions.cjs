const assert=require('node:assert/strict');
const {catalog,compile,html}=require('./compositions.cjs');
const fixtures=[
  {template:'editorial-hook',theme:'dark',duration_ms:2500,values:{line1:'Una nuova idea',line2:'da verificare.'}},
  {template:'worked-example',theme:'dark',duration_ms:5000,values:{context:'Esempio',line1:'Un input valido',line2:'produce un esito.',expression:'A + B',result:'Verificato'}},
  {template:'evidence-metric',theme:'dark',duration_ms:4000,values:{context:'Dato dimostrativo',value:'42',unit:'ms / richiesta',insight:'Tempo di risposta',source:'Fonte: fixture sintetica'}}
];
assert.equal(Object.keys(catalog).length,3);
for (const fixture of fixtures) for(const theme of ['dark','light']){
 const f={...fixture,theme}, scene=compile(f), markup=html(scene);
 assert.deepEqual(scene,compile(f));
 assert.match(markup,/data-composition-id="main"/);
 assert.match(markup,/window\.__timelines\.main=tl/);
 assert.match(markup,new RegExp('data-duration="'+(f.duration_ms/1000)+'"'));
 assert.ok(!markup.includes('https:'));
 assert.ok(!markup.includes('http:'));
 assert.equal(scene.nodes.filter(n=>n.enter>0).length,f.template==='editorial-hook'?0:f.template==='worked-example'?2:1);
 assert.ok(scene.nodes.every(n=>n.x+n.w<=scene.width&&n.y+n.h<=scene.height));
}
assert.deepEqual(compile({...fixtures[1],beats:{expression_ms:800,result_ms:2200}}).nodes.filter(n=>n.enter).map(n=>n.enter),[800,2200]);
const h=compile(fixtures[0]);
assert.deepEqual(h.placement,{x_pct:15,y_pct:13,width_pct:56});
const x=(1080-h.width)*h.placement.x_pct/100,y=(1920-h.height)*h.placement.y_pct/100;
assert.ok(x>=71&&x+h.width<=918&&y>=225&&y+h.height<500);
const attack={...fixtures[0],values:{line1:'<img onerror=alert(1)>',line2:'Testo'}};
const markup=html(compile(attack));
assert.ok(markup.includes('&lt;img onerror=alert(1)&gt;'));
assert.ok(!markup.includes('<img onerror'));
for(const f of [
 {...fixtures[0],template:'constructor'},
 {...fixtures[0],theme:'__proto__'},
 {...fixtures[0],duration_ms:0},
 {...fixtures[0],values:{...fixtures[0].values,external_url:'https://example.com'}},
 {...fixtures[0],values:{...fixtures[0].values,line1:'x'.repeat(45)}},
 {...fixtures[0],values:{...fixtures[0].values,line1:'x\ny'}},
 {...fixtures[2],values:{...fixtures[2].values,value:'42 ms'}},
 {...fixtures[0],html:'<script>'},
 {...fixtures[1],beats:{expression_ms:3000,result_ms:1000}},
 {...fixtures[1],beats:{expression_ms:1000,result_ms:4800}}
])assert.throws(()=>compile(f));
console.log('PASS 3 template recipes × 2 themes, deterministic geometry, placement, escaping, bounded input');
