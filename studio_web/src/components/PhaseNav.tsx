import type { PhaseKey, PhaseStatus, WorkflowState } from '../api/types';
import { PHASE_LABELS, PHASE_STATUS_LABELS } from '../utils/format';

const PHASE_ORDER: PhaseKey[] = ['content', 'audio', 'video', 'review'];

interface PhaseNavProps {
  workflow: WorkflowState;
  viewingPhase: PhaseKey;
  onSelectPhase: (phase: PhaseKey) => void;
  onOpenBrief: () => void;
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
  onSelectPhase,
  onOpenBrief,
}: PhaseNavProps) {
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

        <button
          type="button"
          className={`btn ${hasBrief ? 'btn-outline' : 'btn-keep'} btn-sm`}
          onClick={onOpenBrief}
        >
          {hasBrief ? 'Brief' : 'Compila Brief'}
        </button>
      </div>

      <div className="wf-guidance" role="status">
        <span className="wf-banner-text">
          <strong>Prossimo passo:</strong>{' '}
          {workflow.next_action ||
            `Procedi con la fase ${PHASE_LABELS[activePhase].title}.`}
        </span>
        {viewingPhase !== activePhase ? (
          <button
            type="button"
            className="btn btn-outline btn-sm"
            onClick={() => onSelectPhase(activePhase)}
          >
            Vai alla fase attiva ({PHASE_LABELS[activePhase].title})
          </button>
        ) : null}
      </div>
    </nav>
  );
}
