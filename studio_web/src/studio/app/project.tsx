// Per-project context: the tree from the query cache plus UI-only signals
// (which proposals just arrived, which card to highlight, open dialogs).
import { createContext, useContext } from 'react';
import type { NodeLight, Stage, Step, TreeProjection } from '../api/v3';
import type { TreeIndex } from '../domain/tree';

export interface AskInit {
  stage: Stage;
  /** Parent (kind proposals) or proposal to redo (kind variant); null = whole step. */
  targetId: string | null;
  kind: 'proposals' | 'variant';
  /** Optional: proposal the dialog was opened from, to offer both kinds. */
  fromNodeId?: string;
}

export interface ProjectContextValue {
  session: string;
  tree: TreeProjection;
  index: TreeIndex;
  fresh: ReadonlySet<string>;
  markSeen: (ids: string[]) => void;
  highlight: { id: string; nonce: number } | null;
  clearHighlight: () => void;
  openNode: (node: NodeLight | string) => void;
  goToStep: (step: Step, highlightId?: string) => void;
  askDirector: (init: AskInit) => void;
  openMap: () => void;
}

export const ProjectContext = createContext<ProjectContextValue | null>(null);

export function useProject(): ProjectContextValue {
  const ctx = useContext(ProjectContext);
  if (!ctx) throw new Error('useProject fuori da ProjectContext');
  return ctx;
}
