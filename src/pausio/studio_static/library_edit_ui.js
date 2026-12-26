'use strict';
/* Multi-take pause proposals and source-anchored captions. Server is authoritative. */
function createLibraryEditUI({command,element,button,report,perform,post,time,seconds,scope,play,groupUI}) {
  const $ = id => document.getElementById(id);
  let project, currentJob, takes = [], busy = false, dismissed = '', key = '', selections = new Map();
  const inputs = ['montage-caption-font','montage-caption-size','montage-caption-x','montage-caption-y'];
  const sourceMap = () => [...new Set((project?.clips||[]).filter(c=>c.source.has_audio).map(c=>c.source.sha256))]
    .map(sha=>takes.find(t=>t.asset_id===sha)).filter(Boolean);
  const records = t => t.derived.filter(r=>r.kind==='transcript'&&r.present);
  const selection = t => {
    const choices=records(t), selected=selections.get(t.asset_id);
    return choices.find(r=>r.cache_key===selected)||choices.find(r=>r.metadata.language===$('montage-asr-language').value)||choices[0];
  };
  let selectedTrial=0, trialJob=null;
  function proposal() {
    const p=currentJob?.pause_proposal, s=scope();
    if(currentJob?.status!=='done'||!p||!project||p.session!==s.session||p.variant!==s.variant||p.revision!==project.revision||dismissed===(p.parts[0]?.clip_id||p.clip_id))return null;
    if(trialJob!==p.parts[0]?.clip_id){trialJob=p.parts[0]?.clip_id;selectedTrial=0;}
    return p.trials?{...p,...p.trials[selectedTrial]}:p;
  }
  $('pause-apply').addEventListener('click',()=>{const p=proposal();if(p?.removed_ms&&!p.blocked)command('clip.split',{clip_id:p.clip_id,parts:p.parts});});
  $('pause-dismiss').addEventListener('click',()=>{const p=proposal();if(p){dismissed=currentJob.pause_proposal.parts[0]?.clip_id||p.clip_id;drawPause();}});
  const alignmentLabel=a=>({word:'Parole allineate',mixed:'Parole + frasi protette',segment:'Protezione per frase',unavailable:'Nessuna trascrizione temporizzata'})[a?.mode]||'Protezione non disponibile';
  const reviewReasons={
    boundary_review:'Possibile margine tra parole da ascoltare',
    no_low_score_core:'Silero non trova un intervallo a basso punteggio abbastanza lungo',
    no_verified_boundary:'Nessun confine tra parole affidabile nella pausa',
    ambiguous_word_clocks:'Timestamp delle parole sovrapposti',
    insufficient_boundary_margin:'Margini insufficienti per il taglio',
    caption_or_unaligned_guard:'Sottotitolo o frase non allineata protetta'
  };
  function drawReconciliation(out,r,asset) {
    if(!r)return;
    const details=element('details','library-word-reconciliation');
    details.append(element('summary','',r.conflicts+(r.conflicts===1?' conflitto':' conflitti')+' ASR–Silero · '+r.review_count+' da valutare'));
    if(!r.available){details.append(element('p','muted','Nessun allineamento temporale utilizzabile.'));out.append(details);return;}
    details.append(element('p','muted','Ascolta il parlato intorno alla pausa. I margini candidati non modificano i timestamp né generano tagli automatici.'));
    for(const x of r.details){
      const row=element('div','library-observation-row');
      row.append(element('span','library-chip',time(x.gap_start_ms)+' – '+time(x.gap_end_ms)),
        element('span','',reviewReasons[x.reason]||'Da ascoltare'),
        element('span','muted','Punteggio medio voce: '+(x.mean_score_pct??'–')+'% · nucleo quieto '+seconds(x.longest_low_score_ms)+' s'));
      if(x.candidate)row.append(element('span','','Margine candidato '+time(x.candidate.start_ms)+' – '+time(x.candidate.end_ms)));
      row.append(button('Vai al contesto',()=>play(asset,x.listen.start_ms),busy));
      details.append(row);
    }
    if(r.details_omitted)details.append(element('p','muted','Altri '+r.details_omitted+' conflitti nel conteggio.'));
    out.append(details);
  }
  function drawPause() {
    const p=proposal(), area=$('pause-review');area.hidden=!p;
    if(!p)return;
    const trials=$('pause-trials');trials.replaceChildren();
    (p.trials||[]).forEach((t,i)=>{
      const choice=button(['Naturale','Bilanciato','Dinamico'][i]+' · '+seconds(t.removed_ms)+' s',()=>{selectedTrial=i;drawPause();},busy);
      choice.setAttribute('aria-pressed',String(i===selectedTrial));trials.append(choice);
    });
    const name={natural:'Naturale',balanced:'Bilanciato',dynamic:'Dinamico'}[p.preset]||'Naturale';
    $('pause-summary').textContent=(p.engine?p.engine+' '+p.level+' · '+p.gap_count+' pause · ':'')+name+' · '+(p.removed_ms?`Proposta: ${p.parts.length} intervalli mantenuti · ${seconds(p.removed_ms)} s da rimuovere.`:'Nessuna pausa da rimuovere.')+(p.blocked?' Taglio incompatibile con la timeline attuale.':'')+(p.protected_count?' Pause intersecate dalla protezione: '+p.protected_count+'.':'')+' '+alignmentLabel(p.alignment)+'.'+(p.alignment?.start_inside_protected_span||p.alignment?.end_inside_protected_span?' Attenzione: un bordo della clip cade nel parlato protetto.':'');
    $('pause-apply').hidden=!p.removed_ms||p.blocked;$('pause-apply').disabled=busy;$('pause-dismiss').disabled=busy;
    const ranges=$('pause-ranges');ranges.replaceChildren();
    const clip=project.clips.find(c=>c.clip_id===p.clip_id), review=$('pause-reconciliation');
    review.replaceChildren();review.hidden=!p.reconciliation||!clip;
    if(!review.hidden)drawReconciliation(review,p.reconciliation,clip.source.sha256);
    if(!clip||!p.removed_ms||!p.parts.length)return;
    let cursor=p.source_start_ms;
    for(const part of [...p.parts,{start_ms:p.source_end_ms,end_ms:p.source_end_ms}]){
      if(part.start_ms>cursor){
        const row=element('div','library-observation-row'), start=cursor;
        row.append(element('span','library-chip',`${time(start)} – ${time(part.start_ms)}`),element('span','','Escluso (proposta)'),button('Vai alla pausa',()=>play(clip.source.sha256,start),busy));ranges.append(row);
      }
      if(part.end_ms>part.start_ms){
        const row=element('div','library-observation-row');row.append(element('span','library-chip',`${time(part.start_ms)} – ${time(part.end_ms)}`),element('span','','Mantieni'));ranges.append(row);
      }
      if(part.end_ms>cursor)cursor=part.end_ms;
    }
  }
  function detection(){
    if($('pause-preset').value!=='compare')return {};
    const [engine,level]=$('vad-level').value.split(':');
    return {engine,level:Number(level)};
  }
  $('vad-benchmark').addEventListener('click',()=>perform(()=>post('job',{
    kind:'vad-benchmark',...scope(),revision:project.revision,
    assets:takes.filter(t=>t.metadata.has_audio).map(t=>t.asset_id)
  })));
  function drawBenchmark(){
    $('vad-benchmark').disabled=busy||!project||!takes.some(t=>t.metadata.has_audio);
    const out=$('vad-results'),data=currentJob?.benchmark;
    out.replaceChildren();
    if(!data||data.session!==scope().session||data.variant!==scope().variant||data.revision!==project?.revision)return;
    out.append(element('p','muted','Secondi potenziali per Naturale / Bilanciato / Dinamico: rilevazione acustica e stima protetta dalla trascrizione. Gli effetti della timeline possono ancora impedire il taglio.'));
    for(const row of data.takes){
      const details=element('details','');
      details.append(element('summary','',takes.find(t=>t.asset_id===row.asset_id)?.label||row.asset_id.slice(0,8)));
      details.append(element('p','muted',alignmentLabel(row.alignment)));
      for(const r of row.results){
        const times=['natural','balanced','dynamic'].map(k=>seconds(r.potential_ms[k])).join(' / ');
        const guarded=r.protected_potential_ms?['natural','balanced','dynamic'].map(k=>seconds(r.protected_potential_ms[k])).join(' / ')+' s':'non disponibile';
        details.append(element('p','',r.engine+' '+r.level+(r.engine==='silero'?'%':'')+' · '+r.gaps+' pause · '+times+' s · protette: '+guarded));
        drawReconciliation(details,r.reconciliation,row.asset_id);
      }
      out.append(details);
    }
  }
  function pauseButton(clip,locked){
    const b=button('Analizza pause',()=>perform(()=>post('job',{kind:'pause-analysis',...detection(),preset:$('pause-preset').value,...scope(),revision:project.revision,clip_id:clip.clip_id})),locked||!clip.source.has_audio||clip.source.duration_ms>1800000);
    b.title='Analisi delle pause: suggerisce tagli, senza modificare il montaggio';return b;
  }
  $('montage-asr-language').addEventListener('change',()=>{selections.clear();drawCaptions();});
  $('montage-transcribe').addEventListener('click',()=>{
    const missing=sourceMap().filter(t=>t.present&&!selection(t)).map(t=>t.asset_id);
    if(missing.length)perform(()=>post('job',{kind:'transcript',session:scope().session,assets:missing,model:'mlx-community/whisper-large-v3-turbo',language:$('montage-asr-language').value}));
  });
  $('montage-caption-generate').addEventListener('click',()=>{
    if(project?.source_captions?.length&&!confirm('Sostituire le bozze dei sottotitoli, incluse le correzioni? Puoi annullare.'))return;
    const transcripts=Object.fromEntries(sourceMap().map(t=>[t.asset_id,selection(t)?.cache_key]));
    const style=$('montage-caption-style').value;
    command('caption.sources.generate',style==='compact_vivo'&&!project?.style_profile&&!project?.source_captions?.length
      ? {transcripts} : {style,transcripts});
  });
  $('montage-caption-preset').addEventListener('click',()=>command('caption.style',{style:$('montage-caption-style').value}));
  $('montage-caption-clear').addEventListener('click',()=>{if(confirm('Rimuovere tutti i sottotitoli del montaggio? Puoi annullare.'))command('caption.clear');});
  $('montage-caption-config').addEventListener('submit',e=>{
    e.preventDefault();if(!e.target.reportValidity()||!project?.caption_config)return;
    command('caption.configure',{config:{...project.caption_config,preset:'custom',
      ...(project.caption_config.preset==='compact_vivo'?{behavior:'compact_vivo'}:{}),font_family:$(inputs[0]).value,font_size:Number($(inputs[1]).value),x_pct:Number($(inputs[2]).value),y_pct:Number($(inputs[3]).value)}});
  });
  function drawCaptions(){
    const area=$('montage-captions'), sources=sourceMap(), configured=!!project?.source_captions?.length;
    area.hidden=!project||!project.clips.length;
    $('montage-caption-count').textContent=`${project?.caption_count||0} frasi in output`;
    const list=$('montage-transcripts');list.replaceChildren();
    for(const t of sources){
      const label=element('label','library-caption-sources');label.append(element('span','library-filename',t.label));
      const select=element('select');select.disabled=busy||!records(t).length;
      if(!records(t).length)select.add(new Option('Da trascrivere',''));
      for(const row of records(t))select.add(new Option(`${row.metadata.language} · ${row.metadata.model?.split('/').at(-1)||'Whisper'} · ${row.cache_key.slice(0,6)}`,row.cache_key));
      select.value=selection(t)?.cache_key||'';select.addEventListener('change',()=>{selections.set(t.asset_id,select.value);});label.append(select);list.append(label);
    }
    const missing=sources.filter(t=>!selection(t));
    $('montage-transcribe').disabled=busy||!missing.some(t=>t.present);
    $('montage-asr-language').disabled=busy;
    $('montage-caption-generate').disabled=busy||!sources.length||!!missing.length;
    $('montage-caption-style').disabled=busy;
    $('montage-caption-preset').disabled=busy||!configured;
    $('montage-caption-clear').disabled=busy||!configured;
    $('montage-caption-status').textContent=missing.length?`${missing.length} take da trascrivere (Whisper locale, pesi in cache).`:configured?'Correggi testo e timing sorgente; le ripetizioni restano sincronizzate.':'Genera le bozze dai take trascritti.';
    const form=$('montage-caption-config');form.hidden=!configured;
    inputs.forEach(id=>$(id).disabled=busy);form.querySelector('button').disabled=busy;
    if(configured && [project.caption_config?.preset,project.caption_config?.behavior].includes('compact_vivo')){
      $(inputs[0]).disabled=true;
    }
    const nextKey=JSON.stringify(scope())+':'+project?.revision;
    if(key!==nextKey){
      if(configured&&project.caption_config){
        const c=project.caption_config;$(inputs[0]).value=c.font_family;$(inputs[1]).value=c.font_size;$(inputs[2]).value=c.x_pct;$(inputs[3]).value=c.y_pct;
        if(c.behavior==='compact_vivo'||c.preset==='compact_vivo'){
          $('montage-caption-style').value='compact_vivo';
        }else $('montage-caption-style').value=c.preset==='custom'?'social':c.preset;
      }else if(!project?.style_profile){
        $('montage-caption-style').value='compact_vivo';
      }
      key=nextKey;
    }
    groupUI?.drawAuto(project,busy);
    const cues=$('montage-caption-list');cues.replaceChildren();
    for(const entry of project?.source_captions||[]){
      const take=takes.find(t=>t.asset_id===entry.sha256); if(!take)continue;
      const group=element('details');group.open=true;group.append(element('summary','',`${take.label} · ${entry.cues.length} frasi sorgente`));
      entry.cues.forEach((cue,index)=>{
        const row=element('div','library-caption-row');
        function field(label,type,value){const l=element('label','',label),input=element('input');input.type=type;input.value=value;input.disabled=busy;l.append(input);row.append(l);return input;}
        const value=field('Testo','text',cue.text);value.maxLength=300;
        const start=field('Inizio sorgente (s)','number',seconds(cue.start_ms)),end=field('Fine sorgente (s)','number',seconds(cue.end_ms));
        for(const f of [start,end]){f.min='0';f.max=seconds(take.metadata.duration_ms);f.step='0.001';f.required=true;}
        const actions=element('div','library-inline');actions.append(button('Salva testo',()=>{if(value.value.trim())command('caption.correct',{caption_id:cue.id,text:value.value,keep_word_timing:true});},busy),button('Salva timing',()=>{if(start.checkValidity()&&end.checkValidity())command('caption.retime',{caption_id:cue.id,start_ms:Math.round(Number(start.value)*1000),end_ms:Math.round(Number(end.value)*1000)});else report('Timing non valido.',true);},busy),button('Vai al punto',()=>play(take.asset_id,cue.start_ms),busy));row.append(actions);row.append(keyTerms(cue));
        // SP-02 grouping (focused module): split at a word / merge with next cue.
        if(groupUI)row.append(groupUI.controls(cue,entry.cues[index+1]||null,busy));
        group.append(row);
      });
      cues.append(group);
    }
  }
  // Key-term emphasis: one toggle per whitespace word of the source cue text,
  // sent as the typed caption.emphasis.set command (server validates bounds).
  const MAX_KEY_TERMS=4;
  function keyTerms(cue){
    const chosen=new Set(cue.emphasis||[]), box=element('div','library-caption-keys');
    box.setAttribute('role','group');box.setAttribute('aria-label','Parole chiave');
    box.append(element('span','muted',cue.words?.length?'Parole chiave · tempi parola verificati':'Parole chiave · senza tempi parola (solo colore)'));
    cue.text.split(/\s+/).filter(Boolean).forEach((word,i)=>{
      const on=chosen.has(i);
      const b=button(word,()=>{const next=new Set(chosen);if(on)next.delete(i);else next.add(i);command('caption.emphasis.set',{caption_id:cue.id,word_indexes:[...next].sort((x,y)=>x-y)});},busy||(!on&&chosen.size>=MAX_KEY_TERMS));
      b.classList.add('library-caption-key');b.setAttribute('aria-pressed',String(on));
      b.title=on?'Rimuovi enfasi':'Evidenzia come parola chiave';box.append(b);
    });
    return box;
  }
  const motionFields=['clip','kind','start','end','from','to','x','y'];
  const m=id=>$('montage-motion-'+id);
  const d=id=>$('montage-dip-'+id);
  let motionId=null,dipId=null,fxScope='';
  function motionRange(){
    const c=project?.clips.find(c=>c.clip_id===m('clip').value);
    if(c){m('start').value=seconds(c.start_ms);m('end').value=seconds(Math.min(c.end_ms,c.start_ms+2500));}
  }
  m('clip').addEventListener('change',motionRange);
  m('kind').addEventListener('change',()=>{m('from').value=m('kind').value==='punch'?'110':'100';m('to').value='110';});
  function resetMotion(){motionId=null;m('save').textContent='Aggiungi movimento';m('cancel').hidden=true;}
  function resetDip(){dipId=null;d('save').textContent='Aggiungi transizione';d('cancel').hidden=true;}
  m('cancel').addEventListener('click',()=>{resetMotion();motionRange();});
  d('cancel').addEventListener('click',resetDip);
  $('montage-motion-form').addEventListener('submit',e=>{
    e.preventDefault();if(!e.target.reportValidity())return;
    const effect={id:motionId||crypto.randomUUID().replaceAll('-',''),segment_id:m('clip').value,kind:m('kind').value,
      start_ms:Math.round(Number(m('start').value)*1000),end_ms:Math.round(Number(m('end').value)*1000),
      start_scale_pct:Number(m('from').value),end_scale_pct:Number(m('to').value),anchor_x_pct:Number(m('x').value),anchor_y_pct:Number(m('y').value)};
    command('video.transform.'+(motionId?'update':'add'),{effect});
  });
  $('montage-dip-form').addEventListener('submit',e=>{
    e.preventDefault();if(!e.target.reportValidity())return;
    const i=project?.clips.findIndex(c=>c.clip_id===d('boundary').value);
    if(i===undefined||i<0||i>=project.clips.length-1)return;
    const transition={id:dipId||crypto.randomUUID().replaceAll('-',''),left_segment_id:project.clips[i].clip_id,right_segment_id:project.clips[i+1].clip_id,kind:'dip_black',duration_ms:Number(d('duration').value)};
    command('video.transition.'+(dipId?'update':'add'),{transition});
  });
  let automatic=null, autoSelected=new Set(), autoScope='';
  $('montage-auto-suggest').addEventListener('click',()=>perform(async()=>{
    automatic=await post('suggest-visual-fx',{...scope(),revision:project.revision,preset:$('montage-auto-preset').value});
    autoScope=JSON.stringify(scope());
    autoSelected=new Set(automatic.candidates.map((_,i)=>i));
  }));
  $('montage-auto-apply').addEventListener('click',()=>perform(async()=>{
    if(!automatic||automatic.base_revision!==project.revision||autoScope!==JSON.stringify(scope()))throw new Error('Suggerimenti non aggiornati.');
    const commands=automatic.candidates.filter((_,i)=>autoSelected.has(i)).map(c=>c.command);
    if(!commands.length)return;
    await post('command-batch',{...scope(),revision:project.revision,commands});
    automatic=null;autoSelected.clear();
  },'Movimenti selezionati applicati.'));
  function drawAuto(){
    $('montage-auto-preset').disabled=$('montage-auto-suggest').disabled=busy||!project?.clips.length;
    const valid=automatic&&automatic.base_revision===project?.revision&&autoScope===JSON.stringify(scope());
    $('montage-auto-review').hidden=!valid;
    if(!valid)return;
    const list=$('montage-auto-list');list.replaceChildren();
    $('montage-auto-summary').textContent=automatic.candidates.length?'Suggerimenti basati sui tagli e sui confini dei sottotitoli. Nessun movimento è ancora applicato.':'Nessun movimento consigliato con questo ritmo.';
    automatic.candidates.forEach((c,i)=>{
      const label=element('label','library-check'), check=element('input');check.type='checkbox';check.checked=autoSelected.has(i);check.disabled=busy;
      check.addEventListener('change',()=>{if(check.checked)autoSelected.add(i);else autoSelected.delete(i);$('montage-auto-apply').disabled=busy||!autoSelected.size;});
      const fx=c.command.payload.effect;
      label.append(check,document.createTextNode(' '+seconds(c.output_time_ms)+' s · '+fx.kind+' · '+fx.end_scale_pct+'% · '+(c.evidence==='montage_cut_boundary'?'taglio':'confine sottotitolo')));list.append(label);
    });
    $('montage-auto-apply').disabled=busy||!autoSelected.size;
  }
  function faceProposal(){
    const f=currentJob?.face_proposal,s=scope();
    return f&&f.session===s.session&&f.variant===s.variant&&f.revision===project?.revision?f:null;
  }
  $('montage-face-suggest').addEventListener('click',()=>perform(()=>post('job',{kind:'face-reframe',...scope(),revision:project.revision,clip_id:m('clip').value,start_ms:Math.round(+m('start').value*1000),end_ms:Math.round(+m('end').value*1000),zoom_pct:+m('to').value})));
  $('montage-face-apply').addEventListener('click',()=>{const f=faceProposal();if(f?.command)command(f.command.type,f.command.payload);});
  function drawFace(){
    const f=faceProposal();
    $('montage-face-suggest').disabled=busy||!project?.clips.length;
    $('montage-face-review').hidden=!f;
    if(f){
      $('montage-face-status').textContent=f.status==='ready'?'Inquadratura proposta da campioni locali; controlla l’anteprima.':'Nessuna inquadratura sicura consigliata: volto assente, ambiguo, in movimento o effetto sovrapposto.';
      $('montage-face-apply').hidden=!f.command;$('montage-face-apply').disabled=busy;
    }
  }
  function drawFx(){
    $('montage-fx').hidden=!project?.clips.length;drawAuto();drawFace();
    const motion=project?.video_fx||[], dips=project?.video_transitions||[], clips=project?.clips||[];
    $('montage-fx-count').textContent=motion.length+' movimenti · '+dips.length+' transizioni';
    const newScope=JSON.stringify(scope());
    if(newScope!==fxScope){resetMotion();resetDip();fxScope=newScope;}
    const current=m('clip').value, currentDip=d('boundary').value;
    m('clip').replaceChildren(...clips.map((c,i)=>new Option((i+1)+'. '+c.source.filename,c.clip_id)));
    if(clips.some(c=>c.clip_id===current))m('clip').value=current;else motionRange();
    const boundaries=clips.slice(0,-1).filter((c,i)=>c.end_ms-c.start_ms>=1200&&clips[i+1].end_ms-clips[i+1].start_ms>=1200);
    d('boundary').replaceChildren(...boundaries.map(c=>{const i=clips.indexOf(c);return new Option((i+1)+' → '+(i+2),c.clip_id);}));
    if(boundaries.some(c=>c.clip_id===currentDip))d('boundary').value=currentDip;
    for(const id of motionFields)m(id).disabled=busy||!clips.length;
    m('save').disabled=busy||!clips.length;m('cancel').disabled=busy;
    d('boundary').disabled=d('duration').disabled=d('save').disabled=busy||!boundaries.length;d('cancel').disabled=busy;
    const list=$('montage-motion-list');list.replaceChildren();
    for(const fx of motion){
      const row=element('div','library-observation-row'), index=clips.findIndex(c=>c.clip_id===fx.segment_id);
      row.append(element('span','library-chip','Clip '+(index+1)),element('span','',fx.kind+' · '+seconds(fx.start_ms)+'–'+seconds(fx.end_ms)+' s · '+fx.start_scale_pct+'→'+fx.end_scale_pct+'%'),
        button('Modifica',()=>{motionId=fx.id;m('clip').value=fx.segment_id;m('kind').value=fx.kind;m('start').value=seconds(fx.start_ms);m('end').value=seconds(fx.end_ms);m('from').value=fx.start_scale_pct;m('to').value=fx.end_scale_pct;m('x').value=fx.anchor_x_pct;m('y').value=fx.anchor_y_pct;m('save').textContent='Salva movimento';m('cancel').hidden=false;},busy),
        button('Rimuovi movimento',()=>{if(motionId===fx.id)resetMotion();command('video.transform.remove',{effect_id:fx.id});},busy));list.append(row);
    }
    const trans=$('montage-dip-list');trans.replaceChildren();
    for(const tr of dips){
      const index=clips.findIndex(c=>c.clip_id===tr.left_segment_id),row=element('div','library-observation-row');
      row.append(element('span','library-chip',(index+1)+' → '+(index+2)),element('span','','Dip to black · '+tr.duration_ms+' ms'),
        button('Modifica transizione',()=>{dipId=tr.id;d('boundary').value=tr.left_segment_id;d('duration').value=tr.duration_ms;d('save').textContent='Salva transizione';d('cancel').hidden=false;},busy),
        button('Rimuovi transizione',()=>{if(dipId===tr.id)resetDip();command('video.transition.remove',{transition_id:tr.id});},busy));trans.append(row);
    }
    if(!boundaries.length)trans.append(element('p','muted','Il dip richiede almeno 1,2 s su entrambe le clip adiacenti.'));
  }
  function draw(p,t,j,locked){project=p;takes=t;currentJob=j;busy=locked;drawBenchmark();drawPause();drawCaptions();drawFx();}
  return {draw,pauseButton};
}
