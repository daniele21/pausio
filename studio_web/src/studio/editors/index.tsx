// Which L3 editor applies to a proposal, and the host that opens it. The
// detail sheet shows «Modifica…» only when `editorFor` returns an editor: no
// control for an edit Pausio cannot make (plan §3.2, «no fake controls»).
import type { NodeDetail, NodeLight } from '../api/v3';
import type { CreatedDerived } from './deriveFlow';
import { LookEditor } from './LookEditor';
import { SoundEditor, hasEditableSound } from './SoundEditor';
import { TextCutEditor } from './TextCutEditor';

export type EditorKind = 'text' | 'look' | 'sound';

export type EditorAvailability = { kind: EditorKind } | { kind: null; reason: string | null };

export function editorFor(node: NodeLight, parent: NodeLight | undefined, detail: NodeDetail | undefined): EditorAvailability {
  if (node.parent_id && parent?.status !== 'kept') {
    return { kind: null, reason: parent ? `Per modificarla porta avanti prima «${parent.title}».` : null };
  }
  switch (node.stage) {
    case 'story':
    case 'cut':
      return { kind: 'text' };
    case 'look':
      return { kind: 'look' };
    case 'sound':
      if (!detail) return { kind: null, reason: null };
      return hasEditableSound(detail.payload)
        ? { kind: 'sound' }
        : { kind: null, reason: 'Non ci sono suoni piazzati da regolare. Per aggiungerne, chiedi una nuova versione al Director.' };
  }
}

export function NodeEditor({ kind, node, onClose, onCreated }: { kind: EditorKind; node: NodeLight; onClose: () => void; onCreated: (created: CreatedDerived) => void }) {
  if (kind === 'text') return <TextCutEditor node={node} onClose={onClose} onCreated={onCreated} />;
  if (kind === 'look') return <LookEditor node={node} onClose={onClose} onCreated={onCreated} />;
  return <SoundEditor node={node} onClose={onClose} onCreated={onCreated} />;
}

export type { CreatedDerived } from './deriveFlow';
