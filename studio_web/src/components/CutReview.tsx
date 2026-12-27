import { useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { saveWorkflowAnalysis } from '../api/client';
import type {
  AlternativeDetail,
  ClipRange,
  ContentAlternative,
  CutItem,
  TakeItem,
  WorkflowState,
} from '../api/types';
import { formatMs, resolveTakeLabel } from '../utils/format';

type Props = {
  workflow: WorkflowState;
  detail: ContentAlternative;
  alternatives: ContentAlternative[];
  takes: TakeItem[];
  review: AlternativeDetail['review'];
  disabled: boolean;
  onCreatedAlternative?: (alternativeId: string) => void;
};

type TimelineSegment = {
  clip: ClipRange;
  index: number;
  srcDuration: number;
  speedPct: number;
  muted: boolean;
  outDuration: number;
  outStart: number;
  outEnd: number;
};

const MIN_MS = 100;
const SPEED_PRESETS = [50, 75, 100, 125, 150, 200, 300, 400] as const;

function speedLabel(pct: number): string {
  const val = pct / 100;
  return `${Number.isInteger(val) ? val : val.toString().replace('.', ',')}×`;
}

export function CutReview({
  workflow,
  detail,
  alternatives,
  takes,
  review,
  disabled,
  onCreatedAlternative,
}: Props) {
  const media = useRef<HTMLVideoElement>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [playingClipIndex, setPlayingClipIndex] = useState<number | null>(null);
  const [playheadSourceMs, setPlayheadSourceMs] = useState<number | null>(null);

  const clips = detail.clips;
  const cuts = review?.cuts ?? [];
  const analysis = workflow.phases.content.analysis!;
  const query = useQueryClient();
  const stop = useRef<() => void>(() => {});
  useEffect(() => () => stop.current(), []);

  const segments = useMemo<TimelineSegment[]>(() => {
    let cursor = 0;
    return clips.map((clip, index) => {
      const srcDuration = Math.max(0, clip.end_ms - clip.start_ms);
      const speedPct = clip.speed_pct ?? 100;
      const muted = Boolean(clip.muted);
      const outDuration = Math.max(1, Math.round((srcDuration * 100) / speedPct));
      const outStart = cursor;
      cursor += outDuration;
      return {
        clip,
        index,
        srcDuration,
        speedPct,
        muted,
        outDuration,
        outStart,
        outEnd: cursor,
      };
    });
  }, [clips]);
  const totalMs = segments.length ? segments[segments.length - 1].outEnd : 0;

  // Editor mode: cut vs speed inside the same track/selection UI
  const [mode, setMode] = useState<'cut' | 'speed'>('cut');
  const [selectedClipIdx, setSelectedClipIdx] = useState<number>(0);
  const [selStartMs, setSelStartMs] = useState<number | null>(null);
  const [selEndMs, setSelEndMs] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState<string>('');
  const [cutKind, setCutKind] = useState<'editorial' | 'acoustic'>('editorial');
  const [editReason, setEditReason] = useState<string>('Taglio manuale');
  const [speedPct, setSpeedPct] = useState<number>(150);
  const [speedMuted, setSpeedMuted] = useState<boolean>(false);
  const [replaceId, setReplaceId] = useState<string>('');
  const dragOriginMs = useRef<number | null>(null);

  const activeClip = clips[selectedClipIdx] ?? clips[0];
  const activeSeg = segments[selectedClipIdx] ?? segments[0];
  const isFull = alternatives.length >= 4;
  const replaceableAlts = alternatives.filter(
    (a) => a.alternative_id !== detail.alternative_id,
  );

  // Effective range for speed mode: full clip if user didn't drag a sub-range
  const speedStartMs =
    selStartMs !== null && selEndMs !== null && selEndMs > selStartMs
      ? selStartMs
      : activeClip?.start_ms ?? 0;
  const speedEndMs =
    selStartMs !== null && selEndMs !== null && selEndMs > selStartMs
      ? selEndMs
      : activeClip?.end_ms ?? 0;
  const speedSrcMs = Math.max(0, speedEndMs - speedStartMs);
  const speedOutMs = Math.round((speedSrcMs * 100) / Math.max(50, speedPct));

  function switchMode(next: 'cut' | 'speed') {
    setMode(next);
    setMessage('');
    if (next === 'speed') {
      setEditReason('');
      setEditTitle('');
      if (activeClip) {
        setSpeedPct(activeClip.speed_pct && activeClip.speed_pct !== 100 ? activeClip.speed_pct : 150);
        setSpeedMuted(Boolean(activeClip.muted));
      }
    } else {
      setEditReason('Taglio manuale');
      setEditTitle('');
    }
  }

  function selectClip(index: number, seekMs?: number) {
    setSelectedClipIdx(index);
    const clip = clips[index];
    if (!clip) return;
    if (
      selStartMs === null ||
      selEndMs === null ||
      selStartMs < clip.start_ms ||
      selEndMs > clip.end_ms
    ) {
      setSelStartMs(null);
      setSelEndMs(null);
    }
    if (mode === 'speed') {
      setSpeedPct(clip.speed_pct && clip.speed_pct !== 100 ? clip.speed_pct : 150);
      setSpeedMuted(Boolean(clip.muted));
    }
    if (seekMs !== undefined) {
      seekPreview(clip, seekMs);
    }
  }

  function seekPreview(clip: ClipRange, sourceMs: number) {
    stop.current();
    const el = media.current;
    if (!el) return;
    const clamped = Math.max(clip.start_ms, Math.min(clip.end_ms, sourceMs));
    const url =
      '/api/library/media?' +
      new URLSearchParams({ session: workflow.session, asset: clip.asset_id });
    setPlayingClipIndex(clips.indexOf(clip));
    setPlayheadSourceMs(clamped);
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

  function play(sequence: ClipRange[], trackClipIndices?: number[], overrideRate?: number, overrideMuted?: boolean) {
    stop.current();
    const el = media.current!;
    let active = true;
    let timer = 0;
    let index = 0;
    function cancel() {
      active = false;
      window.clearInterval(timer);
      el.onloadedmetadata = el.onended = el.onerror = null;
      el.playbackRate = 1;
      el.muted = false;
      el.pause();
    }
    stop.current = cancel;
    function fail() {
      if (!active) return;
      cancel();
      setMessage(
        'Riproduzione non disponibile. Controlla la sorgente e il formato video.',
      );
    }
    function next() {
      if (!active) return;
      window.clearInterval(timer);
      el.pause();
      const seqIdx = index++;
      const clip = sequence[seqIdx];
      if (!clip) {
        cancel();
        return;
      }
      const mappedIdx = trackClipIndices ? trackClipIndices[seqIdx] : clips.indexOf(clip);
      setPlayingClipIndex(mappedIdx >= 0 ? mappedIdx : null);
      const url =
        '/api/library/media?' +
        new URLSearchParams({ session: workflow.session, asset: clip.asset_id });
      const rate = overrideRate ?? (clip.speed_pct ?? 100) / 100;
      const muted = overrideMuted ?? Boolean(clip.muted);
      function start() {
        if (!active) return;
        el.onloadedmetadata = null;
        el.playbackRate = Math.max(0.5, Math.min(4, rate));
        el.muted = muted;
        el.currentTime = clip.start_ms / 1000;
        setPlayheadSourceMs(clip.start_ms);
        const step = index;
        el.onended = () => {
          if (index === step) next();
        };
        timer = window.setInterval(() => {
          if (!el.seeking && index === step) {
            const nowMs = Math.round(el.currentTime * 1000);
            setPlayheadSourceMs(nowMs);
            if (nowMs >= clip.end_ms) next();
          }
        }, 25);
        void el.play().catch(() => {
          if (step === index) fail();
        });
      }
      el.onerror = fail;
      if (el.getAttribute('src') === url && el.readyState >= 1) start();
      else {
        el.onloadedmetadata = start;
        el.src = url;
      }
    }
    setMessage('');
    next();
  }

  function pointerToSourceMs(
    e: React.PointerEvent<HTMLDivElement>,
    clip: ClipRange,
  ): number {
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
    const raw = clip.start_ms + ratio * (clip.end_ms - clip.start_ms);
    return Math.round(raw / 50) * 50;
  }

  function handleClipPointerDown(
    e: React.PointerEvent<HTMLDivElement>,
    seg: TimelineSegment,
  ) {
    if (disabled || busy) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const ms = pointerToSourceMs(e, seg.clip);
    setSelectedClipIdx(seg.index);
    if (mode === 'speed') {
      setSpeedPct(seg.speedPct !== 100 ? seg.speedPct : speedPct);
      setSpeedMuted(seg.muted);
    }
    dragOriginMs.current = ms;
    setSelStartMs(ms);
    setSelEndMs(ms);
    seekPreview(seg.clip, ms);
  }

  function handleClipPointerMove(
    e: React.PointerEvent<HTMLDivElement>,
    seg: TimelineSegment,
  ) {
    if (dragOriginMs.current === null || selectedClipIdx !== seg.index) return;
    const ms = pointerToSourceMs(e, seg.clip);
    setSelStartMs(Math.min(dragOriginMs.current, ms));
    setSelEndMs(Math.max(dragOriginMs.current, ms));
  }

  function handleClipPointerUp(
    e: React.PointerEvent<HTMLDivElement>,
    seg: TimelineSegment,
  ) {
    if (dragOriginMs.current === null) return;
    const ms = pointerToSourceMs(e, seg.clip);
    const a = Math.min(dragOriginMs.current, ms);
    const b = Math.max(dragOriginMs.current, ms);
    dragOriginMs.current = null;
    if (b - a < MIN_MS) {
      setSelStartMs(null);
      setSelEndMs(null);
      seekPreview(seg.clip, ms);
    } else {
      setSelStartMs(a);
      setSelEndMs(b);
    }
  }

  function markFromPlayhead(edge: 'start' | 'end') {
    if (!activeClip) return;
    const currentMs =
      playingClipIndex === selectedClipIdx && playheadSourceMs !== null
        ? playheadSourceMs
        : Math.round(
            activeClip.start_ms + (activeClip.end_ms - activeClip.start_ms) / 2,
          );
    const clamped = Math.max(
      activeClip.start_ms,
      Math.min(activeClip.end_ms, Math.round(currentMs)),
    );
    if (edge === 'start') {
      setSelStartMs(clamped);
      if (selEndMs === null || selEndMs <= clamped) {
        setSelEndMs(Math.min(activeClip.end_ms, clamped + 1000));
      }
    } else {
      setSelEndMs(clamped);
      if (selStartMs === null || selStartMs >= clamped) {
        setSelStartMs(Math.max(activeClip.start_ms, clamped - 1000));
      }
    }
  }

  // Local validation for immediate feedback
  const cutValidation = useMemo(() => {
    if (!activeClip || selStartMs === null || selEndMs === null) {
      return { valid: false, error: '' };
    }
    if (selEndMs <= selStartMs) {
      return { valid: false, error: 'La fine deve essere successiva all’inizio.' };
    }
    if (selEndMs - selStartMs < MIN_MS) {
      return { valid: false, error: 'Il taglio deve durare almeno 0,1 s (100 ms).' };
    }
    if (selStartMs < activeClip.start_ms || selEndMs > activeClip.end_ms) {
      return { valid: false, error: 'Il taglio deve restare dentro la clip selezionata.' };
    }
    const left = selStartMs - activeClip.start_ms;
    const right = activeClip.end_ms - selEndMs;
    if ((left > 0 && left < MIN_MS) || (right > 0 && right < MIN_MS)) {
      return {
        valid: false,
        error: 'Lascia almeno 0,1 s su ogni lato (oppure arriva al bordo della clip).',
      };
    }
    if (clips.length === 1 && left === 0 && right === 0) {
      return { valid: false, error: 'Non puoi rimuovere l’intera proposta.' };
    }
    return { valid: true, error: '' };
  }, [activeClip, selStartMs, selEndMs, clips.length]);

  const speedValidation = useMemo(() => {
    if (!activeClip) return { valid: false, error: '' };
    if (!Number.isInteger(speedPct) || speedPct < 50 || speedPct > 400) {
      return { valid: false, error: 'Inserisci una velocità intera tra 50% e 400%.' };
    }
    if (speedEndMs - speedStartMs < MIN_MS) {
      return { valid: false, error: 'Il pezzo deve durare almeno 0,1 s (100 ms).' };
    }
    if (speedStartMs < activeClip.start_ms || speedEndMs > activeClip.end_ms) {
      return { valid: false, error: 'L’intervallo deve restare dentro la clip selezionata.' };
    }
    const left = speedStartMs - activeClip.start_ms;
    const right = activeClip.end_ms - speedEndMs;
    if ((left > 0 && left < MIN_MS) || (right > 0 && right < MIN_MS)) {
      return {
        valid: false,
        error: 'Lascia almeno 0,1 s su ogni lato (oppure arriva al bordo della clip).',
      };
    }
    return { valid: true, error: '' };
  }, [activeClip, speedPct, speedStartMs, speedEndMs]);

  const defaultCutTitle = `${detail.title.slice(0, 111)} (taglio)`;
  const defaultSpeedTitle = `${detail.title.slice(0, 112)} (${speedLabel(speedPct)})`;

  async function saveNewProposal() {
    if (!activeClip) return;
    stop.current();
    setBusy(true);
    setMessage('');
    try {
      const prevIds = new Set(alternatives.map((a) => a.alternative_id));
      let updated: WorkflowState;
      if (mode === 'cut') {
        if (!cutValidation.valid || selStartMs === null || selEndMs === null) return;
        updated = await saveWorkflowAnalysis({
          session: workflow.session,
          variant: workflow.variant,
          revision: workflow.revision,
          workflow_version: workflow.workflow_version,
          phase: 'content',
          alternatives: [],
          summary: `Nuova proposta con taglio manuale da '${detail.title}' (${formatMs(selStartMs)} – ${formatMs(selEndMs)}).`,
          create_cut: {
            analysis_id: analysis.analysis_id,
            alternative_id: detail.alternative_id,
            asset_id: activeClip.asset_id,
            start_ms: selStartMs,
            end_ms: selEndMs,
            kind: cutKind,
            reason: editReason.trim() || 'Taglio manuale',
            title: editTitle.trim() || defaultCutTitle,
            ...(isFull && replaceId ? { replace_alternative_id: replaceId } : {}),
          },
        });
      } else {
        if (!speedValidation.valid) return;
        updated = await saveWorkflowAnalysis({
          session: workflow.session,
          variant: workflow.variant,
          revision: workflow.revision,
          workflow_version: workflow.workflow_version,
          phase: 'content',
          alternatives: [],
          summary: `Nuova proposta con velocità ${speedLabel(speedPct)} da '${detail.title}' (${formatMs(speedStartMs)} – ${formatMs(speedEndMs)}).`,
          create_speed: {
            analysis_id: analysis.analysis_id,
            alternative_id: detail.alternative_id,
            asset_id: activeClip.asset_id,
            start_ms: speedStartMs,
            end_ms: speedEndMs,
            speed_pct: speedPct,
            muted: speedMuted,
            reason: editReason.trim() || `Velocità ${speedLabel(speedPct)}${speedMuted ? ' (muto)' : ''}`,
            title: editTitle.trim() || defaultSpeedTitle,
            ...(isFull && replaceId ? { replace_alternative_id: replaceId } : {}),
          },
        });
      }
      query.setQueryData(['workflow-state', workflow.session, workflow.variant], updated);
      const nextAlts = updated.phases.content.analysis?.alternatives ?? [];
      const created = nextAlts.find((a) => !prevIds.has(a.alternative_id));
      setSelStartMs(null);
      setSelEndMs(null);
      setMessage(
        mode === 'cut'
          ? 'Nuova proposta salvata con il taglio. Verifica il raccordo e selezionala per proseguire.'
          : `Nuova proposta salvata a ${speedLabel(speedPct)}. Verifica ritmo e audio prima di selezionare.`,
      );
      if (created && onCreatedAlternative) {
        onCreatedAlternative(created.alternative_id);
      }
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'Salvataggio non riuscito');
    } finally {
      setBusy(false);
    }
  }

  async function restore(cut: CutItem) {
    stop.current();
    setBusy(true);
    setMessage('');
    try {
      const updated = await saveWorkflowAnalysis({
        session: workflow.session,
        variant: workflow.variant,
        revision: workflow.revision,
        workflow_version: workflow.workflow_version,
        phase: 'content',
        alternatives: [],
        summary:
          'Revisione manuale. Ripristinato il taglio ' +
          cut.cut_id +
          '. Seleziona la versione aggiornata per proseguire.',
        restore_cut: {
          analysis_id: analysis.analysis_id,
          alternative_id: detail.alternative_id,
          cut_id: cut.cut_id,
        },
      });
      query.setQueryData(
        ['workflow-state', workflow.session, workflow.variant],
        updated,
      );
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'Ripristino non riuscito');
    } finally {
      setBusy(false);
    }
  }

  function renderCut(cut: (typeof cuts)[number]) {
    const i = cut.insert_at;
    const left = i === null ? undefined : clips[i - 1];
    const right = i === null ? undefined : clips[i];
    return (
      <div key={cut.cut_id} className="cut-row">
        <strong>
          {cut.kind === 'acoustic' ? 'Pausa' : 'Taglio editoriale'} ·{' '}
          {formatMs(cut.start_ms)} – {formatMs(cut.end_ms)}
        </strong>
        {cut.text && (
          <div>
            <del>{cut.text}</del>
          </div>
        )}
        <div>{cut.reason}</div>
        <div className="cut-actions">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() =>
              play([
                {
                  ...cut,
                  start_ms: Math.max(0, cut.start_ms - 1200),
                  end_ms: cut.end_ms + 1200,
                },
              ])
            }
          >
            Ascolta originale
          </button>
          {left && right && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() =>
                play([
                  { ...left, start_ms: Math.max(left.start_ms, left.end_ms - 1500) },
                  { ...right, end_ms: Math.min(right.end_ms, right.start_ms + 1500) },
                ])
              }
            >
              Ascolta raccordo
            </button>
          )}
          {cut.restorable !== false && !detail.is_reference && i !== null && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy || disabled}
              onClick={() => restore(cut)}
            >
              Ripristina taglio
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <section className="cut-review">
      <div className="cut-review-player">
        <video
          ref={media}
          playsInline
          preload="metadata"
          aria-label="Ascolto rapido raccordi (sorgenti originali)"
        />
        <div className="cut-review-controls">
          <strong style={{ fontSize: '12.5px' }}>Traccia, tagli e velocità</strong>
          <small>
            Seleziona una clip o trascina un intervallo sulla traccia per tagliarlo o
            cambiarne la velocità in una nuova proposta.
          </small>
          <div className="cut-actions">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => play(clips, clips.map((_, i) => i))}
            >
              Riproduci clip
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => stop.current()}
            >
              Stop
            </button>
            {playheadSourceMs !== null && (
              <span className="mono wf-muted" style={{ fontSize: '11.5px', alignSelf: 'center' }}>
                {formatMs(playheadSourceMs)}
              </span>
            )}
          </div>
          {message ? (
            <div role="status" className="wf-muted">
              {message}
            </div>
          ) : null}
        </div>
      </div>

      {/* Visual timeline track (output-time widths, speed/mute badges) */}
      <div className="cut-track-wrap">
        <div className="cut-track-head">
          <span className="wf-section-label">
            Traccia montaggio · {formatMs(totalMs)} ({clips.length} clip)
          </span>
          <span className="wf-muted" style={{ fontSize: '11.5px' }}>
            {mode === 'cut'
              ? 'Trascina su una clip per scegliere il taglio'
              : 'Clicca una clip intera o trascina una parte da accelerare'}
          </span>
        </div>
        <div className="cut-track" role="group" aria-label="Traccia clip del montaggio">
          {segments.map((seg) => {
            const widthPct = totalMs > 0 ? Math.max(4, (seg.outDuration / totalMs) * 100) : 100;
            const isSelected = seg.index === selectedClipIdx;
            const hasSel =
              isSelected &&
              selStartMs !== null &&
              selEndMs !== null &&
              selEndMs > selStartMs;
            const selLeft = hasSel
              ? ((selStartMs - seg.clip.start_ms) / Math.max(1, seg.srcDuration)) * 100
              : 0;
            const selWidth = hasSel
              ? ((selEndMs - selStartMs) / Math.max(1, seg.srcDuration)) * 100
              : 0;
            const hasPlayhead =
              playingClipIndex === seg.index &&
              playheadSourceMs !== null &&
              playheadSourceMs >= seg.clip.start_ms &&
              playheadSourceMs <= seg.clip.end_ms;
            const playheadLeft = hasPlayhead
              ? ((playheadSourceMs - seg.clip.start_ms) / Math.max(1, seg.srcDuration)) * 100
              : 0;
            const cutsBefore = cuts.filter((c) => c.insert_at === seg.index);

            return (
              <div
                key={`seg-${seg.index}`}
                className="cut-track-slot"
                style={{ flexGrow: widthPct }}
              >
                {cutsBefore.length > 0 && (
                  <button
                    type="button"
                    className="cut-track-cut-marker"
                    title={`${cutsBefore.length} taglio/i a ${formatMs(seg.outStart)}`}
                    onClick={() => {
                      const c = cutsBefore[0];
                      play([
                        {
                          ...c,
                          start_ms: Math.max(0, c.start_ms - 1200),
                          end_ms: c.end_ms + 1200,
                        },
                      ]);
                    }}
                    aria-label={`Ascolta taglio prima della clip ${seg.index + 1}`}
                  />
                )}
                <div
                  className={`cut-track-clip${isSelected ? ' is-selected' : ''}${seg.speedPct !== 100 ? ' is-retimed' : ''}`}
                  onPointerDown={(e) => handleClipPointerDown(e, seg)}
                  onPointerMove={(e) => handleClipPointerMove(e, seg)}
                  onPointerUp={(e) => handleClipPointerUp(e, seg)}
                  title={`${resolveTakeLabel(seg.clip.asset_id, takes)} · ${formatMs(seg.clip.start_ms)} – ${formatMs(seg.clip.end_ms)} · ${speedLabel(seg.speedPct)}${seg.muted ? ' (muto)' : ''}`}
                >
                  <span className="cut-track-clip-label">
                    {seg.index + 1} · {formatMs(seg.clip.start_ms)}–{formatMs(seg.clip.end_ms)}
                  </span>
                  {(seg.speedPct !== 100 || seg.muted) && (
                    <span className="cut-track-badge">
                      {seg.speedPct !== 100 ? speedLabel(seg.speedPct) : ''}
                      {seg.muted ? ' muto' : ''}
                    </span>
                  )}
                  {hasSel && (
                    <div
                      className={`cut-track-selection${mode === 'speed' ? ' is-speed' : ''}`}
                      style={{ left: `${selLeft}%`, width: `${Math.max(1, selWidth)}%` }}
                    />
                  )}
                  {hasPlayhead && (
                    <div
                      className="cut-track-playhead"
                      style={{ left: `${playheadLeft}%` }}
                    />
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Unified Cut / Speed editor panel */}
      {activeClip && activeSeg && (
        <div className="cut-editor-panel">
          <div className="cut-editor-head">
            <div className="cut-mode-toggle" role="tablist" aria-label="Azione sul pezzo selezionato">
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'cut'}
                className={`cut-mode-btn${mode === 'cut' ? ' is-active' : ''}`}
                onClick={() => switchMode('cut')}
              >
                Taglia
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'speed'}
                className={`cut-mode-btn${mode === 'speed' ? ' is-active' : ''}`}
                onClick={() => switchMode('speed')}
              >
                Velocità
              </button>
            </div>

            <div className="cut-actions">
              <span className="mono wf-muted" style={{ fontSize: '11.5px', alignSelf: 'center' }}>
                Clip {selectedClipIdx + 1}: {formatMs(activeClip.start_ms)}–{formatMs(activeClip.end_ms)}
              </span>
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={disabled || busy}
                onClick={() => markFromPlayhead('start')}
              >
                Inizio qui
              </button>
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={disabled || busy}
                onClick={() => markFromPlayhead('end')}
              >
                Fine qui
              </button>
              {(selStartMs !== null || selEndMs !== null) && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={busy}
                  onClick={() => {
                    setSelStartMs(null);
                    setSelEndMs(null);
                  }}
                >
                  {mode === 'speed' ? 'Tutta la clip' : 'Azzera'}
                </button>
              )}
            </div>
          </div>

          {mode === 'speed' && (
            <div className="cut-speed-row">
              <div className="cut-speed-presets" role="group" aria-label="Preset velocità">
                {SPEED_PRESETS.map((pct) => (
                  <button
                    key={pct}
                    type="button"
                    disabled={disabled || busy}
                    className={`cut-speed-chip${speedPct === pct ? ' is-active' : ''}`}
                    onClick={() => setSpeedPct(pct)}
                  >
                    {speedLabel(pct)}
                  </button>
                ))}
              </div>
              <div className="cut-speed-summary">
                <label className="cut-speed-check">
                  <input
                    type="checkbox"
                    checked={speedMuted}
                    disabled={disabled || busy}
                    onChange={(e) => setSpeedMuted(e.target.checked)}
                  />
                  Silenzia audio del pezzo
                </label>
                <span className="mono" style={{ fontSize: '12px', color: 'var(--keep)' }}>
                  Durata: {formatMs(speedSrcMs)} → {formatMs(speedOutMs)}
                </span>
              </div>
            </div>
          )}

          <div className="cut-editor-grid">
            <label>
              {mode === 'cut' ? 'Inizio taglio (s)' : 'Inizio pezzo (s)'}
              <input
                type="number"
                step="0.05"
                min={(activeClip.start_ms / 1000).toFixed(2)}
                max={(activeClip.end_ms / 1000).toFixed(2)}
                value={
                  selStartMs !== null
                    ? (selStartMs / 1000).toFixed(2)
                    : mode === 'speed'
                      ? (activeClip.start_ms / 1000).toFixed(2)
                      : ''
                }
                placeholder={(activeClip.start_ms / 1000).toFixed(2)}
                disabled={disabled || busy}
                onChange={(e) => {
                  const v = e.target.value;
                  setSelStartMs(v === '' ? null : Math.round(Number(v) * 1000));
                }}
              />
            </label>
            <label>
              {mode === 'cut' ? 'Fine taglio (s)' : 'Fine pezzo (s)'}
              <input
                type="number"
                step="0.05"
                min={(activeClip.start_ms / 1000).toFixed(2)}
                max={(activeClip.end_ms / 1000).toFixed(2)}
                value={
                  selEndMs !== null
                    ? (selEndMs / 1000).toFixed(2)
                    : mode === 'speed'
                      ? (activeClip.end_ms / 1000).toFixed(2)
                      : ''
                }
                placeholder={(activeClip.end_ms / 1000).toFixed(2)}
                disabled={disabled || busy}
                onChange={(e) => {
                  const v = e.target.value;
                  setSelEndMs(v === '' ? null : Math.round(Number(v) * 1000));
                }}
              />
            </label>
            {mode === 'cut' ? (
              <label>
                Tipo
                <select
                  value={cutKind}
                  disabled={disabled || busy}
                  onChange={(e) => setCutKind(e.target.value as 'editorial' | 'acoustic')}
                >
                  <option value="editorial">Taglio editoriale</option>
                  <option value="acoustic">Pausa</option>
                </select>
              </label>
            ) : (
              <label>
                Velocità (%)
                <input
                  type="number"
                  min={50}
                  max={400}
                  step={5}
                  value={speedPct}
                  disabled={disabled || busy}
                  onChange={(e) => setSpeedPct(Math.round(Number(e.target.value) || 100))}
                />
              </label>
            )}
            <label>
              Titolo nuova proposta
              <input
                type="text"
                maxLength={120}
                value={editTitle}
                placeholder={mode === 'cut' ? defaultCutTitle : defaultSpeedTitle}
                disabled={disabled || busy}
                onChange={(e) => setEditTitle(e.target.value)}
              />
            </label>
            <label className="cut-editor-wide">
              Motivo
              <input
                type="text"
                maxLength={300}
                value={editReason}
                placeholder={
                  mode === 'cut'
                    ? 'Taglio manuale'
                    : `Velocità ${speedLabel(speedPct)}${speedMuted ? ' (muto)' : ''}`
                }
                disabled={disabled || busy}
                onChange={(e) => setEditReason(e.target.value)}
              />
            </label>
            {isFull && (
              <label className="cut-editor-wide">
                Limite 4 proposte raggiunto
                <select
                  value={replaceId}
                  disabled={disabled || busy}
                  onChange={(e) => setReplaceId(e.target.value)}
                >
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

          {mode === 'cut' && cutValidation.error && (
            <p className="cut-editor-error" role="alert">
              {cutValidation.error}
            </p>
          )}
          {mode === 'speed' && speedValidation.error && (
            <p className="cut-editor-error" role="alert">
              {speedValidation.error}
            </p>
          )}

          <div className="cut-actions">
            {mode === 'cut' ? (
              <>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!cutValidation.valid || selStartMs === null || selEndMs === null}
                  onClick={() =>
                    play(
                      [{ ...activeClip, start_ms: selStartMs!, end_ms: selEndMs! }],
                      [selectedClipIdx],
                    )
                  }
                >
                  Ascolta selezione
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!cutValidation.valid || selStartMs === null || selEndMs === null}
                  onClick={() => {
                    const seq: ClipRange[] = [];
                    const idxs: number[] = [];
                    if (selStartMs! > activeClip.start_ms) {
                      seq.push({
                        ...activeClip,
                        start_ms: Math.max(activeClip.start_ms, selStartMs! - 1500),
                        end_ms: selStartMs!,
                      });
                      idxs.push(selectedClipIdx);
                    }
                    if (selEndMs! < activeClip.end_ms) {
                      seq.push({
                        ...activeClip,
                        start_ms: selEndMs!,
                        end_ms: Math.min(activeClip.end_ms, selEndMs! + 1500),
                      });
                      idxs.push(selectedClipIdx);
                    }
                    if (seq.length) play(seq, idxs);
                  }}
                >
                  Anteprima raccordo
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn btn-sm"
                disabled={!speedValidation.valid}
                onClick={() =>
                  play(
                    [{ ...activeClip, start_ms: speedStartMs, end_ms: speedEndMs }],
                    [selectedClipIdx],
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
              disabled={
                busy ||
                disabled ||
                (mode === 'cut' ? !cutValidation.valid : !speedValidation.valid)
              }
              onClick={saveNewProposal}
            >
              Salva come nuova proposta
            </button>
          </div>
        </div>
      )}

      {review && (
        <>
          <h3 className="wf-section-label">Tagli e confini ASR ({cuts.length})</h3>
          <small>
            {review.verified_timing
              ? 'Confini controllati sui tempi ASR. Verifica anche in ascolto.'
              : 'Tempi ASR incerti o incompleti. Verifica in ascolto.'}
          </small>
          {cuts.length > 0 && (
            <p style={{ margin: 0, fontSize: '12px', color: 'var(--muted)' }}>
              Ripristina salva una nuova analisi. La scelta attiva rimane invariata finché
              non selezioni la revisione.
            </p>
          )}
          {clips.map((clip, i) => (
            <div key={i}>
              {cuts
                .filter((c) => c.insert_at === i)
                .sort((a, b) => a.start_ms - b.start_ms)
                .map(renderCut)}
              <div className="cut-clip-text-row">
                <button
                  type="button"
                  className={`btn btn-sm ${selectedClipIdx === i ? 'btn-outline' : 'btn-ghost'}`}
                  onClick={() => {
                    selectClip(i);
                    play([clip], [i]);
                  }}
                >
                  ▶ {formatMs(clip.start_ms)}
                </button>
                {(clip.speed_pct && clip.speed_pct !== 100) || clip.muted ? (
                  <button
                    type="button"
                    className="pill pill-accent cut-speed-pill"
                    onClick={() => {
                      selectClip(i);
                      switchMode('speed');
                    }}
                    title="Modifica velocità di questa clip"
                  >
                    {speedLabel(clip.speed_pct ?? 100)}
                    {clip.muted ? ' · muto' : ''}
                  </button>
                ) : null}
                <span>{review.clip_texts[i] || 'Trascrizione temporizzata non disponibile'}</span>
              </div>
            </div>
          ))}
          {cuts
            .filter((c) => c.insert_at === null || c.insert_at === clips.length)
            .map(renderCut)}
          {review.edges.map((e, i) => (
            <small key={i}>
              {formatMs(e.output_ms)} · {e.status} · {e.reason}
            </small>
          ))}
        </>
      )}
    </section>
  );
}
