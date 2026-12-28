// Transient controls only. All persistent edits remain typed ProjectTape commands.
(() => {
  let active;
  const clamp = (x, max) => Math.min(max, Math.max(0, x));
  const lane = c => ['music','riser','voiceover'].includes(c.bus) ? c.bus : 'sfx';
  document.addEventListener('pausio-monitor', event => {
    const host = event.target;
    if (!host.matches('.std-monitor')) return;
    if (active?.host !== host) {
      active?.destroy();
      active = mount(host);
    }
    active.update(event.detail);
  });

  function mount(host) {
    host.innerHTML = `
      <strong>Ascolto · Solo e Muto non modificano il montaggio</strong>
      <div class="pm-player">
        <video playsinline preload="auto" aria-label="Monitor video"></video>
        <div class="pm-console">
          <div class="pm-row">
            <button data-k="play" class="btn btn-primary btn-sm">▶ Riproduci</button>
            <select data-k="which" aria-label="Clip da ascoltare"></select>
            <button data-k="single" class="btn btn-outline btn-sm">Solo clip</button>
            <button data-k="loop" class="btn btn-outline btn-sm" aria-pressed="false">Loop</button>
          </div>
          <div class="pm-row">
            <button data-k="a" class="btn btn-outline btn-sm">Inizio A</button>
            <button data-k="b" class="btn btn-outline btn-sm">Fine B</button>
            <small data-k="range"></small>
          </div>
          <canvas width="640" height="58" aria-label="Forma d’onda degli effetti"></canvas>
          <div data-k="state" role="status">Premi Play o Spazio per preparare il monitor.</div>
        </div>
      </div>
      <p data-k="warning" hidden></p>
      <details><summary>Mixer di ascolto</summary><div data-k="lanes"></div>
        <small>Solo e Muto si azzerano quando chiudi questa finestra.</small>
      </details>
      <small>Ascolto indicativo. Verifica ducking, livelli e mastering nell’anteprima finale.</small>`;
    const el = key => host.querySelector('[data-k="'+key+'"]');
    const video = host.querySelector('video'), canvas = host.querySelector('canvas');
    const ctx = canvas.getContext('2d'), play = el('play'), status = el('state');
    const drawer = host.closest('.std-drawer'), catalog = drawer.querySelector('audio');
    const life = new AbortController(), opts = {signal:life.signal};
    let d, key, revision, request, url, audio, generation = 0, running = false, preparing = false;
    let pos = 0, start = 0, end = 0, loop = false, single = null, frame, last = 0, origin;
    const buffers = new Map(), muted = new Set(), solo = new Set();
    let nodes = [], clips = [], wave;
    const total = () => d.project.duration_ms;
    const seconds = ms => (ms/1000).toFixed(2);
    function range() {
      el('range').textContent = seconds(start)+' – '+seconds(end)+' s';
      el('loop').setAttribute('aria-pressed',String(loop));
    }
    function draw(rebuild=false) {
      if (rebuild || !wave) {
        ctx.clearRect(0,0,640,58);
        ctx.fillStyle = '#64cbbd';
        for (const c of clips) {
          const buf = buffers.get(c.asset_sha256);
          if (!buf) continue;
          const data = buf.getChannelData(0), step = total()/640;
          for(let x=Math.floor(c.start_ms/step); x<(c.start_ms+c.duration_ms)/step && x<640; x++) {
            const i = Math.floor(((c.source_start_ms||0)+Math.max(0,x*step-c.start_ms))*buf.sampleRate/1000);
            const n = Math.min(data.length,i+Math.ceil(step*buf.sampleRate/1000));
            let peak=0;
            for(let k=i;k<n;k+=Math.max(1,Math.floor((n-i)/100))) peak=Math.max(peak,Math.abs(data[k]));
            ctx.fillRect(x,29-peak*28,1,1+peak*56);
          }
        }
        wave = ctx.getImageData(0,0,640,58);
      }
      ctx.putImageData(wave,0,0);
      ctx.fillStyle='#ffae73';
      ctx.fillRect(638*pos/total(),0,2,58);
    }
    function stopNodes() {
      for (const n of nodes) { n.source.stop(); n.source.disconnect(); n.volume.disconnect(); n.fade.disconnect(); }
      nodes = [];
    }
    function gains() {
      video.muted = !!single || muted.has('voice') || (solo.size>0 && !solo.has('voice'));
      const mix = d.project.audio_mix || {};
      for (const {id,volume} of nodes) {
        const c = clips.find(c=>c.id===id);
        if (!c) continue;
        const bus=mix.buses?.[c.bus] || {}, fx=lane(c)!=='voiceover';
        const off = single ? single!==id : c.muted || bus.muted || (fx && mix.fx_muted) ||
          muted.has(lane(c)) || (solo.size && !solo.has(lane(c)));
        const db = c.gain_db + (bus.gain_db||0) + (fx ? mix.fx_gain_db||0 : 0);
        volume.gain.setTargetAtTime(off ? 0 : 10**(db/20), audio.currentTime, .005);
      }
    }
    function schedule() {
      stopNodes();
      if (!running || video.paused || video.seeking || video.readyState<2) return;
      const t=video.currentTime, now=audio.currentTime;
      origin=now-t;
      for(const c of clips) {
        const buffer=buffers.get(c.asset_sha256);
        if(!buffer) continue;
        const offset=Math.max(0,t-c.start_ms/1000), len=c.duration_ms/1000;
        const from=(c.source_start_ms||0)/1000+offset;
        const dur=Math.min(len-offset,buffer.duration-from);
        if(dur<=0) continue;
        const at=now+Math.max(0,c.start_ms/1000-t);
        const source=audio.createBufferSource(), fade=audio.createGain(), volume=audio.createGain();
        source.buffer=buffer;
        volume.gain.value=0;
        source.connect(fade).connect(volume).connect(audio.destination);
        const fi=(c.fade_in_ms||0)/1000, fo=(c.fade_out_ms||0)/1000;
        fade.gain.setValueAtTime(Math.min(1,fi?offset/fi:1,fo?(len-offset)/fo:1),at);
        if(fi>offset) fade.gain.linearRampToValueAtTime(1,at+fi-offset);
        if(fo) {
          if(len-fo>offset) fade.gain.setValueAtTime(1,at+len-fo-offset);
          fade.gain.linearRampToValueAtTime(0,at+len-offset);
        }
        source.start(at,from,dur);
        nodes.push({source,fade,volume,id:c.id});
      }
      gains();
    }
    const selected = () => clips.find(x=>x.id===single);
    function stop(message='In pausa') {
      generation++; request?.abort(); preparing=running=false;
      cancelAnimationFrame(frame); video.pause(); stopNodes(); single=null;
      play.textContent='▶ Riproduci'; status.textContent=message;
    }
    function seek(ms) {
      pos=Math.round(clamp(ms,total()-1));
      if(url && video.readyState) video.currentTime=pos/1000;
      stopNodes(); d.setCursorMs(pos); draw();
    }
    function tick(time) {
      if(!running) return;
      const s=selected(), here=video.currentTime*1000;
      const until=s?s.start_ms+s.duration_ms:loop?end:total();
      if(here>=until || video.ended) {
        if(!loop) { stop('Fine ascolto'); seek(s?s.start_ms:0); return; }
        seek(s?s.start_ms:start);
        if(video.paused) video.play().catch(()=>stop('Premi Riproduci per ripartire.'));
      } else if(!video.seeking && time-last>55) {
        last=time; pos=Math.round(here); d.setCursorMs(pos); draw();
        if(Math.abs(audio.currentTime-video.currentTime-origin)>.085 && video.readyState>=3) schedule();
      }
      frame=requestAnimationFrame(tick);
    }
    async function fetchPart(extra, signal) {
      const res=await fetch('/api/library/sound-monitor',{method:'POST',signal,
        headers:{'Content-Type':'application/json','X-Pausio-Client':'studio'},
        body:JSON.stringify({session:d.session,variant:d.variant,revision:d.project.revision,...extra})});
      if(!res.ok) throw Error('Monitor non disponibile. Controlla revisione, media e lavori in corso.');
      return res;
    }
    async function begin(id=null) {
      if(d.busy) return;
      stop(); catalog?.pause();
      const seq=generation;
      request=new AbortController();
      const signal=request.signal;
      single=id; preparing=true; play.textContent='Annulla';
      try {
        audio ||= new AudioContext({sampleRate:24000});
        await audio.resume();
        if(seq!==generation) return;
        if(!url) {
          status.textContent='Preparo il video con il parlato…';
          const blob=await (await fetchPart({},signal)).blob();
          if(seq!==generation) return;
          video.src=url=URL.createObjectURL(blob);
        }
        for(const c of clips) {
          if(buffers.has(c.asset_sha256) || (id && id!==c.id)) continue;
          status.textContent='Carico le tracce audio…';
          const bytes=await (await fetchPart({clip_id:c.id},signal)).arrayBuffer();
          if(seq!==generation) return;
          const used=[...buffers.values()].reduce((v,b)=>v+b.length*b.numberOfChannels*4,0);
          if(id && used+bytes.byteLength*2>256*1024*1024) buffers.clear();
          else if(used+bytes.byteLength*2>256*1024*1024) throw Error('Mix troppo grande. Ascolta una clip per volta.');
          const buf=await audio.decodeAudioData(bytes);
          if(seq!==generation) return;
          buffers.set(c.asset_sha256,buf);
        }
        draw(true);
        const s=selected();
        pos=s?s.start_ms:loop&&(pos<start||pos>=end)?start:pos;
        video.currentTime=pos/1000; gains();
        running=true; preparing=false;
        await video.play();
        if(seq!==generation) return;
        schedule(); play.textContent='Ⅱ Pausa';
        status.textContent=id?'Ascolto clip isolata':'Monitor in riproduzione';
        frame=requestAnimationFrame(tick);
      } catch(err) {
        if(seq===generation) stop(err.message || 'Riproduzione non disponibile.');
      }
    }
    play.onclick=()=> running||preparing ? stop() : begin();
    el('single').onclick=()=>begin(el('which').value);
    el('which').onchange=()=>{
      if (!d.onSelectClip(el('which').value)) el('which').value=d.editingId;
    };
    el('loop').onclick=()=>{loop=!loop; range(); if(loop&&(pos<start||pos>=end)) seek(start);};
    el('a').onclick=()=>{if(pos+100<=end) start=pos; range();};
    el('b').onclick=()=>{if(pos>=start+100) end=pos; range();};
    canvas.onclick=e=>seek(e.offsetX/canvas.clientWidth*total());
    video.onplaying=video.onseeked=schedule;
    video.onpause=()=>{if(running && !video.ended && video.paused) stop();};
    video.onwaiting=video.onseeking=stopNodes;
    video.onerror=()=>{if(url) { URL.revokeObjectURL(url); url=null; stop('Video non leggibile. Riprova.'); }};
    catalog?.addEventListener('play',()=>stop(),opts);
    document.addEventListener('visibilitychange',()=>{if(document.hidden) stop();},opts);
    document.addEventListener('keydown',e=>{
      if(e.defaultPrevented||e.code!=='Space'||e.repeat||e.altKey||e.ctrlKey||e.metaKey||
         e.target.closest('input,textarea,select,button,[contenteditable=true]')) return;
      e.preventDefault(); play.click();
    },opts);
    for(const [bus,label] of Object.entries({voice:'Parlato',music:'Musica',riser:'Riser',sfx:'SFX',voiceover:'Voiceover'})){
      const row=document.createElement('div'); row.className='pm-row';
      const name=document.createElement('span'); name.textContent=label; row.append(name);
      for(const [set,title] of [[solo,'Solo'],[muted,'Muto']]){
        const btn=document.createElement('button'); btn.className='btn btn-sm btn-outline';
        btn.textContent=title; btn.setAttribute('aria-label',title+' '+label);
        btn.setAttribute('aria-pressed','false');
        btn.onclick=()=>{if(set.has(bus))set.delete(bus);else set.add(bus);
          btn.setAttribute('aria-pressed',String(set.has(bus))); gains();};
        row.append(btn);
      }
      el('lanes').append(row);
    }
    const observer=new MutationObserver(()=>{if(!host.isConnected && active?.host===host){active.destroy();active=null;}});
    observer.observe(document.body,{subtree:true,childList:true});
    function release() {
      stop(); buffers.clear(); wave=null;
      if(url) URL.revokeObjectURL(url);
      url=null; video.removeAttribute('src'); video.load();
    }
    return {host,destroy(){observer.disconnect(); life.abort(); release(); audio?.close();},
      update(next){
        const project=next.project;
        const fingerprint=JSON.stringify([next.session,next.variant,project.monitor_key||project.revision]);
        const reset=key!==fingerprint, changed=reset||revision!==project.revision;
        if(reset){release();key=fingerprint;start=0;end=project.duration_ms;range();}
        if(changed) {
          const warning=el('warning');
          warning.hidden=!project.audio_mix?.voice_muted;
          warning.textContent=warning.hidden?'':'Audio originale in muto. Il parlato potrebbe essere su una traccia importata. Controlla con Solo clip prima di silenziare gli SFX.';
          stop('Premi Play o Spazio per ascoltare la revisione '+project.revision+'.');
          revision=project.revision;
          for(const sha of buffers.keys()) if(!project.audio_clips?.some(c=>c.asset_sha256===sha)) buffers.delete(sha);
        }
        const edited=next.editDraft!==d?.editDraft||next.editingId!==d?.editingId;
        const labelsChanged=next.bySha!==d?.bySha;
        if(single && next.editingId!==single) stop();
        d=next;
        if(changed||edited){
          const prior=clips;
          clips=d.clips.map(c=>c.id===d.editingId && d.editDraft ? {...c,...d.editDraft}:c);
          clips=clips.filter(c=>c.duration_ms>0 && c.start_ms>=0 && c.start_ms<total() &&
            (c.source_start_ms??0)>=0 && (c.fade_in_ms||0)>=0 && (c.fade_out_ms||0)>=0 &&
            (c.fade_in_ms||0)+(c.fade_out_ms||0)<=c.duration_ms);
          const gainOnly=!changed && prior.length===clips.length && clips.every((c,i)=>
            ['id','start_ms','source_start_ms','duration_ms','fade_in_ms','fade_out_ms'].every(k=>(c[k]??0)===(prior[i][k]??0)));
          if(running) { if(gainOnly) gains(); else schedule(); }
          if(!gainOnly) draw(true);
        }
        if(next.busy && (running||preparing)) stop('Salvataggio…');
        if(next.cursorMs!==pos || changed) seek(next.cursorMs);
        play.disabled=next.busy;
        const menu=el('which');
        if(changed || labelsChanged) {
          menu.replaceChildren(...d.clips.map((c,i)=>{
            const info=d.bySha.get(c.asset_sha256);
            const name=info?.name || (/^[0-9a-f]{20,}(\.[a-z0-9]+)?$/i.test(c.filename||'')
              ? '' : c.filename);
            return new Option([i+1, lane(c).toUpperCase(), name, seconds(c.start_ms)+' s']
              .filter(Boolean).join(' · '),c.id);
          }));
          if(project.approved) status.textContent='Montaggio confermato · solo ascolto';
        }
        if(changed || labelsChanged || edited) menu.value=d.editingId || '';
        menu.disabled=next.busy||!d.clips.length;
        el('single').disabled=next.busy||!clips.some(c=>c.id===d.editingId);
      }
    };
  }
})();
