import { describe, expect, it } from 'vitest';
import fixture from '../mock/demoProject.json';
import type { TreeProjection } from '../api/v3';
import { formatDelta, formatDuration, relativeTime } from './format';
import { cardMetrics } from './metrics';
import { finalRows, finalState, groupsForStage, indexTree, pathLabel, stageSummary, suggestedStep } from './tree';

function tree(): TreeProjection {
  return JSON.parse(JSON.stringify(fixture.tree)) as TreeProjection;
}

describe('tree derivations', () => {
  it('groups a stage only under kept parent paths', () => {
    const index = indexTree(tree());
    expect(groupsForStage(index, 'cut').map((g) => g.parent?.node_id)).toEqual(['st-a', 'st-b']);
    // cu-a-bal is only proposed, cu-a-ser discarded: no look group for them.
    expect(groupsForStage(index, 'look').map((g) => g.parent?.node_id)).toEqual(['cu-a-nat', 'cu-b-bal']);
    expect(groupsForStage(index, 'sound').map((g) => g.parent?.node_id)).toEqual(['lk-a-min', 'lk-a-did']);
  });

  it('hides a whole subtree when an ancestor is no longer kept', () => {
    const t = tree();
    t.nodes.find((n) => n.node_id === 'st-a')!.status = 'discarded';
    const index = indexTree(t);
    expect(groupsForStage(index, 'cut').map((g) => g.parent?.node_id)).toEqual(['st-b']);
    expect(groupsForStage(index, 'look').map((g) => g.parent?.node_id)).toEqual(['cu-b-bal']);
    expect(groupsForStage(index, 'sound')).toEqual([]);
  });

  it('splits active and discarded proposals, recommended first', () => {
    const index = indexTree(tree());
    const [storyA] = groupsForStage(index, 'cut');
    expect(storyA.active.map((n) => n.node_id)).toEqual(['cu-a-nat', 'cu-a-bal']);
    expect(storyA.discarded.map((n) => n.node_id)).toEqual(['cu-a-ser']);
    expect(storyA.kept.map((n) => n.node_id)).toEqual(['cu-a-nat']);
  });

  it('labels paths with the story letter and titles', () => {
    const index = indexTree(tree());
    expect(pathLabel(index, index.byId.get('so-a-did-dyn'))).toBe('Storia A › Naturale › Didattico › Dinamico');
    expect(pathLabel(index, index.byId.get('st-c'))).toBe('Storia C');
  });

  it('summarises who has to act in each step', () => {
    const index = indexTree(tree());
    expect(stageSummary(index, 'cut')).toMatchObject({ kept: 2, toChoose: 0, state: 'done' });
    // cu-b-bal has only a proposed look and an open request: «Tocca a te».
    expect(stageSummary(index, 'look')).toMatchObject({ kept: 2, toChoose: 1, state: 'attention' });
    expect(suggestedStep(index)).toBe('look');
  });

  it('derives final rows and their states from the projection', () => {
    const index = indexTree(tree());
    const rows = finalRows(index);
    expect(rows.map((r) => r.title)).toEqual(['A · Naturale · Minimale · Sobrio', 'A · Naturale · Didattico · Dinamico']);
    expect(rows.map(finalState)).toEqual(['exported', 'ready_to_confirm']);
  });

  it('marks a confirmation as stale when the composed digest changed', () => {
    const t = tree();
    const final = t.finals[0];
    final.composed_digest = 'f'.repeat(64);
    expect(finalState(finalRows(indexTree(t))[0])).toBe('reconfirm');
  });
});

describe('formatting', () => {
  it('formats durations, deltas and relative times in Italian', () => {
    expect(formatDuration(52100)).toBe('0:52');
    expect(formatDuration(3_725_000)).toBe('1:02:05');
    expect(formatDelta(-5000)).toBe('−5 s');
    expect(formatDelta(3200)).toBe('+3 s');
    expect(relativeTime(1000, 1_040_000)).toBe('40 s fa');
    expect(relativeTime(1000, 1000 * 1000 + 125_000)).toBe('2 min fa');
  });

  it('shows at most two L1 metrics per card', () => {
    const index = indexTree(tree());
    for (const node of index.tree.nodes) expect(cardMetrics(node).length).toBeLessThanOrEqual(2);
    expect(cardMetrics(index.byId.get('cu-a-bal')!)).toEqual(['0:47', '−11 s di pause']);
    expect(cardMetrics(index.byId.get('st-b')!)).toEqual(['1:11', '3 take']);
  });
});
