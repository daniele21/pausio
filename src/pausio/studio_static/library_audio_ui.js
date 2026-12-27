'use strict';
/* Multi-take inspector. Only the server command tape owns saved settings.
   No WebAudio simulation: the assembly preview contains actual FFmpeg audio. */
function createLibraryAudioUI({command,element,button,report}) {
  const $ = id => document.getElementById(id);
  const fields = ['master-enabled','master-level','master-lufs','master-peak','master-denoise','master-voice-profile'];
  let key = null;
  const metric = (v,unit) => v===null||v===undefined?'—':`${v} ${unit}`;
  function options(config){
    $('master-enabled').checked=config.enabled;
    $('master-level').checked=config.level_clips;
    $('master-lufs').value=config.target_lufs;
    // Accept imported valid integer-tenth targets as well as common presets.
    const select=$('master-peak'), val=String(config.true_peak_tenths);
    if(!Array.from(select.options).some(o=>o.value===val))select.add(new Option(String(config.true_peak_tenths/10),val));
    select.value=val;
    $('master-denoise').value=config.denoise;
    $('master-voice-profile').value=config.voice_profile??'off';
  }
  $('master-config').addEventListener('submit',e=>{
    e.preventDefault();
    const lufs=$('master-lufs');
    if(lufs.value===''||!lufs.checkValidity()){
      report('Scegli un loudness intero tra −24 e −12 LUFS.',true);return;
    }
    command('audio.master.configure',{enabled:$('master-enabled').checked,
      level_clips:$('master-level').checked,denoise:$('master-denoise').value,
      voice_profile:$('master-voice-profile').value,
      target_lufs:Number(lufs.value),true_peak_tenths:Number($('master-peak').value)});
  });
  function gainControl(clip,busy){
    const row=element('div','library-clip-gain library-inline');
    const label=element('label','','Gain clip (dB)'),input=element('input');
    input.type='number';input.min='-18';input.max='12';input.step='1';
    input.value=clip.gain_db??0;input.disabled=busy;
    label.append(input);
    row.append(label,button('Salva gain',()=>{
      if(input.value===''||!input.checkValidity()){
        report('Il gain deve essere un intero tra −18 e +12 dB.',true);return;
      }
      command('clip.audio.gain',{clip_id:clip.clip_id,gain_db:Number(input.value)});
    },busy));
    return row;
  }
  function reportCard(title,r,project){
    const card=element('article','library-observation-card');
    card.append(element('h3','',title));
    if(r.output===null){
      card.append(element('p','muted','Nessuna traccia audio nel montaggio.'));
      return card;
    }
    const stats=element('dl','library-metrics'), measured=r.output;
    function line(label,value){stats.append(element('dt','muted',label),element('dd','',value));}
    if(r.baseline){
      line('Mix sorgente (prima)',metric(r.baseline.integrated_lufs,'LUFS'));
      line('Picco sorgente (prima)',metric(r.baseline.true_peak_dbtp,'dBTP'));
    }
    if(r.pre_master){
      line('Mix dopo gain, prima del master',metric(r.pre_master.integrated_lufs,'LUFS'));
      line('Picco prima del master',metric(r.pre_master.true_peak_dbtp,'dBTP'));
    }
    line('Loudness AAC decodificato',metric(measured.integrated_lufs,'LUFS'));
    line('Picco AAC decodificato',metric(measured.true_peak_dbtp,'dBTP'));
    line('Escursione loudness',metric(measured.loudness_range_lu,'LU'));
    card.append(stats);
    const status={met:'Target raggiunto (±1 LU, picco entro soglia)', 'outside-target':'Target non raggiunto',unmeasurable:'Segnale non misurabile','not-requested':'Mastering non richiesto'}[r.target_status]||'Verifica risultato';
    card.append(element('p',r.target_status==='met'?'library-master-ok':r.target_status==='not-requested'?'muted':'library-qc-warning',status));
    for(const w of r.warnings||[])card.append(element('p','library-qc-warning',w));
    if(r.clips?.some(c=>c.applied_gain_db!==0||c.measured_lufs!==null)){
      const list=element('details'),summary=element('summary','','Gain applicato per clip');
      list.append(summary);
      for(const row of r.clips){
        const index=project.clips.findIndex(c=>c.clip_id===row.clip_id);
        if(index<0)continue;
        const clip=project.clips[index];
        const reason={'too-short':'Clip troppo breve','low-signal':'Livello non affidabile',bounded:'Correzione limitata','no-audio':'Senza audio'}[row.status];
        const value=`${index+1}. ${clip.source.filename} · ${metric(row.applied_gain_db,'dB')} (auto ${metric(row.auto_gain_db,'dB')}, manuale ${metric(row.manual_gain_db,'dB')})`;
        list.append(element('p','muted',reason?value+' · '+reason:value));
      }
      card.append(list);
    }
    return card;
  }
  function draw(project,busy,scope){
    $('library-master').hidden=!project;
    if(!project){key=null;return;}
    const current=scope+':'+project.revision;
    if(key!==current){options(project.audio_master);key=current;}
    for(const id of fields)$(id).disabled=busy;
    $('master-save').disabled=busy;
    $('master-state').textContent=project.audio_master.enabled?'Attivo':'Disattivato';
    const list=$('master-reports');list.replaceChildren();
    if(project.preview_audio)list.append(reportCard('Anteprima · misurata',project.preview_audio,project));
    if(project.export_audio)list.append(reportCard('Export · misurato',project.export_audio,project));
    $('master-empty').hidden=!!(project.preview_audio||project.export_audio);
  }
  return {draw,gainControl};
}
