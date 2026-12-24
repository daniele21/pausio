'use strict';
/* SP-05 contact sheet in the multi-take review flow. It asks the shared
   montage_contact service (the same one behind pausio_get_montage_frame with
   contact_sheet:true) for at most 12 small JPEGs of the CURRENT full preview
   and shows them with their reason and edited-output time; a click seeks the
   rendered preview. It owns no timeline state, never renders and is cleared as
   soon as the revision changes. All strings via textContent. */
function createLibraryContactUI({element,button,post,scope,time,player}){
  const $=id=>document.getElementById(id);
  const root=$('contact-panel');
  const REASON={hook:'Aggancio (primi 2 s)',ending:'Finale',longest_caption:'Sottotitolo più lungo',
    join_before:'Prima del taglio',join_after:'Dopo il taglio'};
  const ISSUE={black_frames:'fotogrammi neri',frozen_frames:'fermo immagine',audio_silence_long:'silenzio lungo',
    layout_overlap:'elementi sovrapposti',layout_occluded:'elemento coperto',layout_safe_area:'fuori area sicura',
    caption_cut_at_join:'sottotitolo tagliato',clip_very_short:'clip molto breve'};
  const reasonText=r=>r.startsWith('issue:')?'Segnalazione: '+(ISSUE[r.slice(6)]||r.slice(6).replace(/_/g,' ')):(REASON[r]||r);
  let project=null, sheet=null, context='', inflight=false, busyNow=true;

  const intro=element('p','muted','Fino a 12 fotogrammi dell’anteprima completa aggiornata: aggancio, finale, sottotitolo più lungo, segnalazioni e prima/dopo ogni taglio. Non modifica nulla.');
  const make=button('Crea foglio provini',()=>load());
  make.id='contact-make';
  const status=element('p','library-contact-status');status.id='contact-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const grid=element('div','library-contact-grid');grid.id='contact-grid';
  root.append(intro,make,status,grid);

  function say(text,error=false){status.textContent=text;status.classList.toggle('is-error',error);}
  function seek(ms){
    if(!player||!player.getAttribute('src'))return;
    const go=()=>{try{player.currentTime=ms/1000;}catch(_){}};
    if(player.readyState>=1)go();else player.addEventListener('loadedmetadata',go,{once:true});
    player.scrollIntoView({block:'center'});
    say('Anteprima renderizzata a '+time(ms)+' (tempo del montaggio).');
  }
  function drawSheet(){
    grid.replaceChildren();
    if(!sheet)return;
    for(const frame of sheet.frames){
      const fig=element('figure','library-contact-frame');
      fig.dataset.atMs=String(frame.at_ms);
      const b=document.createElement('button');b.type='button';b.className='library-contact-thumb';
      const img=document.createElement('img');img.alt='Fotogramma a '+time(frame.at_ms);img.width=135;img.height=240;
      img.src='data:'+frame.mimeType+';base64,'+frame.data_base64;
      const reasons=frame.reasons.map(reasonText).join(' · ');
      b.setAttribute('aria-label',time(frame.at_ms)+', '+reasons+'. Vai al punto nell’anteprima');
      b.append(img);b.addEventListener('click',()=>seek(frame.at_ms));
      const cap=element('figcaption','');
      cap.append(element('strong','',time(frame.at_ms)),element('span','muted',reasons));
      fig.append(b,cap);grid.append(fig);
    }
  }
  async function load(){
    if(!project||inflight||!project.preview_ready)return;
    inflight=true;make.disabled=true;const revision=project.revision;
    say('Estrazione dei fotogrammi…');
    try{
      const value=await post('montage-contact-sheet',{...scope(),revision});
      if(!project||project.revision!==revision)return;
      sheet=value;drawSheet();
      say(value.frames.length+' fotogrammi della revisione '+value.revision+' (anteprima completa)'
        +(value.omitted?'; '+value.omitted+' punti non mostrati (massimo 12).':'.'));
    }catch(e){say(e.message||'Foglio provini non disponibile.',true);}
    finally{inflight=false;sync();}
  }
  function sync(){make.disabled=busyNow||inflight||!project||!project.preview_ready;}
  function draw(p,busy,ctx){
    if(ctx!==context){context=ctx;sheet=null;drawSheet();say('');}
    project=p||null;busyNow=busy;
    root.closest('details').hidden=!p;
    if(!p){sync();return;}
    if(sheet&&sheet.revision!==p.revision){sheet=null;drawSheet();say('Il montaggio è cambiato: genera l’anteprima e un nuovo foglio provini.',true);}
    else if(!sheet&&!status.textContent&&!p.preview_ready)say('Genera prima l’anteprima completa di questa versione.');
    else if(!sheet&&p.preview_ready&&status.textContent==='Genera prima l’anteprima completa di questa versione.')say('');
    sync();
  }
  return {draw};
}
