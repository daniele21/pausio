/* Ephemeral evidence selection and local package review; no project edits. */
'use strict';
function createLibraryEvidenceUI({element,button,report,perform,post,apiURL,time,seconds,locked,monitor}) {
  const $ = id => document.getElementById(id);
  const modalities = ['frames','audio','motion'];
  let session='', takes=[], windows=[], summary=null, manifest=null, generation=0, urls=[], expiryTimer=null;
  const selected = () => takes.find(t=>t.asset_id===$('evidence-take').value);
  const flags = () => Object.fromEntries(modalities.map(m=>[m,$('evidence-'+m).checked]));
  const fileLabel = {frame:'Fotogramma',audio:'Audio originale',motion:'Video muto'};
  const valid = w => takes.some(t=>t.asset_id===w.asset_id&&t.present&&w.end_ms<=t.metadata.duration_ms)&&Number.isInteger(w.start_ms)&&Number.isInteger(w.end_ms)&&w.start_ms>=0&&w.end_ms-w.start_ms>=500&&w.end_ms-w.start_ms<=6000;
  function setRange(t,start=0,end=Math.min(6000,t.metadata.duration_ms)) {
    $('evidence-take').value=t.asset_id;
    $('evidence-start').max=$('evidence-end').max=seconds(t.metadata.duration_ms);
    $('evidence-start').value=seconds(start);$('evidence-end').value=seconds(end);
  }
  function add(w) {
    if(!valid(w)){report('Scegli un intervallo valido da 0,5 a 6 secondi entro il take.',true);return false;}
    if(windows.some(x=>x.asset_id===w.asset_id&&x.start_ms===w.start_ms&&x.end_ms===w.end_ms)){report('Intervallo già selezionato.',true);return false;}
    if(windows.length>=6){report('Sono disponibili al massimo 6 intervalli per pacchetto.',true);return false;}
    windows.push(w);drawWindows();return true;
  }
  function drawWindows() {
    const busy=locked(), list=$('evidence-windows');list.replaceChildren();
    for(const [i,w] of windows.entries()) {
      const t=takes.find(t=>t.asset_id===w.asset_id);
      const row=element('div','library-evidence-window');
      row.append(element('span','library-filename',t?.label||'Take non disponibile'),element('span','library-chip',time(w.start_ms)+' – '+time(w.end_ms)));
      row.append(button('Rimuovi',()=>{windows.splice(i,1);drawWindows();},busy));
      list.append(row);
    }
    $('evidence-count').textContent=windows.length+' / 6 intervalli · '+seconds(windows.reduce((n,w)=>n+w.end_ms-w.start_ms,0))+' s selezionati';
    $('evidence-generate').disabled=busy||!windows.length||!windows.every(valid)||!Object.values(flags()).some(Boolean);
    $('evidence-add').disabled=$('evidence-sample').disabled=busy||!selected()||windows.length>=6;
    $('evidence-monitor').disabled=busy||!monitor();
  }
  function release() {clearTimeout(expiryTimer);expiryTimer=null;generation++; for(const url of urls)URL.revokeObjectURL(url);urls=[];manifest=null;$('evidence-pack-files').replaceChildren();}
  async function getFile(name, token, active) {
    const response=await fetch(apiURL('evidence-pack',{session:active,token,file:name}),{headers:{'X-Pausio-Client':'studio'}});
    if(!response.ok)throw new Error('Pacchetto non disponibile o scaduto. Rigenera gli estratti.');
    return response;
  }
  async function download(name) {
    const token=summary?.token,active=session;
    if(!token||locked())return;
    try {
      const blob=await (await getFile(name,token,active)).blob();
      if(session!==active||summary?.token!==token)return;
      const url=URL.createObjectURL(blob),a=element('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),2000);
    }catch(e){report(e.message,true);}
  }
  async function preview(file, container, control) {
    const token=summary?.token,active=session,n=generation;
    control.disabled=true;
    try {
      const blob=await (await getFile(file.file,token,active)).blob();
      if(n!==generation||session!==active||summary?.token!==token)return;
      let media;
      if(file.kind==='frame'){
        // img-src remains restricted to same origin/data; no broader CSP needed.
        const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(blob);});
        if(n!==generation)return;
        media=element('img');media.alt='Fotogramma sorgente '+time(file.requested_ms);media.src=data;
      }else {
        media=element(file.kind==='audio'?'audio':'video');media.controls=true;media.preload='auto';
        if(file.kind==='motion'){media.muted=true;media.playsInline=true;}
        const url=URL.createObjectURL(blob);urls.push(url);media.src=url;
      }
      container.replaceChildren(media);control.hidden=true;
    } catch(e){if(n===generation){report(e.message||'Anteprima non disponibile.',true);control.disabled=false;}}
  }
  function drawManifest() {
    const list=$('evidence-pack-files');list.replaceChildren();
    for(const s of manifest.samples){
      const take=manifest.takes.find(t=>t.asset_id===s.asset_id), card=element('article','library-observation-card');
      card.append(element('h4','library-filename',take?.label||s.sample_id),element('p','muted',s.sample_id+' · '+time(s.start_ms)+' – '+time(s.end_ms)));
      const grid=element('div','library-evidence-media-grid');
      for(const f of s.files){
        const item=element('div','library-evidence-media'),slot=element('div','library-evidence-preview');
        const label=fileLabel[f.kind]+(f.kind==='frame'?' · '+time(f.requested_ms):' · '+Math.round(f.bytes/1024)+' KB');
        const show=button('Mostra / ascolta',()=>preview(f,slot,show),locked());show.setAttribute('aria-label','Mostra '+label);
        const save=button('Scarica file',()=>download(f.file),locked());save.setAttribute('aria-label','Scarica '+label);
        item.append(element('p','library-filename',label),slot,show,save);grid.append(item);
      }
      card.append(grid);
      for(const u of s.unavailable) card.append(element('p','library-qc-warning',fileLabel[u.kind]+': '+(u.reason==='no-audio-track'?'take senza traccia audio':'estrazione non riuscita')+(u.requested_ms!==undefined?' · '+time(u.requested_ms):'')));
      list.append(card);
    }
  }
  async function loadManifest(token,active,n){
    try{
      const response=await getFile('pausio-evidence.json',token,active);
      const doc=await response.json();
      if(n!==generation||session!==active||summary?.token!==token)return;
      manifest=doc;drawManifest();
    }catch(e){if(n===generation)$('evidence-pack-files').replaceChildren(element('p','library-qc-warning',e.message));}
  }
  function draw(active, items, next, busy) {
    const changed=active!==session;
    if(changed){
      session=active;windows=[];summary=null;release();
      for(const m of [...modalities,'transcript'])$('evidence-'+m).checked=false;
    }
    takes=items.filter(t=>t.present&&t.metadata.duration_ms>=500);
    const select=$('evidence-take'), prev=changed?'':select.value;
    const ids=takes.map(t=>t.asset_id);
    if(changed||JSON.stringify([...select.options].map(o=>o.value))!==JSON.stringify(ids)){
      select.replaceChildren(...takes.map(t=>new Option(t.label,t.asset_id)));
      if(takes.length){const t=takes.find(t=>t.asset_id===prev)||takes[0];if(prev===t.asset_id)select.value=prev;else setRange(t);}
    }
    for(const id of ['evidence-take','evidence-start','evidence-end',...modalities.map(m=>'evidence-'+m),'evidence-transcript'])$(id).disabled=busy||!takes.length;
    drawWindows();
    if(summary?.token!==next?.token) {
      release();summary=next;
      if(next){
        $('evidence-pack-files').append(element('p','muted','Caricamento indice degli estratti…'));
        loadManifest(next.token,session,generation);
        const token=next.token;
        expiryTimer=setTimeout(()=>{if(summary?.token===token){release();summary=null;$('evidence-pack-review').hidden=true;report('Pacchetto temporaneo scaduto; prepara nuovi estratti.');}},(next.expires_in_s+1)*1000);
      }
    } else summary=next;
    const permissions=summary?.permissions||[];
    for(const kind of ['frames','audio'])$('share-'+kind).checked=permissions.includes(kind);
    $('share-state').textContent=permissions.length?'Attivo per '+permissions.map(k=>k==='audio'?'audio':'fotogrammi').join(' e '):'Accesso disattivato';
    $('share-revoke').disabled=!permissions.length;
    $('share-apply').disabled=busy;
    $('evidence-pack-review').hidden=!summary;
    if(summary)$('evidence-pack-size').textContent=(summary.bytes/1e6).toFixed(2)+' MB · '+summary.files+' file';
    for(const id of ['evidence-download-zip','evidence-download-manifest','evidence-discard'])$(id).disabled=busy||!summary;
    // Do not destroy active local playback when job polling redraws the page.
    for(const b of $('evidence-pack-files').querySelectorAll('button'))if(!b.hidden)b.disabled=busy;
  }
  $('evidence-take').addEventListener('change',()=>{if(selected())setRange(selected());});
  $('evidence-window-form').addEventListener('submit',e=>{
    e.preventDefault();const t=selected();if(t)add({asset_id:t.asset_id,start_ms:Math.round(Number($('evidence-start').value)*1000),end_ms:Math.round(Number($('evidence-end').value)*1000)});
  });
  $('evidence-sample').addEventListener('click',()=>{
    const t=selected();if(!t)return;
    const duration=t.metadata.duration_ms,length=Math.min(6000,duration),last=duration-length;
    const starts=[...new Set([0,Math.floor(last/2),last])].filter(s=>!windows.some(w=>w.asset_id===t.asset_id&&w.start_ms===s&&w.end_ms===s+length));
    if(starts.length+windows.length>6){report('Libera spazio per campionare il take (massimo 6 intervalli).',true);return;}
    for(const start of starts)add({asset_id:t.asset_id,start_ms:start,end_ms:start+length});
  });
  $('evidence-monitor').addEventListener('click',()=>{
    const w=monitor(),t=w&&takes.find(t=>t.asset_id===w.asset_id);
    if(t){setRange(t,w.start_ms,w.end_ms);if(!valid(w))report('Riduci l’intervallo del monitor a 0,5–6 secondi prima di aggiungerlo.',true);}
  });
  for(const m of modalities)$('evidence-'+m).addEventListener('change',drawWindows);
  $('evidence-generate').addEventListener('click',()=>{
    if(locked()||!windows.length||!windows.every(valid)||!Object.values(flags()).some(Boolean))return;
    const body={kind:'evidence-pack',session,windows:windows.map(w=>({...w})),modalities:flags(),include_transcripts:$('evidence-transcript').checked};
    return perform(()=>post('job',body));
  });
  async function share(revoke){
    if(!summary)return;
    const token=summary.token;
    try{
      const answer=await post('share-pack',{session,token,frames:!revoke&&$('share-frames').checked,audio:!revoke&&$('share-audio').checked});
      if(summary?.token===token)draw(session,takes,{...summary,permissions:answer.permissions},locked());
    }catch(e){report(e.message,true);}
  }
  $('share-apply').addEventListener('click',()=>share(false));
  $('share-revoke').addEventListener('click',()=>share(true));
  $('evidence-download-zip').addEventListener('click',()=>download('pausio-evidence.zip'));
  $('evidence-download-manifest').addEventListener('click',()=>download('pausio-evidence.json'));
  $('evidence-discard').addEventListener('click',()=>{if(summary)perform(()=>post('discard-evidence-pack',{session,token:summary.token}),'Pacchetto temporaneo eliminato. I file già scaricati restano sul dispositivo.');});
  return {draw};
}
