'use strict';
/* SP-03 brand/style profile ("Stile") in the multi-take Studio review flow.
   One profile choice + collapsed bounded customization. "Mostra modifiche"
   calls the read-only `command-dry-run` (same D2 path as MCP validate) and
   shows report.style_changes; "Applica stile" is enabled only for the exact
   previewed payload and revision and sends the typed `style.profile.apply`
   command. Undo is the shared ↶ Annulla. The profile catalog and the active
   profile come from the server (project.style_catalog / style_profile); this
   module keeps only an ephemeral draft. All strings via textContent. */
function createLibraryStyleUI({element,button,post,scope,command,report}){
  const $=id=>document.getElementById(id);
  const root=$('style-panel');
  const NAMES={ibrida_avorio:['04 · Ibrida Avorio','Titoli in alto, inserti avorio e sottotitoli C2.'],moltisanti_signature:['Moltisanti Signature','C2 · Inter Bold, riquadro progressivo e parole chiave in menta.'],clean_tech:['Pulito tecnico','Parla la persona: testo sobrio con contorno, un solo colore per le parole chiave, schede rare in alto.'],
    editorial_explainer:['Editoriale','Brevi schede con fonti e numeri: sottotitoli in riquadro, parole chiave calde, schede in alto a sinistra.'],
    editorial_tech:['Editorial Tech','Divulgazione tecnologica: antracite e ciano, sottotitoli bianchi sobri con parole chiave in ciano, grafiche modulari pulite in alto.'],
    dynamic_social:['Social dinamico','Gancio più forte: testo grande e animato (impulso solo con tempi parola verificati), accento acceso. Non a ogni taglio.']};
  const FIELDS={'caption.font_size':'Dimensione sottotitoli','caption.font_family':'Font sottotitoli','caption.font_weight':'Peso sottotitoli',
    'caption.text_color':'Colore testo','caption.emphasis_color':'Colore parole chiave','caption.outline_color':'Colore contorno',
    'caption.outline_size':'Spessore contorno','caption.background':'Riquadro','caption.background_color':'Colore riquadro',
    'caption.behavior':'Animazione sottotitoli','caption.preset':'Preset sottotitoli','caption.y_pct':'Posizione verticale',
    'caption.x_pct':'Posizione orizzontale','graphic.font_family':'Font schede','graphic.font_weight':'Peso schede',
    'graphic.panel_color':'Sfondo schede','graphic.motion_ms':'Durata dissolvenza schede',
    'graphic.mapping':'Resa grafica (versione)','graphic.easing':'Andamento animazione','graphic.corner_radius_px':'Raggio angoli schede',
    'graphic.spacing_px':'Spaziatura schede','graphic.accent_color':'Accento delle scene','graphic.text_color':'Testo delle schede'};
  const FALLBACK={no_captions_tokens_stored:'Nessun sottotitolo: lo stile viene salvato e si applica quando li generi (poi riapplica lo stile).',
    untimed_cues_render_static:'Alcune frasi non hanno tempi parola verificati: restano statiche, con il solo colore delle parole chiave.',
    no_graphics_defaults_for_new_cards:'Nessuna scheda grafica: font e colori valgono per le schede che aggiungerai.'};
  const VALUES={compact_vivo:"C2 · progressiva",static:'statica',kinetic:'animata',word_focus:'parola per parola',custom:'personalizzato',
    social:'social',minimal:'minimale',boxed:'riquadro',linear:'lineare',ease_out:'decelerata',ease_in_out:'morbida'};
  let project=null, catalog=null, chosen='', previewed=null, busyNow=true, context='';

  const status=element('p','library-style-status');status.id='style-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const group=element('fieldset','library-style-choices');group.id='style-choices';
  group.append(element('legend','', 'Profilo'));
  const custom=document.createElement('details');custom.id='style-custom';custom.className='library-style-custom';
  custom.append(element('summary','', 'Personalizza colori, font e dimensione'));
  const grid=element('div','library-style-grid');custom.append(grid);
  function field(label,input){const l=element('label','',label);l.append(input);grid.append(l);return input;}
  const color=id=>{const i=document.createElement('input');i.type='color';i.id=id;return i;};
  const accent=field('Parole chiave',color('style-accent'));
  const text=field('Testo',color('style-text'));
  const background=field('Riquadro / schede',color('style-background'));
  const font=field('Font',document.createElement('select'));font.id='style-font';
  const weight=field('Peso',document.createElement('select'));weight.id='style-weight';
  const size=field('Dimensione (px)',document.createElement('input'));size.id='style-size';size.type='number';size.step='1';size.inputMode='numeric';
  const treatment=field('Sottotitoli',document.createElement('select'));treatment.id='style-treatment';
  treatment.append(new Option('Contorno','outline'),new Option('Riquadro','box'));
  const reset=button('Ripristina valori del profilo',()=>{fill();invalidate();});reset.id='style-reset';custom.append(reset);
  const actions=element('div','library-inline library-style-actions');
  const previewButton=button('Mostra modifiche',()=>preview());previewButton.id='style-preview';
  const applyButton=button('Applica stile',()=>apply());applyButton.id='style-apply';
  applyButton.classList.add('button-primary');applyButton.classList.remove('button-outline');
  actions.append(previewButton,applyButton);
  const result=element('div','library-style-result');result.id='style-result';result.setAttribute('aria-live','polite');
  const note=element('p','muted','Anteprima delle modifiche senza salvare nulla; poi applica. «Annulla» ripristina lo stile precedente.');
  root.replaceChildren(status,group,custom,note,actions,result);

  const profile=()=>catalog?.profiles.find(p=>p.profile_id===chosen)||null;
  const hex=v=>String(v||'').toUpperCase();
  function fill(){
    const p=profile();if(!p)return;
    const t=p.tokens;
    accent.value=t.palette.accent.toLowerCase();text.value=t.palette.text.toLowerCase();background.value=t.palette.background.toLowerCase();
    font.value=t.type.primary_family;weight.value=String(t.type.primary_weight);size.value=String(t.caption.font_size);treatment.value=t.caption.treatment;
  }
  function payload(){
    const p=profile();if(!p)return null;
    const t=p.tokens, o={};
    const put=(key,value,base)=>{if(value!==base)o[key]=value;};
    put('palette.accent',hex(accent.value),t.palette.accent);put('palette.text',hex(text.value),t.palette.text);
    put('palette.background',hex(background.value),t.palette.background);put('type.primary_family',font.value,t.type.primary_family);
    put('type.primary_weight',Number(weight.value),t.type.primary_weight);put('caption.treatment',treatment.value,t.caption.treatment);
    const px=Number(size.value);put('caption.font_size',Number.isInteger(px)?px:size.value,t.caption.font_size);
    return {profile_id:p.profile_id,version:p.version,overrides:o};
  }
  const sig=body=>body&&project?project.revision+'|'+JSON.stringify(body):'';
  function invalidate(){previewed=null;result.replaceChildren();sync();}
  for(const input of [accent,text,background,font,weight,size,treatment])input.addEventListener('input',invalidate);
  function sync(){
    const body=payload();
    previewButton.disabled=busyNow||!body;
    applyButton.disabled=busyNow||!body||previewed!==sig(body);
    for(const input of [accent,text,background,font,weight,size,treatment,reset])input.disabled=busyNow||!body;
    if(profile()?.tokens.caption.behavior==='compact_vivo'){
      font.disabled=weight.disabled=treatment.disabled=true;
    }
    for(const r of group.querySelectorAll('input'))r.disabled=busyNow;
  }
  function value(v){
    if(v===null||v===undefined)return 'predefinito';
    if(typeof v==='boolean')return v?'sì':'no';
    if(typeof v==='string'&&VALUES[v])return VALUES[v];
    return String(v);
  }
  async function preview(){
    const body=payload();if(!body||!project)return;
    const revision=project.revision, key=sig(body);
    previewButton.disabled=true;result.replaceChildren(element('p','muted','Verifica in corso…'));
    try{
      const r=await post('command-dry-run',{...scope(),revision,commands:[{type:'style.profile.apply',payload:body}]});
      if(sig(payload())!==key)return;
      drawResult(r);
      previewed=r.ok?key:null;
    }catch(e){result.replaceChildren(element('p','library-style-error',e.message||'Verifica non riuscita.'));previewed=null;}
    finally{sync();}
  }
  function drawResult(r){
    result.replaceChildren();
    if(!r.ok){
      for(const e of r.errors||[])result.append(element('p','library-style-error',e.message));
      return;
    }
    const s=r.style_changes;
    if(!s||!s.fields.length){result.append(element('p','muted','Nessuna modifica visibile rispetto allo stile attuale.'));}
    else{
      result.append(element('p','library-style-summary',s.fields.length+(s.fields.length===1?' valore cambia:':' valori cambiano:')));
      const list=element('ul','library-style-changes');list.id='style-changes';
      for(const f of s.fields){
        const li=element('li');
        li.append(element('span','',(FIELDS[f.field]||f.field)+': '),element('span','muted',value(f.before)),element('span','',' → '+value(f.after)));
        if(/color$/.test(f.field)&&typeof f.after==='string'){const sw=element('span','library-style-swatch');sw.style.background=f.after;sw.setAttribute('aria-hidden','true');li.prepend(sw);}
        list.append(li);
      }
      result.append(list);
    }
    for(const code of s?.fallbacks||[])result.append(element('p','muted',FALLBACK[code]||code));
    const d=s?.density;
    if(d&&d.graphics_per_minute!==null&&d.graphics_per_minute>d.max_graphics_per_minute)
      result.append(element('p','library-style-warning','Schede grafiche: '+String(d.graphics_per_minute).replace('.',',')+' al minuto, oltre le '+d.max_graphics_per_minute+' consigliate dal profilo.'));
    if(d&&d.cues_over_emphasis)result.append(element('p','library-style-warning',d.cues_over_emphasis+' frasi superano le parole chiave consigliate ('+d.max_emphasis_per_cue+').'));
    if(r.resets_approval)result.append(element('p','library-style-warning','Applicando lo stile la conferma del montaggio va rifatta.'));
  }
  function apply(){
    const body=payload();if(!body||previewed!==sig(body))return;
    previewed=null;result.replaceChildren();
    return command('style.profile.apply',body);
  }
  function drawChoices(){
    const have=new Set([...group.querySelectorAll('input')].map(i=>i.value));
    const want=catalog.profiles.map(p=>p.profile_id);
    if(want.length===have.size&&want.every(v=>have.has(v)))return;
    group.querySelectorAll('label').forEach(l=>l.remove());
    for(const p of catalog.profiles){
      const id='style-profile-'+p.profile_id, label=element('label','library-style-choice'), r=document.createElement('input');
      r.type='radio';r.name='style-profile';r.id=id;r.value=p.profile_id;
      r.addEventListener('change',()=>{chosen=p.profile_id;fill();invalidate();});
      const [name,desc]=NAMES[p.profile_id]||[p.label,p.intent];
      const textBox=element('span','library-style-choice-text');
      textBox.append(element('strong','',name),element('span','muted',desc));
      label.append(r,textBox);group.append(label);
    }
    font.replaceChildren(...catalog.overridable['type.primary_family'].enum.map(f=>new Option(f,f)));
    weight.replaceChildren(...catalog.overridable['type.primary_weight'].enum.map(w=>new Option(String(w),String(w))));
    const b=catalog.overridable['caption.font_size'];size.min=String(b.minimum);size.max=String(b.maximum);
  }
  function drawStatus(){
    const s=project.style_profile;
    status.classList.remove('is-warning');
    if(!s){status.textContent='Nessuno stile applicato: aspetto predefinito di Pausio.';return;}
    const name=(NAMES[s.profile_id]||[s.profile_id])[0], n=Object.keys(s.overrides).length;
    status.textContent='Stile attivo: '+name+' v'+s.version+(n?' · '+n+(n===1?' personalizzazione':' personalizzazioni'):'')+'.';
    if(project.style_caption_matches===false){
      status.textContent+=' I sottotitoli sono stati cambiati dopo: riapplica per uniformarli.';status.classList.add('is-warning');
    }
  }
  function draw(p,busy,key){
    project=p;busyNow=!!busy;
    if(!p||!p.style_catalog){root.hidden=true;return;}
    root.hidden=false;catalog=p.style_catalog;
    drawChoices();
    if(key!==context){
      context=key;previewed=null;result.replaceChildren();
      chosen=p.style_profile?.profile_id&&catalog.profiles.some(x=>x.profile_id===p.style_profile.profile_id)?p.style_profile.profile_id:(catalog.profiles.find(x=>x.profile_id==='moltisanti_signature')||catalog.profiles[0]).profile_id;
      fill();
      // Show the active profile's stored overrides as the starting draft.
      const o=p.style_profile?.profile_id===chosen?p.style_profile.overrides:{};
      if(o['palette.accent'])accent.value=o['palette.accent'].toLowerCase();
      if(o['palette.text'])text.value=o['palette.text'].toLowerCase();
      if(o['palette.background'])background.value=o['palette.background'].toLowerCase();
      if(o['type.primary_family'])font.value=o['type.primary_family'];
      if(o['type.primary_weight'])weight.value=String(o['type.primary_weight']);
      if(o['caption.font_size'])size.value=String(o['caption.font_size']);
      if(o['caption.treatment'])treatment.value=o['caption.treatment'];
    }
    for(const r of group.querySelectorAll('input'))r.checked=r.value===chosen;
    if(previewed&&previewed.split('|')[0]!==String(p.revision)){previewed=null;result.replaceChildren(element('p','muted','Il montaggio è cambiato: mostra di nuovo le modifiche prima di applicare.'));}
    drawStatus();sync();
  }
  return {draw};
}
