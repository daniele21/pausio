'use strict';
/* W2-C face-aware layout in the take preparation area. "Rileva volto" queues
   the optional LOCAL face-track preparation (same take batch and service as
   pausio_prepare_takes {kind:'face-track'}): OpenCV boxes over source time,
   no images, no identity. The overlay toggle draws the output-time face and
   mouth/chin regions from the shared readiness service
   (measurements.face.regions) over the rendered preview, and shows the caption
   placement suggestion; applying it is an explicit, undoable caption.configure.
   The module owns no timeline state. All strings via textContent. */
function createLibraryFaceUI({element,button,post,scope,perform,report,command,player}){
  const $=id=>document.getElementById(id);
  const root=$('face-panel');
  const intro=element('p','muted','Facoltativo e locale (OpenCV): salva solo riquadri del volto nel tempo, mai immagini né identità. Serve a tenere sottotitoli e grafiche lontano da viso e bocca.');
  const detect=button('Rileva volto',()=>run());
  detect.id='face-detect';
  const takes=element('ul','library-face-takes');takes.id='face-takes';
  const toggleLabel=element('label','library-check');
  const toggle=document.createElement('input');toggle.type='checkbox';toggle.id='face-overlay-toggle';
  toggleLabel.append(toggle,document.createTextNode(' Mostra area volto sull’anteprima'));
  const status=element('p','library-face-status');status.id='face-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const suggestion=element('div','library-face-suggestion');suggestion.id='face-suggestion';
  root.append(intro,detect,takes,toggleLabel,status,suggestion);

  // Overlay over the rendered preview (canvas 1080x1920 -> displayed video box).
  const stage=element('div','library-face-stage');
  const layer=element('div','library-face-layer');layer.id='face-overlay';layer.hidden=true;layer.setAttribute('aria-hidden','true');
  const faceBox=element('div','library-face-box');faceBox.dataset.region='face';
  const mouthBox=element('div','library-face-box library-face-mouth');mouthBox.dataset.region='mouth_chin';
  layer.append(faceBox,mouthBox);
  if(player&&player.parentNode){player.before(stage);stage.append(player,layer);}

  let data=null, busy=true, face=null, key='', inflight=false, seq=0;
  const tracked=t=>t.derived.find(r=>r.kind==='face-track'&&r.present);
  const candidates=()=>(data?.takes||[]).filter(t=>t.present&&t.metadata.duration_ms<=1800000&&!tracked(t));
  const say=(text,error=false)=>{status.textContent=text;status.classList.toggle('is-error',error);};
  const pct=v=>v==null?'—':String(v).replace('.',',')+' %';

  function run(){
    const assets=candidates().map(t=>t.asset_id).slice(0,32);
    if(!assets.length){report('Tutti i take hanno già una traccia volto.');return;}
    return perform(()=>post('job',{kind:'face-track',session:scope().session,assets}),'Rilevamento volto avviato in locale.');
  }
  function drawTakes(){
    takes.replaceChildren();
    for(const t of data?.takes||[]){
      const r=tracked(t), s=r?.metadata?.summary, li=element('li','');
      li.append(element('span','library-filename',t.label),
        element('span','library-chip',!r?'Volto non rilevato':s.status==='no_face'?'Nessun volto':'Volto · copertura '+pct(s.coverage_pct)));
      if(s&&s.multi_face_pct>20)li.append(element('span','muted',' più volti in '+pct(s.multi_face_pct)+' dei campioni'));
      takes.append(li);
    }
  }
  async function load(){
    const p=data?.project;
    if(!p||!toggle.checked||inflight)return;
    const want=scope().session+':'+scope().variant+':'+p.revision;
    if(key===want&&face)return;
    inflight=true;const n=++seq;
    say('Calcolo dell’area volto sul montaggio…');
    try{
      const value=await post('montage-readiness',{...scope(),revision:p.revision});
      if(n!==seq)return;
      face=value.measurements?.face||null;key=want;
      describe();
    }catch(e){if(n===seq){face=null;say(e.message,true);}}
    finally{inflight=false;paint();}
  }
  function describe(){
    suggestion.replaceChildren();
    if(!face){say('Nessun dato sul volto per questo montaggio.');return;}
    if(face.status==='unknown'){say('Area volto sconosciuta: esegui «Rileva volto» sui take usati nel montaggio.');return;}
    const clear={clear:'nessun elemento sul volto',overlap:face.face_overlaps+(face.face_overlaps===1?' elemento':' elementi')+' sul volto (vedi «Pronto per pubblicare?»)',partial:'dati parziali',unknown:'sconosciuto'}[face.face_clearance]||face.face_clearance;
    say('Volto visibile '+pct(face.coverage_pct)+' del montaggio · '+clear+(face.status==='partial'?' · alcune clip senza traccia':'')+'.');
    const c=face.caption_placement;
    if(!c)return;
    const text={suggested:'Posizione sottotitoli suggerita: '+c.y_pct+' % (bocca e mento liberi per '+pct(c.clear_pct)+' del tempo; ora '+c.current_y_pct+' %, liberi '+pct(c.current_clear_pct)+').',
      current_position_clear:'La posizione attuale dei sottotitoli ('+c.current_y_pct+' %) lascia liberi bocca e mento.',
      no_position_in_band:'Nessuna posizione tra 60 e 66 % lascia libera la bocca per il '+c.min_clear_pct+' % del tempo (migliore: '+c.best_y_pct+' %, '+pct(c.best_clear_pct)+').',
      no_face_visible:'Nessun volto visibile mentre ci sono sottotitoli.',no_captions:'Suggerimento disponibile dopo aver generato i sottotitoli.',
      unknown:'Posizione sottotitoli non calcolabile.'}[c.status]||'';
    suggestion.append(element('p','',text));
    if(c.candidate_command){
      const apply=button('Applica posizione suggerita',()=>{if(confirm('Spostare i sottotitoli a '+c.y_pct+' %? Puoi annullare con ↶.'))command(c.candidate_command.type,c.candidate_command.payload);},busy);
      apply.id='face-apply-caption';suggestion.append(apply);
    }
  }
  function place(box,rect,vw,vh,ox,oy){
    if(!rect){box.hidden=true;return;}
    const sx=vw/1080, sy=vh/1920;
    box.hidden=false;
    Object.assign(box.style,{left:(ox+rect[0]*sx)+'px',top:(oy+rect[1]*sy)+'px',width:Math.max(1,(rect[2]-rect[0])*sx)+'px',height:Math.max(1,(rect[3]-rect[1])*sy)+'px'});
  }
  function paint(){
    const regions=face?.regions||[];
    const on=toggle.checked&&!!player?.getAttribute('src')&&regions.length>0;
    layer.hidden=!on;
    if(!on)return;
    const ms=player.currentTime*1000, r=regions.find(x=>x.start_ms<=ms&&ms<x.end_ms);
    const w=player.clientWidth, h=player.clientHeight, vw0=player.videoWidth||1080, vh0=player.videoHeight||1920;
    const scale=Math.min(w/vw0,h/vh0), vw=vw0*scale, vh=vh0*scale;
    layer.dataset.active=r?'true':'false';
    place(faceBox,r?.face,vw,vh,(w-vw)/2,(h-vh)/2);place(mouthBox,r?.mouth_chin,vw,vh,(w-vw)/2,(h-vh)/2);
  }
  toggle.addEventListener('change',()=>{if(toggle.checked)load();else{seq++;suggestion.replaceChildren();say('');}paint();});
  if(player){for(const ev of ['timeupdate','seeked','loadedmetadata','play'])player.addEventListener(ev,paint);}
  window.addEventListener('resize',paint);

  return {
    draw(next,isBusy){
      data=next;busy=isBusy;
      const p=data?.project;
      detect.disabled=busy||!candidates().length;
      toggle.disabled=!p;
      drawTakes();
      if(!p){face=null;key='';suggestion.replaceChildren();}
      else if(toggle.checked&&key!==scope().session+':'+scope().variant+':'+p.revision){face=null;load();}
      const apply=$('face-apply-caption');if(apply)apply.disabled=busy;
      paint();
    },
  };
}
