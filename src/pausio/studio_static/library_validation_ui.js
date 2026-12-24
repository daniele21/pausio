'use strict';
/* Read-only rendering of the shared montage_batch report: the same object
   pausio_validate_montage_edits returns, attached to a staged AI proposal.
   No edit state, no requests; text only via textContent. */
function renderMontageValidation(container, report){
  const s=ms=>(ms/1000).toFixed(2)+' s';
  const li=text=>{const e=document.createElement('li');e.textContent=text;return e;};
  container.replaceChildren();
  container.hidden=!report;
  if(!report)return;
  const title=document.createElement('p');
  title.textContent='Verifica: durata prevista '+(report.projected_duration_ms==null?'sconosciuta':s(report.projected_duration_ms));
  const range=report.changed_ranges?.timeline;
  if(range)title.textContent+=' · timeline modificata '+s(range.after.start_ms)+'–'+s(range.after.end_ms)+' (uscita)';
  const list=document.createElement('ul');list.className='library-validation-issues';
  for(const e of report.errors||[])list.append(li('Comando #'+(e.index+1)+' ('+(e.type||'?')+'): '+e.message));
  const words=report.word_intersections;
  if(words?.status==='unknown')list.append(li('Tagli dentro parole: non verificabile senza accesso al testo.'));
  for(const w of words?.intersections||[])list.append(li('Taglio dentro la parola «'+w.word+'» a '+s(w.output_ms)+' (uscita).'));
  if(words?.boundaries_without_word_timing)list.append(li(words.boundaries_without_word_timing+' tagli senza tempi parola: ascolta prima di applicare.'));
  const speech=report.speech_integrity;
  if(speech?.reason==='text_consent_required')list.append(li('Integrità del parlato: tempi parola non verificabili senza accesso al testo.'));
  for(const e of speech?.edges||[]){
    const where=(e.edge==='start'?'inizio':'fine')+' clip a '+s(e.output_ms)+' (uscita)';
    if(e.status==='clipped')list.append(li('Parola tagliata: '+where+'.'));
    else if(e.status==='tight')list.append(li((e.inside_word?'Taglio '+e.nearest_word_boundary_ms+' ms dentro':'Taglio a '+e.nearest_word_boundary_ms+' ms da')+' una parola: '+where+'.'));
  }
  const unverified=(speech?.edges||[]).filter(e=>e.status==='unknown'&&e.reason!=='text_consent_required').length;
  if(unverified)list.append(li(unverified+' tagli senza tempi parola vicini: ascolta prima di applicare.'));
  for(const d of speech?.duplicates?.source_spans||[])list.append(li('Stesso audio ripetuto ('+s(d.overlap_ms)+') a '+s(d.output_range.start_ms)+' (uscita).'));
  for(const j of speech?.duplicates?.repeated_joins||[])list.append(li('Giunzione ripetuta '+j.count+' volte.'));
  for(const a of report.missing_assets?.assets||[])list.append(li('File '+(a.kind==='take'?'take':'asset')+' mancante: '+a.asset_id.slice(0,12)+'…'));
  const cap=report.caption_collisions;
  for(const o of cap?.cue_overlaps||[])list.append(li('Sottotitoli sovrapposti a '+s(o.start_ms)+'.'));
  for(const o of cap?.scene_template_overlaps||[])list.append(li('Sottotitoli durante scena '+o.layout+' '+s(o.start_ms)+'–'+s(o.end_ms)+'.'));
  const style=report.style_changes;
  let note=null;
  if(style){
    const after=style.profile.after;
    // Informational (not a problem): the proposal changes the brand/style profile.
    note=document.createElement('p');
    note.textContent='Stile: '+(after?after.profile_id+' v'+after.version+' · '+Object.keys(after.overrides).length+' personalizzazioni':'rimosso')+
      ' · '+style.fields.length+' valori cambiano.';
    const d=style.density;
    if(d&&d.graphics_per_minute!=null&&d.graphics_per_minute>d.max_graphics_per_minute)
      list.append(li('Schede grafiche oltre la densità del profilo ('+d.graphics_per_minute+'/min, massimo '+d.max_graphics_per_minute+').'));
  }
  if(!list.children.length)list.append(li('Nessun problema rilevato dalla verifica automatica.'));
  container.append(title,...(note?[note]:[]),list);
}
