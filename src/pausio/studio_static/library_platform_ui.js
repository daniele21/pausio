'use strict';
/* W2-B "Piattaforma di destinazione" in the multi-take Studio review flow.
   One select of the server's safe-area profiles (project.safe_area_catalog),
   a text-free 9:16 schematic of the unsafe zones and an optional overlay of
   the same zones on the rendered preview player ("Mostra zone a rischio").
   Choosing a profile runs the read-only `command-dry-run` (same D2 path as
   MCP validate) and shows report.safe_area_changes; "Usa questa piattaforma"
   is enabled only for the exact previewed profile and revision and sends the
   typed `delivery.target.set` command. Undo is the shared ↶ Annulla. The
   overlay is a display aid only: it never renders into the video. All
   strings via textContent. */
function createLibraryPlatformUI({element,button,post,scope,command,player}){
  const $=id=>document.getElementById(id);
  const root=$('platform-panel'), details=$('platform-options');
  const NAMES={social_9x16_v1:'Social 9:16 generico (storico)',meta_reels_conservative:'Meta Reels (prudente)',
    youtube_shorts:'YouTube Shorts (ipotesi)',tiktok:'TikTok (ipotesi)',multi_platform_prudent:'Multi-piattaforma prudente'};
  const BASIS={published_guidance:'linee guida pubblicate della piattaforma (non riverificate offline)',
    assumption:'ipotesi di Pausio: da verificare sul telefono',derived:'unione delle tre piattaforme (la più restrittiva)'};
  const ZONE={safe_top:'in alto',safe_bottom:'in basso',safe_right_rail:'colonna pulsanti a destra',safe_left:'bordo sinistro',safe_right:'bordo destro'};
  const W=1080,H=1920;
  let project=null, catalog=null, chosen='', previewed=null, busyNow=true, context='', seq=0;

  const status=element('p','library-platform-status');status.id='platform-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const label=element('label','library-platform-label','Piattaforma');
  const select=document.createElement('select');select.id='platform-select';label.append(select);
  const info=element('p','muted library-platform-info');info.id='platform-info';
  const figure=element('div','library-platform-figure');
  const schematic=element('div','library-safe-schematic');schematic.id='platform-schematic';schematic.setAttribute('role','img');
  const legend=element('ul','library-platform-legend');legend.id='platform-legend';
  figure.append(schematic,legend);
  const toggleLabel=element('label','library-check library-platform-toggle');
  const toggle=document.createElement('input');toggle.type='checkbox';toggle.id='platform-overlay-toggle';
  toggleLabel.append(toggle,document.createTextNode(' Mostra zone a rischio sul video'));
  const toggleNote=element('p','muted library-platform-note');toggleNote.id='platform-overlay-note';
  const result=element('div','library-platform-result');result.id='platform-result';result.setAttribute('aria-live','polite');
  const applyButton=button('Usa questa piattaforma',()=>apply());applyButton.id='platform-apply';
  applyButton.classList.add('button-primary');applyButton.classList.remove('button-outline');
  const note=element('p','muted','Cambia solo i controlli (layout, ricette, posizione dei sottotitoli), non il video. «Annulla» ripristina la scelta precedente.');
  root.replaceChildren(status,label,info,figure,toggleLabel,toggleNote,note,result,applyButton);

  // Overlay on the rendered preview: a wrapper around the player, sized to the displayed picture.
  const wrap=element('div','library-safe-wrap');wrap.id='platform-player-wrap';
  const overlay=element('div','library-safe-overlay');overlay.id='platform-overlay';overlay.hidden=true;overlay.setAttribute('aria-hidden','true');
  if(player&&player.parentNode){player.parentNode.insertBefore(wrap,player);wrap.append(player,overlay);}

  const profile=()=>catalog?.profiles.find(p=>p.profile_id===chosen)||null;
  const pct=(v,t)=>(100*v/t).toFixed(3)+'%';
  function zonesInto(box,zones,rect){
    box.replaceChildren();
    for(const z of zones){
      const d=element('div','library-safe-zone');d.dataset.zone=z.id;
      const [x0,y0,x1,y1]=z.rect;
      Object.assign(d.style,{left:pct(x0,W),top:pct(y0,H),width:pct(x1-x0,W),height:pct(y1-y0,H)});
      box.append(d);
    }
    if(rect){
      const s=element('div','library-safe-rect');s.dataset.rect='safe';
      Object.assign(s.style,{left:pct(rect[0],W),top:pct(rect[1],H),width:pct(rect[2]-rect[0],W),height:pct(rect[3]-rect[1],H)});
      box.append(s);
    }
  }
  function drawProfile(){
    const p=profile();if(!p)return;
    zonesInto(schematic,p.zones,p.safe_rect);
    schematic.setAttribute('aria-label','Schema 9:16 delle zone a rischio di '+(NAMES[p.profile_id]||p.label));
    legend.replaceChildren();
    const e=p.edges_px, m=p.models||{};
    const line=(t,v)=>{const li=element('li');li.append(element('strong','',t+': '),element('span','',v));legend.append(li);};
    line('In alto',Math.round(100*e.top/H)+' % · '+(m.top||''));
    line('In basso',Math.round(100*e.bottom/H)+' % · '+(m.bottom||''));
    line('Lati',Math.round(100*e.left/W)+' % / '+Math.round(100*e.right/W)+' %');
    if(p.rails.length)line('Colonna a destra',(m.rails||'pulsanti'));
    info.textContent='Fonte: '+(BASIS[p.basis]||p.basis)+'. Verificato: '+(p.verified?'sì':'no')+'.';
    drawOverlay();
  }
  function activeState(){return project?.safe_area||null;}
  function drawOverlay(){
    // The overlay always shows the chosen (draft) profile so the creator sees it before applying.
    const p=profile();
    const show=toggle.checked&&p&&player&&player.hasAttribute('src')&&!$('rendered-preview')?.hidden;
    overlay.hidden=!show;
    if(!p)return;
    zonesInto(overlay,p.zones,p.safe_rect);
    fit();
    toggleNote.textContent=player&&player.hasAttribute('src')?'Le zone sono disegnate sopra l’anteprima renderizzata (solo visualizzazione).'
      :'Genera l’anteprima per vedere le zone sul video; lo schema qui sopra mostra le stesse zone.';
  }
  function fit(){
    if(!player)return;
    const vw=player.videoWidth||9, vh=player.videoHeight||16, cw=player.clientWidth, ch=player.clientHeight;
    if(!cw||!ch)return;
    const scale=Math.min(cw/vw,ch/vh), w=vw*scale, h=vh*scale;
    Object.assign(overlay.style,{left:(player.offsetLeft+(cw-w)/2)+'px',top:(player.offsetTop+(ch-h)/2)+'px',width:w+'px',height:h+'px'});
  }
  if(player){player.addEventListener('loadedmetadata',drawOverlay);if(window.ResizeObserver)new ResizeObserver(fit).observe(player);}
  window.addEventListener('resize',fit);
  toggle.addEventListener('change',drawOverlay);

  const sig=()=>project?project.revision+'|'+chosen:'';
  const same=()=>{const a=activeState();return !!a&&a.source==='project'&&a.profile_id===chosen&&a.version===profile()?.version;};
  function sync(){
    select.disabled=busyNow;
    applyButton.disabled=busyNow||!profile()||same()||previewed!==sig();
  }
  async function preview(){
    const p=profile();if(!p||!project||same()){result.replaceChildren();sync();return;}
    const n=++seq, key=sig();
    result.replaceChildren(element('p','muted','Verifica dei controlli in corso…'));
    try{
      const r=await post('command-dry-run',{...scope(),revision:project.revision,commands:[{type:'delivery.target.set',payload:{profile_id:p.profile_id,version:p.version}}]});
      if(n!==seq||key!==sig())return;
      drawResult(r);previewed=r.ok?key:null;
    }catch(e){if(n===seq){result.replaceChildren(element('p','library-platform-error',e.message||'Verifica non riuscita.'));previewed=null;}}
    finally{if(n===seq)sync();}
  }
  function drawResult(r){
    result.replaceChildren();
    if(!r.ok){for(const e of r.errors||[])result.append(element('p','library-platform-error',e.message));return;}
    const c=r.safe_area_changes;if(!c)return;
    const counts=element('p','library-platform-summary');counts.id='platform-counts';
    counts.textContent='Elementi in zona a rischio: '+c.before.layout_safe_area+' → '+c.after.layout_safe_area+'.';
    result.append(counts);
    if(c.caption){
      const cap=element('p',c.caption.status==='clear'?'muted':'library-platform-warning');cap.id='platform-caption';
      cap.textContent=c.caption.status==='clear'?'Sottotitoli: posizione ('+c.caption.y_pct+' %) fuori dalle zone a rischio.'
        :'Sottotitoli a '+c.caption.y_pct+' %: entrano nella zona '+c.caption.zones.map(z=>ZONE[z]||z).join(', ')
          +(c.caption.max_clear_y_pct?' (posizione massima consigliata '+c.caption.max_clear_y_pct+' %).':'.');
      result.append(cap);
    }
  }
  function apply(){
    const p=profile();if(!p||previewed!==sig())return;
    previewed=null;result.replaceChildren();
    return command('delivery.target.set',{profile_id:p.profile_id,version:p.version});
  }
  // Dry-run only while the section is open: on a new choice, on opening and after the montage changed.
  function maybePreview(){
    if(same()){previewed=null;result.replaceChildren();sync();return;}
    if(details&&!details.open||!project||busyNow||previewed===sig())return;
    preview();
  }
  select.addEventListener('change',()=>{chosen=select.value;previewed=null;drawProfile();sync();maybePreview();});
  if(details)details.addEventListener('toggle',maybePreview);
  function drawStatus(){
    const a=activeState();if(!a){status.textContent='';return;}
    const name=NAMES[a.profile_id]||a.label||a.profile_id;
    status.classList.toggle('is-warning',a.source==='project'&&!a.known);
    status.textContent=(a.source==='project'?'Piattaforma attiva: ':'Nessuna piattaforma scelta: controlli con ')+name+' v'+a.version
      +(a.source==='project'?'.':' (predefinito).')+(a.source==='project'&&!a.known?' Zone salvate diverse da quelle attuali di Pausio: restano quelle salvate.':'');
  }
  function draw(p,busy,key){
    project=p;busyNow=!!busy;
    if(!p||!p.safe_area_catalog){root.hidden=true;overlay.hidden=true;return;}
    root.hidden=false;catalog=p.safe_area_catalog;
    if(select.options.length!==catalog.profiles.length)
      select.replaceChildren(...catalog.profiles.map(x=>new Option((NAMES[x.profile_id]||x.label)+' · v'+x.version,x.profile_id)));
    if(key!==context){
      context=key;previewed=null;result.replaceChildren();
      const a=p.safe_area;
      chosen=a&&catalog.profiles.some(x=>x.profile_id===a.profile_id)?a.profile_id:catalog.default.profile_id;
      select.value=chosen;drawProfile();
    }
    if(previewed&&previewed.split('|')[0]!==String(p.revision)){previewed=null;result.replaceChildren();}
    drawStatus();drawOverlay();sync();
    if(!previewed)maybePreview();
  }
  return {draw};
}
