'use strict';
// Local UI and MCP emit the same bounded canonical edit instructions.
function createLibraryCompositionUI({command,element,button,report,perform,scope,apiURL,post}) {
  const $ = id => document.getElementById(id);
  const number = (name,val,min,max,step=1) => {
    const field=element('input'); Object.assign(field,{type:'number',value:val,min,max,step,required:true});
    const label=element('label','',name);label.append(field);return [label,field];
  };
  const dropdown=(name,values,value) => {
    const field=element('select'); for(const [id,title] of values)field.add(new Option(title,id));
    field.value=value;const label=element('label','',name);label.append(field);return [label,field];
  };
  const text=(name,val,type='text')=>{const field=element('input');field.type=type;field.value=val;field.required=true;field.maxLength=100;const label=element('label','',name);label.append(field);return [label,field];};
  const check=(name,val)=>{const field=element('input');field.type='checkbox';field.checked=val;const label=element('label','library-check');label.append(field,document.createTextNode(name));return [label,field];};
  const uuid=()=>crypto.randomUUID().replaceAll('-','');
  let key='',catalog=[];
  const seconds=ms=>ms/1000;
  const roles={music:'Musica',riser:'Riser',sfx:'Effetto sonoro',voiceover:'Voiceover',image:'Immagine PIP',video:'Video B-roll'};
  const audioBuses=['music','riser','sfx','voiceover'];
  function submit(form,title,callback){
    const b=element('button','button button-outline',title);b.type='submit';form.append(b);
    form.addEventListener('submit',e=>{e.preventDefault();try{callback();}catch(err){report(err.message,true);}});
  }
  function sectionForm(title){const form=element('form','library-master-form library-panel');form.append(element('h3','',title));return form;}
  function addFields(form,...fields){for(const [label] of fields)form.append(label);return fields.map(([,input])=>input);}
  function mixer(p) {
    const form=sectionForm('Mixer voce / asset');
    const m=p.audio_mix;
    const [voice,vm,fx,fm]=addFields(form,number('Voce (dB)',m.voice_gain_db,-36,12),check('Silenzia voce',m.voice_muted),number('Asset audio (dB)',m.fx_gain_db,-36,12),check('Silenzia asset',m.fx_muted));
    const buses={};
    for(const bus of audioBuses){
      const [gain,mute]=addFields(form,number(roles[bus]+' (dB)',m.buses?.[bus]?.gain_db??0,-36,12),check('Silenzia '+roles[bus],m.buses?.[bus]?.muted??false));buses[bus]=[gain,mute];
    }
    const [enabled]=addFields(form,check('Mix intelligente',!!m.smart_mix));
    const smart={}, advanced=element('fieldset');
    advanced.append(element('legend','','Intervento del mixer'));
    const toggle=()=>{advanced.disabled=advanced.hidden=!enabled.checked;};
    enabled.addEventListener('change',toggle);toggle();form.append(advanced);
    for(const [key,title,initial,min,max] of [
      ['music_duck_db','Musica durante il parlato (dB)',9,0,24],
      ['effect_duck_db','Effetti durante il parlato (dB)',3,0,18],
      ['accent_duck_db','Musica sotto gli accenti (dB)',4,0,12],
      ['threshold_db','Soglia (dB)',-34,-55,-12],
      ['attack_ms','Attacco (ms)',15,1,200],
      ['release_ms','Rilascio (ms)',350,50,2000],
      ['level_match_db','Compensazione effetti brand (dB)',4,0,8],
      ['ceiling_db','Limite picco (dBFS)',-2,-9,-1]
    ]) [smart[key]]=addFields(advanced,number(title,m.smart_mix?.[key]??initial,min,max));
    submit(form,'Salva mixer',()=>command('audio.mixer.configure',{...(enabled.checked?{smart_mix:Object.fromEntries(Object.entries(smart).map(([k,v])=>[k,+v.value]))}:{}),voice_gain_db:+voice.value,voice_muted:vm.checked,fx_gain_db:+fx.value,fx_muted:fm.checked,buses:Object.fromEntries(Object.entries(buses).map(([bus,[gain,mute]])=>[bus,{gain_db:+gain.value,muted:mute.checked}]))}));
    return form;
  }
  function itemForm(asset,item,p){
    const image=asset.role==='image',video=asset.role==='video',voiceover=asset.role==='voiceover', type=image?'image.overlay':video?'video.overlay':'audio';
    const form=sectionForm(roles[asset.role]+' · '+asset.label);
    const start=item?.start_ms??0, duration=item?.duration_ms??Math.min(p.duration_ms,image?2000:video?Math.min(2000,asset.duration_ms):asset.duration_ms);
    const [at,len]=addFields(form,number('Inizio nel montaggio (s)',seconds(start),0,seconds(p.duration_ms),.001),number('Durata (s)',seconds(duration),image||video ? 0.4 : 0.001,Math.min(seconds(p.duration_ms),image?12:video?Math.min(12,seconds(asset.duration_ms)):seconds(asset.duration_ms)),.001));
    let vals,muteCamera=null;
    if(image||video) vals=addFields(form,number('Posizione X (%)',item?.x_pct??50,0,100),number('Posizione Y (%)',item?.y_pct??15,0,100),number('Larghezza (%)',item?.width_pct??45,20,70));
    else vals=addFields(form,number('Gain (dB)',item?.gain_db??(voiceover?0:asset.role==='music'?-24:-12),-36,12),
      dropdown('Bus',[['fx','Asset audio (generico)'],...audioBuses.map(k=>[k,roles[k]])],item?(item.bus??'fx'):asset.role),
      number('Offset sorgente (s)',seconds(item?.source_start_ms??0),0,seconds(asset.duration_ms),.001),
      number('Fade in (s)',seconds(item?.fade_in_ms??0),0,seconds(asset.duration_ms),.001),
      number('Fade out (s)',seconds(item?.fade_out_ms??0),0,seconds(asset.duration_ms),.001));
    if(voiceover&&!item)[muteCamera]=addFields(form,check('Silenzia audio originale della camera',false));
    if(video)vals.push(...addFields(form,number('Offset video sorgente (s)',seconds(item?.source_start_ms??0),0,seconds(asset.duration_ms),.001),check('Schermo intero',item?.full_frame??false)));
    submit(form,item?'Salva posizione':'Aggiungi alla timeline',()=>{
      const placement={id:item?.id??uuid(),asset_sha256:asset.sha256,filename:asset.filename,start_ms:Math.round(+at.value*1000),duration_ms:Math.round(+len.value*1000)};
      if(image)command(type+(item?'.update':'.add'),{image:{...placement,x_pct:+vals[0].value,y_pct:+vals[1].value,width_pct:+vals[2].value}});
      else if(video)command(type+(item?'.update':'.add'),{video:{...placement,x_pct:+vals[0].value,y_pct:+vals[1].value,width_pct:+vals[2].value,source_start_ms:Math.round(+vals[3].value*1000),full_frame:vals[4].checked}});
      else {
        const config={gain_db:+vals[0].value,bus:vals[1].value,source_start_ms:Math.round(+vals[2].value*1000),fade_in_ms:Math.round(+vals[3].value*1000),fade_out_ms:Math.round(+vals[4].value*1000)};
        if(item)command('audio.update',{clip_id:item.id,start_ms:placement.start_ms,duration_ms:placement.duration_ms,...config});
        else if(muteCamera?.checked){
          const m=p.audio_mix;
          const mixerPayload={voice_gain_db:m.voice_gain_db,voice_muted:true,fx_gain_db:m.fx_gain_db,fx_muted:m.fx_muted};
          if(m.buses)mixerPayload.buses=m.buses;
          if(m.smart_mix)mixerPayload.smart_mix=m.smart_mix;
          perform(()=>post('command-batch',{...scope(),revision:p.revision,commands:[
            {type:'audio.add',payload:{clip:{...placement,...config,muted:false}}},
            {type:'audio.mixer.configure',payload:mixerPayload}
          ]}),'Voiceover aggiunto e audio camera silenziato.');
        }
        else command('audio.add',{clip:{...placement,...config,muted:false}});
      }
    });
    if(item){
      if(!image&&!video)form.append(button(item.muted?'Riattiva traccia':'Silenzia traccia',()=>command('audio.clip.mix',{clip_id:item.id,gain_db:item.gain_db,muted:!item.muted})));
      form.append(button('Rimuovi dalla timeline',()=>command(type+'.remove',image?{image_id:item.id}:video?{video_id:item.id}:{clip_id:item.id})));
    }
    return form;
  }
  function graphicForm(p,item){
    const form=sectionForm(item?'Modifica grafica':'Aggiungi grafica sulla clip');
    const initial=p.clips.find(c=>c.clip_id===item?.segment_id)||p.clips[0];
    const [clip,txt,kind,animation,start,end,x,y,size,color]=addFields(form,
      dropdown('Clip sorgente',p.clips.map((c,i)=>[c.clip_id,`${i+1} · ${c.source.filename}`]),initial.clip_id),
      text('Testo',item?.text??''),dropdown('Stile',[['headline','Titolo'],['stat','Dato'],['code','Codice'],['tip','Suggerimento']],item?.kind??'headline'),
      dropdown('Animazione',[['fade','Dissolvenza'],['pop','Pop'],['slide','Scorrimento']],item?.animation??'fade'),
      number('Inizio sorgente (s)',seconds(item?.start_ms??initial.start_ms),0,60000,.001),
      number('Fine sorgente (s)',seconds(item?.end_ms??Math.min(initial.start_ms+2000,initial.end_ms)),0,60000,.001),
      number('X (%)',item?.x_pct??50,15,85),number('Y (%)',item?.y_pct??20,8,62),number('Font',item?.font_size??64,36,104),text('Colore',item?.color??'#FFFFFF','color'));
    clip.addEventListener('change',()=>{const c=p.clips.find(c=>c.clip_id===clip.value);start.value=seconds(c.start_ms);end.value=seconds(Math.min(c.start_ms+2000,c.end_ms));});
    submit(form,item?'Salva grafica':'Aggiungi grafica',()=>command('graphic.overlay.'+(item?'update':'add'),{graphic:{id:item?.id??uuid(),segment_id:clip.value,start_ms:Math.round(+start.value*1000),end_ms:Math.round(+end.value*1000),text:txt.value.trim(),kind:kind.value,animation:animation.value,x_pct:+x.value,y_pct:+y.value,font_size:+size.value,color:color.value.toUpperCase()}}));
    if(item)form.append(button('Rimuovi grafica',()=>command('graphic.overlay.remove',{graphic_id:item.id})));
    return form;
  }
  $('composition-upload').addEventListener('submit',e=>{e.preventDefault();const file=$('composition-file').files[0],role=$('composition-role').value;if(!file)return;perform(async()=>{
    const r=await fetch(apiURL('composition-upload'),{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Pausio-Client':'studio','X-Pausio-Session':scope().session,'X-Filename':encodeURIComponent(file.name),'X-Pausio-Role':role},body:file});
    const value=await r.json();if(!r.ok)throw Error(value.error||'Importazione non riuscita.');$('composition-file').value='';
  },'Asset importato localmente.');});
  let hfKey='',hfCatalog=null,hfProject=null,hfSpec=null,hfInputs={},hfBeats={};
  function hfFields() {
    const target=$('hyperframes-fields');target.replaceChildren();hfInputs={};hfBeats={};
    hfSpec=hfCatalog?.templates.find(t=>t.id===$('hyperframes-template').value);
    if(!hfSpec)return;
    const duration=$('hyperframes-duration');duration.min=seconds(hfSpec.min_duration_ms);duration.max=seconds(hfSpec.max_duration_ms);duration.step=hfSpec.role==="video"?"0.1":"0.001";
    duration.value=seconds(Math.max(hfSpec.min_duration_ms, Math.min(4500,hfSpec.max_duration_ms)));
    for(const f of hfSpec.fields){
      const input=element('input');Object.assign(input,{type:'text',required:true,maxLength:f.max_length,placeholder:f.placeholder});
      const label=element('label','',f.label);label.append(input);target.append(label);hfInputs[f.name]=input;
    }
    const names={expression_ms:'Entrata operazione (s)',result_ms:'Entrata esito (s)',second_ms:'Entrata secondo approccio (s)',step2_ms:'Entrata passaggio 2 (s)',step3_ms:'Entrata passaggio 3 (s)'};
    for(const k of hfSpec.beats){
      const [label,input]=number(names[k],k==='second_ms'?1.4:(k==='expression_ms'||k==='step2_ms')?0.7:1.8,.28,Math.max(.28,+duration.value-2.3),.001);
      target.append(label);hfBeats[k]=input;
    }
  }
  $('hyperframes-template').addEventListener('change',hfFields);
  $('hyperframes-duration').addEventListener('input',()=>{for(const input of Object.values(hfBeats))input.max=Math.max(.28,+$('hyperframes-duration').value-2.3);});
  $('hyperframes-form').addEventListener('submit',e=>{
    e.preventDefault();if(!hfSpec||!hfProject||!hfCatalog.runtime.available)return;
    const recipe={recipe_version:hfCatalog.recipe_version,template:hfSpec.id,theme:$('hyperframes-theme').value,
      duration_ms:Math.round(+$('hyperframes-duration').value*1000),
      values:Object.fromEntries(Object.entries(hfInputs).map(([k,input])=>[k,input.value.trim()]))};
    if(Object.keys(hfBeats).length)recipe.beats=Object.fromEntries(Object.entries(hfBeats).map(([k,input])=>[k,Math.round(+input.value*1000)]));
    perform(()=>post('job',{...scope(),revision:hfProject.revision,kind:'hyperframes',start_ms:Math.round(+$('hyperframes-start').value*1000),recipe}),'Generazione HyperFrames avviata.');
  });
  function drawHyperFrames(p,busy,scopeKey,job){
    hfProject=p;hfCatalog=p?.hyperframes;
    $('hyperframes-options').hidden=!hfCatalog;
    if(!hfCatalog)return;
    const next=scopeKey+':'+hfCatalog.recipe_version;
    if(hfKey!==next){
      hfKey=next;$('hyperframes-template').replaceChildren(...hfCatalog.templates.map(t=>new Option(t.label,t.id)));
      hfFields();
    }
    $('hyperframes-start').max=seconds(p.duration_ms);
    $('hyperframes-status').textContent=hfCatalog.runtime.available?'Genera un asset locale, poi aggiungilo alla timeline.':hfCatalog.runtime.reason;
    for(const f of $('hyperframes-form').querySelectorAll('input,select,button'))f.disabled=busy||!hfCatalog.runtime.available||p.approved||!p.clips.length;
    const target=$('hyperframes-result'),r=job?.hyperframes;
    target.replaceChildren();
    if(r&&job.status==='done'&&r.session===scope().session&&r.variant===scope().variant&&r.revision===p.revision){
      target.append(element('p','','Asset generato: '+hfCatalog.templates.find(t=>t.id===r.template)?.label));
      const b=button('Aggiungi alla timeline',()=>command(r.command.type,r.command.payload));b.disabled=busy||p.approved;target.append(b);
    }
  }
  function draw(p,assets,busy,scopeKey,job){
    $('composition-options').hidden=!p; if(!p){key='';hfKey='';return;}
    catalog=assets||[];
    const next=scopeKey+':'+p.revision+':'+catalog.map(a=>a.sha256).join(',');
    const target=$('composition-controls');if(key!==next){
      key=next;target.replaceChildren(mixer(p));
      if(p.clips.length){
        // One editor, even with a large shared brand catalogue.
        if (catalog.length > 12 || catalog.some(a=>a.brand_sound_id)) {
          const [label,select]=dropdown('Asset disponibili',catalog.map(a=>[a.sha256,roles[a.role]+' · '+a.label]),catalog[0].sha256);
          const editor=element('div');
          const show=()=>editor.replaceChildren(itemForm(catalog.find(a=>a.sha256===select.value),null,p));
          select.addEventListener('change',show);
          show();
          target.append(label,editor);
        } else {
          for(const a of catalog)target.append(itemForm(a,null,p));
        }
        for(const item of [...p.audio_clips,...p.image_overlays,...(p.video_overlays||[])]){const a=catalog.find(a=>a.sha256===item.asset_sha256);if(a)target.append(itemForm(a,item,p));}
        target.append(graphicForm(p,null));for(const g of p.graphic_overlays)target.append(graphicForm(p,g));
      }
    }
    for(const field of $('composition-options').querySelectorAll('input,select,button'))field.disabled=busy;
    drawHyperFrames(p,busy,scopeKey,job);
  }
  return {draw};
}

