import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { apiPost } from '../api/client';

type Status = 'pass' | 'review' | 'fail' | 'pending';
type Scope = { session: string; variant: string; revision: number; version: number };
type Report = {
  variant: string;
  intensity: string;
  brand: string;
  status: Status;
  revision: number;
  version: number;
  preview_available: boolean;
  checks: { id: string; status: Status; message: string }[];
  metrics: {
    preview_measured: boolean;
    integrated_lufs: number | null;
    true_peak_dbtp: number | null;
    loudness_range_lu: number | null;
    longest_silence_ms: number | null;
    accent_count: number;
    overlap_count: number;
    dense_pairs: number;
    missing_cues: number;
    extra_cues: number;
    manual_count: number;
  };
};
const labels = {
  pass: 'Superato',
  review: 'Da verificare',
  fail: 'Problema rilevato',
  pending: 'Da misurare',
};

function level(value: number | null, unit: string) {
  return typeof value === 'number'
    ? value.toLocaleString('it-IT', { maximumFractionDigits: 1 }) + ' ' + unit
    : 'N.d.';
}

export function SoundQuality({ scope, disabledReason }: { scope: Scope; disabledReason: string }) {
  const cache = useQueryClient();
  const key = ['quality-history', scope.session];
  const { data: history = [] } = useQuery<Report[]>({
    queryKey: key,
    queryFn: async () => [],
    enabled: false,
    gcTime: 30 * 60 * 1000,
  });
  const [report, setReport] = useState<Report>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function check() {
    setBusy(true);
    setError('');
    setReport(undefined);
    try {
      const result = await apiPost<Report>('/api/library/check-sound-quality', scope);
      if (result.revision !== scope.revision || result.version !== scope.version) {
        setError('La bozza o il profilo sono cambiati. Ricarica e ripeti il controllo.');
        return;
      }
      setReport(result);
      if (result.metrics.preview_measured) {
        cache.setQueryData<Report[]>(key, (previous = []) =>
          [
            result,
            ...previous.filter(
              (r) =>
                r.variant !== result.variant ||
                r.revision !== result.revision ||
                r.version !== result.version ||
                r.brand !== result.brand,
            ),
          ].slice(0, 3),
        );
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Controllo non disponibile. Ricarica e riprova.');
    } finally {
      setBusy(false);
    }
  }
  const metrics = report?.metrics;
  return (
    <section className="sound-quality" aria-label="Controllo qualità audio">
      <h3>Controllo qualità audio</h3>
      <p>
        {disabledReason ||
          'Verifica gli eventi della bozza e misura il mix se è disponibile l’anteprima di questa revisione.'}
      </p>
      <button
        type="button"
        className="btn btn-outline btn-sm"
        disabled={busy || !!disabledReason}
        onClick={check}
      >
        Verifica audio
      </button>
      <div role="status">
        {busy
          ? 'Controllo in corso…'
          : error ||
            (report && (
              <strong data-result={report.status}>
                {labels[report.status]} · Revisione {report.revision}
              </strong>
            ))}
      </div>
      {report && metrics && (
        <>
          <p>
            {metrics.preview_measured
              ? 'Anteprima misurata. Riascolta il parlato e verifica i raccordi prima della conferma.'
              : report.preview_available
                ? 'Audio non misurato. Verifica la traccia dell’anteprima e ripeti il controllo.'
                : 'Solo timeline. Genera l’anteprima della bozza e ripeti il controllo per misurare il mix.'}
          </p>
          <dl className="sound-grid">
            {metrics.preview_measured && (
              <>
                <div>
                  <dt>Volume integrato</dt>
                  <dd>{level(metrics.integrated_lufs, 'LUFS')}</dd>
                </div>
                <div>
                  <dt>Picco reale</dt>
                  <dd>{level(metrics.true_peak_dbtp, 'dBTP')}</dd>
                </div>
                <div>
                  <dt>Dinamica</dt>
                  <dd>{level(metrics.loudness_range_lu, 'LU')}</dd>
                </div>
                <div>
                  <dt>Silenzio più lungo</dt>
                  <dd>{level(metrics.longest_silence_ms, 'ms')}</dd>
                </div>
              </>
            )}
            <div>
              <dt>Accenti</dt>
              <dd>{metrics.accent_count}</dd>
            </div>
            <div>
              <dt>Sovrapposizioni</dt>
              <dd>{metrics.overlap_count}</dd>
            </div>
            <div>
              <dt>Accenti ravvicinati</dt>
              <dd>{metrics.dense_pairs}</dd>
            </div>
            <div>
              <dt>Eventi mancanti</dt>
              <dd>{metrics.missing_cues}</dd>
            </div>
          </dl>
          <ul>
            {report.checks.map((row) => (
              <li key={row.id}>
                <strong data-result={row.status}>{labels[row.status]}</strong> · {row.message}
              </li>
            ))}
          </ul>
        </>
      )}
      {history.length > 0 && !disabledReason && (
        <details>
          <summary>Confronta le ultime misure ({history.length}/3)</summary>
          <p>
            Storico temporaneo della sessione. Ogni misura si riferisce alla revisione indicata.
            Confronta versioni dello stesso montaggio.
          </p>
          <div className="sound-grid">
            {history.map((item) => (
              <div key={JSON.stringify([item.variant, item.revision, item.version, item.brand])}>
                <strong>
                  {item.variant} · rev. {item.revision}
                </strong>
                <p>
                  {item.intensity} · profilo v{item.version} · {labels[item.status]}
                </p>
                <p>
                  {level(item.metrics.integrated_lufs, 'LUFS')} ·{' '}
                  {level(item.metrics.true_peak_dbtp, 'dBTP')}
                </p>
                <p>
                  {item.metrics.accent_count} accenti · {item.metrics.overlap_count} sovrapposizioni
                </p>
              </div>
            ))}
          </div>
          <button
            type="button"
            className="btn btn-outline btn-sm"
            onClick={() => cache.setQueryData(key, [])}
          >
            Svuota confronto
          </button>
        </details>
      )}
    </section>
  );
}

const controls = [
  ['silence_ms', 'Durata minima silenzio (ms)', 250, 5000],
  ['silence_db', 'Soglia di silenzio (dB)', -80, -25],
  ['peak_tenths', 'Picco senza mastering (dBTP)', -60, 0],
  ['sync_tolerance_ms', 'Tolleranza sincronizzazione (ms)', 0, 500],
] as const;
export type QualitySettings = Record<(typeof controls)[number][0], number>;
const defaults: QualitySettings = {
  silence_ms: 1000,
  silence_db: -50,
  peak_tenths: -10,
  sync_tolerance_ms: 50,
};

export function QualityControls({
  value = defaults,
  change,
}: {
  value?: QualitySettings;
  change: (next: QualitySettings) => void;
}) {
  return (
    <section>
      <h3>Soglie di controllo audio</h3>
      <p>Le soglie regolano gli avvisi. Il mix resta invariato.</p>
      <div className="sound-grid">
        {controls.map(([key, title, min, max]) => {
          const scale = key === 'peak_tenths' ? 10 : 1;
          return (
            <label key={key}>
              {title}
              <input
                type="number"
                min={min / scale}
                max={max / scale}
                step={1 / scale}
                value={Number.isFinite(value[key]) ? value[key] / scale : ''}
                required
                onChange={(e) => change({ ...value, [key]: e.target.valueAsNumber * scale })}
              />
            </label>
          );
        })}
      </div>
    </section>
  );
}
