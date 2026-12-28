import { describe, expect, it, vi } from 'vitest';
import { DemoProductionApi } from './demo';
import { fetchTree, isBusy, mergeVolatile, queueMoved } from './queries';
import { VOLATILE_FIELDS, type TreeProjection, type UnchangedTree } from './v3';

const S = 'password-manager';

function demo() {
  return new DemoProductionApi({ directorDelayMs: Infinity, renderStepMs: Infinity, latencyMs: 0 });
}

function unchangedFrom(tree: TreeProjection, patch: Partial<UnchangedTree> = {}): UnchangedTree {
  return {
    schema_version: 3,
    session: tree.session,
    tree_version: tree.tree_version,
    unchanged: true,
    takes: tree.takes,
    queue: tree.queue,
    director: tree.director,
    finals: tree.finals,
    preparation: tree.preparation,
    ...patch,
  };
}

describe('tree polling', () => {
  it('merges only the volatile fields of an unchanged answer', async () => {
    const tree = await demo().getTree(S);
    const takes = tree.takes.map((t) => ({ ...t, preparing: true }));
    const merged = mergeVolatile(tree, unchangedFrom(tree, { takes, director: { ...tree.director, last_seen_at: 1 } }));
    expect(merged.takes.every((t) => t.preparing)).toBe(true);
    expect(merged.director.last_seen_at).toBe(1);
    expect(merged.nodes).toBe(tree.nodes);
    expect(merged.requests).toBe(tree.requests);
    expect(merged.undo).toBe(tree.undo);
    expect(VOLATILE_FIELDS).toEqual(['takes', 'queue', 'director', 'finals', 'preparation']);
  });

  it('asks only for changes and keeps the cached nodes when nothing in the tree moved', async () => {
    const api = demo();
    const prev = await api.getTree(S);
    const spy = vi.spyOn(api, 'getTree');
    const result = await api.prepareTakes(S);
    expect(result.started).toBe(true);
    const next = await fetchTree(api, S, prev);
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith(S, prev.tree_version);
    expect(next.nodes).toBe(prev.nodes);
    expect(next.preparation.running).toBe(true);
    expect(next.takes.some((t) => t.preparing)).toBe(true);
    expect(isBusy(next)).toBe(true);
  });

  it('refetches the whole tree when the render queue moved (node previews depend on it)', async () => {
    const api = demo();
    const prev = await api.getTree(S);
    api.advanceQueue(S);
    const spy = vi.spyOn(api, 'getTree');
    const next = await fetchTree(api, S, prev);
    expect(queueMoved(prev.queue, next.queue)).toBe(true);
    // Either the projection changed (full body) or the unchanged answer triggered a full refetch.
    expect(spy.mock.calls.at(-1)).toEqual([S]);
    expect(next.nodes).not.toBe(prev.nodes);
  });

  it('without a cached tree, an unchanged answer is followed by a full read', async () => {
    const api = demo();
    const tree = await api.getTree(S);
    const fake = { ...api, getTree: vi.fn().mockResolvedValueOnce(unchangedFrom(tree)).mockResolvedValueOnce(tree) } as unknown as DemoProductionApi;
    const next = await fetchTree(fake, S, { ...tree, tree_version: tree.tree_version } as TreeProjection);
    expect(next.nodes).toEqual(tree.nodes);
    const fresh = await fetchTree({ ...api, getTree: vi.fn().mockResolvedValueOnce(unchangedFrom(tree)).mockResolvedValueOnce(tree) } as unknown as DemoProductionApi, S, undefined);
    expect(fresh.project_title).toBe(tree.project_title);
  });
});
