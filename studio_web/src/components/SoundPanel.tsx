import { QualityControls, SoundQuality, type QualitySettings } from './SoundQuality';
import { SmartMix, type Mix } from './SmartMix';
import { SoundDirection, type Director } from './SoundDirection';
import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiPost } from '../api/client';
import type { WorkflowState } from '../api/types';
import './sound.css';

type Slot = { sound: string; gain_db: number; offset_ms: number };
type Settings = {
  quality?: QualitySettings;
  smart_mix: Mix;
  director: Director;
  profile: string;
  intensity: string;
  slots: Record<string, Slot>;
};
type Item = {
  id: string;
  name: string;
  category: string;
  cached: boolean;
  asset_id?: string;
  duration_ms: number;
  peak_ms: number;
  description: string;
  use: string;
};
type Result = {
  settings: Settings;
  version: number;
  revision: number;
  catalog: Item[];
  drive_configured: boolean;
  fields: Record<string, { label: string; choices: string[] }>;
  profiles: string[];
  intensities: string[];
  resolved: Record<string, string>;
  sync:
    | { status: 'running'; done: number }
    | { status: 'failed' | 'idle' }
    | { status: 'done'; added: string[]; unchanged: string[]; failed: Record<string, string> };
};

export function SoundPanel({ workflow: w }: { workflow?: WorkflowState }) {
  const cache = useQueryClient();
  const [data, setData] = useState<Result>();
  const [draft, setDraft] = useState<{ version: number; settings: Settings }>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [slot, setSlot] = useState('music');
  const [id, setId] = useState('');
  const [audio, setAudio] = useState<{ url: string; name: string }>();
  useEffect(
    () => () => {
      if (audio) URL.revokeObjectURL(audio.url);
    },
    [audio],
  );
  const scope = w ? { session: w.session, variant: w.variant } : {};
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open || data?.sync.status !== 'running') return;
    let active = true;
    const timer = setTimeout(() => {
      apiPost<Result>('/api/library/get-sound-library', scope)
        .then((next) => {
          if (active) setData(next);
        })
        .catch(() => {
          if (active) setMessage('Aggiorna lo stato della sincronizzazione con Ricarica.');
        });
    }, 900);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [open, data, w?.session, w?.variant]);
  async function run(op: string, fields: object = {}) {
    setBusy(true);
    setMessage('');
    try {
      const reading = op === 'get-sound-library';
      const next = await apiPost<Result>(
        '/api/library/' + op,
        reading ? scope : { ...scope, revision: data?.revision, ...fields },
      );
      setData(next);
      if (reading || op === 'save-sound-profile') setDraft(undefined);
      if (!reading && op !== 'sync-sound-library') {
        setMessage('Preferenze salvate.');
        void cache.invalidateQueries({
          queryKey: ['workflow-state', w?.session, w?.variant],
        });
        void cache.invalidateQueries({
          queryKey: ['library-state', w?.session, w?.variant],
        });
      }
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'Operazione non riuscita.');
    } finally {
      setBusy(false);
    }
  }
  async function listen(item: Item) {
    setBusy(true);
    setMessage('');
    setAudio(undefined);
    try {
      const res = await fetch('/api/library/audition-brand-sound', {
        method: 'POST',
        headers: { 'X-Pausio-Client': 'studio', 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...scope, start_ms: 0, sound_id: item.id }),
      });
      if (!res.ok) throw new Error('Audio non disponibile. Ripeti la sincronizzazione.');
      setAudio({ url: URL.createObjectURL(await res.blob()), name: item.name });
    } catch (e) {
      setMessage(String(e));
    } finally {
      setBusy(false);
    }
  }
  const settings = draft?.settings ?? data?.settings;
  const change = (patch: Partial<Settings>) => {
    if (data && settings)
      setDraft({
        version: draft?.version ?? data.version,
        settings: { ...settings, ...patch },
      });
  };
  const entry = settings?.slots[slot];
  const edit = (patch: Partial<Slot>) => {
    if (settings && entry) change({ slots: { ...settings.slots, [slot]: { ...entry, ...patch } } });
  };
  const resolved = data?.resolved[slot];
  const assigned = data?.catalog.find(
    (a) => a.id === (entry?.sound === 'auto' ? resolved : entry?.sound),
  );
  const matches =
    data?.catalog.filter(
      (a) =>
        (!category || a.category === category) &&
        [a.name, a.id, a.description, a.use].join(' ').toLowerCase().includes(search.toLowerCase()),
    ) ?? [];
  const item = matches.find((a) => a.id === id) ?? matches[0];
  return (
    <details
      className="sound-panel"
      onToggle={(e) => {
        if (e.target !== e.currentTarget) return;
        setOpen(e.currentTarget.open);
        if (!e.currentTarget.open) setAudio(undefined);
        else if (!busy && !draft) void run('get-sound-library');
      }}
    >
      <summary>Identità sonora · Moltisanti Signature</summary>
      <p>
        {w
          ? w.session + ' / ' + w.variant + ' · Le preferenze guidano il Director.'
          : 'Scegli una variante per salvare le preferenze.'}{' '}
        I suoni locali sono disponibili in tutti i montaggi.
      </p>
      <fieldset disabled={busy}>
        <button
          type="button"
          className="btn btn-outline btn-sm"
          onClick={() => run('get-sound-library')}
        >
          {draft ? 'Scarta modifiche e ricarica' : 'Ricarica'}
        </button>
        {data && settings && entry && (
          <>
            <h3>
              Libreria · {data.catalog.filter((x) => x.cached).length}/{data.catalog.length} locali
            </h3>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              disabled={data.sync.status === 'running'}
              onClick={() => run('sync-sound-library')}
            >
              Sincronizza da Drive
            </button>
            <div role="status">
              {data.sync.status === 'running' && (
                <>
                  Verifica in corso · {data.sync.done}/{data.catalog.length}
                </>
              )}
              {data.sync.status === 'failed' &&
                'Sincronizzazione interrotta. Verifica la cartella locale e riprova.'}
              {data.sync.status === 'done' && (
                <>
                  {data.sync.added.length} nuovi, {data.sync.unchanged.length} già verificati.{' '}
                  {Object.keys(data.sync.failed).length
                    ? 'File mancanti o non validi: ' + Object.keys(data.sync.failed).join(', ')
                    : 'Sincronizzazione completa.'}
                </>
              )}
            </div>
            {!data.drive_configured && (
              <p>
                Avvia Studio con PAUSIO_DRIVE_VIDEO_ASSETS impostato sulla cartella locale “05 —
                Video Assets” di Drive per desktop.
              </p>
            )}
            <div className="sound-grid">
              <label>
                Cerca
                <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
              </label>
              <label>
                Categoria
                <select value={category} onChange={(e) => setCategory(e.target.value)}>
                  <option value="">Tutte</option>
                  {[...new Set(data.catalog.map((x) => x.category))].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </label>
            </div>
            {item ? (
              <>
                <label>
                  Suoni ({matches.length})
                  <select value={item.id} onChange={(e) => setId(e.target.value)}>
                    {matches.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.id} · {a.name}
                      </option>
                    ))}
                  </select>
                </label>
                <p>
                  {item.description} {item.use} · {item.duration_ms} ms · Picco {item.peak_ms} ms
                </p>
                <div className="sound-grid">
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    disabled={!item.cached}
                    onClick={() => listen(item)}
                  >
                    Ascolta {item.id}
                  </button>
                  {w && (
                    <button
                      type="button"
                      className="btn btn-outline btn-sm"
                      onClick={() => {
                        const target = Object.keys(data.fields).find((k) =>
                          data.fields[k].choices.includes(item.id),
                        );
                        if (!target) return;
                        setSlot(target);
                        change({
                          slots: {
                            ...settings.slots,
                            [target]: {
                              ...settings.slots[target],
                              sound: item.id,
                            },
                          },
                        });
                        setMessage(
                          'Selezionato per ' +
                            data.fields[target].label +
                            '. Salva per confermare.',
                        );
                      }}
                    >
                      Usa per questo evento
                    </button>
                  )}
                </div>
              </>
            ) : (
              <p>Nessun suono trovato.</p>
            )}
            {audio && <audio aria-label={audio.name} controls autoPlay src={audio.url} />}
            {w && (
              <>
                <h3>Preferenze di questa variante</h3>
                <div className="sound-grid">
                  <label>
                    Profilo
                    <select
                      aria-label="Profilo"
                      value={settings.profile}
                      onChange={(e) => change({ profile: e.target.value })}
                    >
                      {data.profiles.map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Intensità
                    <select
                      value={settings.intensity}
                      onChange={(e) => change({ intensity: e.target.value })}
                    >
                      {data.intensities.map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Evento
                    <select value={slot} onChange={(e) => setSlot(e.target.value)}>
                      {Object.entries(data.fields).map(([k, f]) => (
                        <option key={k} value={k}>
                          {f.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Suono assegnato
                    <select value={entry.sound} onChange={(e) => edit({ sound: e.target.value })}>
                      {data.fields[slot].choices.map((x) => (
                        <option key={x} value={x}>
                          {x} {data.catalog.find((a) => a.id === x)?.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Volume · {entry.gain_db} dB
                    <input
                      type="range"
                      min="-36"
                      max="12"
                      value={entry.gain_db}
                      onChange={(e) => edit({ gain_db: Number(e.target.value) })}
                    />
                  </label>
                  <label>
                    Offset (ms)
                    <input
                      type="number"
                      min="-5000"
                      max="5000"
                      value={entry.offset_ms}
                      onChange={(e) => edit({ offset_ms: Number(e.target.value) })}
                    />
                  </label>
                </div>
                <p>
                  Scelta salvata per questo evento · {resolved ?? 'disattivato'}{' '}
                  {data.catalog.find((a) => a.id === resolved)?.name}
                </p>
                {settings.slots.riser.sound.endsWith('-I') && (
                  <p>Il riser include già il colpo. L’accento dopo l’hook viene sospeso.</p>
                )}
                {assigned && entry.sound !== 'auto' && (
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    disabled={!assigned.cached}
                    onClick={() => listen(assigned)}
                  >
                    Prova {assigned.name}
                  </button>
                )}
                <SmartMix
                  value={settings.smart_mix}
                  change={(smart_mix) => change({ smart_mix })}
                />
                <SoundDirection
                  key={data.version}
                  session={w.session}
                  variant={w.variant}
                  revision={data.revision}
                  version={data.version}
                  config={settings.director}
                  dirty={!!draft}
                  fields={data.fields}
                  change={(director) => change({ director })}
                  reload={() => run('get-sound-library')}
                />
                <QualityControls
                  value={settings.quality}
                  change={(quality) => change({ quality })}
                />
                {draft && <p>Modifiche da salvare · versione {draft.version}</p>}
                <button
                  type="button"
                  disabled={!draft}
                  className="btn btn-primary btn-sm"
                  onClick={() => run('save-sound-profile', draft)}
                >
                  Salva preferenze audio
                </button>
                {open && !busy && (
                  <SoundQuality
                    key={[
                      w.session,
                      w.variant,
                      w.workflow_version,
                      w.revision,
                      w.sound_profile?.version,
                      data.revision,
                      data.version,
                      data.sync.status,
                      !!draft,
                    ].join('/')}
                    scope={{
                      session: w.session,
                      variant: w.variant,
                      revision: data.revision,
                      version: data.version,
                    }}
                    disabledReason={
                      draft
                        ? 'Salva o scarta le modifiche prima del controllo.'
                        : data.sync.status === 'running'
                          ? 'Attendi la sincronizzazione dei suoni.'
                          : w.revision > data.revision ||
                              (w.sound_profile?.version ?? 0) > data.version
                            ? 'Ricarica la bozza prima del controllo.'
                            : ''
                    }
                  />
                )}
              </>
            )}
          </>
        )}
      </fieldset>
      <div role="status">{busy ? 'Operazione in corso…' : message}</div>
    </details>
  );
}
