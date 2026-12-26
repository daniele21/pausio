import { useEffect, useRef, useState } from 'react';
import {
  fetchLibraryState,
  fetchWorkflowAlternative,
  startWorkflowPreviewJob,
  workflowPreviewMediaUrl,
} from '../api/client';
import type { EditablePhaseKey } from '../api/types';

interface AlternativePreviewProps {
  session: string;
  variant: string;
  revision: number;
  phase: EditablePhaseKey;
  analysisId: string;
  alternativeId: string;
  initialToken?: string | null;
}

export function AlternativePreview({
  session,
  variant,
  revision,
  phase,
  analysisId,
  alternativeId,
  initialToken,
}: AlternativePreviewProps) {
  const key = `${session}:${variant}:${revision}:${phase}:${analysisId}:${alternativeId}`;
  const [token, setToken] = useState<string | null>(initialToken ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);
  const keyRef = useRef(key);

  const stopPolling = () => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  useEffect(() => {
    keyRef.current = key;
    stopPolling();
    setToken(initialToken ?? null);
    setBusy(false);
    setError(null);
    return stopPolling;
  }, [key]);

  useEffect(() => {
    if (initialToken && !busy) {
      setToken(initialToken);
    }
  }, [initialToken, busy]);

  const handleGenerate = async () => {
    const activeKey = key;
    stopPolling();
    setBusy(true);
    setError(null);
    try {
      const started = await startWorkflowPreviewJob(
        session,
        variant,
        revision,
        phase,
        analysisId,
        alternativeId,
      );
      if (keyRef.current !== activeKey) return;
      if (started.status === 'done' && started.token) {
        setToken(started.token);
        setBusy(false);
        return;
      }
      if (started.status === 'error') {
        setError(started.error || 'Anteprima non riuscita.');
        setBusy(false);
        return;
      }
      pollRef.current = window.setInterval(async () => {
        try {
          const lib = await fetchLibraryState(session, variant);
          if (keyRef.current !== activeKey) {
            stopPolling();
            return;
          }
          const job = lib.job;
          if (job?.kind === 'workflow-preview' && job.status === 'done') {
            stopPolling();
            if (job.token) {
              setToken(job.token);
            } else {
              const detail = await fetchWorkflowAlternative(
                session,
                variant,
                analysisId,
                alternativeId,
              );
              if (keyRef.current === activeKey) {
                setToken(detail.preview_token ?? null);
                if (!detail.preview_token) {
                  setError('Anteprima completata ma non trovata. Riprova.');
                }
              }
            }
            setBusy(false);
          } else if (job?.kind === 'workflow-preview' && job.status === 'error') {
            stopPolling();
            setError(job.error || 'Anteprima non riuscita.');
            setBusy(false);
          } else if (job?.status === 'idle') {
            stopPolling();
            setBusy(false);
          }
        } catch (err) {
          stopPolling();
          if (keyRef.current === activeKey) {
            setError(
              err instanceof Error
                ? err.message
                : 'Errore nel controllo stato anteprima.',
            );
            setBusy(false);
          }
        }
      }, 1000);
    } catch (err) {
      if (keyRef.current === activeKey) {
        setError(
          err instanceof Error
            ? err.message
            : 'Impossibile avviare il render dell’anteprima.',
        );
        setBusy(false);
      }
    }
  };

  const mediaUrl = token
    ? workflowPreviewMediaUrl(session, variant, revision, token)
    : null;

  return (
    <aside className="wf-alt-preview" aria-label="Anteprima video configurazione">
      <div className="wf-alt-preview-box">
        {mediaUrl ? (
          <video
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
                  Render FFmpeg in corso…
                </span>
              </>
            ) : (
              <>
                <span className="wf-alt-preview-format mono">9:16 · 360×640</span>
                <button
                  type="button"
                  className="btn btn-primary btn-sm btn-wrap"
                  onClick={handleGenerate}
                >
                  Genera anteprima video
                </button>
                <span className="wf-alt-preview-hint">
                  Render reale · non modifica la timeline
                </span>
              </>
            )}
          </div>
        )}
      </div>

      {mediaUrl ? (
        <div className="wf-alt-preview-meta">
          <span className="wf-muted" style={{ fontSize: '11.5px' }}>
            360×640 · non applicata
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={busy}
            onClick={handleGenerate}
          >
            {busy ? 'Aggiorno…' : 'Rigenera'}
          </button>
        </div>
      ) : null}

      {error ? (
        <p className="wf-alt-preview-error" role="alert">
          {error}
        </p>
      ) : null}
    </aside>
  );
}
