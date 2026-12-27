import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { saveWorkflowAnalysis } from '../api/client';
import type { WorkflowState, VideoAlternative } from '../api/types';

interface Props {
  workflow: WorkflowState;
  source: string;
  analysisId: string;
  base: VideoAlternative;
  full: boolean;
  onCreated: (id: string) => void;
}

export function SignatureEnding({ workflow, source, analysisId, base, full, onCreated }: Props) {
  const cache = useQueryClient();
  const saved = base.commands?.find(c => c.type === 'style.outro.set')?.payload;
  const [template, choose] = useState(String(saved?.template ?? workflow.director_outro?.template ?? 'A'));
  const [topic, setTopic] = useState(String(saved?.topic ?? ''));
  const [copy, setCopy] = useState(String(saved?.text ?? ''));
  const max = template === 'A' ? 96 : 48;
  const off = template === 'off';
  const save = useMutation({
    mutationFn: () => saveWorkflowAnalysis({
      session: workflow.session, variant: workflow.variant, revision: workflow.revision,
      workflow_version: workflow.workflow_version, phase: 'video', content_alternative_id: source,
      alternatives: [], summary: 'Confronto delle chiusure · ' + base.title,
      create_outro: {
        analysis_id: analysisId, alternative_id: base.alternative_id,
        outro: off ? { template } : { template, text: copy.trim(), topic: topic.trim() || undefined },
      },
    }),
    onSuccess: async next => {
      const updated = next.phases.video.by_source?.[source]?.alternatives;
      if (updated?.length) onCreated(updated[updated.length - 1].alternative_id);
      await cache.invalidateQueries();
    },
  });
  return (
    <details className="brand-kit-details">
      <summary className="brand-kit-summary">Chiusura · {base.title}<span aria-hidden="true">⌄</span></summary>
      <div className="brand-kit-body signature-copy">
        <label>Modello
          <select value={template} onChange={e => choose(e.target.value)}>
            <option value="A">A · Editoriale · 4,6 s</option>
            <option value="B">B · Navy · 2,9 s</option>
            <option value="off">Senza outro</option>
          </select>
        </label>
        {!off && <>
          <label>Tema facoltativo
            <input maxLength={28} value={topic} style={{width:'100%'}} onChange={e => setTopic(e.target.value)} />
          </label>
          <label>Frase finale · {copy.trim().length}/{max}
            <textarea rows={3} style={{width:'100%',resize:'vertical'}} value={copy}
              onChange={e => setCopy(e.target.value.replace(/[\r\n]/g, ' '))}
              placeholder="Inserisci la frase o chiedi all’AI Director di proporla in chat." />
          </label>
          <small>{template === 'B' ? 'Usa ≠ per animare un contrasto tra due concetti.' :
            'Una frase breve che riassuma la tesi del video.'} Richiede il pacchetto brand locale.</small>
        </>}
        {full && <span>Quattro proposte già presenti. Nessuna verrà sostituita.</span>}
        <button type="button" className="btn btn-primary btn-sm"
          disabled={full || save.isPending || (!off && (!copy.trim() || copy.trim().length > max))}
          onClick={() => save.mutate()}>
          {save.isPending ? 'Salvataggio…' : 'Crea nuova proposta'}
        </button>
        {save.error && <span role="alert">{save.error.message}</span>}
      </div>
    </details>
  );
}
