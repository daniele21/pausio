import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { saveWorkflowAnalysis } from '../api/client';
import type { ClipRange, ContentAlternative, CutItem, WorkflowState, AlternativeDetail } from '../api/types';
import { formatMs } from '../utils/format';

type Props = {
  workflow: WorkflowState;
  detail: ContentAlternative;
  review: AlternativeDetail['review'];
  disabled: boolean;
};

export function CutReview({workflow, detail, review, disabled}: Props) {
  const media = useRef<HTMLVideoElement>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const query = useQueryClient();
  const analysis = workflow.phases.content.analysis!;
  const clips = detail.clips;
  const cuts = review?.cuts ?? [];
  const stop = useRef<() => void>(() => {});
  useEffect(() => () => stop.current(), []);

  function play(sequence: ClipRange[]) {
    stop.current();
    const el = media.current!;
    let active = true;
    let timer = 0;
    let index = 0;
    function cancel() {
      active = false;
      window.clearInterval(timer);
      el.onloadedmetadata = el.onended = el.onerror = null;
      el.pause();
    }
    stop.current = cancel;
    function fail() {
      if (!active) return;
      cancel();
      setMessage('Riproduzione non disponibile. Controlla la sorgente e il formato video.');
    }
    function next() {
      if (!active) return;
      window.clearInterval(timer);
      el.pause();
      const clip = sequence[index++];
      if (!clip) { cancel(); return; }
      const url = '/api/library/media?' + new URLSearchParams({session:workflow.session, asset:clip.asset_id});
      function start() {
        if (!active) return;
        el.onloadedmetadata = null;
        el.currentTime = clip.start_ms / 1000;
        const step = index;
        el.onended = () => { if (index === step) next(); };
        timer = window.setInterval(() => {
          if (!el.seeking && index === step && el.currentTime * 1000 >= clip.end_ms) next();
        }, 15);
        void el.play().catch(() => { if (step === index) fail(); });
      }
      el.onerror = fail;
      if (el.getAttribute('src') === url && el.readyState >= 1) start();
      else { el.onloadedmetadata = start; el.src = url; }
    }
    setMessage('');
    next();
  }

  async function restore(cut: CutItem) {
    stop.current();
    setBusy(true);
    setMessage('');
    try {
      const updated = await saveWorkflowAnalysis({
        session:workflow.session, variant:workflow.variant, revision:workflow.revision,
        workflow_version:workflow.workflow_version, phase:'content', alternatives:[],
        summary:'Revisione manuale. Ripristinato il taglio ' + cut.cut_id + '. Seleziona la versione aggiornata per proseguire.',
        restore_cut:{analysis_id:analysis.analysis_id, alternative_id:detail.alternative_id, cut_id:cut.cut_id},
      });
      query.setQueryData(['workflow-state', workflow.session, workflow.variant], updated);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'Ripristino non riuscito');
    } finally { setBusy(false); }
  }

  function renderCut(cut: typeof cuts[number]) {
    const i = cut.insert_at;
    const left = i === null ? undefined : clips[i-1];
    const right = i === null ? undefined : clips[i];
    return <div key={cut.cut_id} className="cut-row">
      <strong>{cut.kind === 'acoustic' ? 'Pausa' : 'Taglio editoriale'} · {formatMs(cut.start_ms)} – {formatMs(cut.end_ms)}</strong>
      {cut.text && <div><del>{cut.text}</del></div>}
      <div>{cut.reason}</div>
      <div className="cut-actions">
        <button type="button" className="btn" onClick={()=>play([{...cut,start_ms:Math.max(0,cut.start_ms-1200),end_ms:cut.end_ms+1200}])}>Ascolta originale</button>
        {left && right && <button type="button" className="btn" onClick={()=>play([
          {...left,start_ms:Math.max(left.start_ms,left.end_ms-1500)},
          {...right,end_ms:Math.min(right.end_ms,right.start_ms+1500)}
        ])}>Ascolta raccordo</button>}
        {cut.restorable !== false && !detail.is_reference && i !== null &&
          <button type="button" className="btn btn-primary" disabled={busy || disabled} onClick={()=>restore(cut)}>Ripristina taglio</button>}
      </div>
    </div>;
  }
  return <section className="cut-review">
    <div className="cut-review-player">
      <video ref={media} playsInline preload="metadata" aria-label="Ascolto rapido raccordi (sorgenti originali)"/>
      <div className="cut-review-controls">
        <strong style={{ fontSize: '12.5px' }}>Ascolto rapido raccordi</strong>
        <small>Riproduzione diretta dalle sorgenti originali senza effetti (per verificare tagli e parole).</small>
        <div className="cut-actions">
          <button type="button" className="btn btn-primary btn-sm" onClick={()=>play(clips)}>Riproduci clip</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={()=>stop.current()}>Stop</button>
        </div>
        {message ? <div role="status" className="wf-muted">{message}</div> : null}
      </div>
    </div>
    {review && <>
      <h3 className="wf-section-label">Tagli e confini ASR ({cuts.length})</h3>
      <small>{review.verified_timing ? 'Confini controllati sui tempi ASR. Verifica anche in ascolto.' : 'Tempi ASR incerti o incompleti. Verifica in ascolto.'}</small>
      {cuts.length > 0 && <p style={{ margin: 0, fontSize: '12px', color: 'var(--muted)' }}>Ripristina salva una nuova analisi. La scelta attiva rimane invariata finché non selezioni la revisione.</p>}
      {clips.map((clip,i)=><div key={i}>
        {cuts.filter(c=>c.insert_at===i).sort((a,b)=>a.start_ms-b.start_ms).map(renderCut)}
        <p style={{ margin: '6px 0', fontSize: '13px' }}><button type="button" className="btn btn-ghost btn-sm" onClick={()=>play([clip])}>▶ {formatMs(clip.start_ms)}</button> {review.clip_texts[i] || 'Trascrizione temporizzata non disponibile'}</p>
      </div>)}
      {cuts.filter(c=>c.insert_at===null || c.insert_at===clips.length).map(renderCut)}
      {review.edges.map((e,i)=><small key={i}>{formatMs(e.output_ms)} · {e.status} · {e.reason}</small>)}
    </>}
  </section>;
}
