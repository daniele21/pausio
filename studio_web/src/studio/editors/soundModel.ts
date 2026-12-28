// Pure model of the SoundEditor: the audio placements of a sound payload
// (audio.add rows on the output clock, with the effective gain after later
// audio.update / audio.clip.mix) and the exact `commands replace` list for
// the author's gains, removals and background music on/off/level.
import type { Command } from './lookModel';

export const GAIN_MIN_DB = -36;
export const GAIN_MAX_DB = 12;

export interface SoundRow {
  id: string;
  bus: string;
  music: boolean;
  label: string;
  startMs: number;
  durationMs: number;
  gainDb: number;
  muted: boolean;
}

export function soundCommands(payload: Record<string, unknown>): Command[] {
  return Array.isArray(payload.commands) ? (payload.commands as Command[]) : [];
}

function clipId(cmd: Command): string | null {
  if (cmd.type === 'audio.add') {
    const row = cmd.payload.clip as Record<string, unknown> | undefined;
    return row && typeof row.id === 'string' ? row.id : null;
  }
  if (cmd.type === 'audio.update' || cmd.type === 'audio.clip.mix' || cmd.type === 'audio.remove') {
    return typeof cmd.payload.clip_id === 'string' ? cmd.payload.clip_id : null;
  }
  return null;
}

/** Placements present in the proposal (an add not followed by its remove), in payload order. */
export function soundRows(commands: Command[]): SoundRow[] {
  const rows: SoundRow[] = [];
  for (const cmd of commands) {
    const id = clipId(cmd);
    if (!id) continue;
    if (cmd.type === 'audio.add') {
      const row = cmd.payload.clip as Record<string, unknown>;
      if (typeof row.start_ms !== 'number' || typeof row.duration_ms !== 'number') continue;
      const bus = typeof row.bus === 'string' ? row.bus : 'sfx';
      rows.push({
        id,
        bus,
        music: bus === 'music',
        label: typeof row.filename === 'string' && row.filename ? row.filename : id,
        startMs: row.start_ms,
        durationMs: row.duration_ms,
        gainDb: typeof row.gain_db === 'number' ? row.gain_db : 0,
        muted: false,
      });
      continue;
    }
    const index = rows.findIndex((r) => r.id === id);
    if (index < 0) continue;
    if (cmd.type === 'audio.remove') {
      rows.splice(index, 1);
      continue;
    }
    const row = rows[index];
    if (typeof cmd.payload.gain_db === 'number') row.gainDb = cmd.payload.gain_db;
    if (typeof cmd.payload.start_ms === 'number') row.startMs = cmd.payload.start_ms;
    if (typeof cmd.payload.duration_ms === 'number') row.durationMs = cmd.payload.duration_ms;
    if (cmd.type === 'audio.clip.mix' && typeof cmd.payload.muted === 'boolean') row.muted = cmd.payload.muted;
  }
  return rows;
}

export interface SoundDraft {
  /** Placement ids removed by the author. */
  removed: ReadonlySet<string>;
  /** New gain per placement id (dB, integer). */
  gains: Readonly<Record<string, number>>;
  /** false = every background-music placement is removed. */
  musicOn: boolean;
  /** New level for every background-music placement, or null to keep each one's. */
  musicGainDb: number | null;
}

export const EMPTY_DRAFT: SoundDraft = { removed: new Set(), gains: {}, musicOn: true, musicGainDb: null };

/**
 * The replacement command list: removed placements lose their add/update/mix/
 * remove commands; a new gain is written on the add row and on any later
 * update/mix of the same placement (so the effective level is exactly it).
 */
export function applySoundDraft(commands: Command[], draft: SoundDraft): Command[] {
  const rows = soundRows(commands);
  const musicIds = new Set(rows.filter((r) => r.music).map((r) => r.id));
  const drop = new Set(draft.removed);
  if (!draft.musicOn) for (const id of musicIds) drop.add(id);
  const gainFor = (id: string): number | undefined => {
    if (draft.gains[id] !== undefined) return draft.gains[id];
    if (musicIds.has(id) && draft.musicGainDb !== null) return draft.musicGainDb;
    return undefined;
  };
  const out: Command[] = [];
  for (const cmd of commands) {
    const id = clipId(cmd);
    if (id && drop.has(id)) continue;
    const gain = id ? gainFor(id) : undefined;
    if (gain === undefined) {
      out.push(cmd);
      continue;
    }
    if (cmd.type === 'audio.add') {
      out.push({ type: cmd.type, payload: { ...cmd.payload, clip: { ...(cmd.payload.clip as Record<string, unknown>), gain_db: gain } } });
    } else if ((cmd.type === 'audio.update' || cmd.type === 'audio.clip.mix') && typeof cmd.payload.gain_db === 'number') {
      out.push({ type: cmd.type, payload: { ...cmd.payload, gain_db: gain } });
    } else {
      out.push(cmd);
    }
  }
  return out;
}

export function sameCommands(a: Command[], b: Command[]): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function clampGain(value: number): number {
  return Math.max(GAIN_MIN_DB, Math.min(GAIN_MAX_DB, Math.round(value)));
}
