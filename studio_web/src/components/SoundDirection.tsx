import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiPost, sendCommandBatch } from '../api/client';

export type Director = {
  automatic: boolean;
  visuals: boolean;
  hook_ms: number;
  spacing_ms: number;
  max_cues: number;
  markers: { slot: string; at_ms: number }[];
};
type Plan = {
  revision: number;
  version: number;
  hook_ms: number;
  missing: string[];
  manual_count: number;
  comparison?: { level: string; selected: boolean; summary: string }[];
  smart_mix: { music_duck_db: number; ceiling_db: number } | null;
  blocked: boolean;
  cues: {
    slot: string;
    sound: string;
    start_ms: number;
    duration_ms: number;
    gain_db: number;
    reason: string;
  }[];
  skipped: { slot: string; at_ms: number; reason: string }[];
  commands: Parameters<typeof sendCommandBatch>[3];
};
type Props = {
  session: string;
  variant: string;
  revision: number;
  version: number;
  config: Director;
  dirty: boolean;
  fields: Record<string, { label: string }>;
  change: (v: Director) => void;
  reload: () => Promise<void>;
};

export function SoundDirection({
  session,
  variant,
  revision,
  version,
  config,
  dirty,
  fields,
  change,
  reload,
}: Props) {
  const cache = useQueryClient();
  const [result, setResult] = useState<Plan>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const plan = dirty || result?.revision !== revision ? undefined : result;
  const patch = (values: Partial<Director>) => {
    setResult(undefined);
    setMessage('');
    change({ ...config, ...values });
  };
  async function run(apply: boolean) {
    setBusy(true);
    setMessage('');
    try {
      const next = await apiPost<Plan>('/api/library/plan-sound-direction', {
        session,
        variant,
        revision,
        version,
      });
      setResult(next);
      if (apply) {
        if (JSON.stringify(next.commands) !== JSON.stringify(plan?.commands)) {
          setMessage('Piano cambiato. Controlla la nuova proposta.');
          return;
        }
        await sendCommandBatch(session, variant, revision, next.commands);
        setResult(undefined);
        await Promise.all([
          cache.invalidateQueries({ queryKey: ['workflow-state', session, variant] }),
          cache.invalidateQueries({ queryKey: ['library-state', session, variant] }),
          reload(),
        ]);
        setMessage('Regia applicata alla bozza. Verifica la nuova anteprima.');
      }
    } catch (e) {
      setResult(undefined);
      setMessage(e instanceof Error ? e.message : 'Regia non disponibile.');
    } finally {
      setBusy(false);
    }
  }
  const hookSummary = config.hook_ms ? `${config.hook_ms} ms` : 'auto';
  return (
    <fieldset className="direction" disabled={busy}>
      <h3>Regia sonora</h3>
      <label className="sp-check-row">
        <input
          type="checkbox"
          checked={config.automatic}
          onChange={(e) => patch({ automatic: e.target.checked })}
        />
        <span>Applica alle proposte Video di Moltisanti Signature</span>
      </label>
      <label className="sp-check-row">
        <input
          type="checkbox"
          checked={config.visuals}
          onChange={(e) => patch({ visuals: e.target.checked })}
        />
        <span>Sincronizza con grafiche, scene, zoom e transizioni</span>
      </label>

      <div className="sp-action-row">
        <button
          className="btn btn-outline btn-sm"
          type="button"
          disabled={dirty}
          onClick={() => run(false)}
        >
          Calcola sulla bozza
        </button>
        {dirty && (
          <span className="sp-card-hint">
            Salva prima le modifiche per calcolare sulla bozza.
          </span>
        )}
      </div>

      {plan && (
        <div className="sp-plan-card">
          <div className="sp-plan-head">
            <span>
              Hook a <strong className="tabular">{plan.hook_ms} ms</strong>
            </span>
            <span className="pill pill-muted">
              {plan.manual_count} tracce manuali preservate
            </span>
          </div>
          {plan.comparison?.length ? (
            <details>
              <summary>Confronta le tre intensità sulla stessa bozza</summary>
              <p>Simulazione degli eventi audio. Per cambiare piano scegli Intensità, salva e ricalcola.</p>
              {plan.comparison.map((row) => (
                <p key={row.level}>
                  <strong>{row.level}{row.selected ? ' · attuale' : ''}</strong>
                  <br />{row.summary}
                </p>
              ))}
            </details>
          ) : null}
          {plan.cues.length > 0 && (
            <div className="sp-cue-list">
              {plan.cues.map((c, i) => (
                <div className="sp-cue-row" key={i}>
                  <span>
                    <strong>
                      {c.start_ms} ms · {c.sound}
                    </strong>{' '}
                    · {c.reason}
                  </span>
                  <span className="sp-cue-meta">
                    {c.duration_ms} ms · {c.gain_db} dB
                  </span>
                </div>
              ))}
            </div>
          )}
          {plan.skipped.length > 0 && (
            <details className="sp-inline-details">
              <summary>Eventi esclusi ({plan.skipped.length})</summary>
              {plan.skipped.map((c, i) => (
                <p key={i}>
                  {c.at_ms} ms · {fields[c.slot]?.label} · {c.reason}
                </p>
              ))}
            </details>
          )}
          {plan.missing.length > 0 && (
            <p className="sp-callout">Sincronizza da Drive · {plan.missing.join(', ')}</p>
          )}
          {plan.smart_mix && (
            <p className="sp-card-hint">
              Mix intelligente · musica fino a −{plan.smart_mix.music_duck_db} dB · limite{' '}
              {plan.smart_mix.ceiling_db} dBFS
            </p>
          )}
          {plan.commands.length > 0 && <p className="wf-muted">Solo audio. Tagli, titoli, sottotitoli e grafica restano invariati.</p>}
          {plan.commands.length > 0 ? (
            <div className="sp-action-row">
              <button className="btn btn-primary btn-sm" type="button" onClick={() => run(true)}>
                Applica alla bozza · {plan.commands.filter((c) => c.type === 'audio.add').length}{' '}
                aggiunte, {plan.commands.filter((c) => c.type === 'audio.remove').length} rimozioni
                {plan.commands.some((c) => c.type === 'audio.mixer.configure') ? ' · mixer' : ''}
              </button>
            </div>
          ) : (
            <p className="sp-card-hint">
              {plan.blocked ? 'Sincronizza prima di sostituire la regia.' : 'Nessuna modifica.'}
            </p>
          )}
        </div>
      )}

      <div className="sp-disclosure">
        <button
          type="button"
          className="sp-disclosure-btn"
          aria-expanded={advancedOpen}
          onClick={() => setAdvancedOpen((prev) => !prev)}
        >
          <strong>Tempi e marker manuali</strong>
          <span className="sp-disclosure-meta">
            <span className="pill pill-muted tabular">
              Hook {hookSummary} · {config.markers.length} marker
            </span>
            <svg
              className="sp-chevron"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M4 6l4 4 4-4" />
            </svg>
          </span>
        </button>
        {advancedOpen && (
          <div className="sp-disclosure-body">
            <div className="sound-grid">
              {(
                [
                  ['hook_ms', 'Fine hook (ms)', 0, 3600000],
                  ['spacing_ms', 'Distanza accenti (ms)', 0, 10000],
                  ['max_cues', 'Massimo eventi', 1, 12],
                ] as const
              ).map(([key, title, min, max]) => (
                <label key={key}>
                  {title}
                  <input
                    type="number"
                    min={min}
                    max={max}
                    value={config[key]}
                    onChange={(e) => patch({ [key]: Number(e.target.value) })}
                  />
                </label>
              ))}
            </div>
            <p className="sp-card-hint">
              Con 0 la regia stima la fine dell’hook e usa la distanza del profilo. I marker hanno
              priorità sugli effetti visivi.
            </p>
            {config.markers.map((m, i) => (
              <div className="sp-marker-row" key={i}>
                <label>
                  Evento {i + 1}
                  <select
                    value={m.slot}
                    onChange={(e) =>
                      patch({
                        markers: config.markers.map((x, j) =>
                          i === j ? { ...x, slot: e.target.value } : x,
                        ),
                      })
                    }
                  >
                    {Object.keys(fields)
                      .filter((k) => k.startsWith('U') || k === 'complete')
                      .map((k) => (
                        <option key={k} value={k}>
                          {fields[k].label}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  Tempo (ms)
                  <input
                    type="number"
                    min={0}
                    max={3600000}
                    value={m.at_ms}
                    onChange={(e) =>
                      patch({
                        markers: config.markers.map((x, j) =>
                          i === j ? { ...x, at_ms: Number(e.target.value) } : x,
                        ),
                      })
                    }
                  />
                </label>
                <button
                  type="button"
                  className="btn btn-outline btn-sm"
                  onClick={() => patch({ markers: config.markers.filter((_, j) => i !== j) })}
                >
                  Rimuovi marker
                </button>
              </div>
            ))}
            <div className="sp-action-row">
              <button
                className="btn btn-outline btn-sm"
                type="button"
                disabled={config.markers.length >= 12}
                onClick={() =>
                  patch({ markers: [...config.markers, { slot: 'complete', at_ms: 0 }] })
                }
              >
                Aggiungi marker
              </button>
            </div>
          </div>
        )}
      </div>

      <div className="sp-status" role="status">
        {busy ? 'Calcolo in corso…' : message}
      </div>
    </fieldset>
  );
}
