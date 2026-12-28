// Render queue indicator: «⟳ 1 in coda», with the real items and «Annulla».
import type { TreeProjection } from '../api/v3';
import { Icon } from '../design/icons';
import { Menu, type MenuItem } from '../design/overlays';
import { useMediaQuery } from '../design/Stepper';
import { RENDER_KIND_LABEL } from '../domain/copy';
import { pathLabel, type TreeIndex } from '../domain/tree';
import { useTreeActions } from './actions';

export function QueueIndicator({ tree, index }: { tree: TreeProjection; index: TreeIndex }) {
  const actions = useTreeActions(tree.session);
  const compact = useMediaQuery('(max-width: 720px)');
  const items = [...(tree.queue.active ? [tree.queue.active] : []), ...tree.queue.queued];
  // Exports may be queue items (kind «export») or only visible on the finals.
  const queuedExports = new Set(items.filter((i) => i.kind === 'export').map((i) => i.node_id));
  const exporting = tree.finals.filter(
    (f) => (f.export.status === 'queued' || f.export.status === 'running') && !queuedExports.has(f.leaf_node_id),
  );
  const total = items.length + exporting.length;
  if (total === 0) return null;

  const label = (nodeId: string) => {
    const final = tree.finals.find((f) => f.leaf_node_id === nodeId);
    const node = index.byId.get(nodeId);
    return final && !node ? final.title : node ? pathLabel(index, node) : 'Proposta';
  };

  const menuItems: MenuItem[] = items.map((item) => ({
    key: item.item_id,
    icon: 'close',
    label: `Annulla: ${RENDER_KIND_LABEL[item.kind]} · ${label(item.node_id)}`,
    description: item.status === 'running' ? 'In corso' : `In coda, posizione ${item.position}`,
    onSelect: () => actions.cancelRender.mutate(item.item_id),
  }));

  return (
    <Menu
      label="Coda dei render"
      className="ps-queue-menu"
      header={
        <div className="ps-queue__panel">
          <strong>Render in corso e in coda</strong>
          <p className="ps-muted">Un lavoro pesante alla volta. Le anteprime identiche si fanno una volta sola.</p>
          {exporting.length > 0 && (
            <ul>
              {exporting.map((f) => (
                <li key={f.leaf_node_id}>
                  Export · {f.title}
                  {f.export.started_by === 'director' ? ' · avviato dal Director' : ''}
                </li>
              ))}
            </ul>
          )}
        </div>
      }
      items={menuItems}
      trigger={(props) => (
        <button {...props} type="button" className="ps-queue" aria-label={`Coda: ${total} ${total === 1 ? 'lavoro' : 'lavori'}`}>
          <Icon name="refresh" size={16} className="ps-queue__spin" />
          <span className="ps-num">{compact ? total : `${total} in coda`}</span>
        </button>
      )}
    />
  );
}
