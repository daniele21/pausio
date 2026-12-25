import type {
  ClipRange,
  PhaseKey,
  PhaseStatus,
  TakeCoverageStatus,
  TakeItem,
  UncertainEdgeStatus,
} from '../api/types';

export function formatMs(ms: number | undefined | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '0:00.000';
  const rounded = Math.round(ms);
  const minutes = Math.floor(rounded / 60000);
  const seconds = Math.floor(rounded / 1000) % 60;
  const millis = rounded % 1000;
  return `${minutes}:${String(seconds).padStart(2, '0')}.${String(millis).padStart(3, '0')}`;
}

export function formatRemovedSeconds(ms: number | undefined | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return '0.000 s';
  const value = Math.abs(ms) / 1000;
  const prefix = ms > 0 ? '-' : '';
  return `${prefix}${value.toFixed(3)} s`;
}

export function formatBytes(bytes: number | undefined | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(2)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export function sumClipDurationMs(clips: ClipRange[] | undefined): number {
  if (!clips || !clips.length) return 0;
  return clips.reduce((acc, clip) => {
    const delta = clip.end_ms - clip.start_ms;
    return acc + (delta > 0 ? delta : 0);
  }, 0);
}

export function resolveTakeLabel(assetId: string, takes: TakeItem[]): string {
  const match = takes.find((t) => t.asset_id === assetId);
  if (match && match.label) return match.label;
  return assetId ? assetId.slice(0, 12) : 'Take sconosciuto';
}

export function slugifyId(raw: string): string {
  const cleaned = raw
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/-{2,}/g, '-')
    .replace(/^-+|-+$/g, '');
  return cleaned.slice(0, 48);
}

export const PHASE_LABELS: Record<PhaseKey, { number: string; title: string }> = {
  content: { number: '1', title: 'Montaggio' },
  audio: { number: '2', title: 'Audio' },
  video: { number: '3', title: 'Video' },
  review: { number: '4', title: 'Revisione' },
};

export const PHASE_STATUS_LABELS: Record<PhaseStatus, string> = {
  blocked: 'Bloccato',
  ready: 'Pronto',
  analyzing: 'In analisi',
  review: 'Da rivedere',
  selected: 'Scelto ✓',
  stale: 'Da rivalutare',
  failed: 'Errore',
};

export const TAKE_COVERAGE_LABELS: Record<TakeCoverageStatus, string> = {
  included: 'incluso',
  excluded: 'escluso',
  missing_transcript: 'senza trascrizione',
  unusable: 'non usabile',
};

export const EDGE_STATUS_LABELS: Record<UncertainEdgeStatus, string> = {
  ok: 'OK',
  tight: 'stretto',
  clipped: 'tagliato',
  unknown: 'incerto',
};
