'use strict';
/* SP-06 «Confronta bozze» in the multi-take Studio. It renders the D4
   montage_compare JSON (the same object pausio_compare_montage_drafts returns)
   for two positions of the variant's existing undo/redo history, and the
   private local experiment log. It owns no timeline state: «Torna a questa
   bozza» is a confirmed atomic batch of existing history.undo/redo commands,
   «Mantieni» only writes a log entry. It never approves, renders or exports.
   No caption text exists in the response; all strings via textContent. */
function createLibraryCompareUI({element,button,post,scope,time,play,perform,report}){
  const $=id=>document.getElementById(id);
  const root=$('compare-panel'), details=$('compare-options');
  const MAX_STEPS=24; // command-batch limit (montage_batch.MAX_BATCH_EDITS)
  const VARIABLES=[['cut_timing','Tempi dei tagli'],['pause_length','Lunghezza delle pause'],['clip_order','Ordine delle clip'],
    ['clip_selection','Scelta delle clip'],['captions','Sottotitoli'],['caption_emphasis','Parole chiave'],['visual_fx','Effetti visivi'],
    ['transitions','Transizioni'],['graphics','Grafiche'],['b_roll','B-roll'],['audio_mix','Mix audio'],['loudness','Loudness'],['other','Altro']];
  const VARIABLE=Object.fromEntries(VARIABLES);
  const VERDICT={kept:'mantenuta',reverted:'tornato indietro',undecided:'da decidere'};
  const POSITION={active:'attiva',past:'precedente',redo_tail:'annullata, ripristinabile'};
  const RENDER={current:'misurata sul render attuale di questa bozza',matched_digest:'misurata: il render di questa bozza esatta è ancora su disco',
    measured_report:'misurata dal report salvato: il video è stato sostituito, restano solo i numeri'};
  const UNKNOWN={no_measured_render_for_exact_digest:'nessuna anteprima misurata di questa bozza esatta',report_unavailable:'report di misura non disponibile'};
  // Short Italian names for D3 issue codes; unknown future codes stay as their ID.
  const CODES={timeline_empty:'timeline vuota',source_missing:'take mancante',source_file_missing:'originale mancante',
    source_metadata_mismatch:'take diverso',composition_asset_mismatch:'asset diverso',clip_very_short:'clip molto brevi',
    audio_absent:'nessun audio',voice_muted:'voce silenziata',caption_cut_at_join:'sottotitoli tagliati',caption_too_short:'sottotitoli brevi',
    caption_too_long:'sottotitoli lunghi',caption_reading_speed_high:'lettura veloce',caption_emphasis_dense:'troppe parole chiave',caption_word_focus_untimed:'parola per parola senza tempi',caption_word_focus_overuse:'troppa parola per parola',
    caption_flicker_gap:'pause minime fra sottotitoli',caption_font_outside_trial:'dimensione sottotitoli',captions_absent:'nessun sottotitolo',
    caption_source_orphaned:'sottotitoli orfani',render_absent:'nessuna anteprima',render_stale:'anteprima superata',
    loudness_unmeasured:'loudness non misurata',loudness_off_target:'loudness fuori target',true_peak_over_ceiling:'picco oltre il massimo',
    black_frames_not_measured:'neri non verificati',listening_not_performed:'ascolto non verificato',final_approval_pending:'conferma finale da fare'};
  const num=(v,d=1)=>(v<0?'−':v>0?'+':'')+Math.abs(v).toFixed(d).replace('.',',');
  const abs=(v,d=1)=>(v<0?'−':'')+Math.abs(v).toFixed(d).replace('.',',');
  const sec=ms=>num(ms/1000,2)+' s';
  let key='', project=null, history=null, historyRev=null, result=null, entries=[], seq=0, busyNow=true, loaded=false;

  const intro=element('p','muted','Confronta due posizioni della cronologia di questa variante. Solo lettura: nessuna istantanea, nessuna anteprima generata.');
  const form=element('div','library-compare-form');
  const pick=(id,label)=>{const l=element('label','',label);const s=document.createElement('select');s.id=id;l.append(s);form.append(l);return s;};
  const baseSelect=pick('compare-baseline','Bozza di partenza'), candSelect=pick('compare-candidate','Bozza candidata');
  const run=button('Confronta',()=>compare(true));run.id='compare-run';run.classList.replace('button-outline','button-primary');
  form.append(run);
  const status=element('p','library-compare-status');status.id='compare-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const out=element('div','library-compare-result');out.id='compare-result';
  const selection=element('p','library-compare-selection');selection.id='compare-selection';selection.setAttribute('aria-live','polite');selection.hidden=true;
  const decision=element('div','library-compare-decision');decision.id='compare-decision';decision.hidden=true;
  const varLabel=element('label','','Variabile provata');const variable=document.createElement('select');variable.id='compare-variable';
  for(const [v,l] of VARIABLES)variable.append(new Option(l,v));variable.value='other';varLabel.append(variable);
  const noteLabel=element('label','','Nota privata (resta su questo Mac)');const note=document.createElement('input');note.id='compare-note';note.maxLength=280;note.autocomplete='off';noteLabel.append(note);
  const keep=button('Mantieni',()=>choose('kept'));keep.id='compare-keep';
  const undecided=button('Registra senza decidere',()=>choose('undecided'));undecided.id='compare-undecided';
  const actions=element('div','library-inline');actions.append(keep,undecided);
  decision.append(element('h4','','Decisione'),varLabel,noteLabel,actions,
    element('p','muted','«Mantieni» registra solo l’esperimento. «Torna a questa bozza» usa Annulla/Ripeti e resta reversibile. Nessuna conferma finale né export.'));
  const logBox=element('section','library-compare-log');logBox.id='compare-log';
  root.replaceChildren(intro,form,status,out,selection,decision,logBox);

  const ref=v=>{if(!v)return null;const [i,d]=v.split(':');return {history_index:Number(i),digest:d};};
  const val=r=>r.history_index+':'+r.digest;
  function say(text,error=false){status.textContent=text;status.classList.toggle('is-error',error);}
  function optionLabel(p){return '#'+p.history_index+' · '+(p.command_type||'timeline vuota')+' ('+POSITION[p.position]+')';}
  function fill(select,points,wanted){
    select.replaceChildren(...points.map(p=>new Option(optionLabel(p),val(p))));
    if(wanted&&points.some(p=>val(p)===wanted))select.value=wanted;
    return select.value===wanted;
  }
  async function loadHistory(){
    if(!project)return;
    const n=++seq;
    try{
      const value=await post('montage-experiments',scope());
      if(n!==seq)return;
      history=value.history;entries=value.entries;loaded=true;historyRev=value.revision;
      const points=history.points.slice().reverse();
      const cursor=history.cursor, wantB=baseSelect.value, wantC=candSelect.value;
      const defB=points.find(p=>p.history_index===cursor-1), defC=points.find(p=>p.history_index===cursor);
      const keptB=fill(baseSelect,points,wantB||(defB&&val(defB))), keptC=fill(candSelect,points,wantC||(defC&&val(defC)));
      if((wantB&&!keptB)||(wantC&&!keptC)){
        fill(baseSelect,points,defB&&val(defB));fill(candSelect,points,defC&&val(defC));
        result=null;drawResult();
        say('Una bozza selezionata non è più nella cronologia (un nuovo intervento dopo Annulla l’ha eliminata): ripristinata la scelta predefinita.',true);
      }
      if(history.omitted_older)say((status.textContent?status.textContent+' ':'')+'Le '+history.omitted_older+' posizioni più vecchie non sono elencate.');
      drawLog();sync();
    }catch(e){if(n===seq)say(e.message||'Cronologia non disponibile.',true);}
  }
  async function compare(manual){
    if(!project||!baseSelect.value||!candSelect.value)return;
    const n=++seq, revision=project.revision;
    run.disabled=true;say('Confronto in corso…');
    try{
      const value=await post('montage-compare',{...scope(),revision,baseline:ref(baseSelect.value),candidate:ref(candSelect.value)});
      if(n!==seq)return;
      result=value;drawResult();
      say('Confronto alla revisione '+value.revision+': '+(value.identical?'le due bozze producono lo stesso montaggio.':'durata '+sec(value.deltas.duration_ms)+'.'));
      if(manual&&document.activeElement===document.body)run.focus();
    }catch(e){if(n===seq){result=null;drawResult();say(e.message||'Confronto non riuscito.',true);}}
    finally{if(n===seq)sync();}
  }
  function side(label,s,which){
    const box=element('section','library-compare-side');box.dataset.side=which;box.dataset.historyIndex=String(s.history_index);box.dataset.position=s.position;
    box.append(element('h4','',label+' · #'+s.history_index+' ('+POSITION[s.position]+')'));
    const dl=element('dl','library-metrics');
    const row=(k,v)=>dl.append(element('dt','muted',k),element('dd','',v));
    row('Durata',time(s.duration_ms));row('Clip',String(s.clip_count));
    row('Tagli',s.joins.count+(s.joins.inside_words==null?'':' · '+s.joins.inside_words+' dentro parole')+' · parole: '+wordState(s.joins.word_check));
    row('Sottotitoli',s.captions.cue_count+' frasi · '+s.captions.cue_overlaps+' sovrapposizioni');
    row('Verifica',['error','warning','unknown'].map(k=>s.readiness.summary[k]+' '+({error:'errori',warning:'avvisi',unknown:'da verificare'})[k]).join(' · '));
    const evidence=s.render.status==='measured_report'?'measured_report':s.loudness.status;
    const loud=element('dd','library-compare-loudness');loud.dataset.evidence=evidence;
    loud.textContent=s.loudness.status==='measured'
      ?abs(s.loudness.integrated_lufs)+' LUFS'+(s.loudness.true_peak_dbtp==null?'':' · picco '+abs(s.loudness.true_peak_dbtp)+' dBTP')+' — '+(RENDER[s.render.status]||'misurata')+(s.loudness.measured_on==='review'?' (copia leggera)':'')
      :'Sconosciuta — '+(UNKNOWN[s.loudness.reason]||'nessuna misura esatta')+'.';
    dl.append(element('dt','muted','Loudness'),loud);
    box.append(dl);
    if(s.position!=='active'){
      const back=button('Torna a questa bozza',()=>goTo(s,which));back.classList.add('library-compare-goto');back.dataset.side=which;
      back.setAttribute('aria-label','Torna a questa bozza: '+label+' #'+s.history_index);box.append(back);
    }else box.append(element('p','muted','È la bozza attiva.'));
    return box;
  }
  const wordState=s=>({checked:'verificate',partial:'verifica parziale',unknown:'sconosciute'})[s]||s;
  function wordText(w){
    if(w.status==='unknown')return 'sconosciuta'+(w.reason==='text_consent_required'?' (serve il consenso al testo)':'');
    const hits=(w.intersections||[]).length;
    const base=hits?hits+' nuovi tagli dentro una parola':'nessun nuovo taglio dentro una parola';
    return w.status==='partial'?base+'; '+w.boundaries_without_word_timing+' di '+w.new_boundaries+' senza tempi delle parole (verifica parziale)':base+' ('+w.new_boundaries+' nuovi tagli verificati)';
  }
  function drawResult(){
    out.replaceChildren();selection.hidden=true;decision.hidden=!result;
    if(!result){out.removeAttribute('data-revision');return;}
    const r=result, d=r.deltas;
    out.dataset.revision=String(r.revision);out.dataset.baselineIndex=String(r.baseline.history_index);out.dataset.candidateIndex=String(r.candidate.history_index);
    const sides=element('div','library-compare-sides');
    sides.append(side('Partenza',r.baseline,'baseline'),side('Candidata',r.candidate,'candidate'));
    const ul=element('ul','library-compare-deltas');ul.id='compare-deltas';
    const item=(k,label,text,value)=>{const li=element('li','');li.dataset.delta=k;li.dataset.value=JSON.stringify(value);
      li.append(element('span','library-compare-label',label),element('span','',text));ul.append(li);};
    item('duration_ms','Durata',sec(d.duration_ms),d.duration_ms);
    for(const [k,l] of [['added','aggiunte'],['removed','rimosse'],['changed','modificate'],['moved','spostate']])
      item('clips.'+k,'Clip '+l,String(d.clips[k].count),d.clips[k].count);
    item('joins.count','Tagli',num(d.joins.count,0),d.joins.count);
    item('joins.added','Tagli nuovi',d.joins.added+(d.joins.added_output_ms.length?' a '+d.joins.added_output_ms.map(time).join(', '):'')+' · tagli ripetuti fra gli stessi punti contati uno per uno',d.joins.added_output_ms);
    item('joins.removed','Tagli tolti',String(d.joins.removed),d.joins.removed);
    item('joins.words','Parole ai tagli',wordText(d.joins.new_boundaries_inside_words),d.joins.new_boundaries_inside_words.status);
    item('captions.cue_count','Frasi dei sottotitoli',num(d.captions.cue_count,0)+' (+'+d.captions.cues_added.count+' / −'+d.captions.cues_removed.count+')',d.captions.cue_count);
    item('captions.cue_overlaps','Sovrapposizioni sottotitoli',num(d.captions.cue_overlaps,0),d.captions.cue_overlaps);
    const codes=Object.entries(d.issues);
    item('issues','Segnalazioni QC',codes.length?codes.map(([c,v])=>(CODES[c]||c)+' '+num(v,0)).join(' · '):'nessuna differenza',d.issues);
    item('loudness','Loudness',d.loudness.status==='measured'?num(d.loudness.integrated_lu)+' LU'+(d.loudness.true_peak_db==null?'':' · picco '+num(d.loudness.true_peak_db)+' dB'):'non confrontabile: serve una misura esatta di entrambe le bozze',d.loudness.status);
    const frames=element('section','library-compare-frames');frames.id='compare-frames';
    const m=r.matched_frames;
    frames.append(element('h4','','Stessi istanti sorgente'));
    if(m.status!=='computed'||!m.matches.length)frames.append(element('p','muted','Nessun istante sorgente in comune fra le due bozze.'));
    else{
      frames.append(element('p','muted','Sorgente in comune: '+abs(m.shared_source_ms/1000,2)+' s. Pausio non conserva immagini delle bozze passate: si vede solo l’anteprima della bozza attiva, se aggiornata.'));
      const list=element('div','library-inline');
      for(const hit of m.matches){
        const b=button(time(hit.baseline_output_ms)+' → '+time(hit.candidate_output_ms),()=>seek(hit));
        b.classList.add('library-compare-instant');b.dataset.sourceMs=String(hit.source_ms);
        b.setAttribute('aria-label','Stesso istante: partenza '+time(hit.baseline_output_ms)+', candidata '+time(hit.candidate_output_ms));
        list.append(b);
      }
      frames.append(list);
    }
    out.append(sides,ul,frames);
    sync();
  }
  function seek(hit){
    const fetch=result.matched_frames.fetch.edited_output, assembly=$('assembly-player');
    const which=fetch.candidate?'candidate':fetch.baseline?'baseline':null;
    let message;
    if(which&&project&&project.preview_ready&&assembly&&assembly.getAttribute('src')){
      const at=which==='candidate'?hit.candidate_output_ms:hit.baseline_output_ms;
      const go=()=>{try{assembly.currentTime=at/1000;}catch(_){}};
      if(assembly.readyState>=1)go();else assembly.addEventListener('loadedmetadata',go,{once:true});
      assembly.scrollIntoView({block:'center'});
      const other=which==='candidate'?'di partenza':'candidata';
      message='Anteprima della bozza '+(which==='candidate'?'candidata':'di partenza')+' (attiva) a '+time(at)+'. La bozza '+other+' è storica: nessuna immagine conservata, solo i tempi.';
    }else{
      play(hit.asset_id,hit.source_ms);
      message='Nessuna anteprima aggiornata della bozza attiva e nessuna immagine delle bozze storiche: take originale a '+time(hit.source_ms)+' (tempo sorgente).';
    }
    selection.hidden=false;selection.textContent=message;
  }
  async function goTo(s,which){
    if(!project||!history)return;
    const steps=s.history_index-history.cursor;
    if(!steps)return;
    if(Math.abs(steps)>MAX_STEPS){say('Bozza troppo lontana ('+Math.abs(steps)+' passi, massimo '+MAX_STEPS+'): usa più volte Annulla/Ripeti.',true);return;}
    const verb=steps<0?'Annulla':'Ripeti';
    if(!confirm('Tornare alla bozza #'+s.history_index+'? Pausio esegue '+Math.abs(steps)+' passi di «'+verb+'» in un’unica operazione: resta reversibile con ↶/↷. Un nuovo intervento dopo Annulla elimina le bozze annullate. Nessuna conferma finale né export.'))return;
    const pair={baseline:ref(baseSelect.value),candidate:ref(candSelect.value)}, revision=project.revision;
    const verdict=which==='baseline'?'reverted':'kept';
    await perform(async()=>{
      const state=await post('command-batch',{...scope(),revision,commands:Array.from({length:Math.abs(steps)},()=>({type:steps<0?'history.undo':'history.redo',payload:{}}))});
      await post('montage-experiment',{...scope(),revision:state.project.revision,...pair,variable:variable.value,verdict,...(note.value.trim()?{note:note.value}:{})});
      note.value='';
    },'Tornato alla bozza #'+s.history_index+'. Esperimento registrato.');
    await loadHistory();await compare(false);
  }
  async function choose(verdict){
    if(!result||!project)return;
    try{
      await post('montage-experiment',{...scope(),revision:project.revision,baseline:{history_index:result.baseline.history_index,digest:result.baseline.digest},
        candidate:{history_index:result.candidate.history_index,digest:result.candidate.digest},variable:variable.value,verdict,...(note.value.trim()?{note:note.value}:{})});
      note.value='';report(verdict==='kept'?'Bozza mantenuta: esperimento registrato.':'Esperimento registrato.');
      await loadHistory();
    }catch(e){say(e.message||'Registrazione non riuscita.',true);}
  }
  function drawLog(){
    logBox.replaceChildren(element('h4','','Diario esperimenti (solo su questo Mac)'));
    if(!entries.length){logBox.append(element('p','muted','Nessun esperimento registrato per questa variante.'));return;}
    const ol=element('ol','library-compare-entries');
    for(const e of entries.slice(0,10)){
      const li=element('li','');li.dataset.verdict=e.verdict;li.dataset.variable=e.variable;
      const m=e.measures;
      li.append(element('span','library-compare-label',VERDICT[e.verdict]+' · '+VARIABLE[e.variable]),
        element('span','','#'+e.baseline.history_index+' → #'+e.candidate.history_index+' · durata '+sec(m.duration_ms)+(e.evidence_unavailable.length?' · prove mancanti: '+e.evidence_unavailable.length:'')));
      if(e.note)li.append(element('span','muted','Nota: '+e.note));
      ol.append(li);
    }
    logBox.append(ol);
    if(entries.length>10)logBox.append(element('p','muted',(entries.length-10)+' esperimenti meno recenti non mostrati (massimo 100 conservati).'));
  }
  function sync(){
    const off=busyNow||!project;
    for(const el of [baseSelect,candSelect,run,keep,undecided,variable,note])el.disabled=off;
    run.disabled=off||!baseSelect.value||!candSelect.value;
    for(const b of out.querySelectorAll('.library-compare-goto'))b.disabled=off;
  }
  details.addEventListener('toggle',()=>{if(details.open&&project&&!loaded)loadHistory();});
  return {
    draw(p,busy,nextKey){
      if(nextKey!==key){key=nextKey;history=null;historyRev=null;result=null;entries=[];loaded=false;seq++;
        baseSelect.replaceChildren();candSelect.replaceChildren();say('');drawResult();drawLog();}
      project=p||null;busyNow=busy;
      details.hidden=!p;
      if(!p){sync();return;}
      // Follow edits made elsewhere (undo, trim, Director batches): the history list is cheap to re-read.
      if(loaded&&!busy&&historyRev!==p.revision){historyRev=p.revision;loadHistory();
        if(result&&result.revision!==p.revision)say('Il montaggio è cambiato dopo il confronto: premi «Confronta».');}
      else if(details.open&&!loaded&&!busy)loadHistory();
      sync();
    },
  };
}
