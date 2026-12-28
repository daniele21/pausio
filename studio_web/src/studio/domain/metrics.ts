// The (max two) L1 metrics per step, plan §3.2.
import type { NodeLight } from '../api/v3';
import { INTENSITY_LABEL } from './copy';
import { formatDelta, formatDuration } from './format';

export function cardMetrics(node: NodeLight): string[] {
  const m = node.metrics;
  switch (node.stage) {
    case 'story':
      return [formatDuration(m.duration_ms), m.takes_used !== undefined ? `${m.takes_used} take` : 'take da verificare'];
    case 'cut':
      return [
        formatDuration(m.duration_ms),
        m.pause_removed_ms ? `${formatDelta(-m.pause_removed_ms)} di pause` : 'pause intatte',
      ];
    case 'look': {
      const count = m.element_count ?? 0;
      return [m.style_label ?? 'Stile di base', `${count} ${count === 1 ? 'elemento grafico' : 'elementi grafici'}`];
    }
    case 'sound':
      return [
        !m.intensity ? 'Intensità da definire' : m.intensity === 'off' ? 'Nessun effetto' : `Intensità ${INTENSITY_LABEL[m.intensity].toLowerCase()}`,
        m.has_music ? 'Con sottofondo' : 'Senza sottofondo',
      ];
  }
}

/** The L1 warning chip: only warnings that block (the server already filters). */
export function blockingWarning(node: NodeLight): { message: string; more: number } | null {
  if (node.warnings.length === 0) return null;
  const sorted = [...node.warnings].sort((a, b) => (a.severity === b.severity ? 0 : a.severity === 'error' ? -1 : 1));
  return { message: sorted[0].message, more: sorted.length - 1 };
}
