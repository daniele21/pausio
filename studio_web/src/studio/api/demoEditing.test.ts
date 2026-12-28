// Demo `derive` follows production_tree_ops.derive / proposal_payloads.apply_edit.
import { describe, expect, it } from 'vitest';
import { ApiError } from './client';
import { DemoProductionApi } from './demo';
import type { DeriveEdit, WordRef } from './v3';

const S = 'password-manager';
const TAKE_01 = '74ee5a187d2a2b658edad85532be5d79087b15d62f09b03094bd4a9085261ef7';
const TAKE_02 = '4f0295bf0f5aefd05ec1a7c32af2c348e334cfaa610a913dd2b045a4519da586';

function demo() {
  return new DemoProductionApi({ directorDelayMs: Infinity, renderStepMs: Infinity, latencyMs: 0 });
}

async function word(api: DemoProductionApi, nodeId: string, text: string, asset: string): Promise<WordRef> {
  const words = (await api.getNode(S, nodeId, ['words'])).sections.words ?? [];
  const found = words.find((w) => w.text === text && w.asset_id === asset);
  if (!found) throw new Error(`missing word ${text}`);
  return found;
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

describe('demo derive', () => {
  it('creates a sibling «derivata» by the author and never touches the original', async () => {
    const api = demo();
    const ehm = await word(api, 'cu-a-nat', 'ehm,', TAKE_02);
    const before = await api.getNode(S, 'cu-a-nat');
    const treeBefore = await api.getTree(S);
    const edit: DeriveEdit = { kind: 'cut_range', asset_id: TAKE_02, start_ms: ehm.start_ms, end_ms: ehm.end_ms, cut_kind: 'editorial' };
    const result = await api.derive(S, ['cu-a-nat'], edit);
    expect(result).toMatchObject({ dry_run: false, errors: [] });
    expect(result.created).toHaveLength(1);
    const tree = await api.getTree(S);
    expect(result.tree_version).toBe(tree.tree_version);
    const node = tree.nodes.find((n) => n.node_id === result.created[0]);
    expect(node).toMatchObject({ stage: 'cut', parent_id: 'st-a', derived_from: 'cu-a-nat', origin: 'author', actor: 'studio', status: 'proposed', recommended: false, title: 'Naturale · taglio' });
    expect(node?.metrics.duration_ms).toBe(before.node.metrics.duration_ms - (ehm.end_ms - ehm.start_ms));
    expect(node?.metrics.joins_count).toBe((before.node.metrics.joins_count ?? 0) + 1);
    // Original: same payload and status.
    const after = await api.getNode(S, 'cu-a-nat');
    expect(after.payload).toEqual(before.payload);
    expect(after.node).toMatchObject({ status: before.node.status, status_version: before.node.status_version });
    expect(tree.nodes.length).toBe(treeBefore.nodes.length + 1);
    // The derived payload splits the clip around the word and lists the removed range.
    const derived = await api.getNode(S, result.created[0], ['clips', 'cuts', 'words']);
    expect(derived.sections.cuts?.some((c) => c.start_ms === ehm.start_ms && c.end_ms === ehm.end_ms && c.text === 'ehm,')).toBe(true);
    expect(derived.sections.words?.some((w) => w.start_ms === ehm.start_ms)).toBe(false);
    // Restoring it gives back the original clips.
    const cut = derived.sections.cuts?.find((c) => c.start_ms === ehm.start_ms);
    const restored = await api.derive(S, [result.created[0]], { kind: 'restore_cut', cut_id: cut?.cut_id ?? '' });
    expect((await api.getNode(S, restored.created[0])).payload.clips).toEqual(before.payload.clips);
  });

  it('dry_run validates without writing and reports indexed errors', async () => {
    const api = demo();
    const version = (await api.getTree(S)).tree_version;
    const a = await word(api, 'cu-a-nat', "quest'anno?", TAKE_02);
    const b = await word(api, 'cu-a-nat', 'Io,', TAKE_02);
    const ok = await api.derive(S, ['cu-a-nat'], { kind: 'cut_range', asset_id: TAKE_02, start_ms: a.end_ms, end_ms: b.start_ms, cut_kind: 'acoustic' }, undefined, true);
    expect(ok).toEqual({ dry_run: true, created: [], errors: [], tree_version: version });
    const bad = await api.derive(S, ['cu-a-nat'], { kind: 'cut_range', asset_id: TAKE_02, start_ms: 9600, end_ms: 9750, cut_kind: 'acoustic' }, undefined, true);
    expect(bad.errors).toEqual([{ index: 0, field: 'edit', message: 'Il taglio lascia un frammento troppo corto (minimo 100 ms per lato).' }]);
    expect((await api.getTree(S)).tree_version).toBe(version);
    // Without dry_run the same problem is a validation error with details.
    const error = await errorOf(api.derive(S, ['cu-a-nat'], { kind: 'cut_range', asset_id: TAKE_02, start_ms: 9600, end_ms: 9750, cut_kind: 'acoustic' }));
    expect(error.code).toBe('validation');
    expect(error.body.details?.[0].field).toBe('edit');
  });

  it('refuses a new cut edge inside a verified word in a cut and an unkept parent', async () => {
    const api = demo();
    const word01 = await word(api, 'cu-a-nat', 'manager', TAKE_01);
    const inside = await api.derive(S, ['cu-a-nat'], { kind: 'cut_range', asset_id: TAKE_01, start_ms: word01.start_ms + 50, end_ms: word01.end_ms + 300, cut_kind: 'editorial' }, undefined, true);
    expect(inside.errors[0].message).toMatch(/cade dentro una parola verificata/);
    expect(inside.errors[0].field).toMatch(/^clips\[\d+\]$/);
    const tree = await api.getTree(S);
    const st = tree.nodes.find((n) => n.node_id === 'st-a');
    await api.setStatus(S, [{ node_id: 'st-a', status: 'proposed', expected_status_version: st?.status_version ?? 0 }]);
    const orphan = await api.derive(S, ['cu-a-nat'], { kind: 'cut_range', asset_id: TAKE_02, start_ms: 2000, end_ms: 2500, cut_kind: 'acoustic' }, undefined, true);
    expect(orphan.errors).toEqual([{ index: 0, field: 'node_ids[0]', message: 'Porta avanti prima la proposta di partenza.' }]);
  });

  it('applies stage rules for look and sound edits', async () => {
    const api = demo();
    const wrong = await api.derive(S, ['st-a'], { kind: 'commands', mode: 'append', commands: [] }, undefined, true);
    expect(wrong.errors[0].message).toBe('La modifica «commands» si applica solo a tagli, grafiche e suoni.');
    const unknown = await api.derive(S, ['lk-a-did'], { kind: 'brand', style_profile: 'non_esiste' }, undefined, true);
    expect(unknown.errors[0]).toMatchObject({ field: 'edit.style_profile' });
    const audioInLook = await api.derive(S, ['lk-a-did'], { kind: 'commands', mode: 'append', commands: [{ type: 'audio.add', payload: {} }] }, undefined, true);
    expect(audioInLook.errors[0].message).toMatch(/i suoni vanno nello step Suono/);
    const caption = await api.derive(S, ['lk-a-did'], { kind: 'caption_text', cue_index: 0, text: 'Ciao' });
    const payload = (await api.getNode(S, caption.created[0])).payload as { commands: { type: string; payload: Record<string, unknown> }[] };
    expect(payload.commands.at(-1)).toEqual({ type: 'caption.correct', payload: { caption_id: 'cap-1', text: 'Ciao', keep_word_timing: true } });
    const badCue = await api.derive(S, ['lk-a-did'], { kind: 'caption_text', cue_index: 999, text: 'Ciao' }, undefined, true);
    expect(badCue.errors[0]).toEqual({ index: 0, field: 'edit.cue_index', message: 'Sottotitolo non trovato.' });
    const shape = await errorOf(api.derive(S, ['lk-a-did'], { kind: 'caption_text', cue_index: 0, text: 'a{b}' }));
    expect(shape.code).toBe('invalid_argument');
  });

  it('undo of a derivation discards the new proposal', async () => {
    const api = demo();
    const result = await api.derive(S, ['lk-a-did'], { kind: 'brand', style_profile: 'clean_tech' });
    const id = result.created[0];
    expect((await api.getTree(S)).nodes.find((n) => n.node_id === id)?.metrics.style_label).toBe('Clean Tech');
    const tree = await api.undo(S, result.tree_version);
    expect(tree.nodes.find((n) => n.node_id === id)?.status).toBe('discarded');
    expect(tree.nodes.find((n) => n.node_id === 'lk-a-did')?.status).toBe('kept');
  });
});
