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
    const options = body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json','X-Pausio-Client':'studio'},body:JSON.stringify(body)};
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
  function resetAssembly() { if(assembly.hasAttribute('src')){assembly.pause();assembly.removeAttribute('src');assembly.load();} $('rendered-preview').hidden = true; }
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
      report(job.kind==='proxy'?`Preparazione proxy: ${job.done} / ${job.total}`:job.kind==='import'?'Importazione del take in corso…':job.kind==='preview'?'Render anteprima dagli originali…':'Esportazione dagli originali…');
      $('library-progress').hidden=false; $('library-progress').max=job.total || 1;
      if (job.kind==='proxy') $('library-progress').value=job.done; else $('library-progress').removeAttribute('value');
    } else {
      $('library-progress').hidden=true;
      if (job.status==='error' && lastJob!==job.status) report(job.error||'Elaborazione non riuscita.',true);
      if (job.status==='done' && lastJob!==job.status) report(job.kind==='proxy'?'Proxy pronti.':job.kind==='export'?'Video pronto da scaricare.':'Elaborazione completata.');
    }
    lastJob = job.status;
    draw();
    clearTimeout(pollTimer);
    if (job.status==='running') pollTimer=setTimeout(()=>refresh().catch(e=>report(e.message,true)),1000);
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
  function chooseTake(take, proxy=null, seek=null) {
    const changed = chosen?.asset_id!==take.asset_id || playerProxy!==proxy;
    chosen=take; playerProxy=proxy;
    if (changed) {
      const params={session,asset:take.asset_id}; if(proxy) params.proxy=proxy;
      player.src=apiURL('media',params); player.hidden=false; $('player-empty').hidden=true;
      $('selected-take').textContent=take.label;
      const record=take.derived.find(x=>x.cache_key===proxy);
      $('player-mode').textContent=proxy?`Proxy ${record?.metadata.profile || ''}`:'Originale';
      $('proxy-note').textContent=proxy?'Visione proxy: il cursore indica un tempo approssimativo sulla sorgente. Verifica i tagli nell’anteprima renderizzata.':'Originale: il cursore usa il tempo sorgente. Codec non riproducibili nel browser possono richiedere un proxy.';
      $('clip-start').value='0.000'; $('clip-end').value=seconds(take.metadata.duration_ms);
      $('clip-start').max=$('clip-end').max=seconds(take.metadata.duration_ms);
    }
    if(seek!==null) {
      const go=()=>{try{player.currentTime=seek/1000;}catch(_){}};
      if (player.readyState>=1)go();else player.addEventListener('loadedmetadata',go,{once:true});
    }
    draw();
  }
  function drawTakes() {
    const list=$('take-list'); list.replaceChildren();
    if(!data.takes.length) list.append(element('p','muted','Nessun take. Importa una o più registrazioni.'));
    let bytes=0, proxyBytes=0;
    for (const take of data.takes) {
      bytes+=take.size_bytes;
      const card=element('article','library-take'+(chosen?.asset_id===take.asset_id?' selected':''));
      card.append(element('div','library-filename',take.label),element('p','muted',`${time(take.metadata.duration_ms)} · ${mb(take.size_bytes)}${take.metadata.has_audio?' · Audio':' · Senza audio'}${take.present?'':' · Originale mancante'}`));
      const controls=element('div','library-inline');
      controls.append(button('Originale',()=>chooseTake(take),!take.present||locked()));
      for(const profile of ['360p','720p']) {
        const proxies=take.derived.filter(x=>x.kind==='proxy'&&x.metadata.profile===profile&&x.present);
        proxyBytes+=proxies.reduce((n,x)=>n+x.size_bytes,0);
        const proxy=proxies[0];
        if(proxy) controls.append(button(`${profile} · ${mb(proxy.size_bytes)}`,()=>chooseTake(take,proxy.cache_key),locked()));
        else controls.append(button(`Genera ${profile}`,()=>prepare([take.asset_id],profile),locked()||!take.present));
      }
      card.append(controls);list.append(card);
    }
    $('take-summary').textContent=`${data.takes.length} take · ${mb(bytes)} originali · ${mb(proxyBytes)} proxy`;
    $('prepare-all').disabled=locked()||!data.takes.length;
    $('clear-cache').disabled=locked();
  }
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
      actions.children[1].setAttribute('aria-label',`Sposta clip ${i+1} prima`); actions.children[2].setAttribute('aria-label',`Sposta clip ${i+1} dopo`);row.append(actions);list.append(row);
    });
  }
  function draw() {
    const busy=locked();
    setOptions($('session-picker'),data.sessions.map(s=>[s.id,`${s.title} (${s.take_count})`]),session,'Scegli una sessione');
    $('session-picker').disabled=busy; $('session-title').disabled=busy; $('create-session').querySelector('button').disabled=busy;
    $('session-content').hidden=!session;
    if(!session)return;
    setOptions($('variant-picker'),data.variants.map(v=>[v,v]),variant,'Scegli una variante');
    for(const id of ['variant-picker','variant-name','take-upload','proxy-profile'])$(id).disabled=busy;
    $('create-variant').querySelector('button').disabled=busy;
    const p=data.project; $('project-actions').hidden=!p;
    for(const label of document.querySelectorAll('.library-upload-label'))label.setAttribute('aria-disabled',String(busy));
    drawTakes(); drawTimeline();
    for(const id of ['clip-start','clip-end'])$(id).disabled=busy||!chosen;
    for(const id of ['mark-in','mark-out'])$(id).disabled=busy||!chosen||player.readyState<1;
    $('add-clip').disabled=busy||!chosen||!p; $('repair-proxy').disabled=busy||!chosen;
    if(!p){resetAssembly();return;}
    $('project-summary').textContent=`${p.clips.length} clip · ${time(p.duration_ms)} · ${p.approved?'Confermato':'Da confermare'}`;
    $('undo').disabled=busy||!p.can_undo; $('redo').disabled=busy||!p.can_redo;
    $('preview').disabled=busy||!p.clips.length; $('approve').disabled=busy||!p.clips.length||p.approved; $('export').disabled=busy||!p.approved;
    $('project-download').href=apiURL('project',scope()); $('project-upload').disabled=busy;
    $('download').hidden=!p.export_ready; $('download').href=apiURL('media',{...scope(),kind:'export',revision:p.revision});
    if(p.preview_ready) {const url=apiURL('media',{...scope(),kind:'preview',revision:p.revision});if(assembly.getAttribute('src')!==url)assembly.src=url;$('rendered-preview').hidden=false;} else resetAssembly();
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
  $('create-session').addEventListener('submit',e=>{e.preventDefault(); const title=$('session-title').value.trim();if(!title)return;perform(async()=>{const id=(title.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'').slice(0,40)||'session')+'-'+crypto.randomUUID().slice(0,8);await post('create',{session:id,title});session=id;variant='';resetPlayer();resetAssembly();updateURL();$('session-title').value='';},'Sessione creata.');});
  $('session-picker').addEventListener('change',()=>{const next=$('session-picker').value;perform(async()=>{session=next;variant='';resetPlayer();resetAssembly();updateURL();});});
  $('variant-picker').addEventListener('change',()=>{const next=$('variant-picker').value;perform(async()=>{variant=next;resetAssembly();updateURL();});});
  $('create-variant').addEventListener('submit',e=>{e.preventDefault();const name=$('variant-name').value;perform(async()=>{await post('variant',{session,variant:name});variant=name;resetAssembly();updateURL();$('variant-name').value='';},'Variante creata.');});
  $('take-upload').addEventListener('change',()=>{const files=Array.from($('take-upload').files);$('take-upload').value='';if(!files.length)return;if(files.length>32){report('Importa fino a 32 file per volta.',true);return;}perform(async()=>{let failed=[];for(const f of files){try{if(f.size>data.max_asset_bytes)throw new Error('File oltre il limite di 8 GiB.');await upload(f);}catch(e){failed.push(`${f.name}: ${e.message}`);}}if(failed.length)throw new Error(failed.join(' · '));},`${files.length} take importati.`);});
  $('prepare-all').addEventListener('click',()=>{const profile=$('proxy-profile').value;const assets=data.takes.filter(t=>t.present&&!t.derived.some(x=>x.kind==='proxy'&&x.present&&x.metadata.profile===profile)).slice(0,32).map(t=>t.asset_id);if(assets.length)prepare(assets,profile);else report('Tutti i proxy selezionati sono disponibili.');});
  $('repair-proxy').addEventListener('click',()=>{if(chosen)prepare([chosen.asset_id],$('proxy-profile').value);});
  $('clear-cache').addEventListener('click',()=>perform(async()=>{const plan=await post('clear-proxies',{confirm:false});if(confirm(`Eliminare ${plan.proxy_count} proxy (${mb(plan.bytes)}) di tutte le sessioni? Originali, trascrizioni e montaggi restano intatti.`)){resetPlayer();await post('clear-proxies',{confirm:true});report('Cache proxy eliminata.');}}));
  player.addEventListener('loadedmetadata',()=>{$('mark-in').disabled=$('mark-out').disabled=locked()||!chosen;});
  player.addEventListener('error',()=>{if(chosen)report('Riproduzione non disponibile. Prova a generare un proxy compatibile.',true);});
  const mark=id=>{if(chosen&&Number.isFinite(player.currentTime))$(id).value=seconds(Math.min(chosen.metadata.duration_ms,Math.round(player.currentTime*1000)));};
  $('mark-in').addEventListener('click',()=>mark('clip-start'));$('mark-out').addEventListener('click',()=>mark('clip-end'));
  $('add-clip').addEventListener('click',()=>{const a=$('clip-start'),b=$('clip-end');if(!chosen||!a.checkValidity()||!b.checkValidity()||!a.value||!b.value){report('Scegli un intervallo valido.',true);return;}command('clip.add',{asset_id:chosen.asset_id,start_ms:Math.round(Number(a.value)*1000),end_ms:Math.round(Number(b.value)*1000)});});
  $('undo').addEventListener('click',()=>command('history.undo'));$('redo').addEventListener('click',()=>command('history.redo'));
  $('approve').addEventListener('click',()=>command('timeline.approve'));$('preview').addEventListener('click',()=>render('preview'));$('export').addEventListener('click',()=>render('export'));
  $('project-upload').addEventListener('change',()=>{const f=$('project-upload').files[0];$('project-upload').value='';if(!f||!data.project)return;if(f.size>4*1024*1024){report('Progetto troppo grande.',true);return;}if(!confirm('Sostituire il montaggio della variante attiva con il progetto selezionato?'))return;const revision=data.project.revision;perform(async()=>{await post('import-project',{...scope(),revision,document:JSON.parse(await f.text())});resetAssembly();},'Progetto importato.');});
  refresh().then(()=>{if(data.job.status==='idle')report('Pronto.');}).catch(async e=>{session='';variant='';updateURL();try{await refresh();}catch(_){}report(e.message,true);});
})();
