import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import WaveSurfer from 'wavesurfer.js';
import RegionsPlugin, { type Region } from 'wavesurfer.js/dist/plugins/regions.esm.js';
import TimelinePlugin from 'wavesurfer.js/dist/plugins/timeline.esm.js';
import {
  fetchTakeWaveform,
  saveWorkflowAnalysis,
  sendCommandBatch,
} from '../api/client';
import type {
  ClipRange,
  PhaseKey,
  ProjectSummary,
  TakeItem,
  WordSpan,
  WorkflowState,
} from '../api/types';
import { formatMs, resolveTakeLabel } from '../utils/format';

export interface QuickCutAlternativeRef {
  alternative_id: string;
  rank: number;
  title: string;
}

export interface QuickCutSavedInfo {
  createdAlternativeId?: string;
  overwritten: boolean;
  previousAnalysisId?: string;
  phase: PhaseKey;
  title?: string;
  commandsCount?: number;
}

export interface QuickCutDrawerProps {
  open: boolean;
  onClose: () => void;
  step: PhaseKey;
  workflow: WorkflowState;
  takes: TakeItem[];
  clips: ClipRange[];
  clipWords?: WordSpan[][];
  contextTitle: string;
  alternatives?: QuickCutAlternativeRef[];
  analysisId?: string;
  alternativeId?: string;
  contentAlternativeId?: string;
  projectClips?: ProjectSummary['clips'];
  onSaved?: (info: QuickCutSavedInfo) => void;
}

const MIN_MS = 100;
const SPEED_PRESETS = [50, 75, 100, 125, 150, 200, 300, 400] as const;

function speedLabel(pct: number): string {
  const val = pct / 100;
  return `${Number.isInteger(val) ? val : val.toString().replace('.', ',')}×`;
}

function newHexId(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

export function QuickCutDrawer({
  open,
  onClose,
  step,
  workflow,
  takes,
  clips,
  clipWords,
  contextTitle,
  alternatives = [],
  analysisId,
  alternativeId,
  contentAlternativeId,
  projectClips,
  onSaved,
}: QuickCutDrawerProps) {
  const queryClient = useQueryClient();
  const videoRef = useRef<HTMLVideoElement>(null);
  const waveContainerRef = useRef<HTMLDivElement>(null);
  const timelineRef = useRef<HTMLDivElement>(null);
  const wsRef = useRef<WaveSurfer | null>(null);
  const regionsRef = useRef<ReturnType<typeof RegionsPlugin.create> | null>(null);
  const activeRegionRef = useRef<Region | null>(null);
  const stopPlayRef = useRef<() => void>(() => {});
  const suppressRegionSyncRef = useRef(false);

  const [selectedClipIdx, setSelectedClipIdx] = useState(0);
  const [viewMode, setViewMode] = useState<'text' | 'waveform'>('waveform');
  const [actionMode, setActionMode] = useState<'cut' | 'speed'>('cut');
  const [selStartMs, setSelStartMs] = useState<number | null>(null);
  const [selEndMs, setSelEndMs] = useState<number | null>(null);
  const [wordAnchorIdx, setWordAnchorIdx] = useState<number | null>(null);
  const [playheadMs, setPlayheadMs] = useState<number | null>(null);

  const [speedPct, setSpeedPct] = useState(150);
  const [speedMuted, setSpeedMuted] = useState(false);
  const [cutKind, setCutKind] = useState<'editorial' | 'acoustic'>('editorial');
  const [editTitle, setEditTitle] = useState('');
  const [editReason, setEditReason] = useState('');
  const [replaceId, setReplaceId] = useState('');
  const [saveTarget, setSaveTarget] = useState<'new' | 'overwrite'>('new');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: 'info' | 'error' | 'ok'; text: string } | null>(null);

  const safeClipIdx = Math.min(selectedClipIdx, Math.max(0, clips.length - 1));
  const activeClip = clips[safeClipIdx];
  const activeWords = useMemo(() => clipWords?.[safeClipIdx] ?? [], [clipWords, safeClipIdx]);
  const hasWords = activeWords.length > 0;

  // Reset state whenever drawer opens or context changes
  useEffect(() => {
    if (!open) {
      stopPlayRef.current();
      return;
    }
    setSelectedClipIdx(0);
    setSelStartMs(null);
    setSelEndMs(null);
    setWordAnchorIdx(null);
    setMessage(null);
    setEditTitle('');
    setEditReason('');
    setReplaceId('');
    setSaveTarget('new');
    setActionMode('cut');
    const firstWords = clipWords?.[0] ?? [];
    setViewMode(firstWords.length > 0 ? 'text' : 'waveform');
  }, [open, step, analysisId, alternativeId]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  useEffect(() => () => stopPlayRef.current(), []);

  // Fetch cached real FFmpeg waveform peaks for the active clip's take
  const waveformQuery = useQuery({
    queryKey: ['take-waveform', workflow.session, activeClip?.asset_id],
    queryFn: () => fetchTakeWaveform(workflow.session, activeClip!.asset_id),
    enabled: Boolean(open && activeClip?.asset_id),
    staleTime: 5 * 60_000,
  });

  // Compute normalized peaks slice matching [activeClip.start_ms, activeClip.end_ms)
  const clipPeaks = useMemo(() => {
    const wf = waveformQuery.data;
    if (!wf || !activeClip || !wf.peaks.length || wf.duration_ms <= 0) return null;
    const total = wf.peaks.length;
    const startIdx = Math.max(0, Math.floor((activeClip.start_ms / wf.duration_ms) * total));
    const endIdx = Math.min(total, Math.max(startIdx + 1, Math.ceil((activeClip.end_ms / wf.duration_ms) * total)));
    const slice = wf.peaks.slice(startIdx, endIdx).map((v) => Math.max(0.02, Math.min(1, v / 1000)));
    return slice.length ? slice : [0.05];
  }, [waveformQuery.data, activeClip]);

  const clipDurSec = activeClip ? Math.max(0.1, (activeClip.end_ms - activeClip.start_ms) / 1000) : 1;

  // Mount WaveSurfer v7 in waveform view using server-extracted FFmpeg peaks (no raw media decode)
  useEffect(() => {
    if (!open || viewMode !== 'waveform' || !activeClip || !waveContainerRef.current) return;

    const regions = RegionsPlugin.create();
    regionsRef.current = regions;
    const plugins: Array<ReturnType<typeof RegionsPlugin.create> | ReturnType<typeof TimelinePlugin.create>> = [regions];
    if (timelineRef.current) {
      timelineRef.current.replaceChildren();
      plugins.push(TimelinePlugin.create({ container: timelineRef.current, height: 18 }));
    }

    const ws = WaveSurfer.create({
      container: waveContainerRef.current,
      height: 84,
      waveColor: 'rgba(134, 212, 197, 0.55)',
      progressColor: '#86d4c5',
      cursorColor: 'transparent',
      cursorWidth: 0,
      barWidth: 2,
      barGap: 1,
      barRadius: 2,
      normalize: false,
      peaks: [clipPeaks ?? [0.06, 0.12, 0.08, 0.18, 0.09, 0.05]],
      duration: clipDurSec,
      plugins,
    });
    wsRef.current = ws;

    regions.enableDragSelection({
      color: actionMode === 'speed' ? 'rgba(244, 173, 123, 0.30)' : 'rgba(255, 171, 168, 0.32)',
    });

    ws.on('interaction', (newTime) => {
      const sourceMs = activeClip.start_ms + Math.round(newTime * 1000);
      seekVideo(activeClip, sourceMs);
    });

    regions.on('region-created', (region) => {
      if (suppressRegionSyncRef.current) return;
      for (const existing of regions.getRegions()) {
        if (existing.id !== region.id) existing.remove();
      }
      activeRegionRef.current = region;
      const a = Math.round((activeClip.start_ms + region.start * 1000) / 50) * 50;
      const b = Math.round((activeClip.start_ms + region.end * 1000) / 50) * 50;
      if (b - a >= MIN_MS) {
        setSelStartMs(Math.max(activeClip.start_ms, a));
        setSelEndMs(Math.min(activeClip.end_ms, b));
      }
    });

    regions.on('region-updated', (region) => {
      if (suppressRegionSyncRef.current) return;
      activeRegionRef.current = region;
      const a = Math.round((activeClip.start_ms + region.start * 1000) / 50) * 50;
      const b = Math.round((activeClip.start_ms + region.end * 1000) / 50) * 50;
      setSelStartMs(Math.max(activeClip.start_ms, a));
      setSelEndMs(Math.min(activeClip.end_ms, b));
    });

    return () => {
      activeRegionRef.current = null;
      regionsRef.current = null;
      wsRef.current = null;
      ws.destroy();
    };
  }, [open, viewMode, safeClipIdx, activeClip?.asset_id, activeClip?.start_ms, activeClip?.end_ms, clipPeaks]);

  // Keep WaveSurfer region synced when selStartMs / selEndMs or actionMode changes from text/inputs
  useEffect(() => {
    const regions = regionsRef.current;
    if (!regions || !activeClip) return;
    suppressRegionSyncRef.current = true;
    try {
      regions.clearRegions();
      activeRegionRef.current = null;
      if (selStartMs !== null && selEndMs !== null && selEndMs > selStartMs) {
        const startSec = Math.max(0, (selStartMs - activeClip.start_ms) / 1000);
        const endSec = Math.min(clipDurSec, (selEndMs - activeClip.start_ms) / 1000);
        if (endSec > startSec) {
          activeRegionRef.current = regions.addRegion({
            id: 'quick-cut-region',
            start: startSec,
            end: endSec,
            color: actionMode === 'speed' ? 'rgba(244, 173, 123, 0.30)' : 'rgba(255, 171, 168, 0.32)',
            drag: true,
            resize: true,
          });
        }
      }
    } finally {
      suppressRegionSyncRef.current = false;
    }
  }, [selStartMs, selEndMs, actionMode, activeClip, clipDurSec, viewMode, clipPeaks]);

  // Keep playheadMs synced at 60fps with native <video> playback and scrubbing
  useEffect(() => {
    if (!open) return;
    const el = videoRef.current;
    if (!el) return;
    let rafId = 0;

    const syncNow = () => {
      if (!Number.isFinite(el.currentTime)) return;
      setPlayheadMs(Math.round(el.currentTime * 1000));
    };

    const tick = () => {
      syncNow();
      if (!el.paused && !el.ended) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        rafId = 0;
      }
    };

    const onPlay = () => {
      if (!rafId) rafId = window.requestAnimationFrame(tick);
    };
    const onStop = () => {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = 0;
      }
      syncNow();
    };

    el.addEventListener('play', onPlay);
    el.addEventListener('pause', onStop);
    el.addEventListener('ended', onStop);
    el.addEventListener('timeupdate', syncNow);
    el.addEventListener('seeked', syncNow);
    if (!el.paused && !el.ended) onPlay();

    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      el.removeEventListener('play', onPlay);
      el.removeEventListener('pause', onStop);
      el.removeEventListener('ended', onStop);
      el.removeEventListener('timeupdate', syncNow);
      el.removeEventListener('seeked', syncNow);
    };
  }, [open, safeClipIdx, activeClip?.asset_id]);

  const playheadPct = useMemo(() => {
    if (!activeClip || playheadMs === null) return 0;
    const span = Math.max(1, activeClip.end_ms - activeClip.start_ms);
    return Math.min(100, Math.max(0, ((playheadMs - activeClip.start_ms) / span) * 100));
  }, [activeClip, playheadMs]);

  function seekVideo(clip: ClipRange, sourceMs: number) {
    stopPlayRef.current();
    const el = videoRef.current;
    if (!el) return;
    const clamped = Math.max(clip.start_ms, Math.min(clip.end_ms, sourceMs));
    const url =
      '/api/library/media?' +
      new URLSearchParams({ session: workflow.session, asset: clip.asset_id });
    setPlayheadMs(clamped);
    const apply = () => {
      el.onloadedmetadata = null;
      el.currentTime = clamped / 1000;
    };
    if (el.getAttribute('src') === url && el.readyState >= 1) apply();
    else {
      el.onloadedmetadata = apply;
      el.src = url;
    }
  }

  function playSequence(seq: ClipRange[], overrideRate?: number, overrideMuted?: boolean) {
    stopPlayRef.current();
    const el = videoRef.current;
    if (!el || !seq.length) return;
    let active = true;
    let timer = 0;
    let idx = 0;
    function cancel() {
      active = false;
      window.clearInterval(timer);
      el!.onloadedmetadata = el!.onended = el!.onerror = null;
      el!.playbackRate = 1;
      el!.muted = false;
      el!.pause();
    }
    stopPlayRef.current = cancel;
    function next() {
      if (!active) return;
      window.clearInterval(timer);
      el!.pause();
      const clip = seq[idx++];
      if (!clip) {
        cancel();
        return;
      }
      const url =
        '/api/library/media?' +
        new URLSearchParams({ session: workflow.session, asset: clip.asset_id });
      const rate = overrideRate ?? (clip.speed_pct ?? 100) / 100;
      const muted = overrideMuted ?? Boolean(clip.muted);
      function start() {
        if (!active) return;
        el!.onloadedmetadata = null;
        el!.playbackRate = Math.max(0.5, Math.min(4, rate));
        el!.muted = muted;
        el!.currentTime = clip.start_ms / 1000;
        setPlayheadMs(clip.start_ms);
        const stepNo = idx;
        el!.onended = () => { if (idx === stepNo) next(); };
        timer = window.setInterval(() => {
          if (!el!.seeking && idx === stepNo) {
            const now = Math.round(el!.currentTime * 1000);
            setPlayheadMs(now);
            if (now >= clip.end_ms) next();
          }
        }, 25);
        void el!.play().catch(() => {
          if (idx === stepNo) {
            cancel();
            setMessage({ kind: 'error', text: 'Riproduzione non disponibile.' });
          }
        });
      }
      el!.onerror = () => {
        if (active) {
          cancel();
          setMessage({ kind: 'error', text: 'Errore caricamento sorgente video.' });
        }
      };
      if (el!.getAttribute('src') === url && el!.readyState >= 1) start();
      else {
        el!.onloadedmetadata = start;
        el!.src = url;
      }
    }
    setMessage(null);
    next();
  }

  function handleWordClick(idx: number) {
    const word = activeWords[idx];
    if (!word || !activeClip) return;
    if (wordAnchorIdx === null || selStartMs === null || selEndMs === null) {
      setWordAnchorIdx(idx);
      setSelStartMs(word.start_ms);
      setSelEndMs(word.end_ms);
      seekVideo(activeClip, word.start_ms);
      return;
    }
    if (idx === wordAnchorIdx && selStartMs === word.start_ms && selEndMs === word.end_ms) {
      setWordAnchorIdx(null);
      setSelStartMs(null);
      setSelEndMs(null);
      return;
    }
    const lo = Math.min(wordAnchorIdx, idx);
    const hi = Math.max(wordAnchorIdx, idx);
    setSelStartMs(activeWords[lo].start_ms);
    setSelEndMs(activeWords[hi].end_ms);
    seekVideo(activeClip, activeWords[lo].start_ms);
  }

  function markFromPlayhead(edge: 'start' | 'end') {
    if (!activeClip) return;
    const now =
      playheadMs !== null && playheadMs >= activeClip.start_ms && playheadMs <= activeClip.end_ms
        ? playheadMs
        : Math.round((activeClip.start_ms + activeClip.end_ms) / 2);
    if (edge === 'start') {
      setSelStartMs(now);
      if (selEndMs === null || selEndMs <= now) setSelEndMs(Math.min(activeClip.end_ms, now + 1000));
    } else {
      setSelEndMs(now);
      if (selStartMs === null || selStartMs >= now) setSelStartMs(Math.max(activeClip.start_ms, now - 1000));
    }
  }

  const effectiveStart =
    selStartMs !== null && selEndMs !== null && selEndMs > selStartMs
      ? selStartMs
      : actionMode === 'speed' && activeClip
        ? activeClip.start_ms
        : null;
  const effectiveEnd =
    selStartMs !== null && selEndMs !== null && selEndMs > selStartMs
      ? selEndMs
      : actionMode === 'speed' && activeClip
        ? activeClip.end_ms
        : null;

  const validation = useMemo(() => {
    if (!activeClip || effectiveStart === null || effectiveEnd === null) {
      return { valid: false, error: '' };
    }
    if (effectiveEnd <= effectiveStart || effectiveEnd - effectiveStart < MIN_MS) {
      return { valid: false, error: 'Seleziona almeno 0,1 s (100 ms).' };
    }
    if (effectiveStart < activeClip.start_ms || effectiveEnd > activeClip.end_ms) {
      return { valid: false, error: 'L’intervallo deve restare dentro la clip.' };
    }
    const left = effectiveStart - activeClip.start_ms;
    const right = activeClip.end_ms - effectiveEnd;
    if ((left > 0 && left < MIN_MS) || (right > 0 && right < MIN_MS)) {
      return { valid: false, error: 'Lascia almeno 0,1 s per lato (oppure arriva al bordo).' };
    }
    if (actionMode === 'cut' && clips.length === 1 && left === 0 && right === 0) {
      return { valid: false, error: 'Non puoi rimuovere l’intera proposta.' };
    }
    if (actionMode === 'speed' && (!Number.isInteger(speedPct) || speedPct < 50 || speedPct > 400)) {
      return { valid: false, error: 'Velocità consentita: 50–400%.' };
    }
    return { valid: true, error: '' };
  }, [activeClip, effectiveStart, effectiveEnd, actionMode, speedPct, clips.length]);

  const srcLen = effectiveStart !== null && effectiveEnd !== null ? effectiveEnd - effectiveStart : 0;
  const outLen = actionMode === 'speed' ? Math.round((srcLen * 100) / Math.max(50, speedPct)) : 0;
  const isFull = step !== 'review' && alternatives.length >= 4;
  const replaceableAlts = alternatives.filter((a) => a.alternative_id !== alternativeId);

  const defaultNewTitle =
    actionMode === 'cut'
      ? `${contextTitle.slice(0, 111)} (taglio)`
      : `${contextTitle.slice(0, 112)} (${speedLabel(speedPct)})`;

  const saveLabel =
    step === 'review'
      ? 'Applica al montaggio (annullabile)'
      : saveTarget === 'overwrite'
        ? 'Aggiorna questa proposta'
        : step === 'content'
          ? 'Salva nuova proposta'
          : step === 'video'
            ? 'Salva nuova proposta Video'
            : 'Salva nuova proposta Audio';

  async function handleSave() {
    if (!activeClip || !validation.valid || effectiveStart === null || effectiveEnd === null) return;
    stopPlayRef.current();
    setBusy(true);
    setMessage(null);
    try {
      if (step === 'review') {
        const targetProjClip = projectClips?.[safeClipIdx];
        const clipId = targetProjClip?.clip_id || targetProjClip?.id;
        if (!targetProjClip || !clipId) {
          throw new Error('Clip del montaggio non trovata.');
        }
        const left = effectiveStart - targetProjClip.start_ms;
        const right = targetProjClip.end_ms - effectiveEnd;
        const cmds: Array<{ type: string; payload: Record<string, unknown> }> = [];
        if (actionMode === 'cut') {
          if (left === 0 && right === 0) {
            cmds.push({ type: 'clip.remove', payload: { clip_id: clipId } });
          } else {
            const parts: Array<{ clip_id: string; start_ms: number; end_ms: number }> = [];
            if (left > 0) parts.push({ clip_id: newHexId(), start_ms: targetProjClip.start_ms, end_ms: effectiveStart });
            if (right > 0) parts.push({ clip_id: newHexId(), start_ms: effectiveEnd, end_ms: targetProjClip.end_ms });
            cmds.push({ type: 'clip.split', payload: { clip_id: clipId, parts } });
          }
        } else {
          if (left === 0 && right === 0) {
            cmds.push({
              type: 'clip.speed.set',
              payload: { clip_id: clipId, speed_pct: speedPct, muted: speedMuted },
            });
          } else {
            const midId = newHexId();
            const parts: Array<{ clip_id: string; start_ms: number; end_ms: number }> = [];
            if (left > 0) parts.push({ clip_id: newHexId(), start_ms: targetProjClip.start_ms, end_ms: effectiveStart });
            parts.push({ clip_id: midId, start_ms: effectiveStart, end_ms: effectiveEnd });
            if (right > 0) parts.push({ clip_id: newHexId(), start_ms: effectiveEnd, end_ms: targetProjClip.end_ms });
            cmds.push({ type: 'clip.split', payload: { clip_id: clipId, parts } });
            cmds.push({
              type: 'clip.speed.set',
              payload: { clip_id: midId, speed_pct: speedPct, muted: speedMuted },
            });
          }
        }
        await sendCommandBatch(workflow.session, workflow.variant, workflow.revision, cmds);
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['library-state'] }),
          queryClient.invalidateQueries({ queryKey: ['workflow-state'] }),
        ]);
        setSelStartMs(null);
        setSelEndMs(null);
        setWordAnchorIdx(null);
        onSaved?.({
          overwritten: true,
          phase: 'review',
          commandsCount: cmds.length,
        });
        onClose();
        return;
      }

      if (!analysisId || !alternativeId) {
        throw new Error('Analisi di riferimento non disponibile.');
      }
      const targetPhase: 'content' | 'audio' | 'video' =
        step === 'content' ? 'content' : step === 'video' ? 'video' : 'audio';
      const isOverwrite = saveTarget === 'overwrite';
      const resolvedTitle = isOverwrite
        ? (editTitle.trim() || contextTitle)
        : (editTitle.trim() || defaultNewTitle);
      const prevIds = new Set(alternatives.map((a) => a.alternative_id));
      const payloadBase = {
        session: workflow.session,
        variant: workflow.variant,
        revision: workflow.revision,
        workflow_version: workflow.workflow_version,
        phase: targetPhase,
        alternatives: [] as Array<Record<string, unknown>>,
        ...(targetPhase !== 'content' && contentAlternativeId
          ? { content_alternative_id: contentAlternativeId }
          : {}),
      };
      const opPayload =
        actionMode === 'cut'
          ? {
              summary: `${isOverwrite ? 'Aggiornata' : 'Taglio rapido da'} '${contextTitle}' (${formatMs(effectiveStart)} – ${formatMs(effectiveEnd)}).`,
              create_cut: {
                analysis_id: analysisId,
                alternative_id: alternativeId,
                asset_id: activeClip.asset_id,
                start_ms: effectiveStart,
                end_ms: effectiveEnd,
                kind: cutKind,
                reason: editReason.trim() || 'Taglio manuale',
                title: resolvedTitle,
                overwrite: isOverwrite,
                ...(!isOverwrite && isFull && replaceId ? { replace_alternative_id: replaceId } : {}),
              },
            }
          : {
              summary: `${isOverwrite ? 'Aggiornata velocità' : 'Velocità'} ${speedLabel(speedPct)} da '${contextTitle}' (${formatMs(effectiveStart)} – ${formatMs(effectiveEnd)}).`,
              create_speed: {
                analysis_id: analysisId,
                alternative_id: alternativeId,
                asset_id: activeClip.asset_id,
                start_ms: effectiveStart,
                end_ms: effectiveEnd,
                speed_pct: speedPct,
                muted: speedMuted,
                reason: editReason.trim() || `Velocità ${speedLabel(speedPct)}${speedMuted ? ' (muto)' : ''}`,
                title: resolvedTitle,
                overwrite: isOverwrite,
                ...(!isOverwrite && isFull && replaceId ? { replace_alternative_id: replaceId } : {}),
              },
            };

      const updated = await saveWorkflowAnalysis({ ...payloadBase, ...opPayload });
      queryClient.setQueryData(['workflow-state', workflow.session, workflow.variant], updated);
      void queryClient.invalidateQueries({ queryKey: ['workflow-alternative'] });
      const nextAlts =
        targetPhase === 'content'
          ? updated.phases.content.analysis?.alternatives ?? []
          : targetPhase === 'video'
            ? (contentAlternativeId
                ? updated.phases.video.by_source?.[contentAlternativeId]?.alternatives
                : undefined) ?? updated.phases.video.analysis?.alternatives ?? []
            : (contentAlternativeId
                ? updated.phases.audio.by_source?.[contentAlternativeId]?.alternatives
                : undefined) ?? updated.phases.audio.analysis?.alternatives ?? [];
      const created = isOverwrite
        ? nextAlts.find((a) => a.alternative_id === alternativeId)
        : nextAlts.find((a) => !prevIds.has(a.alternative_id));
      setSelStartMs(null);
      setSelEndMs(null);
      setWordAnchorIdx(null);
      onSaved?.({
        createdAlternativeId: created?.alternative_id ?? alternativeId,
        overwritten: isOverwrite,
        previousAnalysisId: analysisId,
        phase: targetPhase,
        title: created?.title ?? resolvedTitle,
      });
      onClose();
    } catch (e) {
      setMessage({ kind: 'error', text: e instanceof Error ? e.message : 'Operazione non riuscita.' });
    } finally {
      setBusy(false);
    }
  }

  if (!open) return null;

  return (
    <div
      className="wf-drawer-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside className="wf-drawer qcd-drawer" role="dialog" aria-modal="true" aria-label="Taglia o cambia velocità">
        <div className="wf-drawer-head">
          <div>
            <p className="wf-eyebrow">Taglio rapido · {step === 'review' ? 'Montaggio finale' : step}</p>
            <h2 className="wf-card-title">{contextTitle}</h2>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Chiudi">
            ✕
          </button>
        </div>

        <div className="wf-drawer-body qcd-body">
          {!activeClip ? (
            <p className="wf-muted">Nessuna clip disponibile per il taglio.</p>
          ) : (
            <>
              {/* Compact preview player */}
              <div className="qcd-player-row">
                <video
                  ref={videoRef}
                  playsInline
                  preload="metadata"
                  className="qcd-video"
                  aria-label="Anteprima clip selezionata"
                />
                <div className="qcd-player-meta">
                  <div className="qcd-player-title">
                    {resolveTakeLabel(activeClip.asset_id, takes)}
                  </div>
                  <div className="mono wf-muted" style={{ fontSize: '11.5px' }}>
                    Clip {safeClipIdx + 1}/{clips.length} · {formatMs(activeClip.start_ms)} – {formatMs(activeClip.end_ms)}
                  </div>
                  <div className="cut-actions">
                    <button
                      type="button"
                      className="btn btn-outline btn-sm"
                      onClick={() => playSequence([activeClip])}
                    >
                      ▶ Clip
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => stopPlayRef.current()}
                    >
                      Stop
                    </button>
                    {playheadMs !== null && (
                      <span className="mono wf-muted" style={{ fontSize: '11px', alignSelf: 'center' }}>
                        {formatMs(playheadMs)}
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Clip selector strip when > 1 clip */}
              {clips.length > 1 && (
                <div className="qcd-clip-strip" role="group" aria-label="Scegli clip">
                  {clips.map((c, i) => (
                    <button
                      key={`${c.asset_id}-${c.start_ms}-${i}`}
                      type="button"
                      className={`qcd-clip-pill${i === safeClipIdx ? ' is-active' : ''}`}
                      onClick={() => {
                        setSelectedClipIdx(i);
                        setSelStartMs(null);
                        setSelEndMs(null);
                        setWordAnchorIdx(null);
                        const nextWords = clipWords?.[i] ?? [];
                        if (viewMode === 'text' && !nextWords.length) setViewMode('waveform');
                      }}
                    >
                      <span>#{i + 1}</span>
                      <span className="mono">{formatMs(c.end_ms - c.start_ms)}</span>
                      {c.speed_pct && c.speed_pct !== 100 && (
                        <span className="qcd-clip-speed">{speedLabel(c.speed_pct)}</span>
                      )}
                    </button>
                  ))}
                </div>
              )}

              {/* View switcher: Testo (Descript-style) vs Forma d'onda (WaveSurfer v7) */}
              <div className="qcd-toolbar">
                <div className="cut-mode-toggle" role="tablist" aria-label="Modalità selezione">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={viewMode === 'text'}
                    disabled={!hasWords}
                    title={hasWords ? 'Seleziona le parole da tagliare' : 'Tempi parola ASR non disponibili per questa clip'}
                    className={`cut-mode-btn${viewMode === 'text' ? ' is-active' : ''}`}
                    onClick={() => setViewMode('text')}
                  >
                    Testo
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={viewMode === 'waveform'}
                    className={`cut-mode-btn${viewMode === 'waveform' ? ' is-active' : ''}`}
                    onClick={() => setViewMode('waveform')}
                  >
                    Forma d’onda
                  </button>
                </div>

                {viewMode === 'waveform' && (
                  <div className="cut-actions">
                    <button type="button" className="btn btn-outline btn-sm" onClick={() => markFromPlayhead('start')}>
                      Inizio qui
                    </button>
                    <button type="button" className="btn btn-outline btn-sm" onClick={() => markFromPlayhead('end')}>
                      Fine qui
                    </button>
                  </div>
                )}
              </div>

              {/* Level 1 surface */}
              {viewMode === 'text' && hasWords ? (
                <div className="qcd-words-box" aria-label="Parole della clip">
                  <p className="wf-muted" style={{ margin: '0 0 8px', fontSize: '11.5px' }}>
                    Clicca la prima parola e poi l’ultima per selezionare l’intervallo.
                  </p>
                  <div className="qcd-words">
                    {activeWords.map((w, idx) => {
                      const inSel =
                        selStartMs !== null &&
                        selEndMs !== null &&
                        w.start_ms >= selStartMs &&
                        w.end_ms <= selEndMs;
                      return (
                        <button
                          key={`${w.start_ms}-${idx}`}
                          type="button"
                          className={`qcd-word${inSel ? (actionMode === 'speed' ? ' is-speed' : ' is-cut') : ''}`}
                          onClick={() => handleWordClick(idx)}
                          title={`${formatMs(w.start_ms)} – ${formatMs(w.end_ms)}`}
                        >
                          {w.text}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <div className="qcd-wave-box">
                  {waveformQuery.isLoading ? (
                    <div className="qcd-wave-loading">Estrazione forma d’onda reale…</div>
                  ) : (
                    <>
                      <div className="qcd-wave-stage">
                        <div ref={waveContainerRef} className="qcd-wave-canvas" />
                        <div
                          className="qcd-wave-playhead"
                          style={{ left: `${playheadPct}%` }}
                          aria-hidden="true"
                        />
                      </div>
                      <div ref={timelineRef} className="qcd-wave-timeline" />
                      <p className="wf-muted" style={{ margin: '6px 0 0', fontSize: '11.5px' }}>
                        Trascina sulla forma d’onda per creare la selezione e sposta le maniglie laterali.
                      </p>
                    </>
                  )}
                </div>
              )}

              {/* Level 2: Contextual action bar */}
              {(selStartMs !== null || actionMode === 'speed') && (
                <div className="qcd-action-card">
                  <div className="qcd-action-head">
                    <div className="cut-mode-toggle" role="tablist" aria-label="Azione">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={actionMode === 'cut'}
                        className={`cut-mode-btn${actionMode === 'cut' ? ' is-active' : ''}`}
                        onClick={() => setActionMode('cut')}
                      >
                        Taglia
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={actionMode === 'speed'}
                        className={`cut-mode-btn${actionMode === 'speed' ? ' is-active' : ''}`}
                        onClick={() => setActionMode('speed')}
                      >
                        Velocità
                      </button>
                    </div>
                    {effectiveStart !== null && effectiveEnd !== null && (
                      <span className="mono" style={{ fontSize: '12px', color: 'var(--ink-secondary)' }}>
                        {formatMs(effectiveStart)} – {formatMs(effectiveEnd)}
                        {actionMode === 'speed' ? ` → ${formatMs(outLen)}` : ` (${formatMs(srcLen)})`}
                      </span>
                    )}
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => {
                        setSelStartMs(null);
                        setSelEndMs(null);
                        setWordAnchorIdx(null);
                      }}
                    >
                      Azzera
                    </button>
                  </div>

                  {actionMode === 'speed' && (
                    <div className="cut-speed-row">
                      <div className="cut-speed-presets">
                        {SPEED_PRESETS.map((pct) => (
                          <button
                            key={pct}
                            type="button"
                            className={`cut-speed-chip${speedPct === pct ? ' is-active' : ''}`}
                            onClick={() => setSpeedPct(pct)}
                          >
                            {speedLabel(pct)}
                          </button>
                        ))}
                      </div>
                      <label className="cut-speed-check">
                        <input
                          type="checkbox"
                          checked={speedMuted}
                          onChange={(e) => setSpeedMuted(e.target.checked)}
                        />
                        Silenzia audio del pezzo
                      </label>
                    </div>
                  )}

                  {validation.error && (
                    <p className="cut-editor-error" role="alert">{validation.error}</p>
                  )}

                  {/* Explicit overwrite vs new proposal choice + visible name */}
                  {step !== 'review' && (
                    <div className="qcd-save-choice">
                      <div className="cut-mode-toggle" role="radiogroup" aria-label="Come salvare la modifica">
                        <button
                          type="button"
                          role="radio"
                          aria-checked={saveTarget === 'new'}
                          className={`cut-mode-btn${saveTarget === 'new' ? ' is-active' : ''}`}
                          onClick={() => setSaveTarget('new')}
                        >
                          Nuova proposta
                        </button>
                        <button
                          type="button"
                          role="radio"
                          aria-checked={saveTarget === 'overwrite'}
                          className={`cut-mode-btn${saveTarget === 'overwrite' ? ' is-active' : ''}`}
                          onClick={() => setSaveTarget('overwrite')}
                        >
                          Aggiorna questa proposta
                        </button>
                      </div>
                      {saveTarget === 'new' ? (
                        <div className="qcd-save-fields">
                          <label className="qcd-inline-field">
                            Nome nuova proposta
                            <input
                              type="text"
                              maxLength={120}
                              value={editTitle}
                              placeholder={defaultNewTitle}
                              onChange={(e) => setEditTitle(e.target.value)}
                            />
                          </label>
                          {isFull && (
                            <label className="qcd-inline-field">
                              Limite 4 proposte raggiunto
                              <select value={replaceId} onChange={(e) => setReplaceId(e.target.value)}>
                                <option value="">Mantieni solo originale + nuova proposta</option>
                                {replaceableAlts.map((a) => (
                                  <option key={a.alternative_id} value={a.alternative_id}>
                                    Sostituisci #{a.rank} · {a.title}
                                  </option>
                                ))}
                              </select>
                            </label>
                          )}
                        </div>
                      ) : (
                        <p className="wf-muted" style={{ margin: 0, fontSize: '11.5px' }}>
                          Sostituisce questa proposta in una nuova revisione (annullabile con ↶ Annulla).
                        </p>
                      )}
                    </div>
                  )}

                  <div className="cut-actions">
                    {actionMode === 'cut' ? (
                      <button
                        type="button"
                        className="btn btn-outline btn-sm"
                        disabled={!validation.valid || effectiveStart === null || effectiveEnd === null}
                        onClick={() => {
                          const seq: ClipRange[] = [];
                          if (effectiveStart! > activeClip.start_ms) {
                            seq.push({
                              ...activeClip,
                              start_ms: Math.max(activeClip.start_ms, effectiveStart! - 1500),
                              end_ms: effectiveStart!,
                            });
                          }
                          if (effectiveEnd! < activeClip.end_ms) {
                            seq.push({
                              ...activeClip,
                              start_ms: effectiveEnd!,
                              end_ms: Math.min(activeClip.end_ms, effectiveEnd! + 1500),
                            });
                          }
                          if (seq.length) playSequence(seq);
                        }}
                      >
                        Anteprima raccordo
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-outline btn-sm"
                        disabled={!validation.valid || effectiveStart === null || effectiveEnd === null}
                        onClick={() =>
                          playSequence(
                            [{ ...activeClip, start_ms: effectiveStart!, end_ms: effectiveEnd! }],
                            speedPct / 100,
                            speedMuted,
                          )
                        }
                      >
                        Anteprima {speedLabel(speedPct)}
                      </button>
                    )}

                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={busy || !validation.valid}
                      onClick={() => void handleSave()}
                    >
                      {busy ? 'Salvataggio…' : saveLabel}
                    </button>
                  </div>

                  {/* Level 3: Collapsed advanced options */}
                  <details className="qcd-advanced">
                    <summary>Opzioni avanzate</summary>
                    <div className="cut-editor-grid" style={{ marginTop: '8px' }}>
                      <label>
                        Inizio (s)
                        <input
                          type="number"
                          step="0.05"
                          value={effectiveStart !== null ? (effectiveStart / 1000).toFixed(2) : ''}
                          onChange={(e) => setSelStartMs(e.target.value === '' ? null : Math.round(Number(e.target.value) * 1000))}
                        />
                      </label>
                      <label>
                        Fine (s)
                        <input
                          type="number"
                          step="0.05"
                          value={effectiveEnd !== null ? (effectiveEnd / 1000).toFixed(2) : ''}
                          onChange={(e) => setSelEndMs(e.target.value === '' ? null : Math.round(Number(e.target.value) * 1000))}
                        />
                      </label>
                      {actionMode === 'cut' && step !== 'review' && (
                        <label>
                          Tipo
                          <select value={cutKind} onChange={(e) => setCutKind(e.target.value as 'editorial' | 'acoustic')}>
                            <option value="editorial">Taglio editoriale</option>
                            <option value="acoustic">Pausa</option>
                          </select>
                        </label>
                      )}
                      {step !== 'review' && (
                        <label className="cut-editor-wide">
                          Motivo
                          <input
                            type="text"
                            maxLength={300}
                            value={editReason}
                            placeholder={actionMode === 'cut' ? 'Taglio manuale' : `Velocità ${speedLabel(speedPct)}`}
                            onChange={(e) => setEditReason(e.target.value)}
                          />
                        </label>
                      )}
                    </div>
                  </details>
                </div>
              )}

              {selStartMs === null && actionMode === 'cut' && (
                <div className="qcd-hint-row">
                  <span className="wf-muted" style={{ fontSize: '12px' }}>
                    Oppure vuoi solo cambiare la velocità di questa clip?
                  </span>
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    onClick={() => setActionMode('speed')}
                  >
                    Cambia velocità
                  </button>
                </div>
              )}

              {message && (
                <p
                  role="status"
                  className={message.kind === 'error' ? 'cut-editor-error' : 'bk-status-ok'}
                >
                  {message.text}
                </p>
              )}
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
