'use strict';
// The UI keeps only a disposable proposal, scoped to the exact input revision.
function createLibraryProductionUI({element,button,post,scope,perform,resetAssembly}) {
  const panel = document.getElementById('production-panel');
  const drawer = document.getElementById('production-options');
  const format = value => JSON.stringify(value,null,2);
  let current = '', fieldset;
  function build(key,revision,assets) {
    const form = element('fieldset','library-ed-fieldset');
    const status = element('p','muted');
    status.setAttribute('role','status');
    const output = element('textarea');
    output.readOnly = true;
    output.rows = 7;
    output.setAttribute('aria-label','Dettagli della verifica');
    output.hidden = true;
    const field = (parent,text,tag='input') => {
      const label = element('label','library-field'), input = element(tag);
      input.setAttribute('aria-label',text);
      label.append(element('span','',text),input);
      parent.append(label);
      return input;
    };
    const group = title => {
      const details = element('details','library-drawer');
      details.append(element('summary','',title));
      form.append(details);
      return details;
    };
    const row = parent => {
      const box = element('div','library-master-form');
      parent.append(box);
      return box;
    };
    let commands = [], saved = [], generatedMap = '';
    function request(action,payload,success) {
      if (key !== current) return;
      const snapshot = {...scope(),revision,action};
      return perform(async () => {
        try {
          const result = await post('production',{...snapshot,data:payload()});
          if (current === key) success(result);
        } catch (error) {
          if (current === key) status.textContent = error.message;
          throw error;
        }
      });
    }
    function show(message,result) {
      status.textContent = message;
      output.hidden = !result;
      output.value = result ? format(result) : '';
    }
    const bar = row(form);
    const preset = field(bar,'Formato','select');
    const defaults = [['insight','AI Insight'],['demo','AI Demo'],['signal','AI Signal']];
    const advanced = group('Stili salvati e acquisizione');
    const id = field(advanced,'Identificativo dello stile');
    id.placeholder = 'es. insight-personale';
    const editor = field(advanced,'Configurazione dello stile (JSON)','textarea');
    editor.rows = 6;
    const selectStyle = () => {
      if (beats.value === generatedMap) { beats.value = ''; renderBeats(); }
      const entry = saved.find(s => 'saved:'+s.id === preset.value);
      id.value = entry?.id || '';
      editor.value = entry ? format(entry.style) : '';
      invalidate();
    };
    function populate(styles,value) {
      saved = styles;
      preset.replaceChildren(...defaults.map(([v,t]) => new Option(t,v)),
        ...saved.map(s => new Option(s.id+' · v'+s.version,'saved:'+s.id)));
      preset.value = value;
      if (!preset.value) preset.selectedIndex = 0;
      selectStyle();
    }
    const style = () => editor.value.trim() ? JSON.parse(editor.value) : preset.value;
    bar.append(button('Carica stili',() => request('get',()=>({}),result => {
      populate(result.styles,preset.value);
      show('Stili aggiornati.');
    })));
    advanced.append(element('p','muted','Acquisisci legge il montaggio senza modificarlo. Salva crea una versione riutilizzabile.'),
      button('Acquisisci stile',() => request('capture',()=>({}),result => {
        invalidate();
        editor.value = format(result.style);
        id.value = '';
        show('Stile acquisito dalla revisione '+revision+'.',result.observed);
      })),
      button('Salva stile',() => request('save',() => ({
        id:id.value.trim(), style:JSON.parse(editor.value),
        version:saved.find(s=>s.id===id.value.trim())?.version ?? 0
      }),result => {
        invalidate();
        show('Stile salvato. Ricarica gli stili per recuperare la nuova versione.',result);
      })));
    preset.addEventListener('change',selectStyle);
    const narrative = group('Mappa narrativa e suoni');
    const moments = element('div');
    const technical = element('details','library-drawer');
    technical.append(element('summary','','Dati avanzati della mappa'));
    const beats = field(technical,'Momenti in millisecondi sul montaggio (JSON)','textarea');
    beats.rows = 4;
    const roles = {hook:'Apertura',context:'Contesto',reveal:'Rivelazione',explain:'Spiegazione',
      implication:'Implicazione',takeaway:'Conclusione',outro:'Firma'};
    const soundOptions = {'':'Automatico',none:'Nessuno',riser:'Riser',impact:'Accento',outro:'Sigla'};
    function parseMap() {
      const entries = beats.value.trim() ? JSON.parse(beats.value) : [];
      if (!Array.isArray(entries) || entries.length > 24 ||
          entries.some(entry=>!entry || typeof entry !== 'object' || Array.isArray(entry))) {
        throw Error('Usa un elenco con massimo 24 momenti.');
      }
      return entries;
    }
    function renderBeats() {
      moments.replaceChildren();
      let entries;
      try { entries = parseMap(); }
      catch (err) { status.textContent = err.message; return; }
      function update(redraw=false) {
        beats.value = entries.length ? format(entries) : '';
        invalidate();
        if (redraw) renderBeats();
      }
      entries.forEach((entry,index)=>{
        const controls = row(moments);
        const choose = (label,key,options) => {
          const select = field(controls,label,'select');
          for (const [value,text] of Object.entries(options)) select.add(new Option(text,value));
          select.value = String(entry[key] ?? '');
          select.addEventListener('change',()=>{
            if (!select.value) delete entry[key];
            else entry[key] = key==='zoom' ? select.value==='true' : select.value;
            update();
          });
        };
        const time = field(controls,'Inizio (s)');
        Object.assign(time,{type:'number',min:0,step:0.001,value:entry.at_ms/1000});
        time.addEventListener('input',()=>{
          entry.at_ms = Number.isFinite(time.valueAsNumber) ? Math.round(time.valueAsNumber*1000) : null;
          update();
        });
        choose('Momento','role',roles);
        const title = field(controls,'Titolo superiore');
        title.value = entry.title ?? '';
        title.addEventListener('input',()=>{
          if (title.value.trim()) entry.title = title.value.trim();
          else delete entry.title;
          update();
        });
        choose('Movimento','zoom',{'':'Automatico',true:'Zoom',false:'Fermo'});
        choose('Suono','sound',soundOptions);
        controls.append(button('Rimuovi momento',()=>{ entries.splice(index,1); update(true); }));
      });
    }
    beats.addEventListener('change',renderBeats);
    narrative.append(element('p','muted','Prepara il piano per ottenere una mappa automatica. Personalizza i momenti in ordine cronologico e ricalcola il piano.'),
      moments,button('Aggiungi momento',()=>{
        try {
          const entries = parseMap();
          if (entries.length >= 24) throw Error('Massimo 24 momenti.');
          entries.push({at_ms:entries.length ? entries.at(-1).at_ms + 1000 : 0,
            role:entries.length ? 'context' : 'hook'});
          beats.value = format(entries);
          invalidate();
          renderBeats();
        } catch (err) { status.textContent = err.message; }
      }),technical);
    const sounds = row(narrative);
    const pickers = [['riser','Riser','riser'],['impact','Accento','sfx'],['outro','Sigla','music']].map(([key,title,role])=>{
      const select = field(sounds,title,'select');
      select.add(new Option('Nessuna aggiunta',''));
      for (const asset of assets.filter(a=>a.role===role)) select.add(new Option(asset.label,asset.sha256));
      return [key,select];
    });
    function planData() {
      const data = {style:style(), sounds:{}};
      if (beats.value.trim()) data.beats = JSON.parse(beats.value);
      for (const [key,select] of pickers) {
        if (!select.value) continue;
        const {sha256,filename,duration_ms} = assets.find(a=>a.sha256===select.value);
        data.sounds[key] = {asset_sha256:sha256,filename,duration_ms};
      }
      return data;
    }
    const review = element('div','library-scene-form');
    const proposal = element('textarea');
    proposal.readOnly = true;
    proposal.rows = 7;
    proposal.setAttribute('aria-label','Comandi proposti');
    const planSummary = element('ul');
    const raw = element('details','library-drawer');
    raw.append(element('summary','','Comandi tecnici'),proposal);
    review.append(planSummary,raw,element('p','muted','Consenti solo i livelli necessari. Se il piano ne modifica altri, sarà respinto per intero.'));
    const layers = row(review);
    const checks = Object.entries({captions:'Sottotitoli',graphics:'Grafiche',zoom:'Zoom',effects:'Effetti',music:'Musica',voice:'Voce',clips:'Tagli',outro:'Outro',mix:'Mix'}).map(([name,label])=>{
      const input = field(layers,label);
      input.type = 'checkbox';
      input.value = name;
      input.parentElement.className = 'library-check';
      return input;
    });
    const allowed = () => checks.filter(c=>c.checked).map(c=>c.value);
    const apply = button('Applica piano',()=>request('apply',()=>({commands,allowed_layers:allowed()}),result=>{
      invalidate();
      resetAssembly();
      show('Montaggio aggiornato alla revisione '+result.revision+'. Rigenera l’anteprima.');
    }));
    apply.className = 'button button-primary';
    layers.addEventListener('change',()=> { apply.disabled = !commands.length || !allowed().length; });
    review.append(apply);
    function invalidate() {
      commands = [];
      review.hidden = true;
      apply.disabled = true;
      checks.forEach(c=>{ c.checked=false; });
      show('');
    }
    populate([], 'insight');
    for (const control of [editor,beats,...pickers.map(([,select])=>select)]) control.addEventListener('input',invalidate);
    function quality(result) {
      const labels = {brand:'stile visivo',outro:'outro',titles:'titoli',zooms:'zoom',
        opening_riser:'riser iniziale',outro_music:'musica finale',emphasis:'parole chiave',
        distribution:'distribuzione delle parole chiave'};
      const checks = Object.entries(result.checks || {});
      const list = state => checks.filter(([,ok])=>ok===state).map(([k])=>labels[k] || k).join(', ');
      const summary = ['Verifica della revisione '+revision+'.'];
      if (list(true)) summary.push('Conformi: '+list(true)+'.');
      if (list(false)) summary.push('Da rivedere: '+list(false)+'.');
      if (list(null)) summary.push('Non verificati: '+list(null)+'.');
      const issues = result.readiness?.issues;
      if (Array.isArray(issues)) {
        const errors = issues.filter(i=>i.severity==='error').length;
        const warnings = issues.filter(i=>i.severity==='warning').length;
        summary.push('Pubblicazione · '+errors+' errori, '+warnings+' avvisi.');
      }
      summary.push('Controlla il mix ascoltando l’anteprima completa.');
      show(summary.join(' '),result);
    }
    const actions = element('div','library-inline');
    actions.append(button('Prepara piano',()=>{
      invalidate();
      return request('plan',planData,result=>{
        commands = result.commands;
        review.hidden = !commands.length;
        proposal.value = format(commands);
        raw.open = false;
        const names = {'style.profile.apply':'Stile visivo con sottotitoli, grafiche e outro',
          'caption.emphasis.set':'Parole evidenziate', 'video.transform.add':'Zoom',
          'graphic.overlay.add':'Grafica superiore','audio.add':'Audio'};
        const counts = new Map();
        for (const {type,payload} of commands) {
          let name = names[type] || type;
          if (type === 'audio.add') name = payload.clip?.outro_music ? 'Musica finale' : 'Effetti sonori';
          counts.set(name,(counts.get(name) || 0)+1);
        }
        planSummary.replaceChildren(...Array.from(counts,([name,n])=>element('li','',n+' × '+name)));
        if (commands.some(c=>c.type==='style.profile.apply')) {
          planSummary.append(element('li','muted','Per applicare lo stile seleziona Sottotitoli, Grafiche e Outro.'));
        }
        if (!beats.value.trim() && result.beats) {
          beats.value = generatedMap = format(result.beats);
          renderBeats();
        }
        show(commands.length+' modifiche proposte · revisione '+revision,result.warnings?.length ? result.warnings : null);
      });
    }),button('Verifica qualità',()=>request('quality',()=>({style:style()}),quality)));
    form.append(actions,review);
    const feedback = group('Risultati dopo la pubblicazione');
    const metrics = row(feedback);
    const fields = Object.entries({views:'Visualizzazioni',completions:'Viste complete',saves:'Salvataggi',shares:'Condivisioni'}).map(([name,label])=>{
      const input = field(metrics,label);
      Object.assign(input,{type:'number',min:0,step:1,value:'0'});
      return [name,input];
    });
    const record = field(feedback,'Salva questi dati in locale per confrontarli con altri video dello stesso stile');
    record.type = 'checkbox';
    record.checked = false;
    record.parentElement.className = 'library-check';
    preset.addEventListener('change',()=>{ record.checked = false; });
    editor.addEventListener('input',()=>{ record.checked = false; });
    feedback.append(button('Analizza risultati',()=>request('feedback',()=>{
      const data = Object.fromEntries(fields.map(([k,input])=>[k,input.valueAsNumber]));
      data.style = style();
      if (record.checked) data.record = true;
      return data;
    },result=>{
      record.checked = false;
      const summary = ['Suggerimenti per il prossimo video.',...(result.suggestions || [])];
      if (result.recorded) summary.push('Risultati salvati in locale.');
      if (result.samples !== undefined) summary.push('Video di confronto: '+result.samples+'.');
      const labels = {completions:'viste complete',saves:'salvataggi',shares:'condivisioni'};
      if (result.baseline && typeof result.baseline === 'object') {
        const rates = Object.entries(result.baseline).filter(([,v])=>typeof v==='number')
          .map(([k,v])=>(labels[k] || k)+' '+v+'%');
        if (rates.length) summary.push('Media dello stile: '+rates.join(', ')+'.');
      } else if (typeof result.baseline === 'number') summary.push('Media dello stile: '+result.baseline+'%.');
      show(summary.join(' '),result);
    })));
    panel.replaceChildren(form,status,output);
    return form;
  }
  return {draw(project,assets,busy) {
    const catalog = assets || [];
    const key = project ? JSON.stringify([scope(),project.revision,catalog.map(a=>a.sha256)]) : '';
    drawer.hidden = !project;
    if (key !== current) {
      current = key;
      panel.replaceChildren();
      fieldset = project ? build(key,project.revision,catalog) : null;
    }
    if (fieldset) fieldset.disabled = busy;
  }};
}
