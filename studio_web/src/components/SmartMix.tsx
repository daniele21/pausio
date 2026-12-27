const controls = [
  ['music_duck_db', 'Musica sotto la voce (dB)', 0, 24],
  ['effect_duck_db', 'Effetti sotto la voce (dB)', 0, 18],
  ['accent_duck_db', 'Musica sotto gli accenti (dB)', 0, 12],
  ['threshold_db', 'Soglia di intervento (dB)', -55, -12],
  ['attack_ms', 'Attacco (ms)', 1, 200],
  ['release_ms', 'Rilascio (ms)', 50, 2000],
  ['level_match_db', 'Compensazione effetti brand (dB)', 0, 8],
  ['ceiling_db', 'Limite picco (dBFS)', -9, -1],
] as const;

export type Mix = Record<(typeof controls)[number][0], number> & {
  mode: 'inherit' | 'on' | 'off';
};

export function SmartMix({ value, change }: { value: Mix; change: (mix: Mix) => void }) {
  return (
    <section>
      <h3>Mix intelligente</h3>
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
          <p>
            La voce e il voiceover abbassano musica ed effetti. I valori di attenuazione indicano la
            riduzione massima. Imposta 0 per escludere un intervento.
          </p>
          <div className="sound-grid">
            {controls.map(([key, title, min, max]) => (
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
          <p>
            Salva e applica il piano alla bozza oppure genera una proposta Video con regia
            automatica.
          </p>
        </>
      )}
    </section>
  );
}
