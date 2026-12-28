// Pure model of the LookEditor: explicit caption cues (caption.sources.set +
// later caption.correct), the style catalog, and the graphic elements of a
// look payload with the exact `commands replace` list that removes some.
import type { DeriveEdit } from '../api/v3';

export interface Command {
  type: string;
  payload: Record<string, unknown>;
}

export function lookCommands(payload: Record<string, unknown>): Command[] {
  return Array.isArray(payload.commands) ? (payload.commands as Command[]) : [];
}

// ── captions ─────────────────────────────────────────────────────────────
export interface Cue {
  /** Server `cue_index`: position in the flattened cues of the last caption.sources.set. */
  index: number;
  id: string;
  assetId: string;
  startMs: number;
  endMs: number;
  /** Text after the corrections already in the proposal. */
  text: string;
}

/** Cues the author can correct, or null when the look has no explicit cues. */
export function captionCues(commands: Command[]): Cue[] | null {
  let at = -1;
  commands.forEach((c, i) => {
    if (c.type === 'caption.sources.set') at = i;
  });
  if (at < 0) return null;
  const sources = commands[at].payload.sources;
  const cues: Cue[] = [];
  if (Array.isArray(sources)) {
    for (const source of sources as { sha256?: unknown; cues?: unknown }[]) {
      if (!source || !Array.isArray(source.cues)) continue;
      for (const raw of source.cues as Record<string, unknown>[]) {
        if (!raw || typeof raw !== 'object') continue;
        cues.push({
          index: cues.length,
          id: typeof raw.id === 'string' ? raw.id : '',
          assetId: typeof source.sha256 === 'string' ? source.sha256 : '',
          startMs: typeof raw.start_ms === 'number' ? raw.start_ms : 0,
          endMs: typeof raw.end_ms === 'number' ? raw.end_ms : 0,
          text: typeof raw.text === 'string' ? raw.text : '',
        });
      }
    }
  }
  for (const c of commands.slice(at + 1)) {
    if (c.type !== 'caption.correct') continue;
    const cue = cues.find((x) => x.id && x.id === c.payload.caption_id);
    if (cue && typeof c.payload.text === 'string') cue.text = c.payload.text;
  }
  return cues;
}

/** Server rule for `caption_text.text` (proposal_payloads.validate_edit). */
export function captionTextError(text: string): string | null {
  if (!text.trim()) return 'Scrivi almeno un carattere.';
  if (text.length > 300) return 'Massimo 300 caratteri.';
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f]/.test(text)) return 'Niente a capo o caratteri di controllo.';
  if (/[{}\\]/.test(text)) return 'Le parentesi graffe { } e la barra \\ non sono ammesse.';
  return null;
}

/**
 * One corrected cue → `caption_text` (the canonical edit); several →
 * `commands append` with the same `caption.correct` commands that
 * `caption_text` would add, so one new proposal holds all corrections.
 */
export function captionEdit(cues: Cue[], drafts: Record<number, string>): { edit: DeriveEdit | null; error: string | null; changed: number } {
  const changed = cues.filter((cue) => drafts[cue.index] !== undefined && drafts[cue.index].trim() !== cue.text.trim());
  for (const cue of changed) {
    const error = captionTextError(drafts[cue.index]);
    if (error) return { edit: null, error: `Sottotitolo ${cue.index + 1}: ${error}`, changed: changed.length };
    if (!cue.id) return { edit: null, error: `Il sottotitolo ${cue.index + 1} non ha un identificativo: chiedi al Director di rigenerarlo.`, changed: changed.length };
  }
  if (changed.length === 0) return { edit: null, error: null, changed: 0 };
  if (changed.length === 1) {
    const cue = changed[0];
    return { edit: { kind: 'caption_text', cue_index: cue.index, text: drafts[cue.index].trim() }, error: null, changed: 1 };
  }
  return {
    edit: {
      kind: 'commands',
      mode: 'append',
      commands: changed.map((cue) => ({ type: 'caption.correct', payload: { caption_id: cue.id, text: drafts[cue.index].trim(), keep_word_timing: true } })),
    },
    error: null,
    changed: changed.length,
  };
}

// ── styles ───────────────────────────────────────────────────────────────
export interface StyleOption {
  id: string;
  label: string;
  description: string;
  swatch: string[];
}

/** Built-in profiles of src/pausio/style_profiles.py (custom kits: see report). */
export const STYLE_CATALOG: StyleOption[] = [
  { id: 'moltisanti_signature', label: 'Moltisanti Signature', description: 'Sottotitoli progressivi in grassetto, riquadri compatti, accento menta.', swatch: ['#1E293B', '#081529', '#4BF6CB'] },
  { id: 'ibrida_avorio', label: 'Ibrida Avorio', description: 'Titoli animati in alto, schede avorio, sottotitoli progressivi.', swatch: ['#F6F4ED', '#081529', '#4BF6CB'] },
  { id: 'clean_tech', label: 'Clean Tech', description: 'Minimale: sottotitoli con contorno, un solo accento per le parole chiave.', swatch: ['#1E293B', '#0F172A', '#4DE3FF'] },
  { id: 'editorial_explainer', label: 'Editorial Explainer', description: 'Schede brevi e parole chiave evidenziate, sottotitoli in riquadro.', swatch: ['#1B1B1F', '#F4EBDD', '#FFCD65'] },
  { id: 'editorial_tech', label: 'Editorial Tech', description: 'Pannelli antracite, sottotitoli bianchi nitidi, accento ciano.', swatch: ['#111827', '#94A3B8', '#67E8F9'] },
  { id: 'dynamic_social', label: 'Dynamic Social', description: 'Hook più forte e sottotitoli grandi in movimento.', swatch: ['#111111', '#FF4D6D', '#FFE14D'] },
];

// ── elements ─────────────────────────────────────────────────────────────
/** Row key in the payload and id key of `<family>.remove`, per element family. */
const FAMILIES: Record<string, { row: string; removeKey: string; label: string; clock: 'output' | 'source' | 'none' }> = {
  'scene.template': { row: 'scene', removeKey: 'scene_id', label: 'Scena', clock: 'output' },
  'graphic.overlay': { row: 'graphic', removeKey: 'graphic_id', label: 'Testo grafico', clock: 'source' },
  'image.overlay': { row: 'image', removeKey: 'image_id', label: 'Immagine', clock: 'output' },
  'video.overlay': { row: 'video', removeKey: 'video_id', label: 'Video di copertura', clock: 'output' },
  'video.transform': { row: 'effect', removeKey: 'effect_id', label: 'Movimento di camera', clock: 'source' },
  'video.transition': { row: 'transition', removeKey: 'transition_id', label: 'Transizione', clock: 'none' },
};

const TEMPLATE_LABEL: Record<string, string> = {
  floating_insight: 'Insight flottante',
  permission_mock: 'Dialogo autorizzazione',
  code_inspector: 'Configurazione',
  metric_spotlight: 'Dato principale',
  stat_reveal: 'Statistica',
  permission_dialog: 'Popup autorizzazione',
  dashboard_split: 'Dashboard',
  code_highlight: 'Codice evidenziato',
  comparison_card: 'Confronto',
  process_flow: 'Processo',
  takeaway_card: 'Da ricordare',
};

const EFFECT_LABEL: Record<string, string> = {
  punch: 'stacco di zoom',
  slow_push: 'avvicinamento lento',
  ease_push: 'avvicinamento',
  ratchet: 'zoom a scatti',
  pulse: 'pulsazione',
  sweep: 'panoramica',
};

export interface LookElement {
  /** Stable key: `<family>:<id>` or `outro`. */
  key: string;
  family: string;
  kind: string;
  title: string;
  outputMs: number | null;
  durationMs: number | null;
  /** Source-clock elements follow the speech they are anchored to. */
  anchored: boolean;
}

function family(type: string): string {
  return type.replace(/\.(add|update|remove|set)$/, '');
}

function firstText(content: unknown): string {
  if (!content || typeof content !== 'object') return '';
  const record = content as Record<string, unknown>;
  for (const key of ['title', 'headline', 'heading', 'number', 'left_text', 'filename', 'kicker', 'eyebrow']) {
    if (typeof record[key] === 'string' && (record[key] as string).trim()) return (record[key] as string).trim();
  }
  return '';
}

/** Elements currently present in the look (an add not followed by its remove), in payload order. */
export function lookElements(commands: Command[]): LookElement[] {
  const out: LookElement[] = [];
  commands.forEach((cmd) => {
    if (cmd.type === 'style.outro.set') {
      const existing = out.findIndex((e) => e.key === 'outro');
      if (existing >= 0) out.splice(existing, 1);
      if (cmd.payload.template === 'off') return;
      const text = typeof cmd.payload.text === 'string' ? cmd.payload.text : '';
      out.push({ key: 'outro', family: 'style.outro', kind: 'Chiusura', title: text ? `Chiusura ${String(cmd.payload.template)} · «${text}»` : `Chiusura ${String(cmd.payload.template ?? '')}`.trim(), outputMs: null, durationMs: null, anchored: false });
      return;
    }
    const fam = FAMILIES[family(cmd.type)];
    if (!fam) return;
    if (cmd.type.endsWith('.remove')) {
      const id = cmd.payload[fam.removeKey];
      const index = out.findIndex((e) => e.key === `${family(cmd.type)}:${String(id)}`);
      if (index >= 0) out.splice(index, 1);
      return;
    }
    if (!cmd.type.endsWith('.add')) return;
    const row = cmd.payload[fam.row] as Record<string, unknown> | undefined;
    if (!row || typeof row.id !== 'string') return;
    let title = '';
    if (fam.row === 'scene') title = `${TEMPLATE_LABEL[String(row.template)] ?? String(row.template)}${firstText(row.content) ? ` · «${firstText(row.content)}»` : ''}`;
    else if (fam.row === 'graphic') title = typeof row.text === 'string' ? `«${row.text}»` : 'Testo';
    else if (fam.row === 'image' || fam.row === 'video') title = typeof row.filename === 'string' ? row.filename : row.id;
    else if (fam.row === 'effect') title = EFFECT_LABEL[String(row.kind)] ?? String(row.kind ?? '');
    else title = 'dissolvenza al nero tra due frasi';
    const outputMs = fam.clock === 'output' && typeof row.start_ms === 'number' ? row.start_ms : null;
    const durationMs =
      fam.clock === 'output' && typeof row.duration_ms === 'number'
        ? row.duration_ms
        : typeof row.start_ms === 'number' && typeof row.end_ms === 'number'
          ? row.end_ms - row.start_ms
          : typeof row.duration_ms === 'number'
            ? row.duration_ms
            : null;
    out.push({ key: `${family(cmd.type)}:${row.id}`, family: family(cmd.type), kind: fam.label, title, outputMs, durationMs, anchored: fam.clock === 'source' });
  });
  return out;
}

/** The full command list without the removed elements (and their updates/removes). */
export function withoutElements(commands: Command[], removed: ReadonlySet<string>): Command[] {
  return commands.filter((cmd) => {
    if (cmd.type === 'style.outro.set') return !removed.has('outro');
    const fam = FAMILIES[family(cmd.type)];
    if (!fam) return true;
    const id = cmd.type.endsWith('.remove') ? cmd.payload[fam.removeKey] : (cmd.payload[fam.row] as Record<string, unknown> | undefined)?.id;
    return !removed.has(`${family(cmd.type)}:${String(id)}`);
  });
}
