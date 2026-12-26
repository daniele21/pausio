import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { applyBrand, fetchLibraryState } from '../api/client';
import type { WorkflowState } from '../api/types';

export function BrandControl({ workflow }: { workflow: WorkflowState }) {
  const cache = useQueryClient();
  const [profile, setProfile] = useState(workflow.brand_profile ?? 'ibrida_avorio');
  const [progress, setProgress] = useState('');
  const update = useMutation({
    mutationFn: async () => {
      setProgress('Salvataggio delle proposte…');
      let job = await applyBrand(workflow, profile);
      while (job.kind === 'brand-previews' && job.status === 'running') {
        setProgress(`Anteprime pronte ${job.done} di ${job.total}`);
        await new Promise(resolve => setTimeout(resolve, 1500));
        job = (await fetchLibraryState(workflow.session, workflow.variant)).job;
      }
      if (job.kind !== 'brand-previews' || job.status !== 'done') {
        throw new Error(job.error || 'Controlla lo stato delle anteprime.');
      }
      setProgress(`Anteprime pronte · ${job.done} di ${job.total}`);
    },
    onSettled: () => cache.invalidateQueries(),
  });
  return (
    <details>
      <summary>Stile del brand · tutte le proposte Video</summary>
      <p>Applica il profilo alle proposte attuali e future di questo montaggio.
        Testi, enfasi e tagli restano invariati. La 04 aggiunge titoli e inserti se non ci sono altri livelli grafici. Le anteprime vengono rigenerate.</p>
      <select aria-label="Profilo del brand" value={profile} disabled={update.isPending}
        onChange={event => setProfile(event.target.value)}>
        <option value="ibrida_avorio">04 · Ibrida Avorio · C2 A</option>
        <option value="moltisanti_signature">Moltisanti Signature · C2 A</option>
        <option value="clean_tech">Clean Tech</option>
        <option value="editorial_explainer">Editorial Explainer</option>
        <option value="dynamic_social">Dynamic Social</option>
        <option value="editorial_tech">Editorial Tech</option>
      </select>
      <button type="button" disabled={update.isPending || !!workflow.phases.video.selection}
        onClick={() => update.mutate()}>Applica a tutte e rigenera</button>
      <span role="status">{update.error?.message ?? progress}</span>
    </details>
  );
}
