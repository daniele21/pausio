// Italian UI copy shared by every step. One place for labels, questions and
// nouns so the vocabulary stays consistent (see PRODUCTION_TREE_PLAN §2).
import type { EdgeStatus, Intensity, JobStatus, PrepareKind, Stage, Step } from '../api/v3';

/** Words that must never appear in UI text (plan §2 «Parole vietate»). */
export const FORBIDDEN_WORDS = ['variante', 'varianti', 'analisi', 'lock', 'selezione bloccata', 'materializza', 'by_source', 'revisione'] as const;

export const STEP_ORDER: Step[] = ['takes', 'story', 'cut', 'look', 'sound', 'export'];

export const STEP_LABEL: Record<Step, string> = {
  takes: 'Girato',
  story: 'Storie',
  cut: 'Tagli',
  look: 'Grafica',
  sound: 'Suono',
  export: 'Esporta',
};

export const STEP_QUESTION: Record<Step, string> = {
  takes: 'Il materiale è pronto?',
  story: 'Quale storia raccontiamo?',
  cut: 'Che ritmo diamo a ogni storia?',
  look: 'Che aspetto ha?',
  sound: 'Come suona?',
  export: 'Quali video esporti?',
};

/** «Continua alla Grafica», «Continua ai Tagli» … */
export const CONTINUE_TO: Record<Step, string> = {
  takes: 'Torna al Girato',
  story: 'Continua alle Storie',
  cut: 'Continua ai Tagli',
  look: 'Continua alla Grafica',
  sound: 'Continua al Suono',
  export: 'Vai a Esporta',
};

export interface StageNouns {
  one: string;
  many: string;
  keptOne: string;
  keptMany: string;
  /** What the Director proposes in this stage, plural: «proposte grafiche». */
  proposals: string;
  /** Short label used in paths and dialogs: «la grafica». */
  withArticle: string;
}

export const STAGE_NOUNS: Record<Stage, StageNouns> = {
  story: {
    one: 'storia',
    many: 'storie',
    keptOne: 'portata avanti',
    keptMany: 'portate avanti',
    proposals: 'storie',
    withArticle: 'le storie',
  },
  cut: {
    one: 'taglio',
    many: 'tagli',
    keptOne: 'portato avanti',
    keptMany: 'portati avanti',
    proposals: 'proposte di taglio',
    withArticle: 'i tagli',
  },
  look: {
    one: 'grafica',
    many: 'grafiche',
    keptOne: 'portata avanti',
    keptMany: 'portate avanti',
    proposals: 'proposte grafiche',
    withArticle: 'la grafica',
  },
  sound: {
    one: 'suono',
    many: 'suoni',
    keptOne: 'portato avanti',
    keptMany: 'portati avanti',
    proposals: 'proposte sonore',
    withArticle: 'il suono',
  },
};

export const NONE_KEPT: Record<Stage, string> = {
  story: 'Nessuna storia portata avanti',
  cut: 'Nessun taglio portato avanti',
  look: 'Nessuna grafica portata avanti',
  sound: 'Nessun suono portato avanti',
};

export function stageCount(stage: Stage, count: number): string {
  const nouns = STAGE_NOUNS[stage];
  return `${count} ${count === 1 ? nouns.one : nouns.many}`;
}

export function keptPhrase(stage: Stage, count: number): string {
  const nouns = STAGE_NOUNS[stage];
  return `${count} ${count === 1 ? nouns.one : nouns.many} ${count === 1 ? nouns.keptOne : nouns.keptMany}`;
}

export const EDGE_LABEL: Record<EdgeStatus, string> = {
  ok: 'ok',
  tight: 'stretto',
  clipped: 'tagliato',
  unknown: 'da verificare',
};

export const INTENSITY_LABEL: Record<Intensity, string> = {
  off: 'Nessun suono',
  minimal: 'Leggera',
  balanced: 'Bilanciata',
  expressive: 'Espressiva',
};

export const PREVIEW_LABEL: Record<JobStatus, string> = {
  none: 'Anteprima da creare',
  queued: 'Anteprima in coda',
  running: 'Anteprima in corso',
  ready: 'Anteprima pronta',
  failed: 'Anteprima non riuscita',
  cancelled: 'Anteprima annullata',
};

export const RENDER_KIND_LABEL = {
  excerpt: 'Estratto',
  preview: 'Anteprima',
  export: 'Esportazione',
} as const;

export const DIRECTOR_CAN = [
  'leggere girato, trascrizioni e brief',
  'proporre storie, tagli, grafica e suono su tutto il progetto',
  'creare, guardare e ascoltare le anteprime',
  'esportare i video che hai già confermato',
];

export const DIRECTOR_CANNOT = [
  'confermare i video finali',
  'annullare le tue scelte o chiedere cose a nome tuo',
  'leggere file fuori da questo progetto',
];

export const QUICK_NOTES = ['Più corto', 'Più sobrio', 'Più dinamico'];

/** Title of the author's empty sound proposal («Esporta senza suoni aggiunti»). */
export const NO_SOUND_TITLE = 'Senza suoni aggiunti';
export const NO_SOUND_ACTION = 'Esporta senza suoni aggiunti';

export const UNDO_CONFLICT = 'Qualcosa è cambiato: non posso annullare.';

export const AUTO_REQUESTS_LABEL = 'Chiedi in automatico al Director le proposte del passo successivo';

export const DIRECTOR_ACTIVATE = "Attiva l'AI Director per questo progetto";

/** Take preparation kinds (PrepareKind) as the author reads them. */
export const PREP_LABEL: Record<PrepareKind, string> = {
  proxy: 'Copia leggera',
  transcript: 'Trascrizione',
  audio_qc: 'Controllo audio',
};

export const PREP_NOUN: Record<PrepareKind, string> = {
  proxy: 'copia leggera',
  transcript: 'trascrizione',
  audio_qc: 'controllo audio',
};

/** Mirrors production_contract.LIMITS (note_chars, render_nodes_per_call, finals_per_call). */
export const NOTE_MAX = 1000;
export const RENDER_NODES_PER_CALL = 8;
export const FINALS_PER_CALL = 32;

export function connectInstructions(projectTitle: string): string {
  return [
    `Sei l'AI Director del progetto Pausio «${projectTitle}».`,
    "Collegati al server MCP locale di Pausio e chiama pausio_get_overview: trovi girato, brief, richieste aperte dell'autore e cosa manca a ogni percorso.",
    'Leggi le evidenze (pausio_get_evidence), pubblica le tue proposte con pausio_propose (prima con dry_run) e guarda le anteprime prima di consigliarle.',
    'Non puoi confermare i video finali: li conferma solo l’autore in Studio.',
  ].join('\n');
}
