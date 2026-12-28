import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  startWorkflowPreviewJob,
  workflowPreviewMediaUrl,
} from '../api/client';
import type {
  EditablePhaseKey,
  PreviewQueueEntry,
  PreviewQueueState,
} from '../api/types';

export const PreviewQueueContext = createContext<PreviewQueueState | null>(null);

export const PreviewQueueProvider = PreviewQueueContext.Provider;

function matchesEntry(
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

interface AlternativePreviewProps {
  session: string;
  variant: string;
  revision: number;
  phase: EditablePhaseKey;
  analysisId: string;
  alternativeId: string;
  initialToken?: string | null;
  durationLabel?: string;
  seekRequest?: { ms: number; seq: number } | null;
  onTokenChange?: (token: string | null) => void;
}

export function AlternativePreview({
  session,
  variant,
  revision,
  phase,
  analysisId,
  alternativeId,
  initialToken,
  durationLabel,
  seekRequest,
  onTokenChange,
}: AlternativePreviewProps) {
  const queue = useContext(PreviewQueueContext);
  const queryClient = useQueryClient();
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const [localToken, setLocalToken] = useState<string | null>(
    initialToken ?? null,
  );
  const [enqueuing, setEnqueuing] = useState(false);
  const [enqueueError, setEnqueueError] = useState<string | null>(null);
  const prevStatusRef = useRef<string>('');

  const key = `${session}:${variant}:${revision}:${phase}:${analysisId}:${alternativeId}`;

  useEffect(() => {
    setLocalToken(initialToken ?? null);
    setEnqueueError(null);
    prevStatusRef.current = '';
  }, [key]);

  useEffect(() => {
    if (initialToken) {
      setLocalToken(initialToken);
    }
  }, [initialToken]);

  const isRunning = matchesEntry(
    queue?.active,
    phase,
    analysisId,
    alternativeId,
    revision,
  );
  const queuedEntry =
    queue?.queued.find((entry) =>
      matchesEntry(entry, phase, analysisId, alternativeId, revision),
    ) ?? null;
  const recentEntry =
    queue?.recent
      .slice()
      .reverse()
      .find((entry) =>
        matchesEntry(entry, phase, analysisId, alternativeId, revision),
      ) ?? null;

  const queueStatus = isRunning
    ? 'running'
    : queuedEntry
      ? 'queued'
      : recentEntry?.status ?? '';

  // Refresh cached detail metadata when background render finishes.
  useEffect(() => {
    const prev = prevStatusRef.current;
    prevStatusRef.current = queueStatus;
    if (
      queueStatus === 'done' &&
      recentEntry?.token &&
      (prev === 'running' || prev === 'queued' || prev === '')
    ) {
      setLocalToken(recentEntry.token);
      if (prev === 'running' || prev === 'queued') {
        void queryClient.invalidateQueries({
          queryKey: [
            'workflow-alternative',
            session,
            variant,
            analysisId,
            alternativeId,
          ],
        });
      }
    }
  }, [
    queueStatus,
    recentEntry?.token,
    queryClient,
    session,
    variant,
    analysisId,
    alternativeId,
  ]);

  const effectiveToken =
    isRunning || queuedEntry
      ? localToken
      : recentEntry?.status === 'done'
        ? recentEntry.token
        : localToken;

  useEffect(() => {
    onTokenChange?.(effectiveToken);
  }, [effectiveToken, onTokenChange]);

  useEffect(() => {
    if (!seekRequest || !videoRef.current) return;
    const el = videoRef.current;
    const targetS = Math.max(0, seekRequest.ms / 1000);
    if (el.readyState >= 1) {
      el.currentTime = targetS;
    } else {
      const onLoaded = () => {
        el.currentTime = targetS;
        el.removeEventListener('loadedmetadata', onLoaded);
      };
      el.addEventListener('loadedmetadata', onLoaded);
      return () => el.removeEventListener('loadedmetadata', onLoaded);
    }
  }, [seekRequest?.seq, seekRequest?.ms]);

  const errorMessage =
    enqueueError ??
    (!isRunning && !queuedEntry && recentEntry?.status === 'error'
      ? recentEntry.error || 'Anteprima non riuscita.'
      : null);

  const handleGenerate = async () => {
    setEnqueuing(true);
    setEnqueueError(null);
    try {
      const result = await startWorkflowPreviewJob(
        session,
        variant,
        revision,
        phase,
        analysisId,
        alternativeId,
      );
      if (result.status === 'done' && result.token) {
        setLocalToken(result.token);
      } else if (result.status === 'error') {
        setEnqueueError(result.error || 'Anteprima non riuscita.');
      }
      await queryClient.invalidateQueries({
        queryKey: ['library-state', session, variant],
      });
    } catch (err) {
      setEnqueueError(
        err instanceof Error
          ? err.message
          : 'Impossibile mettere in coda l’anteprima.',
      );
    } finally {
      setEnqueuing(false);
    }
  };

  const mediaUrl = effectiveToken
    ? workflowPreviewMediaUrl(session, variant, revision, effectiveToken)
    : null;
  const busy = enqueuing || isRunning || Boolean(queuedEntry);

  return (
    <aside className="wf-alt-preview" aria-label="Anteprima video configurazione">
      <div className="wf-alt-preview-box">
        {mediaUrl && !isRunning && !queuedEntry ? (
          <video
            ref={videoRef}
            key={mediaUrl}
            controls
            playsInline
            preload="metadata"
            src={mediaUrl}
          />
        ) : (
          <div className="wf-alt-preview-empty">
            {busy ? (
              <>
                <span className="wf-spinner" aria-hidden="true" />
                <span className="wf-alt-preview-hint">
                  {isRunning
                    ? 'Render FFmpeg in corso…'
                    : queuedEntry
                      ? `In coda (#${queuedEntry.position ?? 1})…`
                      : 'Invio in coda…'}
                </span>
                <span className="wf-alt-preview-hint" style={{ opacity: 0.78 }}>
                  Puoi cambiare schermata liberamente
                </span>
              </>
            ) : (
              <>
                <span className="wf-alt-preview-format mono">9:16 · 360×640</span>
                <button
                  type="button"
                  className="btn btn-primary btn-sm btn-wrap"
                  onClick={() => void handleGenerate()}
                >
                  {errorMessage ? 'Riprova anteprima' : 'Genera anteprima video'}
                </button>
                <span className="wf-alt-preview-hint">
                  In coda in background · non modifica la timeline
                </span>
              </>
            )}
          </div>
        )}
      </div>

      {mediaUrl && !isRunning && !queuedEntry ? (
        <div className="wf-alt-preview-meta">
          <span className="wf-muted mono" style={{ fontSize: '11.5px', whiteSpace: 'nowrap' }}>
            {durationLabel ? `${durationLabel} · ` : ''}360×640
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={busy}
            onClick={() => void handleGenerate()}
          >
            Rigenera
          </button>
        </div>
      ) : null}

      {errorMessage ? (
        <p className="wf-alt-preview-error" role="alert">
          {errorMessage}
        </p>
      ) : null}
    </aside>
  );
}
