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
  return (
    <fieldset className="direction" disabled={busy}>
      <h3>Regia sonora</h3>
      <label>
        <input
          type="checkbox"
          checked={config.automatic}
          onChange={(e) => patch({ automatic: e.target.checked })}
        />
        Applica alle proposte Video di Moltisanti Signature
      </label>
      <label>
        <input
          type="checkbox"
          checked={config.visuals}
          onChange={(e) => patch({ visuals: e.target.checked })}
        />
        Sincronizza con grafiche, scene, zoom e transizioni
      </label>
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
      <p>
        Con 0 la regia stima la fine dell’hook e usa la distanza del profilo. I marker hanno
        priorità sugli effetti visivi.
      </p>
      {config.markers.map((m, i) => (
        <div className="sound-grid" key={i}>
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
      <div className="sound-grid">
        <button
          className="btn btn-outline btn-sm"
          type="button"
          disabled={config.markers.length >= 12}
          onClick={() => patch({ markers: [...config.markers, { slot: 'complete', at_ms: 0 }] })}
        >
          Aggiungi marker
        </button>
        <button
          className="btn btn-outline btn-sm"
          type="button"
          disabled={dirty}
          onClick={() => run(false)}
        >
          Calcola sulla bozza
        </button>
      </div>
      {plan && (
        <div>
          <p>
            Hook a {plan.hook_ms} ms · {plan.manual_count} tracce manuali preservate
          </p>
          {plan.cues.map((c, i) => (
            <p key={i}>
              <strong>
                {c.start_ms} ms · {c.sound}
              </strong>{' '}
              · {c.reason} · {c.duration_ms} ms · {c.gain_db} dB
            </p>
          ))}
          {plan.skipped.length > 0 && (
            <details>
              <summary>Eventi esclusi ({plan.skipped.length})</summary>
              {plan.skipped.map((c, i) => (
                <p key={i}>
                  {c.at_ms} ms · {fields[c.slot]?.label} · {c.reason}
                </p>
              ))}
            </details>
          )}
          {plan.missing.length > 0 && <p>Sincronizza da Drive · {plan.missing.join(', ')}</p>}
          {plan.smart_mix && (
            <p>
              Mix intelligente · musica fino a −{plan.smart_mix.music_duck_db} dB · limite{' '}
              {plan.smart_mix.ceiling_db} dBFS
            </p>
          )}
          {plan.commands.length > 0 ? (
            <button className="btn btn-primary btn-sm" type="button" onClick={() => run(true)}>
              Applica alla bozza · {plan.commands.filter((c) => c.type === 'audio.add').length}{' '}
              aggiunte, {plan.commands.filter((c) => c.type === 'audio.remove').length} rimozioni
              {plan.commands.some((c) => c.type === 'audio.mixer.configure') ? ' · mixer' : ''}
            </button>
          ) : (
            <p>
              {plan.blocked ? 'Sincronizza prima di sostituire la regia.' : 'Nessuna modifica.'}
            </p>
          )}
        </div>
      )}
      <div role="status">{busy ? 'Calcolo in corso…' : message}</div>
    </fieldset>
  );
}
