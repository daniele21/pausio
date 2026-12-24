'use strict';
/* D3 publication readiness in the multi-take Studio. Read-only: it renders the
   montage_readiness JSON (the same object pausio_get_montage_readiness returns),
   never edits, renders or approves. Issue ranges are edited-output ms; a click
   seeks the rendered preview when it is current, otherwise the source take at
   the projected source time. No caption text exists in the response; all
   strings are set via textContent. */
function createLibraryReadinessUI({element,button,post,scope,time,play,openRange}){
  const $=id=>document.getElementById(id);
  const root=$('readiness-panel'), details=$('readiness-options');
  const SEVERITY={error:'Errori',warning:'Avvisi',unknown:'Da verificare',info:'Informazioni'};
  const SINGULAR={error:'errore',warning:'avviso',unknown:'da verificare',info:'informazione'};
  // Italian label and hint per issue code; unknown future codes fall back to the server text.
  const CODES={
    timeline_empty:['Timeline vuota','Aggiungi almeno una clip da un take.'],
    source_missing:['Take non più nella sessione','Sostituisci o rimuovi la clip.'],
    source_file_missing:['Originale mancante o modificato','Reimporta il take nello Studio o rimuovi la clip.'],
    source_metadata_mismatch:['Take diverso dal progetto','Durata o audio del take non corrispondono: sostituisci la clip.'],
    composition_asset_mismatch:['Asset di composizione mancante o diverso','Reimporta o rimuovi l’asset.'],
    clip_very_short:['Clip molto breve','Può sembrare un errore al taglio: allungala, uniscila o rimuovila.'],
    audio_absent:['Nessun audio','Nessuna clip o traccia ha suono: conferma che il video muto sia voluto.'],
    voice_muted:['Voce silenziata nel mixer','Riattiva la voce nell’audio del montaggio.'],
    caption_cut_at_join:['Sottotitolo tagliato da un taglio','Sposta il taglio a fine frase o modifica i tempi del sottotitolo.'],
    caption_too_short:['Sottotitolo troppo breve','Resta a schermo troppo poco per essere letto.'],
    caption_too_long:['Sottotitolo troppo lungo','Supera le due righe di Pausio: accorcialo o dividilo.'],
    caption_reading_speed_high:['Lettura troppo veloce','Accorcia il testo o allunga la frase.'],
    caption_emphasis_dense:['Troppe parole chiave','Evidenzia una o due parole per frase: se tutto è in risalto, niente lo è.'],
    caption_too_many_lines:['Troppe righe','A questa dimensione il sottotitolo supera le righe previste: dividilo a una pausa o accorcialo.'],
    caption_word_too_wide:['Parola troppo larga','Una parola supera la larghezza sicura e non può andare a capo: riduci il font o riscrivila.'],
    caption_width_unknown:['Larghezza non stimabile','Emoji o caratteri speciali: controlla i sottotitoli su un fotogramma dell’anteprima.'],
    caption_flicker_gap:['Pausa minima fra sottotitoli','Una pausa così breve può sfarfallare: chiudila o allargala.'],
    caption_font_outside_trial:['Dimensione sottotitoli fuori prova','La prova usa 60–72 px a 1080×1920: verifica la leggibilità sul telefono.'],
    captions_absent:['Nessun sottotitolo','Genera e rivedi i sottotitoli se la piattaforma li richiede.'],
    caption_source_orphaned:['Sottotitoli di un take non usato','Non vengono mostrati; rigenera i sottotitoli per eliminarli.'],
    render_absent:['Nessuna anteprima di questa versione','Genera l’anteprima per misurare loudness e picco reale.'],
    render_stale:['Anteprima di una versione precedente','Le sue misure non vengono riutilizzate: genera una nuova anteprima.'],
    loudness_unmeasured:['Loudness non misurata','Loudness e picco reale si misurano solo su un’anteprima aggiornata.'],
    loudness_off_target:['Loudness fuori target','Regola il mastering, genera di nuovo l’anteprima e ascolta.'],
    true_peak_over_ceiling:['Picco reale oltre il massimo','Riduci i gain o attiva il mastering, poi genera di nuovo l’anteprima.'],
    black_frames_not_measured:['Nero e fermo immagine non misurati','Si misurano solo su un’anteprima completa aggiornata: generala di nuovo.'],
    black_frames:['Fotogrammi neri','Misurati nell’anteprima. Su un taglio o all’inizio/fine sono un difetto tecnico: accorcia la clip o sposta il taglio.'],
    frozen_frames:['Fermo immagine','Fotogrammi identici misurati nell’anteprima. Se finisce su un taglio o alla fine è un difetto di durata: accorcia la clip.'],
    audio_silence_long:['Silenzio lungo','Pausa misurata nell’anteprima: conferma che sia voluta o accorciala.'],
    layout_overlap:['Elementi sovrapposti','Due elementi visibili insieme si sovrappongono (geometria stimata): spostane o ritardane uno.'],
    layout_occluded:['Elemento coperto','Un elemento è disegnato sotto un altro nello stesso momento e può sparire: spostalo o ritardalo.'],
    layout_safe_area:['Fuori area sicura social','Entra in una zona dell’interfaccia 9:16 (profilo Pausio, da verificare sul telefono): avvicinalo al centro.'],
    safe_area_profile:['Area sicura usata dai controlli','Profilo della piattaforma di destinazione usato per layout, ricette e sottotitoli. Sceglilo in «Piattaforma di destinazione».'],
    layout_geometry_unknown:['Geometria non calcolabile','Pausio non sa misurare questo elemento: controlla il fotogramma nell’anteprima.'],
    listening_not_performed:['Ascolto non verificato','Pausio non giudica comprensibilità o difetti audio: ascolta l’anteprima.'],
    final_approval_pending:['Conferma finale da fare','Conferma ed export restano manuali nello Studio.'],
    speech_word_clipped:['Parola tagliata','Il taglio cade dentro una parola con tempi verificati: sposta il bordo della clip a fine parola e ascolta.'],
    speech_edge_tight:['Taglio troppo vicino a una parola','Il taglio è entro il margine acustico di una parola: ascolta e allarga il bordo se la parola suona tagliata.'],
    speech_edge_unverified:['Taglio senza tempi parola','Nessun tempo parola vicino a questo taglio (il silenzio non viene mai presunto): ascolta il punto.'],
    speech_evidence_not_authorized:['Tempi parola non autorizzati','Senza accesso al testo i tagli restano da verificare: ascolta ogni giunzione.'],
    speech_timing_coverage_partial:['Tempi parola incompleti','Parte dell’audio usato di questo take non ha tempi parola: esegui la trascrizione locale o rigenera i sottotitoli.'],
    duplicate_source_span:['Stesso audio ripetuto','Lo stesso tratto del take suona due volte: accorcia o rimuovi una clip se non è voluto.'],
    repeated_join:['Giunzione ripetuta','La stessa giunzione (stessi take e bordi) compare più volte: rimuovi la clip ripetuta se non è voluta.'],
  };
  const EVIDENCE={timeline:'timeline',library_metadata:'metadati libreria',preview_report:'misura anteprima',
    stale_render:'anteprima superata',not_available:'non disponibile',report_unavailable:'misura non disponibile',
    not_measured:'non misurato da Pausio',caption_word_timing:'tempi parola dei sottotitoli',
    asr_transcript:'trascrizione locale',vad:'rilevamento silenzi (solo indizio)',none:'nessun tempo parola',
    not_authorized:'accesso al testo non concesso',
    signal_measured:'misura segnale sull’anteprima',layout_geometry:'geometria del layout',
    project_setting:'scelta del progetto',default:'predefinito di Pausio'};
  const KIND={caption:'sottotitolo',graphic:'grafica',scene_card:'scheda scena',scene_fullscreen:'scena a schermo intero',
    scene_split:'scena divisa',pip_image:'immagine PIP',pip_video:'video PIP',broll_fullscreen:'B-roll a schermo intero',safe_area:'area sicura',scene:'scena'};
  const ZONE={safe_top:'in alto',safe_bottom:'in basso',safe_right_rail:'colonna pulsanti a destra',safe_left:'bordo sinistro',safe_right:'bordo destro'};
  const PLATFORM={social_9x16_v1:'Social 9:16 generico',meta_reels_conservative:'Meta Reels (prudente)',youtube_shorts:'YouTube Shorts (ipotesi)',
    tiktok:'TikTok (ipotesi)',multi_platform_prudent:'Multi-piattaforma prudente'};
  const num=(v,d=1)=>(v<0?'−':'')+Math.abs(v).toFixed(d).replace('.',',');
  const sec=ms=>num(ms/1000,2)+' s';
  // Readable measured values; IDs (random caption/clip IDs) are omitted on purpose.
  const MEASURE={duration_ms:['durata',sec],threshold_ms:['soglia',sec],visible_ms:['visibile',sec],cue_ms:['durata frase',sec],
    gap_ms:['pausa',sec],characters:['caratteri',v=>String(v)],chars_per_second:['caratteri/s',v=>num(v)],
    threshold:['soglia',v=>Number.isInteger(v)?String(v):num(v)],font_size_px:['dimensione',v=>v+' px'],
    trial_range_px:['prova',v=>v.join('–')+' px'],canvas:['tela',v=>String(v).replace('x','×')],
    integrated_lufs:['loudness',v=>num(v)+' LUFS'],target_lufs:['target',v=>num(v)+' LUFS'],tolerance_lu:['tolleranza',v=>'±'+num(v)+' LU'],
    true_peak_dbtp:['picco reale',v=>num(v)+' dBTP'],ceiling_dbtp:['massimo',v=>num(v)+' dBTP'],
    status:['stato',v=>({missing:'mancante',file_missing:'file mancante',metadata_mismatch:'metadati diversi'})[v]||String(v)],
    estimated_lines:['righe stimate',v=>String(v)],max_lines:['massimo righe',v=>String(v)],
    line_limit:['larghezza utile',v=>String(v)],widest_word:['parola più larga',v=>String(v)],
    unit:['unità',v=>v==='chars'?'caratteri':'px a 1080×1920'],
    cues:['frasi',v=>String(v)],crosses_join:['attraversa un taglio',v=>v?'sì':'no'],measured_on:['misurato su',v=>v==='review'?'copia leggera':'anteprima'],
    edge:['bordo',v=>v==='start'?'inizio clip':'fine clip'],source_ms:['tempo take',sec],output_ms:['tempo montaggio',sec],
    nearest_word_boundary_ms:['distanza dalla parola',v=>Math.round(v)+' ms'],inside_word:['dentro la parola',v=>v?'sì':'no'],
    padding_ms:['margine',v=>Math.round(v)+' ms'],quiet_interval:['tratto silenzioso',v=>v?'sì (non è una prova)':'no'],
    overlap_ms:['ripetuto',sec],first_output_ms:['prima volta a',sec],count:['occorrenze',v=>String(v)],
    used_ms:['audio usato',sec],timed_ms:['con tempi parola',sec],coverage_pct:['copertura',v=>num(v)+' %'],
    untimed_spans:['tratti senza tempi',v=>String(v)],edges:['tagli',v=>String(v)],
    class:['tipo',v=>v==='engineering'?'difetto tecnico':'scelta editoriale'],at_join:['su un taglio',v=>v?'sì':'no'],
    a_kind:['elemento',v=>KIND[v]||String(v)],b_kind:['con',v=>KIND[v]||String(v)],b_id:['zona',v=>ZONE[v]||null],
    profile_id:['profilo',v=>PLATFORM[v]||String(v)],profile:['profilo',v=>PLATFORM[v]||String(v)],version:['versione',v=>'v'+v],
    source:['origine',v=>v==='project'?'scelta del progetto':'predefinito'],verified:['verificato',v=>v?'sì':'no (da verificare sul telefono)'],
    basis:['fonte',v=>({published_guidance:'linee guida pubblicate',assumption:'ipotesi',derived:'unione dei profili',stored:'salvato nel progetto'})[v]||String(v)],
    overlap_px:['sovrapposizione',v=>v.join('×')+' px'],geometry:['geometria',v=>({estimated:'stimata',conservative:'prudente',exact:'esatta',asset_dimensions:'da file',template:'modello',full_frame:'schermo intero'})[v]||String(v)]};
  let key='', project=null, report=null, requested=false, inflight=false, seq=0, highlight=null, lastSig='';

  const head=element('div','library-readiness-head');
  const refreshButton=button('Verifica ora',()=>load(true));
  refreshButton.id='readiness-refresh';refreshButton.setAttribute('aria-describedby','readiness-scope');
  const status=element('p','library-readiness-status');status.id='readiness-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  head.append(refreshButton,status);
  const scopeNote=element('p','muted','Controlla la versione attuale del montaggio. Non modifica nulla e non genera anteprime.');scopeNote.id='readiness-scope';
  const manual=element('p','library-readiness-manual','I fotogrammi neri, il fermo immagine e i silenzi lunghi sono misurati solo sull’anteprima completa aggiornata; il layout è una stima geometrica. Pausio non verifica l’ascolto: guarda e ascolta l’anteprima. La conferma finale e l’export restano manuali.');
  const render=element('div','library-readiness-render');render.id='readiness-render';
  const summary=element('div','library-readiness-summary');summary.id='readiness-summary';
  const selection=element('p','library-readiness-selection');selection.id='readiness-selection';selection.setAttribute('aria-live','polite');selection.hidden=true;
  const list=element('div','library-readiness-issues');list.id='readiness-issues';
  root.replaceChildren(head,scopeNote,manual,render,summary,selection,list);

  const sig=p=>p?[p.revision,!!p.preview_ready,!!p.review_ready].join(':'):'';
  async function load(manualRequest){
    if(!project||inflight)return;
    requested=true;inflight=true;const n=++seq, revision=project.revision;
    refreshButton.disabled=true;status.classList.remove('is-error');status.textContent='Verifica in corso…';
    try{
      const value=await post('montage-readiness',{...scope(),revision});
      if(n!==seq)return;
      report=value;lastSig=sig(project);
      drawReport();
      status.textContent=summaryText(value);
    }catch(e){
      if(n!==seq)return;
      // A revision that moved meanwhile is retried by the next draw.
      if(project&&project.revision!==revision){lastSig='';status.textContent='Il montaggio è cambiato: aggiorno la verifica…';}
      else{status.classList.add('is-error');status.textContent=e.message||'Verifica non riuscita.';}
    }finally{
      if(n===seq){inflight=false;refreshButton.disabled=!project;}
      if(n===seq&&project&&lastSig!==sig(project)&&details.open)load(false);
    }
    if(manualRequest&&n===seq&&document.activeElement===document.body)refreshButton.focus();
  }
  function summaryText(r){
    const s=r.summary, parts=[];
    for(const k of ['error','warning','unknown','info'])if(s[k])parts.push(s[k]+' '+(s[k]===1?SINGULAR[k]:SEVERITY[k].toLowerCase()));
    return 'Verifica della revisione '+r.revision+': '+(parts.join(', ')||'nessuna segnalazione')+'.';
  }
  function drawRender(){
    render.replaceChildren();
    if(!report)return;
    const r=report.render, m=report.measurements, t=report.targets, title=element('p','library-readiness-render-title');
    const kind=r.kind==='review'?'copia leggera':'anteprima';
    render.dataset.status=r.status;
    if(r.status==='current'){
      title.textContent='Anteprima aggiornata: misure sulla '+kind+' di questa versione.';
      render.append(title);
      const dl=element('dl','library-metrics');
      const row=(label,value)=>dl.append(element('dt','muted',label),element('dd','',value));
      if(m.integrated_lufs!=null)row('Loudness integrata',num(m.integrated_lufs)+' LUFS');
      else row('Loudness integrata','non misurata');
      row('Target',num(t.integrated_lufs)+' LUFS ±'+num(t.tolerance_lu)+(t.source==='project_master'?' (mastering)':' (piano social)'));
      if(m.true_peak_dbtp!=null)row('Picco reale',num(m.true_peak_dbtp)+' dBTP (max '+num(t.true_peak_dbtp)+')');
      if(m.loudness_range_lu!=null)row('Escursione',num(m.loudness_range_lu)+' LU');
      const signal=(x,unit)=>x&&x.status==='measured'?(x.unintended?x.unintended+' '+unit+' ('+sec(x.unintended_ms)+')':'nessuno')+(x.intentional?' · '+x.intentional+' voluti':''):'non misurato';
      row('Fotogrammi neri',signal(m.black_frames,'tratti'));
      row('Fermo immagine',signal(m.frozen_frames,'tratti'));
      if(m.silence)row('Silenzi lunghi',m.silence.status==='measured'?(m.silence.intervals?m.silence.intervals+' ('+sec(m.silence.silent_ms)+')':'nessuno'):m.silence.status==='no_audio'?'senza audio':'non misurati');
      render.append(dl);
    }else{
      title.textContent=r.status==='stale'?'L’anteprima esistente riguarda una versione precedente: loudness e picco restano sconosciuti.'
        :'Nessuna anteprima di questa versione: loudness e picco restano sconosciuti.';
      const go=button('Vai a «Genera anteprima»',()=>{const b=$('preview');b.scrollIntoView({block:'center'});b.focus();});
      go.classList.add('library-readiness-go');
      render.append(title,element('p','muted','Genera l’anteprima dagli originali, poi la verifica si aggiorna da sola.'),go);
    }
    if(r.job?.status==='running')render.append(element('p','muted',(r.job.kind==='review'?'Copia leggera':'Anteprima')+' in preparazione…'));
  }
  function drawSummary(){
    summary.replaceChildren();
    if(!report)return;
    const s=report.summary, verdict=element('p','library-readiness-verdict');
    verdict.textContent=s.status==='blocked'?'Bloccato: correggi gli errori prima di pubblicare.'
      :'Da rivedere: Pausio non dichiara mai un video pronto da solo.';
    verdict.dataset.status=s.status;
    const chips=element('div','library-inline');
    for(const k of ['error','warning','unknown','info']){
      const chip=element('span','library-chip library-readiness-chip',SEVERITY[k]+' '+s[k]);
      chip.dataset.severity=k;chip.dataset.count=String(s[k]);chips.append(chip);
    }
    summary.append(verdict,chips);
    if(report.issues_omitted)summary.append(element('p','muted',report.issues_omitted+' segnalazioni non mostrate (limite 120).'));
  }
  function measuredText(m){
    if(!m||typeof m!=='object')return '';
    const parts=[];
    for(const [k,v] of Object.entries(m)){if(v==null||!MEASURE[k])continue;const text=MEASURE[k][1](v);if(text!=null)parts.push(MEASURE[k][0]+' '+text);}
    return parts.join(' · ');
  }
  const issueKey=i=>i.code+'@'+(i.output_range?i.output_range.start_ms:'-');
  function drawIssues(){
    const active=document.activeElement, focused=list.contains(active)?active.dataset.issueKey:null;
    list.replaceChildren();
    if(!report)return;
    for(const severity of ['error','warning','unknown','info']){
      const rows=report.issues.filter(i=>i.severity===severity);
      if(!rows.length)continue;
      const group=element('section','library-readiness-group');group.dataset.severity=severity;
      const h=element('h4','',SEVERITY[severity]+' ('+rows.length+')');
      const ul=element('ul','library-readiness-list');
      for(const issue of rows){
        const [label,hint]=CODES[issue.code]||[issue.code,issue.suggestion];
        const li=element('li','library-readiness-item');
        li.dataset.code=issue.code;li.dataset.severity=severity;
        const range=issue.output_range;
        const bits=[element('span','library-readiness-label',label)];
        if(range){
          li.dataset.startMs=String(range.start_ms);li.dataset.endMs=String(range.end_ms);
          bits.push(element('span','library-chip',time(range.start_ms)+' – '+time(range.end_ms)));
          const go=element('button','library-readiness-issue');go.type='button';
          go.dataset.issueKey=issueKey(issue);
          go.setAttribute('aria-label',label+', '+time(range.start_ms)+' – '+time(range.end_ms)+'. Vai al punto nel montaggio');
          go.append(...bits);go.addEventListener('click',()=>seek(range,label));
          li.append(go);
        }else{const row=element('div','library-readiness-issue is-static');row.append(...bits);li.append(row);}
        const measured=measuredText(issue.measured);
        if(measured)li.append(element('p','library-readiness-measured',measured));
        li.append(element('p','muted',hint));
        if(issue.evidence&&EVIDENCE[issue.evidence])li.lastChild.textContent+=' Fonte: '+EVIDENCE[issue.evidence]+'.';
        if(range&&openRange){
          // SP-05 «vai al problema»: a 2/5/8 s range preview centred on the issue.
          const center=Math.round((range.start_ms+range.end_ms)/2), go=element('div','library-readiness-range');
          go.append(element('span','muted','Intervallo:'));
          for(const ms of [2000,5000,8000]){
            const b=button(ms/1000+' s',()=>openRange(center,ms,label+' ('+time(center)+')'));
            b.classList.add('library-readiness-range-button');b.dataset.durationMs=String(ms);
            b.setAttribute('aria-label','Anteprima intervallo di '+ms/1000+' secondi centrata su '+label+' a '+time(center));
            go.append(b);
          }
          li.append(go);
        }
        ul.append(li);
      }
      group.append(h,ul);list.append(group);
    }
    if(focused){const again=[...list.querySelectorAll('[data-issue-key]')].find(b=>b.dataset.issueKey===focused);(again||refreshButton).focus();}
  }
  function drawReport(){drawRender();drawSummary();drawIssues();applyHighlight();}
  function seek(range,label){
    if(!project)return;
    highlight={start:range.start_ms,end:range.end_ms,revision:project.revision};
    const assembly=$('assembly-player'), start=range.start_ms;
    let message;
    if(project.preview_ready&&assembly&&assembly.getAttribute('src')){
      const go=()=>{try{assembly.currentTime=start/1000;}catch(_){}};
      if(assembly.readyState>=1)go();else assembly.addEventListener('loadedmetadata',go,{once:true});
      assembly.scrollIntoView({block:'center'});
      message='Anteprima renderizzata a '+time(start)+' (tempo del montaggio).';
    }else{
      const clips=project.clips||[];
      const clip=clips.find(c=>c.output_start_ms<=start&&start<c.output_end_ms)||(start>=project.duration_ms?clips.at(-1):null);
      if(clip){
        const source=Math.min(clip.end_ms,clip.start_ms+Math.max(0,start-clip.output_start_ms));
        play(clip.source.sha256,source);
        message='Nessuna anteprima aggiornata: take originale a '+time(source)+' (tempo sorgente), che corrisponde a '+time(start)+' del montaggio.';
      }else message='Punto '+time(start)+' fuori dalla timeline attuale.';
    }
    selection.hidden=false;
    selection.textContent=label+': '+time(range.start_ms)+' – '+time(range.end_ms)+'. '+message;
    applyHighlight();
  }
  function applyHighlight(){
    const track=$('timeline-track');
    if(!track||!project)return;
    if(highlight&&highlight.revision!==project.revision){highlight=null;selection.hidden=true;}
    const blocks=[...track.children];
    (project.clips||[]).forEach((clip,i)=>{
      const b=blocks[i];if(!b)return;
      const hit=!!highlight&&(highlight.end>highlight.start
        ?clip.output_start_ms<highlight.end&&highlight.start<clip.output_end_ms
        :clip.output_start_ms<=highlight.start&&highlight.start<clip.output_end_ms);
      b.classList.toggle('is-readiness-target',hit);
      if(hit)b.setAttribute('aria-describedby','readiness-selection');else if(b.getAttribute('aria-describedby')==='readiness-selection')b.removeAttribute('aria-describedby');
    });
  }
  details.addEventListener('toggle',()=>{if(details.open&&project&&requested&&lastSig!==sig(project))load(false);});
  return {
    draw(p,busy,nextKey){
      if(nextKey!==key){key=nextKey;report=null;requested=false;highlight=null;lastSig='';seq++;inflight=false;
        status.textContent='';status.classList.remove('is-error');selection.hidden=true;drawReport();}
      project=p||null;
      refreshButton.disabled=!project||inflight;
      if(!project)return;
      // Cheap read-only endpoint: once the creator asked, follow edits and finished renders.
      if(requested&&details.open&&!inflight&&lastSig!==sig(project))load(false);
      else if(report&&report.revision!==project.revision&&!inflight)status.textContent='Il montaggio è cambiato dopo l’ultima verifica: premi «Verifica ora».';
      applyHighlight();
    },
  };
}
