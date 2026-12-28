// L1 card: static thumbnail, title, one-line reason, max two metrics, badge,
// blocking warning only, and a separate «Porta avanti» toggle (aria-pressed).
// The whole card opens the detail through a stretched title button.
import { useId } from 'react';
import type { NodeLight } from '../../api/v3';
import { Icon, type IconName } from '../../design/icons';
import { Badge, Chip } from '../../design/primitives';
import { formatDuration } from '../../domain/format';
import { blockingWarning, cardMetrics } from '../../domain/metrics';

const STAGE_GLYPH: Record<NodeLight['stage'], IconName> = {
  story: 'film',
  cut: 'compare',
  look: 'spark',
  sound: 'queue',
};

export function ProposalCard({
  node,
  fresh,
  highlighted,
  pending,
  onOpen,
  onToggleKeep,
  onDiscard,
}: {
  node: NodeLight;
  fresh: boolean;
  highlighted: boolean;
  pending: boolean;
  onOpen: () => void;
  onToggleKeep: () => void;
  onDiscard: () => void;
}) {
  const titleId = useId();
  const summaryId = useId();
  const kept = node.status === 'kept';
  const warning = blockingWarning(node);
  const metrics = cardMetrics(node);
  const previewReady = node.preview.status === 'ready';
  return (
    <article
      className={['ps-pcard', kept ? 'is-kept' : '', highlighted ? 'is-highlighted' : '', fresh ? 'is-fresh' : ''].join(' ')}
      data-card-id={node.node_id}
      tabIndex={-1}
      aria-labelledby={titleId}
      aria-describedby={summaryId}
    >
      <div className="ps-pcard__top">
        <div className={['ps-pcard__thumb', `ps-pcard__thumb--${node.stage}`].join(' ')} aria-hidden="true">
          <Icon name={STAGE_GLYPH[node.stage]} size={18} />
          {previewReady && (
            <span className="ps-pcard__thumb-play">
              <Icon name="play" size={12} />
            </span>
          )}
          <span className="ps-pcard__thumb-time ps-num">{formatDuration(node.metrics.duration_ms)}</span>
        </div>
        <div className="ps-pcard__main">
          {(node.recommended || fresh || node.origin === 'author' || node.stale.brief || node.stale.takes || node.derived_from) && (
            <div className="ps-pcard__badges">
              {node.recommended && (
                <Badge tone="accent" icon="star">
                  Consigliata
                </Badge>
              )}
              {fresh && <Badge tone="info">Nuova</Badge>}
              {node.origin === 'author' && <Badge>Creata da te</Badge>}
              {node.derived_from && <Badge>Derivata</Badge>}
              {node.stale.brief && <Badge>Brief precedente</Badge>}
              {node.stale.takes && <Badge tone="warning">Girato cambiato</Badge>}
            </div>
          )}
          <h3 className="ps-pcard__title" id={titleId}>
            <button type="button" className="ps-pcard__open" onClick={onOpen}>
              {node.title}
            </button>
          </h3>
          <p className="ps-pcard__summary" id={summaryId}>
            {node.summary}
          </p>
          <p className="ps-pcard__metrics ps-num">
            {metrics.map((m, i) => (
              <span key={i}>{m}</span>
            ))}
          </p>
        </div>
      </div>
      {warning && (
        <Chip tone="warning" icon="alert" className="ps-pcard__warning">
          {warning.message}
          {warning.more > 0 ? ` (+${warning.more})` : ''}
        </Chip>
      )}
      <div className="ps-pcard__actions">
        <button
          type="button"
          className={['ps-keep', kept ? 'is-on' : ''].join(' ')}
          aria-pressed={kept}
          disabled={pending}
          onClick={onToggleKeep}
          aria-describedby={titleId}
        >
          <span className="ps-keep__box" aria-hidden="true">
            {kept && <Icon name="check" size={14} />}
          </span>
          Porta avanti
        </button>
        <button type="button" className="ps-pcard__discard" onClick={onDiscard} disabled={pending} aria-describedby={titleId}>
          Scarta
        </button>
      </div>
    </article>
  );
}

export function DiscardedRow({ node, onOpen, onRestore, pending }: { node: NodeLight; onOpen: () => void; onRestore: () => void; pending: boolean }) {
  const titleId = useId();
  return (
    <li className="ps-discarded" data-discarded-id={node.node_id}>
      <div className="ps-discarded__text">
        <button type="button" className="ps-discarded__title" id={titleId} onClick={onOpen}>
          {node.title}
        </button>
        <span className="ps-discarded__summary">{node.summary}</span>
      </div>
      <button type="button" className="ps-discarded__restore" onClick={onRestore} disabled={pending} aria-describedby={titleId}>
        <Icon name="restore" size={16} />
        Ripristina
      </button>
    </li>
  );
}
