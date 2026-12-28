// Demo-only support for the L3 editors (track G). Pure functions used by the
// demo adapter's `derive` and by its editor-data hook:
//  • a deterministic synthetic word clock for the fixture takes (the demo has
//    no real transcripts), so the text editor can be tried;
//  • editable typed commands for look/sound proposals whose fixture payload
//    has none (captions, scenes, audio placements built from beats/events);
//  • the `derive` edits, mirroring src/pausio/proposal_payloads.apply_edit and
//    cut_review (same messages, same bounds, same "no change" rule).
// Never used by the HTTP adapter: the real server computes all of this.
import type { ClipRef, CutRef, DeriveEdit, EventRef, FieldError, NodeDetail, NodeLight, NodeMetrics, Take, WordRef } from './v3';

export interface EditableContent {
  payload: Record<string, unknown>;
  rationale: string;
  tradeoffs: string;
  limitations: string;
  sections: NodeDetail['sections'];
}

export interface PayloadClip {
  asset_id: string;
  start_ms: number;
  end_ms: number;
  reason: string;
  speed_pct?: number;
  muted?: boolean;
}

interface Command {
  type: string;
  payload: Record<string, unknown>;
}

const MIN_CLIP_MS = 100;
const MAX_CLIPS = 24;
const MAX_COMMANDS = 48;
const MAX_WORDS = 3000;
/** Built-in style profiles of src/pausio/style_profiles.py (id → label). */
export const DEMO_STYLE_PROFILES: Record<string, string> = {
  moltisanti_signature: 'Moltisanti Signature',
  ibrida_avorio: 'Ibrida Avorio',
  clean_tech: 'Clean Tech',
  editorial_explainer: 'Editorial Explainer',
  editorial_tech: 'Editorial Tech',
  dynamic_social: 'Dynamic Social',
};
const LOOK_PREFIXES = ['caption.', 'graphic.', 'scene.', 'video.', 'image.', 'style.'];
const ELEMENT_TYPES = new Set(['graphic.overlay.add', 'scene.template.add', 'image.overlay.add', 'video.overlay.add', 'video.transform.add', 'video.transition.add']);

/** A field-level failure, reported like the server's indexed errors. */
export class DemoEditError extends Error {
  readonly field: string;
  constructor(field: string, message: string) {
    super(message);
    this.field = field;
  }
}

// ── deterministic helpers ─────────────────────────────────────────────────
function prng(seedText: string): () => number {
  let state = 2166136261;
  for (let i = 0; i < seedText.length; i += 1) state = Math.imul(state ^ seedText.charCodeAt(i), 16777619) >>> 0;
  if (state === 0) state = 1;
  return () => {
    state ^= state << 13;
    state ^= state >>> 17;
    state ^= state << 5;
    return ((state >>> 0) % 10000) / 10000;
  };
}

export function shortHash(text: string): string {
  let h = 2166136261;
  for (let i = 0; i < text.length; i += 1) h = Math.imul(h ^ text.charCodeAt(i), 16777619) >>> 0;
  return h.toString(16).padStart(8, '0');
}

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>).filter(([, v]) => v !== undefined);
    entries.sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function seconds(ms: number): string {
  return `${(ms / 1000).toFixed(1).replace('.', ',')} s`;
}

// ── synthetic word clock ──────────────────────────────────────────────────
interface SynthWord {
  start_ms: number;
  end_ms: number;
  text: string;
}

const TAKE_01 = '74ee5a187d2a2b658edad85532be5d79087b15d62f09b03094bd4a9085261ef7';
const TAKE_02 = '4f0295bf0f5aefd05ec1a7c32af2c348e334cfaa610a913dd2b045a4519da586';

// Anchored sentences: the fixture story clips (take 02 1.2–9.8 s, take 01
// 14–33.5 s, take 02 40.1–70.4 s) read like the story text of the fixture.
const SCRIPTS: Record<string, [number, string][]> = {
  [TAKE_01]: [
    [1500, 'Ciao, oggi parliamo di sicurezza.'],
    [5200, 'Ma in modo semplice, promesso.'],
    [9000, 'Partiamo da una domanda.'],
    [14100, 'Un password manager ricorda tutto al posto tuo.'],
    [18200, 'E ti fa risparmiare tempo ogni giorno.'],
    [22300, 'Non è una cosa da esperti.'],
    [25200, 'Lo usa chi lavora in banca, ehm, e chi gestisce server.'],
    [30200, 'Ed è più semplice di quanto pensi.'],
    [36000, 'Ti spiego perché conviene a tutti.'],
  ],
  [TAKE_02]: [
    [1300, "Quante password hai riciclato quest'anno?"],
    [5100, 'Io, ehm, troppe.'],
    [7600, 'Davvero troppe.'],
    [11000, 'Allora ho fatto una prova.'],
    [14500, 'Ho scaricato un password manager gratuito.'],
    [19000, "All'inizio ero scettico."],
    [23000, "Poi l'ho usato per una settimana intera."],
    [28500, 'E qualcosa è cambiato.'],
    [33000, 'Non dovevo più ricordare niente.'],
    [40200, "Ti faccio vedere come l'ho configurato in cinque minuti."],
    [45000, "Apri l'app e crea una password principale lunga."],
    [50500, 'Ehm, lunga davvero, tipo una frase intera.'],
    [55500, 'Poi importi le password dal browser.'],
    [60500, 'Il resto lo fa lui, in automatico.'],
    [65400, 'E quando ti serve, la compila al posto tuo.'],
    [72000, 'Fine. Niente più foglietti sullo schermo.'],
  ],
};

const GENERIC = [
  'Questo è un passaggio di esempio della demo.',
  'Qui il discorso continua con calma.',
  'Una frase in più per dare contesto.',
  'E poi, ehm, si torna al punto.',
];

const wordCache = new Map<string, SynthWord[]>();

/** Verified words of a take in the demo (empty when the take has no transcript). */
export function demoTakeWords(take: Take): SynthWord[] {
  if (!take.prepared.transcript || take.error) return [];
  const key = `${take.asset_id}:${take.duration_ms}`;
  const cached = wordCache.get(key);
  if (cached) return cached;
  const rand = prng(take.asset_id);
  const anchors: [number, string][] = [...(SCRIPTS[take.asset_id] ?? [])];
  let lastAnchor = anchors.length ? anchors[anchors.length - 1][0] : 0;
  for (let i = 0; lastAnchor + 4600 < take.duration_ms - 1500; i += 1) {
    lastAnchor = anchors.length ? lastAnchor + 4600 : 1200;
    anchors.push([lastAnchor, GENERIC[i % GENERIC.length]]);
  }
  const words: SynthWord[] = [];
  let cursor = 0;
  for (const [anchor, sentence] of anchors) {
    cursor = Math.max(anchor, cursor + 260);
    for (const raw of sentence.split(' ')) {
      const filler = /^ehm/i.test(raw);
      if (filler) cursor += 240;
      const letters = raw.replace(/[^\p{L}\p{N}]/gu, '').length;
      const duration = filler ? 430 : Math.min(640, Math.max(150, 90 + letters * 58 + Math.round(rand() * 40)));
      if (cursor + duration > take.duration_ms - 50) break;
      words.push({ start_ms: cursor, end_ms: cursor + duration, text: raw });
      cursor += duration + 60 + Math.round(rand() * 50) + (/[,]$/.test(raw) ? 170 : 0) + (filler ? 260 : 0);
    }
  }
  wordCache.set(key, words);
  return words;
}

function outputDuration(clip: { start_ms: number; end_ms: number; speed_pct?: number }): number {
  return Math.round(((clip.end_ms - clip.start_ms) * 100) / (clip.speed_pct ?? 100));
}

export function withOutput(clips: PayloadClip[]): ClipRef[] {
  let cursor = 0;
  return clips.map((clip) => {
    const row: ClipRef = { asset_id: clip.asset_id, start_ms: clip.start_ms, end_ms: clip.end_ms, output_start_ms: cursor, reason: clip.reason ?? '' };
    if (clip.speed_pct !== undefined && clip.speed_pct !== 100) row.speed_pct = clip.speed_pct;
    cursor += outputDuration(clip);
    return row;
  });
}

/** Words of each clip on the output clock (same rule as cut_review.clip_words). */
export function clipWords(clips: PayloadClip[], takes: Take[]): WordRef[] {
  const out: WordRef[] = [];
  const rows = withOutput(clips);
  rows.forEach((clip, i) => {
    const take = takes.find((t) => t.asset_id === clip.asset_id);
    if (!take) return;
    const speed = clips[i].speed_pct ?? 100;
    for (const word of demoTakeWords(take)) {
      if (word.start_ms < clip.start_ms || word.start_ms >= clip.end_ms) continue;
      out.push({
        asset_id: clip.asset_id,
        start_ms: word.start_ms,
        end_ms: Math.min(clip.end_ms, word.end_ms),
        output_ms: clip.output_start_ms + Math.round(((word.start_ms - clip.start_ms) * 100) / speed),
        text: word.text,
      });
    }
  });
  return out.slice(0, MAX_WORDS);
}

function rangeText(assetId: string, start: number, end: number, takes: Take[]): string {
  const take = takes.find((t) => t.asset_id === assetId);
  if (!take) return '';
  return demoTakeWords(take)
    .filter((w) => w.start_ms >= start && w.start_ms < end)
    .map((w) => w.text)
    .join(' ')
    .slice(0, 500);
}

/** Inside a verified word (strictly between its edges)? */
function insideWord(assetId: string, t: number, takes: Take[]): boolean {
  const take = takes.find((x) => x.asset_id === assetId);
  if (!take) return false;
  return demoTakeWords(take).some((w) => w.start_ms < t && t < w.end_ms);
}

export function payloadClips(content: EditableContent): PayloadClip[] {
  const clips = content.payload.clips;
  return Array.isArray(clips) ? (clips as PayloadClip[]) : [];
}

function joinsOf(clips: PayloadClip[]): number {
  let count = 0;
  for (let i = 0; i + 1 < clips.length; i += 1) {
    if (clips[i].asset_id !== clips[i + 1].asset_id || clips[i].end_ms !== clips[i + 1].start_ms) count += 1;
  }
  return count;
}

// ── editor data for demo nodes ────────────────────────────────────────────
const prepared = new WeakSet<object>();

/**
 * Completes a demo node's detail with what the editors read: words/text and
 * transcript evidence (story, cut), a cut list consistent with the clips
 * (cut), editable commands (look: captions and scenes from the beats; sound:
 * audio placements from the events). Idempotent.
 */
export function prepareDemoDetail(content: EditableContent, node: NodeLight, takes: Take[], pathClips: () => PayloadClip[]): void {
  if (prepared.has(content)) return;
  prepared.add(content);
  const sections = content.sections;
  if (node.stage === 'story' || node.stage === 'cut') {
    let clips = payloadClips(content).map((c) => ({ ...c }));
    if (node.stage === 'cut') {
      // Fixture/synthesized cuts may lie inside kept clips: apply them so the
      // cut list is exactly «what this proposal removed».
      const kept: CutRef[] = [];
      for (const cut of sections.cuts ?? []) {
        const index = clips.findIndex((c) => c.asset_id === cut.asset_id && c.start_ms <= cut.start_ms && cut.end_ms <= c.end_ms);
        if (index < 0) {
          if (!clips.some((c) => c.asset_id === cut.asset_id && c.start_ms < cut.end_ms && cut.start_ms < c.end_ms)) kept.push(cut);
          continue;
        }
        const clip = clips[index];
        const left = cut.start_ms - clip.start_ms;
        const right = clip.end_ms - cut.end_ms;
        if ((left > 0 && left < MIN_CLIP_MS) || (right > 0 && right < MIN_CLIP_MS) || (left === 0 && right === 0)) continue;
        const pieces: PayloadClip[] = [];
        if (left > 0) pieces.push({ ...clip, end_ms: cut.start_ms });
        if (right > 0) pieces.push({ ...clip, start_ms: cut.end_ms });
        clips = [...clips.slice(0, index), ...pieces, ...clips.slice(index + 1)];
        kept.push(cut);
      }
      sections.cuts = kept.map((cut) => ({ ...cut, text: cut.text || rangeText(cut.asset_id, cut.start_ms, cut.end_ms, takes) }));
      content.payload.clips = clips;
    } else if (sections.cuts === undefined) {
      sections.cuts = storyCuts(content.payload, takes);
    }
    sections.clips = withOutput(clips);
    sections.words = clipWords(clips, takes);
    if (!sections.text) sections.text = sections.words.map((w) => w.text).join(' ');
    sections.evidence = { ...(sections.evidence ?? {}), takes: transcriptEvidence(clips, takes) };
    return;
  }
  if (node.stage === 'look' && typeof content.payload.style_profile === 'string' && !DEMO_STYLE_PROFILES[content.payload.style_profile]) {
    // Synthesized demo looks store the label: use the profile id like the server.
    const label = content.payload.style_profile;
    const id = Object.keys(DEMO_STYLE_PROFILES).find((key) => DEMO_STYLE_PROFILES[key] === label);
    if (id) content.payload.style_profile = id;
  }
  const commands = Array.isArray(content.payload.commands) ? (content.payload.commands as Command[]) : [];
  if (commands.length > 0) return;
  if (node.stage === 'look') {
    content.payload.commands = demoLookCommands(sections.beats ?? [], clipWords(pathClips(), takes), node.metrics.duration_ms);
  } else if (node.stage === 'sound') {
    content.payload.commands = demoSoundCommands(sections.events ?? []);
  }
}

function transcriptEvidence(clips: PayloadClip[], takes: Take[]) {
  return [...new Set(clips.map((c) => c.asset_id))].map((asset) => {
    const take = takes.find((t) => t.asset_id === asset);
    return { asset_id: asset, transcript: Boolean(take && take.prepared.transcript && !take.error) };
  });
}

function storyCuts(payload: Record<string, unknown>, takes: Take[]): CutRef[] {
  const items = Array.isArray(payload.cut_items) ? (payload.cut_items as (CutRef & { reason?: string })[]) : [];
  return items.map((c) => ({
    cut_id: c.cut_id,
    kind: c.kind,
    asset_id: c.asset_id,
    start_ms: c.start_ms,
    end_ms: c.end_ms,
    text: rangeText(c.asset_id, c.start_ms, c.end_ms, takes),
    restorable: c.restorable !== false,
  }));
}

function demoLookCommands(beats: NonNullable<NodeDetail['sections']['beats']>, words: WordRef[], durationMs: number): Command[] {
  const commands: Command[] = [];
  const cues = captionCues(words);
  if (cues.length > 0) {
    const bySource = new Map<string, Record<string, unknown>[]>();
    for (const cue of cues) {
      const list = bySource.get(cue.asset) ?? [];
      list.push(cue.row);
      bySource.set(cue.asset, list);
    }
    commands.push({
      type: 'caption.sources.set',
      payload: { style: 'compact_vivo', sources: [...bySource.entries()].map(([sha256, list]) => ({ sha256, cues: list })) },
    });
  }
  beats.forEach((beat, i) => {
    if (beat.kind === 'chiusura') {
      commands.push({ type: 'style.outro.set', payload: { template: 'A', text: beat.label.slice(0, 96) } });
      return;
    }
    const start = Math.min(beat.output_start_ms, Math.max(0, durationMs - 1000));
    commands.push({
      type: 'scene.template.add',
      payload: {
        scene: {
          id: `scena-${i + 1}`,
          template: 'floating_insight',
          start_ms: start,
          duration_ms: Math.max(900, Math.min(5000, beat.duration_ms, durationMs - start)),
          accent: 'profile',
          content: { title: beat.label.slice(0, 34), detail: beat.reason.slice(0, 52) },
        },
      },
    });
  });
  return commands;
}

function captionCues(words: WordRef[]): { asset: string; row: Record<string, unknown> }[] {
  const cues: { asset: string; row: Record<string, unknown> }[] = [];
  let group: WordRef[] = [];
  const flush = () => {
    if (group.length === 0) return;
    const first = group[0];
    const last = group[group.length - 1];
    cues.push({
      asset: first.asset_id,
      row: {
        id: `cap-${cues.length + 1}`,
        start_ms: first.start_ms,
        end_ms: last.end_ms,
        text: group.map((w) => w.text).join(' '),
        words: group.map((w) => ({ text: w.text, start_ms: w.start_ms, end_ms: w.end_ms })),
      },
    });
    group = [];
  };
  for (const word of words) {
    const prev = group[group.length - 1];
    if (prev && (prev.asset_id !== word.asset_id || word.start_ms - prev.end_ms > 700 || group.length >= 5)) flush();
    group.push(word);
    if (/[.?!]$/.test(word.text)) flush();
    if (cues.length >= 40) break;
  }
  flush();
  return cues.slice(0, 40);
}

function demoSoundCommands(events: EventRef[]): Command[] {
  return events.map((event, i) => {
    const music = event.kind === 'sottofondo';
    return {
      type: 'audio.add',
      payload: {
        clip: {
          id: `suono-${i + 1}`,
          asset_sha256: `${shortHash(event.label)}${'0'.repeat(56)}`,
          filename: music ? `${event.label.toLowerCase().replace(/\s+/g, '-')}.mp3` : `accento-${i}.wav`,
          start_ms: event.output_start_ms,
          duration_ms: event.duration_ms,
          gain_db: event.gain_db ?? (music ? -20 : -12),
          bus: music ? 'music' : 'sfx',
        },
      },
    };
  });
}

/** Output-clock events of a sound payload (rendering truth = commands). */
export function demoEvents(payload: Record<string, unknown>, durationMs: number): EventRef[] {
  const commands = Array.isArray(payload.commands) ? (payload.commands as Command[]) : [];
  const removed = new Set(commands.filter((c) => c.type === 'audio.remove').map((c) => String(c.payload.clip_id)));
  const events: EventRef[] = [];
  for (const cmd of commands) {
    const row = cmd.type === 'audio.add' ? (cmd.payload.clip as Record<string, unknown> | undefined) : undefined;
    if (!row || typeof row.start_ms !== 'number' || typeof row.duration_ms !== 'number' || removed.has(String(row.id))) continue;
    const bus = String(row.bus ?? 'sfx');
    const event: EventRef = {
      output_start_ms: row.start_ms,
      duration_ms: row.duration_ms,
      kind: bus === 'music' ? 'sottofondo' : bus === 'voiceover' ? 'voce' : 'accento',
      label: String(row.filename ?? row.id ?? ''),
    };
    if (typeof row.gain_db === 'number') event.gain_db = row.gain_db;
    events.push(event);
  }
  const settings = (payload.settings ?? {}) as { music?: string | null; intensity?: string };
  if (!events.some((e) => e.kind === 'sottofondo') && commands.length === 0 && settings.music && settings.intensity !== 'off') {
    events.unshift({ output_start_ms: 0, duration_ms: durationMs, kind: 'sottofondo', label: `Sottofondo ${settings.music}` });
  }
  return events;
}

// ── derive (mirror of proposal_payloads.apply_edit) ───────────────────────
export function validateDemoEdit(edit: DeriveEdit): string | null {
  const value = edit as unknown as Record<string, unknown>;
  const int = (v: unknown, low: number, high: number) => typeof v === 'number' && Number.isInteger(v) && v >= low && v <= high;
  switch (edit.kind) {
    case 'cut_range':
    case 'speed': {
      if (typeof edit.asset_id !== 'string' || !edit.asset_id || edit.asset_id.length > 128) return 'edit.asset_id non valido.';
      if (!int(edit.start_ms, 0, 3_600_000)) return 'edit.start_ms deve essere un intero tra 0 e 3600000.';
      if (!int(edit.end_ms, 0, 3_600_000)) return 'edit.end_ms deve essere un intero tra 0 e 3600000.';
      if (edit.end_ms - edit.start_ms < MIN_CLIP_MS) return "L'intervallo deve durare almeno 100 ms.";
      if (edit.kind === 'cut_range' && edit.cut_kind !== 'editorial' && edit.cut_kind !== 'acoustic') return 'edit.cut_kind deve essere editorial o acoustic.';
      if (edit.kind === 'speed' && !int(edit.speed_pct, 50, 400)) return 'edit.speed_pct deve essere un intero tra 50 e 400.';
      if (edit.kind === 'speed' && value.muted !== undefined && typeof value.muted !== 'boolean') return 'edit.muted deve essere vero o falso.';
      return null;
    }
    case 'restore_cut':
      return typeof edit.cut_id === 'string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(edit.cut_id) ? null : 'edit.cut_id non valido.';
    case 'caption_text': {
      if (!int(edit.cue_index, 0, 10_000)) return 'edit.cue_index deve essere un intero tra 0 e 10000.';
      const text = edit.text;
      // eslint-disable-next-line no-control-regex
      if (typeof text !== 'string' || !text.trim() || text.length > 300 || /[\u0000-\u001f\u007f{}\\]/.test(text)) {
        return 'edit.text: da 1 a 300 caratteri, senza { } \\ o a capo.';
      }
      return null;
    }
    case 'commands':
      if (edit.mode !== 'append' && edit.mode !== 'replace') return 'edit.mode deve essere append o replace.';
      if (!Array.isArray(edit.commands) || edit.commands.length > MAX_COMMANDS) return `edit.commands: massimo ${MAX_COMMANDS} comandi.`;
      return null;
    case 'brand':
      return typeof edit.style_profile === 'string' && edit.style_profile.length > 0 && edit.style_profile.length <= 60 ? null : 'edit.style_profile non valido.';
    default:
      return 'edit.kind deve essere uno tra cut_range, restore_cut, speed, caption_text, commands, brand.';
  }
}

export interface DerivedContent {
  content: EditableContent;
  metrics: NodeMetrics;
  title: string;
  summary: string;
  warnings: NodeLight['warnings'];
}

/**
 * Applies one typed edit to a copy of `node`'s content. Throws DemoEditError
 * with the server's field and message when the edit is not applicable.
 */
export function applyDemoEdit(args: {
  node: NodeLight;
  content: EditableContent;
  parentPayload: Record<string, unknown> | null;
  edit: DeriveEdit;
  takes: Take[];
  pathDurationMs: number;
}): DerivedContent {
  const { node, content, edit, takes } = args;
  const payload = clone(content.payload);
  const sections: NodeDetail['sections'] = {};
  const stage = node.stage;
  const wrongStage = (allowed: string) => new DemoEditError('edit', `La modifica «${edit.kind}» si applica solo a ${allowed}.`);
  let short = '';
  let summary = '';
  let tradeoffs = "Controlla l'anteprima prima di portarla avanti.";
  const metrics: NodeMetrics = { ...node.metrics };
  const warnings: NodeLight['warnings'] = [];

  if (edit.kind === 'cut_range' || edit.kind === 'restore_cut' || edit.kind === 'speed') {
    if (stage !== 'story' && stage !== 'cut') throw wrongStage('storie e tagli: per cambiare le clip deriva il taglio');
    const before = payloadClips(content);
    const cuts = (content.sections.cuts ?? []).map((c) => ({ ...c }));
    let clips = before.map((c) => ({ ...c }));
    if (edit.kind === 'cut_range') {
      const index = clips.findIndex((c) => c.asset_id === edit.asset_id && c.start_ms <= edit.start_ms && edit.end_ms <= c.end_ms);
      if (index < 0) throw new DemoEditError('edit', 'Il taglio deve rientrare interamente in una clip mantenuta.');
      const clip = clips[index];
      const left = edit.start_ms - clip.start_ms;
      const right = clip.end_ms - edit.end_ms;
      if ((left > 0 && left < MIN_CLIP_MS) || (right > 0 && right < MIN_CLIP_MS)) {
        throw new DemoEditError('edit', 'Il taglio lascia un frammento troppo corto (minimo 100 ms per lato).');
      }
      const pieces: PayloadClip[] = [];
      if (left > 0) pieces.push({ ...clip, end_ms: edit.start_ms });
      if (right > 0) pieces.push({ ...clip, start_ms: edit.end_ms });
      clips = [...clips.slice(0, index), ...pieces, ...clips.slice(index + 1)];
      if (clips.length === 0) throw new DemoEditError('edit', "Non puoi tagliare l'intera proposta: lascia almeno una clip.");
      for (const t of [edit.start_ms, edit.end_ms]) {
        if (t !== clip.start_ms && t !== clip.end_ms && insideWord(edit.asset_id, t, takes)) {
          if (stage === 'cut') {
            throw new DemoEditError(`clips[${index}]`, `Il nuovo taglio a ${t} ms del take cade dentro una parola verificata: sposta il bordo fuori dalla parola.`);
          }
          warnings.push({ code: 'uncertain_edge', severity: 'warning', message: 'Un bordo cade dentro una parola: ascolta il raccordo.' });
        }
      }
      const id = `${stage === 'cut' ? 'gap' : 'cut'}-${shortHash(`${node.node_id}:${edit.asset_id}:${edit.start_ms}:${edit.end_ms}`)}`;
      cuts.push({
        cut_id: id,
        kind: stage === 'cut' ? 'acoustic' : edit.cut_kind,
        asset_id: edit.asset_id,
        start_ms: edit.start_ms,
        end_ms: edit.end_ms,
        text: rangeText(edit.asset_id, edit.start_ms, edit.end_ms, takes),
        restorable: true,
      });
      short = 'taglio';
      summary = `Taglio ${seconds(edit.start_ms)}–${seconds(edit.end_ms)} del take.`;
    } else if (edit.kind === 'restore_cut') {
      const cutIndex = cuts.findIndex((c) => c.cut_id === edit.cut_id);
      if (cutIndex < 0) throw new DemoEditError('edit.cut_id', 'Taglio non trovato in questa proposta.');
      const [gap] = cuts.splice(cutIndex, 1);
      const piece: PayloadClip = { asset_id: gap.asset_id, start_ms: gap.start_ms, end_ms: gap.end_ms, reason: 'Intervallo ripristinato' };
      const prevIndex = clips.findIndex((c) => c.asset_id === gap.asset_id && c.end_ms === gap.start_ms);
      const nextIndex = clips.findIndex((c) => c.asset_id === gap.asset_id && c.start_ms === gap.end_ms);
      if (prevIndex >= 0) {
        clips.splice(prevIndex + 1, 0, { ...piece, speed_pct: clips[prevIndex].speed_pct, muted: clips[prevIndex].muted });
      } else if (nextIndex >= 0) {
        clips.splice(nextIndex, 0, { ...piece, speed_pct: clips[nextIndex].speed_pct, muted: clips[nextIndex].muted });
      } else {
        const after = clips.reduce((best, c, i) => (c.asset_id === gap.asset_id && c.end_ms <= gap.start_ms && (best < 0 || c.end_ms >= clips[best].end_ms) ? i : best), -1);
        clips.splice(after + 1, 0, piece);
      }
      clips = mergeSeamless(clips);
      if (clips.length > MAX_CLIPS) throw new DemoEditError('clips', `'clips' deve contenere da 1 a ${MAX_CLIPS} clip.`);
      short = 'ripristino';
      summary = 'Taglio ripristinato.';
    } else {
      const index = clips.findIndex((c) => c.asset_id === edit.asset_id && c.start_ms <= edit.start_ms && edit.end_ms <= c.end_ms);
      if (index < 0) throw new DemoEditError('edit', "L'intervallo deve rientrare interamente in una clip mantenuta.");
      const clip = clips[index];
      const left = edit.start_ms - clip.start_ms;
      const right = clip.end_ms - edit.end_ms;
      if ((left > 0 && left < MIN_CLIP_MS) || (right > 0 && right < MIN_CLIP_MS)) {
        throw new DemoEditError('edit', 'Lascia almeno 100 ms per lato oppure seleziona fino al bordo della clip.');
      }
      const mid: PayloadClip = { ...clip, start_ms: edit.start_ms, end_ms: edit.end_ms };
      if (edit.speed_pct === 100) delete mid.speed_pct;
      else mid.speed_pct = edit.speed_pct;
      if (edit.muted) mid.muted = true;
      else delete mid.muted;
      const pieces: PayloadClip[] = [];
      if (left > 0) pieces.push({ ...clip, end_ms: edit.start_ms });
      pieces.push(mid);
      if (right > 0) pieces.push({ ...clip, start_ms: edit.end_ms });
      clips = [...clips.slice(0, index), ...pieces, ...clips.slice(index + 1)];
      const label = `${String(edit.speed_pct / 100).replace('.', ',')}x`;
      short = `velocità ${label}`;
      summary = `Velocità ${label} su ${seconds(edit.start_ms)}–${seconds(edit.end_ms)}${edit.muted ? ', audio muto.' : '.'}`;
    }
    if (clips.length > MAX_CLIPS) throw new DemoEditError('clips', `'clips' deve contenere da 1 a ${MAX_CLIPS} clip.`);
    tradeoffs = 'Riascolta i raccordi prima di portarla avanti.';
    payload.clips = clips.map((c) => {
      const row: PayloadClip = { asset_id: c.asset_id, start_ms: c.start_ms, end_ms: c.end_ms, reason: c.reason ?? '' };
      if (c.speed_pct !== undefined && c.speed_pct !== 100) row.speed_pct = c.speed_pct;
      if (c.muted) row.muted = true;
      return row;
    });
    if (stage === 'story') {
      payload.cut_items = cuts.map(({ text: _text, ...rest }) => ({ ...rest, reason: "Taglio dell'autore" }));
      delete payload.assembled_text;
    }
    sections.clips = withOutput(payload.clips as PayloadClip[]);
    sections.words = clipWords(payload.clips as PayloadClip[], takes);
    sections.text = sections.words.map((w) => w.text).join(' ');
    sections.cuts = cuts;
    sections.evidence = { takes: transcriptEvidence(payload.clips as PayloadClip[], takes) };
    const duration = (payload.clips as PayloadClip[]).reduce((sum, c) => sum + outputDuration(c), 0);
    const delta = duration - before.reduce((sum, c) => sum + outputDuration(c), 0);
    metrics.duration_ms = Math.max(0, node.metrics.duration_ms + delta);
    if (stage === 'cut') {
      const joinsDelta = joinsOf(payload.clips as PayloadClip[]) - joinsOf(before);
      metrics.joins_count = Math.max(0, (node.metrics.joins_count ?? joinsOf(before)) + joinsDelta);
      metrics.pause_removed_ms = Math.max(0, (node.metrics.pause_removed_ms ?? 0) - delta);
      sections.joins = joinsSection(payload.clips as PayloadClip[]);
      metrics.risky_joins = sections.joins.filter((j) => j.status !== 'ok').length;
      if (metrics.risky_joins > 0) {
        warnings.push({ code: 'risky_joins', severity: 'warning', message: `${metrics.risky_joins} raccordi stretti o tagliati da ascoltare.`, output_ms: sections.joins.find((j) => j.status !== 'ok')?.output_ms });
      }
    }
  } else if (edit.kind === 'caption_text') {
    if (stage !== 'look') throw wrongStage('proposte grafiche');
    const commands = (payload.commands as Command[] | undefined) ?? [];
    const sources = [...commands].reverse().find((c) => c.type === 'caption.sources.set');
    if (!sources) {
      throw new DemoEditError('edit', 'Questa grafica non ha sottotitoli espliciti (caption.sources.set): modificali con i comandi o chiedi una variante al Director.');
    }
    const cues = ((sources.payload.sources as { cues?: { id?: unknown }[] }[] | undefined) ?? []).flatMap((s) => s.cues ?? []);
    const cue = cues[edit.cue_index];
    if (!cue || typeof cue.id !== 'string') throw new DemoEditError('edit.cue_index', 'Sottotitolo non trovato.');
    commands.push({ type: 'caption.correct', payload: { caption_id: cue.id, text: edit.text.trim(), keep_word_timing: true } });
    payload.commands = commands;
    short = 'sottotitoli';
    summary = `Sottotitolo ${edit.cue_index + 1} corretto.`;
  } else if (edit.kind === 'commands') {
    if (stage === 'story') throw wrongStage('tagli, grafiche e suoni');
    const key = stage === 'cut' ? 'audio_commands' : 'commands';
    edit.commands.forEach((cmd, i) => checkCommand(cmd, stage, i));
    const next = [...(edit.mode === 'append' ? ((payload[key] as Command[] | undefined) ?? []) : []), ...clone(edit.commands)];
    if (next.length > MAX_COMMANDS) throw new DemoEditError(key, `'${key}' supera il limite di ${MAX_COMMANDS} comandi.`);
    if (stage === 'cut' && next.length === 0) delete payload[key];
    else payload[key] = next;
    short = 'comandi';
    summary = `${edit.commands.length} comandi ${edit.mode === 'append' ? 'aggiunti' : 'sostituiti'}.`;
  } else {
    if (stage !== 'look') throw wrongStage('proposte grafiche');
    const label = DEMO_STYLE_PROFILES[edit.style_profile];
    if (!label) throw new DemoEditError('edit.style_profile', 'Profilo di stile sconosciuto (vedi il brand kit).');
    const commands = ((payload.commands as Command[] | undefined) ?? []).filter((c) => !['style.profile.apply', 'caption.configure', 'caption.style'].includes(c.type));
    commands.push({ type: 'style.profile.apply', payload: { profile_id: edit.style_profile, version: 1, overrides: {} } });
    payload.commands = commands;
    payload.style_profile = edit.style_profile;
    metrics.style_label = label;
    short = label;
    summary = `Stile «${label}» applicato.`;
  }

  if (stage === 'look') {
    const commands = (payload.commands as Command[] | undefined) ?? [];
    metrics.element_count = commands.filter((c) => ELEMENT_TYPES.has(c.type)).length + commands.filter((c) => c.type === 'style.outro.set' && c.payload.template !== 'off').length;
    sections.beats = content.sections.beats ? clone(content.sections.beats) : [];
  }
  if (stage === 'sound') {
    sections.events = demoEvents(payload, args.pathDurationMs);
    metrics.has_music = sections.events.some((e) => e.kind === 'sottofondo');
  }
  if (canonical(payload) === canonical(content.payload)) throw new DemoEditError('edit', 'La modifica non cambia la proposta.');

  const suffix = ` · ${short}`;
  return {
    content: {
      payload,
      rationale: `Derivata da «${node.title}»: ${summary}`.slice(0, 1000),
      tradeoffs,
      limitations: content.limitations,
      sections,
    },
    metrics,
    title: node.title.slice(0, 120 - suffix.length).trimEnd() + suffix,
    summary: summary.slice(0, 240),
    warnings: warnings.slice(0, 8),
  };
}

function mergeSeamless(clips: PayloadClip[]): PayloadClip[] {
  const out: PayloadClip[] = [];
  for (const clip of clips) {
    const last = out[out.length - 1];
    if (last && last.asset_id === clip.asset_id && last.end_ms === clip.start_ms && (last.speed_pct ?? 100) === (clip.speed_pct ?? 100) && Boolean(last.muted) === Boolean(clip.muted)) {
      out[out.length - 1] = { ...last, end_ms: clip.end_ms };
    } else {
      out.push({ ...clip });
    }
  }
  return out;
}

function joinsSection(clips: PayloadClip[]) {
  const rows = withOutput(clips);
  const out: { output_ms: number; status: 'ok' | 'tight'; reason: string }[] = [];
  for (let i = 0; i + 1 < clips.length; i += 1) {
    const a = clips[i];
    const b = clips[i + 1];
    if (a.asset_id === b.asset_id && a.end_ms === b.start_ms) continue;
    out.push({ output_ms: rows[i + 1].output_start_ms, status: 'ok', reason: 'Raccordo su un bordo di parola.' });
  }
  return out;
}

function checkCommand(cmd: { type: string; payload: Record<string, unknown> }, stage: NodeLight['stage'], index: number) {
  const name = `edit.commands[${index}]`;
  if (!cmd || typeof cmd.type !== 'string' || !cmd.payload || typeof cmd.payload !== 'object' || Object.keys(cmd).sort().join(',') !== 'payload,type') {
    throw new DemoEditError(name, `${name} richiede esattamente 'type' e 'payload'.`);
  }
  const kind = cmd.type;
  if (kind.startsWith('history.') || kind === 'timeline.approve') throw new DemoEditError(name, `Il comando «${kind}» non è ammesso in una proposta.`);
  if (stage === 'look') {
    if (kind.startsWith('clip.')) throw new DemoEditError(name, `«${kind}» non è ammesso nella grafica: le clip si cambiano nel taglio.`);
    if (kind.startsWith('audio.')) throw new DemoEditError(name, `«${kind}» non è ammesso nella grafica: i suoni vanno nello step Suono.`);
    if (!LOOK_PREFIXES.some((p) => kind.startsWith(p))) throw new DemoEditError(name, `Comando grafico sconosciuto: «${kind}».`);
    return;
  }
  if (!kind.startsWith('audio.')) {
    throw new DemoEditError(name, `«${kind}» non è ammesso ${stage === 'sound' ? 'nello step Suono' : 'nei comandi audio del taglio'}: solo comandi audio.*.`);
  }
}

export function fieldError(index: number, error: DemoEditError): FieldError {
  return { index, field: error.field, message: error.message };
}
