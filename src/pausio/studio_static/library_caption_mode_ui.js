'use strict';
/* W2-A per-cue caption mode in the multi-take caption panel. One collapsed
   "Evidenziazione" per source cue with four choices; each change is the typed
   v11 caption.mode.set command sent through the shared library transport (the
   server validates and owns the result, Undo restores it).
   - Come lo stile (inherit): follow the caption style/profile behaviour.
   - Statico (static): uniform text, nothing highlighted.
   - Parole chiave (semantic): only the cue's key terms coloured.
   - Parola per parola (word_focus): current word highlighted, only from
     verified word timing; without it the cue shows key terms only.
   All strings via textContent; no caption text leaves the page. */
function createLibraryCaptionModeUI({element,command}){
  const CHOICES=[['inherit','Come lo stile'],['static','Statico'],['semantic','Parole chiave'],['word_focus','Parola per parola']];
  const HINT={inherit:'Segue lo stile dei sottotitoli.',static:'Testo uniforme, nessuna parola in risalto.',
    semantic:'Solo le parole chiave scelte sono colorate.',word_focus:'La parola pronunciata si illumina (solo con tempi parola verificati).'};
  const label=mode=>(CHOICES.find(c=>c[0]===mode)||CHOICES[0])[1];

  function control(cue,busy){
    const current=cue.mode||'inherit', timed=!!cue.words?.length;
    const box=element('details','library-caption-mode');
    box.append(element('summary','','Evidenziazione: '+label(current)));
    const group=element('fieldset','library-caption-mode-choices');
    group.append(element('legend','','Modalità di questa frase'));
    for(const [value,text] of CHOICES){
      const l=element('label','library-caption-mode-choice'), r=document.createElement('input');
      r.type='radio';r.name='caption-mode-'+cue.id;r.value=value;r.checked=value===current;r.disabled=busy;
      r.addEventListener('change',()=>{if(r.checked&&value!==current)command('caption.mode.set',{caption_ids:[cue.id],mode:value});});
      l.append(r,element('span','',text));group.append(l);
    }
    box.append(group);
    box.append(element('p','muted library-caption-mode-hint',HINT[current]));
    if(!timed&&current==='word_focus')box.append(element('p','library-caption-mode-warn','Senza tempi parola verificati: questa frase mostra solo le parole chiave.'));
    else if(!timed)box.append(element('p','muted','Senza tempi parola: «Parola per parola» mostrerebbe solo le parole chiave.'));
    return box;
  }
  return {control};
}
