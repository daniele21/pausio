import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { apiPost, fetchWorkflowAlternative } from '../api/client';
import type { LockedVideoChoice, ProjectSummary, WorkflowState } from '../api/types';
import type { Report } from './SoundQuality';
import { AlternativePreview } from './AlternativePreview';

export function ReviewSummary({
  project, preference, comparing, duration, onToggle, canCompare,
}: {
  project: ProjectSummary;
  preference?: string;
  comparing: boolean;
  duration?: string;
  onToggle: () => void;
  canCompare: boolean;
}) {
  const profile = project.style_profile;
  const ending = profile?.outro?.template;
  const profileId = profile?.profile_id;
  const profileLabel = profileId === 'ibrida_avorio' ? 'Ibrida Avorio'
    : profileId === 'moltisanti_signature' ? 'Moltisanti Signature' : profileId;
  return (
    <section className="wf-card pr-summary" aria-label="Montaggio salvato">
      <p className="wf-eyebrow">{project.approved ? 'Confermato' : 'Bozza salvata'} · rev {project.revision}</p>
      <h2 className="wf-card-title">{profile === undefined ? 'Chiusura non verificata'
        : ending && ending !== 'off' ? 'Chiusura ' + ending : 'Nessuna chiusura di stile'}</h2>
      <p>
        {[profileLabel, project.caption_count != null ? project.caption_count + ' sottotitoli' : null,
          duration ? 'File di anteprima ' + duration : null].filter(Boolean).join(' · ')}
      </p>
      {preference && <div className="pr-choice">
        <p className="wf-eyebrow">Proposta preferita</p>
        <strong>{preference}</strong>
        <p>La proposta può differire dal video che vedi in anteprima. La conferma riguarda il montaggio salvato.</p>
      </div>}
      {canCompare && <button className="btn btn-outline btn-sm" type="button" onClick={onToggle}>
        {comparing ? 'Torna al montaggio' : 'Confronta proposte'}
      </button>}
    </section>
  );
}

// Only the read-only workflow preview is requested here. Scheduling is explicit.
// The caller keys this component by revision, analysis, alternative and workflow version.
export function ChoiceMonitor({
  workflow, choice, revision,
}: {
  workflow: WorkflowState;
  choice: LockedVideoChoice;
  revision: number;
}) {
  const { session, variant } = workflow;
  const [duration, setDuration] = useState(0);
  const [seek, setSeek] = useState<{ ms: number; seq: number } | null>(null);
  const detail = useQuery({
    queryKey: ['workflow-alternative', session, variant, choice.analysis_id,
      choice.alternative_id, workflow.sound_profile?.version, revision, workflow.workflow_version],
    queryFn: () => fetchWorkflowAlternative(session, variant, choice.analysis_id, choice.alternative_id),
    retry: false,
  });
  return (
    <div className="pr-trial"
      onLoadedMetadataCapture={(event) => {
        if (event.target instanceof HTMLVideoElement && Number.isFinite(event.target.duration)) {
          setDuration(event.target.duration);
        }
      }}
      onErrorCapture={() => setDuration(0)}
    >
      <p className="wf-eyebrow">In prova · bozza invariata</p>
      <strong>{choice.title || choice.alternative_id}</strong>
      <AlternativePreview
        session={session}
        variant={variant}
        revision={revision}
        phase="video"
        analysisId={choice.analysis_id}
        alternativeId={choice.alternative_id}
        initialToken={detail.data?.preview_token}
        seekRequest={seek}
      />
      {duration > 6 && (
        <button type="button" className="btn btn-ghost btn-sm"
          onClick={() => setSeek({ ms: (duration - 6) * 1000, seq: (seek?.seq ?? 0) + 1 })}>
          Vai agli ultimi 6 secondi
        </button>
      )}
    </div>
  );
}

const resultText = {
  pass: 'Superato',
  review: 'Da verificare',
  fail: 'Problema rilevato',
  pending: 'Da misurare',
};

export function DeliveryQuality({
  workflow, attempt,
}: {
  workflow: WorkflowState;
  attempt: number;
}) {
  const { session, variant, revision } = workflow;
  const scope = { session, variant, revision, version: workflow.sound_profile?.version };
  // Delivery is keyed to the saved preview, independent of proposal previews.
  // Never poll a scan or retry it automatically after a failure.
  const scan = useQuery({
    queryKey: ['delivery-quality', scope, workflow.tape_digest, workflow.brand_profile,
      workflow.director_outro?.template, attempt],
    queryFn: async () => {
      // Some brand profiles omit sound_profile from the workflow state.
      let version = scope.version;
      if (version == null) {
        const profile = await apiPost<{ version: number; revision: number }>(
          '/api/library/get-sound-library', { session, variant },
        );
        if (profile.revision !== revision) throw new Error('Montaggio cambiato. Ripeti il controllo.');
        version = profile.version;
      }
      const report = await apiPost<Report>('/api/library/check-sound-quality', { ...scope, version });
      if (report.variant !== variant || report.revision !== revision || report.version !== version ||
          (workflow.brand_profile && workflow.brand_profile !== report.brand)) {
        throw new Error('Montaggio o profilo cambiato. Ripeti il controllo sulla versione aggiornata.');
      }
      if (!report.metrics || !Array.isArray(report.checks) || !(report.status in resultText)) {
        throw new Error('Risultato audio incompleto. Ripeti il controllo.');
      }
      return report;
    },
    staleTime: Infinity,
    retry: false,
    retryOnMount: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    refetchOnMount: false,
    refetchInterval: false,
  });
  const report = scan.isFetching || scan.isError ? undefined : scan.data;
  const measured = report?.preview_available && report.metrics.preview_measured;
  const label = scan.isFetching ? 'Controllo in corso…'
    : !report ? 'Non disponibile'
    : !measured ? 'Anteprima non misurata'
    : resultText[report.status];
  return (
    <details className="pr-fold">
      <summary>Qualità audio · <span role="status">{label}</span></summary>
      <div className="pr-options">
        {scan.isError && <p className="pr-info">{scan.error.message}</p>}
        {report && (
          <>
            <p className="pr-info">
              {measured ? 'Anteprima misurata' : 'Verifica il mix in ascolto e riprova'} · rev {revision}
              {measured && report.metrics.integrated_lufs != null && ' · ' + report.metrics.integrated_lufs + ' LUFS'}
              {measured && report.metrics.true_peak_dbtp != null && ' · picco ' + report.metrics.true_peak_dbtp + ' dBTP'}
            </p>
            <ul className="pr-info">
              {report.checks.map((check) => (
                <li key={check.id}><strong>{resultText[check.status]}</strong> · {check.message}</li>
              ))}
            </ul>
          </>
        )}
        <p className="pr-info">Il controllo è indicativo. Ascolta il mix prima della conferma.</p>
        <button className="btn btn-outline btn-sm" type="button" disabled={scan.isFetching}
          onClick={() => void scan.refetch()}>
          Ripeti controllo audio
        </button>
      </div>
    </details>
  );
}
