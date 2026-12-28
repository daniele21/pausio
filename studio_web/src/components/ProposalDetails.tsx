interface ProposalDetailsProps {
  classic: boolean;
  detail: { rationale: string; tradeoffs: string };
  heading: string;
}

export function ProposalDetails({ classic, detail, heading }: ProposalDetailsProps) {
  if (!detail.rationale && !detail.tradeoffs) return null;
  const explanation = (
    <>
      {detail.rationale ? (
        <div className="wf-detail-section">
          <h3 className="wf-section-label">{heading}</h3>
          <p className="wf-secondary" style={{ margin: 0 }}>{detail.rationale}</p>
        </div>
      ) : null}
      {detail.tradeoffs ? (
        <div className="wf-detail-section">
          <h3 className="wf-section-label">Compromessi</h3>
          <p className="wf-muted" style={{ margin: 0 }}>{detail.tradeoffs}</p>
        </div>
      ) : null}
    </>
  );
  if (classic) return explanation;
  return (
    <details className="wf-secondary">
      <summary style={{ cursor: 'pointer' }}>Motivazioni e compromessi</summary>
      {explanation}
    </details>
  );
}

// A preview never changes either the pending choice or the saved one.
export function ChoiceBadge({ picked, saved }: { picked: boolean; saved: boolean }) {
  if (!picked && !saved) return null;
  return (
    <span className={picked && saved ? 'pill pill-selected' : 'pill pill-accent'}>
      {picked ? (saved ? 'Salvata ✓' : 'Da salvare') : 'Da rimuovere'}
    </span>
  );
}
