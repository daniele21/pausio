'use strict';
/* Advanced typed-command batch editor, collapsed inside the timeline panel.
   Forms are generated from the same descriptors as MCP pausio_get_capabilities
   (POST command-descriptors). "Verifica" calls the read-only command-dry-run
   (the shared montage_batch builder, nothing saved); "Applica" sends the same
   commands through the existing command-batch mutation at the verified
   revision, atomically (each command remains one undo step). The batch draft is ephemeral browser state:
   the server owns every edit. Text is set only with textContent. */
function createLibraryCommandEditorUI({element,button,report,perform,post,scope,seconds}){
  const $=id=>document.getElementById(id);
  const root=$('montage-command-editor'), body=$('command-editor-body'), count=$('command-editor-count');
  const MAX=24;
  const GROUPS=[['clip.','Clip della timeline'],['audio.','Audio'],['image.overlay.','Immagini'],['video.overlay.','Video B-roll'],
    ['graphic.','Grafiche'],['caption.','Sottotitoli'],['video.transform.','Movimenti video'],['video.transition.','Transizioni'],
    ['scene.template.','Scene'],['history.','Cronologia']];
  const CLOCKS={source:'tempo del take originale',output:'tempo del video montato',asset:'tempo dentro l’asset',none:''};
  const UNITS={percent:'%','px@1080x1920':'px su 1080×1920','0.1 dBTP':'decimi di dBTP','timeline index':'posizione'};
  const LAYERS={'audio.':'audio_clips','image.overlay.':'image_overlays','video.overlay.':'video_overlays','graphic.':'graphic_overlays',
    'video.transform.':'video_fx','video.transition.':'video_transitions','scene.template.':'scene_templates'};
  const REFS={image_id:'image_overlays',video_id:'video_overlays',graphic_id:'graphic_overlays',effect_id:'video_fx',
    transition_id:'video_transitions',scene_id:'scene_templates'};
  let descriptors=null, loading=false, rows=[], editing=-1, form=null, verified=null;
  let project=null, takes=[], comp=[], busy=false, scopeKey='', formRevision=null;
  const fresh=()=>crypto.randomUUID().replaceAll('-','');
  const short=id=>typeof id==='string'&&id.length>12?id.slice(0,8)+'…':String(id);

  // ---- skeleton (built once; library.html only provides the collapsed shell)
  const intro=element('p','muted','Lotto di comandi tipizzati, gli stessi che usa AI Director. Verifica non salva nulla. Applica scrive tutto il lotto in modo atomico (tutto o niente); Annulla ripristina un comando alla volta. La conferma finale resta un’azione separata.');
  const typeLabel=element('label','command-editor-type','Comando'), type=element('select');type.id='command-editor-type';typeLabel.append(type);
  const meta=element('p','muted command-editor-meta');meta.id='command-editor-meta';
  const limits=element('details','command-editor-limits'), limitsList=element('ul');limits.append(element('summary','','Limiti e requisiti'),limitsList);
  const fields=element('div','command-editor-fields');fields.id='command-editor-fields';
  const add=button('Aggiungi al lotto',()=>commit()), example=button('Ripristina esempio',()=>buildForm(type.value)), cancel=button('Annulla modifica',()=>{editing=-1;buildForm(type.value);drawRows();});
  add.id='command-editor-add';cancel.hidden=true;
  const formActions=element('div','library-inline');formActions.append(add,example,cancel);
  const formBox=element('div','command-editor-form');formBox.append(typeLabel,meta,limits,fields,formActions);
  const rowsTitle=element('h4','command-editor-title','Lotto');
  const list=element('ol','command-editor-rows');list.id='command-editor-rows';list.setAttribute('aria-label','Comandi nel lotto');
  const empty=element('p','muted','Nessun comando nel lotto.');
  const verify=button('Verifica',()=>runVerify()), apply=button('Applica',()=>runApply()), clear=button('Svuota lotto',()=>{rows=[];editing=-1;verified=null;buildForm(type.value);drawRows();});
  verify.id='command-editor-verify';apply.id='command-editor-apply';apply.classList.replace('button-outline','button-primary');
  const batchActions=element('div','library-inline');batchActions.append(verify,apply,clear);
  const reportBox=element('div','command-editor-report');reportBox.id='command-editor-report';reportBox.setAttribute('aria-live','polite');
  const validation=element('div');validation.id='command-editor-validation';
  const extra=element('p','muted');reportBox.append(extra,validation);
  body.append(intro,formBox,rowsTitle,list,empty,batchActions,reportBox);
  type.addEventListener('change',()=>{editing=-1;buildForm(type.value);drawRows();});

  root.addEventListener('toggle',()=>{if(root.open)load();});
  async function load(){
    if(descriptors||loading)return;
    loading=true;meta.textContent='Caricamento dei comandi…';
    try{
      const result=await post('command-descriptors',{});
      descriptors=new Map(result.descriptors.map(d=>[d.type,d]));
      type.replaceChildren(...GROUPS.map(([prefix,label])=>{
        const group=document.createElement('optgroup');group.label=label;
        for(const kind of descriptors.keys())if(kind.startsWith(prefix))group.append(new Option(kind,kind));
        return group;
      }).filter(g=>g.children.length));
      type.value=descriptors.has('clip.trim')?'clip.trim':result.descriptors[0].type;
      buildForm(type.value);
    }catch(e){meta.textContent='';report(e.message,true);}
    finally{loading=false;draw(project,takes,comp,busy);}
  }

  // ---- IDs available in the current project
  function layer(kind){const key=Object.keys(LAYERS).find(p=>kind.startsWith(p));return key?LAYERS[key]:null;}
  function clipOptions(){return (project?.clips||[]).map((c,i)=>[c.clip_id,`${i+1}. ${c.source.filename} · ${seconds(c.start_ms)}–${seconds(c.end_ms)} s`]);}
  function rowOptions(name){
    return (project?.[name]||[]).map(r=>[r.id,`${short(r.id)} · ${r.text||r.filename||r.template||r.kind||''}${typeof r.start_ms==='number'?' · '+seconds(r.start_ms)+' s':''}`]);
  }
  function captionOptions(){
    return (project?.source_captions||[]).flatMap(s=>s.cues.map(c=>[c.id,`${seconds(c.start_ms)} s · ${c.text||short(c.id)}`]));
  }
  // null = free text; 'fresh' = a new unique ID; array = existing choices.
  function resolver(name, schema, ctx){
    const pattern=schema.pattern||'', desc=schema.description||'';
    if(pattern==='^[0-9a-f]{64}$'){
      if(name==='asset_sha256')return comp.map(a=>[a.sha256,`${a.label||a.filename} · ${a.role}`]);
      if(name==='asset_id'||name==='sha256')return takes.map(t=>[t.asset_id,t.label]);
      return null;
    }
    if(pattern!=='^[0-9a-f]{32}$')return null;
    if(/\bnew\b/i.test(desc))return 'fresh';
    if(['segment_id','left_segment_id','right_segment_id'].includes(name))return clipOptions();
    if(name==='clip_id')return ctx.type.startsWith('audio.')?rowOptions('audio_clips'):clipOptions();
    if(name==='caption_id')return captionOptions();
    if(REFS[name])return rowOptions(REFS[name]);
    if(name==='id')return ctx.type.endsWith('.update')&&layer(ctx.type)?rowOptions(layer(ctx.type)):'fresh';
    return null;
  }

  // ---- example → initial value with real IDs substituted
  function substitute(value, schema, name, ctx, seen){
    if(schema?.type==='object'&&schema.properties&&value&&typeof value==='object'&&!Array.isArray(value)){
      const out={};
      for(const [k,v] of Object.entries(value))out[k]=schema.properties[k]?substitute(v,schema.properties[k],k,ctx,seen):v;
      return out;
    }
    if(schema?.type==='array'&&Array.isArray(value))return value.map(v=>substitute(v,schema.items,name,ctx,seen));
    if(typeof value!=='string')return value;
    const options=resolver(name,schema,ctx);
    if(options==='fresh')return fresh();
    if(!Array.isArray(options)||!options.length||options.some(o=>o[0]===value))return value;
    // k-th distinct placeholder of a list maps to the k-th real item.
    const key=name+':'+value; if(!seen.has(key)){const used=[...seen.keys()].filter(k=>k.startsWith(name+':')).length;seen.set(key,options[Math.min(used,options.length-1)][0]);}
    return seen.get(key);
  }
  function anchor(value, kind){
    // Source-clock rows anchored to a clip start inside that clip's kept range.
    const clips=project?.clips||[];
    const fix=row=>{
      if(!row||typeof row!=='object')return;
      const ref=row.segment_id||(kind.startsWith('clip.')?row.clip_id:null), clip=clips.find(c=>c.clip_id===ref);
      if(!clip||typeof row.start_ms!=='number'||typeof row.end_ms!=='number')return;
      const length=kind==='clip.trim'?clip.end_ms-clip.start_ms:Math.min(clip.end_ms-clip.start_ms,Math.max(1000,row.end_ms-row.start_ms));
      row.start_ms=clip.start_ms;row.end_ms=clip.start_ms+length;
    };
    fix(value);for(const v of Object.values(value))fix(v);
    if(kind==='clip.split'){
      const clip=clips.find(c=>c.clip_id===value.clip_id);
      if(clip&&Array.isArray(value.parts)){const s=clip.start_ms,l=clip.end_ms-clip.start_ms;
        value.parts=[{clip_id:fresh(),start_ms:s,end_ms:s+Math.round(l*.4)},{clip_id:fresh(),start_ms:s+Math.round(l*.6),end_ms:clip.end_ms}];}
    }
    if(kind==='caption.sources.generate'){
      const map={};
      for(const c of clips){if(!c.source.has_audio)continue;const t=takes.find(t=>t.asset_id===c.source.sha256);
        const rec=t?.derived.find(d=>d.kind==='transcript'&&d.present);if(rec)map[c.source.sha256]=rec.cache_key;}
      if(Object.keys(map).length)value.transcripts=map;
    }
    return value;
  }
  function prefill(kind){
    const d=descriptors.get(kind);
    return anchor(substitute(structuredClone(d.example),d.payload,'',{type:kind},new Map()),kind);
  }

  // ---- schema → controls. Each node returns {el, read()} ; read throws on unusable input.
  function labelText(name, schema, optional){
    const bits=[name];
    const unit=schema['x-unit'];if(unit&&!(unit==='ms'&&name.endsWith('_ms')))bits.push(UNITS[unit]||unit);
    const clock=CLOCKS[schema['x-clock']];if(clock)bits.push(clock);
    return bits.join(' · ')+(optional?' (facoltativo)':'');
  }
  function jsonNode(name, schema, value, optional){
    const label=element('label','command-editor-json',labelText(name,schema,optional)+' — JSON');
    const area=document.createElement('textarea');area.rows=Math.min(8,Math.max(3,JSON.stringify(value??'',null,1).split('\n').length));
    area.spellcheck=false;area.value=value===undefined?(schema.type==='array'?'[]':'{}'):JSON.stringify(value,null,1);area.dataset.field=name;
    label.append(area);
    if(schema.description)label.append(element('small','muted',schema.description));
    return {el:label,input:area,read(){
      let parsed;try{parsed=JSON.parse(area.value);}catch(_){throw new Error(name+': JSON non valido.');}
      if(schema.type==='array'?!Array.isArray(parsed):(parsed===null||typeof parsed!=='object'||Array.isArray(parsed)))
        throw new Error(name+(schema.type==='array'?': serve una lista JSON.':': serve un oggetto JSON.'));
      return parsed;}};
  }
  function scalarNode(name, schema, value, ctx, optional){
    const label=element('label','',labelText(name,schema,optional));
    let input, read;
    if(schema.type==='boolean'){
      label.className='library-check';input=element('input');input.type='checkbox';input.checked=!!value;label.prepend(input);
      read=()=>input.checked;
    }else if(schema.enum){
      input=document.createElement('select');for(const v of schema.enum)input.append(new Option(String(v),String(v)));
      input.value=value!==undefined&&schema.enum.includes(value)?String(value):String(schema.enum[0]);label.append(input);
      read=()=>schema.enum.find(v=>String(v)===input.value);
    }else if(schema.type==='integer'){
      input=element('input');input.type='number';input.step='1';input.inputMode='numeric';
      if(schema.minimum!==undefined)input.min=String(schema.minimum);if(schema.maximum!==undefined)input.max=String(schema.maximum);
      input.value=value===undefined?String(schema.minimum??0):String(value);label.append(input);
      // Out-of-range values are allowed through so the server's validator (the
      // only authority) reports them on the row; non-integers cannot be sent.
      read=()=>{const n=Number(input.value);if(input.value.trim()===''||!Number.isInteger(n))throw new Error(name+': serve un numero intero.');return n;};
    }else{
      const options=resolver(name,schema,ctx);
      if(Array.isArray(options)&&options.length){
        input=document.createElement('select');for(const [v,t] of options)input.append(new Option(t,v));
        input.value=options.some(o=>o[0]===value)?value:options[0][0];label.append(input);
      }else{
        input=element('input');input.type='text';input.autocomplete='off';input.spellcheck=false;
        if(schema.pattern)input.pattern=schema.pattern.replace(/^\^/,'').replace(/\$$/,'');
        if(schema.maxLength)input.maxLength=schema.maxLength;
        input.value=value===undefined?(options==='fresh'?fresh():''):String(value);label.append(input);
        if(Array.isArray(options))label.append(element('small','muted','Nessun elemento esistente nel progetto.'));
      }
      read=()=>input.value;
    }
    input.dataset.field=name;
    if(schema.description&&!Array.isArray(resolver(name,schema,ctx)))label.append(element('small','muted',schema.description));
    return {el:label,input,read};
  }
  function objectNode(schema, value, ctx, name){
    const box=name?element('fieldset','command-editor-group'):element('div','command-editor-group');
    if(name)box.append(element('legend','',name));
    const grid=element('div','library-master-form command-editor-grid');box.append(grid);
    const props=schema.properties||{}, required=new Set(schema.required||[]), nodes=[];
    if(!Object.keys(props).length)grid.append(element('p','muted','Nessun parametro.'));
    for(const [key,sub] of Object.entries(props)){
      const optional=!required.has(key), present=value&&Object.prototype.hasOwnProperty.call(value,key);
      const node=fieldNode(key,sub,present?value[key]:undefined,ctx,optional);
      let include=null;
      if(optional){
        include=element('input');include.type='checkbox';include.checked=present;include.setAttribute('aria-label','Includi '+key);
        const toggle=()=>{for(const c of node.el.querySelectorAll('input,select,textarea'))if(c!==include)c.disabled=!include.checked;};
        include.addEventListener('change',toggle);
        const wrap=element('div','command-editor-optional');const lab=element('label','library-check','Includi '+key);lab.prepend(include);
        wrap.append(lab,node.el);grid.append(wrap);toggle();
      }else grid.append(node.el);
      nodes.push([key,node,include]);
    }
    // Keep a composition row's filename in step with the chosen asset.
    const sha=nodes.find(n=>n[0]==='asset_sha256'), file=nodes.find(n=>n[0]==='filename');
    if(sha&&file&&sha[1].input?.tagName==='SELECT'){
      const sync=()=>{const a=comp.find(a=>a.sha256===sha[1].input.value);if(a)file[1].input.value=a.filename;};
      sha[1].input.addEventListener('change',sync);if(!comp.some(a=>a.filename===file[1].input.value))sync();
    }
    return {el:box,read(){const out={};for(const [key,node,include] of nodes)if(!include||include.checked)out[key]=node.read();return out;}};
  }
  function fieldNode(name, schema, value, ctx, optional){
    if(schema.type==='object'&&schema.properties&&Object.keys(schema.properties).length)return objectNode(schema,value,ctx,name);
    if(schema.type==='object'||schema.type==='array')return jsonNode(name,schema,value,optional);
    return scalarNode(name,schema,value,ctx,optional);
  }

  function buildForm(kind, value){
    if(!descriptors||!descriptors.has(kind))return;
    const d=descriptors.get(kind);
    type.value=kind;
    const clock=CLOCKS[d.clock];
    meta.textContent=(clock?'Orologio: '+clock+'. ':'')+(d.notes||'');
    limitsList.replaceChildren(...[...d.bounds,...d.requires.map(r=>'Richiede: '+r)].map(t=>element('li','',t)));
    limits.hidden=!limitsList.children.length;
    form={kind,node:objectNode(d.payload,value===undefined?prefill(kind):value,{type:kind},'')};
    fields.replaceChildren(form.node.el);
    formRevision=project?.revision??null;
  }
  function commit(){
    if(!form)return;
    let payload;
    try{payload=form.node.read();}catch(e){report(e.message,true);return;}
    const row={type:form.kind,payload};
    if(editing>=0)rows[editing]=row;
    else{if(rows.length>=MAX){report('Massimo '+MAX+' comandi per lotto.',true);return;}rows.push(row);}
    report(editing>=0?'Comando #'+(editing+1)+' aggiornato. Verifica di nuovo il lotto.':'Comando aggiunto al lotto ('+rows.length+'/'+MAX+').');
    editing=-1;buildForm(form.kind);drawRows();
  }
  function describe(payload){
    return Object.entries(payload).map(([k,v])=>k+' '+(Array.isArray(v)?'['+v.length+']':v&&typeof v==='object'?'{…}':short(v))).join(' · ')||'senza parametri';
  }
  const batchKey=()=>JSON.stringify([scope(),project?.revision,rows]);
  const current=()=>verified&&verified.key===batchKey()?verified.result:null;
  function drawRows(){
    count.textContent=rows.length+(rows.length===1?' comando':' comandi');
    const errors=new Map((current()?.errors||[]).map(e=>[e.index,e]));
    list.replaceChildren(...rows.map((row,i)=>{
      const li=element('li','command-editor-row'+(errors.has(i)?' is-error':'')+(editing===i?' is-editing':''));
      li.dataset.index=String(i);
      const text=element('div','command-editor-row-text');
      text.append(element('strong','',row.type),element('span','muted',describe(row.payload)));
      li.append(text);
      if(errors.has(i)){const msg=element('p','command-editor-row-error','Errore: '+errors.get(i).message);msg.id='command-editor-error-'+i;li.append(msg);li.setAttribute('aria-describedby',msg.id);}
      const actions=element('div','library-inline');
      const edit=button('Modifica',()=>{editing=i;buildForm(row.type,structuredClone(row.payload));drawRows();type.focus();},busy);
      const remove=button('Rimuovi',()=>{rows.splice(i,1);if(editing===i)editing=-1;else if(editing>i)editing--;drawRows();},busy);
      edit.setAttribute('aria-label','Modifica comando '+(i+1));remove.setAttribute('aria-label','Rimuovi comando '+(i+1));
      actions.append(edit,remove);li.append(actions);return li;
    }));
    empty.hidden=!!rows.length;
    add.textContent=editing>=0?'Aggiorna comando #'+(editing+1):'Aggiungi al lotto';cancel.hidden=editing<0;
    add.disabled=busy||!form||(editing<0&&rows.length>=MAX);
    verify.disabled=busy||!rows.length||!project;
    const ok=current();apply.disabled=busy||!ok||!ok.ok||!!ok.write_blockers?.length;
    clear.disabled=busy||!rows.length;
    drawReport();
  }
  function drawReport(){
    const result=verified?.result;
    reportBox.hidden=!result;
    if(!result){renderMontageValidation(validation,null);return;}
    const upToDate=!!current();
    renderMontageValidation(validation,result);
    const bits=[upToDate?(result.ok?'Verifica superata, nulla è stato salvato.':'Verifica non superata, nulla è stato salvato.'):'Il lotto o il montaggio è cambiato: verifica di nuovo prima di applicare.',
      'Durata attuale '+seconds(result.before_duration_ms)+' s.'];
    if(result.resets_approval)bits.push('Applicare annulla la conferma del montaggio.');
    if(result.write_blockers?.length)bits.push('Attendi la fine dell’operazione in corso.');
    extra.textContent=bits.join(' ');
    reportBox.classList.toggle('is-stale',!upToDate);
  }
  function runVerify(){
    if(!project||!rows.length)return;
    const key=batchKey(), commands=rows.map(r=>({type:r.type,payload:r.payload}));
    return perform(async()=>{
      const result=await post('command-dry-run',{...scope(),revision:project.revision,commands});
      verified={key,result};
      report(result.ok?'Verifica: durata prevista '+seconds(result.projected_duration_ms)+' s. Nulla è stato salvato.':
        'Verifica: '+result.errors.length+(result.errors.length===1?' errore':' errori')+' nel lotto. Nulla è stato salvato.',!result.ok);
    });
  }
  function runApply(){
    const ok=current();
    if(!ok||!ok.ok)return;
    const commands=rows.map(r=>({type:r.type,payload:r.payload}));
    return perform(async()=>{
      await post('command-batch',{...scope(),revision:ok.revision,commands});
      rows=[];editing=-1;verified=null;
    },'Lotto applicato. Annulla ripristina un comando alla volta.');
  }

  function draw(p, takeList, assets, isBusy){
    project=p;takes=takeList||[];comp=assets||[];busy=isBusy;
    root.hidden=!p;
    const key=JSON.stringify(scope());
    if(key!==scopeKey){scopeKey=key;rows=[];editing=-1;verified=null;if(descriptors)buildForm(type.value);}
    else if(descriptors&&editing<0&&p&&p.revision!==formRevision)buildForm(type.value);
    type.disabled=busy||!descriptors;example.disabled=busy||!form;
    drawRows();
  }
  return {draw};
}
