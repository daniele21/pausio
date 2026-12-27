import { useState } from 'react';

const duckingControls = [
  ['music_duck_db', 'Musica sotto la voce (dB)', 0, 24],
  ['effect_duck_db', 'Effetti sotto la voce (dB)', 0, 18],
  ['accent_duck_db', 'Musica sotto gli accenti (dB)', 0, 12],
  ['threshold_db', 'Soglia di intervento (dB)', -55, -12],
] as const;

const dynamicsControls = [
  ['attack_ms', 'Attacco (ms)', 1, 200],
  ['release_ms', 'Rilascio (ms)', 50, 2000],
  ['level_match_db', 'Compensazione effetti brand (dB)', 0, 8],
  ['ceiling_db', 'Limite picco (dBFS)', -9, -1],
] as const;

const allControls = [...duckingControls, ...dynamicsControls] as const;

export type Mix = Record<(typeof allControls)[number][0], number> & {
  mode: 'inherit' | 'on' | 'off';
};

export function SmartMix({ value, change }: { value: Mix; change: (mix: Mix) => void }) {
  const [open, setOpen] = useState(false);
  const badgeText =
    value.mode === 'on'
      ? `Attivo · −${value.music_duck_db} dB`
      : value.mode === 'off'
        ? 'Disattivato'
        : 'Eredita mixer';
  const badgeClass =
    value.mode === 'on' ? 'pill pill-keep' : 'pill pill-muted';

  return (
    <section className="sp-disclosure" aria-label="Mix intelligente">
      <button
        type="button"
        className="sp-disclosure-btn"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <strong>Mix intelligente</strong>
        <span className="sp-disclosure-meta">
          <span className={badgeClass}>{badgeText}</span>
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
      {open && (
        <div className="sp-disclosure-body">
          <label>
            Modalità mixer
            <select
              value={value.mode}
              onChange={(e) => change({ ...value, mode: e.target.value as Mix['mode'] })}
            >
              <option value="inherit">Mantieni il mixer della bozza</option>
              <option value="on">Attiva con la regia sonora</option>
              <option value="off">Disattiva con la regia sonora</option>
            </select>
          </label>
          {value.mode === 'on' && (
            <>
              <p className="sp-card-hint">
                La voce e il voiceover abbassano musica ed effetti. I valori di attenuazione
                indicano la riduzione massima. Imposta 0 per escludere un intervento.
              </p>
              <div className="sp-subgroup">
                <span className="sp-subgroup-label">Attenuazione (ducking)</span>
                <div className="sound-grid">
                  {duckingControls.map(([key, title, min, max]) => (
                    <label key={key}>
                      {title}
                      <input
                        type="number"
                        min={min}
                        max={max}
                        step={1}
                        required
                        value={Number.isFinite(value[key]) ? value[key] : ''}
                        onChange={(e) => change({ ...value, [key]: e.target.valueAsNumber })}
                      />
                    </label>
                  ))}
                </div>
              </div>
              <div className="sp-subgroup">
                <span className="sp-subgroup-label">Dinamica e picco</span>
                <div className="sound-grid">
                  {dynamicsControls.map(([key, title, min, max]) => (
                    <label key={key}>
                      {title}
                      <input
                        type="number"
                        min={min}
                        max={max}
                        step={1}
                        required
                        value={Number.isFinite(value[key]) ? value[key] : ''}
                        onChange={(e) => change({ ...value, [key]: e.target.valueAsNumber })}
                      />
                    </label>
                  ))}
                </div>
              </div>
              <p className="sp-card-hint">
                Salva e applica il piano alla bozza oppure genera una proposta Video con regia
                automatica.
              </p>
            </>
          )}
        </div>
      )}
    </section>
  );
}
