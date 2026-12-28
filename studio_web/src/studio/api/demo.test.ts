import { describe, expect, it } from 'vitest';
import { ApiError } from './client';
import { DemoProductionApi } from './demo';
import { PARENT_STAGE, PREPARE_KINDS, VOLATILE_FIELDS, isUnchanged, type TreeProjection } from './v3';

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

  it('answers unchanged with the volatile fields only when since_version is current', async () => {
    const api = demo();
    const tree = await api.getTree(S);
    const same = await api.getTree(S, tree.tree_version);
    if (!isUnchanged(same)) throw new Error('expected an unchanged body');
    expect(Object.keys(same).sort()).toEqual(['schema_version', 'session', 'tree_version', 'unchanged', ...VOLATILE_FIELDS].sort());
    expect(same.takes).toEqual(tree.takes);
    expect(same.director).toEqual(tree.director);
    expect('nodes' in same).toBe(false);
  });

  it('exposes the undo target of the last author action and undoes exactly it', async () => {
    const api = demo();
    expect((await api.getTree(S)).undo).toBeNull();
    const kept = await api.setStatus(S, [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);
    expect(kept.undo).toEqual({ event_seq: kept.tree_version, label: 'Porta avanti “Bilanciato”' });
    const seq = api.lastEventSeq(S) as number;
    expect(seq).toBe(kept.tree_version);
    expect((await errorOf(api.undo(S, seq + 1))).code).toBe('stale_version');
    const tree = await api.undo(S, seq);
    expect(node(tree, 'cu-a-bal').status).toBe('proposed');
    expect(tree.requests.find((r) => r.target_node_id === 'cu-a-bal')?.status).toBe('cancelled');
    expect(tree.undo).toBeNull();
    expect((await errorOf(api.undo(S, seq))).code).toBe('not_found');
  });

  it('refuses an undo when the proposal moved after the action', async () => {
    const api = demo();
    const discarded = await api.setStatus(S, [{ node_id: 'cu-b-nat', status: 'discarded', expected_status_version: 0 }]);
    expect(discarded.undo?.label).toBe('Scarta “Naturale”');
    // Another write changes the same proposal and becomes the newest action.
    const restored = await api.setStatus(S, [{ node_id: 'cu-b-nat', status: 'proposed', expected_status_version: 1 }]);
    expect(restored.undo?.label).toBe('Ripristina “Naturale”');
    expect((await errorOf(api.undo(S, discarded.tree_version))).code).toBe('stale_version');
  });

  it('the author proposes «Senza suoni aggiunti» under a kept look; undo discards it and reopens the request', async () => {
    const api = demo();
    // Keep a look whose sound step is empty: an auto-request opens.
    let tree = await api.getTree(S);
    const look = tree.nodes.find((n) => n.stage === 'look' && n.status === 'proposed' && tree.nodes.find((p) => p.node_id === n.parent_id)?.status === 'kept');
    if (!look) throw new Error('fixture needs a proposed look under a kept cut');
    tree = await api.setStatus(S, [{ node_id: look.node_id, status: 'kept', expected_status_version: look.status_version }]);
    const request = tree.requests.find((r) => r.target_node_id === look.node_id && r.status === 'open');
    expect(request?.stage).toBe('sound');
    const result = await api.propose(S, 'sound', look.node_id, [
      { title: 'Senza suoni aggiunti', summary: 'Solo la voce originale.', rationale: 'Scelta.', tradeoffs: '', settings: { music: null, intensity: 'off' }, commands: [] },
    ]);
    expect(result.created).toHaveLength(1);
    const proposed = await api.getTree(S);
    const created = node(proposed, result.created[0]);
    expect(created).toMatchObject({ origin: 'author', actor: 'studio', stage: 'sound', parent_id: look.node_id, status: 'proposed' });
    expect(created.metrics).toMatchObject({ intensity: 'off', has_music: false });
    expect(proposed.undo).toEqual({ event_seq: result.tree_version, label: 'Aggiungi “Senza suoni aggiunti”' });
    expect(proposed.requests.find((r) => r.request_id === request?.request_id)?.status).toBe('answered');
    const kept = await api.setStatus(S, [{ node_id: created.node_id, status: 'kept', expected_status_version: 0 }]);
    expect(kept.finals.some((f) => f.leaf_node_id === created.node_id)).toBe(true);
    // «Annulla» undoes the keep, then the proposal.
    const step1 = await api.undo(S, kept.tree_version);
    expect(step1.undo?.event_seq).toBe(result.tree_version);
    const step2 = await api.undo(S, result.tree_version);
    expect(node(step2, created.node_id).status).toBe('discarded');
    expect(step2.requests.find((r) => r.request_id === request?.request_id)?.status).toBe('open');
  });

  it('propose refuses a parent that is not kept (dry run reports it)', async () => {
    const api = demo();
    const draft = { title: 'X', summary: 'Y', rationale: 'Z', tradeoffs: '', settings: { music: null, intensity: 'off' }, commands: [] };
    expect((await errorOf(api.propose(S, 'sound', 'cu-a-bal', [draft]))).code).toBe('stage_order');
    const dry = await api.propose(S, 'sound', 'cu-a-bal', [draft], { dryRun: true });
    expect(dry).toMatchObject({ dry_run: true, created: [] });
    expect(dry.errors[0].field).toBe('parent_id');
  });

  it('saves settings bound to tree_version and stops automatic requests when off', async () => {
    const api = demo();
    const tree = await api.getTree(S);
    expect(tree.settings).toEqual({ auto_requests: true });
    expect((await errorOf(api.saveSettings(S, tree.tree_version - 1, { auto_requests: false }))).code).toBe('stale_version');
    expect((await errorOf(api.saveSettings(S, tree.tree_version, { nope: true } as never))).code).toBe('invalid_argument');
    const saved = await api.saveSettings(S, tree.tree_version, { auto_requests: false });
    expect(saved.settings.auto_requests).toBe(false);
    const kept = await api.setStatus(S, [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);
    expect(kept.requests.some((r) => r.target_node_id === 'cu-a-bal')).toBe(false);
  });

  it('prepares takes one kind after the other without bumping tree_version', async () => {
    const api = demo();
    let tree = await api.getTree(S);
    const missing = tree.takes.filter((t) => !t.prepared.transcript);
    expect(missing.length).toBeGreaterThan(0);
    const result = await api.prepareTakes(S);
    expect(result.started).toBe(true);
    expect(result.steps.map((s) => s.kind)).toEqual(PREPARE_KINDS.filter((k) => result.steps.some((s) => s.kind === k)));
    expect(result.preparation).toMatchObject({ running: true, kind: result.steps[0].kind, done: 0 });
    expect((await errorOf(api.prepareTakes(S))).code).toBe('busy');
    const version = tree.tree_version;
    const total = result.steps.reduce((n, s) => n + s.asset_ids.length, 0);
    for (let i = 0; i < total; i += 1) api.advancePreparation(S);
    const polled = await api.getTree(S, version);
    if (!isUnchanged(polled)) throw new Error('preparation must not bump tree_version');
    expect(polled.preparation.running).toBe(false);
    expect(polled.takes.every((t) => t.prepared.transcript && !t.preparing)).toBe(true);
    tree = await api.getTree(S);
    const again = await api.prepareTakes(S, [tree.takes[0].asset_id]);
    expect(again).toMatchObject({ started: false, steps: [] });
    expect((await errorOf(api.prepareTakes(S, ['nope']))).code).toBe('not_found');
    expect((await errorOf(api.prepareTakes(S, undefined, ['audio-qc' as never]))).code).toBe('invalid_argument');
  });

  it('reports when the grant no longer covers every take', async () => {
    const api = demo();
    expect((await api.getTree(S)).director.covers_all_takes).toBe(true);
    await api.uploadTakeSim(S, new File(['x'], 'nuovo.mp4', { type: 'video/mp4' }));
    expect((await api.getTree(S)).director.covers_all_takes).toBe(false);
    api.setConnected(S, true);
    expect((await api.getTree(S)).director.covers_all_takes).toBe(true);
  });

  it('keeps the fixture invariants after load', async () => {
    assertTreeInvariants(await demo().getTree(S));
  });
});
