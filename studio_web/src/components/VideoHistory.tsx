import { useState, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { WorkflowState } from '../api/types';
import { fetchWorkflowAlternative } from '../api/client';
import { AlternativePreview } from './AlternativePreview';

type Row = NonNullable<WorkflowState['video_history']>[number];
const filename = (row: Row) => row.analysis_id + '_' + row.alternative_id + '.mp4';

function Player({workflow, row}: {workflow: WorkflowState; row: Row}) {
  const {session, variant, revision} = workflow;
  const {analysis_id: analysis, alternative_id: alt} = row;
  const detail = useQuery({
    queryKey: ['workflow-alternative', session, variant, analysis, alt],
    queryFn: () => fetchWorkflowAlternative(session, variant, analysis, alt),
  });
  return <AlternativePreview session={session} variant={variant} revision={revision}
    phase="video" analysisId={analysis} alternativeId={alt}
    initialToken={detail.data?.preview_token} />;
}

export function VideoHistory({workflow}: {workflow: WorkflowState}) {
  const rows = workflow.video_history ?? [];
  const [picked, pick] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [url, setUrl] = useState('');
  const [notice, message] = useState('');
  const scope = JSON.stringify([workflow.session, workflow.variant]);
  async function associate(incoming: File[] = [], active = () => true) {
    const cache = await caches.open('pausio-local-video-v1');
    const pairs = await Promise.all(rows.map(async row => {
      const name = filename(row);
      const key = new URL('/workflow/local/' + encodeURIComponent(scope) + '/' + encodeURIComponent(name), location.origin);
      const saved = await cache.match(key);
      if (saved) return new File([await saved.blob()], name, {type:'video/mp4'});
      const added = incoming.find(f => f.name === name);
      if (added) await cache.put(key, new Response(added));
      return added;
    }));
    if (active()) setFiles(pairs.filter((f): f is File => Boolean(f)));
  }
  useEffect(() => {
    let active = true;
    associate([], () => active).catch(() => {});
    return () => {active = false;};
  }, [scope, JSON.stringify(rows.map(filename))]);
  const current = rows.find(row => filename(row) === picked);
  const local = files.find(file => file.name === picked);
  useEffect(() => {
    if (!local) return;
    const link = URL.createObjectURL(local);
    setUrl(link);
    return () => URL.revokeObjectURL(link);
  }, [local]);
  if (!rows.length) return null;
  return <section className="wf-card" style={{padding:16, marginBottom:18}}>
    <h2>Confronta le proposte ({rows.length})</h2>
    <p>Apri una proposta con il suo audio originale. La selezione resta invariata.</p>
    <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(min(100%,260px),1fr))',gap:8}}>
      {rows.map(row => <button key={filename(row)} aria-pressed={picked === filename(row)}
        style={{textAlign:'left',padding:12,borderRadius:8,color:'inherit',cursor:'pointer',
          background:picked === filename(row)?'#315953':'#17222a',border:'1px solid #425159'}}
        onClick={() => {setUrl(''); if (picked === filename(row)) pick(''); else pick(filename(row));}}>
        <small>{row.source} · v{row.version}</small><br/>{row.title}
      </button>)}
    </div>
    <details style={{marginTop:12}}><summary>Anteprime locali sincronizzate</summary>
      <label>Seleziona gli MP4 della raccolta da conservare in questo browser
        <input type="file" accept="video/mp4" multiple onChange={event =>
          {
          const selected = Array.from(event.target.files ?? []).filter(f => rows.some(r => filename(r) === f.name));
          associate(selected).catch(() => {
            setFiles(selected);
            message('Archiviazione non disponibile. Anteprime aperte solo per questa visita.');
          });
        }}/>
      </label>
      <p>{files.length} anteprime locali associate {notice}</p>
    </details>
    {current && <div style={{maxWidth:360,margin:'12px auto'}}>
      <h3>{current.title}</h3>
      {local ? url && <video src={url} controls playsInline style={{width:'100%'}}/> :
        <Player key={picked} row={current} workflow={workflow}/>}
    </div>}
  </section>;
}
