// Number and time formatting for the Italian UI: «0:52», «−5 s», «40 s fa».

const MINUS = '−';

/** Output/source duration as m:ss (rounded to the second). */
export function formatDuration(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '0:00';
  const total = Math.round(ms / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

/** Time position with tenths, for joins and events: «0:12,4». */
export function formatTimecode(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return '0:00';
  const tenths = Math.floor((ms % 1000) / 100);
  const base = formatDuration(Math.floor(ms / 1000) * 1000);
  return tenths ? `${base},${tenths}` : base;
}

/** Seconds with Italian decimal comma: «6 s», «1,2 s». */
export function formatSeconds(ms: number): string {
  const abs = Math.abs(ms) / 1000;
  if (abs >= 10) return `${Math.round(abs)} s`;
  const oneDecimal = Math.round(abs * 10) / 10;
  return Number.isInteger(oneDecimal) ? `${oneDecimal} s` : `${oneDecimal.toFixed(1).replace('.', ',')} s`;
}

/** Signed delta in seconds: «−5 s», «+3 s», «0 s». */
export function formatDelta(ms: number): string {
  const rounded = Math.round(ms / 1000);
  if (rounded === 0) {
    if (Math.abs(ms) < 50) return '0 s';
    return `${ms < 0 ? MINUS : '+'}${formatSeconds(ms)}`;
  }
  return `${rounded < 0 ? MINUS : '+'}${Math.abs(rounded)} s`;
}

/** Signed integer delta: «−2», «+1», «0». */
export function formatCountDelta(value: number): string {
  if (value === 0) return '0';
  return `${value < 0 ? MINUS : '+'}${Math.abs(value)}`;
}

/** «adesso», «40 s fa», «2 min fa», «3 h fa», «2 g fa». */
export function relativeTime(unixSeconds: number | null | undefined, nowMs: number = Date.now()): string {
  if (typeof unixSeconds !== 'number' || !Number.isFinite(unixSeconds)) return 'mai';
  const diff = Math.max(0, Math.round(nowMs / 1000 - unixSeconds));
  if (diff < 10) return 'adesso';
  if (diff < 60) return `${diff} s fa`;
  const minutes = Math.floor(diff / 60);
  if (minutes < 60) return `${minutes} min fa`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h fa`;
  const days = Math.floor(hours / 24);
  return days === 1 ? 'ieri' : `${days} g fa`;
}

export function plural(count: number, one: string, many: string): string {
  return count === 1 ? one : many;
}

export function formatCount(count: number, one: string, many: string): string {
  return `${count} ${plural(count, one, many)}`;
}

export function formatDb(value: number): string {
  return `${value < 0 ? MINUS : value > 0 ? '+' : ''}${Math.abs(value)} dB`;
}

export function formatLufs(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return '—';
  return `${value < 0 ? MINUS : ''}${Math.abs(value).toFixed(1).replace('.', ',')} LUFS`;
}
