// L3 «Dettagli tecnici»: structured, readable key/values (never a raw dump).
import type { NodeDetail, NodeLight } from '../../api/v3';
import { PREVIEW_LABEL, RENDER_KIND_LABEL } from '../../domain/copy';
import { formatDuration } from '../../domain/format';

type Row = { label: string; value: string };

const PAYLOAD_LABELS: Record<string, string> = {
  clips: 'Frasi',
  exclusions: 'Frasi escluse',
  engine: 'Rilevamento pause',
  vad: 'motore',
  threshold: 'soglia',
  padding_ms: 'margine',
  audio_commands: 'Comandi audio',
  direction: 'Direzione',
  id: 'codice',
  label: 'nome',
  style_profile: 'Profilo stile',
  caption_settings: 'Sottotitoli',
  commands: 'Comandi',
  visual_beats: 'Momenti grafici',
  outro: 'Chiusura',
  settings: 'Impostazioni',
  music: 'sottofondo',
  intensity: 'intensità',
  slots: 'slot',
  smart_mix: 'mix automatico',
  assembled_text: 'Testo',
};

function formatValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'boolean') return value ? 'sì' : 'no';
  if (typeof value === 'number') return key.endsWith('_ms') ? `${value} ms` : String(value);
  if (typeof value === 'string') return value.length > 80 ? `${value.slice(0, 80)}…` : value;
  if (Array.isArray(value)) return `${value.length} ${value.length === 1 ? 'elemento' : 'elementi'}`;
  return 'oggetto';
}

export function payloadRows(payload: Record<string, unknown>): Row[] {
  const rows: Row[] = [];
  for (const [key, value] of Object.entries(payload)) {
    const label = PAYLOAD_LABELS[key] ?? key;
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      for (const [inner, innerValue] of Object.entries(value as Record<string, unknown>)) {
        rows.push({ label: `${label} · ${PAYLOAD_LABELS[inner] ?? inner}`, value: formatValue(inner, innerValue) });
      }
    } else {
      rows.push({ label, value: formatValue(key, value) });
    }
  }
  return rows;
}

export function TechnicalDetails({ node, detail }: { node: NodeLight; detail: NodeDetail }) {
  const created = new Date(node.created_at * 1000);
  const rows: Row[] = [
    { label: 'Codice proposta', value: node.node_id },
    { label: 'Origine', value: node.origin === 'director' ? 'Director (MCP)' : node.origin === 'author' ? 'Autore (Studio)' : 'Importata' },
    { label: 'Creata', value: created.toLocaleString('it-IT', { dateStyle: 'short', timeStyle: 'short' }) },
    { label: 'Ordine del Director', value: String(node.rank) },
    { label: 'Versione dello stato', value: String(node.status_version) },
    { label: 'Durata calcolata', value: formatDuration(node.metrics.duration_ms) },
    {
      label: 'Anteprima',
      value: node.preview.kind ? `${RENDER_KIND_LABEL[node.preview.kind]} · ${PREVIEW_LABEL[node.preview.status].toLowerCase()}` : PREVIEW_LABEL[node.preview.status],
    },
  ];
  if (node.preview.digest) rows.push({ label: 'Impronta anteprima', value: `${node.preview.digest.slice(0, 12)}…` });
  if (node.answers_request_id) rows.push({ label: 'Risponde alla richiesta', value: node.answers_request_id });
  const payload = payloadRows(detail.payload);
  return (
    <div className="ps-tech">
      <dl className="ps-tech__list">
        {rows.map((row) => (
          <div key={row.label} className="ps-tech__row">
            <dt>{row.label}</dt>
            <dd className="ps-mono">{row.value}</dd>
          </div>
        ))}
      </dl>
      {payload.length > 0 && (
        <>
          <h4 className="ps-tech__title">Contenuto della proposta</h4>
          <dl className="ps-tech__list">
            {payload.map((row) => (
              <div key={row.label} className="ps-tech__row">
                <dt>{row.label}</dt>
                <dd className="ps-mono">{row.value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </div>
  );
}
