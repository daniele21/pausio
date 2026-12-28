// Demo adapter: implements ProductionApi in memory from mock/demoProject.json.
// It follows the server rules of docs/PRODUCTION_TREE_API.md (status_version
// checks, children only under kept parents, approval bound to the digest,
// export only of approved and unchanged finals) and adds a clearly labelled
// *simulated* AI Director that answers open requests after a short delay.
// Loaded only with ?demo=1 through a dynamic import (separate chunk).
import fixture from '../mock/demoProject.json';
import { ApiError, type ProductionApi, type ProposeOptions, type StatusChange } from './client';
import { applyDemoEdit, DemoEditError, fieldError, payloadClips, prepareDemoDetail, validateDemoEdit, type DerivedContent } from './demoEditing';
import type { DeriveEdit, FieldError } from './v3';
import type { DemoControls, DirectorAccessApi, StudioApi, TakesApi } from './extras';
import {
  CHILD_STAGE,
  DEFAULT_SETTINGS,
  PARENT_STAGE,
  PREPARE_KINDS,
  type Origin,
  type PrepareKind,
  type PrepareResult,
  type Preparation,
  type ProposalDraft,
  type Settings,
  type UnchangedTree,
  type BeatRef,
  type Brief,
  type ClipRef,
  type Comparison,
  type CutRef,
  type DirectorRequest,
  type ErrorCode,
  type EventRef,
  type EvidenceKind,
  type FinalVideo,
  type Intensity,
  type JoinRef,
  type NodeDetail,
  type NodeLight,
  type NodeMetrics,
  type NodeSection,
  type ProjectSummary,
  type ProposeResult,
  type Queue,
  type RenderItem,
  type RenderKind,
  type RequestKind,
  type Stage,
  type Take,
  type TreeProjection,
} from './v3';

const STATUS_FOR: Record<ErrorCode, number> = {
  invalid_argument: 400,
  validation: 400,
  stage_order: 400,
  not_found: 404,
  forbidden: 403,
  stale_version: 409,
  conflict: 409,
  busy: 409,
  rate_limited: 429,
  not_implemented: 501,
  internal: 500,
};

function fail(code: ErrorCode, error: string, latest?: Record<string, unknown>): never {
  throw new ApiError(STATUS_FOR[code], { error, code, latest });
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function hashHex(input: string): string {
  // FNV-1a, repeated to 64 hex chars: deterministic fake digests for the demo.
  let out = '';
  let seed = 0x811c9dc5;
  for (let round = 0; out.length < 64; round += 1) {
    let h = seed ^ round;
    for (let i = 0; i < input.length; i += 1) {
      h ^= input.charCodeAt(i);
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    seed = h;
    out += h.toString(16).padStart(8, '0');
  }
  return out.slice(0, 64);
}

function seeded(id: string): () => number {
  let state = parseInt(hashHex(id).slice(0, 8), 16) || 1;
  return () => {
    state ^= state << 13;
    state ^= state >>> 17;
    state ^= state << 5;
    return ((state >>> 0) % 10000) / 10000;
  };
}

const IDLE_PREPARATION: Preparation = { running: false, kind: null, done: 0, total: 0, next: [], error: null };

const emptyTree = (session: string, title: string): TreeProjection => ({
  schema_version: 3,
  session,
  project_title: title,
  tree_version: 1,
  brief: null,
  brief_version: 0,
  coverage: [],
  takes: [],
  nodes: [],
  requests: [],
  finals: [],
  director: { active: true, last_seen_at: null, open_requests: 0, covers_all_takes: true },
  queue: { active: null, queued: [], recent: [] },
  next_actions: [],
  undo: null,
  settings: { ...DEFAULT_SETTINGS },
  preparation: { ...IDLE_PREPARATION },
});

type DetailContent = Pick<NodeDetail, 'payload' | 'rationale' | 'tradeoffs' | 'limitations'> & { sections: NodeDetail['sections'] };

/** One undoable author action (the server's event batch). `seq` = the tree_version it produced. */
interface StatusEvent {
  seq: number;
  changes: { node_id: string; from: NodeLight['status']; to: NodeLight['status'] }[];
  createdRequests: string[];
  cancelledRequests: string[];
  /** Nodes created by the action (author propose): discarded on undo. */
  created?: string[];
  /** Requests the action answered: reopened on undo. */
  answered?: string[];
  kind?: 'status' | 'propose';
}

/** Sequential take preparation (mirrors production_prepare on the server). */
interface DemoPreparation {
  steps: { kind: PrepareKind; assetIds: string[] }[];
  index: number;
  done: number;
  timer: ReturnType<typeof setTimeout> | null;
}

interface DemoProject {
  tree: TreeProjection;
  details: Map<string, DetailContent>;
  autoRequests: Set<string>;
  events: StatusEvent[];
  connected: boolean;
  /** Takes the simulated grant covers (adding a take needs a new grant). */
  grantedTakes: Set<string>;
  preparation: DemoPreparation | null;
  directorTimer: ReturnType<typeof setTimeout> | null;
  queueTimer: ReturnType<typeof setTimeout> | null;
  exportTimers: Map<string, ReturnType<typeof setTimeout>>;
  updatedAt: number;
}

export interface DemoOptions {
  /** Delay before the simulated Director answers open requests. Infinity disables it. */
  directorDelayMs?: number;
  /** Duration of each render/export phase. Infinity keeps items waiting (tests). */
  renderStepMs?: number;
  /** Simulated network latency for every call. */
  latencyMs?: number;
  now?: () => number;
}

interface Template {
  title: string;
  summary: string;
  rationale: string;
  tradeoffs: string;
  mood: 'calm' | 'neutral' | 'energetic';
  short?: boolean;
}

const TEMPLATES: Record<Stage, Template[]> = {
  story: [
    {
      title: 'Il trucco in 30 secondi',
      summary: "Solo hook ed esempio: la versione più rapida da guardare.",
      rationale: "Tiene la domanda d'apertura e l'esempio pratico, salta il contesto: arriva al punto subito.",
      tradeoffs: 'Meno spiegazione: chi non conosce il tema può perdersi.',
      mood: 'energetic',
      short: true,
    },
    {
      title: 'Dal rischio alla soluzione',
      summary: 'Parte da cosa può andare storto e chiude con il gesto pratico.',
      rationale: 'Costruisce tensione con un rischio concreto, poi la soluzione arriva come sollievo.',
      tradeoffs: "L'hook è meno diretto della domanda iniziale.",
      mood: 'neutral',
    },
    {
      title: 'Racconto in prima persona',
      summary: 'Più personale: come ho cambiato abitudine in una settimana.',
      rationale: "Usa le frasi in prima persona dei take 1 e 2 per creare fiducia prima dell'esempio.",
      tradeoffs: 'Più lungo di circa 10 secondi.',
      mood: 'calm',
    },
  ],
  cut: [
    {
      title: 'Naturale',
      summary: 'Tiene i respiri e le pause espressive.',
      rationale: 'Toglie solo le pause sopra il secondo e lascia i respiri tra le frasi.',
      tradeoffs: "Più lento: l'attenzione può calare a metà.",
      mood: 'calm',
    },
    {
      title: 'Bilanciato',
      summary: 'Toglie le pause lunghe senza toccare le frasi.',
      rationale: 'Accorcia le pause lunghe e tiene quelle che separano le idee.',
      tradeoffs: 'Due raccordi vanno ascoltati.',
      mood: 'neutral',
    },
    {
      title: 'Serrato',
      summary: 'Ritmo da reel; qualche raccordo da ascoltare.',
      rationale: 'Toglie quasi tutte le pause per un ritmo serrato da reel.',
      tradeoffs: 'Rischio di raccordi stretti sulle consonanti.',
      mood: 'energetic',
      short: true,
    },
  ],
  look: [
    {
      title: 'Sobrio',
      summary: 'Sottotitoli puliti, nessun elemento in movimento.',
      rationale: 'Lascia parlare il volto: solo sottotitoli e una chiusura con il brand.',
      tradeoffs: 'Meno aiuto visivo per chi guarda senza audio.',
      mood: 'calm',
    },
    {
      title: 'Editoriale',
      summary: 'Titolo iniziale e due cartelli sui numeri chiave.',
      rationale: 'Mette in evidenza i dati pronunciati con cartelli brevi nella parte alta.',
      tradeoffs: 'Due elementi coprono parte dello sfondo.',
      mood: 'neutral',
    },
    {
      title: 'Dinamico',
      summary: 'Zoom leggeri sui passaggi e parole chiave animate.',
      rationale: 'Dà ritmo con zoom leggeri a ogni passaggio e parole chiave in evidenza.',
      tradeoffs: 'Più movimento: può distrarre su LinkedIn.',
      mood: 'energetic',
    },
  ],
  sound: [
    {
      title: 'Sobrio',
      summary: 'Sottofondo leggero e un solo accento.',
      rationale: 'Un sottofondo leggero tiene unito il video senza coprire la voce.',
      tradeoffs: 'Poco riconoscibile.',
      mood: 'calm',
    },
    {
      title: 'Solo voce',
      summary: 'Nessun suono aggiunto: la voce originale.',
      rationale: 'La voce resta protagonista: utile se la piattaforma aggiunge la sua musica.',
      tradeoffs: 'Meno ritmo nei passaggi.',
      mood: 'calm',
    },
    {
      title: 'Ritmato',
      summary: 'Sottofondo presente e accenti sui passaggi.',
      rationale: 'Accenti sui cambi di idea e una salita prima della chiusura.',
      tradeoffs: 'Va controllato che non copra le consonanti.',
      mood: 'energetic',
    },
  ],
};

const STYLE_FOR: Record<string, string> = {
  Sobrio: 'Moltisanti Signature',
  Editoriale: 'Ibrida Avorio',
  Dinamico: 'Notte Elettrica',
};

export class DemoProductionApi implements ProductionApi {
  readonly mode = 'demo' as const;
  private projects = new Map<string, DemoProject>();
  private readonly directorDelayMs: number;
  private readonly renderStepMs: number;
  private readonly latencyMs: number;
  private readonly now: () => number;
  private seq = 0;

  constructor(options: DemoOptions = {}) {
    this.directorDelayMs = options.directorDelayMs ?? 6000;
    this.renderStepMs = options.renderStepMs ?? 1800;
    this.latencyMs = options.latencyMs ?? 140;
    this.now = options.now ?? (() => Date.now());
    this.reset();
  }

  // ── setup ────────────────────────────────────────────────
  reset(): void {
    for (const project of this.projects.values()) this.clearTimers(project);
    this.projects.clear();
    const tree = clone(fixture.tree) as unknown as TreeProjection;
    const nowSec = Math.floor(this.now() / 1000);
    const offset = nowSec - 40 - (tree.director.last_seen_at ?? nowSec);
    const shift = (v: number | null) => (v === null ? null : v + offset);
    for (const node of tree.nodes) node.created_at += offset;
    for (const request of tree.requests) {
      request.created_at += offset;
      request.updated_at += offset;
    }
    // The open request was sent «2 min fa».
    for (const request of tree.requests) if (request.status === 'open') request.created_at = request.updated_at = nowSec - 120;
    for (const final of tree.finals) final.approved_at = shift(final.approved_at);
    tree.director.last_seen_at = shift(tree.director.last_seen_at);
    const details = new Map<string, DetailContent>();
    for (const [id, raw] of Object.entries(fixture.details)) {
      const detail = clone(raw) as unknown as NodeDetail;
      details.set(id, {
        payload: detail.payload,
        rationale: detail.rationale,
        tradeoffs: detail.tradeoffs,
        limitations: detail.limitations,
        sections: detail.sections,
      });
    }
    const project: DemoProject = {
      tree,
      details,
      autoRequests: new Set(),
      events: [],
      connected: true,
      grantedTakes: new Set(tree.takes.map((t) => t.asset_id)),
      preparation: null,
      directorTimer: null,
      queueTimer: null,
      exportTimers: new Map(),
      updatedAt: nowSec - 40,
    };
    this.projects.set(tree.session, project);
    this.refreshDerived(project);
    this.scheduleDirector(project);
    this.scheduleQueue(project);
  }

  private clearTimers(project: DemoProject) {
    if (project.directorTimer) clearTimeout(project.directorTimer);
    if (project.queueTimer) clearTimeout(project.queueTimer);
    if (project.preparation?.timer) clearTimeout(project.preparation.timer);
    for (const timer of project.exportTimers.values()) clearTimeout(timer);
    project.directorTimer = null;
    project.queueTimer = null;
    project.exportTimers.clear();
  }

  private async wait<T>(fn: () => T): Promise<T> {
    if (this.latencyMs > 0) await new Promise((resolve) => setTimeout(resolve, this.latencyMs));
    return fn();
  }

  private project(session: string): DemoProject {
    const project = this.projects.get(session);
    if (!project) fail('not_found', 'Progetto non trovato.');
    return project;
  }

  private nowSec(): number {
    return Math.floor(this.now() / 1000);
  }

  private node(project: DemoProject, nodeId: string): NodeLight {
    const node = project.tree.nodes.find((n) => n.node_id === nodeId);
    if (!node) fail('not_found', 'Proposta non trovata.');
    return node;
  }

  private bump(project: DemoProject) {
    project.tree.tree_version += 1;
    project.updatedAt = this.nowSec();
    this.refreshDerived(project);
  }

  private ancestorsOf(project: DemoProject, node: NodeLight): NodeLight[] {
    const out: NodeLight[] = [];
    let parentId = node.parent_id;
    while (parentId) {
      const parent = project.tree.nodes.find((n) => n.node_id === parentId);
      if (!parent) break;
      out.unshift(parent);
      parentId = parent.parent_id;
    }
    return out;
  }

  private pathKept(project: DemoProject, node: NodeLight): boolean {
    return node.status === 'kept' && this.ancestorsOf(project, node).every((a) => a.status === 'kept');
  }

  private storyLetter(project: DemoProject, storyId: string): string {
    const stories = project.tree.nodes
      .filter((n) => n.stage === 'story')
      .sort((a, b) => a.rank - b.rank || a.created_at - b.created_at || a.node_id.localeCompare(b.node_id));
    const index = stories.findIndex((s) => s.node_id === storyId);
    return index >= 0 ? 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[index % 26] : '?';
  }

  private pathText(project: DemoProject, node: NodeLight | null): string {
    if (!node) return 'tutto lo step';
    return [...this.ancestorsOf(project, node), node]
      .map((n) => (n.stage === 'story' ? `Storia ${this.storyLetter(project, n.node_id)}` : n.title))
      .join(' › ');
  }

  private refreshDerived(project: DemoProject) {
    const tree = project.tree;
    // Like track B: every kept complete path is a final video.
    for (const leaf of tree.nodes) if (leaf.stage === 'sound' && this.pathKept(project, leaf)) this.ensureFinal(project, leaf);
    tree.director.open_requests = tree.requests.filter((r) => r.status === 'open').length;
    tree.director.active = project.connected;
    tree.director.covers_all_takes = project.connected && tree.takes.every((t) => project.grantedTakes.has(t.asset_id));
    const last = project.events[project.events.length - 1];
    tree.undo = last ? { event_seq: last.seq, label: this.undoLabel(project, last) } : null;
    this.refreshPreparation(project);
    tree.queue = {
      active: tree.queue.active,
      queued: tree.queue.queued.map((item, i) => ({ ...item, position: i + 1 })),
      recent: tree.queue.recent.slice(0, 8),
    };
    const actions: TreeProjection['next_actions'] = [];
    for (const request of tree.requests.filter((r) => r.status === 'open').slice(0, 4)) {
      const target = request.target_node_id ? tree.nodes.find((n) => n.node_id === request.target_node_id) ?? null : null;
      actions.push({
        actor: 'director',
        step: request.stage,
        parent_id: request.target_node_id,
        message: `Proponi ${STAGE_TEXT[request.stage]} per «${this.pathText(project, target)}».`,
      });
    }
    for (const final of tree.finals) {
      if (final.approved_digest !== final.composed_digest) {
        actions.push({ actor: 'author', step: 'export', parent_id: null, message: `Conferma «${final.title}» per esportarlo.` });
      }
    }
    tree.next_actions = actions;
  }

  // ── projects ─────────────────────────────────────────────
  listProjects(): Promise<{ projects: ProjectSummary[] }> {
    return this.wait(() => ({
      projects: [...this.projects.values()]
        .map((p) => ({
          session: p.tree.session,
          project_title: p.tree.project_title,
          takes: p.tree.takes.length,
          finals_ready: p.tree.finals.filter((f) => f.export.status === 'ready').length,
          updated_at: p.updatedAt,
        }))
        .sort((a, b) => (b.updated_at ?? 0) - (a.updated_at ?? 0)),
    }));
  }

  createProject(title: string): Promise<ProjectSummary> {
    return this.wait(() => {
      const clean = title.trim();
      if (!clean || clean.length > 120) fail('validation', 'Il nome deve avere da 1 a 120 caratteri.');
      let base = clean
        .toLowerCase()
        .normalize('NFD')
        .replace(/[̀-ͯ]/g, '')
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .slice(0, 40);
      if (!base) base = 'progetto';
      let session = base;
      for (let i = 2; this.projects.has(session); i += 1) session = `${base}-${i}`;
      const tree = emptyTree(session, clean);
      const project: DemoProject = {
        tree,
        details: new Map(),
        autoRequests: new Set(),
        events: [],
        connected: true,
        grantedTakes: new Set(),
        preparation: null,
        directorTimer: null,
        queueTimer: null,
        exportTimers: new Map(),
        updatedAt: this.nowSec(),
      };
      this.projects.set(session, project);
      this.refreshDerived(project);
      return { session, project_title: clean, takes: 0, finals_ready: 0, updated_at: project.updatedAt };
    });
  }

  // ── reads ────────────────────────────────────────────────
  getTree(session: string): Promise<TreeProjection>;
  getTree(session: string, sinceVersion: number | undefined): Promise<TreeProjection | UnchangedTree>;
  getTree(session: string, sinceVersion?: number): Promise<TreeProjection | UnchangedTree> {
    return this.wait(() => {
      const project = this.project(session);
      this.refreshDerived(project);
      const tree = project.tree;
      if (sinceVersion !== undefined && sinceVersion === tree.tree_version) {
        // Same shape as the server: the volatile fields only.
        const unchanged: UnchangedTree = {
          schema_version: 3,
          session,
          tree_version: tree.tree_version,
          unchanged: true,
          takes: clone(tree.takes),
          queue: clone(tree.queue),
          director: clone(tree.director),
          finals: clone(tree.finals),
          preparation: clone(tree.preparation),
        };
        return unchanged;
      }
      return clone(tree);
    });
  }

  getNode(session: string, nodeId: string, sections?: NodeSection[]): Promise<NodeDetail> {
    return this.wait(() => {
      const project = this.project(session);
      const node = this.node(project, nodeId);
      const content = project.details.get(nodeId) ?? this.synthesizeDetail(project, node);
      if (!project.details.has(nodeId)) project.details.set(nodeId, content);
      this.prepareForEditors(project, node, content);
      const allSections: NodeDetail['sections'] = { ...clone(content.sections), metrics: clone(node.metrics), preview: clone(node.preview) };
      const picked: NodeDetail['sections'] = {};
      const wanted = sections && sections.length ? sections : (Object.keys(allSections) as NodeSection[]);
      for (const key of wanted) {
        if (allSections[key] !== undefined) (picked as Record<string, unknown>)[key] = allSections[key];
      }
      return {
        node: clone(node),
        path: clone(this.ancestorsOf(project, node)),
        payload: clone(content.payload),
        rationale: content.rationale,
        tradeoffs: content.tradeoffs,
        limitations: content.limitations,
        sections: picked,
      };
    });
  }

  private synthesizeDetail(project: DemoProject, node: NodeLight): DetailContent {
    const rand = seeded(node.node_id);
    const duration = node.metrics.duration_ms;
    const takes = project.tree.takes;
    const parentDetail = node.parent_id ? project.details.get(node.parent_id) : undefined;
    const sections: NodeDetail['sections'] = {};
    let payload: Record<string, unknown> = {};
    if (node.stage === 'story' || node.stage === 'cut') {
      let clips: ClipRef[] = (parentDetail?.sections.clips as ClipRef[] | undefined) ?? [];
      if (clips.length === 0) {
        const pieces = 3;
        let out = 0;
        clips = Array.from({ length: pieces }, (_, i) => {
          const take = takes[i % Math.max(1, takes.length)];
          const len = Math.round(duration / pieces);
          const start = 1000 + Math.round(rand() * 20000);
          const clip: ClipRef = {
            asset_id: take?.asset_id ?? 'take',
            start_ms: start,
            end_ms: start + len,
            reason: ['Hook: domanda diretta.', 'Tesi in una frase.', 'Esempio e chiusura.'][i] ?? 'Passaggio.',
            output_start_ms: out,
          };
          out += len;
          return clip;
        });
      }
      sections.clips = clips;
      payload = { clips: clips.map(({ output_start_ms: _skip, ...rest }) => rest) };
    }
    if (node.stage === 'story') {
      sections.text =
        "Quante password hai riciclato quest'anno? Un password manager le ricorda al posto tuo. Te lo mostro con un esempio concreto e in cinque minuti hai finito.";
      payload.exclusions = [];
    }
    if (node.stage === 'cut') {
      const joinsCount = Math.min(6, node.metrics.joins_count ?? 4);
      const risky = node.metrics.risky_joins ?? 0;
      const joins: JoinRef[] = Array.from({ length: joinsCount }, (_, i) => ({
        output_ms: Math.round(((i + 1) * duration) / (joinsCount + 1)),
        status: i < risky ? 'tight' : 'ok',
        reason: i < risky ? 'Consonante vicina al taglio: ascolta.' : 'Pausa naturale tra frasi.',
      }));
      sections.joins = joins;
      const cuts: CutRef[] = Array.from({ length: 3 }, (_, i) => {
        const clip = (sections.clips ?? [])[i % Math.max(1, (sections.clips ?? []).length)];
        const start = (clip?.start_ms ?? 0) + 2000 + i * 1500;
        return {
          cut_id: `${node.node_id}-c${i + 1}`,
          kind: 'acoustic',
          asset_id: clip?.asset_id ?? '',
          start_ms: start,
          end_ms: start + 600 + Math.round(rand() * 900),
          text: '',
          restorable: true,
        };
      });
      sections.cuts = cuts;
      payload.engine = { vad: 'silero', threshold: 50, padding_ms: node.title === 'Serrato' ? 120 : 240 };
    }
    if (node.stage === 'look') {
      const count = Math.max(1, Math.min(6, node.metrics.element_count ?? 2));
      const kinds = ['titolo', 'numero', 'schema', 'parola chiave', 'cartello', 'chiusura'];
      const beats: BeatRef[] = Array.from({ length: count }, (_, i) => ({
        output_start_ms: i === count - 1 && count > 1 ? Math.max(0, duration - 3000) : Math.round((i * duration) / (count + 1)),
        duration_ms: 2500 + Math.round(rand() * 2000),
        kind: i === count - 1 && count > 1 ? 'chiusura' : kinds[i % kinds.length],
        label: i === 0 ? 'Quante password ricicli?' : i === count - 1 && count > 1 ? 'Logo e invito' : `Passaggio ${i}`,
        reason: i === 0 ? "Rinforza l'hook." : 'Sottolinea il passaggio pronunciato.',
      }));
      sections.beats = beats;
      payload = { direction: { id: node.title.toLowerCase(), label: node.title }, style_profile: node.metrics.style_label ?? 'Sobrio', commands: [] };
    }
    if (node.stage === 'sound') {
      const events: EventRef[] = [];
      if (node.metrics.has_music) {
        events.push({ output_start_ms: 0, duration_ms: duration, kind: 'sottofondo', label: 'Musica 02', gain_db: -22 });
      }
      const accents = node.metrics.intensity === 'expressive' ? 3 : node.metrics.intensity === 'balanced' ? 2 : node.metrics.intensity === 'minimal' ? 1 : 0;
      for (let i = 0; i < accents; i += 1) {
        events.push({
          output_start_ms: Math.round(((i + 1) * duration) / (accents + 2)),
          duration_ms: 600,
          kind: 'accento',
          label: i === 0 ? "Dopo l'hook" : `Passaggio ${i + 1}`,
          gain_db: -12,
        });
      }
      sections.events = events;
      payload = { settings: { music: node.metrics.has_music ? '02' : null, intensity: node.metrics.intensity ?? 'off' }, commands: [] };
    }
    return {
      payload,
      rationale: node.summary,
      tradeoffs: '',
      limitations: '',
      sections,
    };
  }

  // ── writes ───────────────────────────────────────────────
  saveBrief(session: string, expectedTreeVersion: number, brief: Brief): Promise<TreeProjection> {
    return this.wait(() => {
      const project = this.project(session);
      if (expectedTreeVersion !== project.tree.tree_version) {
        fail('stale_version', 'Il progetto è cambiato nel frattempo: ricarica e riprova.', { tree_version: project.tree.tree_version });
      }
      if (!brief.audience.trim() || !brief.thesis.trim()) fail('validation', 'Scrivi a chi parli e cosa deve capire.');
      if (brief.target_duration_s !== null && (!Number.isInteger(brief.target_duration_s) || brief.target_duration_s < 5 || brief.target_duration_s > 1800)) {
        fail('validation', 'La durata deve essere tra 5 e 1800 secondi.');
      }
      const changed = JSON.stringify(project.tree.brief) !== JSON.stringify(brief);
      project.tree.brief = clone(brief);
      if (changed) {
        project.tree.brief_version += 1;
        for (const node of project.tree.nodes) if (node.stage === 'story') node.stale = { ...node.stale, brief: true };
      }
      this.bump(project);
      return clone(project.tree);
    });
  }

  /**
   * Same rules as production_tree_ops.derive: one derived sibling per node
   * (same parent, `derived_from` set, origin author, original untouched); the
   * parent must be kept; `dry_run` returns the indexed errors without writing.
   * The creation is recorded like a status event so `undo` discards it.
   */
  derive(session: string, nodeIds: string[], edit: DeriveEdit, title?: string, dryRun?: boolean): Promise<ProposeResult> {
    return this.wait(() => {
      const project = this.project(session);
      if (!Array.isArray(nodeIds) || nodeIds.length < 1 || nodeIds.length > 16 || new Set(nodeIds).size !== nodeIds.length) {
        fail('invalid_argument', 'node_ids: da 1 a 16 proposte distinte.');
      }
      const shapeError = validateDemoEdit(edit);
      if (shapeError) fail('invalid_argument', shapeError);
      const cleanTitle = title === undefined ? undefined : title.trim();
      if (cleanTitle !== undefined && (!cleanTitle || cleanTitle.length > 120 || /[\n\r\t]/.test(cleanTitle))) {
        fail('invalid_argument', 'title: da 1 a 120 caratteri su una riga.');
      }
      const errors: FieldError[] = [];
      const built: { node: NodeLight; derived: DerivedContent }[] = [];
      nodeIds.forEach((nodeId, index) => {
        const node = project.tree.nodes.find((n) => n.node_id === nodeId);
        if (!node) {
          errors.push({ index, field: `node_ids[${index}]`, message: 'Proposta non trovata.' });
          return;
        }
        const parent = node.parent_id ? project.tree.nodes.find((n) => n.node_id === node.parent_id) : null;
        if (node.parent_id && (!parent || parent.status !== 'kept')) {
          errors.push({ index, field: `node_ids[${index}]`, message: 'Porta avanti prima la proposta di partenza.' });
          return;
        }
        try {
          const derived = applyDemoEdit({
            node,
            content: this.editableContent(project, node),
            parentPayload: parent ? this.editableContent(project, parent).payload : null,
            edit,
            takes: project.tree.takes,
            pathDurationMs: parent?.metrics.duration_ms ?? node.metrics.duration_ms,
          });
          built.push({ node, derived });
        } catch (error) {
          if (error instanceof DemoEditError) errors.push(fieldError(index, error));
          else throw error;
        }
      });
      if (errors.length > 0) {
        if (dryRun) return { dry_run: true, created: [], errors: errors.slice(0, 32), tree_version: project.tree.tree_version };
        const more = errors.length > 1 ? ` (+${errors.length - 1} altri problemi)` : '';
        throw new ApiError(400, { error: `${errors[0].message}${more}`.slice(0, 480), code: 'validation', details: errors.slice(0, 32) });
      }
      if (dryRun) return { dry_run: true, created: [], errors: [], tree_version: project.tree.tree_version };
      const created: string[] = [];
      for (const { node, derived } of built) {
        const siblings = project.tree.nodes.filter((n) => n.parent_id === node.parent_id && n.stage === node.stage);
        const nodeId = `${node.stage.slice(0, 2)}-a${++this.seq}`;
        project.tree.nodes.push({
          node_id: nodeId,
          stage: node.stage,
          parent_id: node.parent_id,
          derived_from: node.node_id,
          origin: 'author',
          actor: 'studio',
          title: cleanTitle ?? derived.title,
          summary: derived.summary,
          rank: siblings.reduce((max, n) => Math.max(max, n.rank), 0) + 1,
          recommended: false,
          status: 'proposed',
          status_version: 0,
          created_at: this.nowSec(),
          metrics: derived.metrics,
          warnings: derived.warnings,
          stale: { ...node.stale },
          preview: { status: 'none' },
          answers_request_id: null,
        });
        project.details.set(nodeId, derived.content);
        created.push(nodeId);
      }
      this.bump(project);
      // Undo of a derivation discards the new nodes (production_tree_ops.undo);
      // `expected_event_seq` is the tree_version returned here, as on the server.
      project.events.push({
        seq: project.tree.tree_version,
        changes: created.map((id) => ({ node_id: id, from: 'discarded' as const, to: 'proposed' as const })),
        createdRequests: [],
        cancelledRequests: [],
      });
      return { dry_run: false, created, errors: [], tree_version: project.tree.tree_version };
    });
  }

  /** Detail content of a node, completed with what the editors read (demo only). */
  private editableContent(project: DemoProject, node: NodeLight): DetailContent {
    let content = project.details.get(node.node_id);
    if (!content) {
      content = this.synthesizeDetail(project, node);
      project.details.set(node.node_id, content);
    }
    this.prepareForEditors(project, node, content);
    return content;
  }

  private prepareForEditors(project: DemoProject, node: NodeLight, content: DetailContent): void {
    prepareDemoDetail(content, node, project.tree.takes, () => {
      const clipNode = [node, ...this.ancestorsOf(project, node).reverse()].find((n) => n.stage === 'cut' || n.stage === 'story');
      return clipNode && clipNode !== node ? payloadClips(this.editableContent(project, clipNode)) : [];
    });
  }

  setStatus(session: string, changes: StatusChange[], _reason?: string): Promise<TreeProjection> {
    return this.wait(() => {
      const project = this.project(session);
      if (!Array.isArray(changes) || changes.length === 0 || changes.length > 64) fail('invalid_argument', 'Da 1 a 64 cambi di stato per chiamata.');
      const targets = changes.map((change) => {
        const node = this.node(project, change.node_id);
        if (change.expected_status_version !== node.status_version) {
          fail('stale_version', 'La proposta è cambiata nel frattempo.', { node: clone(node) });
        }
        return { node, change };
      });
      // Like the server: the action's seq is the tree_version it produces (bump below).
      const event: StatusEvent = { seq: project.tree.tree_version + 1, changes: [], createdRequests: [], cancelledRequests: [], kind: 'status' };
      for (const { node, change } of targets) {
        if (node.status === change.status) continue;
        event.changes.push({ node_id: node.node_id, from: node.status, to: change.status });
        node.status = change.status;
        node.status_version += 1;
      }
      if (event.changes.length === 0) return clone(project.tree);
      for (const { node, change } of targets) {
        if (change.status === 'kept') {
          const created = project.tree.settings.auto_requests ? this.autoRequest(project, node) : null;
          if (created) event.createdRequests.push(created);
        } else {
          for (const request of project.tree.requests) {
            if (request.status === 'open' && request.target_node_id === node.node_id && project.autoRequests.has(request.request_id)) {
              request.status = 'cancelled';
              request.updated_at = this.nowSec();
              event.cancelledRequests.push(request.request_id);
            }
          }
        }
      }
      project.events.push(event);
      this.bump(project);
      this.scheduleDirector(project);
      return clone(project.tree);
    });
  }

  /** Keeping a node opens the request for the next step (plan §3.4), unless one exists. */
  private autoRequest(project: DemoProject, node: NodeLight): string | null {
    const child = CHILD_STAGE[node.stage];
    if (!child || !this.pathKept(project, node)) return null;
    const hasChildren = project.tree.nodes.some((n) => n.parent_id === node.node_id && n.status !== 'discarded');
    const hasOpen = project.tree.requests.some((r) => r.status === 'open' && r.target_node_id === node.node_id && r.stage === child);
    if (hasChildren || hasOpen) return null;
    const request = this.newRequest(project, child, node.node_id, 'proposals', '');
    project.autoRequests.add(request.request_id);
    return request.request_id;
  }

  private newRequest(project: DemoProject, stage: Stage, targetId: string | null, kind: RequestKind, note: string): DirectorRequest {
    const target = targetId ? this.node(project, targetId) : null;
    const now = this.nowSec();
    const path = this.pathText(project, target);
    const ask =
      kind === 'variant' && target
        ? `crea una nuova versione di «${target.title}» (${path})`
        : `proponi ${STAGE_TEXT[stage]} per «${path}»`;
    const request: DirectorRequest = {
      request_id: `rq-d${++this.seq}`,
      stage,
      target_node_id: targetId,
      kind,
      note,
      status: 'open',
      answered_by: [],
      created_at: now,
      updated_at: now,
      chat_message: `Pausio · progetto «${project.tree.project_title}»: ${ask}.${note ? ` Indicazioni dell'autore: ${note}` : ''} Leggi le richieste aperte con pausio_get_overview.`,
    };
    project.tree.requests.unshift(request);
    return request;
  }

  undo(session: string, expectedEventSeq: number): Promise<TreeProjection> {
    return this.wait(() => {
      const project = this.project(session);
      const event = project.events[project.events.length - 1];
      if (!event) fail('not_found', 'Nessuna azione da annullare.');
      if (event.seq !== expectedEventSeq) fail('stale_version', "L'ultima azione da annullare è cambiata: ricarica.", { event_seq: event.seq, tree_version: project.tree.tree_version });
      // Same rule as the server: refuse when a proposal moved after the action.
      const moved = event.changes.filter((c) => this.node(project, c.node_id).status !== c.to);
      const keptLater = (event.created ?? []).filter((id) => this.node(project, id).status === 'kept');
      if (moved.length > 0 || keptLater.length > 0) {
        fail('conflict', 'Una proposta è cambiata dopo questa azione: annullamento non possibile.', { tree_version: project.tree.tree_version });
      }
      project.events.pop();
      for (const change of [...event.changes].reverse()) {
        const node = this.node(project, change.node_id);
        node.status = change.from;
        node.status_version += 1;
      }
      for (const id of event.created ?? []) {
        const node = this.node(project, id);
        if (node.status !== 'discarded') {
          node.status = 'discarded';
          node.status_version += 1;
        }
      }
      for (const id of event.answered ?? []) {
        const request = project.tree.requests.find((r) => r.request_id === id);
        if (request && request.status === 'answered') {
          request.answered_by = request.answered_by.filter((n) => !(event.created ?? []).includes(n));
          if (request.answered_by.length === 0) request.status = 'open';
          request.updated_at = this.nowSec();
        }
      }
      for (const id of event.createdRequests) {
        const request = project.tree.requests.find((r) => r.request_id === id);
        if (request && request.status === 'open') request.status = 'cancelled';
      }
      for (const id of event.cancelledRequests) {
        const request = project.tree.requests.find((r) => r.request_id === id);
        if (request && request.status === 'cancelled') request.status = 'open';
      }
      this.bump(project);
      return clone(project.tree);
    });
  }

  private undoLabel(project: DemoProject, event: StatusEvent): string {
    const name = (id: string) => {
      const node = project.tree.nodes.find((n) => n.node_id === id);
      if (!node) return 'una proposta';
      return `“${node.stage === 'story' ? `Storia ${this.storyLetter(project, node.node_id)}` : node.title}”`;
    };
    const count = (n: number) => (n === 1 ? '1 proposta' : `${n} proposte`);
    if (event.created && event.created.length > 0) {
      return event.created.length === 1 ? `Aggiungi ${name(event.created[0])}` : `Aggiungi ${count(event.created.length)}`;
    }
    const verb = (c: StatusEvent['changes'][number]) =>
      c.to === 'kept' ? 'Porta avanti' : c.to === 'discarded' ? 'Scarta' : c.from === 'kept' ? 'Non portare avanti' : 'Ripristina';
    const verbs = new Set(event.changes.map(verb));
    if (event.changes.length === 1) return `${verb(event.changes[0])} ${name(event.changes[0].node_id)}`;
    if (verbs.size === 1) return `${[...verbs][0]} ${count(event.changes.length)}`;
    return `Cambia lo stato di ${count(event.changes.length)}`;
  }

  /** Author proposal from Studio (e.g. «Esporta senza suoni aggiunti»): origin author, actor studio. */
  propose(session: string, stage: Stage, parentId: string | null, proposals: ProposalDraft[], opts: ProposeOptions = {}): Promise<ProposeResult> {
    return this.wait(() => {
      const project = this.project(session);
      if (!Array.isArray(proposals) || proposals.length < 1 || proposals.length > 16) fail('invalid_argument', 'proposals: da 1 a 16 proposte per chiamata.');
      const expected = PARENT_STAGE[stage];
      const parent = parentId ? project.tree.nodes.find((n) => n.node_id === parentId) ?? null : null;
      let order: string | null = null;
      if (expected === null && parentId !== null) order = 'Le storie non hanno una proposta di partenza: parent_id deve essere null.';
      else if (expected !== null && (!parent || parent.stage !== expected)) order = 'Proposta di partenza non trovata o dello step sbagliato.';
      else if (parent && parent.status !== 'kept') order = 'Porta avanti prima la proposta di partenza.';
      const errors: ProposeResult['errors'] = [];
      if (order) errors.push({ index: null, field: 'parent_id', message: order });
      proposals.forEach((raw, index) => {
        const title = typeof raw.title === 'string' ? raw.title.trim() : '';
        if (!title || title.length > 120) errors.push({ index, field: 'title', message: 'title: da 1 a 120 caratteri.' });
        if (typeof raw.summary !== 'string' || !raw.summary.trim() || raw.summary.length > 240) errors.push({ index, field: 'summary', message: 'summary: da 1 a 240 caratteri.' });
        if (typeof raw.rationale !== 'string' || !raw.rationale.trim()) errors.push({ index, field: 'rationale', message: 'rationale: scrivi il motivo.' });
        if (stage === 'sound') {
          const settings = raw.settings as { music?: unknown; intensity?: unknown } | undefined;
          if (!settings || !('music' in settings) || !['off', 'minimal', 'balanced', 'expressive'].includes(String(settings.intensity))) {
            errors.push({ index, field: 'settings', message: 'settings richiede music e intensity.' });
          }
        }
      });
      if (opts.dryRun) return { dry_run: true, created: [], errors, tree_version: project.tree.tree_version };
      if (errors.length > 0) fail(order ? 'stage_order' : 'validation', errors[0].message);
      const event: StatusEvent = { seq: project.tree.tree_version + 1, changes: [], createdRequests: [], cancelledRequests: [], created: [], answered: [], kind: 'propose' };
      // An open auto-request for this path closes by itself (undo reopens it).
      const request =
        (opts.answersRequestId && project.tree.requests.find((r) => r.request_id === opts.answersRequestId && r.status !== 'cancelled')) ||
        project.tree.requests.find((r) => r.status === 'open' && r.kind === 'proposals' && r.stage === stage && r.target_node_id === parentId && project.autoRequests.has(r.request_id)) ||
        null;
      for (const raw of proposals) {
        const settings = (raw.settings ?? {}) as { music?: string | null; intensity?: Intensity };
        const baseDuration = parent?.metrics.duration_ms ?? 0;
        const metrics: NodeMetrics =
          stage === 'sound'
            ? { duration_ms: baseDuration, intensity: settings.intensity ?? 'off', has_music: settings.music !== null && settings.music !== undefined }
            : stage === 'look'
              ? { duration_ms: baseDuration, element_count: Array.isArray(raw.commands) ? raw.commands.length : 0, style_label: String(raw.style_profile ?? '') }
              : { duration_ms: baseDuration };
        const id = this.addNode(project, {
          stage,
          parent_id: parentId,
          derived_from: null,
          title: String(raw.title).trim(),
          summary: String(raw.summary).trim(),
          rationale: String(raw.rationale),
          tradeoffs: String(raw.tradeoffs ?? ''),
          metrics,
          requestId: request ? request.request_id : null,
          recommended: raw.recommended === true,
          origin: 'author',
        });
        event.created?.push(id);
      }
      if (request) {
        request.status = 'answered';
        request.answered_by = [...request.answered_by, ...(event.created ?? [])];
        request.updated_at = this.nowSec();
        event.answered?.push(request.request_id);
      }
      project.events.push(event);
      this.bump(project);
      return { dry_run: false, created: [...(event.created ?? [])], errors: [], tree_version: project.tree.tree_version };
    });
  }

  saveSettings(session: string, expectedTreeVersion: number, settings: Partial<Settings>): Promise<TreeProjection> {
    return this.wait(() => {
      const project = this.project(session);
      const keys = Object.keys(settings ?? {});
      if (keys.length === 0 || keys.some((k) => !(k in DEFAULT_SETTINGS))) fail('invalid_argument', 'settings: campi ammessi auto_requests.');
      if (keys.some((k) => typeof (settings as Record<string, unknown>)[k] !== 'boolean')) fail('invalid_argument', 'settings.auto_requests deve essere vero o falso.');
      if (expectedTreeVersion !== project.tree.tree_version) {
        fail('stale_version', 'Il progetto è cambiato: ricarica e riprova.', { tree_version: project.tree.tree_version });
      }
      project.tree.settings = { ...project.tree.settings, ...settings };
      this.bump(project);
      return clone(project.tree);
    });
  }

  /** Sequential preparation like the server: one kind after the other, only what is missing. */
  prepareTakes(session: string, assetIds?: string[], kinds?: PrepareKind[]): Promise<PrepareResult> {
    return this.wait(() => {
      const project = this.project(session);
      const wanted = kinds ?? [...PREPARE_KINDS];
      if (wanted.length === 0 || new Set(wanted).size !== wanted.length || wanted.some((k) => !(PREPARE_KINDS as readonly string[]).includes(k))) {
        fail('invalid_argument', 'kinds: valori ammessi proxy, transcript, audio_qc.');
      }
      const ids = assetIds ?? project.tree.takes.map((t) => t.asset_id);
      if (ids.length === 0 || ids.length > 32 || new Set(ids).size !== ids.length) fail('invalid_argument', 'asset_ids: da 1 a 32 video distinti.');
      const takes = ids.map((id) => project.tree.takes.find((t) => t.asset_id === id) ?? fail('not_found', 'Video non trovato nel progetto.'));
      if (project.preparation) fail('busy', 'Preparazione già in corso: aspetta che finisca.');
      const steps = PREPARE_KINDS.filter((kind) => wanted.includes(kind))
        .map((kind) => ({ kind, assetIds: takes.filter((t) => !t.prepared[kind] && (kind === 'proxy' || t.has_audio)).map((t) => t.asset_id) }))
        .filter((step) => step.assetIds.length > 0);
      if (steps.length > 0) {
        for (const take of takes) if (steps.some((s) => s.assetIds.includes(take.asset_id))) take.error = null;
        project.preparation = { steps, index: 0, done: 0, timer: null };
        this.refreshPreparation(project);
        this.schedulePreparation(project);
      }
      return {
        started: steps.length > 0,
        steps: steps.map((s) => ({ kind: s.kind, asset_ids: [...s.assetIds] })),
        takes: clone(project.tree.takes),
        preparation: clone(project.tree.preparation),
      };
    });
  }

  private schedulePreparation(project: DemoProject) {
    const prep = project.preparation;
    if (!prep || prep.timer || !Number.isFinite(this.renderStepMs)) return;
    prep.timer = setTimeout(() => {
      prep.timer = null;
      this.advancePreparation(project.tree.session);
    }, this.renderStepMs);
  }

  /** One take of the current kind is done (timer target and test hook). Never bumps tree_version. */
  advancePreparation(session: string): void {
    const project = this.project(session);
    const prep = project.preparation;
    if (!prep) return;
    const step = prep.steps[prep.index];
    const take = project.tree.takes.find((t) => t.asset_id === step.assetIds[prep.done]);
    if (take) take.prepared[step.kind] = true;
    prep.done += 1;
    if (prep.done >= step.assetIds.length) {
      prep.index += 1;
      prep.done = 0;
    }
    if (prep.index >= prep.steps.length) project.preparation = null;
    this.refreshPreparation(project);
    this.schedulePreparation(project);
  }

  private refreshPreparation(project: DemoProject) {
    const prep = project.preparation;
    const tree = project.tree;
    if (!prep) {
      for (const take of tree.takes) take.preparing = false;
      tree.preparation = { ...IDLE_PREPARATION };
      return;
    }
    const step = prep.steps[prep.index];
    const pending = new Set([...step.assetIds.slice(prep.done), ...prep.steps.slice(prep.index + 1).flatMap((s) => s.assetIds)]);
    for (const take of tree.takes) take.preparing = pending.has(take.asset_id);
    tree.preparation = {
      running: true,
      kind: step.kind,
      done: prep.done,
      total: step.assetIds.length,
      next: prep.steps.slice(prep.index + 1).map((s) => s.kind),
      error: null,
    };
  }

  /** Last status event seq (test hook; the projection does not expose it). */
  lastEventSeq(session: string): number | null {
    const events = this.project(session).events;
    return events.length ? events[events.length - 1].seq : null;
  }

  compare(session: string, a: string, b: string): Promise<Comparison> {
    return this.wait(() => {
      const project = this.project(session);
      const na = this.node(project, a);
      const nb = this.node(project, b);
      if (na.stage !== nb.stage) fail('invalid_argument', 'Si confrontano solo proposte dello stesso step.');
      if (a === b) fail('invalid_argument', 'Scegli due proposte diverse.');
      const side = (node: NodeLight) => {
        const detail = project.details.get(node.node_id) ?? this.synthesizeDetail(project, node);
        const joins = node.metrics.joins_count ?? detail.sections.joins?.length ?? 0;
        return {
          duration_ms: node.metrics.duration_ms,
          clips: detail.sections.clips?.length ?? 3,
          joins,
          risky_joins: node.metrics.risky_joins ?? 0,
          captions: Math.max(1, Math.round(node.metrics.duration_ms / 2600)) + (node.metrics.element_count ?? 0),
          issues: node.warnings.length,
          loudness_lufs: node.preview.status === 'ready' ? (node.metrics.has_music ? -14.1 : -15.6) : null,
        };
      };
      const sa = side(na);
      const sb = side(nb);
      const diff = Math.abs(sa.duration_ms - sb.duration_ms);
      const shorter = Math.min(sa.duration_ms, sb.duration_ms);
      const changed = diff < 200 && sa.joins === sb.joins ? [] : [
        { output_start_ms: Math.round(shorter * 0.18), output_end_ms: Math.round(shorter * 0.18) + 2400 },
        { output_start_ms: Math.round(shorter * 0.55), output_end_ms: Math.round(shorter * 0.55) + 3100 },
      ];
      const asset = project.tree.takes[0]?.asset_id ?? '';
      return {
        a,
        b,
        sides: [sa, sb],
        deltas: {
          duration_ms: sb.duration_ms - sa.duration_ms,
          joins: sb.joins - sa.joins,
          issues: sb.issues - sa.issues,
          changed_ranges: changed,
        },
        matched_instants: [0.1, 0.5, 0.9].map((f) => ({
          a_output_ms: Math.round(sa.duration_ms * f),
          b_output_ms: Math.round(sb.duration_ms * f),
          asset_id: asset,
          source_ms: Math.round(20000 + f * 30000),
        })),
      };
    });
  }

  // ── render queue ─────────────────────────────────────────
  render(session: string, nodeIds: string[], kind: RenderKind, _excerpt?: { start_ms: number; duration_ms: number }): Promise<{ items: RenderItem[] }> {
    return this.wait(() => {
      const project = this.project(session);
      if (nodeIds.length === 0 || nodeIds.length > 8) fail('invalid_argument', 'Da 1 a 8 proposte per richiesta.');
      const queue = project.tree.queue;
      if (queue.queued.length + nodeIds.length > 32) fail('busy', 'La coda è piena: aspetta che finisca qualche anteprima.');
      const items: RenderItem[] = [];
      for (const nodeId of nodeIds) {
        const node = this.node(project, nodeId);
        const existing = [queue.active, ...queue.queued].find((item) => item && item.node_id === nodeId && item.kind === kind);
        if (existing) {
          items.push(clone(existing));
          continue;
        }
        if (node.preview.status === 'ready' && node.preview.kind === kind) {
          items.push({ item_id: `ri-ready-${nodeId}`, node_id: nodeId, kind, status: 'ready', position: 0, digest: node.preview.digest ?? hashHex(nodeId) });
          continue;
        }
        const item: RenderItem = {
          item_id: `ri-d${++this.seq}`,
          node_id: nodeId,
          kind,
          status: 'queued',
          position: queue.queued.length + 1,
          digest: hashHex(`${nodeId}:${kind}`),
        };
        queue.queued.push(item);
        node.preview = { status: 'queued', kind };
        items.push(clone(item));
      }
      this.bump(project);
      this.scheduleQueue(project);
      return { items };
    });
  }

  getQueue(session: string): Promise<Queue> {
    return this.wait(() => clone(this.project(session).tree.queue));
  }

  cancelRender(session: string, itemId: string): Promise<Queue> {
    return this.wait(() => {
      const project = this.project(session);
      const queue = project.tree.queue;
      let item: RenderItem | undefined;
      if (queue.active?.item_id === itemId) {
        item = queue.active;
        queue.active = null;
      } else {
        const index = queue.queued.findIndex((q) => q.item_id === itemId);
        if (index >= 0) [item] = queue.queued.splice(index, 1);
      }
      if (!item) fail('not_found', 'Elemento non più in coda.');
      item.status = 'cancelled';
      queue.recent.unshift(item);
      const node = project.tree.nodes.find((n) => n.node_id === item?.node_id);
      if (node) node.preview = { status: 'none' };
      this.bump(project);
      this.scheduleQueue(project);
      return clone(queue);
    });
  }

  private scheduleQueue(project: DemoProject) {
    if (project.queueTimer || !Number.isFinite(this.renderStepMs)) return;
    const queue = project.tree.queue;
    if (!queue.active && queue.queued.length === 0) return;
    project.queueTimer = setTimeout(() => {
      project.queueTimer = null;
      this.advanceQueue(project.tree.session);
      this.scheduleQueue(project);
    }, this.renderStepMs);
  }

  /** One step of the render worker: finish the active item, start the next. */
  advanceQueue(session: string): void {
    const project = this.project(session);
    const queue = project.tree.queue;
    if (queue.active) {
      const item = queue.active;
      item.status = 'ready';
      queue.recent.unshift({ ...item, position: 0 });
      queue.active = null;
      const node = project.tree.nodes.find((n) => n.node_id === item.node_id);
      // The demo queue only holds previews/excerpts (exports run on finals).
      if (node && item.kind !== 'export') {
        node.preview = { status: 'ready', kind: item.kind, url: this.mediaUrl(session, { node_id: node.node_id, kind: item.kind }), digest: item.digest };
        if (node.stage === 'sound' && item.kind === 'preview') this.ensureFinal(project, node);
      }
    } else if (queue.queued.length > 0) {
      const next = queue.queued.shift() as RenderItem;
      next.status = 'running';
      next.position = 0;
      queue.active = next;
      const node = project.tree.nodes.find((n) => n.node_id === next.node_id);
      if (node && next.kind !== 'export') node.preview = { status: 'running', kind: next.kind };
    }
    // Like the server, the render queue never bumps tree_version: clients see
    // it in the volatile fields and refetch the tree when the queue moved.
    project.updatedAt = this.nowSec();
    this.refreshDerived(project);
  }

  private ensureFinal(project: DemoProject, leaf: NodeLight) {
    const path = [...this.ancestorsOf(project, leaf), leaf];
    const composed = hashHex(path.map((n) => n.node_id).join('>'));
    const existing = project.tree.finals.find((f) => f.leaf_node_id === leaf.node_id);
    if (existing) {
      existing.composed_digest = existing.composed_digest || composed;
      return;
    }
    project.tree.finals.push({
      leaf_node_id: leaf.node_id,
      path: path.map((n) => n.node_id),
      title: path.map((n) => (n.stage === 'story' ? this.storyLetter(project, n.node_id) : n.title)).join(' · '),
      duration_ms: leaf.metrics.duration_ms,
      composed_digest: composed,
      approved_digest: null,
      approved_at: null,
      export: { status: 'none', started_by: null },
      readiness: { errors: 0, warnings: leaf.warnings.length },
    });
  }

  getEvidence(session: string, nodeId: string, kind: EvidenceKind): Promise<Record<string, unknown>> {
    return this.wait(() => {
      const node = this.node(this.project(session), nodeId);
      return { node_id: node.node_id, kind, items: [], note: 'Evidenze simulate nella demo.' };
    });
  }

  getReadiness(session: string, nodeId: string): Promise<Record<string, unknown>> {
    return this.wait(() => {
      const project = this.project(session);
      const node = this.node(project, nodeId);
      const final = project.tree.finals.find((f) => f.leaf_node_id === nodeId);
      return {
        node_id: nodeId,
        errors: final?.readiness?.errors ?? 0,
        warnings: final?.readiness?.warnings ?? node.warnings.length,
        checks: [
          { label: 'Sottotitoli leggibili', ok: true },
          { label: 'Volume del parlato', ok: true },
          { label: 'Frame neri o bloccati', ok: true },
          { label: 'Sottofondo e voce', ok: node.warnings.every((w) => w.code !== 'music_masks_speech') },
        ],
        messages: node.warnings.map((w) => w.message),
      };
    });
  }

  // ── requests ─────────────────────────────────────────────
  listRequests(session: string): Promise<{ requests: DirectorRequest[] }> {
    return this.wait(() => ({ requests: clone(this.project(session).tree.requests) }));
  }

  createRequest(session: string, stage: Stage, targetNodeId: string | null, kind: RequestKind, note: string): Promise<DirectorRequest> {
    return this.wait(() => {
      const project = this.project(session);
      if (note.length > 1000) fail('validation', 'Le indicazioni possono avere al massimo 1000 caratteri.');
      if (targetNodeId) {
        const target = this.node(project, targetNodeId);
        if (kind === 'variant' && target.stage !== stage) fail('stage_order', 'Una nuova versione va chiesta nello stesso step della proposta.');
        if (kind === 'proposals' && target.stage !== PARENT_STAGE[stage]) fail('stage_order', 'Le nuove proposte si chiedono per una proposta dello step precedente.');
        if (kind === 'proposals' && target.status !== 'kept') fail('stage_order', 'Porta avanti prima la proposta di partenza.');
      } else if (kind === 'variant') {
        fail('invalid_argument', 'Scegli la proposta da cui partire.');
      }
      const request = this.newRequest(project, stage, targetNodeId, kind, note.trim());
      this.bump(project);
      this.scheduleDirector(project);
      return clone(request);
    });
  }

  cancelRequest(session: string, requestId: string): Promise<DirectorRequest> {
    return this.wait(() => {
      const project = this.project(session);
      const request = project.tree.requests.find((r) => r.request_id === requestId);
      if (!request) fail('not_found', 'Richiesta non trovata.');
      if (request.status !== 'open') fail('conflict', 'La richiesta è già chiusa.');
      request.status = 'cancelled';
      request.updated_at = this.nowSec();
      this.bump(project);
      return clone(request);
    });
  }

  // ── simulated Director ───────────────────────────────────
  private scheduleDirector(project: DemoProject) {
    if (project.directorTimer || !Number.isFinite(this.directorDelayMs) || !project.connected) return;
    if (!project.tree.requests.some((r) => r.status === 'open')) return;
    project.directorTimer = setTimeout(() => {
      project.directorTimer = null;
      this.runDirector(project.tree.session);
    }, this.directorDelayMs);
  }

  /** The simulated Director answers every open request (test hook and timer target). */
  runDirector(session: string): string[] {
    const project = this.project(session);
    if (!project.connected) return [];
    const created: string[] = [];
    for (const request of project.tree.requests.filter((r) => r.status === 'open')) {
      const ids = this.answer(project, request);
      if (ids.length === 0) continue;
      request.status = 'answered';
      request.answered_by = ids;
      request.updated_at = this.nowSec();
      created.push(...ids);
    }
    project.tree.director.last_seen_at = this.nowSec();
    if (created.length) this.bump(project);
    else this.refreshDerived(project);
    return created;
  }

  private answer(project: DemoProject, request: DirectorRequest): string[] {
    const tree = project.tree;
    if (request.kind === 'variant') {
      const original = request.target_node_id ? tree.nodes.find((n) => n.node_id === request.target_node_id) : undefined;
      if (!original) return [];
      const parent = original.parent_id ? tree.nodes.find((n) => n.node_id === original.parent_id) : null;
      if (original.parent_id && (!parent || parent.status !== 'kept')) return [];
      const tag = noteTag(request.note) ?? 'nuova versione';
      const metrics = adjustMetrics(original.stage, original.metrics, request.note);
      const id = this.addNode(project, {
        stage: original.stage,
        parent_id: original.parent_id,
        derived_from: original.node_id,
        title: `${original.title} · ${tag}`,
        summary: `Come «${original.title}», ${tag.toLowerCase()}.`,
        rationale: `Parte da «${original.title}» e segue le tue indicazioni: ${request.note || 'una versione alternativa'}.`,
        tradeoffs: 'Da confrontare con la proposta di partenza.',
        metrics,
        requestId: request.request_id,
        recommended: false,
      });
      return [id];
    }
    const parents: (NodeLight | null)[] = [];
    if (request.stage === 'story') {
      parents.push(null);
    } else if (request.target_node_id) {
      const parent = tree.nodes.find((n) => n.node_id === request.target_node_id);
      if (parent && this.pathKept(project, parent)) parents.push(parent);
    } else {
      const parentStage = PARENT_STAGE[request.stage];
      for (const n of tree.nodes) if (n.stage === parentStage && this.pathKept(project, n)) parents.push(n);
    }
    const ids: string[] = [];
    for (const parent of parents) {
      const siblings = tree.nodes.filter((n) => n.parent_id === (parent?.node_id ?? null) && n.stage === request.stage);
      const used = new Set(siblings.map((n) => n.title));
      const ordered = orderTemplates(TEMPLATES[request.stage], request.note).filter((t) => !used.has(t.title));
      const picks = (ordered.length ? ordered : orderTemplates(TEMPLATES[request.stage], request.note)).slice(0, 2);
      const baseDuration = parent?.metrics.duration_ms ?? 58000;
      picks.forEach((template, i) => {
        const metrics = templateMetrics(request.stage, template, baseDuration, request.note);
        ids.push(
          this.addNode(project, {
            stage: request.stage,
            parent_id: parent?.node_id ?? null,
            derived_from: null,
            title: used.has(template.title) ? `${template.title} 2` : template.title,
            summary: template.summary,
            rationale: template.rationale,
            tradeoffs: template.tradeoffs,
            metrics,
            requestId: request.request_id,
            recommended: i === 0 && !siblings.some((s) => s.recommended && s.status !== 'discarded'),
          }),
        );
      });
    }
    return ids;
  }

  private addNode(
    project: DemoProject,
    spec: {
      stage: Stage;
      parent_id: string | null;
      derived_from: string | null;
      title: string;
      summary: string;
      rationale: string;
      tradeoffs: string;
      metrics: NodeMetrics;
      requestId: string | null;
      recommended: boolean;
      /** Default «director» (the simulated Director); «author» for Studio proposals. */
      origin?: Origin;
    },
  ): string {
    const siblings = project.tree.nodes.filter((n) => n.parent_id === spec.parent_id && n.stage === spec.stage);
    const nodeId = `${spec.stage.slice(0, 2)}-d${++this.seq}`;
    const warnings: NodeLight['warnings'] = [];
    if (spec.stage === 'cut' && (spec.metrics.risky_joins ?? 0) > 0) {
      warnings.push({ code: 'tight_join', severity: 'warning', message: `${spec.metrics.risky_joins} raccordi stretti da ascoltare.` });
    }
    const node: NodeLight = {
      node_id: nodeId,
      stage: spec.stage,
      parent_id: spec.parent_id,
      derived_from: spec.derived_from,
      origin: spec.origin ?? 'director',
      actor: (spec.origin ?? 'director') === 'author' ? 'studio' : 'mcp',
      title: spec.title.slice(0, 120),
      summary: spec.summary.slice(0, 240),
      rank: siblings.reduce((max, n) => Math.max(max, n.rank), 0) + 1,
      recommended: spec.recommended,
      status: 'proposed',
      status_version: 0,
      created_at: this.nowSec(),
      metrics: spec.metrics,
      warnings,
      stale: { brief: false, takes: false },
      preview: { status: 'none' },
      answers_request_id: spec.requestId,
    };
    project.tree.nodes.push(node);
    const detail = this.synthesizeDetail(project, node);
    detail.rationale = spec.rationale;
    detail.tradeoffs = spec.tradeoffs;
    detail.limitations = 'Proposta della demo: contenuti e metriche sono simulati.';
    project.details.set(nodeId, detail);
    return nodeId;
  }

  // ── finals ───────────────────────────────────────────────
  approveFinals(session: string, items: { leaf_node_id: string; composed_digest: string }[]): Promise<{ finals: FinalVideo[] }> {
    return this.wait(() => {
      const project = this.project(session);
      if (items.length === 0 || items.length > 32) fail('invalid_argument', 'Da 1 a 32 video per conferma.');
      const finals = items.map((item) => {
        const final = project.tree.finals.find((f) => f.leaf_node_id === item.leaf_node_id);
        if (!final) fail('not_found', 'Crea prima l’anteprima del video.');
        if (final.composed_digest !== item.composed_digest) {
          fail('stale_version', `«${final.title}» è cambiato dopo l'anteprima: riguardalo prima di confermare.`, { final: clone(final) });
        }
        return final;
      });
      const now = this.nowSec();
      for (const final of finals) {
        final.approved_digest = final.composed_digest;
        final.approved_at = now;
      }
      this.bump(project);
      return { finals: clone(finals) };
    });
  }

  exportFinals(session: string, leafNodeIds: string[]): Promise<{ finals: FinalVideo[] }> {
    return this.wait(() => this.startExport(this.project(session), leafNodeIds, 'author'));
  }

  private startExport(project: DemoProject, leafNodeIds: string[], by: 'author' | 'director'): { finals: FinalVideo[] } {
    if (leafNodeIds.length === 0 || leafNodeIds.length > 32) fail('invalid_argument', 'Da 1 a 32 video per export.');
    const finals = leafNodeIds.map((id) => {
      const final = project.tree.finals.find((f) => f.leaf_node_id === id);
      if (!final) fail('not_found', 'Video finale non trovato.');
      if (final.approved_digest === null || final.approved_digest !== final.composed_digest) {
        fail('conflict', `Conferma «${final.title}» prima di esportarlo.`);
      }
      return final;
    });
    for (const final of finals) {
      if (final.export.status === 'queued' || final.export.status === 'running') continue;
      final.export = { status: 'queued', started_by: by };
      this.scheduleExport(project, final.leaf_node_id);
    }
    this.bump(project);
    return { finals: clone(finals) };
  }

  private scheduleExport(project: DemoProject, leafId: string) {
    if (!Number.isFinite(this.renderStepMs)) return;
    const step = () => {
      const final = project.tree.finals.find((f) => f.leaf_node_id === leafId);
      if (!final) return;
      if (final.export.status === 'queued') {
        final.export = { ...final.export, status: 'running' };
        this.bump(project);
        project.exportTimers.set(leafId, setTimeout(step, this.renderStepMs * 2));
      } else if (final.export.status === 'running') {
        this.finishExport(project.tree.session, leafId);
        project.exportTimers.delete(leafId);
      }
    };
    project.exportTimers.set(leafId, setTimeout(step, this.renderStepMs));
  }

  /** Completes an export immediately (test hook and timer target). */
  finishExport(session: string, leafId: string): void {
    const project = this.project(session);
    const final = project.tree.finals.find((f) => f.leaf_node_id === leafId);
    if (!final) return;
    final.export = { status: 'ready', started_by: final.export.started_by, url: this.mediaUrl(session, { leaf_node_id: leafId, kind: 'export' }) };
    this.bump(project);
  }

  mediaUrl(session: string, target: { node_id?: string; leaf_node_id?: string; kind: string }): string {
    const params = new URLSearchParams({ session, kind: target.kind });
    if (target.node_id) params.set('node_id', target.node_id);
    if (target.leaf_node_id) params.set('leaf_node_id', target.leaf_node_id);
    return `demo:media?${params.toString()}`;
  }

  // ── demo-only extras ─────────────────────────────────────
  directorExportNow(session: string): number {
    const project = this.project(session);
    const ids = project.tree.finals
      .filter((f) => f.approved_digest !== null && f.approved_digest === f.composed_digest && (f.export.status === 'none' || f.export.status === 'failed' || f.export.status === 'cancelled'))
      .map((f) => f.leaf_node_id);
    if (ids.length === 0) return 0;
    this.startExport(project, ids, 'director');
    project.tree.director.last_seen_at = this.nowSec();
    this.refreshDerived(project);
    return ids.length;
  }

  setConnected(session: string, connected: boolean): void {
    const project = this.project(session);
    project.connected = connected;
    // A (re)grant covers every take of the project, like the server's project grant.
    if (connected) project.grantedTakes = new Set(project.tree.takes.map((t) => t.asset_id));
    if (!connected && project.directorTimer) {
      clearTimeout(project.directorTimer);
      project.directorTimer = null;
    }
    this.bump(project);
    this.scheduleDirector(project);
  }

  isConnected(session: string): boolean {
    return this.project(session).connected;
  }

  // Takes (simulated preparation).
  uploadTakeSim(session: string, file: File, onProgress?: (percent: number) => void): Promise<void> {
    return new Promise((resolve, reject) => {
      let project: DemoProject;
      try {
        project = this.project(session);
      } catch (error) {
        reject(error);
        return;
      }
      if (!/^video\//.test(file.type) && !/\.(mov|mp4|m4v|webm|mkv)$/i.test(file.name)) {
        reject(new ApiError(400, { error: 'Formato non supportato: scegli un video MOV, MP4 o WebM.', code: 'validation' }));
        return;
      }
      let percent = 0;
      const tick = () => {
        percent = Math.min(100, percent + 34);
        onProgress?.(percent);
        if (percent < 100) {
          setTimeout(tick, 180);
          return;
        }
        const assetId = hashHex(`${file.name}:${this.seq++}`);
        const take: Take = {
          asset_id: assetId,
          label: file.name.slice(0, 120),
          duration_ms: 45000 + Math.round(seeded(assetId)() * 60000),
          has_audio: true,
          prepared: { proxy: false, transcript: false, audio_qc: false },
          preparing: false,
          error: null,
        };
        project.tree.takes.push(take);
        this.bump(project);
        resolve();
      };
      setTimeout(tick, 120);
    });
  }

}

const STAGE_TEXT: Record<Stage, string> = {
  story: 'nuove storie',
  cut: 'i tagli',
  look: 'la grafica',
  sound: 'il suono',
};

function noteTag(note: string): string | null {
  const text = note.toLowerCase();
  if (text.includes('corto')) return 'Più corto';
  if (text.includes('sobri')) return 'Più sobrio';
  if (text.includes('dinamic')) return 'Più dinamico';
  return note.trim() ? 'Su tua richiesta' : null;
}

function orderTemplates(templates: Template[], note: string): Template[] {
  const text = note.toLowerCase();
  const prefer: Template['mood'] | null = text.includes('sobri') ? 'calm' : text.includes('dinamic') ? 'energetic' : null;
  const wantsShort = text.includes('corto');
  return [...templates].sort((a, b) => {
    const score = (t: Template) => (prefer && t.mood === prefer ? -2 : 0) + (wantsShort && t.short ? -1 : 0);
    return score(a) - score(b);
  });
}

function templateMetrics(stage: Stage, template: Template, baseDuration: number, note: string): NodeMetrics {
  const shorter = note.toLowerCase().includes('corto') ? 0.85 : 1;
  switch (stage) {
    case 'story': {
      const duration = Math.round((template.short ? 34200 : template.mood === 'calm' ? 68400 : 52600) * shorter);
      return { duration_ms: duration, takes_used: template.short ? 2 : 3 };
    }
    case 'cut': {
      const ratio = template.mood === 'calm' ? 0.9 : template.mood === 'neutral' ? 0.82 : 0.72;
      const duration = Math.round(baseDuration * ratio * shorter);
      return {
        duration_ms: duration,
        pause_removed_ms: Math.max(0, baseDuration - duration),
        joins_count: template.mood === 'calm' ? 8 : template.mood === 'neutral' ? 13 : 19,
        risky_joins: template.mood === 'energetic' ? 2 : 0,
      };
    }
    case 'look':
      return {
        duration_ms: baseDuration,
        element_count: template.mood === 'calm' ? 1 : template.mood === 'neutral' ? 3 : 6,
        style_label: STYLE_FOR[template.title] ?? 'Moltisanti Signature',
      };
    case 'sound': {
      const intensity: Intensity = template.title === 'Solo voce' ? 'off' : template.mood === 'calm' ? 'minimal' : 'expressive';
      return { duration_ms: baseDuration, intensity, has_music: intensity !== 'off' };
    }
  }
}

function adjustMetrics(stage: Stage, metrics: NodeMetrics, note: string): NodeMetrics {
  const text = note.toLowerCase();
  const out: NodeMetrics = { ...metrics };
  if (text.includes('corto')) {
    out.duration_ms = Math.round(metrics.duration_ms * 0.88);
    if (stage === 'cut') out.pause_removed_ms = (metrics.pause_removed_ms ?? 0) + (metrics.duration_ms - out.duration_ms);
  }
  if (stage === 'look' && text.includes('sobri')) out.element_count = Math.max(1, (metrics.element_count ?? 2) - 2);
  if (stage === 'look' && text.includes('dinamic')) out.element_count = (metrics.element_count ?? 2) + 2;
  if (stage === 'sound' && text.includes('sobri')) out.intensity = 'minimal';
  if (stage === 'sound' && text.includes('dinamic')) out.intensity = 'expressive';
  return out;
}

export function createDemoApi(options?: DemoOptions): StudioApi & { demoImpl: DemoProductionApi } {
  const impl = new DemoProductionApi(options);
  const takes: TakesApi = {
    uploadTake: (session, file, onProgress) => impl.uploadTakeSim(session, file, onProgress),
  };
  const directorAccess: DirectorAccessApi = {
    revokeDirector: async (session) => impl.setConnected(session, false),
    grantDirector: async (session) => impl.setConnected(session, true),
  };
  const demo: DemoControls = {
    directorExport: async (session) => impl.directorExportNow(session),
    setDirectorConnected: (session, connected) => impl.setConnected(session, connected),
    isDirectorConnected: (session) => impl.isConnected(session),
    reset: () => impl.reset(),
  };
  return Object.assign(impl, { takes, directorAccess, demo, demoImpl: impl });
}
