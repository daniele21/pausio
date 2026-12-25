'use strict';
/* SP-04 "Ricette scena": one collapsed picker inside the montage scene panel.
   Choose layout + editorial beat, fill the typed slots, "Anteprima" calls the
   read-only command-dry-run with {recipe} (same D2 path as MCP validate): the
   server expands it into existing typed commands and returns geometry/issues.
   "Applica ricetta" sends exactly those commands through the existing
   command-batch mutation, enabled only for the previewed request + revision.
   Selection/edit/delete of the result stay in the existing scene, graphic and
   image panels; Undo is the shared ↶ Annulla. Catalog from project.recipe_catalog.
   All strings via textContent; no HTML, paths or URLs are sent. */
function createLibraryRecipeUI({element,button,post,scope,perform,report,seconds}){
  const $=id=>document.getElementById(id);
  const root=$('recipe-panel');
  const ISSUE={error:'Da correggere',warning:'Attenzione',info:'Nota'};
  const FALLBACK={anchor_adjusted_to_safe_area:'Posizione spostata dentro i margini sicuri.',
    moved_inside_top_safe_area:'Spostata sotto il margine sicuro superiore.',
    text_shrunk_to_fit:'Testo rimpicciolito per stare su una riga.',
    missing_media_text_card:'Immagine non disponibile: uso una scheda testuale con fonte e data.',
    no_media_text_card:'Nessuna immagine: scheda testuale con fonte e data (mai presentata come schermata).',
    profile_accent_needs_graphics_mapping_2:'Riapplica lo stile per usare il suo colore d’accento nelle scene.'};
  const INTENT={speaker_only:'Il volto resta a tutto schermo: una sola scheda breve in alto, o un sottopancia sopra i sottotitoli.',
    speaker_corner_evidence:'Il volto resta visibile: immagine di prova o numero in un angolo in alto, con fonte e data.',
    fullframe_evidence_then_speaker:'Prova o dato a tutto schermo per al massimo 3,5 s, poi di nuovo il volto. Raro, mai periodico.',
    intentional_split:'Solo quando una percentuale e tre punti vanno letti mentre lo speaker parla (speaker ritagliato in basso).'};
  const TYPES={'graphic.overlay.add':'Scheda grafica','scene.template.add':'Scena','image.overlay.add':'Immagine'};
  let project=null, catalog=null, assets=[], busyNow=true, previewed=null, lastResult=null, catalogKey='';

  const intro=element('p','muted','Composizioni pronte e limitate: scegli layout e momento, compila i campi, verifica l’anteprima e applica. Il risultato sono normali schede, scene o immagini modificabili nei pannelli esistenti.');
  const form=element('div','library-recipe-form');
  const layout=document.createElement('select');layout.id='recipe-layout';
  const beat=document.createElement('select');beat.id='recipe-beat';
  const start=document.createElement('input');start.id='recipe-start';start.type='number';start.min='0';start.step='0.1';start.value='0';start.inputMode='decimal';
  const duration=document.createElement('input');duration.id='recipe-duration';duration.type='number';duration.step='0.1';duration.inputMode='decimal';
  const still=document.createElement('input');still.type='checkbox';still.id='recipe-static';
  function labelled(text,input){const l=element('label','',text);l.append(input);return l;}
  const stillLabel=element('label','library-recipe-check');stillLabel.append(still,element('span','','Senza animazione (statico)'));
  const intent=element('p','muted library-recipe-intent');intent.id='recipe-intent';
  const slots=element('div','library-recipe-slots');slots.id='recipe-slots';
  form.append(labelled('Layout',layout),intent,labelled('Momento',beat),labelled('Inizio nel montaggio (s)',start),
    labelled('Durata (s)',duration),stillLabel,slots);
  const actions=element('div','library-inline library-recipe-actions');
  const previewButton=button('Anteprima (verifica)',()=>preview());previewButton.id='recipe-preview';
  const applyButton=button('Applica ricetta',()=>apply());applyButton.id='recipe-apply';
  applyButton.classList.add('button-primary');applyButton.classList.remove('button-outline');
  actions.append(previewButton,applyButton);
  const result=element('div','library-recipe-result');result.id='recipe-result';result.setAttribute('aria-live','polite');
  root.replaceChildren(intro,form,actions,result);

  const lay=()=>catalog?.layouts.find(l=>l.id===layout.value);
  const spec=()=>catalog?.beats.find(b=>b.id===beat.value);
  const splitOnly=key=>/^point_/.test(key);
  function bounds(){
    const b=spec(), l=lay();if(!b||!l)return [0,0];
    return [Math.max(b.min_duration_ms,l.min_duration_ms||0),Math.min(b.max_duration_ms,l.max_duration_ms||1e9)];
  }
  function renderBeats(){
    const l=lay();beat.replaceChildren(...(l?.beats||[]).map(id=>new Option(catalog.beats.find(b=>b.id===id)?.label||id,id)));
    intent.textContent=INTENT[l?.id]||l?.intent||'';renderSlots();
  }
  function renderSlots(){
    const b=spec();slots.replaceChildren();if(!b)return;
    const [lo,hi]=bounds();
    duration.min=String(lo/1000);duration.max=String(hi/1000);
    duration.value=String(Math.min(hi,Math.max(lo,b.recommended_ms))/1000);
    for(const s of b.slots){
      if(splitOnly(s.key)&&layout.value!=='intentional_split')continue;
      const required=s.required||(layout.value==='intentional_split'&&(splitOnly(s.key)||s.key==='context'))||
        (layout.value==='fullframe_evidence_then_speaker'&&b.id==='stat'&&s.key==='context');
      let input;
      if(s.type==='asset'){
        input=document.createElement('select');
        input.append(new Option('Nessuna immagine (scheda testuale)',''));
        for(const a of assets.filter(a=>a.role==='image'))input.append(new Option(a.label||a.filename,a.sha256));
      }else if(s.type==='integer'){
        input=document.createElement('input');input.type='number';input.min=String(s.minimum);input.max=String(s.maximum);input.step='1';input.placeholder=String(s.default);
      }else{
        input=document.createElement('input');input.type='text';
        if(s.type==='date'){input.placeholder='AAAA-MM-GG';input.maxLength=10;input.pattern='\\d{4}(-\\d{2}){0,2}';}
        else input.maxLength=s.max_length;
      }
      input.dataset.recipeSlot=s.key;input.required=required;input.id='recipe-slot-'+s.key;
      input.addEventListener('input',invalidate);input.addEventListener('change',invalidate);
      slots.append(labelled(s.label+(required?' *':''),input));
    }
    invalidate();
  }
  function request(){
    if(!lay()||!spec())return null;
    const values={};
    for(const input of slots.querySelectorAll('[data-recipe-slot]')){
      const v=input.value.trim();if(v)values[input.dataset.recipeSlot]=input.type==='number'?Number(v):v;
    }
    return {recipe_version:catalog.recipe_version,layout:layout.value,beat:beat.value,
      start_ms:Math.round(Number(start.value||0)*1000),duration_ms:Math.round(Number(duration.value||0)*1000),
      slots:values,motion:still.checked?'static':'standard'};
  }
  const sig=r=>r&&project?project.revision+'|'+JSON.stringify(r):'';
  function invalidate(){previewed=null;lastResult=null;result.replaceChildren();sync();}
  for(const input of [start,duration,still])input.addEventListener('input',invalidate);
  layout.addEventListener('change',()=>renderBeats());
  beat.addEventListener('change',()=>renderSlots());
  function sync(){
    const r=request();
    for(const n of [layout,beat,start,duration,still,...slots.querySelectorAll('input,select')])n.disabled=busyNow;
    previewButton.disabled=busyNow||!r;
    applyButton.disabled=busyNow||!r||!lastResult?.ok||previewed!==sig(r);
  }
  async function preview(){
    const r=request();if(!r||!project)return;
    for(const input of slots.querySelectorAll('[data-recipe-slot]'))if(!input.reportValidity())return;
    const key=sig(r);previewButton.disabled=true;
    result.replaceChildren(element('p','muted','Verifica in corso…'));
    try{
      const res=await post('command-dry-run',{...scope(),revision:project.revision,recipe:r});
      if(sig(request())!==key)return;
      lastResult=res;previewed=key;drawResult(res);
    }catch(e){result.replaceChildren(element('p','library-recipe-error',e.message||'Verifica non riuscita.'));previewed=null;lastResult=null;}
    finally{sync();}
  }
  function drawResult(res){
    result.replaceChildren();
    const recipe=res.recipe;
    result.append(element('p',res.ok?'library-recipe-ok':'library-recipe-error',
      res.ok?'Anteprima valida: nulla è stato salvato. Controlla poi il render FFmpeg.':'La ricetta va corretta prima di applicarla.'));
    if(recipe){
      const list=element('ul','library-recipe-commands');list.id='recipe-commands';
      recipe.commands.forEach((c,i)=>{
        const p=c.payload.graphic||c.payload.scene||c.payload.image||{};
        const what=p.text||p.template||p.filename||'';
        list.append(element('li','',(i+1)+'. '+(TYPES[c.type]||c.type)+(what?' · '+what:'')));
      });
      if(recipe.commands.length)result.append(element('p','library-recipe-label','Verrà aggiunto:'),list);
      const issues=element('ul','library-recipe-issues');issues.id='recipe-issues';
      for(const i of recipe.issues)issues.append(element('li','is-'+i.severity,(ISSUE[i.severity]||i.severity)+': '+i.message));
      if(recipe.issues.length)result.append(issues);
      for(const f of recipe.fallbacks)result.append(element('p','muted',FALLBACK[f]||f));
      const g=recipe.geometry, cap=g.captions;
      const facts=[cap.status==='checked'?'Sottotitoli controllati (2 righe stimate)':cap.status==='no_captions'?'Nessun sottotitolo nel montaggio':'Nessun sottotitolo in questo intervallo',
        'Volto: posizione non nota','Area sicura '+(g.safe_area_source==='style_profile'?'dello stile':'predefinita')];
      result.append(element('p','muted',facts.join(' · ')+'.'));
    }
    const shown=new Set();
    for(const e of res.errors||[]){if(e.code?.startsWith('recipe_')||shown.has(e.message))continue;shown.add(e.message);result.append(element('p','library-recipe-error',e.message));}
    if(res.resets_approval)result.append(element('p','library-recipe-warning','Applicando la ricetta la conferma del montaggio va rifatta.'));
  }
  function apply(){
    const r=request();if(!r||previewed!==sig(r)||!lastResult?.ok)return;
    const commands=lastResult.recipe.commands.map(c=>({type:c.type,payload:c.payload}));
    const revision=lastResult.revision;previewed=null;
    return perform(async()=>{await post('command-batch',{...scope(),revision,commands});lastResult=null;result.replaceChildren();},
      'Ricetta applicata: modifica o rimuovi gli elementi nei pannelli Scene, Grafiche e Immagini.');
  }
  function draw(p,compositionAssets,busy){
    project=p;assets=compositionAssets||[];busyNow=!!busy;
    const details=$('scene-recipes');
    if(!p||!p.recipe_catalog||!p.clips?.length){if(details)details.hidden=true;return;}
    if(details)details.hidden=false;
    catalog=p.recipe_catalog;
    const key=catalog.layouts.map(l=>l.id).join(',')+'|'+assets.map(a=>a.sha256).join(',');
    if(key!==catalogKey){
      const keep=layout.value;catalogKey=key;
      layout.replaceChildren(...catalog.layouts.map(l=>new Option(l.label,l.id)));
      if(catalog.layouts.some(l=>l.id===keep))layout.value=keep;
      renderBeats();
    }
    start.max=String(p.duration_ms/1000);
    if(previewed&&previewed.split('|')[0]!==String(p.revision)){
      previewed=null;lastResult=null;result.replaceChildren(element('p','muted','Il montaggio è cambiato: verifica di nuovo prima di applicare.'));
    }
    sync();
  }
  return {draw};
}
