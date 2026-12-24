'use strict';
/* SP-02 caption grouping in the multi-take caption panel. Every change is a
   typed v11 command (caption.split / caption.merge) sent through the shared
   library command transport; the server validates and owns the result.
   - controls(cue,next,busy): collapsed "Dividi o unisci" per source cue with
     its timing status, "Dividi qui" per word and "Unisci al successivo".
     An untimed cue asks for the split instant (no clock is invented).
   - drawAuto(project,busy): collapsed "Raggruppamento automatico". "Proponi"
     reads caption_grouping from the read-only montage-readiness service (the
     object MCP returns), "Verifica" runs command-dry-run and "Applica" the
     existing atomic command-batch. The proposal is ephemeral view state,
     dropped as soon as the revision or scope changes. No caption text comes
     back from the server here; all strings are set via textContent. */
function createLibraryCaptionGroupUI({element,button,command,perform,post,scope,report,seconds}){
  const $=id=>document.getElementById(id);
  const newId=()=>crypto.randomUUID().replaceAll('-','');
  const words=text=>text.split(/\s+/).filter(Boolean);
  const timed=cue=>!!cue.words?.length;
  let proposal=null, proposalKey='', checked=null, project=null, busy=false;

  function controls(cue,next,isBusy){
    const box=element('details','library-caption-group');
    box.append(element('summary','','Dividi o unisci'));
    const tokens=words(cue.text), verified=timed(cue);
    box.append(element('p','muted library-caption-timing',verified
      ?'Tempi parola verificati: dividendo, ogni parte mantiene i tempi delle sue parole.'
      :'Senza tempi parola: scegli il momento della divisione; nessun tempo viene inventato.'));
    let at=null;
    if(!verified){
      const label=element('label','library-caption-split-at','Momento divisione (s)');
      at=element('input');at.type='number';at.step='0.001';at.required=true;at.disabled=isBusy;
      at.min=seconds(cue.start_ms+100);at.max=seconds(cue.end_ms-100);
      at.value=seconds(Math.round((cue.start_ms+cue.end_ms)/2));label.append(at);box.append(label);
    }
    const split=element('div','library-caption-split');
    split.setAttribute('role','group');split.setAttribute('aria-label','Dividi qui');
    split.append(element('span','muted',tokens.length>1?'Dividi qui, prima della parola:':'Una sola parola: niente da dividere.'));
    tokens.forEach((word,i)=>{
      if(i===0)return;
      const b=button(word,()=>{
        const payload={caption_id:cue.id,at_word:i,new_caption_id:newId()};
        if(at){
          if(!at.checkValidity()){report('Momento della divisione fuori dal sottotitolo.',true);return;}
          payload.split_ms=Math.round(Number(at.value)*1000);
        }
        command('caption.split',payload);
      },isBusy);
      b.classList.add('library-caption-key');b.setAttribute('aria-label','Dividi prima di '+word);
      b.title='Dividi qui: «'+word+'» inizia un nuovo sottotitolo';split.append(b);
    });
    box.append(split);
    const keeps=next&&verified&&timed(next);
    const merge=button('Unisci al successivo',()=>command('caption.merge',{caption_id:cue.id,next_caption_id:next.id}),isBusy||!next);
    merge.title=!next?'Ultimo sottotitolo di questo take':keeps?'I tempi parola restano verificati':'Il risultato sarà senza tempi parola';
    const row=element('div','library-inline');row.append(merge);
    if(next)row.append(element('span','muted',keeps?'Unendo, i tempi parola restano.':'Unendo, il sottotitolo resta senza tempi parola.'));
    box.append(row);
    return box;
  }

  const key=()=>JSON.stringify([scope(),project?.revision]);
  function current(){return proposal&&proposalKey===key()?proposal:null;}

  function propose(){
    if(!project)return;
    return perform(async()=>{
      const result=await post('montage-readiness',{...scope(),revision:project.revision});
      proposal=result.caption_grouping||{commands:[],suggestions:[],manual:[],omitted_commands:0};
      proposalKey=JSON.stringify([scope(),result.revision]);checked=null;
    });
  }
  function verify(){
    const p=current();if(!p||!p.commands.length)return;
    return perform(async()=>{
      checked={key:proposalKey,result:await post('command-dry-run',{...scope(),revision:project.revision,commands:p.commands})};
      report(checked.result.ok?'Verifica superata, nulla è stato salvato.':'Verifica non superata: '+checked.result.errors.length+' errori. Nulla è stato salvato.',!checked.result.ok);
    });
  }
  function apply(){
    const p=current();if(!p||!p.commands.length)return;
    return perform(async()=>{
      await post('command-batch',{...scope(),revision:project.revision,commands:p.commands});
      proposal=null;checked=null;
    },'Raggruppamento applicato. Annulla lo ripristina.');
  }

  function drawAuto(p,isBusy){
    project=p;busy=isBusy;
    const root=$('montage-caption-grouping');if(!root)return;
    const configured=!!p?.source_captions?.length;
    root.hidden=!configured;
    $('montage-caption-grouping-propose').disabled=busy||!configured;
    const p0=current(), out=$('montage-caption-grouping-result');
    out.replaceChildren();
    $('montage-caption-grouping-verify').disabled=busy||!p0?.commands.length;
    $('montage-caption-grouping-apply').disabled=busy||!p0?.commands.length;
    if(!p0){out.append(element('p','muted',proposal?'Il montaggio è cambiato: proponi di nuovo.':'Proposta da punteggiatura, pause verificate e limiti di righe, parole e durata.'));return;}
    const splits=p0.suggestions.filter(s=>s.action==='split'&&s.included).length;
    const merges=p0.suggestions.filter(s=>s.action==='merge'&&s.included).length;
    const lines=[splits||merges?`${splits} ${splits===1?'divisione':'divisioni'} e ${merges} ${merges===1?'unione':'unioni'} proposte (${p0.commands.length} comandi).`:'Nessuna modifica proposta: i sottotitoli rispettano i limiti.'];
    if(p0.omitted_commands)lines.push(`Altri ${p0.omitted_commands} comandi dopo l’applicazione.`);
    if(p0.manual.length)lines.push(`${p0.manual.length} ${p0.manual.length===1?'frase senza tempi parola va divisa':'frasi senza tempi parola vanno divise'} a mano (Dividi o unisci).`);
    if(checked&&checked.key===proposalKey)lines.push(checked.result.ok?'Verifica superata.':'Verifica non superata.');
    for(const line of lines)out.append(element('p','muted',line));
    out.setAttribute('role','status');
  }

  const wire=(id,fn)=>{const el=$(id);if(el)el.addEventListener('click',()=>fn());};
  wire('montage-caption-grouping-propose',propose);
  wire('montage-caption-grouping-verify',verify);
  wire('montage-caption-grouping-apply',apply);
  return {controls,drawAuto};
}
