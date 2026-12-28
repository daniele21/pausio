/* Session workbench. The server owns every edit; this module only selects and displays. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const button = (label, action, disabled = false) => {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'button button-outline';
    b.textContent = label; b.disabled = disabled; b.addEventListener('click', action); return b;
  };
  const element = (tag, cls, text) => {const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e;};
  const query = new URLSearchParams(location.search);
  let session = query.get('session') || '', variant = query.get('variant') || '';
  let data = {sessions: [], takes: [], variants: [], project: null, job: {status:'idle'}};
  let observation = null, observationSequence = 0, proposal = null, selectedEvidence = new Set(), evidenceSession = null;
  let mode = variant ? 'edit' : 'videos', monitorView = 'source', lastPreviewUrl = '';
  let chosen = null, playerProxy = null, pending = false, sequence = 0, lastJob = 'idle', pollTimer;
  const player = $('take-player'), assembly = $('assembly-player');
  const locked = () => pending || data.job.status === 'running';
  const time = ms => `${Math.floor(ms/60000)}:${String(Math.floor(ms/1000)%60).padStart(2,'0')}.${String(ms%1000).padStart(3,'0')}`;
  const mb = bytes => `${(bytes/1e6).toFixed(1)} MB`;
  const seconds = ms => (ms/1000).toFixed(3);
  const report = (message, error=false) => { $('library-status').textContent = message; $('library-status').classList.toggle('is-error',error); };
  const apiURL = (path, params={}) => '/api/library/'+path+(Object.keys(params).length?'?'+new URLSearchParams(params):'');
  const scope = () => ({session,variant});
  async function request(path, body) {
    const options = body === undefined ? {headers:{'X-Pausio-Client':'studio'}} : {method:'POST', headers:{'Content-Type':'application/json','X-Pausio-Client':'studio'},body:JSON.stringify(body)};
    const response = await fetch(path, options);
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || 'Operazione non riuscita.');
    return value;
  }
  function updateURL() {
    const params = new URLSearchParams(); if (session) params.set('session',session); if (variant) params.set('variant',variant);
    history.replaceState(null,'','/library'+(params.size?'?'+params:''));
  }
  function resetPlayer() { chosen = null; playerProxy = null; player.pause(); player.removeAttribute('src'); player.load(); player.hidden = true; $('player-empty').hidden = false; $('selected-take').textContent = ''; $('player-mode').textContent = 'Nessun take'; }
  function resetAssembly() { lastPreviewUrl = ''; if(assembly.hasAttribute('src')){assembly.pause();assembly.removeAttribute('src');assembly.load();} $('rendered-preview').hidden = true; $('monitor-montage-empty').hidden = false; }
  function setOptions(select, items, current, placeholder) {
    select.replaceChildren(new Option(placeholder,''),...items.map(([id,label])=>new Option(label,id)));
    select.value=current; if (!select.value) select.value='';
  }
  async function refresh() {
    const n = ++sequence;
    const params = session ? (variant ? scope() : {session}) : {};
    let next;
    try { next = await request(apiURL('state',params)); }
    catch (e) {
      if (n !== sequence) return;
      throw e;
    }
    if (n !== sequence) return;
    data = next;
    const job = data.job;
    if (job.status === 'running') {
      report(['proxy','audio-qc','transcript','evidence-pack'].includes(job.kind)?`${({proxy:'Preparazione proxy','audio-qc':'Analisi audio',transcript:'Trascrizione locale','evidence-pack':'Preparazione estratti'})[job.kind]}: ${job.done} / ${job.total}`:job.kind==='vad-benchmark'?'Confronto VAD '+job.done+' / '+job.total:job.kind==='face-reframe'?'Analisi inquadratura locale…':job.kind==='pause-analysis'?'Analisi delle pause…':job.kind==='hyperframes'?'Generazione grafica HyperFrames locale…':job.kind==='import'?'Importazione del take in corso…':job.kind==='review'?'Preparazione copia leggera…':job.kind==='range'?(data.project?.audio_master?.enabled?'Analisi audio del montaggio e render dell’intervallo…':'Render dell’intervallo dagli originali…'):job.kind==='preview'?(data.project?.audio_master?.enabled?'Analisi audio e render anteprima…':'Render anteprima dagli originali…'):(data.project?.audio_master?.enabled?'Analisi audio e render finale…':'Esportazione dagli originali…'));
      $('library-progress').hidden=false; $('library-progress').max=job.total || 1;
      if (['proxy','audio-qc','transcript','evidence-pack'].includes(job.kind)) $('library-progress').value=job.done; else $('library-progress').removeAttribute('value');
    } else {
      $('library-progress').hidden=true;
      if (job.status==='error' && lastJob!==job.status) report(job.error||'Elaborazione non riuscita.',true);
      if (job.status==='done' && lastJob!==job.status) report(job.failed?`Elaborazione terminata: ${job.failed} ${job.kind==='evidence-pack'?'intervalli con componenti mancanti':'take non riusciti'}.`:job.kind==='proxy'?'Proxy pronti.':job.kind==='export'?'Video pronto da scaricare.':job.kind==='range'?'Intervallo pronto.':'Elaborazione completata.',!!job.failed);
    }
    lastJob = job.status;
    draw();
    clearTimeout(pollTimer);
    if (job.status==='running'||data.batch?.status==='running') pollTimer=setTimeout(()=>refresh().catch(e=>report(e.message,true)),1000);
  }
  async function perform(action, message) {
    if (locked()) return;
    pending=true; draw();
    try { await action(); if(message)report(message); await refresh(); }
    catch(e){ try{await refresh();}catch(_){} report(e.message,true); }
    finally{pending=false;draw();}
  }
  const post = (action,body) => request(apiURL(action),body);
  function command(type,payload={}) {
    if (!data.project) return;
    const revision = data.project.revision;
    return perform(async()=> { await post('command',{...scope(),revision,type,payload}); resetAssembly(); },'Montaggio salvato.');
  }
  // The notebook is metadata. Only the existing proposal validator builds a candidate.
  let notebook, notebookKey;
  const editorialGroups = [
    ['1. Piano', [['brief','Brief'],['analysis','Analisi'],['direction','Direzione'],['paper','Storyboard']]],
    ['2. Ritmo', [['natural','Naturale'],['balanced','Bilanciato'],['tight','Sintetico'],['review','Raccordi']]],
    ['3. Rifinitura', [['design','Grafica'],['quality','Qualità'],['delivery','Consegna']]],
  ];
  function updateEditorialTimeHint(startInput, endInput, hint) {
    const a = startInput.valueAsNumber, b = endInput.valueAsNumber;
    if (!Number.isFinite(a) || !Number.isFinite(b) || a < 0 || b <= a) {
      hint.textContent = 'Intervallo';
      return;
    }
    hint.textContent = `${time(Math.round(a))} – ${time(Math.round(b))} · ${seconds(b - a)} s`;
  }
  function editorialRow(row={}) {
    const box=document.createElement('fieldset');
    box.className='library-ed-clip-row';
    const takeField=document.createElement('label');
    takeField.className='library-field';
    takeField.append(element('span','','Take'));
    const take=document.createElement('select');
    take.setAttribute('aria-label','Take');
    for(const t of data.takes) take.add(new Option(t.label||t.asset_id.slice(0,10),t.asset_id));
    if(row.asset_id)take.value=row.asset_id;
    takeField.append(take);
    box.append(takeField);
    const numInputs=[];
    for(const [key,shortLabel,title] of [['start_ms','Inizio (ms)','Inizio sorgente (ms)'],['end_ms','Fine (ms)','Fine sorgente (ms)'],['reason','Motivazione','Motivazione']]){
      const field=document.createElement('label');
      field.className='library-field';
      field.append(element('span','',shortLabel));
      const input=document.createElement('input'); input.type=key==='reason'?'text':'number';
      input.placeholder=title; input.setAttribute('aria-label',title); input.value=row[key]??'';
      field.append(input);
      box.append(field);
      if(key!=='reason') numInputs.push(input);
    }
    const hint=element('span','library-chip library-ed-time-hint','Intervallo');
    const syncHint=()=>updateEditorialTimeHint(numInputs[0],numInputs[1],hint);
    numInputs.forEach(inp=>inp.addEventListener('input',syncHint));
    syncHint();
    const remove=document.createElement('button');remove.type='button';remove.className='button button-outline library-ed-remove';remove.textContent='Rimuovi intervallo';
    remove.onclick=()=>box.remove();
    box.append(remove,hint);
    $('ed-clips').append(box);
  }
  function drawEditorialStepper() {
    const host=$('ed-stepper'); host.replaceChildren();
    if(!notebook) return;
    const active=$('ed-step').value;
    for(const [groupTitle,items] of editorialGroups){
      const group=element('div','library-ed-step-group');
      group.append(element('span','library-ed-step-group-label',groupTitle));
      const row=element('div','library-ed-step-pills');
      for(const [key,label] of items){
        const done=!!notebook.latest[key];
        const pill=document.createElement('button');
        pill.type='button'; pill.className='library-ed-step-pill'+(done?' is-done':'');
        pill.textContent=label+(done?' ✓':'');
        pill.setAttribute('aria-pressed',String(key===active));
        pill.onclick=()=>{$('ed-step').value=key;editorialDraw();};
        row.append(pill);
      }
      group.append(row); host.append(group);
    }
  }
  function editorialDraw(){
    const step=$('ed-step').value, item=notebook.latest[step];
    $('ed-guide').textContent=notebook.guide[step]+(item?.stale?' Montaggio cambiato. Ricontrolla i tagli.':'');
    $('ed-note').value=item?.note||'';$('ed-clips').replaceChildren();
    for(const row of item?.clips||[])editorialRow(row);
    drawEditorialStepper();
  }
  async function editorialRequest(action){
    const key=JSON.stringify(scope());
    try {
      let body=scope();
      if(action!=='editorial-plan'){
        if(!notebook||key!==notebookKey)throw Error('Rileggi il piano.');
        const clips=Array.from($('ed-clips').children,box=>{
          const [asset,start,end,reason]=box.querySelectorAll('select,input');
          return {asset_id:asset.value,start_ms:start.valueAsNumber,end_ms:end.valueAsNumber,reason:reason.value};
        });
        if(action==='proposal-validate'){
          const doc={...body,format:'pausio.montage-proposal',schema_version:1,
            expected_revision:notebook.revision,clips:clips.map(({reason,...clip})=>clip)};
          const preview=await post(action,doc);
          if(key!==JSON.stringify(scope())||doc.expected_revision!==data.project?.revision)throw Error('Rileggi il piano.');
          proposal={document:doc,preview};
          drawObservations();
          $('ed-status').textContent='Sequenza valida. Verifica la proposta prima di applicarla.';
          $('proposal-review').scrollIntoView({block:'center'});
          return;
        }
        Object.assign(body,{revision:notebook.revision,version:notebook.version,step:$('ed-step').value,note:$('ed-note').value,clips});
      }
      const result=await post(action,body);
      if(key!==JSON.stringify(scope()))return;
      notebook=result;notebookKey=key;
      const labels=['Brief','Analisi','Direzione','Storyboard','Naturale','Bilanciato','Sintetico','Raccordi','Grafica','Qualità','Consegna'];
      $('ed-step').replaceChildren(...'brief analysis direction paper natural balanced tight review design quality delivery'.split(' ').map((s,i)=>new Option(labels[i]+(result.latest[s]?' ✓':''),s)));
      $('ed-step').value=result.resume;$('ed-fields').disabled=false;
      $('ed-status').textContent='Piano v'+result.version+' · Montaggio r'+result.revision;
      editorialDraw();
      const panel=$('ed-trials');
      panel.replaceChildren();
      $('ed-render').disabled=!result.latest.paper||result.latest.paper.stale;
      const names={natural:'Naturale',balanced:'Bilanciato',tight:'Sintetico'};
      for(const [name,item] of Object.entries(result.trials)){
        const label=names[name];
        const head=element('div','library-ed-trial-head');
        const title=document.createElement('strong');
        title.textContent=label;
        const stats=element('span','library-chip',seconds(item.duration_ms)+' s · −'+seconds(item.saved_ms)+' s · '+item.joins+' raccordi');
        head.append(title,stats);
        const videoWrap=element('div','library-ed-trial-video');
        const player=document.createElement('video');
        player.controls=true;player.preload='metadata';
        player.src=apiURL('media',{...scope(),revision:result.revision,kind:name,token:item.sha256});
        player.onplay=()=>panel.querySelectorAll('video').forEach(v=>{if(v!==player)v.pause();});
        videoWrap.append(player);
        const info=element('p','library-ed-trial-meta muted');
        const edges=item.speech_edges;
        info.textContent=(item.source_profile===name?'':'Identico a '+names[item.source_profile]+'. ')+
          'Bordi a rischio '+(edges.clipped+edges.tight)+' · da verificare '+edges.unknown;
        const choose=document.createElement('button');
        choose.type='button';choose.className='button button-outline library-ed-trial-choose';choose.textContent='Verifica '+label;
        choose.onclick=()=>{$('ed-step').value=name;editorialDraw();editorialRequest('proposal-validate');};
        const card=element('section','library-ed-trial-card');
        card.append(head,videoWrap);
        if(item.mode==='semantic'&&result.latest[name]?.note){
          const note=element('p','library-ed-trial-meta muted',result.latest[name].note);
          card.append(note);
        }
        if(item.pause_removed_ms!=null){
          const pace=element('p','library-ed-trial-meta muted','Pause rimosse '+seconds(item.pause_removed_ms)+' s');
          card.append(pace);
        }
        card.append(info);
        if(item.edges?.some(e=>e.status!=='ok')){
          const details=element('details','library-options');
          const summary=element('summary','','Raccordi da ascoltare');
          details.append(summary);
          const list=element('div','library-inline');
          for(const edge of item.edges.filter(e=>e.status!=='ok')){
            const jump=document.createElement('button');jump.type='button';jump.className='button button-outline';
            jump.textContent=seconds(edge.output_ms)+' s · '+({clipped:'possibile parola troncata',tight:'margine stretto',unknown:'non verificato'}[edge.status]||edge.status);
            jump.onclick=()=>{player.currentTime=Math.max(0,edge.output_ms/1000-1);player.play().catch(()=>{});};
            list.append(jump);
          }
          details.append(list);
          card.append(details);
        }
        card.append(choose);panel.append(card);
      }
    }catch(e){$('ed-status').textContent=e.message;}
  }
  $('editorial').ontoggle=()=>{if($('editorial').open&&!notebook)editorialRequest('editorial-plan');};
  $('ed-render').onclick=async()=>{
    if(!notebook||locked())return;
    const key=notebookKey;
    $('ed-render').disabled=true;
    try{
      await post('job',{...scope(),kind:'editorial-trials',version:notebook.version,revision:notebook.revision,mode:$('ed-mode').value,vad:$('ed-vad').value});
      do {await refresh();if(key!==JSON.stringify(scope()))return;
        if(data.job.status==='running')await new Promise(resolve=>setTimeout(resolve,900));
      }while(data.job.status==='running');
      if(data.job.status==='error')throw Error(data.job.error);
      await editorialRequest('editorial-plan');
    }catch(e){$('ed-status').textContent=e.message;$('ed-render').disabled=false;}
  };
  $('ed-step').onchange=editorialDraw;
  $('ed-load').onclick=()=>editorialRequest('editorial-plan');
  $('ed-add').onclick=()=>editorialRow();
  $('ed-save').onclick=()=>editorialRequest('editorial-step');
  $('ed-check').onclick=()=>editorialRequest('proposal-validate');
  const sceneUI = createLibrarySceneUI({command,element,button,report,seconds,scope});
  const compositionUI = createLibraryCompositionUI({command,element,button,report,perform,scope,apiURL,post});
  const audioUI = createLibraryAudioUI({command,element,button,report});
  const groupUI = createLibraryCaptionGroupUI({element,button,command,perform,post,scope,report,seconds});
  const editUI = createLibraryEditUI({command,element,button,report,perform,post,time,seconds,scope,groupUI,
    play:(asset,start)=>{const t=data.takes.find(t=>t.asset_id===asset);if(t){chooseTake(t,bestProxy(t),start);player.scrollIntoView({block:'center'});}}});
  const rangeUI = createLibraryRangeUI({element,button,post,scope,time,apiURL,perform,player:assembly,
    playhead:()=>assembly.hasAttribute('src')&&Number.isFinite(assembly.currentTime)&&assembly.readyState>=1?Math.round(assembly.currentTime*1000):null});
  const readinessUI = createLibraryReadinessUI({element,button,post,scope,time,openRange:(c,d,l)=>rangeUI.focus(c,d,l),play:(asset,start)=>{const t=data.takes.find(t=>t.asset_id===asset);if(t){chooseTake(t,bestProxy(t),start);player.scrollIntoView({block:'center'});}}});
  const compareUI = createLibraryCompareUI({element,button,post,scope,time,perform,report,play:(asset,start)=>{const t=data.takes.find(t=>t.asset_id===asset);if(t){chooseTake(t,bestProxy(t),start);player.scrollIntoView({block:'center'});}}});
  const productionUI = createLibraryProductionUI({element,button,post,scope,perform,resetAssembly});
  const styleUI = createLibraryStyleUI({element,button,post,scope,command,report});
  const contactUI = createLibraryContactUI({element,button,post,scope,time,player:assembly});
  const recipeUI = createLibraryRecipeUI({element,button,post,scope,perform,report,seconds});
  const commandEditorUI = createLibraryCommandEditorUI({element,button,report,perform,post,scope,seconds});
  const evidenceUI = createLibraryEvidenceUI({element,button,report,perform,post,apiURL,time,seconds,locked,monitor:()=>chosen?{asset_id:chosen.asset_id,start_ms:Math.round(Number($('clip-start').value)*1000),end_ms:Math.round(Number($('clip-end').value)*1000)}:null});
  function setMonitorView(next) {
    monitorView = next === 'montage' ? 'montage' : 'source';
    $('monitor-source-pane').classList.toggle('is-monitor-hidden', monitorView !== 'source');
    $('monitor-montage-pane').classList.toggle('is-monitor-hidden', monitorView !== 'montage');
    $('monitor-tab-source').setAttribute('aria-pressed', String(monitorView === 'source'));
    $('monitor-tab-montage').setAttribute('aria-pressed', String(monitorView === 'montage'));
    $('monitor-montage-empty').hidden = !!data.project?.preview_ready;
    if (monitorView === 'montage') {
      $('player-mode').textContent = data.project?.preview_ready ? 'Montaggio' : 'Nessuna anteprima';
      if (!player.paused) player.pause();
    } else {
      const record = chosen?.derived.find(x => x.cache_key === playerProxy);
      $('player-mode').textContent = chosen ? (playerProxy ? `Proxy ${record?.metadata.profile || ''}` : 'Originale') : 'Nessun take';
      if (!assembly.paused) assembly.pause();
    }
  }
  $('monitor-tab-source').addEventListener('click', () => setMonitorView('source'));
  $('monitor-tab-montage').addEventListener('click', () => setMonitorView('montage'));
  $('monitor-generate-preview').addEventListener('click', () => { if (data.project?.clips?.length) render('preview'); });
  assembly.addEventListener('play', () => setMonitorView('montage'));
  assembly.addEventListener('seeking', () => setMonitorView('montage'));
  for (const btn of document.querySelectorAll('#workspace-nav [data-workspace]')) {
    btn.addEventListener('click', () => {
      const target = btn.dataset.workspace;
      $('montage-details').dataset.activeWorkspace = target;
      for (const item of document.querySelectorAll('#workspace-nav [data-workspace]')) {
        item.setAttribute('aria-pressed', String(item === btn));
      }
    });
  }
  function chooseTake(take, proxy=null, seek=null) {
    const changed = chosen?.asset_id!==take.asset_id || playerProxy!==proxy;
    chosen=take; playerProxy=proxy;
    setMonitorView('source');
    if (changed) {
      const params={session,asset:take.asset_id}; if(proxy) params.proxy=proxy;
      player.src=apiURL('media',params); player.hidden=false; $('player-empty').hidden=true;
      $('selected-take').textContent=take.label;
      const record=take.derived.find(x=>x.cache_key===proxy);
      $('player-mode').textContent=proxy?`Proxy ${record?.metadata.profile || ''}`:'Originale';
      $('proxy-note').textContent=proxy?'Visione leggera. Verifica i tagli nel Montaggio.':'Riproduzione dall’originale. Se non funziona, genera un proxy.';
      $('clip-start').value='0.000'; $('clip-end').value=seconds(take.metadata.duration_ms);
      $('clip-start').max=$('clip-end').max=seconds(take.metadata.duration_ms);
    }
    if(seek!==null) {
      const go=()=>{try{player.currentTime=seek/1000;}catch(_){}};
      if (player.readyState>=1)go();else player.addEventListener('loadedmetadata',go,{once:true});
    }
    draw();
  }
  function setMode(next) {
    mode = next;
    $('library-workbench').dataset.mode = mode;
    for (const id of ['clip-controls','montage-controls','montage-details','monitor-switch']) $(id).hidden = mode !== 'edit';
    $('mode-videos').setAttribute('aria-pressed',String(mode==='videos'));
    $('mode-edit').setAttribute('aria-pressed',String(mode==='edit'));
    if (mode === 'videos') {
      if (!assembly.paused) assembly.pause();
      setMonitorView('source');
    } else {
      setMonitorView(monitorView);
    }
  }
  if (new URLSearchParams(window.location.search).get('mode') === 'edit') {
    mode = 'edit';
    document.body.classList.add('is-advanced-editor');
  }
  $('mode-videos').addEventListener('click',()=>setMode('videos'));
  $('mode-edit').addEventListener('click',()=>setMode('edit'));
  function drawTakes() {
    const list=$('take-list'); list.replaceChildren();
    if(!data.takes.length) list.append(element('p','muted','Nessun take. Importa una o più registrazioni.'));
    let bytes=0, proxyBytes=0;
    for (const take of data.takes) {
      bytes+=take.size_bytes;
      const card=element('article','library-take'+(chosen?.asset_id===take.asset_id?' selected':''));
      card.append(element('div','library-filename',take.label),element('p','muted',`${time(take.metadata.duration_ms)} · ${mb(take.size_bytes)}${take.metadata.has_audio?' · Audio':' · Senza audio'}${take.present?'':' · Originale mancante'}`));
      const play=button('Guarda',()=>chooseTake(take,bestProxy(take)),locked()||(!take.present&&!bestProxy(take)));
      play.classList.add('library-play-take');
      play.setAttribute('aria-label','Guarda '+take.label);
      const options=element('details','library-options library-take-options');
      options.append(element('summary','','Qualità'));
      const controls=element('div','library-inline');
      controls.append(button('Originale',()=>chooseTake(take),!take.present||locked()));
      for(const profile of ['360p','720p']) {
        const proxies=take.derived.filter(x=>x.kind==='proxy'&&x.metadata.profile===profile&&x.present);
        proxyBytes+=proxies.reduce((n,x)=>n+x.size_bytes,0);
        const proxy=proxies[0];
        if(proxy) controls.append(button(`${profile} · ${mb(proxy.size_bytes)}`,()=>chooseTake(take,proxy.cache_key),locked()));
        else controls.append(button(`Genera ${profile}`,()=>prepare([take.asset_id],profile),locked()||!take.present));
      }
      options.append(controls);card.append(play,options);list.append(card);
    }
    $('take-summary').textContent=`${data.takes.length} take · ${mb(bytes)} originali · ${mb(proxyBytes)} proxy`;
    $('prepare-all').disabled=locked()||!data.takes.length;
    $('clear-cache').disabled=locked();
  }
  const available = (take,kind) => take.derived.filter(r=>r.kind===kind&&r.present);
  const eligible = t => t.present&&t.metadata.has_audio&&t.metadata.duration_ms<=1800000;
  const metric = (n,unit) => n===null||n===undefined?'—':`${n} ${unit}`;
  const bestProxy = t => {const proxies=available(t,'proxy');return (proxies.find(r=>r.metadata.profile==='360p')||proxies[0])?.cache_key||null;};
  async function inspect(take,record) {
    const n=++observationSequence, active=session;
    try {
      const value=await request(apiURL('observation',{session,asset:take.asset_id,kind:record.kind,cache_key:record.cache_key}));
      if(n!==observationSequence||active!==session)return;
      observation={session,asset:take.asset_id,key:record.cache_key,kind:record.kind,value,limit:100};
      drawObservations();
    } catch(e){if(n===observationSequence&&active===session)report(e.message,true);}
  }
  const readyAssets = () => data.takes.filter(t=>t.present).map(t=>t.asset_id);
  const directorReady = () => data.director_ui_version === 3;
  function drawAccess() {
    const a=data.mcp_access, assets=readyAssets(), activeHere=a?.active&&a.session===session;
    const directorHere=activeHere&&a.director&&a.variant===variant;
    const fullHere=directorHere&&a.full_director;
    const missing=data.takes.length-assets.length;
    $('assistant-summary').textContent=assets.length+' video disponibili'+(missing?' · '+missing+' non disponibili':'');
    const remaining=a?.until_revoked?'fino a revoca o chiusura di Studio':Math.ceil((a?.seconds??0)/60)+' min';
    $('assistant-description').textContent='Accesso completo ai video selezionati e al catalogo asset di questa sessione: trascrizioni, fotogrammi, brevi estratti audio, import di piccoli asset (512 KiB), modifiche e anteprime. Nessuna approvazione intermedia. Fino a revoca o chiusura di Studio; conferma ed export manuali.';
    let status;
    if(!directorReady())status='Studio non aggiornato: chiudi il processo Pausio Studio nel Terminale, riavvialo e ricarica questa pagina.';
    else if(a?.active)status=activeHere?
      ((a.full_director?'AI Director':a.director?'AI Director limitato':a.edit?'Solo proposte':'Solo analisi')+' attivo'+(a.variant?' · '+a.variant:'')+' · '+remaining+(a.director?' · '+a.director_batches+' batch':'')+(fullHere?' · accesso completo, import incluso':'')):
      'Accesso attivo per '+a.session+'. Un nuovo avvio lo sostituisce.';
    else if(assets.length>32)status='Più di 32 video: usa la selezione avanzata per l’analisi.';
    else if(!assets.length)status='Importa i video per iniziare.';
    else if(data.project?.approved)status='Montaggio confermato. Scegli Nuovo montaggio per iniziare un’altra bozza.';
    else status=variant?'Pronto per AI Director.':'Verrà creato un nuovo montaggio.';
    $('assistant-status').textContent=status;
    $('assistant-status').classList.toggle('is-active',!!activeHere&&directorReady());
    document.querySelector('.library-assistant').classList.toggle('is-compact',!!activeHere&&directorReady());
    $('assistant-next').hidden=!activeHere;
    $('assistant-next-copy').textContent=a?.director?'Chiedi di analizzare e montare i video. Le modifiche compaiono qui; non devi approvarle una per una.':'Chiedi di analizzare i video o proporre modifiche.';
    const eligibleGrant=!!assets.length&&assets.length<=32;
    $('director-grant').disabled=locked()||!directorReady()||!eligibleGrant||!!data.project?.approved||!!fullHere;
    $('director-grant').hidden=!!fullHere;
    $('director-grant').textContent='Avvia AI Director';
    $('director-grant').classList.toggle('button-primary',!fullHere);
    $('director-grant').classList.toggle('button-outline',!!fullHere);
    $('access-all').disabled=locked()||!eligibleGrant;
    $('access-all').textContent='Solo analisi · '+assets.length+' video';
    $('montage-agent-grant').disabled=locked()||!data.project||!eligibleGrant;
    $('access-revoke').hidden=!a?.active;
    for(const id of ['composition-consent','asset-upload-consent'])$(id).disabled=locked();
    $('access-text').disabled=$('access-prepare').disabled=locked();
    $('access-edit').disabled=locked()||!variant;
    $('access-grant').disabled=locked()||!selectedEvidence.size||selectedEvidence.size>32;
    $('access-grant').textContent='Autorizza per 15 minuti · '+selectedEvidence.size+' take';
    $('access-revoke').disabled=!a?.active;
    $('access-status').textContent=a?.active ?
      [a.session,a.count+' take','misure audio',a.text?'testo':'',a.prepare?'preparazione locale':'',a.edit?(a.director?'AI Director ':'proposte ')+a.variant:'',
       remaining].filter(Boolean).join(' · ') : 'Accesso disattivato';
  }
  // One explicit, informed user action for the common workflow. The existing
  // same-origin endpoint still validates scope, count and the two permissions.
  $('access-all').addEventListener('click',()=>perform(async()=>{
    const assets=readyAssets();
    if(!assets.length||assets.length>32)throw new Error('Seleziona da 1 a 32 video disponibili.');
    await post('grant-session',{session,assets,text:true,prepare:true});
    selectedEvidence=new Set(assets);
    $('access-text').checked=$('access-prepare').checked=$('access-edit').checked=false;
  },'Accesso autorizzato. Continua in ChatGPT.'));
  $('access-grant').addEventListener('click',()=>perform(async()=>{
    await post('grant-session',{session,assets:[...selectedEvidence],text:$('access-text').checked,prepare:$('access-prepare').checked,...($('access-edit').checked&&variant?{variant,edit:true}:{})});
    $('access-text').checked=$('access-prepare').checked=$('access-edit').checked=false;
  }));
  $('access-revoke').addEventListener('click',async()=>{
    try { data.mcp_access=await post('revoke-session',{});await refresh(); }
    catch(e){report(e.message,true);}
  });
  setInterval(async()=>{
    if(document.hidden||locked()||!data.mcp_access?.active)return;
    const current=data, grant=data.mcp_access;
    try {
      const next=await request(apiURL('state',session?(variant?scope():{session}):{}));
      if(data!==current||locked()||grant!==data.mcp_access)return;
      data.mcp_access=next.mcp_access;
      drawAccess();
      if(JSON.stringify(next.job)!==JSON.stringify(data.job)||JSON.stringify(next.agent_proposal)!==JSON.stringify(data.agent_proposal)||next.project?.revision!==data.project?.revision||JSON.stringify(next.composition_assets)!==JSON.stringify(data.composition_assets))await refresh();
      else drawAgentProposal();
    } catch(e){report(e.message,true);}
  },5000);
  $('montage-agent-grant').addEventListener('click',()=>perform(async()=>{
    const assets=readyAssets();
    if(!variant||!assets.length||assets.length>32)throw new Error('Seleziona un montaggio e fino a 32 video.');
    const composition=$('composition-consent').checked, asset_upload=$('asset-upload-consent').checked;
    await post('grant-session',{session,assets,text:true,prepare:true,variant,edit:true,composition,asset_upload});
    mode='edit';
  },'Assistente autorizzato a proporre modifiche.'));
  $('director-grant').addEventListener('click',()=>perform(async()=>{
    const assets=readyAssets();
    if(!directorReady())throw new Error('Riavvia Pausio Studio dopo l’aggiornamento.');
    if(!assets.length||assets.length>32||data.project?.approved)throw new Error('Scegli una bozza non confermata e da 1 a 32 video.');
    if(!variant){
      let name='montaggio', n=2;
      while(data.variants.includes(name))name='montaggio-'+n++;
      await post('variant',{session,variant:name});
      variant=name;resetAssembly();updateURL();
    }
    try{await post('grant-session',{session,assets,text:true,prepare:true,variant,edit:true,director:'full'});}
    catch(e){if(e.message==='Parametri non validi.')throw new Error('Studio non riconosce i parametri AI Director. Chiudi il processo nel Terminale, riavvia Pausio Studio e ricarica la pagina.');throw e;}
    mode='edit';$('director-consent').open=false;
  },'AI Director attivo. Continua in ChatGPT.'));
  $('composition-consent').addEventListener('change',()=>{if(!$('composition-consent').checked)$('asset-upload-consent').checked=false;drawAccess();});
  $('asset-upload-consent').addEventListener('change',()=>{if($('asset-upload-consent').checked)$('composition-consent').checked=true;drawAccess();});
  function drawAgentProposal(){
    const a=data.mcp_access, p=data.agent_proposal, active=a?.active&&a.edit&&a.session===session&&a.variant===variant;
    $('montage-share-preview').hidden=!active||!!a.director||!data.project?.preview_ready;
    $('legacy-review-panel').hidden=$('montage-share-preview').hidden&&(!p||!active);
    $('montage-share-frames').checked=!!data.project?.sharing?.frames;
    $('montage-share-audio').checked=!!data.project?.sharing?.audio;
    $('montage-share-frames').disabled=$('montage-share-audio').disabled=locked();
    $('agent-proposal').hidden=!p||!active;
    if(!p||!active)return;
    const stale=p.revision!==data.project?.revision;
    $('agent-proposal-summary').textContent=stale?'Il montaggio è cambiato: scarta e chiedi una nuova proposta.':p.commands.length+' modifiche · durata '+seconds(p.before_ms)+' → '+seconds(p.after_ms)+' s. Nessuna modifica applicata.';
    renderMontageValidation($('agent-proposal-validation'),stale?null:p.validation);
    const list=$('agent-proposal-commands');list.replaceChildren();
    for(const c of p.commands){
      const item=element('li'), detail=element('details'), label=element('summary','',c.type);
      const pre=element('pre','library-agent-command',JSON.stringify(c.payload,null,2));detail.append(label,pre);item.append(detail);list.append(item);
    }
    $('agent-proposal-apply').disabled=locked()||stale;
    $('agent-proposal-discard').disabled=false;
  }
  for(const id of ['montage-share-frames','montage-share-audio']){
    $(id).addEventListener('change',()=>{
      const body={...scope(),revision:data.project.revision,frames:$('montage-share-frames').checked,audio:$('montage-share-audio').checked};
      return perform(()=>post('share-montage-preview',body));
    });
  }
  for(const action of ['apply','discard']){
    $('agent-proposal-'+action).addEventListener('click',()=>{
      const p=data.agent_proposal;if(!p)return;
      if(action==='apply'&&!confirm('Applicare queste modifiche al montaggio? Rivedi poi l’anteprima e conferma separatamente l’export.'))return;
      return perform(async()=>{await post(action+'-agent-proposal',{...scope(),proposal_id:p.id});resetAssembly();},action==='apply'?'Proposta applicata. Controlla l’anteprima.':'Proposta scartata.');
    });
  }
  function drawObservations() {
    if(evidenceSession!==session){$('access-text').checked=$('access-prepare').checked=$('access-edit').checked=false;evidenceSession=session;selectedEvidence=new Set();$('include-transcripts').checked=false;observation=null;proposal=null;observationSequence++;}
    const busy=locked(), grid=$('observation-grid');
    $('analyze-audio').disabled=$('transcribe-takes').disabled=busy||!data.takes.some(eligible);
    $('asr-language').disabled=busy;
    $('download-evidence').disabled=busy||!selectedEvidence.size;
    drawAccess();
    $('select-evidence').disabled=busy||!data.takes.length;
    $('include-transcripts').disabled=busy;
    $('proposal-upload').disabled=busy||!data.project;
    $('proposal-upload').previousElementSibling.setAttribute('aria-disabled',String(busy||!data.project));
    grid.replaceChildren();
    for(const t of data.takes){
      const card=element('article','library-observation-card');
      const select=element('label','library-check'), check=element('input');check.type='checkbox';check.checked=selectedEvidence.has(t.asset_id);check.disabled=busy;
      check.addEventListener('change',()=>{if(check.checked)selectedEvidence.add(t.asset_id);else selectedEvidence.delete(t.asset_id);drawAccess();$('download-evidence').disabled=locked()||!selectedEvidence.size;});
      select.append(check,document.createTextNode(' Includi nel dossier'));
      card.append(element('p','library-filename',t.label),select);
      const qc=available(t,'audio-qc')[0], asrs=available(t,'transcript');
      if(qc){
        const m=qc.metadata, stats=element('dl','library-metrics');
        for(const [label,value] of [['Loudness',metric(m.integrated_lufs,'LUFS')],['Picco reale',metric(m.true_peak_dbtp,'dBTP')],['Escursione',metric(m.loudness_range_lu,'LU')],['Zone a basso livello',metric(m.quiet_percent,'%')],['Più lunga',time(m.longest_quiet_ms)]])stats.append(element('dt','muted',label),element('dd','',value));
        card.append(stats);if(m.peak_risk)card.append(element('p','library-qc-warning','Picco elevato: verifica il livello.'));
        card.append(button('Vedi zone audio',()=>inspect(t,qc),busy));
      }else card.append(element('p','muted',t.metadata.has_audio?'Audio non analizzato':'Nessuna traccia audio'));
      for(const r of asrs)card.append(button(`Testo · ${r.metadata.language} · ${r.metadata.segment_count} segmenti`,()=>inspect(t,r),busy));
      if(!asrs.length)card.append(element('p','muted','Nessuna trascrizione'));
      if(eligible(t))card.append(button('Verifica / rigenera audio',()=>observeJob('audio-qc',[t.asset_id]),busy),button('Verifica / ritrascrivi',()=>observeJob('transcript',[t.asset_id]),busy));
      grid.append(card);
    }
    const results=$('observation-results');results.replaceChildren();
    for(const item of (data.job.session===session?data.job.results||[]:[]))if(item.status==='error') {
      const t=data.takes.find(t=>t.asset_id===item.asset_id);if(t)results.append(element('p','library-qc-warning',`${t.label}: ${item.error}`));
    }
    const detail=$('observation-detail');detail.replaceChildren();const t=observation&&data.takes.find(t=>t.asset_id===observation.asset);
    if(!t||!available(t,observation.kind).some(r=>r.cache_key===observation.key))detail.hidden=true;
    else {
      detail.hidden=false;detail.append(element('h3','',`${t.label} · ${observation.kind==='transcript'?'Trascrizione':'Zone a basso livello'}`));
      const rows=observation.kind==='transcript'?observation.value.segments:observation.value.quiet_intervals;
      detail.append(element('p','muted',observation.kind==='transcript'?'Timestamp ASR approssimativi: riascolta prima di confermare i tagli.':'Non è un rilevamento della voce o del rumore ambientale.'));
      if(!rows.length)detail.append(element('p','muted','Nessun intervallo rilevato.'));
      for(const seg of rows.slice(0,observation.limit)){
        const row=element('div','library-observation-row'),end=Math.min(seg.end_ms,t.metadata.duration_ms);
        row.append(element('span','library-chip',`${time(seg.start_ms)} – ${time(end)}`),element('span','',seg.text||'Segnale a basso livello'),
          button('Vai al punto',()=>{chooseTake(t,bestProxy(t),seg.start_ms);player.scrollIntoView({block:'center'});},busy||!t.present||seg.start_ms>=end));
        if(observation.kind==='transcript')row.append(button('+ Clip',()=>command('clip.add',{asset_id:t.asset_id,start_ms:seg.start_ms,end_ms:end}),busy||!data.project||!t.present||end-seg.start_ms<100));
        detail.append(row);
        if(observation.kind==='transcript'&&seg.words?.length){
          const words=element('details','library-word-timestamps');
          words.append(element('summary','muted',seg.words.length+(seg.words.length===1?' parola':' parole')+' · timestamp sorgente'));
          words.addEventListener('toggle',()=>{
            if(!words.open||words.children.length>1)return;
            for(const word of seg.words){
              const value=element('div','library-observation-row'),a=word.start_ms,b=Math.min(word.end_ms,t.metadata.duration_ms);
              value.append(element('span','library-chip',time(a)+' – '+time(b)),element('span','',word.text),
                button('Vai alla parola',()=>{chooseTake(t,bestProxy(t),a);player.scrollIntoView({block:'center'});},busy||!t.present||a>=b));
              words.append(value);
            }
          });
          detail.append(words);
        }
      }
      if(rows.length>observation.limit)detail.append(button('Mostra altri intervalli',()=>{observation.limit+=100;drawObservations();},busy));
      detail.append(button('Chiudi',()=>{observation=null;observationSequence++;drawObservations();}));
    }
    if(proposal&&(proposal.document.session!==session||proposal.document.variant!==variant||proposal.document.expected_revision!==data.project?.revision))proposal=null;
    $('proposal-review').hidden=!proposal;
    $('apply-proposal').disabled=busy||!proposal;
    $('cancel-proposal').disabled=busy;
    if(proposal){
      const summary=$('proposal-summary');summary.replaceChildren(element('p','',`${variant} · ${proposal.preview.clips.length} clip · ${time(proposal.preview.clips.at(-1).output_end_ms)}`));
      for(const c of proposal.preview.clips)summary.append(element('p','muted',`${c.source.filename}: ${time(c.start_ms)} – ${time(c.end_ms)}`));
    }
  }
  function observeJob(kind,assets){
    if(!assets.length){report('Nessun take disponibile per questa operazione.');return;}
    const settings=kind==='transcript'?{model:'mlx-community/whisper-large-v3-turbo',language:$('asr-language').value}:{};
    return perform(()=>post('job',{kind,session,assets:assets.slice(0,32),...settings}));
  }
  $('analyze-audio').addEventListener('click',()=>observeJob('audio-qc',data.takes.filter(t=>eligible(t)&&!available(t,'audio-qc').length).map(t=>t.asset_id)));
  $('transcribe-takes').addEventListener('click',()=>observeJob('transcript',data.takes.filter(t=>eligible(t)&&!available(t,'transcript').some(r=>r.metadata.language===$('asr-language').value)).map(t=>t.asset_id)));
  $('select-evidence').addEventListener('click',()=>{selectedEvidence=new Set(data.takes.slice(0,32).map(t=>t.asset_id));drawObservations();});
  $('download-evidence').addEventListener('click',()=>perform(async()=>{
    const assets=[...selectedEvidence];if(assets.length>32)throw new Error('Seleziona al massimo 32 take.');
    const value=await post('evidence',{session,assets,include_transcripts:$('include-transcripts').checked});
    const url=URL.createObjectURL(new Blob([JSON.stringify(value)],{type:'application/json'}));
    const a=element('a');a.href=url;a.download='pausio-evidence.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  },'Dossier locale scaricato.'));
  $('proposal-upload').addEventListener('change',()=>{
    const f=$('proposal-upload').files[0];$('proposal-upload').value='';if(!f||!data.project)return;
    perform(async()=>{proposal=null;if(f.size>64*1024)throw new Error('Proposta troppo grande.');
      const doc=JSON.parse(await f.text());if(doc.session!==session||doc.variant!==variant)throw new Error('La proposta riguarda una sessione o variante diversa.');
      const preview=await post('proposal-validate',doc);proposal={document:doc,preview};
    },'Proposta validata: controlla le clip prima di applicare.');
  });
  $('apply-proposal').addEventListener('click',()=>{if(proposal)perform(async()=>{await post('proposal-apply',proposal.document);proposal=null;resetAssembly();},'Proposta applicata. Controlla l’anteprima prima di confermare.');});
  $('cancel-proposal').addEventListener('click',()=>{proposal=null;drawObservations();});
  function drawTimeline() {
    const p=data.project, track=$('timeline-track'), list=$('timeline-clips'); track.replaceChildren();list.replaceChildren();
    $('timeline-duration').textContent=time(p?.duration_ms||0);
    if(!p||!p.clips.length) {list.append(element('p','muted',p?'Seleziona un take, imposta inizio e fine e aggiungi una clip.':'Crea o seleziona una variante per iniziare.')); return;}
    p.clips.forEach((clip,i)=>{
      const take=data.takes.find(t=>t.asset_id===clip.source.sha256);
      const select=()=>{if(take){const proxy=take.derived.find(x=>x.kind==='proxy'&&x.present);chooseTake(take,proxy?.cache_key||null,clip.start_ms);$('clip-start').value=seconds(clip.start_ms);$('clip-end').value=seconds(clip.end_ms);}};
      const block=button(`${i+1} · ${seconds(clip.end_ms-clip.start_ms)}s`,select,!take||locked()); block.style.flexGrow=String(clip.end_ms-clip.start_ms);block.title=clip.source.filename;track.append(block);
      const row=element('div','library-clip');
      const info=element('div','library-clip-info'); info.append(element('p','library-filename',`${i+1}. ${clip.source.filename}`),element('p','muted',`Output ${time(clip.output_start_ms)} – ${time(clip.output_end_ms)}`)); row.append(info);
      function field(label, value) {const l=element('label','',label), input=element('input');input.type='number';input.step='0.001';input.min='0';input.max=seconds(clip.source.duration_ms);input.value=seconds(value);input.disabled=locked();l.append(input);row.append(l);return input;}
      const start=field('Inizio sorgente (s)',clip.start_ms), end=field('Fine sorgente (s)',clip.end_ms);
      const actions=element('div','library-inline');
      const trim=button('Salva trim',()=>{if(!start.checkValidity()||!end.checkValidity()||start.value===''||end.value===''){report('Intervallo non valido.',true);return;}command('clip.trim',{clip_id:clip.clip_id,start_ms:Math.round(Number(start.value)*1000),end_ms:Math.round(Number(end.value)*1000)});},locked());
      actions.append(trim,button('↑',()=>command('clip.move',{clip_id:clip.clip_id,index:i-1}),locked()||i===0),button('↓',()=>command('clip.move',{clip_id:clip.clip_id,index:i+1}),locked()||i===p.clips.length-1),button('Rimuovi',()=>command('clip.remove',{clip_id:clip.clip_id}),locked()));
      actions.children[1].setAttribute('aria-label',`Sposta clip ${i+1} prima`); actions.children[2].setAttribute('aria-label',`Sposta clip ${i+1} dopo`);actions.append(editUI.pauseButton(clip,locked()));row.append(actions);if(clip.source.has_audio)row.append(audioUI.gainControl(clip,locked()));list.append(row);
    });
  }
  let stopping=null;
  function drawBatch(busy) {
    const b=data.batch;
    $('batch-panel').hidden=!b||(b.status==='done'&&!$('library-advanced').open);
    if(!b)return;
    const names={proxy:'Proxy','audio-qc':'Analisi audio',transcript:'Trascrizione'};
    const states={running:'in corso',done:'completata',cancelled:'fermata',interrupted:'interrotta',partial:'parziale'};
    const running=b.status==='running', local=data.job.id===b.id;
    $('batch-summary').textContent=[names[b.kind],running&&stopping===b.id?'arresto richiesto':states[b.status],
      b.done+' / '+b.total,b.reused+' dalla cache',b.failed+' errori'].join(' · ');
    $('batch-cancel').hidden=!running||!local;
    $('batch-cancel').disabled=pending||stopping===b.id;
    $('batch-resume').hidden=running||b.status==='done';
    $('batch-discard').hidden=running;
    $('batch-resume').disabled=$('batch-discard').disabled=busy;
  }
  for(const action of ['cancel','resume','discard']){
    $('batch-'+action).addEventListener('click',async()=>{
      if(!data.batch||pending)return;
      const body={session,id:data.batch.id};
      if(action!=='cancel')return perform(()=>post(action+'-batch',body));
      stopping=body.id;drawBatch(true);
      try{await post('cancel-batch',body);await refresh();}
      catch(e){stopping=null;report(e.message,true);drawBatch(locked());}
    });
  }
  $('library-advanced').addEventListener('toggle',()=>drawBatch(locked()));
  function draw() {
    const busy=locked();
    setOptions($('session-picker'),data.sessions.map(s=>[s.id,`${s.title} (${s.take_count})`]),session,'Scegli una sessione');
    $('session-picker').disabled=busy; $('session-title').disabled=busy; $('create-session').querySelector('button').disabled=busy;
    $('session-content').hidden=!session;
    if(!data.sessions.length)$('new-session').open=true;
    setMode(mode);
    if(!session){evidenceUI.draw('',[],null,busy);return;}
    setOptions($('variant-picker'),data.variants.map(v=>[v,v]),variant,'Nuovo montaggio');
    for(const id of ['variant-picker','variant-name','take-upload','proxy-profile'])$(id).disabled=busy;
    $('duplicate-variant').disabled=busy||!variant;
    $('create-variant').querySelector('button').disabled=busy;
    const p=data.project; $('project-actions').hidden=!p; $('manual-montage-empty').hidden=!!p; $('master-options').hidden=!p;
    for(const label of document.querySelectorAll('.library-upload-label'))label.setAttribute('aria-disabled',String(busy));
    drawBatch(busy); drawTakes(); drawTimeline(); drawAgentProposal(); editUI.draw(p,data.takes,data.job,busy); sceneUI.draw(p,busy); drawObservations(); audioUI.draw(p,busy,session+":"+variant); compositionUI.draw(p,data.composition_assets,busy,session+":"+variant,data.job); evidenceUI.draw(session,data.takes,data.evidence_pack,busy);
    readinessUI.draw(p,busy,session+':'+variant);
    rangeUI.draw(p,data.job,busy,session+':'+variant);
    if(notebook && (notebookKey!==JSON.stringify(scope())||notebook.revision!==p?.revision)){
      notebook=null;$('ed-trials').replaceChildren();$('ed-stepper').replaceChildren();$('editorial').open=false;$('ed-fields').disabled=true;
      $('ed-note').value='';$('ed-clips').replaceChildren();$('ed-status').textContent='';
    }
    compareUI.draw(p,busy,session+':'+variant);
    productionUI.draw(p,data.composition_assets,busy);
    styleUI.draw(p,busy,session+':'+variant);
    contactUI.draw(p,busy,session+':'+variant);
    recipeUI.draw(p,data.composition_assets,busy);
    commandEditorUI.draw(p,data.takes,data.composition_assets,busy);
    for(const id of ['clip-start','clip-end'])$(id).disabled=busy||!chosen;
    for(const id of ['mark-in','mark-out'])$(id).disabled=busy||!chosen||player.readyState<1;
    $('add-clip').disabled=busy||!chosen||!p; $('repair-proxy').disabled=busy||!chosen;
    if(!p){resetAssembly();return;}
    $('project-summary').textContent=`${p.clips.length} clip · ${time(p.duration_ms)} · ${p.approved?'Confermato':'Da confermare'}`;
    $('undo').disabled=busy||!p.can_undo; $('redo').disabled=busy||!p.can_redo;
    $('review').disabled=busy||!p.clips.length;
    $('review-download').hidden=!p.review_ready;
    $('review-download').href=apiURL('media',{...scope(),kind:'review',revision:p.revision});
    $('preview').disabled=busy||!p.clips.length; $('monitor-generate-preview').disabled=busy||!p.clips.length; $('approve').disabled=busy||!p.clips.length||p.approved; $('export').disabled=busy||!p.approved;
    $('project-download').href=apiURL('project',scope()); $('project-upload').disabled=busy;
    $('download').hidden=!p.export_ready; $('download').href=apiURL('media',{...scope(),kind:'export',revision:p.revision});
    if(p.preview_ready) {
      const url=apiURL('media',{...scope(),kind:'preview',revision:p.revision});
      if(assembly.getAttribute('src')!==url) assembly.src=url;
      $('rendered-preview').hidden=false;
      $('monitor-montage-empty').hidden=true;
      if(lastPreviewUrl!==url) { lastPreviewUrl=url; if(mode==='edit') setMonitorView('montage'); }
    } else resetAssembly();
  }
  function prepare(assets,profile){return perform(()=>post('job',{kind:'proxy',session,assets,profile}));}
  function render(kind){return perform(()=>post('job',{kind,...scope(),revision:data.project.revision}));}
  function upload(file) {
    return new Promise((resolve,reject)=>{
      const req=new XMLHttpRequest();req.open('POST',apiURL('upload'));req.setRequestHeader('Content-Type','application/octet-stream');req.setRequestHeader('X-Pausio-Client','studio');req.setRequestHeader('X-Pausio-Session',session);req.setRequestHeader('X-Filename',encodeURIComponent(file.name));
      req.upload.onprogress=e=>{if(e.lengthComputable){$('library-progress').hidden=false;$('library-progress').max=e.total;$('library-progress').value=e.loaded;report(`Importazione ${file.name}: ${Math.round(100*e.loaded/e.total)}%`);}};
      req.onerror=()=>reject(new Error('Trasferimento interrotto. Riprova il file.'));req.onload=()=>{let value;try{value=JSON.parse(req.responseText);}catch(_){value={error:'Risposta importazione non valida.'};}if(req.status>=200&&req.status<300)resolve(value);else reject(new Error(value.error||'Importazione fallita.'));};req.send(file);
    });
  }
  $('create-session').addEventListener('submit',e=>{e.preventDefault(); const title=$('session-title').value.trim();if(!title)return;perform(async()=>{const id=(title.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'').slice(0,40)||'session')+'-'+crypto.randomUUID().slice(0,8);await post('create',{session:id,title});session=id;variant='';mode='videos';$('new-session').open=false;resetPlayer();resetAssembly();updateURL();$('session-title').value='';},'Sessione creata.');});
  $('session-picker').addEventListener('change',()=>{const next=$('session-picker').value;perform(async()=>{session=next;variant='';mode='videos';resetPlayer();resetAssembly();updateURL();});});
  $('variant-picker').addEventListener('change',()=>{const next=$('variant-picker').value;perform(async()=>{variant=next;mode=next?'edit':'videos';resetAssembly();updateURL();});});
  $('duplicate-variant').addEventListener('click',()=>{const input=$('variant-name'),name=input.value;if(!input.reportValidity())return;const source=variant;perform(async()=>{if(!source)throw new Error('Apri prima il montaggio da duplicare.');await post('duplicate-variant',{session,source,variant:name,history:'full',editorial_notebook:true,brand:true});variant=name;mode='edit';resetAssembly();updateURL();input.value='';$('director-consent').open=false;},'Montaggio duplicato come bozza non confermata.');});
  $('create-variant').addEventListener('submit',e=>{e.preventDefault();const name=$('variant-name').value;perform(async()=>{await post('variant',{session,variant:name});variant=name;mode='edit';resetAssembly();updateURL();$('variant-name').value='';$('director-consent').open=false;},'Variante creata.');});
  $('take-upload').addEventListener('change',()=>{const files=Array.from($('take-upload').files);$('take-upload').value='';if(!files.length)return;perform(async()=>{let failed=[];for(const f of files){try{if(f.size>data.max_asset_bytes)throw new Error('File oltre il limite di 8 GiB.');await upload(f);}catch(e){failed.push(`${f.name}: ${e.message}`);}}if(failed.length)throw new Error(failed.join(' · '));},`${files.length} take importati.`);});
  $('prepare-all').addEventListener('click',()=>{const profile=$('proxy-profile').value;const assets=data.takes.filter(t=>t.present&&!t.derived.some(x=>x.kind==='proxy'&&x.present&&x.metadata.profile===profile)).slice(0,32).map(t=>t.asset_id);if(assets.length)prepare(assets,profile);else report('Tutti i proxy selezionati sono disponibili.');});
  $('repair-proxy').addEventListener('click',()=>{if(chosen)prepare([chosen.asset_id],$('proxy-profile').value);});
  $('clear-cache').addEventListener('click',()=>perform(async()=>{const plan=await post('clear-proxies',{confirm:false});if(confirm(`Eliminare ${plan.proxy_count} proxy (${mb(plan.bytes)}) di tutte le sessioni? Originali, trascrizioni e montaggi restano intatti.`)){resetPlayer();await post('clear-proxies',{confirm:true});report('Cache proxy eliminata.');}}));
  player.addEventListener('loadedmetadata',()=>{$('mark-in').disabled=$('mark-out').disabled=locked()||!chosen;});
  player.addEventListener('error',()=>{if(chosen)report('Riproduzione non disponibile. Prova a generare un proxy compatibile.',true);});
  const mark=id=>{if(chosen&&Number.isFinite(player.currentTime))$(id).value=seconds(Math.min(chosen.metadata.duration_ms,Math.round(player.currentTime*1000)));};
  $('mark-in').addEventListener('click',()=>mark('clip-start'));$('mark-out').addEventListener('click',()=>mark('clip-end'));
  $('add-clip').addEventListener('click',()=>{const a=$('clip-start'),b=$('clip-end');if(!chosen||!a.checkValidity()||!b.checkValidity()||!a.value||!b.value){report('Scegli un intervallo valido.',true);return;}command('clip.add',{asset_id:chosen.asset_id,start_ms:Math.round(Number(a.value)*1000),end_ms:Math.round(Number(b.value)*1000)});});
  $('undo').addEventListener('click',()=>command('history.undo'));$('redo').addEventListener('click',()=>command('history.redo'));
  $('review').addEventListener('click',()=>render('review'));
  $('approve').addEventListener('click',()=>command('timeline.approve'));$('preview').addEventListener('click',()=>render('preview'));$('export').addEventListener('click',()=>render('export'));
  $('project-upload').addEventListener('change',()=>{const f=$('project-upload').files[0];$('project-upload').value='';if(!f||!data.project)return;if(f.size>4*1024*1024){report('Progetto troppo grande.',true);return;}if(!confirm('Sostituire il montaggio della variante attiva con il progetto selezionato?'))return;const revision=data.project.revision;perform(async()=>{await post('import-project',{...scope(),revision,document:JSON.parse(await f.text())});resetAssembly();},'Progetto importato.');});
  refresh().then(async()=>{if(!session&&data.sessions.length===1){session=data.sessions[0].id;updateURL();await refresh();}if(data.job.status==='idle')report('Pronto.');}).catch(async e=>{session='';variant='';updateURL();try{await refresh();}catch(_){}report(e.message,true);});
})();
