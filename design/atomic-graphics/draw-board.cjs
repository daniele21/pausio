const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {createCanvas,GlobalFonts}=require(process.env.CANVAS_PACKAGE || '@napi-rs/canvas');
const root=__dirname,src=fs.readFileSync(path.join(root,'Pausio-Atomic-Graphics.html'),'utf8');
const registry=src.match(/const freeze = Object.freeze;[\s\S]*?(?=  function textValue)/)[0];
const {atoms,motion,palette,profile}=vm.runInNewContext(registry+';({atoms,motion,palette,profile});');
// Local font files only. No font download or font bundling.
for(const key of ['PAUSIO_DISPLAY_FONT_700','PAUSIO_DISPLAY_FONT_800'])if(process.env[key]){if(!GlobalFonts.registerFromPath(process.env[key]))throw Error('Local font registration failed: '+key)}
const display=GlobalFonts.has(profile.fonts.display)?profile.fonts.display:profile.fonts.body;
console.log('Display font:',display,'| Body:',profile.fonts.body);
const W=1800,H=1740;
const font=(ctx,sz,weight=500,family=profile.fonts.body)=>ctx.font=(Math.round(weight/100)*100)+' '+sz+'px "'+family+'"';
function rr(ctx,x,y,w,h,r,fill,stroke){ctx.beginPath();ctx.roundRect(x,y,w,h,r);if(fill){ctx.fillStyle=fill;ctx.fill()}if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=1.5;ctx.stroke()}}
function text(ctx,s,x,y,sz,color,w=500,family=profile.fonts.body){font(ctx,sz,w,family);ctx.fillStyle=color;ctx.textBaseline='middle';ctx.fillText(s,x,y)}
function ctext(ctx,s,cx,y,sz,col,weight=500,family=profile.fonts.body){font(ctx,sz,weight,family);text(ctx,s,cx-ctx.measureText(s).width/2,y,sz,col,weight,family)}
function line(ctx,x1,y1,x2,y2,c,th=2){ctx.strokeStyle=c;ctx.lineWidth=th;ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke()}
function visual(ctx,id,x,y,w,h,p,theme){
 const left=x+32,cx=x+w/2,cy=y+h/2;
 switch(id){
  case'label':text(ctx,'E S E M P I O',left,cy,15,p.accent,600);break;
  case'heading':text(ctx,'Il valore',left,cy-24,38,p.ink,800,display);text(ctx,'cambia.',left,cy+21,38,p.ink,800,display);break;
  case'body':text(ctx,'Verificare prima',left,cy-14,23,p.body,500);text(ctx,'di eseguire.',left,cy+16,23,p.body,500);break;
  case'emphasis':text(ctx,'Il codice',left,cy-18,29,p.ink,700,display);text(ctx,'verificato.',left,cy+18,29,p.accent,700,display);break;
  case'number':ctext(ctx,'42',cx,cy,70,p.accent,700);break;
  case'unit':ctext(ctx,'ms / richiesta',cx,cy,22,p.secondary,530);break;
  case'reference':line(ctx,left,cy-18,left,cy+18,p.secondary,2);text(ctx,'Fonte: titolo e anno',left+13,cy,17,p.secondary,460);break;
  case'tag':{let s='Verificato';font(ctx,20,620);let sw=ctx.measureText(s).width+44;rr(ctx,cx-sw/2,cy-23,sw,46,7,p.accentSoft,p.accent);ctext(ctx,s,cx,cy,20,p.accent,620);break}
  case'surface':rr(ctx,left,cy-52,w-64,104,10,p.panel,p.line);break;
  case'rule':line(ctx,left,cy,x+w-32,cy,p.line,2);break;
  case'accent':rr(ctx,cx-35,cy-2,70,4,0,p.accent);break;
  case'connector':line(ctx,cx-90,cy,cx+90,cy,p.secondary,2);line(ctx,cx+90,cy,cx+75,cy-15,p.secondary,2);line(ctx,cx+90,cy,cx+75,cy+15,p.secondary,2);break;
  case'bar':rr(ctx,left,cy-23,w-64,14,2,p.track);rr(ctx,left,cy-23,(w-64)*.64,14,2,p.accent);rr(ctx,left,cy+10,w-64,14,2,p.track);rr(ctx,left,cy+10,(w-64)*.45,14,2,p.secondary);break;
  case'marker':ctx.strokeStyle=p.accent;ctx.lineWidth=2;ctx.beginPath();ctx.arc(cx,cy,13,0,Math.PI*2);ctx.stroke();ctx.fillStyle=p.accent;ctx.beginPath();ctx.arc(cx,cy,6,0,Math.PI*2);ctx.fill();break;
 }
}
const desc={Tipografia:'Gerarchia e significato','Dati e metadati':'Valori, unità e provenienza indipendenti',Geometria:'Struttura e spazio','Segni informativi':'Indicatori dotati di significato'};
for(const theme of ['dark','light']){
 const p=palette[theme],canvas=createCanvas(W,H),ctx=canvas.getContext('2d');
 const bg=p.canvas,panel=p.panel,border=p.line,ink=p.ink,muted=p.secondary;
 ctx.fillStyle=bg;ctx.fillRect(0,0,W,H);
 text(ctx,'PAUSIO / MODERN TECH EDITORIAL',60,50,16,p.accent,650);
 text(ctx,'Libreria atomica',60,112,63,ink,800,display);
 text(ctx,'14 elementi grafici, 3 modificatori di movimento, 2 varianti',63,169,22,muted,450);
 const names=['Fondo','Testo','Secondario','Accento'],colors=[p.canvas,p.ink,p.secondary,p.accent];
 for(let i=0;i<4;i++){const x=1165+i*146;rr(ctx,x,96,44,44,7,colors[i],border);text(ctx,names[i],x,155,15,muted,500)}
 line(ctx,60,205,W-60,205,border,1.5);
 let y=235;
 for(const family of Object.keys(desc)){
   let entries=Object.entries(atoms).filter(([k,a])=>a.family===family);
   text(ctx,family,60,y,26,ink,700,display);text(ctx,desc[family],420,y,17,muted,450);
   const count=entries.length,w=(W-120-16*(count-1))/count,h=220,top=y+29;
   entries.forEach(([id,a],i)=>{
     const x=60+i*(w+16);rr(ctx,x,top,w,h,10,panel,border);
     // Clip canvas contents to the rounded specimen. Captions are separate.
     ctx.save();ctx.beginPath();ctx.roundRect(x+1,top+1,w-2,h-2,9);ctx.clip();
     ctx.fillStyle=p.canvas;ctx.fillRect(x+1,top+1,w-2,155);
     visual(ctx,id,x,top,w,155,p,theme);ctx.restore();
     line(ctx,x+1,top+155,x+w-1,top+155,border,1);
     text(ctx,a.name,x+15,top+175,18,ink,650);
     let note=id==='bar'?'Accento o confronto neutro':a.note.split(' · ')[0];text(ctx,note,x+15,top+202,15,muted,450);
   });
   y+=285;
 }
 text(ctx,'Movimento',60,y,26,ink,700,display);text(ctx,'Modificatori riutilizzabili, non effetti obbligatori',420,y,17,muted,450);
 const entries=Object.entries(motion),w=(W-120-32)/3,h=220,top=y+29;
 for(let i=0;i<3;i++){const [id,m]=entries[i],x=60+i*(w+16);rr(ctx,x,top,w,h,10,panel,border);ctx.save();ctx.beginPath();ctx.roundRect(x+1,top+1,w-2,h-2,9);ctx.clip();ctx.fillStyle=p.canvas;ctx.fillRect(x+1,top+1,w-2,155);
   // Three discrete states explain the motion rather than pretending a still animates.
   const cx=x+w/2,positions=[cx-150,cx,cx+150];for(let j=0;j<3;j++){ctx.save();const t=j/2,e=1-(1-t)**3;ctx.globalAlpha=id==='focus'?1:Math.max(.15,e);let yy=top+76+(id==='rise'?(1-e)*20:0),s=id==='focus'?.97+.03*e:1;ctext(ctx,'Aa',positions[j],yy,40*s,p.accent,700,display);ctx.restore();if(j<2)line(ctx,positions[j]+45,top+82,positions[j]+100,top+82,border,1)}
   ctx.restore();line(ctx,x+1,top+155,x+w-1,top+155,border,1);text(ctx,m.name,x+15,top+176,18,ink,650);text(ctx,m.note+' · '+m.duration+' ms',x+15,top+201,15,muted,450)
 }
 line(ctx,60,H-62,W-60,H-62,border,1.5);text(ctx,'SPECIMEN V0.2 / '+display.toUpperCase()+' + INTER',60,H-30,15,muted,550);
 text(ctx,'MOLTISANTI / '+(theme==='dark'?'DARK':'LIGHT'),W-260,H-30,15,muted,550);
 fs.writeFileSync(path.join(root,`Pausio-Atomic-Moltisanti-${theme}-v02.png`),canvas.toBuffer('image/png'));
}
