import { useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiPost, sendProjectCommand } from '../api/client';
import type { AudioClipPlacement, ProjectSummary, WorkflowState } from '../api/types';
import { formatMs } from '../utils/format';
import { SoundQuality } from './SoundQuality';
import './sound.css';

interface CatalogSound {
  id: string;
  name: string;
  category: string;
  role: string;
  cached: boolean;
  asset_id?: string;
  asset_filename?: string;
  duration_ms: number;
  peak_ms: number;
  use: string;
}

interface SoundLibResponse {
  version: number;
  revision: number;
  catalog: CatalogSound[];
  sync: { status: string };
}

interface SoundTimelineDrawerProps {
  open: boolean;
  onClose: () => void;
  workflow: WorkflowState;
  project: ProjectSummary;
  playerTimeMs: number;
  onChanged: (text: string) => void;
}

const BUS_LABELS: Record<string, string> = {
  music: 'Musica',
  riser: 'Riser',
  sfx: 'SFX',
  fx: 'SFX',
  voiceover: 'Voce',
};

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

type ClipDraft = {
  start_ms: number;
  source_start_ms: number;
  duration_ms: number;
  fade_in_ms: number;
  fade_out_ms: number;
  gain_db: number;
  bus: 'music' | 'riser' | 'sfx' | 'voiceover';
};

function normalizeBus(bus?: string): 'music' | 'riser' | 'sfx' | 'voiceover' {
  if (bus === 'music' || bus === 'riser' || bus === 'voiceover') return bus;
  return 'sfx';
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

export function SoundTimelineDrawer({
  open,
  onClose,
  workflow,
  project,
  playerTimeMs,
  onChanged,
}: SoundTimelineDrawerProps) {
  const queryClient = useQueryClient();
  const [lib, setLib] = useState<SoundLibResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pickerOpen, setPickerOpen] = useState(false);
  const [qaOpen, setQaOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [insertStartMs, setInsertStartMs] = useState(0);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<ClipDraft | null>(null);

  // Non-blocking audition preview
  const [loadingSoundId, setLoadingSoundId] = useState<string | null>(null);
  const [playingId, setPlayingId] = useState<string | null>(null);
  const blobCacheRef = useRef<Map<string, string>>(new Map());
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const tokenRef = useRef(0);

  const totalMs = Math.max(1, project.duration_ms);
  const clips = useMemo(
    () => [...(project.audio_clips ?? [])].sort((a, b) => a.start_ms - b.start_ms),
    [project.audio_clips],
  );

  const clearAudio = () => {
    tokenRef.current += 1;
    audioRef.current?.pause();
    for (const url of blobCacheRef.current.values()) URL.revokeObjectURL(url);
    blobCacheRef.current.clear();
    setPlayingId(null);
    setLoadingSoundId(null);
  };

  useEffect(() => () => clearAudio(), []);

  useEffect(() => {
    if (!open) {
      clearAudio();
      return;
    }
    setError('');
    setInsertStartMs(Math.min(Math.max(0, Math.round(playerTimeMs)), Math.max(0, totalMs - 100)));
    let active = true;
    apiPost<SoundLibResponse>('/api/library/get-sound-library', {
      session: workflow.session,
      variant: workflow.variant,
    })
      .then((res) => {
        if (active) setLib(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Libreria sonora non disponibile.');
      });
    return () => {
      active = false;
    };
  }, [open, workflow.session, workflow.variant, project.revision, playerTimeMs, totalMs]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const bySha = useMemo(() => {
    const map = new Map<string, CatalogSound>();
    for (const item of lib?.catalog ?? []) {
      if (item.asset_id) map.set(item.asset_id, item);
    }
    return map;
  }, [lib]);

  const categories = useMemo(() => {
    const present = [...new Set((lib?.catalog ?? []).map((c) => c.category))];
    return [
      ...CATEGORY_ORDER.filter((c) => present.includes(c)),
      ...present.filter((c) => !CATEGORY_ORDER.includes(c)),
    ];
  }, [lib]);

  const filteredCatalog = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (lib?.catalog ?? []).filter(
      (item) =>
        (!category || item.category === category) &&
        (!q || [item.id, item.name, item.use, item.category].join(' ').toLowerCase().includes(q)),
    );
  }, [lib, category, search]);

  if (!open) return null;

  const refreshState = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['library-state', workflow.session, workflow.variant] }),
      queryClient.invalidateQueries({ queryKey: ['workflow-state', workflow.session, workflow.variant] }),
    ]);
  };

  async function audition(item: CatalogSound) {
    setError('');
    if (playingId === item.id && audioRef.current) {
      audioRef.current.pause();
      setPlayingId(null);
      return;
    }
    const cachedUrl = blobCacheRef.current.get(item.id);
    if (cachedUrl && audioRef.current) {
      audioRef.current.src = cachedUrl;
      audioRef.current.currentTime = 0;
      try {
        await audioRef.current.play();
        setPlayingId(item.id);
      } catch {
        setPlayingId(null);
      }
      return;
    }
    const tok = ++tokenRef.current;
    setLoadingSoundId(item.id);
    try {
      const res = await fetch('/api/library/audition-brand-sound', {
        method: 'POST',
        headers: { 'X-Pausio-Client': 'studio', 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session: workflow.session,
          variant: workflow.variant,
          start_ms: 0,
          sound_id: item.id,
        }),
      });
      if (!res.ok) throw new Error('Audio non disponibile. Sincronizza da Suoni.');
      const url = URL.createObjectURL(await res.blob());
      if (tok !== tokenRef.current) {
        URL.revokeObjectURL(url);
        return;
      }
      blobCacheRef.current.set(item.id, url);
      if (audioRef.current) {
        audioRef.current.src = url;
        audioRef.current.currentTime = 0;
        await audioRef.current.play();
        setPlayingId(item.id);
      }
    } catch (e) {
      if (tok === tokenRef.current) {
        setError(e instanceof Error ? e.message : 'Ascolto non riuscito.');
        setPlayingId(null);
      }
    } finally {
      if (tok === tokenRef.current) setLoadingSoundId(null);
    }
  }

  async function addBrandSound(item: CatalogSound) {
    if (!item.cached || !item.asset_id || !item.asset_filename) {
      setError('Suono non sincronizzato localmente.');
      return;
    }
    if (clips.length >= 16) {
      setError('Limite raggiunto: massimo 16 clip sonore per montaggio.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const bus: 'music' | 'riser' | 'sfx' =
        item.role === 'music' ? 'music' : item.role === 'riser' ? 'riser' : 'sfx';
      const rawStart = bus === 'music' && insertStartMs === 0 ? 0 : Math.round(insertStartMs);
      const start_ms = Math.min(Math.max(0, rawStart), Math.max(0, totalMs - 1));
      const maxRemaining = Math.max(1, totalMs - start_ms);
      const duration_ms = Math.max(1, Math.min(item.duration_ms, maxRemaining));
      const fade_in_ms = bus === 'music' ? Math.min(250, Math.floor(duration_ms / 4)) : 0;
      const fade_out_ms = bus === 'music' ? Math.min(600, Math.floor(duration_ms / 3)) : 0;
      const gain_db = bus === 'music' ? -20 : bus === 'riser' ? -15 : -10;
      const safeCode = item.id.toLowerCase().replace(/[^a-z0-9_-]/g, '');
      const id = `snd-${safeCode}-${Date.now().toString(36).slice(-5)}`;
      await sendProjectCommand(workflow.session, workflow.variant, project.revision, 'audio.add', {
        clip: {
          id,
          asset_sha256: item.asset_id,
          filename: item.asset_filename,
          start_ms,
          duration_ms,
          gain_db,
          bus,
          source_start_ms: 0,
          fade_in_ms,
          fade_out_ms,
        },
      });
      await refreshState();
      setPickerOpen(false);
      onChanged(`Aggiunto ${item.id} · ${item.name} a ${formatMs(start_ms)}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Inserimento suono non riuscito.');
    } finally {
      setBusy(false);
    }
  }

  function startEdit(clip: AudioClipPlacement) {
    if (editingId === clip.id) {
      setEditingId(null);
      setEditDraft(null);
      return;
    }
    setEditingId(clip.id);
    setEditDraft({
      start_ms: clip.start_ms,
      source_start_ms: clip.source_start_ms ?? 0,
      duration_ms: clip.duration_ms,
      fade_in_ms: clip.fade_in_ms ?? 0,
      fade_out_ms: clip.fade_out_ms ?? 0,
      gain_db: clip.gain_db,
      bus: normalizeBus(clip.bus),
    });
    setError('');
  }

  async function saveEdit(clip: AudioClipPlacement) {
    if (!editDraft) return;
    const start_ms = Math.max(0, Math.round(editDraft.start_ms));
    const source_start_ms = Math.max(0, Math.round(editDraft.source_start_ms));
    const duration_ms = Math.max(1, Math.round(editDraft.duration_ms));
    const fade_in_ms = Math.max(0, Math.round(editDraft.fade_in_ms));
    const fade_out_ms = Math.max(0, Math.round(editDraft.fade_out_ms));
    const gain_db = Math.min(12, Math.max(-36, Math.round(editDraft.gain_db)));

    if (start_ms >= totalMs) {
      setError(`L'ingresso deve essere inferiore a ${totalMs} ms.`);
      return;
    }
    if (start_ms + duration_ms > totalMs) {
      setError(`La clip supera la fine del montaggio (${totalMs} ms). Riduci la durata.`);
      return;
    }
    if (fade_in_ms + fade_out_ms > duration_ms) {
      setError('La somma di fade in e fade out non può superare la durata della clip.');
      return;
    }

    setBusy(true);
    setError('');
    try {
      await sendProjectCommand(
        workflow.session,
        workflow.variant,
        project.revision,
        'audio.update',
        {
          clip_id: clip.id,
          start_ms,
          source_start_ms,
          duration_ms,
          fade_in_ms,
          fade_out_ms,
          gain_db,
          bus: editDraft.bus,
        },
      );
      await refreshState();
      setEditingId(null);
      setEditDraft(null);
      onChanged('Clip sonora aggiornata sulla timeline.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Aggiornamento clip non riuscito.');
    } finally {
      setBusy(false);
    }
  }

  async function toggleMute(clip: AudioClipPlacement) {
    setBusy(true);
    setError('');
    try {
      await sendProjectCommand(
        workflow.session,
        workflow.variant,
        project.revision,
        'audio.clip.mix',
        {
          clip_id: clip.id,
          gain_db: clip.gain_db,
          muted: !clip.muted,
        },
      );
      await refreshState();
      onChanged(clip.muted ? 'Clip sonora riattivata.' : 'Clip sonora silenziata.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Operazione non riuscita.');
    } finally {
      setBusy(false);
    }
  }

  async function removeClip(clip: AudioClipPlacement) {
    setBusy(true);
    setError('');
    try {
      await sendProjectCommand(
        workflow.session,
        workflow.variant,
        project.revision,
        'audio.remove',
        { clip_id: clip.id },
      );
      await refreshState();
      if (editingId === clip.id) {
        setEditingId(null);
        setEditDraft(null);
      }
      onChanged('Clip sonora rimossa dalla timeline.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Rimozione non riuscita.');
    } finally {
      setBusy(false);
    }
  }

  const playheadPct = Math.min(100, Math.max(0, (playerTimeMs / totalMs) * 100));

  return (
    <div
      className="wf-drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Suoni e mix sulla timeline"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="wf-drawer qcd-drawer std-drawer">
        <div className="wf-drawer-header">
          <div>
            <p className="wf-eyebrow">Fase 4 · Suoni e mix</p>
            <h2 className="wf-card-title" style={{ margin: 0 }}>
              Clip sonore sulla timeline
            </h2>
            <p className="wf-muted" style={{ margin: '2px 0 0', fontSize: '12px' }}>
              <span className="tabular">{clips.length}/16 clip</span> ·{' '}
              <span className="mono">{formatMs(totalMs)}</span> · rev{' '}
              <span className="mono">{project.revision}</span> · stessi comandi v11 di MCP
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
            <button
              type="button"
              className={`btn btn-sm ${pickerOpen ? 'btn-outline' : 'btn-primary'}`}
              disabled={busy || clips.length >= 16}
              onClick={() => setPickerOpen((prev) => !prev)}
            >
              {pickerOpen ? 'Chiudi catalogo' : '+ Aggiungi suono'}
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={onClose}>
              Chiudi
            </button>
          </div>
        </div>

        <audio
          ref={audioRef}
          hidden
          onEnded={() => setPlayingId(null)}
          onPause={() => setPlayingId(null)}
        />

        <div className="wf-drawer-body std-body">
          {error && (
            <div className="wf-banner wf-banner-warn wf-banner-compact" role="alert">
              <span className="wf-banner-text">{error}</span>
            </div>
          )}

          {/* Proportional visual timeline strip */}
          <section className="std-timeline-card" aria-label="Panoramica timeline audio">
            <div className="std-timeline-head">
              <span>0:00</span>
              <span className="wf-muted">Cursore player: {formatMs(playerTimeMs)}</span>
              <span>{formatMs(totalMs)}</span>
            </div>
            <div className="std-timeline-track">
              <div
                className="std-playhead"
                style={{ left: `${playheadPct}%` }}
                title={`Cursore a ${formatMs(playerTimeMs)}`}
              />
              {clips.map((clip) => {
                const leftPct = Math.min(98, (clip.start_ms / totalMs) * 100);
                const widthPct = Math.max(1.5, Math.min(100 - leftPct, (clip.duration_ms / totalMs) * 100));
                const bus = normalizeBus(clip.bus);
                const info = bySha.get(clip.asset_sha256);
                const label = info ? `${info.id} ${info.name}` : clip.filename;
                return (
                  <button
                    key={clip.id}
                    type="button"
                    className={`std-bar std-bar-${bus}${editingId === clip.id ? ' is-selected' : ''}${clip.muted ? ' is-muted' : ''}`}
                    style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                    title={`${label} · ${formatMs(clip.start_ms)}–${formatMs(clip.start_ms + clip.duration_ms)}`}
                    onClick={() => startEdit(clip)}
                  />
                );
              })}
            </div>
          </section>

          {/* Collapsible quick-add catalog picker */}
          {pickerOpen && (
            <section className="std-picker" aria-label="Aggiungi suono dal catalogo">
              <div className="std-picker-top">
                <label className="std-inline-ms">
                  <span>Ingresso (ms)</span>
                  <input
                    type="number"
                    min={0}
                    max={Math.max(0, totalMs - 1)}
                    value={insertStartMs}
                    onChange={(e) => setInsertStartMs(Number(e.target.value))}
                  />
                </label>
                <button
                  type="button"
                  className="btn btn-outline btn-sm"
                  onClick={() =>
                    setInsertStartMs(Math.min(Math.max(0, Math.round(playerTimeMs)), Math.max(0, totalMs - 1)))
                  }
                >
                  Al cursore ({formatMs(playerTimeMs)})
                </button>
                <input
                  type="search"
                  className="std-picker-search"
                  aria-label="Cerca suono da inserire"
                  placeholder="Cerca codice, nome o uso…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>

              <div className="std-cat-row" role="group" aria-label="Categorie">
                <button
                  type="button"
                  className={`sp-cat-pill${category === '' ? ' is-active' : ''}`}
                  onClick={() => setCategory('')}
                >
                  Tutte
                </button>
                {categories.map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    className={`sp-cat-pill${category === cat ? ' is-active' : ''}`}
                    onClick={() => setCategory(category === cat ? '' : cat)}
                  >
                    {cat}
                  </button>
                ))}
              </div>

              <div className="std-picker-list">
                {filteredCatalog.slice(0, 32).map((item) => {
                  const isPlaying = playingId === item.id;
                  return (
                    <div key={item.id} className="std-picker-row">
                      <button
                        type="button"
                        className={`sp-play-btn${isPlaying ? ' is-playing' : ''}`}
                        aria-label={`${isPlaying ? 'Ferma' : 'Ascolta'} ${item.id}`}
                        disabled={!item.cached || loadingSoundId === item.id}
                        onClick={() => void audition(item)}
                      >
                        {isPlaying ? <StopIcon /> : <PlayIcon />}
                      </button>
                      <div className="std-picker-info">
                        <div className="sp-sound-card-name-row">
                          <span className="sp-id">{item.id}</span>
                          <span className="sp-row-name">{item.name}</span>
                          <span className="sp-dur">{formatMs(item.duration_ms)}</span>
                        </div>
                        <span className="sp-row-desc">{item.use}</span>
                      </div>
                      <button
                        type="button"
                        className="btn btn-outline btn-sm"
                        disabled={busy || !item.cached}
                        onClick={() => void addBrandSound(item)}
                      >
                        Inserisci
                      </button>
                    </div>
                  );
                })}
                {filteredCatalog.length === 0 && (
                  <p className="sp-card-hint" style={{ padding: '8px' }}>
                    Nessun suono trovato.
                  </p>
                )}
              </div>
            </section>
          )}

          {/* Placed clips list */}
          <section className="std-clips" aria-label="Clip sonore posizionate">
            {clips.length === 0 ? (
              <div className="sp-empty">
                <p>Nessuna clip sonora sulla bozza attuale.</p>
                <p className="sp-card-hint">
                  Aggiungi un suono qui con «+ Aggiungi suono», oppure calcola la regia automatica
                  dalla sezione Suoni / MCP.
                </p>
              </div>
            ) : (
              clips.map((clip) => {
                const info = bySha.get(clip.asset_sha256);
                const bus = normalizeBus(clip.bus);
                const isEditing = editingId === clip.id && editDraft !== null;
                const maxSourceDur = info?.duration_ms ?? 180000;
                return (
                  <article
                    key={clip.id}
                    className={`std-clip-card${isEditing ? ' is-editing' : ''}${clip.muted ? ' is-muted' : ''}`}
                  >
                    <div className="std-clip-head">
                      <div className="std-clip-meta">
                        <span className={`pill std-bus-${bus}`}>{BUS_LABELS[bus] ?? bus}</span>
                        {info ? (
                          <>
                            <span className="sp-id">{info.id}</span>
                            <strong>{info.name}</strong>
                          </>
                        ) : (
                          <strong className="mono">{clip.filename}</strong>
                        )}
                        <span className="mono std-clip-range">
                          {formatMs(clip.start_ms)} → {formatMs(clip.start_ms + clip.duration_ms)}
                        </span>
                        <span className="sp-dur">
                          {clip.gain_db > 0 ? `+${clip.gain_db}` : clip.gain_db} dB
                        </span>
                        {clip.muted && <span className="pill pill-muted">Muto</span>}
                      </div>

                      <div className="std-clip-actions">
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          disabled={busy}
                          onClick={() => void toggleMute(clip)}
                        >
                          {clip.muted ? 'Attiva' : 'Muto'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          disabled={busy}
                          onClick={() => startEdit(clip)}
                        >
                          {isEditing ? 'Chiudi' : 'Taglia / Adatta'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          disabled={busy}
                          onClick={() => void removeClip(clip)}
                        >
                          Rimuovi
                        </button>
                      </div>
                    </div>

                    {isEditing && editDraft && (
                      <div className="std-trim-form">
                        <div className="sound-grid">
                          <label>
                            Ingresso in uscita (ms)
                            <div className="std-field-with-btn">
                              <input
                                type="number"
                                min={0}
                                max={Math.max(0, totalMs - 1)}
                                value={editDraft.start_ms}
                                onChange={(e) =>
                                  setEditDraft({ ...editDraft, start_ms: Number(e.target.value) })
                                }
                              />
                              <button
                                type="button"
                                className="btn btn-outline btn-sm"
                                title="Imposta al cursore del player"
                                onClick={() =>
                                  setEditDraft({
                                    ...editDraft,
                                    start_ms: Math.min(
                                      Math.max(0, Math.round(playerTimeMs)),
                                      Math.max(0, totalMs - 1),
                                    ),
                                  })
                                }
                              >
                                Cursore
                              </button>
                            </div>
                          </label>

                          <label>
                            Inizio nel file (ms)
                            <input
                              type="number"
                              min={0}
                              max={Math.max(0, maxSourceDur - 1)}
                              value={editDraft.source_start_ms}
                              onChange={(e) =>
                                setEditDraft({
                                  ...editDraft,
                                  source_start_ms: Number(e.target.value),
                                })
                              }
                            />
                          </label>

                          <label>
                            Durata tagliata (ms)
                            <div className="std-field-with-btn">
                              <input
                                type="number"
                                min={1}
                                max={Math.max(1, totalMs - editDraft.start_ms)}
                                value={editDraft.duration_ms}
                                onChange={(e) =>
                                  setEditDraft({
                                    ...editDraft,
                                    duration_ms: Number(e.target.value),
                                  })
                                }
                              />
                              <button
                                type="button"
                                className="btn btn-outline btn-sm"
                                title="Adatta fino alla fine del montaggio"
                                onClick={() =>
                                  setEditDraft({
                                    ...editDraft,
                                    duration_ms: Math.max(
                                      1,
                                      Math.min(
                                        maxSourceDur - editDraft.source_start_ms,
                                        totalMs - editDraft.start_ms,
                                      ),
                                    ),
                                  })
                                }
                              >
                                Fine video
                              </button>
                            </div>
                          </label>

                          <label>
                            Fade in (ms)
                            <input
                              type="number"
                              min={0}
                              max={editDraft.duration_ms}
                              value={editDraft.fade_in_ms}
                              onChange={(e) =>
                                setEditDraft({
                                  ...editDraft,
                                  fade_in_ms: Number(e.target.value),
                                })
                              }
                            />
                          </label>

                          <label>
                            Fade out (ms)
                            <input
                              type="number"
                              min={0}
                              max={editDraft.duration_ms}
                              value={editDraft.fade_out_ms}
                              onChange={(e) =>
                                setEditDraft({
                                  ...editDraft,
                                  fade_out_ms: Number(e.target.value),
                                })
                              }
                            />
                          </label>

                          <label>
                            Bus
                            <select
                              value={editDraft.bus}
                              onChange={(e) =>
                                setEditDraft({
                                  ...editDraft,
                                  bus: e.target.value as ClipDraft['bus'],
                                })
                              }
                            >
                              <option value="music">Musica</option>
                              <option value="riser">Riser</option>
                              <option value="sfx">SFX</option>
                              <option value="voiceover">Voiceover</option>
                            </select>
                          </label>

                          <label>
                            Volume · {editDraft.gain_db} dB
                            <input
                              type="range"
                              min={-36}
                              max={12}
                              value={editDraft.gain_db}
                              onChange={(e) =>
                                setEditDraft({ ...editDraft, gain_db: Number(e.target.value) })
                              }
                            />
                          </label>
                        </div>

                        <div className="std-trim-footer">
                          <div className="std-fade-presets">
                            <span className="sp-card-hint">Fade rapidi:</span>
                            {[0, 150, 500].map((ms) => (
                              <button
                                key={ms}
                                type="button"
                                className="btn btn-outline btn-sm"
                                onClick={() => {
                                  const capped = Math.min(ms, Math.floor(editDraft.duration_ms / 2));
                                  setEditDraft({
                                    ...editDraft,
                                    fade_in_ms: capped,
                                    fade_out_ms: capped,
                                  });
                                }}
                              >
                                {ms} ms
                              </button>
                            ))}
                          </div>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={busy}
                            onClick={() => void saveEdit(clip)}
                          >
                            Applica taglio
                          </button>
                        </div>
                      </div>
                    )}
                  </article>
                );
              })
            )}
          </section>

          {/* Collapsible Audio QC right inside Phase 4 drawer */}
          {lib && (
            <section className="sp-disclosure" aria-label="Verifica qualità audio">
              <button
                type="button"
                className="sp-disclosure-btn"
                aria-expanded={qaOpen}
                onClick={() => setQaOpen((prev) => !prev)}
              >
                <strong>Controllo qualità audio</strong>
                <span className="sp-disclosure-meta">
                  <span className="pill pill-muted">LUFS · picchi · sovrapposizioni</span>
                </span>
              </button>
              {qaOpen && (
                <div className="sp-disclosure-body">
                  <SoundQuality
                    key={[workflow.session, workflow.variant, project.revision, lib.version].join('/')}
                    scope={{
                      session: workflow.session,
                      variant: workflow.variant,
                      revision: project.revision,
                      version: lib.version,
                    }}
                    disabledReason={
                      lib.sync.status === 'running'
                        ? 'Attendi la sincronizzazione dei suoni.'
                        : ''
                    }
                  />
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
