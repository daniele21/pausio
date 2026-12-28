// «Mappa» (plan §3.3): the whole tree on request, Storie → Video finale.
// Clicking a proposal jumps to its step with the card highlighted.
import { useState } from 'react';
import type { NodeLight } from '../../api/v3';
import { useProject } from '../../app/project';
import { Icon } from '../../design/icons';
import { FullDrawer } from '../../design/overlays';
import { STEP_LABEL } from '../../domain/copy';
import { finalRows, finalState, shortLabel, type FinalState } from '../../domain/tree';
import './map.css';

const FINAL_TEXT: Record<FinalState, string> = {
  needs_preview: 'anteprima da creare',
  preview_running: 'anteprima in corso',
  preview_failed: 'anteprima non riuscita',
  ready_to_confirm: 'da confermare',
  reconfirm: 'da riconfermare',
  confirmed: 'confermato',
  exporting: 'in esportazione',
  exported: 'esportato',
  export_failed: 'export non riuscito',
};

const STATUS_TEXT: Record<NodeLight['status'], string> = {
  kept: 'portata avanti',
  proposed: 'da valutare',
  discarded: 'scartata',
};

export function TreeMap({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { index, goToStep } = useProject();
  const [showDiscarded, setShowDiscarded] = useState(true);
  if (!open) return null;
  const stories = (index.children.get(null) ?? []).filter((n) => n.stage === 'story');
  const finals = new Map(finalRows(index).map((row) => [row.leafId, finalState(row)]));

  const jump = (node: NodeLight) => {
    onClose();
    goToStep(node.stage, node.node_id);
  };

  return (
    <FullDrawer
      open
      onClose={onClose}
      title="Mappa del progetto"
      description="Tutti i percorsi, dalla storia al video finale. Tocca una proposta per aprirla nel suo step."
      toolbar={
        <label className="ps-map__toggle">
          <input type="checkbox" checked={showDiscarded} onChange={(e) => setShowDiscarded(e.target.checked)} />
          Mostra scartate
        </label>
      }
    >
      <p className="ps-map__legend">
        <span>
          <span className="ps-map__mark is-kept" aria-hidden="true">
            <Icon name="check" size={11} />
          </span>
          portata avanti
        </span>
        <span>
          <span className="ps-map__mark is-proposed" aria-hidden="true" />
          da valutare
        </span>
        <span>
          <span className="ps-map__mark is-discarded" aria-hidden="true">
            <Icon name="close" size={11} />
          </span>
          scartata
        </span>
      </p>
      {stories.length === 0 ? (
        <p className="ps-muted">Ancora nessuna storia: la mappa si riempie quando il Director propone.</p>
      ) : (
        <div className="ps-map">
          <div className="ps-map__columns" aria-hidden="true">
            {(['story', 'cut', 'look', 'sound'] as const).map((s) => (
              <span key={s}>{STEP_LABEL[s]}</span>
            ))}
            <span>Video finale</span>
          </div>
          <ul className="ps-map__level ps-map__level--root">
            {stories
              .filter((n) => showDiscarded || n.status !== 'discarded')
              .map((story) => (
                <MapBranch key={story.node_id} node={story} showDiscarded={showDiscarded} finals={finals} onJump={jump} />
              ))}
          </ul>
        </div>
      )}
    </FullDrawer>
  );
}

function MapBranch({
  node,
  showDiscarded,
  finals,
  onJump,
}: {
  node: NodeLight;
  showDiscarded: boolean;
  finals: Map<string, FinalState>;
  onJump: (node: NodeLight) => void;
}) {
  const { index } = useProject();
  const children = (index.children.get(node.node_id) ?? []).filter((c) => showDiscarded || c.status !== 'discarded');
  const showChildren = node.status === 'kept' && children.length > 0;
  const hiddenChildren = node.status !== 'kept' ? (index.children.get(node.node_id) ?? []).length : 0;
  const final = node.stage === 'sound' ? finals.get(node.node_id) : undefined;
  const label = shortLabel(index, node);
  return (
    <li className="ps-map__branch">
      <div className="ps-map__cell">
        <button
          type="button"
          className={['ps-map__node', `is-${node.status}`].join(' ')}
          onClick={() => onJump(node)}
          aria-label={`${STEP_LABEL[node.stage]}: ${label}, ${STATUS_TEXT[node.status]}${final ? `, video ${FINAL_TEXT[final]}` : ''}`}
        >
          <span className={['ps-map__mark', `is-${node.status}`].join(' ')} aria-hidden="true">
            {node.status === 'kept' && <Icon name="check" size={11} />}
            {node.status === 'discarded' && <Icon name="close" size={11} />}
          </span>
          <span className="ps-map__label">
            <span className="ps-map__name">{label}</span>
            {node.stage === 'story' && <span className="ps-map__sub">{node.title}</span>}
          </span>
        </button>
        {final && (
          <span className={['ps-map__final', `is-${final}`].join(' ')}>
            <span className="ps-map__final-dot" aria-hidden="true" />
            {FINAL_TEXT[final]}
          </span>
        )}
        {hiddenChildren > 0 && <span className="ps-map__hidden ps-num">+{hiddenChildren} nascoste</span>}
      </div>
      {showChildren && (
        <ul className="ps-map__level">
          {children.map((child) => (
            <MapBranch key={child.node_id} node={child} showDiscarded={showDiscarded} finals={finals} onJump={onJump} />
          ))}
        </ul>
      )}
    </li>
  );
}
