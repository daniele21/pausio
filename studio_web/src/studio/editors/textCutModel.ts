// Pure model of the text editor (Storie and Tagli): the transcript as tokens
// (verified words, pauses between them, removed ranges, clips without word
// timing), selections that only ever end on word or clip edges, the typed
// derive edit they produce and a local estimate of its effect. The server
// remains the authority: every edit is also validated with a dry run.
import type { ClipRef, CutRef, DeriveEdit, WordRef } from '../api/v3';

export type TokenKind = 'word' | 'pause' | 'cut' | 'unaligned';

export interface Token {
  key: string;
  kind: TokenKind;
  /** Index of the kept clip (−1 for removed ranges). */
  clip: number;
  assetId: string;
  /** Source (take) time, exact word clock edges. */
  startMs: number;
  endMs: number;
  /** Output time of the start in this proposal (null for removed ranges). */
  outputMs: number | null;
  text: string;
  cut?: CutRef;
}

/** Pauses shorter than this stay inside the selection of the words around them. */
export const MIN_PAUSE_MS = 250;
/** Server rule (cut_review): no fragment shorter than 100 ms on either side. */
export const MIN_FRAGMENT_MS = 100;

export const UNALIGNED_MESSAGE = 'parole non allineate: taglio non consentito qui';

export function clipOutputDuration(clip: { start_ms: number; end_ms: number; speed_pct?: number }): number {
  return Math.round(((clip.end_ms - clip.start_ms) * 100) / (clip.speed_pct ?? 100));
}

function outputAt(clip: ClipRef, sourceMs: number): number {
  return clip.output_start_ms + Math.round(((sourceMs - clip.start_ms) * 100) / (clip.speed_pct ?? 100));
}

/**
 * Builds the token list in reading order. `aligned[asset]` says whether the
 * take has a verified word clock; a clip without words is a pause when it
 * does, and an «unaligned» block (no cuts allowed) when it does not.
 */
export function buildTokens(clips: ClipRef[], words: WordRef[], cuts: CutRef[], aligned: Record<string, boolean>): Token[] {
  const perClip: Token[][] = clips.map((clip, i) => {
    const outEnd = clip.output_start_ms + clipOutputDuration(clip);
    const own = words
      .filter((w) => w.asset_id === clip.asset_id && w.start_ms >= clip.start_ms && w.start_ms < clip.end_ms && w.output_ms >= clip.output_start_ms && w.output_ms < outEnd)
      .sort((a, b) => a.start_ms - b.start_ms);
    const tokens: Token[] = [];
    const pause = (start: number, end: number) =>
      tokens.push({ key: `p${i}-${start}`, kind: 'pause', clip: i, assetId: clip.asset_id, startMs: start, endMs: end, outputMs: outputAt(clip, start), text: '' });
    if (own.length === 0) {
      if (aligned[clip.asset_id]) pause(clip.start_ms, clip.end_ms);
      else
        tokens.push({
          key: `u${i}`,
          kind: 'unaligned',
          clip: i,
          assetId: clip.asset_id,
          startMs: clip.start_ms,
          endMs: clip.end_ms,
          outputMs: clip.output_start_ms,
          text: '',
        });
      return tokens;
    }
    if (own[0].start_ms - clip.start_ms >= MIN_PAUSE_MS) pause(clip.start_ms, own[0].start_ms);
    own.forEach((word, j) => {
      const end = Math.min(word.end_ms, clip.end_ms);
      tokens.push({ key: `w${i}-${word.start_ms}`, kind: 'word', clip: i, assetId: clip.asset_id, startMs: word.start_ms, endMs: end, outputMs: word.output_ms, text: word.text });
      const next = own[j + 1];
      const gapEnd = next ? next.start_ms : clip.end_ms;
      if (gapEnd - end >= MIN_PAUSE_MS) pause(end, gapEnd);
    });
    return tokens;
  });

  const before: Token[][] = clips.map(() => []);
  const after: Token[][] = clips.map(() => []);
  const tail: Token[] = [];
  for (const cut of [...cuts].sort((a, b) => a.start_ms - b.start_ms)) {
    const token: Token = { key: `c-${cut.cut_id}`, kind: 'cut', clip: -1, assetId: cut.asset_id, startMs: cut.start_ms, endMs: cut.end_ms, outputMs: null, text: cut.text, cut };
    let prev = -1;
    clips.forEach((clip, i) => {
      if (clip.asset_id === cut.asset_id && clip.end_ms <= cut.start_ms && (prev < 0 || clip.end_ms >= clips[prev].end_ms)) prev = i;
    });
    if (prev >= 0) {
      after[prev].push(token);
      continue;
    }
    const next = clips.findIndex((clip) => clip.asset_id === cut.asset_id && clip.start_ms >= cut.end_ms);
    if (next >= 0) before[next].push(token);
    else tail.push(token);
  }
  const out: Token[] = [];
  clips.forEach((_, i) => out.push(...before[i], ...perClip[i], ...after[i]));
  out.push(...tail);
  return out;
}

export type Selection =
  | { kind: 'none' }
  | { kind: 'restore'; token: Token }
  | { kind: 'range'; clip: number; assetId: string; startMs: number; endMs: number; outputMs: number; tokens: Token[]; hasWords: boolean; unaligned: boolean }
  | { kind: 'invalid'; reason: string };

/** What the tokens between `anchor` and `focus` (inclusive) mean as an edit target. */
export function describeSelection(tokens: Token[], clips: ClipRef[], anchor: number | null, focus: number | null): Selection {
  if (anchor === null || focus === null || tokens.length === 0) return { kind: 'none' };
  const lo = Math.max(0, Math.min(anchor, focus));
  const hi = Math.min(tokens.length - 1, Math.max(anchor, focus));
  const picked = tokens.slice(lo, hi + 1);
  if (picked.some((t) => t.kind === 'cut')) {
    if (picked.length === 1) return { kind: 'restore', token: picked[0] };
    return { kind: 'invalid', reason: 'Un pezzo già tolto si ripristina da solo: selezionalo senza altre parole.' };
  }
  const clipIndex = picked[0].clip;
  if (picked.some((t) => t.clip !== clipIndex)) {
    return { kind: 'invalid', reason: 'La selezione attraversa un raccordo: modifica una frase alla volta.' };
  }
  const clip = clips[clipIndex];
  let start = picked[0].startMs;
  let end = picked[picked.length - 1].endMs;
  // Never leave a fragment the server refuses (< 100 ms): extend to the clip
  // edge, which is safe because no word lies in that sliver.
  if (start - clip.start_ms > 0 && start - clip.start_ms < MIN_FRAGMENT_MS) start = clip.start_ms;
  if (clip.end_ms - end > 0 && clip.end_ms - end < MIN_FRAGMENT_MS) end = clip.end_ms;
  if (end - start < MIN_FRAGMENT_MS) return { kind: 'invalid', reason: 'Seleziona almeno 0,1 s.' };
  return {
    kind: 'range',
    clip: clipIndex,
    assetId: clip.asset_id,
    startMs: start,
    endMs: end,
    outputMs: outputAt(clip, start),
    tokens: picked,
    hasWords: picked.some((t) => t.kind === 'word'),
    unaligned: picked.some((t) => t.kind === 'unaligned'),
  };
}

export type CutCheck = { ok: true } | { ok: false; reason: string };

export function canCut(selection: Selection, clips: ClipRef[]): CutCheck {
  if (selection.kind !== 'range') return { ok: false, reason: 'Seleziona parole o pause di una frase.' };
  if (selection.unaligned) return { ok: false, reason: UNALIGNED_MESSAGE };
  const clip = clips[selection.clip];
  if (clips.length === 1 && selection.startMs <= clip.start_ms && selection.endMs >= clip.end_ms) {
    return { ok: false, reason: 'Non puoi togliere tutto: lascia almeno una frase.' };
  }
  return { ok: true };
}

export function cutEdit(selection: Extract<Selection, { kind: 'range' }>): DeriveEdit {
  return {
    kind: 'cut_range',
    asset_id: selection.assetId,
    start_ms: selection.startMs,
    end_ms: selection.endMs,
    cut_kind: selection.hasWords ? 'editorial' : 'acoustic',
  };
}

export function speedEdit(selection: Extract<Selection, { kind: 'range' }>, speedPct: number, muted: boolean): DeriveEdit {
  const edit: DeriveEdit = { kind: 'speed', asset_id: selection.assetId, start_ms: selection.startMs, end_ms: selection.endMs, speed_pct: speedPct };
  if (muted) edit.muted = true;
  return edit;
}

/** Current speed/mute of the clip holding a selection (100 / false by default). */
export function clipSpeed(clips: ClipRef[], index: number): number {
  return clips[index]?.speed_pct ?? 100;
}

interface SimClip {
  asset_id: string;
  start_ms: number;
  end_ms: number;
  speed_pct?: number;
}

function countJoins(clips: SimClip[]): number {
  let joins = 0;
  for (let i = 0; i + 1 < clips.length; i += 1) {
    if (clips[i].asset_id !== clips[i + 1].asset_id || clips[i].end_ms !== clips[i + 1].start_ms) joins += 1;
  }
  return joins;
}

function total(clips: SimClip[]): number {
  return clips.reduce((sum, c) => sum + clipOutputDuration(c), 0);
}

/** Local estimate of the edit's effect (same clip arithmetic as cut_review). */
export function estimate(clips: ClipRef[], edit: DeriveEdit, cuts: CutRef[]): { deltaMs: number; joinsDelta: number } | null {
  const before: SimClip[] = clips.map((c) => ({ asset_id: c.asset_id, start_ms: c.start_ms, end_ms: c.end_ms, speed_pct: c.speed_pct }));
  let after: SimClip[] = before.map((c) => ({ ...c }));
  if (edit.kind === 'cut_range' || edit.kind === 'speed') {
    const i = after.findIndex((c) => c.asset_id === edit.asset_id && c.start_ms <= edit.start_ms && edit.end_ms <= c.end_ms);
    if (i < 0) return null;
    const clip = after[i];
    const pieces: SimClip[] = [];
    if (edit.start_ms > clip.start_ms) pieces.push({ ...clip, end_ms: edit.start_ms });
    if (edit.kind === 'speed') pieces.push({ ...clip, start_ms: edit.start_ms, end_ms: edit.end_ms, speed_pct: edit.speed_pct });
    if (edit.end_ms < clip.end_ms) pieces.push({ ...clip, start_ms: edit.end_ms });
    after = [...after.slice(0, i), ...pieces, ...after.slice(i + 1)];
  } else if (edit.kind === 'restore_cut') {
    const cut = cuts.find((c) => c.cut_id === edit.cut_id);
    if (!cut) return null;
    const piece: SimClip = { asset_id: cut.asset_id, start_ms: cut.start_ms, end_ms: cut.end_ms };
    const prev = after.findIndex((c) => c.asset_id === cut.asset_id && c.end_ms === cut.start_ms);
    const next = after.findIndex((c) => c.asset_id === cut.asset_id && c.start_ms === cut.end_ms);
    if (prev >= 0) after.splice(prev + 1, 0, { ...piece, speed_pct: after[prev].speed_pct });
    else if (next >= 0) after.splice(next, 0, { ...piece, speed_pct: after[next].speed_pct });
    else after.push(piece);
    const merged: SimClip[] = [];
    for (const clip of after) {
      const last = merged[merged.length - 1];
      if (last && last.asset_id === clip.asset_id && last.end_ms === clip.start_ms && (last.speed_pct ?? 100) === (clip.speed_pct ?? 100)) {
        merged[merged.length - 1] = { ...last, end_ms: clip.end_ms };
      } else merged.push({ ...clip });
    }
    after = merged;
  } else {
    return null;
  }
  return { deltaMs: total(after) - total(before), joinsDelta: countJoins(after) - countJoins(before) };
}

/** Words of a token range as quoted text, or a pause description. */
export function tokensText(tokens: Token[]): string {
  return tokens
    .filter((t) => t.kind === 'word')
    .map((t) => t.text)
    .join(' ');
}

/** Visible window of the time strip around a range (at least 6 s when the clip allows). */
export function stripWindow(clip: ClipRef, focus: { startMs: number; endMs: number } | null): { startMs: number; endMs: number } {
  if (!focus) return { startMs: clip.start_ms, endMs: clip.end_ms };
  const pad = 2500;
  let start = Math.max(clip.start_ms, focus.startMs - pad);
  let end = Math.min(clip.end_ms, focus.endMs + pad);
  const want = 6000;
  if (end - start < want) {
    const missing = want - (end - start);
    start = Math.max(clip.start_ms, start - missing / 2);
    end = Math.min(clip.end_ms, end + missing / 2);
  }
  return { startMs: Math.round(start), endMs: Math.round(end) };
}

/**
 * Pointer range on the strip → token indexes of that clip whose middle lies in
 * it, so a dragged selection still ends on word/pause edges.
 */
export function tokensInRange(tokens: Token[], clip: number, a: number, b: number): [number, number] | null {
  const lo = Math.min(a, b);
  const hi = Math.max(a, b);
  let first = -1;
  let last = -1;
  tokens.forEach((t, i) => {
    if (t.clip !== clip) return;
    const mid = (t.startMs + t.endMs) / 2;
    const touches = (mid >= lo && mid <= hi) || (t.startMs <= lo && lo < t.endMs) || (t.startMs < hi && hi <= t.endMs);
    if (!touches) return;
    if (first < 0) first = i;
    last = i;
  });
  return first < 0 ? null : [first, last];
}
