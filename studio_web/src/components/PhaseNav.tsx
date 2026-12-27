import type {
  PhaseKey,
  PhaseStatus,
  PreviewQueueState,
  WorkflowState,
} from '../api/types';
import { PHASE_LABELS, PHASE_STATUS_LABELS } from '../utils/format';

const PHASE_ORDER: PhaseKey[] = ['content', 'audio', 'video', 'review'];

interface PhaseNavProps {
  workflow: WorkflowState;
  viewingPhase: PhaseKey;
  previewQueue?: PreviewQueueState | null;
  onSelectPhase: (phase: PhaseKey) => void;
  onOpenBrief: () => void;
  onOpenHistory: () => void;
}

function statusPillClass(status: PhaseStatus): string {
  switch (status) {
    case 'selected':
      return 'pill pill-selected';
    case 'ready':
    case 'review':
      return 'pill pill-review';
    case 'analyzing':
      return 'pill pill-analyzing';
    case 'stale':
    case 'failed':
      return 'pill pill-stale';
    case 'blocked':
    default:
      return 'pill pill-blocked';
  }
}

export function PhaseNav({
  workflow,
  viewingPhase,
  previewQueue,
  onSelectPhase,
  onOpenBrief,
  onOpenHistory,
}: PhaseNavProps) {
  const archivedCount = workflow.archived_analyses?.length ?? 0;
  const activeCount = previewQueue?.active ? 1 : 0;
  const queuedCount = previewQueue?.queued?.length ?? 0;
  const totalPending = activeCount + queuedCount;
  const activePhase = workflow.active_phase;
  const hasBrief = Boolean(
    workflow.brief &&
      (workflow.brief.thesis ||
        workflow.brief.audience ||
        workflow.brief.takeaway),
  );

  return (
    <nav className="wf-phase-bar" aria-label="Fasi del workflow editoriale">
      <div className="wf-phase-row">
        <div className="wf-stepper" role="tablist" aria-label="Sequenza fasi">
          {PHASE_ORDER.map((key) => {
            const meta = PHASE_LABELS[key];
            const status = workflow.phases[key].status;
            const isActiveView = viewingPhase === key;
            const classes = [
              'wf-step-btn',
              isActiveView ? 'is-active' : '',
              status === 'selected' ? 'is-selected' : '',
              status === 'stale' || status === 'failed' ? 'is-stale' : '',
            ]
              .filter(Boolean)
              .join(' ');

            return (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={isActiveView}
                className={classes}
                onClick={() => onSelectPhase(key)}
              >
                <span className="wf-step-title">
                  <span className="wf-step-num tabular">{meta.number}</span> ·{' '}
                  {meta.title}
                </span>
                <span className={statusPillClass(status)}>
                  {PHASE_STATUS_LABELS[status]}
                </span>
              </button>
            );
          })}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          {totalPending > 0 ? (
            <span
              className="wf-queue-pill"
              role="status"
              title={`${activeCount} anteprima in render, ${queuedCount} in coda`}
            >
              <span className="wf-spinner wf-spinner-sm" aria-hidden="true" />
              <span>
                {queuedCount > 0
                  ? `Anteprime: ${activeCount} attiva · ${queuedCount} in coda`
                  : 'Anteprima in render'}
              </span>
            </span>
          ) : null}
          {viewingPhase !== activePhase ? (
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => onSelectPhase(activePhase)}
            >
              Torna a {PHASE_LABELS[activePhase].title}
            </button>
          ) : null}
          <button
            type="button"
            className="btn btn-outline btn-sm"
            onClick={onOpenHistory}
          >
            {archivedCount > 0 ? `Storico (${archivedCount})` : 'Storico'}
          </button>
          <button
            type="button"
            className={`btn ${hasBrief ? 'btn-outline' : 'btn-keep'} btn-sm`}
            onClick={onOpenBrief}
          >
            {hasBrief ? 'Brief' : 'Compila Brief'}
          </button>
        </div>
      </div>
    </nav>
  );
}
