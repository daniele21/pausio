// Pure derivations over the server's TreeProjection. Nothing here is stored:
// the tree in the query cache is the only source of truth for statuses.
import { PARENT_STAGE, STAGES, type DirectorRequest, type FinalVideo, type NodeLight, type Stage, type Step, type TreeProjection } from '../api/v3';
import { STEP_ORDER } from './copy';

export interface TreeIndex {
  tree: TreeProjection;
  byId: Map<string, NodeLight>;
  children: Map<string | null, NodeLight[]>;
  storyLetter: Map<string, string>;
}

/** Order used everywhere for siblings: recommended first, then the Director's rank. */
export function compareProposals(a: NodeLight, b: NodeLight): number {
  if (a.recommended !== b.recommended) return a.recommended ? -1 : 1;
  if (a.rank !== b.rank) return a.rank - b.rank;
  if (a.created_at !== b.created_at) return a.created_at - b.created_at;
  return a.node_id.localeCompare(b.node_id);
}

function byRank(a: NodeLight, b: NodeLight): number {
  if (a.rank !== b.rank) return a.rank - b.rank;
  if (a.created_at !== b.created_at) return a.created_at - b.created_at;
  return a.node_id.localeCompare(b.node_id);
}

export function indexTree(tree: TreeProjection): TreeIndex {
  const byId = new Map<string, NodeLight>();
  const children = new Map<string | null, NodeLight[]>();
  for (const node of tree.nodes) {
    byId.set(node.node_id, node);
    const key = node.parent_id;
    const list = children.get(key);
    if (list) list.push(node);
    else children.set(key, [node]);
  }
  for (const list of children.values()) list.sort(compareProposals);
  const storyLetter = new Map<string, string>();
  const stories = tree.nodes.filter((n) => n.stage === 'story').sort(byRank);
  stories.forEach((story, i) => storyLetter.set(story.node_id, letterFor(i)));
  return { tree, byId, children, storyLetter };
}

function letterFor(index: number): string {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  if (index < alphabet.length) return alphabet[index];
  return `${alphabet[Math.floor(index / alphabet.length) - 1]}${alphabet[index % alphabet.length]}`;
}

/** Ancestors from story to the direct parent (node excluded). */
export function ancestors(index: TreeIndex, node: NodeLight): NodeLight[] {
  const out: NodeLight[] = [];
  let parentId = node.parent_id;
  const guard = new Set<string>();
  while (parentId && !guard.has(parentId)) {
    guard.add(parentId);
    const parent = index.byId.get(parentId);
    if (!parent) break;
    out.unshift(parent);
    parentId = parent.parent_id;
  }
  return out;
}

/** Path from story to node (node included). */
export function pathOf(index: TreeIndex, node: NodeLight): NodeLight[] {
  return [...ancestors(index, node), node];
}

/** True when every ancestor is kept: the node is reachable in its step. */
export function isVisible(index: TreeIndex, node: NodeLight): boolean {
  return ancestors(index, node).every((a) => a.status === 'kept');
}

/** True when the node and all its ancestors are kept. */
export function isPathKept(index: TreeIndex, node: NodeLight): boolean {
  return node.status === 'kept' && isVisible(index, node);
}

export function shortLabel(index: TreeIndex, node: NodeLight): string {
  if (node.stage === 'story') return `Storia ${index.storyLetter.get(node.node_id) ?? '?'}`;
  return node.title;
}

/** «Storia A › Naturale › Minimale». */
export function pathLabel(index: TreeIndex, node: NodeLight | null | undefined): string {
  if (!node) return 'Tutto lo step';
  return pathOf(index, node)
    .map((n) => shortLabel(index, n))
    .join(' › ');
}

/** «A · Naturale · Minimale · Sobrio» (same shape as FinalVideo.title). */
export function finalTitle(index: TreeIndex, leaf: NodeLight): string {
  return pathOf(index, leaf)
    .map((n) => (n.stage === 'story' ? index.storyLetter.get(n.node_id) ?? '?' : n.title))
    .join(' · ');
}

export interface StageGroup {
  /** Kept parent of the previous stage (null for stories). */
  parent: NodeLight | null;
  active: NodeLight[];
  discarded: NodeLight[];
  kept: NodeLight[];
  openRequests: DirectorRequest[];
}

export function openRequestsFor(tree: TreeProjection, stage: Stage, targetId: string | null): DirectorRequest[] {
  return tree.requests.filter(
    (r) => r.status === 'open' && r.stage === stage && (r.target_node_id === targetId || r.target_node_id === null),
  );
}

/** Requests whose target is a proposal in this group (kind «variant»). */
function variantRequestsIn(tree: TreeProjection, stage: Stage, siblings: NodeLight[]): DirectorRequest[] {
  const ids = new Set(siblings.map((n) => n.node_id));
  return tree.requests.filter((r) => r.status === 'open' && r.stage === stage && r.target_node_id !== null && ids.has(r.target_node_id));
}

/** Groups shown in a stage: one per kept parent path (never under a non-kept parent). */
export function groupsForStage(index: TreeIndex, stage: Stage): StageGroup[] {
  const parentStage = PARENT_STAGE[stage];
  const parents: (NodeLight | null)[] = parentStage
    ? orderedByPath(index, index.tree.nodes.filter((n) => n.stage === parentStage && isPathKept(index, n)))
    : [null];
  return parents.map((parent) => {
    const siblings = (index.children.get(parent ? parent.node_id : null) ?? []).filter((n) => n.stage === stage);
    const active = siblings.filter((n) => n.status !== 'discarded');
    const discarded = siblings.filter((n) => n.status === 'discarded');
    const kept = siblings.filter((n) => n.status === 'kept');
    const openRequests = [
      ...openRequestsFor(index.tree, stage, parent ? parent.node_id : null),
      ...variantRequestsIn(index.tree, stage, siblings),
    ];
    return { parent, active, discarded, kept, openRequests };
  });
}

/** Stable path order: by each ancestor's position among its siblings. */
export function orderedByPath(index: TreeIndex, nodes: NodeLight[]): NodeLight[] {
  const key = (node: NodeLight) =>
    pathOf(index, node).map((n) => {
      const siblings = index.children.get(n.parent_id) ?? [];
      return siblings.indexOf(n);
    });
  return [...nodes].sort((a, b) => {
    const ka = key(a);
    const kb = key(b);
    for (let i = 0; i < Math.max(ka.length, kb.length); i += 1) {
      const d = (ka[i] ?? -1) - (kb[i] ?? -1);
      if (d !== 0) return d;
    }
    return 0;
  });
}

export type GroupTurn = 'author' | 'director' | 'done' | 'idle';

/** Who has to act in a group: «Tocca a te» / «Tocca al Director». */
export function groupTurn(group: StageGroup): GroupTurn {
  const toEvaluate = group.active.filter((n) => n.status === 'proposed').length;
  if (group.kept.length === 0 && toEvaluate > 0) return 'author';
  if (group.openRequests.length > 0) return 'director';
  if (group.active.length === 0) return 'idle';
  if (group.kept.length > 0) return 'done';
  return 'author';
}

export interface StepSummary {
  step: Step;
  kept: number;
  /** All proposals still to look at (status proposed) under kept parents. */
  toEvaluate: number;
  /** Proposals to look at in paths where nothing is kept yet: «Tocca a te». */
  toChoose: number;
  waitingGroups: number;
  groups: number;
  emptyGroups: number;
  openRequests: number;
  state: 'done' | 'attention' | 'waiting' | 'empty';
}

export function stageSummary(index: TreeIndex, stage: Stage): StepSummary {
  const groups = groupsForStage(index, stage);
  let kept = 0;
  let toEvaluate = 0;
  let toChoose = 0;
  let waitingGroups = 0;
  let emptyGroups = 0;
  for (const group of groups) {
    const proposed = group.active.filter((n) => n.status === 'proposed').length;
    kept += group.kept.length;
    toEvaluate += proposed;
    if (groupTurn(group) === 'author') toChoose += proposed;
    if (group.openRequests.length > 0) waitingGroups += 1;
    if (group.active.length === 0) emptyGroups += 1;
  }
  const openRequests = index.tree.requests.filter((r) => r.status === 'open' && r.stage === stage).length;
  const hasParents = stage === 'story' || groups.length > 0;
  let state: StepSummary['state'] = 'empty';
  if (toChoose > 0) state = 'attention';
  else if (kept > 0) state = 'done';
  else if (hasParents && (waitingGroups > 0 || openRequests > 0)) state = 'waiting';
  return { step: stage, kept, toEvaluate, toChoose, waitingGroups, groups: stage === 'story' ? 1 : groups.length, emptyGroups, openRequests, state };
}

export interface FinalRow {
  leaf: NodeLight | null;
  leafId: string;
  title: string;
  durationMs: number;
  final: FinalVideo | null;
  pathKept: boolean;
}

/** Rows of Esporta: every complete kept path, plus finals already confirmed or exported. */
export function finalRows(index: TreeIndex): FinalRow[] {
  const rows: FinalRow[] = [];
  const finals = new Map(index.tree.finals.map((f) => [f.leaf_node_id, f]));
  const leaves = orderedByPath(
    index,
    index.tree.nodes.filter((n) => n.stage === 'sound' && isPathKept(index, n)),
  );
  for (const leaf of leaves) {
    const final = finals.get(leaf.node_id) ?? null;
    rows.push({
      leaf,
      leafId: leaf.node_id,
      title: final?.title ?? finalTitle(index, leaf),
      durationMs: final?.duration_ms ?? leaf.metrics.duration_ms,
      final,
      pathKept: true,
    });
    finals.delete(leaf.node_id);
  }
  for (const final of finals.values()) {
    if (!final.approved_digest && final.export.status === 'none') continue;
    const leaf = index.byId.get(final.leaf_node_id) ?? null;
    rows.push({ leaf, leafId: final.leaf_node_id, title: final.title, durationMs: final.duration_ms, final, pathKept: false });
  }
  return rows;
}

export type FinalState = 'needs_preview' | 'preview_running' | 'preview_failed' | 'ready_to_confirm' | 'confirmed' | 'exporting' | 'exported' | 'export_failed' | 'reconfirm';

export function finalState(row: FinalRow): FinalState {
  const final = row.final;
  const preview = row.leaf?.preview.status ?? 'none';
  if (final) {
    const approvedCurrent = final.approved_digest !== null && final.approved_digest === final.composed_digest;
    if (final.export.status === 'ready' && approvedCurrent) return 'exported';
    if ((final.export.status === 'queued' || final.export.status === 'running') && approvedCurrent) return 'exporting';
    if (final.export.status === 'failed' && approvedCurrent) return 'export_failed';
    if (approvedCurrent) return 'confirmed';
    if (final.approved_digest !== null) return 'reconfirm';
  }
  if (preview === 'queued' || preview === 'running') return 'preview_running';
  if (preview === 'failed') return 'preview_failed';
  if (preview === 'ready' && final) return 'ready_to_confirm';
  return 'needs_preview';
}

export function stageOfStep(step: Step): Stage | null {
  return (STAGES as readonly string[]).includes(step) ? (step as Stage) : null;
}

export function nextStep(step: Step): Step | null {
  const i = STEP_ORDER.indexOf(step);
  return i >= 0 && i < STEP_ORDER.length - 1 ? STEP_ORDER[i + 1] : null;
}

export function prevStep(step: Step): Step | null {
  const i = STEP_ORDER.indexOf(step);
  return i > 0 ? STEP_ORDER[i - 1] : null;
}

/** Where to land when a project opens without an explicit step. */
export function suggestedStep(index: TreeIndex): Step {
  const tree = index.tree;
  if (tree.takes.length === 0 || !tree.nodes.some((n) => n.stage === 'story')) return 'takes';
  for (const stage of STAGES) {
    if (stageSummary(index, stage).state === 'attention') return stage;
  }
  if (finalRows(index).length > 0) return 'export';
  for (const stage of [...STAGES].reverse()) {
    if (stageSummary(index, stage).state !== 'empty') return stage;
  }
  return 'story';
}

export function lastChildStageWithin(stage: Stage): Stage[] {
  const i = STAGES.indexOf(stage);
  return STAGES.slice(i) as Stage[];
}

/** Nodes created since the previous projection (for «N nuove proposte»). */
export function newNodes(prev: TreeProjection | undefined, next: TreeProjection): NodeLight[] {
  if (!prev) return [];
  const known = new Set(prev.nodes.map((n) => n.node_id));
  return next.nodes.filter((n) => !known.has(n.node_id));
}
