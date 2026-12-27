import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { restoreWorkflowAnalysis, sendCommandBatch } from '../api/client';
import type { PhaseKey, WorkflowState } from '../api/types';

export interface QuickCutUndoState {
  phase: PhaseKey;
  text: string;
  previousAnalysisId?: string;
  commandsCount?: number;
  jumpToAudio?: boolean;
}

interface QuickCutBannerProps {
  workflow: WorkflowState;
  revision?: number;
  notice: QuickCutUndoState | null;
  onDismiss: () => void;
  onGoToAudio?: () => void;
}

export function QuickCutBanner({
  workflow,
  revision,
  notice,
  onDismiss,
  onGoToAudio,
}: QuickCutBannerProps) {
  const queryClient = useQueryClient();
  const [undoing, setUndoing] = useState(false);
  const [error, setError] = useState('');

  if (!notice) return null;

  async function handleUndo() {
    if (!notice) return;
    setUndoing(true);
    setError('');
    try {
      if (notice.phase === 'review') {
        const count = Math.max(1, notice.commandsCount ?? 1);
        await sendCommandBatch(
          workflow.session,
          workflow.variant,
          revision ?? workflow.revision,
          Array.from({ length: count }, () => ({ type: 'history.undo', payload: {} })),
        );
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['library-state'] }),
          queryClient.invalidateQueries({ queryKey: ['workflow-state'] }),
        ]);
      } else if (notice.previousAnalysisId) {
        const res = await restoreWorkflowAnalysis({
          session: workflow.session,
          variant: workflow.variant,
          workflow_version: workflow.workflow_version,
          revision: workflow.revision,
          analysis_id: notice.previousAnalysisId,
        });
        queryClient.setQueryData(
          ['workflow-state', workflow.session, workflow.variant],
          res.workflow,
        );
        void queryClient.invalidateQueries({ queryKey: ['workflow-alternative'] });
      }
      onDismiss();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Annullamento non riuscito.');
    } finally {
      setUndoing(false);
    }
  }

  return (
    <div className="wf-banner wf-banner-info wf-banner-compact qcd-undo-banner" role="status">
      <span className="wf-banner-text">
        {notice.text}
        {error ? <strong style={{ color: 'var(--danger)', marginLeft: '8px' }}>{error}</strong> : null}
      </span>
      <div className="cut-actions" style={{ marginLeft: 'auto', flexShrink: 0 }}>
        {notice.jumpToAudio && onGoToAudio ? (
          <button
            type="button"
            className="btn btn-outline btn-sm"
            onClick={() => {
              onDismiss();
              onGoToAudio();
            }}
          >
            Vai in Fase 2 · Audio →
          </button>
        ) : null}
        {(notice.phase === 'review' || notice.previousAnalysisId) ? (
          <button
            type="button"
            className="btn btn-outline btn-sm"
            disabled={undoing}
            onClick={() => void handleUndo()}
          >
            {undoing ? 'Annullo…' : '↶ Annulla'}
          </button>
        ) : null}
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          aria-label="Chiudi avviso"
          onClick={onDismiss}
        >
          ✕
        </button>
      </div>
    </div>
  );
}
