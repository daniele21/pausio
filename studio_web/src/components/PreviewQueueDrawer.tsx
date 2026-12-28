import { useContext, useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  cancelWorkflowPreviewJobs,
  startWorkflowPreviewJob,
} from '../api/client';
import type {
  EditablePhaseKey,
  JobState,
  PhaseKey,
  PreviewQueueEntry,
  PreviewQueueState,
} from '../api/types';
import { PreviewQueueContext } from './AlternativePreview';

const PHASE_NAMES: Record<EditablePhaseKey, string> = {
  content: 'Racconto',
  audio: 'Ritmo',
  video: 'Immagine',
};

const JOB_KIND_NAMES: Record<string, string> = {
  preview: 'Anteprima montaggio (Fase 4)',
  export: 'Esportazione MP4',
  proxy: 'Proxy multimediali',
  prepare: 'Preparazione riprese',
  transcribe: 'Trascrizione locale',
};

function matches(
  entry: PreviewQueueEntry | null | undefined,
  phase: EditablePhaseKey,
  analysisId: string,
  alternativeId: string,
  revision: number,
): boolean {
  return Boolean(
    entry &&
      entry.phase === phase &&
      entry.analysis_id === analysisId &&
      entry.alternative_id === alternativeId &&
      entry.revision === revision,
  );
}

/** Compact queue status badge for an alternative card in any phase. */
export function QueueStatusPill({
  phase,
  analysisId,
  alternativeId,
  revision,
}: {
  phase: EditablePhaseKey;
  analysisId: string;
  alternativeId: string;
  revision: number;
}) {
  const queue = useContext(PreviewQueueContext);
  if (!queue) return null;

  if (matches(queue.active, phase, analysisId, alternativeId, revision)) {
    return (
      <span className="pill pill-analyzing pq-card-pill" role="status">
        In render…
      </span>
    );
  }
  const queued = queue.queued.find((e) =>
    matches(e, phase, analysisId, alternativeId, revision),
  );
  if (queued) {
    return (
      <span className="pill pill-muted pq-card-pill">
        In coda #{queued.position ?? 1}
      </span>
    );
  }
  const recent = queue.recent
    .slice()
    .reverse()
    .find((e) => matches(e, phase, analysisId, alternativeId, revision));
  if (recent?.status === 'done') {
    return <span className="pill pill-keep pq-card-pill">Anteprima pronta</span>;
  }
  if (recent?.status === 'error') {
    return (
      <span className="pill pill-danger pq-card-pill" title={recent.error ?? ''}>
        Errore anteprima
      </span>
    );
  }
  return null;
}

export interface BatchPreviewItem {
  analysisId: string;
  alternativeId: string;
}

/**
 * Reusable "Genera tutte le anteprime" trigger shared by Racconto, Ritmo, and Immagine.
 * Skips proposals already active, queued, or done in the centralized preview queue.
 */
export function BatchPreviewButton({
  session,
  variant,
  revision,
  phase,
  items,
  disabled = false,
}: {
  session: string;
  variant: string;
  revision: number;
  phase: EditablePhaseKey;
  items: BatchPreviewItem[];
  disabled?: boolean;
}) {
  const queue = useContext(PreviewQueueContext);
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  useEffect(() => {
    setFeedback(null);
  }, [session, variant, revision, phase, items.length]);

  const pendingItems = items.filter(({ analysisId, alternativeId }) => {
    if (!queue) return true;
    if (matches(queue.active, phase, analysisId, alternativeId, revision)) {
      return false;
    }
    if (
      queue.queued.some((e) =>
        matches(e, phase, analysisId, alternativeId, revision),
      )
    ) {
      return false;
    }
    const recent = queue.recent
      .slice()
      .reverse()
      .find((e) => matches(e, phase, analysisId, alternativeId, revision));
    if (recent?.status === 'done') return false;
    return true;
  });

  if (items.length < 2) return null;

  const handleEnqueueAll = async () => {
    if (!pendingItems.length || busy) return;
    setBusy(true);
    setFeedback(null);
    let queuedCount = 0;
    let reusedCount = 0;
    let firstError: string | null = null;
    try {
      for (const item of pendingItems) {
        try {
          const res = await startWorkflowPreviewJob(
            session,
            variant,
            revision,
            phase,
            item.analysisId,
            item.alternativeId,
          );
          if (res.status === 'done') reusedCount += 1;
          else if (res.status === 'running' || res.status === 'queued') {
            queuedCount += 1;
          }
        } catch (err) {
          firstError =
            err instanceof Error ? err.message : 'Coda anteprime piena.';
          break;
        }
      }
      await queryClient.invalidateQueries({
        queryKey: ['library-state', session, variant],
      });
      if (firstError) {
        setFeedback(
          queuedCount > 0
            ? `Accodate ${queuedCount} · ${firstError}`
            : firstError,
        );
      } else if (queuedCount > 0) {
        setFeedback(`In coda ${queuedCount} anteprim${queuedCount === 1 ? 'a' : 'e'}`);
      } else if (reusedCount > 0) {
        setFeedback('Tutte le anteprime sono già pronte');
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="pq-batch-wrap">
      <button
        type="button"
        className="btn btn-outline btn-sm"
        disabled={disabled || busy || pendingItems.length === 0}
        onClick={() => void handleEnqueueAll()}
        title="Accoda le anteprime video 360×640 mancanti di questa fase nella coda centralizzata"
      >
        {busy
          ? 'Accodamento…'
          : pendingItems.length === 0
            ? 'Anteprime pronte ✓'
            : `Genera tutte (${pendingItems.length})`}
      </button>
      {feedback ? <span className="pq-batch-note">{feedback}</span> : null}
    </div>
  );
}

interface PreviewQueueDrawerProps {
  open: boolean;
  onClose: () => void;
  session: string;
  variant: string;
  queue: PreviewQueueState | null;
  job: JobState;
  onGoToPhase: (phase: PhaseKey) => void;
}

export function PreviewQueueDrawer({
  open,
  onClose,
  session,
  variant,
  queue,
  job,
  onGoToPhase,
}: PreviewQueueDrawerProps) {
  const queryClient = useQueryClient();
  const [busyToken, setBusyToken] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  const active = queue?.active ?? null;
  const queued = queue?.queued ?? [];
  const recent = [...(queue?.recent ?? [])].reverse();
  const mainJobRunning = job.status === 'running' || job.status === 'queued';

  const handleCancel = async (token?: string) => {
    setBusyToken(token ?? '__all__');
    setError(null);
    try {
      await cancelWorkflowPreviewJobs(session, variant, token);
      await queryClient.invalidateQueries({
        queryKey: ['library-state', session, variant],
      });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Impossibile aggiornare la coda anteprime.',
      );
    } finally {
      setBusyToken(null);
    }
  };

  return (
    <div
      className="wf-drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Coda anteprime e render"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="wf-drawer pq-drawer">
        <div className="wf-drawer-head">
          <div>
            <p className="wf-eyebrow">CODA CENTRALIZZATA</p>
            <h2>Anteprime e render</h2>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            {queued.length > 0 && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={busyToken !== null}
                onClick={() => void handleCancel()}
              >
                {busyToken === '__all__' ? 'Svuoto…' : `Svuota coda (${queued.length})`}
              </button>
            )}
            <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
              Chiudi
            </button>
          </div>
        </div>

        <div className="wf-drawer-body pq-body">
          {error ? (
            <div className="wf-banner wf-banner-error wf-banner-compact" role="alert">
              <span className="wf-banner-text">{error}</span>
            </div>
          ) : null}

          <section className="pq-section" aria-label="In esecuzione">
            <h3 className="pq-section-title">In esecuzione</h3>
            {!active && !mainJobRunning ? (
              <p className="wf-muted pq-empty">Nessun render attivo in questo momento.</p>
            ) : (
              <div className="pq-list">
                {mainJobRunning && (
                  <div className="pq-row is-running">
                    <span className="wf-spinner wf-spinner-sm" aria-hidden="true" />
                    <div className="pq-row-info">
                      <strong>{JOB_KIND_NAMES[job.kind ?? ''] ?? job.kind ?? 'Render'}</strong>
                      <span className="wf-muted">
                        {job.total && job.total > 1
                          ? `${job.done ?? 0}/${job.total}`
                          : 'Elaborazione locale FFmpeg…'}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => {
                        onGoToPhase('review');
                        onClose();
                      }}
                    >
                      Apri
                    </button>
                  </div>
                )}
                {active && (
                  <div className="pq-row is-running">
                    <span className="wf-spinner wf-spinner-sm" aria-hidden="true" />
                    <div className="pq-row-info">
                      <strong>{active.label || active.alternative_id}</strong>
                      <span className="wf-muted">
                        {PHASE_NAMES[active.phase]} · Anteprima 360×640
                      </span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => {
                        onGoToPhase(active.phase);
                        onClose();
                      }}
                    >
                      Vai a {PHASE_NAMES[active.phase]}
                    </button>
                  </div>
                )}
              </div>
            )}
          </section>

          <section className="pq-section" aria-label="In coda">
            <h3 className="pq-section-title">In coda ({queued.length})</h3>
            {queued.length === 0 ? (
              <p className="wf-muted pq-empty">Nessuna anteprima in attesa.</p>
            ) : (
              <div className="pq-list">
                {queued.map((entry) => (
                  <div key={entry.token} className="pq-row">
                    <span className="pq-pos mono">#{entry.position ?? 1}</span>
                    <div className="pq-row-info">
                      <strong>{entry.label || entry.alternative_id}</strong>
                      <span className="wf-muted">{PHASE_NAMES[entry.phase]}</span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={busyToken !== null}
                      onClick={() => void handleCancel(entry.token)}
                    >
                      {busyToken === entry.token ? '…' : 'Rimuovi'}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="pq-section" aria-label="Recenti">
            <h3 className="pq-section-title">Recenti ({recent.length})</h3>
            {recent.length === 0 ? (
              <p className="wf-muted pq-empty">
                Le anteprime completate di Racconto, Ritmo e Immagine appariranno qui.
              </p>
            ) : (
              <div className="pq-list">
                {recent.map((entry) => (
                  <div key={entry.token} className="pq-row">
                    <span
                      className={`pill ${entry.status === 'done' ? 'pill-keep' : 'pill-danger'}`}
                    >
                      {entry.status === 'done' ? 'Pronta' : 'Errore'}
                    </span>
                    <div className="pq-row-info">
                      <strong>{entry.label || entry.alternative_id}</strong>
                      <span className="wf-muted">
                        {PHASE_NAMES[entry.phase]}
                        {entry.error ? ` · ${entry.error}` : ''}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => {
                        onGoToPhase(entry.phase);
                        onClose();
                      }}
                    >
                      Apri
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
