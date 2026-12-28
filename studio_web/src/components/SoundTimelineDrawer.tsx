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
  onSeekPlayer?: (ms: number) => void;
  onChanged: (text: string) => void;
}

type BusKey = 'music' | 'riser' | 'sfx' | 'voiceover';
type LaneKey = 'voiceover' | 'music' | 'riser' | 'sfx';

const BUS_LABELS: Record<string, string> = {
  music: 'Musica',
  riser: 'Riser',
  sfx: 'SFX',
  fx: 'SFX',
  voiceover: 'Voce',
};

const BASE_AUDIO_LANES: Array<{ key: LaneKey; label: string }> = [
  { key: 'music', label: 'Musica' },
  { key: 'riser', label: 'Riser' },
  { key: 'sfx', label: 'SFX' },
];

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
  bus: BusKey;
};

type DragPreview = {
  clipId: string;
  mode: 'move' | 'resize-l' | 'resize-r';
  start_ms: number;
  source_start_ms: number;
  duration_ms: number;
  snapMs: number | null;
};

function normalizeBus(bus?: string): BusKey {
  if (bus === 'music' || bus === 'riser' || bus === 'voiceover') return bus;
  return 'sfx';
}

function laneForBus(bus?: string): LaneKey {
  const b = normalizeBus(bus);
  if (b === 'voiceover') return 'voiceover';
  if (b === 'music') return 'music';
  if (b === 'riser') return 'riser';
  return 'sfx';
}

const themes: Record<string, string> = {
  '15f7c36196eaca95009e221d5b8ced5170c3f692d9e8de3bc8aa8eab423b5e5d': 'Forward Thinking',
  '25e201d7a41b6cf3435e532c8854554e39e06d6255a0430c9042ce40bed9963a': 'Human Intelligence',
  'f5a112fe0670b3cb091839e6c0993cd977ebdcfd3968e1a2d21d60b89cc60dad': 'Strategic Vision',
};

function formatClipLabel(clip: AudioClipPlacement, info?: CatalogSound): string {
  if (info) return `${info.id} · ${info.name}`;
  const raw = clip.filename || clip.id;
  if (/^[0-9a-f]{20,}(\.[a-z0-9]+)?$/i.test(raw)) {
    const busName = BUS_LABELS[normalizeBus(clip.bus)] ?? 'Audio';
    return `${busName} · ${formatMs(clip.start_ms)}`;
  }
  return raw;
}

function busForRole(role: string): LaneKey {
  if (role === 'music') return 'music';
  if (role === 'riser') return 'riser';
  return 'sfx';
}

function formatTick(ms: number): string {
  const totalSec = Math.round(ms / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = String(totalSec % 60).padStart(2, '0');
  return `${mins}:${secs}`;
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
  onSeekPlayer,
  onChanged,
}: SoundTimelineDrawerProps) {
  const queryClient = useQueryClient();
  const [lib, setLib] = useState<SoundLibResponse | null>(null);
  const [saving, setBusy] = useState(false);
  const busy = saving || project.approved;
  const [error, setError] = useState('');
  const [pickerOpen, setPickerOpen] = useState(false);
  const [qaOpen, setQaOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [cursorMs, setCursorMs] = useState(0);
  const [zoom, setZoom] = useState<1 | 2 | 4>(1);
  const [snapEnabled, setSnapEnabled] = useState(true);
  const [hoverSound, setHoverSound] = useState<CatalogSound | null>(null);
  const [selectedId, setEditingId] = useState<string | null>(null);
  const [showEmpty, setShowEmpty] = useState(false);
  const [pending, setPending] = useState<{ scope: string; value: ClipDraft } | null>(null);
  const [dragPreview, setDragPreview] = useState<DragPreview | null>(null);

  const canvasRef = useRef<HTMLDivElement | null>(null);
  const dragMovedRef = useRef(false);
  const cancelDrag = useRef<(() => void) | null>(null);
  useEffect(() => () => cancelDrag.current?.(),
    [open, workflow.session, workflow.variant, project.revision, project.approved]);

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

  const selected = clips.find((clip) => clip.id === selectedId) ?? clips[0];
  const editingId = selected?.id ?? null;
  const saved = useMemo<ClipDraft | null>(() => selected && !project.approved ? {
    start_ms: selected.start_ms,
    source_start_ms: selected.source_start_ms ?? 0,
    duration_ms: selected.duration_ms,
    fade_in_ms: selected.fade_in_ms ?? 0,
    fade_out_ms: selected.fade_out_ms ?? 0,
    gain_db: selected.gain_db,
    bus: normalizeBus(selected.bus),
  } : null, [selected, project.approved]);
  // An incoming revision must never inherit local fields from a different placement.
  const scope = JSON.stringify([workflow.session, workflow.variant, project.revision, editingId]);
  const draft = pending?.scope === scope ? pending.value : null;
  const setEditDraft = (value: ClipDraft | null) => setPending(value ? { scope, value } : null);
  const editDraft = saved && (draft ?? saved);
  const dirty = !!draft && !!saved && JSON.stringify(draft) !== JSON.stringify(saved);
  const visibleLanes = useMemo(() => {
    const lanes = [{ key: 'voiceover' as LaneKey, label: 'Voce' }, ...BASE_AUDIO_LANES];
    return lanes.filter(({ key }) => showEmpty || (pickerOpen && key !== 'voiceover') ||
      clips.some((clip) => laneForBus(clip.bus) === key));
  }, [clips, showEmpty, pickerOpen]);

  useEffect(() => {
    setEditingId(null);
    setEditDraft(null);
    setPickerOpen(false);
  }, [open, workflow.session, workflow.variant]);

  function requestClose() {
    if (!saving && (!dirty || window.confirm('Chiudere e scartare le modifiche alla clip?'))) onClose();
  }

  // Video reference segments on the output clock
  const videoSpans = useMemo(() => {
    let acc = 0;
    return project.clips.map((c, idx) => {
      const start = typeof c.output_start_ms === 'number' ? c.output_start_ms : acc;
      const rawDur = Math.max(1, c.end_ms - c.start_ms);
      const speed = c.speed_pct && c.speed_pct > 0 ? c.speed_pct / 100 : 1;
      const end =
        typeof c.output_end_ms === 'number'
          ? c.output_end_ms
          : start + Math.round(rawDur / speed);
      acc = end;
      return { index: idx + 1, start_ms: start, end_ms: end, dur_ms: Math.max(1, end - start) };
    });
  }, [project.clips]);

  // Magnetic snap points: 0, all video cut boundaries, montage end, and current playhead
  const snapPoints = useMemo(() => {
    const pts = new Set<number>([0, totalMs, cursorMs]);
    for (const seg of videoSpans) {
      pts.add(seg.start_ms);
      pts.add(seg.end_ms);
    }
    return [...pts].sort((a, b) => a - b);
  }, [videoSpans, totalMs, cursorMs]);

  const snapValue = (rawMs: number, skipSnap: boolean): { value: number; snapped: number | null } => {
    const clamped = Math.min(totalMs, Math.max(0, Math.round(rawMs)));
    if (!snapEnabled || skipSnap) return { value: clamped, snapped: null };
    const threshold = Math.max(120, Math.round(totalMs / (zoom * 140)));
    let best: number | null = null;
    let bestDist = threshold + 1;
    for (const pt of snapPoints) {
      const d = Math.abs(pt - clamped);
      if (d <= threshold && d < bestDist) {
        best = pt;
        bestDist = d;
      }
    }
    return best !== null ? { value: best, snapped: best } : { value: clamped, snapped: null };
  };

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
    setCursorMs(Math.min(Math.max(0, Math.round(playerTimeMs)), Math.max(0, totalMs - 1)));
  }, [playerTimeMs, totalMs, open]);

  useEffect(() => {
    if (!open) {
      clearAudio();
      setDragPreview(null);
      return;
    }
    setError('');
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
  }, [open, workflow.session, workflow.variant, project.revision]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') requestClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose, saving, dirty]);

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

  const rulerTicks = useMemo(() => {
    const targetTicks = Math.max(5, Math.min(24, 6 * zoom));
    const rawStepSec = totalMs / 1000 / targetTicks;
    const niceSteps = [1, 2, 5, 10, 15, 30, 60];
    const stepSec = niceSteps.find((s) => s >= rawStepSec) ?? 60;
    const ticks: number[] = [];
    for (let ms = 0; ms <= totalMs; ms += stepSec * 1000) {
      ticks.push(ms);
    }
    return ticks;
  }, [totalMs, zoom]);

  if (!open) return null;

  const setPlayhead = (ms: number) => {
    const clamped = Math.min(Math.max(0, Math.round(ms)), Math.max(0, totalMs - 1));
    setCursorMs(clamped);
    onSeekPlayer?.(clamped);
  };

  const msFromClientX = (clientX: number): number => {
    const el = canvasRef.current;
    if (!el) return cursorMs;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return cursorMs;
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    return Math.round(ratio * totalMs);
  };

  const handleRulerPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const { value } = snapValue(msFromClientX(e.clientX), e.altKey);
    setPlayhead(value);
  };

  const handleRulerPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
    const { value } = snapValue(msFromClientX(e.clientX), e.altKey);
    setPlayhead(value);
  };

  const handleLaneClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (e.target !== e.currentTarget) return;
    const { value } = snapValue(msFromClientX(e.clientX), e.altKey);
    setPlayhead(value);
  };

  const refreshState = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['library-state', workflow.session, workflow.variant] }),
      queryClient.invalidateQueries({ queryKey: ['workflow-state', workflow.session, workflow.variant] }),
    ]);
  };

  async function commitDirectUpdate(
    clip: AudioClipPlacement,
    next: { start_ms: number; source_start_ms: number; duration_ms: number },
  ) {
    const start_ms = Math.min(Math.max(0, Math.round(next.start_ms)), Math.max(0, totalMs - 1));
    const source_start_ms = Math.max(0, Math.round(next.source_start_ms));
    const duration_ms = Math.max(
      50,
      Math.min(Math.round(next.duration_ms), Math.max(1, totalMs - start_ms)),
    );
    const fade_in_ms = Math.min(clip.fade_in_ms ?? 0, duration_ms);
    const fade_out_ms = Math.min(clip.fade_out_ms ?? 0, Math.max(0, duration_ms - fade_in_ms));
    if (
      start_ms === clip.start_ms &&
      source_start_ms === (clip.source_start_ms ?? 0) &&
      duration_ms === clip.duration_ms
    ) {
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
          gain_db: clip.gain_db,
          bus: normalizeBus(clip.bus),
        },
      );
      await refreshState();
      setEditingId(clip.id);
      setEditDraft(null);
      onChanged(`Clip aggiornata (${formatMs(start_ms)} → ${formatMs(start_ms + duration_ms)}).`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Spostamento non riuscito.');
    } finally {
      setBusy(false);
    }
  }

  const startClipPointerDrag = (
    e: React.PointerEvent,
    clip: AudioClipPlacement,
    mode: 'move' | 'resize-l' | 'resize-r',
  ) => {
    if (e.button !== 0 || saving || cancelDrag.current) return;
    if (project.approved || dirty) {
      e.stopPropagation();
      startEdit(clip);
      return;
    }
    e.stopPropagation();
    const el = canvasRef.current;
    if (!el) return;
    const width = el.getBoundingClientRect().width;
    if (width <= 0) return;

    const pointerId = e.pointerId;
    const originX = e.clientX;
    const initStart = clip.start_ms;
    const initSource = clip.source_start_ms ?? 0;
    const initDur = clip.duration_ms;
    const info = bySha.get(clip.asset_sha256);
    const maxSourceDur = info?.duration_ms ?? 180000;
    dragMovedRef.current = false;

    let latest: DragPreview = {
      clipId: clip.id,
      mode,
      start_ms: initStart,
      source_start_ms: initSource,
      duration_ms: initDur,
      snapMs: null,
    };

    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const dx = ev.clientX - originX;
      if (!dragMovedRef.current && Math.abs(dx) < 3) return;
      dragMovedRef.current = true;
      const deltaMs = Math.round((dx / width) * totalMs);

      if (mode === 'move') {
        const rawStart = Math.min(Math.max(0, initStart + deltaMs), Math.max(0, totalMs - initDur));
        const { value, snapped } = snapValue(rawStart, ev.altKey);
        const clampedStart = Math.min(value, Math.max(0, totalMs - initDur));
        latest = {
          clipId: clip.id,
          mode,
          start_ms: clampedStart,
          source_start_ms: initSource,
          duration_ms: initDur,
          snapMs: snapped,
        };
      } else if (mode === 'resize-r') {
        const rawEnd = initStart + initDur + deltaMs;
        const { value, snapped } = snapValue(rawEnd, ev.altKey);
        const maxDur = Math.min(maxSourceDur - initSource, totalMs - initStart);
        const nextDur = Math.max(50, Math.min(maxDur, value - initStart));
        latest = {
          clipId: clip.id,
          mode,
          start_ms: initStart,
          source_start_ms: initSource,
          duration_ms: nextDur,
          snapMs: snapped,
        };
      } else {
        const rawStart = initStart + deltaMs;
        const { value, snapped } = snapValue(rawStart, ev.altKey);
        const minStart = Math.max(0, initStart - initSource);
        const maxStart = initStart + initDur - 50;
        const nextStart = Math.max(minStart, Math.min(maxStart, value));
        const shift = nextStart - initStart;
        latest = {
          clipId: clip.id,
          mode,
          start_ms: nextStart,
          source_start_ms: Math.max(0, initSource + shift),
          duration_ms: Math.max(50, initDur - shift),
          snapMs: snapped,
        };
      }
      setDragPreview(latest);
    };

    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      cancelDrag.current?.();
      if (ev.type === 'pointercancel') {
        dragMovedRef.current = false;
        return;
      }
      if (dragMovedRef.current) {
        void commitDirectUpdate(clip, latest);
      } else if (mode === 'move') {
        startEdit(clip);
      }
    };

    const cleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      window.removeEventListener('blur', cleanup);
      cancelDrag.current = null;
      setDragPreview(null);
    };
    cancelDrag.current = cleanup;
    window.addEventListener('blur', cleanup);
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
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
      const bus = busForRole(item.role);
      const start_ms = Math.min(Math.max(0, Math.round(cursorMs)), Math.max(0, totalMs - 1));
      const maxRemaining = Math.max(1, totalMs - start_ms);
      const duration_ms = Math.max(1, Math.min(item.duration_ms, maxRemaining));
      const fade_in_ms = bus === 'music' ? Math.min(250, Math.floor(duration_ms / 4)) : 0;
      const fade_out_ms = bus === 'music' ? Math.min(600, Math.floor(duration_ms / 3)) : 0;
      const gain_db = bus === 'music' ? -20 : bus === 'riser' ? -15 : -10;
      // audio.add expects a 32-character lowercase hexadecimal placement ID.
      const id = Array.from(crypto.getRandomValues(new Uint8Array(16)),
        (byte) => byte.toString(16).padStart(2, '0')).join('');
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
      clearAudio();
      setHoverSound(null);
      setEditingId(id);
      setEditDraft(null);
      setPickerOpen(false);
      onChanged(`Aggiunto ${item.id} · ${item.name} a ${formatMs(start_ms)}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Inserimento suono non riuscito.');
    } finally {
      setBusy(false);
    }
  }

  function startEdit(clip: AudioClipPlacement) {
    if (clip.id === editingId) return true;
    if (saving || (dirty && !window.confirm('Scartare le modifiche alla clip corrente?'))) return false;
    setEditingId(clip.id);
    setEditDraft(null);
    setError('');
    return true;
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
          ...(clip.outro_music && editDraft.bus !== 'music' ? { outro_music: false } : {}),
        },
      );
      await refreshState();
      setEditingId(clip.id);
      setEditDraft(null);
      onChanged('Clip sonora aggiornata sulla timeline.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Aggiornamento clip non riuscito.');
    } finally {
      setBusy(false);
    }
  }

  async function toggleOutro(clip: AudioClipPlacement) {
    setBusy(true);
    setError('');
    try {
      await sendProjectCommand(workflow.session, workflow.variant, project.revision, 'audio.update', {
        clip_id: clip.id, start_ms: clip.start_ms, duration_ms: clip.duration_ms,
        gain_db: clip.gain_db, outro_music: !clip.outro_music,
      });
      await refreshState();
      onChanged('Musica aggiornata. Rigenera l’anteprima completa.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Errore durante la scelta del tema.');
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

  const playheadPct = Math.min(100, Math.max(0, (cursorMs / totalMs) * 100));
  const ghostItem = pickerOpen ? hoverSound ?? filteredCatalog[0] ?? null : null;
  const ghostLane = ghostItem ? busForRole(ghostItem.role) : null;
  const ghostDurMs = ghostItem ? Math.min(ghostItem.duration_ms, Math.max(1, totalMs - cursorMs)) : 0;

  return (
    <div
      className="wf-drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Suoni e mix sulla timeline"
      onClick={(e) => {
        if (e.target === e.currentTarget) requestClose();
      }}
    >
      <div className="wf-drawer std-drawer">
        <div className="wf-drawer-head">
          <div>
            <p className="wf-eyebrow">Rifinitura audio</p>
            <h2 className="wf-card-title" style={{ margin: 0 }}>
              Suoni e mix
            </h2>
            <p className="wf-muted" style={{ margin: '2px 0 0', fontSize: '12px' }}>
              <span className="tabular">{clips.length}/16 clip</span> ·{' '}
              <span className="mono">{formatMs(totalMs)}</span> · rev{' '}
              <span className="mono">{project.revision}</span>
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
            <button
              type="button"
              className={`btn btn-sm ${pickerOpen ? 'btn-outline' : 'btn-primary'}`}
              disabled={busy || dirty || clips.length >= 16}
              aria-expanded={pickerOpen}
              onClick={() => {
                if (pickerOpen) clearAudio();
                setPickerOpen(!pickerOpen);
              }}
            >
              {pickerOpen ? 'Chiudi catalogo' : '+ Aggiungi suono'}
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={requestClose} disabled={saving}>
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
          <div className="std-monitor" ref={(node) => {
            if (node) node.dispatchEvent(new CustomEvent('pausio-monitor', {
              bubbles: true,
              detail: {
                session: workflow.session, variant: workflow.variant, project, cursorMs,
                editingId, editDraft: dirty ? editDraft : null, setCursorMs, busy: saving,
                clips, bySha,
                onSelectClip: (id: string) => {
                  const clip = clips.find((item) => item.id === id);
                  return clip && startEdit(clip);
                },
              },
            }));
          }} />
          <div className="std-workbench">
          {error && (
            <div className="wf-banner wf-banner-warn wf-banner-compact" role="alert">
              <span className="wf-banner-text">{error}</span>
            </div>
          )}

          {/* Open-source style multi-track timeline: sticky headers + synced ruler + video reference + bus lanes */}
          <section className="std-mt-card" aria-label="Timeline multi-corsia">
            <div className="std-mt-bar">
              <span className="std-mt-cursor-readout mono">
                Cursore: <strong>{formatMs(cursorMs)}</strong>
              </span>
              <div className="std-mt-tools">
                <label className="std-snap-toggle">
                  <input type="checkbox" checked={showEmpty}
                    onChange={(e) => setShowEmpty(e.target.checked)} />
                  Mostra corsie vuote
                </label>
                <label className="std-snap-toggle">
                  <input
                    type="checkbox"
                    checked={snapEnabled}
                    onChange={(e) => setSnapEnabled(e.target.checked)}
                  />
                  <span>Snap tagli</span>
                </label>
                <div className="std-zoom-group" role="group" aria-label="Zoom timeline">
                  {([1, 2, 4] as const).map((z) => (
                    <button
                      key={z}
                      type="button"
                      className={`std-zoom-btn${zoom === z ? ' is-active' : ''}`}
                      aria-pressed={zoom === z}
                      onClick={() => setZoom(z)}
                    >
                      {z}×
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div className="std-mt-shell">
              {/* Fixed left track headers */}
              <div className="std-mt-headers" aria-hidden="true">
                <div className="std-mt-h std-mt-h-ruler">Tempo</div>
                <div className="std-mt-h std-mt-h-video">Video</div>
                {visibleLanes.map((lane) => (
                  <div key={lane.key} className={`std-mt-h std-mt-h-${lane.key}`}>
                    {lane.label}
                  </div>
                ))}
              </div>

              {/* Horizontally scrollable synchronized track canvas */}
              <div className="std-mt-scroll">
                <div
                  ref={canvasRef}
                  className="std-mt-canvas"
                  style={{ width: `${zoom * 100}%` }}
                >
                  {/* Global vertical playhead spanning ruler + all lanes */}
                  <div
                    className="std-mt-playhead"
                    style={{ left: `${playheadPct}%` }}
                    aria-hidden="true"
                  />

                  {/* Magnetic snap indicator while dragging */}
                  {dragPreview?.snapMs !== null && dragPreview !== null && (
                    <div
                      className="std-mt-snapline"
                      style={{ left: `${(dragPreview.snapMs / totalMs) * 100}%` }}
                      aria-hidden="true"
                    />
                  )}

                  {/* Clickable / scrubbable ruler */}
                  <div
                    className="std-mt-ruler"
                    role="slider"
                    aria-label="Posizione cursore sulla timeline"
                    aria-valuemin={0}
                    aria-valuemax={totalMs}
                    aria-valuenow={cursorMs}
                    tabIndex={0}
                    onPointerDown={handleRulerPointerDown}
                    onPointerMove={handleRulerPointerMove}
                  >
                    {rulerTicks.map((ms) => (
                      <span
                        key={ms}
                        className="std-mt-tick"
                        style={{ left: `${(ms / totalMs) * 100}%` }}
                      >
                        {formatTick(ms)}
                      </span>
                    ))}
                  </div>

                  {/* Read-only Video reference lane showing actual montage cuts */}
                  <div className="std-mt-lane std-mt-lane-video" onClick={handleLaneClick}>
                    {videoSpans.map((seg) => {
                      const leftPct = (seg.start_ms / totalMs) * 100;
                      const widthPct = Math.max(0.8, (seg.dur_ms / totalMs) * 100);
                      return (
                        <button
                          key={seg.index}
                          type="button"
                          className="std-mt-vclip"
                          style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                          title={`Clip #${seg.index} · ${formatMs(seg.start_ms)} → ${formatMs(seg.end_ms)} (clicca per posizionare il cursore)`}
                          onClick={(e) => {
                            e.stopPropagation();
                            setPlayhead(seg.start_ms);
                          }}
                        >
                          <span>#{seg.index}</span>
                          <small>{formatMs(seg.dur_ms)}</small>
                        </button>
                      );
                    })}
                  </div>

                  {/* Separate interactive audio lanes: Voce (if present), Musica, Riser, SFX */}
                  {visibleLanes.map((lane) => {
                    const laneClips = clips.filter((c) => laneForBus(c.bus) === lane.key);
                    const showGhost = ghostItem && ghostLane === lane.key;
                    return (
                      <div
                        key={lane.key}
                        className={`std-mt-lane std-mt-lane-${lane.key}`}
                        onClick={handleLaneClick}
                      >
                        {/* Ghost preview showing exact placement before inserting */}
                        {showGhost && (
                          <div
                            className={`std-mt-ghost std-mt-ghost-${lane.key}`}
                            style={{
                              left: `${(cursorMs / totalMs) * 100}%`,
                              width: `${Math.max(1.8, (ghostDurMs / totalMs) * 100)}%`,
                            }}
                            title={`Anteprima inserimento: ${ghostItem.id} · ${ghostItem.name} a ${formatMs(cursorMs)}`}
                          >
                            <span>+ {ghostItem.id}</span>
                          </div>
                        )}

                        {laneClips.map((clip) => {
                          const live = dragPreview?.clipId === clip.id ? dragPreview : null;
                          const s = live ? live.start_ms : clip.start_ms;
                          const d = live ? live.duration_ms : clip.duration_ms;
                          const leftPct = Math.min(99, (s / totalMs) * 100);
                          const widthPct = Math.max(2.2, Math.min(100 - leftPct, (d / totalMs) * 100));
                          const info = bySha.get(clip.asset_sha256);
                          const label = formatClipLabel(clip, info);
                          return (
                            <div
                              key={clip.id}
                              role="button"
                              aria-pressed={editingId === clip.id}
                              tabIndex={0}
                              className={`std-mt-clip std-mt-clip-${lane.key}${editingId === clip.id ? ' is-selected' : ''}${clip.muted ? ' is-muted' : ''}${live ? ' is-dragging' : ''}`}
                              style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                              title={`${label} · ${formatMs(s)} → ${formatMs(s + d)}`}
                              onPointerDown={(e) => startClipPointerDrag(e, clip, 'move')}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' || e.key === ' ') {
                                  e.preventDefault();
                                  startEdit(clip);
                                }
                              }}
                            >
                              <span
                                hidden={project.approved || dirty}
                                className="std-mt-handle std-mt-handle-l"
                                title="Trascina per tagliare l'inizio"
                                onPointerDown={(e) => startClipPointerDrag(e, clip, 'resize-l')}
                              />
                              <span className="std-mt-clip-label">{label}</span>
                              <span
                                hidden={project.approved || dirty}
                                className="std-mt-handle std-mt-handle-r"
                                title="Trascina per tagliare la fine"
                                onPointerDown={(e) => startClipPointerDrag(e, clip, 'resize-r')}
                              />
                            </div>
                          );
                        })}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
            <p className="std-mt-hint">
              Scegli un punto sul righello o sul video. Seleziona un suono per ascoltarlo.
              {!project.approved && (dirty
                ? ' Applica o annulla le modifiche prima di trascinare una clip.'
                : ' Spostamenti e tagli con il mouse si salvano subito.')}
            </p>
          </section>

          {/* Collapsible quick-add catalog picker with live ghost preview on target lane */}
          {pickerOpen && (
            <section className="std-picker" aria-label="Aggiungi suono dal catalogo">
              <div className="std-picker-top">
                <label className="std-inline-ms">
                  <span>Ingresso (ms)</span>
                  <input
                    type="number"
                    min={0}
                    max={Math.max(0, totalMs - 1)}
                    value={cursorMs}
                    onChange={(e) => setPlayhead(Number(e.target.value))}
                  />
                </label>
                <input
                  type="search"
                  className="std-picker-search" autoFocus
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

              <div className="std-picker-list" onMouseLeave={() => setHoverSound(null)}>
                {filteredCatalog.map((item) => {
                  const isPlaying = playingId === item.id;
                  const targetBus = busForRole(item.role);
                  return (
                    <div
                      key={item.id}
                      className="std-picker-row"
                      onMouseEnter={() => setHoverSound(item)}
                      onFocus={() => setHoverSound(item)}
                    >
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
                          <span className={`pill std-bus-${targetBus}`}>
                            {BUS_LABELS[targetBus]}
                          </span>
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

          {/* The inspector follows the monitor and timeline selection. */}
          <section className="std-clips" hidden={pickerOpen} aria-label="Suono selezionato">
            {clips.length === 0 ? (
              <div className="sp-empty">
                <p>Nessuna clip sonora sulla bozza attuale.</p>
                <p className="sp-card-hint">
                  {project.approved
                    ? 'Montaggio confermato. Puoi ascoltare il video.'
                    : 'Posiziona il cursore sulla timeline e clicca «+ Aggiungi suono».'}
                </p>
              </div>
            ) : (
              clips.filter((clip) => clip.id === editingId).map((clip) => {
                const info = bySha.get(clip.asset_sha256);
                const bus = normalizeBus(clip.bus);
                const isEditing = editingId === clip.id && editDraft !== null;
                const maxSourceDur = info?.duration_ms ?? 180000;
                return (
                  <article
                    key={clip.id}
                    className={`std-clip-card${isEditing ? ' is-editing' : ''}${clip.muted ? ' is-muted' : ''}`}
                  >
                    <p className="wf-eyebrow">{project.approved ? 'Solo ascolto' : 'Nel montaggio'} · Clip {clips.indexOf(clip) + 1} di {clips.length}</p>
                    <div className="std-clip-head">
                      <div className="std-clip-meta">
                        <span className={`pill std-bus-${bus}`}>{BUS_LABELS[bus] ?? bus}</span>
                        {info ? (
                          <>
                            <span className="sp-id">{info.id}</span>
                            <strong>{info.name}</strong>
                          </>
                        ) : (
                          <strong className="mono" title={clip.filename}>
                            {formatClipLabel(clip)}
                          </strong>
                        )}
                        <span className="mono std-clip-range">
                          {formatMs(clip.start_ms)} → {formatMs(clip.start_ms + clip.duration_ms)}
                        </span>
                        <span className="sp-dur">
                          {clip.gain_db > 0 ? `+${clip.gain_db}` : clip.gain_db} dB
                        </span>
                        {clip.bus === 'music' && themes[clip.asset_sha256] &&
                          (project.style_profile?.outro?.template === 'A' || clip.outro_music) && (
                          <button type="button" className="btn btn-outline btn-sm"
                            disabled={busy || dirty || project.approved} aria-pressed={!!clip.outro_music}
                            onClick={() => void toggleOutro(clip)}>
                            {clip.outro_music ? 'Ripristina audio originale' : 'Usa per outro A'} · {themes[clip.asset_sha256]}
                          </button>
                        )}
                        {clip.muted && <span className="pill pill-muted">Muto</span>}
                      </div>

                      <div className="std-clip-actions" hidden={project.approved}>
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          disabled={busy || dirty}
                          onClick={() => void toggleMute(clip)}
                        >
                          {clip.muted ? 'Riattiva clip' : 'Silenzia clip'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          disabled={busy || dirty}
                          onClick={() => void removeClip(clip)}
                        >
                          Rimuovi
                        </button>
                      </div>
                    </div>

                    {isEditing && editDraft && (
                      <fieldset className="std-trim-form" disabled={saving}>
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
                        <details>
                          <summary>Taglio, dissolvenze e canale</summary>
                        <div className="sound-grid">
                          <label>
                            Inizio sulla timeline (ms)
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
                                title="Imposta al cursore della timeline"
                                onClick={() =>
                                  setEditDraft({ ...editDraft, start_ms: cursorMs })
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
                            Canale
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

                        </div>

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
                        </details>
                        <div className="std-trim-footer">
                          {dirty && <span className="sp-card-hint" role="status">Modifiche da salvare</span>}
                          {dirty && <button className="btn btn-outline btn-sm" type="button"
                            disabled={busy} onClick={() => { setEditDraft(null); setError(''); }}>Annulla</button>}
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={busy || !dirty}
                            onClick={() => void saveEdit(clip)}
                          >
                            Applica modifiche
                          </button>
                        </div>
                      </fieldset>
                    )}
                  </article>
                );
              })
            )}
          </section>

          {/* Collapsible Audio QC */}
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
    </div>
  );
}
