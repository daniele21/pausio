// Design-lab visual reference only; not a HyperFrames renderer.
const {compile,html,motion}=require('./compositions.cjs');
const {createCanvas,GlobalFonts}=require(process.env.CANVAS_PACKAGE || '@napi-rs/canvas');
const fs=require('node:fs'),path=require('node:path');
const [,,input,out]=process.argv;
if(!input||!out)throw Error('Usage: node reference-render.cjs recipe.json output-dir');
for(const key of ['PAUSIO_DISPLAY_FONT_800','PAUSIO_INTER_700','PAUSIO_INTER_400']) {
  if(!process.env[key]||!GlobalFonts.registerFromPath(process.env[key]))throw Error('Missing local font '+key);
}
const scene=compile(JSON.parse(fs.readFileSync(input,'utf8')));
fs.mkdirSync(out,{recursive:true});
fs.writeFileSync(path.join(out,'index.html'),html(scene));
fs.writeFileSync(path.join(out,'scene.json'),JSON.stringify(scene,null,2));
const canvas=createCanvas(scene.width,scene.height),ctx=canvas.getContext('2d');
const fps=30, frames=scene.placement.full_frame?Math.round(scene.duration_ms*fps/1000):1;
function render(at){
  ctx.clearRect(0,0,scene.width,scene.height);
  for(const n of scene.nodes){
    ctx.save();ctx.fillStyle=n.color;
    if(n.kind==='shape'){ctx.beginPath();ctx.roundRect(n.x,n.y,n.w,n.h,n.radius);ctx.fill();}
    else{
      ctx.font=n.weight+' '+n.size+'px "'+n.family+'"';ctx.textBaseline='middle';
      if(ctx.measureText(n.value).width>n.w)throw Error('Text overflow: '+n.atom);
      const t=n.enter?Math.max(0,Math.min(1,(at-n.enter)/motion.rise.duration)):1,e=1-(1-t)**3;
      ctx.globalAlpha=e;ctx.fillText(n.value,n.x,n.y+n.h/2+24*(1-e));
    }
    ctx.restore();
  }
  return canvas.toBuffer('image/png');
}
for(let i=0;i<frames;i++)fs.writeFileSync(path.join(out,'frame-'+String(i).padStart(4,'0')+'.png'),render(i*1000/fps));
console.log(JSON.stringify({profile:scene.profile,template:scene.template,width:scene.width,height:scene.height,frames,placement:scene.placement}));
