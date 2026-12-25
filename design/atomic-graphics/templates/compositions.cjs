/* Design-lab compiler: typed values -> atomic scene model -> HyperFrames HTML.
 * No general-purpose HTML, CSS, JS, paths or executable input. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname,'..','Pausio-Atomic-Graphics.html'),'utf8');
const registry = source.match(/const freeze = Object.freeze;[\s\S]*?(?=  function textValue)/)[0];
const {atoms, palette, profile, motion} = vm.runInNewContext(registry+';({atoms,palette,profile,motion});');
const catalog = Object.freeze({
  'editorial-hook': {fields:{line1:'heading',line2:'emphasis'},duration:[1200,4000],placement:'image'},
  'worked-example': {fields:{context:'label',line1:'heading',line2:'heading',expression:'body',result:'tag'},duration:[3000,8000],placement:'full_frame'},
  'evidence-metric': {fields:{context:'label',value:'number',unit:'unit',insight:'heading',source:'reference'},duration:[3000,8000],placement:'full_frame'}
});
const esc = s => s.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
function compile(input) {
  if(!input || typeof input!=='object' || Array.isArray(input) ||
     !['duration_ms,template,theme,values','beats,duration_ms,template,theme,values'].includes(Object.keys(input).sort().join(','))) throw Error('Invalid recipe fields');
  const {template,theme,duration_ms,values} = input;
  if(!Object.hasOwn(catalog,template) || !Object.hasOwn(palette,theme)) throw Error('Unknown template/theme');
  const spec=catalog[template];
  if(!Number.isInteger(duration_ms)||duration_ms<spec.duration[0]||duration_ms>spec.duration[1])throw Error('Duration out of bounds');
  if(!values || typeof values!=='object' || Array.isArray(values)||Object.keys(values).sort().join(',')!==Object.keys(spec.fields).sort().join(','))throw Error('Invalid values');
  for(const [key,atom] of Object.entries(spec.fields)){
    const value=values[key]; if(typeof value!=='string'||value.trim()!==value||!value||[...value].length>atoms[atom].max||/[\u0000-\u001f\u007f]/u.test(value))throw Error('Invalid '+key);
    if(atom==='number'&&!/^[+−-]?[0-9]+(?:[.,][0-9]+)?$/u.test(value))throw Error('Invalid number');
  }
  const beats=input.beats??(template==='worked-example'?{expression_ms:700,result_ms:1800}:{});
  if(!beats || typeof beats!=='object' || Array.isArray(beats))throw Error('Invalid beats');
  if(template==='worked-example'){
    if(Object.keys(beats).sort().join(',')!=='expression_ms,result_ms' ||
       !Number.isInteger(beats.expression_ms)||!Number.isInteger(beats.result_ms)||
       beats.expression_ms<280||beats.result_ms-beats.expression_ms<400||beats.result_ms>duration_ms-700)
      throw Error('Invalid example beats');
  }else if(Object.keys(beats).length)throw Error('Beats unsupported for this template');
  const p=palette[theme], nodes=[];
  const shape=(atom,x,y,w,h,tone='panel',radius=0)=>nodes.push({atom,kind:'shape',x,y,w,h,color:p[tone],radius});
  const label=(atom,value,x,y,w,h,size,tone='ink',weight=700,display=false,enter=0)=>nodes.push({atom,kind:'text',value,x,y,w,h,size,color:p[tone],weight,family:display?profile.fonts.display:profile.fonts.body,enter});
  let width=profile.width,height=profile.height,placement={full_frame:true,x_pct:50,y_pct:50,width_pct:50};
  if(template==='editorial-hook'){
    // Compact crop: output x=(1080-604)*15%, y=(1920-184)*13%.
    width=604;height=184;placement={x_pct:15,y_pct:13,width_pct:56};
    shape('surface',0,0,width,height,'canvas',12);
    label('heading',values.line1,32,14,540,76,64,'ink',800,true);
    label('emphasis',values.line2,32,88,540,80,68,'accent',800,true);
  }else if(template==='worked-example'){
    shape('surface',0,0,width,height,'canvas');
    label('label',values.context,96,490,816,48,34,'secondary',700);
    label('heading',values.line1,96,555,816,103,76,'ink',800,true);
    label('heading',values.line2,96,654,816,103,76,'ink',800,true);
    shape('rule',96,800,816,2,'line');
    label('body',values.expression,96,840,816,91,64,'body',700,false,beats.expression_ms);
    label('tag',values.result,96,942,816,100,72,'accent',800,true,beats.result_ms);
  }else{
    shape('surface',0,0,width,height,'canvas');
    label('label',values.context,96,420,816,52,34,'secondary',700);
    label('number',values.value,96,500,816,170,144,'accent',700,false,280);
    label('unit',values.unit,96,670,816,65,48,'body',700);
    shape('rule',96,780,816,2,'line');
    label('heading',values.insight,96,830,816,120,54,'ink',800,true);
    label('reference',values.source,96,1050,816,54,30,'secondary',500);
  }
  if(nodes.some(n=>!Object.hasOwn(atoms,n.atom)||n.x<0||n.y<0||n.x+n.w>width||n.y+n.h>height))throw Error('Invalid geometry');
  return {version:1,profile:profile.id,template,theme,duration_ms,width,height,placement,nodes};
}
function html(scene){
  // The trusted, separately provisioned GSAP and licensed local font files are
  // fixed deployment dependencies. No remote scripts or fonts; no input code.
  const dur=scene.duration_ms/1000;
  const nodes=scene.nodes.map((n,i)=>{
    const style='position:absolute;left:'+n.x+'px;top:'+n.y+'px;width:'+n.w+'px;height:'+n.h+'px;';
    return n.kind==='shape'
      ? '<div id="a'+i+'" data-atom="'+n.atom+'" style="'+style+'background:'+n.color+';border-radius:'+n.radius+'px"></div>'
      : '<div id="a'+i+'" data-atom="'+n.atom+'" style="'+style+'display:flex;align-items:center;color:'+n.color+';font:'+n.weight+' '+n.size+'px &quot;'+n.family+'&quot;;line-height:1;white-space:nowrap;overflow:hidden">'+esc(n.value)+'</div>';
  }).join('\n');
  const animations=scene.nodes.map((n,i)=>n.enter?'tl.fromTo("#a'+i+'",{opacity:0,y:24},{opacity:1,y:0,duration:0.28,ease:"power2.out"},'+n.enter/1000+');':'').join('\n');
  return '<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><style>html,body{margin:0;padding:0;background:transparent}*{box-sizing:border-box}@font-face{font-family:"Plus Jakarta Sans";src:url("./display-800.ttf");font-weight:800}@font-face{font-family:Inter;src:url("./inter-700.ttf");font-weight:700}@font-face{font-family:Inter;src:url("./inter-400.ttf");font-weight:400 500}</style></head><body><div id="root" data-composition-id="main" data-start="0" data-duration="'+dur+'" data-width="'+scene.width+'" data-height="'+scene.height+'" style="position:relative;width:'+scene.width+'px;height:'+scene.height+'px;overflow:hidden"><div class="clip" data-start="0" data-duration="'+dur+'" data-track-index="1" style="position:absolute;inset:0">'+nodes+'</div></div><script src="./gsap.min.js"></script><script>window.__timelines=window.__timelines||{};const tl=gsap.timeline({paused:true});'+animations+'window.__timelines.main=tl;</script></body></html>';
}
module.exports={catalog,compile,html,motion};
if(require.main===module){
  const [, , recipe, output]=process.argv;
  if(!recipe||!output)throw Error('Usage: node compositions.cjs recipe.json index.html');
  fs.writeFileSync(output,html(compile(JSON.parse(fs.readFileSync(recipe,'utf8')))));
}
