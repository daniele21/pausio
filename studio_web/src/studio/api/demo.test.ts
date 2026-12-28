import { describe, expect, it } from 'vitest';
import { ApiError } from './client';
import { DemoProductionApi } from './demo';
import { PARENT_STAGE, type TreeProjection } from './v3';

const S = 'password-manager';

function demo() {
  return new DemoProductionApi({ directorDelayMs: Infinity, renderStepMs: Infinity, latencyMs: 0 });
}

function node(tree: TreeProjection, id: string) {
  const found = tree.nodes.find((n) => n.node_id === id);
  if (!found) throw new Error(`missing ${id}`);
  return found;
}

/** Plan §4.2 invariants every projection must respect. */
function assertTreeInvariants(tree: TreeProjection) {
  for (const n of tree.nodes) {
    const parentStage = PARENT_STAGE[n.stage];
    if (parentStage === null) {
      expect(n.parent_id).toBeNull();
    } else {
      const parent = node(tree, n.parent_id as string);
      expect(parent.stage).toBe(parentStage);
    }
    if (n.derived_from) expect(node(tree, n.derived_from).parent_id).toBe(n.parent_id);
  }
}

async function errorOf(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof ApiError) return error;
    throw error;
  }
  throw new Error('expected an ApiError');
}

describe('demo adapter', () => {
  it('rejects a status change with a stale status_version and changes nothing', async () => {
    const api = demo();
    const error = await errorOf(api.setStatus(S, [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 7 }]));
    expect(error.code).toBe('stale_version');
    expect(error.status).toBe(409);
    const tree = await api.getTree(S);
    expect(node(tree, 'cu-a-bal')).toMatchObject({ status: 'proposed', status_version: 0 });
  });

  it('keeping a node bumps only its version and opens the request for the next step', async () => {
    const api = demo();
    const before = await api.getTree(S);
    const tree = await api.setStatus(S, [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);
    expect(node(tree, 'cu-a-bal')).toMatchObject({ status: 'kept', status_version: 1 });
    expect(tree.tree_version).toBeGreaterThan(before.tree_version);
    // No other node changed (no invalidation between branches).
    for (const n of before.nodes.filter((x) => x.node_id !== 'cu-a-bal')) {
      expect(node(tree, n.node_id)).toMatchObject({ status: n.status, status_version: n.status_version });
    }
    const request = tree.requests.find((r) => r.target_node_id === 'cu-a-bal');
    expect(request).toMatchObject({ stage: 'look', kind: 'proposals', status: 'open' });
    expect(request?.chat_message).toContain('Storia A › Bilanciato');

    // Un-keeping cancels the automatic request.
    const after = await api.setStatus(S, [{ node_id: 'cu-a-bal', status: 'proposed', expected_status_version: 1 }]);
    expect(after.requests.find((r) => r.request_id === request?.request_id)?.status).toBe('cancelled');
  });

  it('the simulated Director answers only under kept parents of the previous stage', async () => {
    const api = demo();
    await api.setStatus(S, [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);
    const created = api.runDirector(S);
    expect(created.length).toBeGreaterThan(0);
    const tree = await api.getTree(S);
    assertTreeInvariants(tree);
    for (const id of created) {
      const n = node(tree, id);
      expect(n).toMatchObject({ origin: 'director', actor: 'mcp', status: 'proposed' });
      expect(node(tree, n.parent_id as string).status).toBe('kept');
    }
    expect(tree.requests.filter((r) => r.status === 'open')).toHaveLength(0);
    const answered = tree.requests.find((r) => r.target_node_id === 'cu-a-bal');
    expect(answered?.status).toBe('answered');
    expect(answered?.answered_by.length).toBeGreaterThan(0);
  });

  it('answers a request for a new version with a derived sibling', async () => {
    const api = demo();
    const request = await api.createRequest(S, 'cut', 'cu-a-nat', 'variant', 'Più corto');
    const [id] = api.runDirector(S);
    const tree = await api.getTree(S);
    const derived = node(tree, id);
    expect(derived).toMatchObject({ parent_id: 'st-a', derived_from: 'cu-a-nat', answers_request_id: request.request_id });
    expect(derived.metrics.duration_ms).toBeLessThan(node(tree, 'cu-a-nat').metrics.duration_ms);
  });

  it('refuses requests that break the stage order', async () => {
    const api = demo();
    expect((await errorOf(api.createRequest(S, 'look', 'st-a', 'proposals', ''))).code).toBe('stage_order');
    expect((await errorOf(api.createRequest(S, 'look', 'cu-a-bal', 'proposals', ''))).code).toBe('stage_order');
    expect((await errorOf(api.createRequest(S, 'cut', null, 'variant', ''))).code).toBe('invalid_argument');
  });

  it('binds approval to the composed digest and exports only approved finals', async () => {
    const api = demo();
    const leaf = 'so-a-did-dyn';
    expect((await errorOf(api.exportFinals(S, [leaf]))).code).toBe('conflict');
    expect((await errorOf(api.approveFinals(S, [{ leaf_node_id: leaf, composed_digest: 'nope' }]))).code).toBe('stale_version');
    const tree = await api.getTree(S);
    const digest = tree.finals.find((f) => f.leaf_node_id === leaf)!.composed_digest;
    const { finals } = await api.approveFinals(S, [{ leaf_node_id: leaf, composed_digest: digest }]);
    expect(finals[0].approved_digest).toBe(digest);
    const exported = await api.exportFinals(S, [leaf]);
    expect(exported.finals[0].export).toMatchObject({ status: 'queued', started_by: 'author' });
    api.finishExport(S, leaf);
    const done = await api.getTree(S);
    expect(done.finals.find((f) => f.leaf_node_id === leaf)?.export.status).toBe('ready');
  });

  it('lets the simulated Director export only confirmed videos', async () => {
    const api = demo();
    expect(api.directorExportNow(S)).toBe(0);
    const tree = await api.getTree(S);
    const final = tree.finals.find((f) => f.leaf_node_id === 'so-a-did-dyn')!;
    await api.approveFinals(S, [{ leaf_node_id: final.leaf_node_id, composed_digest: final.composed_digest }]);
    expect(api.directorExportNow(S)).toBe(1);
    const after = await api.getTree(S);
    expect(after.finals.find((f) => f.leaf_node_id === 'so-a-did-dyn')?.export.started_by).toBe('director');
  });

  it('queues renders, deduplicates them and completes them in order', async () => {
    const api = demo();
    const first = await api.render(S, ['cu-a-bal'], 'preview');
    const again = await api.render(S, ['cu-a-bal'], 'preview');
    expect(again.items[0].item_id).toBe(first.items[0].item_id);
    // Two items already in the fixture queue, then ours.
    for (let i = 0; i < 6; i += 1) api.advanceQueue(S);
    const tree = await api.getTree(S);
    expect(node(tree, 'cu-a-bal').preview.status).toBe('ready');
  });

  it('answers unchanged when since_version is current', async () => {
    const api = demo();
    const tree = await api.getTree(S);
    const same = await api.getTree(S, tree.tree_version);
    expect(same.unchanged).toBe(true);
    expect(same.nodes).toBeUndefined();
  });

  it('undo requires the last event seq and reverts it', async () => {
    const api = demo();
    await api.setStatus(S, [{ node_id: 'cu-b-nat', status: 'discarded', expected_status_version: 0 }]);
    const seq = api.lastEventSeq(S) as number;
    expect((await errorOf(api.undo(S, seq + 1))).code).toBe('stale_version');
    const tree = await api.undo(S, seq);
    expect(node(tree, 'cu-b-nat').status).toBe('proposed');
  });

  it('keeps the fixture invariants after load', async () => {
    assertTreeInvariants(await demo().getTree(S));
  });
});
