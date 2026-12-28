// L2 «Capire» (plan §3.2): one player (Proposta / Originale / Confronto),
// the Director's reasons, step-specific content, «Confronta con…», a request
// for a new version, «Modifica…» (L3 editor, only where one applies) and
// «Dettagli tecnici» (L3) collapsed. The status comes from the tree projection
// so it always matches the board.
import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useApi } from '../../api/context';
import { qk, useNodeDetail } from '../../api/queries';
import type { NodeDetail, NodeLight, NodeSection, Stage } from '../../api/v3';
import { errorMessage, useTreeActions } from '../../app/actions';
import { useProject } from '../../app/project';
import { Icon } from '../../design/icons';
import { SideSheet } from '../../design/overlays';
import { Badge, Button, Disclosure, EmptyState, Skeleton, StatusBanner } from '../../design/primitives';
import { STEP_LABEL } from '../../domain/copy';
import { formatDuration, relativeTime } from '../../domain/format';
import { cardMetrics } from '../../domain/metrics';
import { pathLabel } from '../../domain/tree';
import { NodeEditor, editorFor, type EditorKind } from '../../editors';
import { Player9x16, type PlayerSource, type SeekRequest } from '../../media/Player9x16';
import { ComparePanel } from './ComparePanel';
import { StageContent } from './StageContent';
import { TechnicalDetails } from './TechnicalDetails';
import './detail.css';

export const SECTIONS_FOR: Record<Stage, NodeSection[]> = {
  story: ['text', 'clips', 'metrics', 'preview'],
  cut: ['clips', 'joins', 'cuts', 'metrics', 'preview'],
  look: ['beats', 'metrics', 'preview'],
  sound: ['events', 'metrics', 'preview'],
};

export function ProposalDetail({ nodeId, onClose }: { nodeId: string | null; onClose: () => void }) {
  const { index } = useProject();
  const node = nodeId ? index.byId.get(nodeId) : undefined;
  if (!nodeId) return null;
  if (!node) {
    return (
      <SideSheet open onClose={onClose} title="Proposta non trovata" label="Dettaglio proposta">
        <EmptyState icon="alert" title="Questa proposta non esiste in questo progetto">
          Il link potrebbe essere vecchio o di un altro progetto.
        </EmptyState>
      </SideSheet>
    );
  }
  return <DetailSheet key={node.node_id} node={node} onClose={onClose} />;
}

function DetailSheet({ node, onClose }: { node: NodeLight; onClose: () => void }) {
  const { session, index, askDirector, markSeen, goToStep } = useProject();
  const api = useApi();
  const actions = useTreeActions(session);
  const detail = useNodeDetail(session, node.node_id, SECTIONS_FOR[node.stage]);
  const [seek, setSeek] = useState<SeekRequest | null>(null);
  const [compareWith, setCompareWith] = useState<string>('');
  const [editing, setEditing] = useState<EditorKind | null>(null);
  const parent = node.parent_id ? index.byId.get(node.parent_id) : undefined;
  const derivedFrom = node.derived_from ? index.byId.get(node.derived_from) : undefined;
  const other = compareWith ? index.byId.get(compareWith) : undefined;
  const kept = node.status === 'kept';
  const editor = editorFor(node, parent, detail.data);

  useEffect(() => {
    markSeen([node.node_id]);
  }, [markSeen, node.node_id]);

  const renderNode = (target: NodeLight) => actions.render.mutate({ nodeIds: [target.node_id], kind: 'preview' });

  const sources: PlayerSource[] = [
    {
      key: 'proposal',
      label: 'Proposta',
      status: node.preview.status,
      url: node.preview.status === 'ready' ? api.mediaUrl(session, { node_id: node.node_id, kind: node.preview.kind ?? 'preview' }) : null,
      position: queuePosition(index.tree, node.node_id),
      durationMs: node.metrics.duration_ms,
      onCreate: () => renderNode(node),
      creating: actions.render.isPending,
    },
  ];
  if (parent && parent.preview.status === 'ready') {
    sources.push({
      key: 'original',
      label: 'Originale',
      status: 'ready',
      url: api.mediaUrl(session, { node_id: parent.node_id, kind: parent.preview.kind ?? 'preview' }),
      durationMs: parent.metrics.duration_ms,
    });
  }
  if (other) {
    sources.push({
      key: `compare-${other.node_id}`,
      label: `Confronto: ${other.title}`,
      status: other.preview.status,
      url: other.preview.status === 'ready' ? api.mediaUrl(session, { node_id: other.node_id, kind: other.preview.kind ?? 'preview' }) : null,
      position: queuePosition(index.tree, other.node_id),
      durationMs: other.metrics.duration_ms,
      onCreate: () => renderNode(other),
      creating: actions.render.isPending,
    });
  }

  const subtitle = (
    <>
      {STEP_LABEL[node.stage]}
      {parent ? ` · ${pathLabel(index, parent)}` : ''}
    </>
  );

  return (
    <SideSheet
      open
      onClose={onClose}
      label={`Dettaglio: ${node.title}`}
      title={node.title}
      subtitle={subtitle}
      footer={
        <>
          {node.status === 'discarded' ? (
            <Button variant="secondary" icon="restore" onClick={() => actions.setStatus(node, 'proposed')} disabled={actions.statusPending}>
              Ripristina
            </Button>
          ) : (
            <Button variant="quiet" onClick={() => actions.setStatus(node, 'discarded')} disabled={actions.statusPending}>
              Scarta
            </Button>
          )}
          <button
            type="button"
            className={['ps-keep', 'ps-keep--sheet', kept ? 'is-on' : ''].join(' ')}
            aria-pressed={kept}
            disabled={actions.statusPending}
            onClick={() => actions.toggleKeep(node)}
          >
            <span className="ps-keep__box" aria-hidden="true">
              {kept && <Icon name="check" size={14} />}
            </span>
            Porta avanti
          </button>
        </>
      }
    >
      <div className="ps-detail__status">
        {node.recommended && (
          <Badge tone="accent" icon="star">
            Consigliata
          </Badge>
        )}
        <Badge tone={kept ? 'keep' : node.status === 'discarded' ? 'danger' : 'neutral'} icon={kept ? 'check' : undefined}>
          {kept ? 'Portata avanti' : node.status === 'discarded' ? 'Scartata' : 'Da valutare'}
        </Badge>
        <span className="ps-detail__origin">
          {node.origin === 'director' ? 'Proposta dal Director' : node.origin === 'author' ? 'Creata da te' : 'Importata'} · {relativeTime(node.created_at)}
        </span>
      </div>

      {derivedFrom && (
        <p className="ps-detail__derived">
          Derivata da <strong>«{derivedFrom.title}»</strong>
        </p>
      )}

      <div className="ps-detail__media">
        {/* One active player: the editor brings its own while it is open. */}
        {editing ? <div className="ps-detail__player-off" aria-hidden="true" /> : <Player9x16 sources={sources} title={node.title} seek={seek} />}
        <ul className="ps-detail__metrics ps-num" aria-label="Metriche">
          {cardMetrics(node).map((m) => (
            <li key={m}>{m}</li>
          ))}
          {node.stage !== 'story' && node.stage !== 'cut' && <li>{formatDuration(node.metrics.duration_ms)}</li>}
          {node.stage === 'cut' && node.metrics.joins_count !== undefined && (
            <li>
              {node.metrics.joins_count} raccordi{node.metrics.risky_joins ? `, ${node.metrics.risky_joins} da ascoltare` : ''}
            </li>
          )}
        </ul>
      </div>

      {node.warnings.map((w) => (
        <StatusBanner key={`${w.code}-${w.output_ms ?? ''}`} tone={w.severity === 'error' ? 'danger' : 'warning'} title={w.message}>
          {w.output_ms !== undefined && (
            <button type="button" className="ps-linkbtn" onClick={() => setSeek({ ms: w.output_ms ?? 0, nonce: Date.now() })} disabled={node.preview.status !== 'ready'}>
              Vai a {formatDuration(w.output_ms)}
            </button>
          )}
        </StatusBanner>
      ))}

      {detail.isLoading && <Skeleton lines={4} />}
      {detail.isError && (
        <StatusBanner
          tone="danger"
          title="Dettaglio non disponibile"
          actions={
            <Button size="sm" variant="secondary" icon="refresh" onClick={() => detail.refetch()}>
              Riprova
            </Button>
          }
        >
          {errorMessage(detail.error)}
        </StatusBanner>
      )}
      {detail.data && <Reasons detail={detail.data} />}
      {detail.data && (
        <StageContent
          node={node}
          detail={detail.data}
          canSeek={node.preview.status === 'ready'}
          onSeek={(ms) => setSeek({ ms, nonce: Date.now() })}
          onCreatePreview={() => renderNode(node)}
        />
      )}

      <ComparePanel node={node} value={compareWith} onChange={setCompareWith} />

      <div className="ps-detail__ask">
        {editor.kind && (
          <Button variant="secondary" onClick={() => setEditing(editor.kind)} aria-haspopup="dialog">
            Modifica…
          </Button>
        )}
        <Button
          variant="secondary"
          icon="chat"
          onClick={() => askDirector({ stage: node.stage, targetId: node.node_id, kind: 'variant', fromNodeId: node.node_id })}
        >
          Chiedi una nuova versione al Director
        </Button>
      </div>
      {!editor.kind && editor.reason && <p className="ps-detail__note">{editor.reason}</p>}
      {editing && (
        <NodeEditor
          kind={editing}
          node={node}
          onClose={() => setEditing(null)}
          onCreated={({ newNodeId }) => {
            setEditing(null);
            // Close the sheet and select the new proposal on its board.
            goToStep(node.stage, newNodeId);
          }}
        />
      )}

      {detail.data && (
        <Disclosure summary="Dettagli tecnici">
          <TechnicalDetails node={node} detail={detail.data} />
        </Disclosure>
      )}
    </SideSheet>
  );
}

function Reasons({ detail }: { detail: NodeDetail }) {
  if (!detail.rationale && !detail.tradeoffs && !detail.limitations) return null;
  return (
    <section className="ps-detail__section" aria-label="Perché">
      {detail.rationale && (
        <p>
          <strong>Perché:</strong> {detail.rationale}
        </p>
      )}
      {detail.tradeoffs && (
        <p className="ps-secondary">
          <strong>Compromesso:</strong> {detail.tradeoffs}
        </p>
      )}
      {detail.limitations && (
        <p className="ps-secondary">
          <strong>Limiti:</strong> {detail.limitations}
        </p>
      )}
    </section>
  );
}

function queuePosition(tree: { queue: { queued: { node_id: string; position: number }[] } }, nodeId: string): number | undefined {
  return tree.queue.queued.find((item) => item.node_id === nodeId)?.position;
}

export function useReadiness(session: string, nodeId: string | null, enabled: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: qk.readiness(session, nodeId ?? ''),
    enabled: enabled && Boolean(nodeId),
    queryFn: () => api.getReadiness(session, nodeId ?? ''),
  });
}
