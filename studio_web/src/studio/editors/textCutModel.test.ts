import { describe, expect, it } from 'vitest';
import type { ClipRef, CutRef, WordRef } from '../api/v3';
import { UNALIGNED_MESSAGE, buildTokens, canCut, cutEdit, describeSelection, estimate, speedEdit, stripWindow, tokensInRange } from './textCutModel';

const A = 'take-a';
const B = 'take-b';

const clips: ClipRef[] = [
  { asset_id: A, start_ms: 1000, end_ms: 5000, output_start_ms: 0, reason: '' },
  { asset_id: B, start_ms: 10000, end_ms: 12000, output_start_ms: 4000, reason: '' },
];

function word(asset: string, start: number, end: number, text: string, clip: ClipRef): WordRef {
  return { asset_id: asset, start_ms: start, end_ms: end, output_ms: clip.output_start_ms + (start - clip.start_ms), text };
}

const words: WordRef[] = [
  word(A, 1060, 1400, 'Ciao', clips[0]),
  word(A, 1450, 1800, 'a', clips[0]),
  word(A, 2600, 3000, 'ehm,', clips[0]),
  word(A, 3050, 4950, 'tutti.', clips[0]),
];

const cuts: CutRef[] = [{ cut_id: 'gap-1', kind: 'acoustic', asset_id: A, start_ms: 5000, end_ms: 6000, text: '', restorable: true }];

describe('text editor model', () => {
  it('builds words, pauses ≥ 250 ms, removed ranges in reading order, and unaligned clips', () => {
    const tokens = buildTokens(clips, words, cuts, { [A]: true, [B]: false });
    expect(tokens.map((t) => `${t.kind}:${t.text || `${t.startMs}-${t.endMs}`}`)).toEqual([
      'word:Ciao',
      'word:a',
      'pause:1800-2600',
      'word:ehm,',
      'word:tutti.',
      'cut:5000-6000',
      'unaligned:10000-12000',
    ]);
    // A take with a word clock but no words in the clip is a pause, not «unaligned».
    expect(buildTokens(clips, words, [], { [A]: true, [B]: true }).at(-1)?.kind).toBe('pause');
  });

  it('a selection ends on word edges and snaps to the clip edge instead of leaving < 100 ms', () => {
    const tokens = buildTokens(clips, words, cuts, { [A]: true, [B]: true });
    // «Ciao a» starts 60 ms after the clip start: that sliver has no word, so the cut starts at the clip edge.
    const sel = describeSelection(tokens, clips, 0, 1);
    expect(sel).toMatchObject({ kind: 'range', startMs: 1000, endMs: 1800, hasWords: true });
    // «tutti.» ends 50 ms before the clip end: snapped to 5000.
    expect(describeSelection(tokens, clips, 4, 4)).toMatchObject({ kind: 'range', startMs: 3050, endMs: 5000 });
    // Exact word clock in the middle of a clip.
    const ehm = describeSelection(tokens, clips, 3, 3);
    expect(ehm.kind === 'range' && cutEdit(ehm)).toEqual({ kind: 'cut_range', asset_id: A, start_ms: 2600, end_ms: 3000, cut_kind: 'editorial' });
    // A pause alone is an acoustic cut on the neighbouring word edges.
    const pause = describeSelection(tokens, clips, 2, 2);
    expect(pause.kind === 'range' && cutEdit(pause)).toEqual({ kind: 'cut_range', asset_id: A, start_ms: 1800, end_ms: 2600, cut_kind: 'acoustic' });
  });

  it('refuses selections across joins, mixed with removed pieces, and cuts without word timing', () => {
    const tokens = buildTokens(clips, words, cuts, { [A]: true, [B]: false });
    expect(describeSelection(tokens, clips, 4, 6)).toMatchObject({ kind: 'invalid' });
    expect(describeSelection(tokens, clips, 5, 5)).toMatchObject({ kind: 'restore' });
    const unaligned = describeSelection(tokens, clips, 6, 6);
    expect(canCut(unaligned, clips)).toEqual({ ok: false, reason: UNALIGNED_MESSAGE });
    expect(UNALIGNED_MESSAGE).toBe('parole non allineate: taglio non consentito qui');
    // Speed on the whole unaligned clip creates no boundary inside a word: allowed.
    expect(unaligned.kind === 'range' && speedEdit(unaligned, 150, true)).toEqual({ kind: 'speed', asset_id: B, start_ms: 10000, end_ms: 12000, speed_pct: 150, muted: true });
  });

  it('estimates duration and joins like cut_review', () => {
    expect(estimate(clips, { kind: 'cut_range', asset_id: A, start_ms: 2600, end_ms: 3000, cut_kind: 'editorial' }, cuts)).toEqual({ deltaMs: -400, joinsDelta: 1 });
    expect(estimate(clips, { kind: 'cut_range', asset_id: A, start_ms: 1000, end_ms: 1800, cut_kind: 'editorial' }, cuts)).toEqual({ deltaMs: -800, joinsDelta: 0 });
    expect(estimate(clips, { kind: 'speed', asset_id: B, start_ms: 10000, end_ms: 12000, speed_pct: 200 }, cuts)).toEqual({ deltaMs: -1000, joinsDelta: 0 });
    expect(estimate(clips, { kind: 'restore_cut', cut_id: 'gap-1' }, cuts)).toEqual({ deltaMs: 1000, joinsDelta: 0 });
  });

  it('maps a dragged strip range to whole tokens of the same clip', () => {
    const tokens = buildTokens(clips, words, cuts, { [A]: true, [B]: true });
    expect(tokensInRange(tokens, 0, 2700, 3100)).toEqual([3, 4]);
    expect(tokensInRange(tokens, 0, 1900, 2000)).toEqual([2, 2]);
    expect(tokensInRange(tokens, 1, 0, 1)).toBeNull();
    expect(stripWindow(clips[0], { startMs: 2600, endMs: 3000 })).toEqual({ startMs: 1000, endMs: 5000 });
  });
});
