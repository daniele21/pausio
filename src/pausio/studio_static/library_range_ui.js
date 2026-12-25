'use strict';
/* Range preview (#65) in the multi-take Studio. It only requests the shared
   `range` render job and plays what the server lists for the CURRENT revision
   (project.preview_ranges); it owns no timeline state. Times are edited-output
   milliseconds on the rendered preview clock, the same the full player and
   the MCP frame/audio tools use. All strings via textContent. */
function createLibraryRangeUI({element,button,post,scope,time,apiURL,perform,playhead,player}){
  const $=id=>document.getElementById(id);
  const root=$('range-panel');
  const AUDIO={full_timeline_plan:'audio con il mastering calcolato sull’intero montaggio, loudness non misurata',
    not_requested:'audio senza mastering, loudness non misurata',no_audio:'senza audio'};
  const LOUDNORM={dynamic_fallback:' · loudness approssimata: FFmpeg userebbe il loudnorm dinamico, l’intervallo non è identico al render completo',
    unknown:' · loudness forse approssimata (modalità loudnorm non determinata)'};
  let project=null, shown=null, wanted=null, lastJob='', stale=false, failed=null, context='', busyNow=true, targetsSig='';

  const intro=element('p','muted','Renderizza solo pochi secondi intorno a un punto, con gli stessi effetti dell’anteprima completa. Non sostituisce l’anteprima per misure e conferma.');
  const form=element('div','library-range-form');
  const centerLabel=element('label','', 'Centro (s)');
  const center=document.createElement('input');center.id='range-center';center.type='number';center.min='0';center.step='0.1';center.value='0';center.inputMode='decimal';
  centerLabel.append(center);
  const lengthLabel=element('label','', 'Durata');
  const length=document.createElement('select');length.id='range-duration';
  for(const [ms,label] of [[2000,'2 s'],[5000,'5 s'],[8000,'8 s']])length.append(new Option(label,String(ms)));
  length.value='5000';lengthLabel.append(length);
  const fromPlayer=button('Usa posizione del player',()=>{const t=playhead();if(t!==null){center.value=(t/1000).toFixed(1);}});
  fromPlayer.id='range-from-player';
  const renderButton=button('Anteprima intervallo',()=>request());
  renderButton.id='range-render';renderButton.classList.add('button-primary');renderButton.classList.remove('button-outline');
  // SP-05 shortcut: centre the window on a caption or an effect of the timeline.
  const targetLabel=element('label','library-range-target','Vai a sottotitolo o effetto');
  const target=document.createElement('select');target.id='range-target';
  targetLabel.append(target);
  target.addEventListener('change',()=>{
    const v=target.value;if(!v||!project)return;
    const [ms]=v.split(':'), name=target.options[target.selectedIndex].text;target.value='';
    focus(Number(ms),Number(length.value),name);
  });
  form.append(centerLabel,lengthLabel,fromPlayer,renderButton,targetLabel);
  const status=element('p','library-range-status');status.id='range-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const list=element('div','library-range-list');list.id='range-list';
  const video=document.createElement('video');video.id='range-player';video.controls=true;video.playsInline=true;video.preload='metadata';video.hidden=true;
  video.setAttribute('aria-label','Anteprima intervallo renderizzata');
  root.append(intro,form,status,video,list);

  const key=r=>r.start_ms+':'+r.duration_ms;
  const label=r=>`${time(r.start_ms)} – ${time(r.end_ms)}`;
  function say(text,error=false){status.textContent=text;status.classList.toggle('is-error',error);}
  function unload(){if(video.hasAttribute('src')){video.pause();video.removeAttribute('src');video.load();}video.hidden=true;shown=null;}
  function show(r){
    const url=apiURL('media',{...scope(),kind:'range',revision:project.revision,start_ms:r.start_ms,duration_ms:r.duration_ms});
    if(video.getAttribute('src')!==url){video.src=url;}
    video.hidden=false;shown=key(r);stale=false;failed=null;
    const approx=r.audio_master==='full_timeline_plan'?(LOUDNORM[r.loudnorm]||''):'';
    say(`Intervallo ${label(r)} · ${AUDIO[r.audio_master]||'audio non misurato'}${approx}.`);
    status.dataset.loudnorm=r.loudnorm||'';
  }
  // Output-ms targets from the project (same mapping as the renderer); no text.
  function targets(p){
    const rows=[], clips=p.clips||[];
    const out=(clipId,ms)=>{const c=clips.find(c=>c.clip_id===clipId);return c&&ms>=c.start_ms&&ms<c.end_ms?c.output_start_ms+ms-c.start_ms:null;};
    let n=0;
    for(const c of clips){
      const src=(p.source_captions||[]).find(e=>e.sha256===c.source.sha256);
      for(const cue of src?src.cues:[]){
        const a=Math.max(cue.start_ms,c.start_ms), b=Math.min(cue.end_ms,c.end_ms);
        if(b-a<80)continue;
        n++;rows.push([c.output_start_ms+Math.round((a+b)/2)-c.start_ms,'Sottotitolo '+n]);
      }
    }
    (p.graphic_overlays||[]).forEach((g,i)=>{const a=out(g.segment_id,g.start_ms);if(a!==null)rows.push([a+Math.round((g.end_ms-g.start_ms)/2),'Grafica '+(i+1)]);});
    (p.scene_templates||[]).forEach((s,i)=>rows.push([s.start_ms+Math.round(s.duration_ms/2),'Scena '+(i+1)]));
    (p.video_transitions||[]).forEach((t,i)=>{const c=clips.find(c=>c.clip_id===t.left_segment_id);if(c)rows.push([c.output_end_ms,'Transizione '+(i+1)]);});
    (p.video_fx||[]).forEach((f,i)=>{const a=out(f.segment_id,f.start_ms);if(a!==null)rows.push([a+Math.round((f.end_ms-f.start_ms)/2),'Movimento '+(i+1)]);});
    [...(p.image_overlays||[]),...(p.video_overlays||[])].forEach((o,i)=>rows.push([o.start_ms+Math.round(o.duration_ms/2),'B-roll '+(i+1)]));
    return rows.filter(r=>r[0]>=0&&r[0]<=p.duration_ms).sort((a,b)=>a[0]-b[0]);
  }
  function drawTargets(p){
    const rows=targets(p), sig=JSON.stringify(rows);
    if(sig===targetsSig)return;
    targetsSig=sig;
    target.replaceChildren(new Option(rows.length?'Scegli…':'Nessun sottotitolo o effetto',''),
      ...rows.map(([ms,name],i)=>new Option(`${name} · ${time(ms)}`,ms+':'+i)));
  }
  // Public shortcut (readiness issues, captions, effects): centred 2/5/8 s window.
  function focus(centerMs,durationMs,what){
    if(!project)return;
    const details=root.closest('details');if(details)details.open=true;
    center.value=(Math.max(0,Math.min(centerMs,project.duration_ms))/1000).toFixed(1);
    if([2000,5000,8000].includes(durationMs))length.value=String(durationMs);
    if(what)say(`Intervallo centrato su ${what}.`);
    root.scrollIntoView({block:'nearest'});
    if(busyNow){say('Un’altra operazione è in corso: l’intervallo partirà quando premi «Anteprima intervallo».');return;}
    return request();
  }
  function request(){
    if(!project)return;
    const duration=Number(length.value);
    const total=project.duration_ms;
    const c=Math.round(Number(center.value)*1000);
    if(!center.checkValidity()||!Number.isFinite(c)||c<0||c>total){say('Scegli un centro compreso nella durata del montaggio.',true);return;}
    const start=Math.max(0,Math.min(c-Math.floor(duration/2),total-duration));
    wanted=null;failed=null;stale=false;
    return perform(async()=>{
      let job;
      try{job=await post('job',{kind:'range',...scope(),revision:project.revision,start_ms:start,duration_ms:Math.min(duration,total)});}
      catch(e){failed=e.message;throw e;}
      const w=job.window||job.range;wanted=w?key(w):null;
      if(job.status==='done'){lastJob='done:'+wanted;}
      say(job.status==='done'?'Intervallo già pronto: riproduzione dalla cache.':'Render dell’intervallo in corso…');
    });
  }
  // The full-preview playhead changes without a Studio redraw.
  const syncPlayhead=()=>{fromPlayer.disabled=busyNow||!project||playhead()===null;};
  for(const ev of ['loadedmetadata','emptied','seeked','timeupdate'])player.addEventListener(ev,syncPlayhead);
  video.addEventListener('error',()=>{const r=project&&(project.preview_ranges||[]).find(x=>key(x)===shown);
    if(r)say(`Intervallo ${label(r)} pronto, ma questo browser non riesce a riprodurlo: aprilo o generane un altro.`,true);});

  function draw(p,job,busy,ctx){
    if(ctx!==context){context=ctx;unload();wanted=null;failed=null;stale=false;lastJob=job&&job.kind==='range'?job.status+':'+(job.range?key(job.range):''):'';say('');}
    project=p;
    root.closest('details').hidden=!p;
    if(!p){unload();return;}
    const ranges=p.preview_ranges||[];
    for(const el of [center,length,renderButton,target])el.disabled=busy||!p.clips.length||p.duration_ms<500;
    drawTargets(p);
    busyNow=busy;syncPlayhead();
    center.max=String(p.duration_ms/1000);
    // A job result selects its window; a stale or failed job never shows media.
    if(job&&job.kind==='range'){
      const sig=job.status+':'+(job.range?key(job.range):'');
      if(sig!==lastJob){
        lastJob=sig;
        if(job.status==='done'&&job.range&&job.range.revision===p.revision)wanted=key(job.range);
        if(job.status==='error'){failed=job.error||'Render dell’intervallo non riuscito.';wanted=null;}
      }
    }
    const current=ranges.find(r=>key(r)===(wanted||shown));
    if(current){if(shown!==key(current)||video.hidden)show(current);}
    else if(shown){unload();stale=true;}
    if(failed)say(failed,true);
    else if(stale&&!current)say('L’intervallo mostrato apparteneva a una versione precedente: rigeneralo.',true);
    else if(!current&&!(job&&job.kind==='range'&&job.status==='running'))say(ranges.length?'Scegli un intervallo pronto o generane uno nuovo.':'Nessun intervallo per questa versione.');
    list.replaceChildren(...ranges.map(r=>{const b=button(label(r),()=>{wanted=key(r);failed=null;show(r);},busy);b.setAttribute('aria-pressed',String(key(r)===shown));return b;}));
  }
  return {draw,focus};
}
