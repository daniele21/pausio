// The single Player of an open editor: the proposal being edited, on its
// output clock. The detail sheet unmounts its own player while an editor is
// open, so there is only one active instance (plan §3.4).
import type { NodeLight } from '../api/v3';
import { useApi } from '../api/context';
import { useTreeActions } from '../app/actions';
import { useProject } from '../app/project';
import { Player9x16, type SeekRequest } from '../media/Player9x16';

export function EditorPlayer({ node, seek }: { node: NodeLight; seek: SeekRequest | null }) {
  const api = useApi();
  const { session, tree } = useProject();
  const actions = useTreeActions(session);
  const ready = node.preview.status === 'ready';
  return (
    <Player9x16
      title={node.title}
      seek={seek}
      sources={[
        {
          key: 'proposal',
          label: 'Proposta attuale',
          status: node.preview.status,
          url: ready ? api.mediaUrl(session, { node_id: node.node_id, kind: node.preview.kind ?? 'preview' }) : null,
          position: tree.queue.queued.find((item) => item.node_id === node.node_id)?.position,
          durationMs: node.metrics.duration_ms,
          onCreate: () => actions.render.mutate({ nodeIds: [node.node_id], kind: 'preview' }),
          creating: actions.render.isPending,
        },
      ]}
    />
  );
}
