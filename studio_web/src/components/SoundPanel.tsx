import { QualityControls, SoundQuality, type QualitySettings } from './SoundQuality';
import { SmartMix, type Mix } from './SmartMix';
import { SoundDirection, type Director } from './SoundDirection';
import { useEffect, useMemo, useRef, useState } from 'react';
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
type TabKey = 'library' | 'preferences' | 'quality';

const CATEGORY_ORDER = [
  'Musica',
  'Post-hook',
  'Riser Dry',
  'Riser + impatto',
  'UI Minimal',
  'UI Expressive',
  'AI Complete',
  'Outro A',
  'Outro B',
];

const CATEGORY_HINTS: Record<string, string> = {
  Musica: 'Basi musicali da 90 s per il letto del video',
  'Post-hook': 'Accenti netti subito dopo l’apertura',
  'Riser Dry': 'Salite pulite senza colpo finale',
  'Riser + impatto': 'Salite con impatto integrato',
  'UI Minimal': 'Tocchi discreti per grafiche, numeri e micro-interazioni',
  'UI Expressive': 'Varianti più presenti per grafiche e transizioni',
  'AI Complete': 'Segnali di conferma per risposte e risultati',
  'Outro A': 'Firme sonore per chiusura chiara / avorio',
  'Outro B': 'Firme sonore per chiusura scura / navy',
};

const PROFILE_LABELS: Record<string, string> = {
  auto: 'Auto (adattivo)',
  creator: 'Creator (parlato diretto)',
  dynamic: 'Dynamic (ritmo veloce)',
  documentary: 'Documentary (disteso)',
};

const INTENSITY_LABELS: Record<string, string> = {
  off: 'Off (disattivato)',
  minimal: 'Minimal (essenziale)',
  balanced: 'Balanced (equilibrato)',
  expressive: 'Expressive (marcato)',
};

const DEFAULT_OPEN_GROUPS = new Set(['Musica', 'Post-hook']);

function formatDuration(ms: number): string {
  if (ms >= 60000) {
    const totalSec = Math.round(ms / 1000);
    const mins = Math.floor(totalSec / 60);
    const secs = String(totalSec % 60).padStart(2, '0');
    return `${mins}:${secs}`;
  }
  if (ms >= 1000) {
    return `${(ms / 1000).toLocaleString('it-IT', {
      minimumFractionDigits: 1,
      maximumFractionDigits: 2,
    })} s`;
  }
  return `${ms} ms`;
}

function Chevron() {
  return (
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
  );
}

function PlayIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
      <path d="M4 2.8v10.4a.6.6 0 0 0 .92.51l8.2-5.2a.6.6 0 0 0 0-1.02l-8.2-5.2A.6.6 0 0 0 4 2.8Z" />
    </svg>
  );
}

function StopIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
      <rect x="3.5" y="3.5" width="9" height="9" rx="1.6" />
    </svg>
  );
}

export function SoundPanel({
  workflow: w,
  mode = 'collapsible',
}: {
  workflow?: WorkflowState;
  mode?: 'page' | 'collapsible';
}) {
  const isPage = mode === 'page';
  const cache = useQueryClient();
  const [data, setData] = useState<Result>();
  const [draft, setDraft] = useState<{ version: number; settings: Settings }>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [slot, setSlot] = useState('music');
  const [tab, setTab] = useState<TabKey>('library');
  const [openGroups, setOpenGroups] = useState<Set<string>>(() => new Set(DEFAULT_OPEN_GROUPS));
  const [slotsOpen, setSlotsOpen] = useState(false);
  const [open, setOpen] = useState(isPage);

  // Non-blocking audio preview & local blob cache
  const [loadingSoundId, setLoadingSoundId] = useState<string | null>(null);
  const [playingId, setPlayingId] = useState<string | null>(null);
  const [audio, setAudio] = useState<{ id: string; url: string; name: string; category: string }>();
  const blobCacheRef = useRef<Map<string, string>>(new Map());
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const reqTokenRef = useRef(0);

  const clearAudioCache = () => {
    reqTokenRef.current += 1;
    audioRef.current?.pause();
    for (const url of blobCacheRef.current.values()) {
      URL.revokeObjectURL(url);
    }
    blobCacheRef.current.clear();
    setAudio(undefined);
    setPlayingId(null);
    setLoadingSoundId(null);
  };

  useEffect(() => () => clearAudioCache(), []);

  const scope = w ? { session: w.session, variant: w.variant } : {};

  // Auto-load library when rendered as a standalone page section
  useEffect(() => {
    if (!isPage) return;
    setOpen(true);
    void run('get-sound-library');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPage, w?.session, w?.variant]);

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
    setErrorMsg('');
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
      setErrorMsg(e instanceof Error ? e.message : 'Operazione non riuscita.');
    } finally {
      setBusy(false);
    }
  }

  async function listen(item: Item) {
    setErrorMsg('');
    if (audio?.id === item.id && audioRef.current) {
      if (!audioRef.current.paused && !audioRef.current.ended) {
        audioRef.current.pause();
        setPlayingId(null);
      } else {
        audioRef.current.currentTime = 0;
        try {
          await audioRef.current.play();
          setPlayingId(item.id);
        } catch {
          setPlayingId(null);
        }
      }
      return;
    }

    const cachedUrl = blobCacheRef.current.get(item.id);
    if (cachedUrl) {
      reqTokenRef.current += 1;
      setLoadingSoundId(null);
      setAudio({ id: item.id, url: cachedUrl, name: item.name, category: item.category });
      setPlayingId(item.id);
      return;
    }

    const token = ++reqTokenRef.current;
    setLoadingSoundId(item.id);
    try {
      const res = await fetch('/api/library/audition-brand-sound', {
        method: 'POST',
        headers: { 'X-Pausio-Client': 'studio', 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...scope, start_ms: 0, sound_id: item.id }),
      });
      if (!res.ok) throw new Error('Audio non disponibile. Ripeti la sincronizzazione.');
      const url = URL.createObjectURL(await res.blob());
      if (token !== reqTokenRef.current) {
        URL.revokeObjectURL(url);
        return;
      }
      blobCacheRef.current.set(item.id, url);
      setAudio({ id: item.id, url, name: item.name, category: item.category });
      setPlayingId(item.id);
    } catch (e) {
      if (token === reqTokenRef.current) {
        setErrorMsg(e instanceof Error ? e.message : 'Audio non disponibile.');
        setPlayingId(null);
      }
    } finally {
      if (token === reqTokenRef.current) {
        setLoadingSoundId(null);
      }
    }
  }

  function closePlayer() {
    reqTokenRef.current += 1;
    audioRef.current?.pause();
    setAudio(undefined);
    setPlayingId(null);
    setLoadingSoundId(null);
  }

  const settings = draft?.settings ?? data?.settings;
  const change = (patch: Partial<Settings>) => {
    if (data && settings) {
      setDraft({
        version: draft?.version ?? data.version,
        settings: { ...settings, ...patch },
      });
    }
  };
  const entry = settings?.slots[slot];
  const edit = (patch: Partial<Slot>) => {
    if (settings && entry) {
      change({ slots: { ...settings.slots, [slot]: { ...entry, ...patch } } });
    }
  };

  const resolved = data?.resolved[slot];
  const assigned = data?.catalog.find(
    (a) => a.id === (entry?.sound === 'auto' ? resolved : entry?.sound),
  );

  const cachedCount = data ? data.catalog.filter((x) => x.cached).length : 0;
  const totalCount = data ? data.catalog.length : 0;

  const query = search.trim().toLowerCase();
  const orderedCategories = useMemo(() => {
    if (!data) return [];
    const present = [...new Set(data.catalog.map((x) => x.category))];
    const known = CATEGORY_ORDER.filter((c) => present.includes(c));
    const extras = present.filter((c) => !CATEGORY_ORDER.includes(c));
    return [...known, ...extras];
  }, [data]);

  const searchMatches = useMemo(() => {
    if (!data) return [];
    if (!query) return data.catalog;
    return data.catalog.filter((a) =>
      [a.name, a.id, a.description, a.use, a.category].join(' ').toLowerCase().includes(query),
    );
  }, [data, query]);

  const countsByCategory = useMemo(() => {
    const map = new Map<string, number>();
    for (const item of searchMatches) {
      map.set(item.category, (map.get(item.category) ?? 0) + 1);
    }
    return map;
  }, [searchMatches]);

  const groupedMatches = useMemo(() => {
    const targetCats = category ? [category] : orderedCategories;
    const groups: { category: string; items: Item[] }[] = [];
    for (const cat of targetCats) {
      const items = searchMatches.filter((a) => a.category === cat);
      if (items.length > 0) groups.push({ category: cat, items });
    }
    return groups;
  }, [searchMatches, orderedCategories, category]);

  const activeSoundIds = useMemo(() => {
    const set = new Set<string>();
    if (!data || !settings) return set;
    for (const [k, s] of Object.entries(settings.slots)) {
      if (s.sound === 'off') continue;
      if (s.sound === 'auto') {
        const res = data.resolved[k];
        if (res) set.add(res);
      } else {
        set.add(s.sound);
      }
    }
    return set;
  }, [data, settings]);

  const customizedSlotCount = useMemo(() => {
    if (!settings) return 0;
    return Object.values(settings.slots).filter(
      (s) => s.sound !== 'auto' || s.offset_ms !== 0,
    ).length;
  }, [settings]);

  const forceExpand = Boolean(category || query);
  const allGroupsExpanded =
    orderedCategories.length > 0 && orderedCategories.every((c) => openGroups.has(c));

  const toggleGroup = (cat: string) => {
    setOpenGroups((prev) => {
      const next = new Set(prev);
      if (next.has(cat)) next.delete(cat);
      else next.add(cat);
      return next;
    });
  };

  const toggleAllGroups = () => {
    setOpenGroups(allGroupsExpanded ? new Set() : new Set(orderedCategories));
  };

  const findSlotForItem = (soundId: string) => {
    if (!data) return undefined;
    return Object.keys(data.fields).find((k) => data.fields[k].choices.includes(soundId));
  };

  const handleAssignItem = (item: Item) => {
    if (!data || !settings) return;
    const target = findSlotForItem(item.id);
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
    setErrorMsg('');
    setMessage('Selezionato per ' + data.fields[target].label + '. Salva per confermare.');
  };

  const resolveSlotItem = (slotKey: string): { id: string; item?: Item; off: boolean } => {
    if (!data || !settings) return { id: '', off: true };
    const slotVal = settings.slots[slotKey];
    if (!slotVal || settings.intensity === 'off' || slotVal.sound === 'off') {
      return { id: '', off: true };
    }
    const targetId = slotVal.sound === 'auto' ? data.resolved[slotKey] : slotVal.sound;
    if (!targetId) return { id: '', off: true };
    return {
      id: targetId,
      item: data.catalog.find((a) => a.id === targetId),
      off: false,
    };
  };

  const renderSlotValue = (slotKey: string, allowPlay = false) => {
    const info = resolveSlotItem(slotKey);
    if (info.off) return <span className="wf-muted">Disattivato</span>;
    return (
      <span className="sp-summary-val-inline">
        <span className="sp-id">{info.id}</span>
        <span>{info.item?.name ?? ''}</span>
        {allowPlay && info.item?.cached && (
          <button
            type="button"
            className={`sp-mini-play${playingId === info.id ? ' is-playing' : ''}`}
            aria-label={`${playingId === info.id ? 'Ferma' : 'Ascolta'} ${info.id}`}
            disabled={loadingSoundId === info.id}
            onClick={() => void listen(info.item!)}
          >
            {playingId === info.id ? <StopIcon /> : <PlayIcon />}
          </button>
        )}
      </span>
    );
  };

  const syncControls = data && (
    <div className="sp-topbar-actions">
      <h3 className="sp-topbar-count">
        Libreria · {cachedCount}/{totalCount} locali
      </h3>
      <span className={data.drive_configured ? 'pill pill-keep' : 'pill pill-muted'}>
        {data.drive_configured ? 'Drive pronto' : 'Offline'}
      </span>
      <button
        type="button"
        className="btn btn-outline btn-sm"
        disabled={busy || data.sync.status === 'running'}
        onClick={() => run('sync-sound-library')}
      >
        Sincronizza da Drive
      </button>
      <button
        type="button"
        className="btn btn-outline btn-sm"
        disabled={busy}
        onClick={() => run('get-sound-library')}
      >
        {draft ? 'Scarta e ricarica' : 'Ricarica'}
      </button>
    </div>
  );

  const tabsNav = data && settings && entry && (
    <div className="sp-tabs" role="tablist" aria-label="Sezioni identità sonora">
      <button
        type="button"
        role="tab"
        aria-selected={tab === 'library'}
        className={`sp-tab${tab === 'library' ? ' is-active' : ''}`}
        onClick={() => setTab('library')}
      >
        <span>Libreria suoni</span>
        <span className="sp-tab-badge">
          {cachedCount}/{totalCount}
        </span>
      </button>
      {w && (
        <>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'preferences'}
            className={`sp-tab${tab === 'preferences' ? ' is-active' : ''}`}
            onClick={() => setTab('preferences')}
          >
            <span>Regia e preferenze</span>
            <span className="sp-tab-badge">{settings.intensity}</span>
            {draft && <span className="sp-unsaved-dot" aria-label="Modifiche non salvate" />}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'quality'}
            className={`sp-tab${tab === 'quality' ? ' is-active' : ''}`}
            onClick={() => setTab('quality')}
          >
            <span>Controllo qualità</span>
          </button>
        </>
      )}
    </div>
  );

  const mixSummary = settings
    ? settings.smart_mix.mode === 'on'
      ? `Attivo · −${settings.smart_mix.music_duck_db} dB`
      : settings.smart_mix.mode === 'off'
        ? 'Disattivato'
        : 'Eredita mixer'
    : '';

  const content = (
    <div className={isPage ? 'sp-page-body' : 'sp-body'}>
      {isPage ? (
        <header className="sp-page-header">
          <div>
            <p className="wf-eyebrow">Identità sonora · Moltisanti Signature</p>
            <h1 className="wf-page-title">
              Gestisci l’<em>identità sonora</em>
            </h1>
            <p className="wf-secondary sp-page-sub">
              {w
                ? `Esplora e ascolta i 75 suoni locali per categoria e imposta regia e mix per «${w.session} / ${w.variant}».`
                : 'Esplora e ascolta i 75 suoni locali divisi per categoria. Seleziona una variante per personalizzare regia e mix.'}
            </p>
          </div>
          <div className="sp-header-actions">
            {data ? (
              syncControls
            ) : (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={busy}
                onClick={() => run('get-sound-library')}
              >
                Ricarica
              </button>
            )}
          </div>
        </header>
      ) : null}

      {data && settings && entry && (
        isPage ? (
          <div className="sp-page-tabs-row">{tabsNav}</div>
        ) : (
          <div className="sp-topbar">
            {tabsNav}
            {syncControls}
          </div>
        )
      )}

      {!isPage && !data && (
        <div className="sp-action-row">
          <button
            type="button"
            className="btn btn-outline btn-sm"
            disabled={busy}
            onClick={() => run('get-sound-library')}
          >
            Ricarica
          </button>
        </div>
      )}

      <fieldset disabled={busy}>
        {data && settings && entry && (
          <>
            {tab === 'library' && (
              <div className="sp-tabpanel" role="tabpanel" aria-label="Libreria suoni">
                <div className="sp-lib-layout">
                  {/* Left sidebar: categories + Drive info */}
                  <aside className="sp-cat-sidebar" aria-label="Filtra per categoria">
                    <div className="sp-cat-list" role="group" aria-label="Categorie audio">
                      <button
                        type="button"
                        className={`sp-cat-pill${category === '' ? ' is-active' : ''}`}
                        aria-pressed={category === ''}
                        onClick={() => setCategory('')}
                      >
                        <span>Tutte</span>
                        <span className="sp-cat-count">{searchMatches.length}</span>
                      </button>
                      {orderedCategories.map((cat) => {
                        const count = countsByCategory.get(cat) ?? 0;
                        const active = category === cat;
                        return (
                          <button
                            key={cat}
                            type="button"
                            className={`sp-cat-pill${active ? ' is-active' : ''}`}
                            aria-pressed={active}
                            onClick={() => setCategory(active ? '' : cat)}
                          >
                            <span>{cat}</span>
                            <span className="sp-cat-count">{count}</span>
                          </button>
                        );
                      })}
                    </div>

                    {!data.drive_configured && (
                      <div className="sp-sidebar-foot">
                        <p className="sp-drive-note">
                          {cachedCount === totalCount
                            ? 'Cache completa offline. Per risincronizzare imposta '
                            : 'Imposta '}
                          <code>PAUSIO_DRIVE_VIDEO_ASSETS</code> sulla cartella “05 — Video
                          Assets”.
                        </p>
                      </div>
                    )}
                  </aside>

                  {/* Right main area: search + inline player + multi-column card grid */}
                  <div className="sp-lib-main">
                    <div className="sp-lib-toolbar">
                      <div className="sp-search-wrap">
                        <input
                          type="search"
                          aria-label="Cerca suono"
                          placeholder="Cerca nome, codice (U07-M, H1) o uso…"
                          value={search}
                          onChange={(e) => setSearch(e.target.value)}
                        />
                        {search && (
                          <button
                            type="button"
                            className="sp-search-clear"
                            aria-label="Pulisci ricerca"
                            onClick={() => setSearch('')}
                          >
                            ×
                          </button>
                        )}
                      </div>

                      {!forceExpand && orderedCategories.length > 0 && (
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          onClick={toggleAllGroups}
                        >
                          {allGroupsExpanded ? 'Comprimi tutte' : 'Espandi tutte'}
                        </button>
                      )}

                      {audio && (
                        <div className="sp-player-dock" role="region" aria-label="Lettore anteprima">
                          <div className="sp-player-meta">
                            <span className="sp-id">{audio.id}</span>
                            <strong title={audio.name}>{audio.name}</strong>
                          </div>
                          <audio
                            ref={audioRef}
                            aria-label={audio.name}
                            controls
                            autoPlay
                            src={audio.url}
                            onPlay={() => setPlayingId(audio.id)}
                            onPause={() => setPlayingId((prev) => (prev === audio.id ? null : prev))}
                            onEnded={() => setPlayingId((prev) => (prev === audio.id ? null : prev))}
                          />
                          <button
                            type="button"
                            className="btn btn-outline btn-sm sp-player-close"
                            onClick={closePlayer}
                          >
                            Chiudi
                          </button>
                        </div>
                      )}
                    </div>

                    <div className="sp-status" role="status">
                      {data.sync.status === 'running' && (
                        <>
                          Verifica in corso · {data.sync.done}/{totalCount}
                        </>
                      )}
                      {data.sync.status === 'failed' &&
                        'Sincronizzazione interrotta. Verifica la cartella locale e riprova.'}
                      {data.sync.status === 'done' && (
                        <>
                          {data.sync.added.length} nuovi, {data.sync.unchanged.length} già
                          verificati.{' '}
                          {Object.keys(data.sync.failed).length
                            ? 'File mancanti o non validi: ' +
                              Object.keys(data.sync.failed).join(', ')
                            : 'Sincronizzazione completa.'}
                        </>
                      )}
                    </div>

                    {groupedMatches.length > 0 ? (
                      <div className="sp-groups">
                        {groupedMatches.map(({ category: cat, items }) => {
                          const isExpanded = forceExpand || openGroups.has(cat);
                          return (
                            <section className="sp-group" key={cat} aria-label={cat}>
                              <button
                                type="button"
                                className="sp-group-head"
                                aria-expanded={isExpanded}
                                onClick={() => toggleGroup(cat)}
                                disabled={forceExpand}
                              >
                                <span className="sp-group-head-main">
                                  <strong>{cat}</strong>
                                  {CATEGORY_HINTS[cat] && <span>{CATEGORY_HINTS[cat]}</span>}
                                </span>
                                <span className="sp-group-head-meta">
                                  <span className="pill pill-muted tabular">{items.length}</span>
                                  <Chevron />
                                </span>
                              </button>

                              {isExpanded && (
                                <div className="sp-group-grid">
                                  {items.map((item) => {
                                    const isPlaying = playingId === item.id;
                                    const isLoading = loadingSoundId === item.id;
                                    const targetSlot = w ? findSlotForItem(item.id) : undefined;
                                    const explicitlyAssigned =
                                      Boolean(targetSlot) &&
                                      settings.slots[targetSlot!].sound === item.id;
                                    const isInUse = activeSoundIds.has(item.id);
                                    return (
                                      <article
                                        key={item.id}
                                        className={`sp-sound-card${isPlaying ? ' is-playing' : ''}`}
                                      >
                                        <div className="sp-sound-card-top">
                                          <button
                                            type="button"
                                            className={`sp-play-btn${isPlaying ? ' is-playing' : ''}`}
                                            aria-label={`${isPlaying ? 'Ferma' : 'Ascolta'} ${item.id}`}
                                            title={
                                              isLoading
                                                ? 'Caricamento…'
                                                : isPlaying
                                                  ? `Ferma ${item.id}`
                                                  : `Ascolta ${item.id}`
                                            }
                                            disabled={!item.cached || isLoading}
                                            onClick={() => void listen(item)}
                                          >
                                            {isPlaying ? <StopIcon /> : <PlayIcon />}
                                          </button>

                                          <div className="sp-sound-card-title">
                                            <div className="sp-sound-card-name-row">
                                              <span className="sp-id">{item.id}</span>
                                              <span className="sp-row-name" title={item.name}>
                                                {item.name}
                                              </span>
                                            </div>
                                            <div className="sp-sound-card-meta-row">
                                              <span>{formatDuration(item.duration_ms)}</span>
                                              <span>· Picco {item.peak_ms} ms</span>
                                              {isInUse && (
                                                <span className="pill pill-keep">In uso</span>
                                              )}
                                              {!item.cached && (
                                                <span className="pill pill-muted">
                                                  Non locale
                                                </span>
                                              )}
                                            </div>
                                          </div>

                                          {w && targetSlot && (
                                            <div className="sp-sound-card-action">
                                              {explicitlyAssigned ? (
                                                <span className="pill pill-accent">
                                                  Assegnato
                                                </span>
                                              ) : (
                                                <button
                                                  type="button"
                                                  className="btn btn-outline btn-sm"
                                                  aria-label={`Usa ${item.id} per ${data.fields[targetSlot].label}`}
                                                  onClick={() => handleAssignItem(item)}
                                                >
                                                  Usa
                                                </button>
                                              )}
                                            </div>
                                          )}
                                        </div>

                                        <span className="sp-row-use">{item.use}</span>
                                        <span className="sp-row-desc">{item.description}</span>
                                      </article>
                                    );
                                  })}
                                </div>
                              )}
                            </section>
                          );
                        })}
                      </div>
                    ) : (
                      <div className="sp-empty">
                        <p>Nessun suono trovato per i filtri selezionati.</p>
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          onClick={() => {
                            setSearch('');
                            setCategory('');
                          }}
                        >
                          Mostra tutti i suoni
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}

            {tab === 'preferences' && w && (
              <div className="sp-tabpanel" role="tabpanel" aria-label="Regia e preferenze">
                <div className="sp-pref-layout">
                  <div className="sp-col-stack">
                    <div className="sp-card">
                      <h3>Preferenze di questa variante</h3>
                      <p className="sp-card-hint">
                        {w.session} / {w.variant} · Le preferenze guidano il Director. I suoni
                        locali sono disponibili in tutti i montaggi.
                      </p>
                      <div className="sound-grid">
                        <label>
                          Profilo
                          <select
                            aria-label="Profilo"
                            value={settings.profile}
                            onChange={(e) => change({ profile: e.target.value })}
                          >
                            {data.profiles.map((x) => (
                              <option key={x} value={x}>
                                {PROFILE_LABELS[x] ?? x}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Intensità
                          <select
                            aria-label="Intensità"
                            value={settings.intensity}
                            onChange={(e) => change({ intensity: e.target.value })}
                          >
                            {data.intensities.map((x) => (
                              <option key={x} value={x}>
                                {INTENSITY_LABELS[x] ?? x}
                              </option>
                            ))}
                          </select>
                        </label>
                      </div>
                    </div>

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

                    <section className="sp-disclosure" aria-label="Personalizza singoli eventi">
                      <button
                        type="button"
                        className="sp-disclosure-btn"
                        aria-expanded={slotsOpen}
                        onClick={() => setSlotsOpen((prev) => !prev)}
                      >
                        <strong>
                          Personalizza singoli eventi ({Object.keys(data.fields).length} slot)
                        </strong>
                        <span className="sp-disclosure-meta">
                          <span
                            className={
                              customizedSlotCount > 0 ? 'pill pill-accent' : 'pill pill-muted'
                            }
                          >
                            {customizedSlotCount > 0
                              ? `${customizedSlotCount} personalizzati`
                              : 'Tutti auto'}
                          </span>
                          <Chevron />
                        </span>
                      </button>
                      {slotsOpen && (
                        <div className="sp-disclosure-body">
                          <div className="sound-grid">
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
                              <select
                                value={entry.sound}
                                onChange={(e) => edit({ sound: e.target.value })}
                              >
                                {data.fields[slot].choices.map((x) => {
                                  const catalogItem = data.catalog.find((a) => a.id === x);
                                  const resolvedItem = data.catalog.find((a) => a.id === resolved);
                                  const labelText =
                                    x === 'auto'
                                      ? `Auto (${resolved ? resolved + (resolvedItem ? ' · ' + resolvedItem.name : '') : 'disattivato'})`
                                      : x === 'off'
                                        ? 'Disattivato'
                                        : `${x}${catalogItem ? ' · ' + catalogItem.name : ''}`;
                                  return (
                                    <option key={x} value={x}>
                                      {labelText}
                                    </option>
                                  );
                                })}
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
                          <p className="sp-card-hint">
                            Scelta salvata per questo evento · {resolved ?? 'disattivato'}{' '}
                            {data.catalog.find((a) => a.id === resolved)?.name}
                          </p>
                          {settings.slots.riser.sound.endsWith('-I') && (
                            <p className="sp-callout">
                              Il riser include già il colpo. L’accento dopo l’hook viene sospeso.
                            </p>
                          )}
                          {assigned && entry.sound !== 'auto' && (
                            <div className="sp-action-row">
                              <button
                                type="button"
                                className="btn btn-outline btn-sm"
                                disabled={!assigned.cached || loadingSoundId === assigned.id}
                                onClick={() => void listen(assigned)}
                              >
                                {playingId === assigned.id
                                  ? `Ferma ${assigned.name}`
                                  : `Prova ${assigned.name}`}
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </section>

                    <SmartMix
                      value={settings.smart_mix}
                      change={(smart_mix) => change({ smart_mix })}
                    />
                  </div>

                  {/* Sticky right live summary & save card */}
                  <aside className="sp-summary-card" aria-label="Riepilogo assetto variante">
                    <div className="sp-summary-card-head">
                      <h3>Assetto variante</h3>
                      <span className="pill pill-muted">
                        {w.session} / {w.variant}
                      </span>
                    </div>

                    <dl className="sp-summary-dl">
                      <div>
                        <dt>Profilo</dt>
                        <dd>{PROFILE_LABELS[settings.profile] ?? settings.profile}</dd>
                      </div>
                      <div>
                        <dt>Intensità</dt>
                        <dd>{INTENSITY_LABELS[settings.intensity] ?? settings.intensity}</dd>
                      </div>
                      <div>
                        <dt>Musica</dt>
                        <dd>{renderSlotValue('music', true)}</dd>
                      </div>
                      <div>
                        <dt>Dopo l’hook</dt>
                        <dd>{renderSlotValue('hook')}</dd>
                      </div>
                      <div>
                        <dt>Salita</dt>
                        <dd>{renderSlotValue('riser')}</dd>
                      </div>
                      <div>
                        <dt>Mix intelligente</dt>
                        <dd>{mixSummary}</dd>
                      </div>
                      <div>
                        <dt>Regia Video</dt>
                        <dd>
                          <span
                            className={
                              settings.director.automatic ? 'pill pill-keep' : 'pill pill-muted'
                            }
                          >
                            {settings.director.automatic ? 'Automatica' : 'Manuale'}
                          </span>
                        </dd>
                      </div>
                    </dl>

                    {audio && (
                      <div className="sp-summary-audio">
                        <div className="sp-player-meta">
                          <span className="sp-id">{audio.id}</span>
                          <strong title={audio.name}>{audio.name}</strong>
                        </div>
                        <audio
                          ref={audioRef}
                          aria-label={audio.name}
                          controls
                          autoPlay
                          src={audio.url}
                          onPlay={() => setPlayingId(audio.id)}
                          onPause={() => setPlayingId((prev) => (prev === audio.id ? null : prev))}
                          onEnded={() => setPlayingId((prev) => (prev === audio.id ? null : prev))}
                        />
                      </div>
                    )}

                    <div className={`sp-summary-save${draft ? ' is-dirty' : ''}`}>
                      <p className="sp-card-hint">
                        {draft
                          ? `Modifiche da salvare · versione ${draft.version}`
                          : 'Tutte le preferenze sono salvate.'}
                      </p>
                      <button
                        type="button"
                        disabled={!draft || busy}
                        className="btn btn-primary btn-sm sp-btn-full"
                        onClick={() => run('save-sound-profile', draft)}
                      >
                        Salva preferenze audio
                      </button>
                      {draft && (
                        <button
                          type="button"
                          className="btn btn-outline btn-sm sp-btn-full"
                          disabled={busy}
                          onClick={() => {
                            setDraft(undefined);
                            setMessage('Modifiche scartate.');
                          }}
                        >
                          Scarta
                        </button>
                      )}
                    </div>
                  </aside>
                </div>
              </div>
            )}

            {tab === 'quality' && w && (
              <div className="sp-tabpanel" role="tabpanel" aria-label="Controllo qualità">
                <div className="sp-pref-layout">
                  <div>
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
                  </div>
                  <div className="sp-col-stack sp-sticky-col">
                    <QualityControls
                      value={settings.quality}
                      change={(quality) => change({ quality })}
                    />
                    {draft && (
                      <div className="sp-summary-card">
                        <div className="sp-summary-save is-dirty">
                          <p className="sp-card-hint">
                            Modifiche da salvare · versione {draft.version}
                          </p>
                          <button
                            type="button"
                            disabled={busy}
                            className="btn btn-primary btn-sm sp-btn-full"
                            onClick={() => run('save-sound-profile', draft)}
                          >
                            Salva preferenze audio
                          </button>
                          <button
                            type="button"
                            className="btn btn-outline btn-sm sp-btn-full"
                            disabled={busy}
                            onClick={() => {
                              setDraft(undefined);
                              setMessage('Modifiche scartate.');
                            }}
                          >
                            Scarta
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </fieldset>

      {/* Compact save bar on Library tab only when a draft change is pending */}
      {w && data && draft && tab === 'library' && (
        <div className="sp-savebar is-dirty">
          <span>Modifiche da salvare · versione {draft.version}</span>
          <div className="sp-savebar-actions">
            <button
              type="button"
              className="btn btn-outline btn-sm"
              disabled={busy}
              onClick={() => {
                setDraft(undefined);
                setMessage('Modifiche scartate.');
              }}
            >
              Scarta
            </button>
            <button
              type="button"
              disabled={busy}
              className="btn btn-primary btn-sm"
              onClick={() => run('save-sound-profile', draft)}
            >
              Salva preferenze audio
            </button>
          </div>
        </div>
      )}

      <div className={`sp-status${errorMsg ? ' sp-status-error' : ''}`} role="status">
        {busy ? 'Operazione in corso…' : errorMsg || message}
      </div>
    </div>
  );

  if (isPage) {
    return (
      <section className="sound-panel sp-page" aria-label="Identità sonora">
        {content}
      </section>
    );
  }

  const summaryPill = data ? (
    <span
      className={
        cachedCount === totalCount ? 'pill pill-keep tabular' : 'pill pill-accent tabular'
      }
    >
      {cachedCount}/{totalCount} locali
    </span>
  ) : (
    <span className="pill pill-muted">Apri</span>
  );

  return (
    <details
      className="sound-panel"
      onToggle={(e) => {
        if (e.target !== e.currentTarget) return;
        const isOpen = e.currentTarget.open;
        setOpen(isOpen);
        if (!isOpen) clearAudioCache();
        else if (!busy && !draft) void run('get-sound-library');
      }}
    >
      <summary className="sp-summary">
        <div className="sp-summary-main">
          <span className="sp-summary-title">Identità sonora · Moltisanti Signature</span>
          <span className="sp-summary-sub">
            {w
              ? `${w.session} / ${w.variant} · Libreria suoni, regia e mix`
              : 'Catalogo locale · 75 suoni divisi per categoria'}
          </span>
        </div>
        <div className="sp-summary-meta">
          {draft && <span className="pill pill-accent">Modifiche non salvate</span>}
          {summaryPill}
          <Chevron />
        </div>
      </summary>
      {content}
    </details>
  );
}
