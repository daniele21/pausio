'use strict';
/* Catalog-driven UI; scene commands and FFmpeg composition are shared with MCP. */
function createLibrarySceneUI({command,element,button,report,seconds,scope}){
  const $=id=>document.getElementById(id);
  const fields=$('montage-scene-fields'), select=$('montage-scene-type'), form=$('montage-scene-form');
  let project, editing=null, key='', catalogKey='';
  const template=()=>project?.scene_catalog?.find(t=>t.id===select.value);
  function renderFields(content={}){
    const t=template();fields.replaceChildren();if(!t)return;
    for(const f of t.fields){
      const label=element('label','',f.label), input=element(f.type==='textarea'?'textarea':'input');
      input.dataset.sceneField=f.key;input.required=f.required!==false;
      if(f.type==='integer'){input.type='number';input.min=f.minimum;input.max=f.maximum;input.step='1';}
      else {input.maxLength=f.max_length;if(f.type==='textarea')input.rows=4;}
      input.value=content[f.key]??f.default;label.append(input);fields.append(label);
    }
    $('montage-scene-duration').min=t.min_duration_ms/1000;
    $('montage-scene-duration').max=t.max_duration_ms/1000;
    $('montage-scene-duration').value=Math.min(t.recommended_duration_ms,project.duration_ms)/1000;
  }
  function reset(){
    editing=null;$('montage-scene-save').textContent='Aggiungi scena';$('montage-scene-cancel').hidden=true;
    $('montage-scene-start').value='0';renderFields();
  }
  select.addEventListener('change',()=>renderFields());
  $('montage-scene-cancel').addEventListener('click',reset);
  form.addEventListener('submit',e=>{
    e.preventDefault();const t=template();if(!t||!form.reportValidity())return;
    const content=Object.fromEntries(t.fields.flatMap(f=>{const value=fields.querySelector('[data-scene-field="'+f.key+'"]').value.trim();return !value&&f.required===false?[]:[[f.key,f.type==='integer'?Number(value):value]];}));
    const scene={id:editing||crypto.randomUUID().replaceAll('-',''),template:t.id,
      start_ms:Math.round(Number($('montage-scene-start').value)*1000),duration_ms:Math.round(Number($('montage-scene-duration').value)*1000),
      accent:$('montage-scene-accent').value,content};
    if(scene.start_ms+scene.duration_ms>project.duration_ms){report('La scena deve rientrare nella durata del montaggio.',true);return;}
    command('scene.template.'+(editing?'update':'add'),{scene});
  });
  function draw(p,busy){
    project=p;const area=$('montage-scenes');area.hidden=!p?.clips.length;if(!p?.clips.length)return;
    const next=JSON.stringify(scope());
    const formats=p.scene_catalog||[], ckey=formats.map(t=>t.id).join(',');
    if(ckey!==catalogKey||next!==key){
      const kit=document.createElement('optgroup');
      kit.label='Brand Kit · Moltisanti Avorio';
      select.replaceChildren();
      for(const t of formats){
        const group=t.id.startsWith('avorio_')?kit:select;
        group.append(new Option(t.label,t.id));
      }
      if(kit.children.length)select.append(kit);
      catalogKey=ckey;key=next;reset();
    }
    if(editing&&!p.scene_templates.some(s=>s.id===editing))reset();
    $('montage-scene-start').max=p.duration_ms/1000;
    form.querySelectorAll('input,select,textarea,button').forEach(n=>n.disabled=busy);
    $('montage-scene-count').textContent=p.scene_templates.length+' scene';
    const list=$('montage-scene-list');list.replaceChildren();
    for(const scene of p.scene_templates){
      const row=element('div','library-observation-row'), t=formats.find(f=>f.id===scene.template);
      row.append(element('span','library-chip',seconds(scene.start_ms)+'–'+seconds(scene.start_ms+scene.duration_ms)+' s'),
        element('span','',t?.label||scene.template),
        button('Modifica scena',()=>{editing=scene.id;select.value=scene.template;renderFields(scene.content);
          $('montage-scene-start').value=seconds(scene.start_ms);$('montage-scene-duration').value=seconds(scene.duration_ms);
          $('montage-scene-accent').value=scene.accent;$('montage-scene-save').textContent='Salva scena';$('montage-scene-cancel').hidden=false;},busy),
        button('Rimuovi scena',()=>command('scene.template.remove',{scene_id:scene.id}),busy));list.append(row);
    }
  }
  return {draw};
}
