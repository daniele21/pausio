import { useEffect, useRef, useState } from 'react';
import { advancedEditorUrl, mediaStreamUrl } from '../api/client';
import type {
  JobState,
  ProjectSummary,
  TakeItem,
  WorkflowBranchChoicesResult,
  WorkflowState,
} from '../api/types';
import { formatMs } from '../utils/format';
import { QuickCutDrawer } from './QuickCutDrawer';
import { QuickCutBanner, type QuickCutUndoState } from './QuickCutBanner';
import { SoundTimelineDrawer } from './SoundTimelineDrawer';
import { ChoiceMonitor, DeliveryQuality, ReviewSummary } from './ReviewSummary';
import { UpperTitles } from './UpperTitles';
import './reviewSummary.css';

interface ReviewWorkspaceProps {
  mode?: 'finish' | 'delivery' | 'classic';
  initialTool?: 'sound' | 'cut' | null;
  onToolHandled?: () => void;
  onGoToDelivery?: () => void;
  workflow: WorkflowState;
  takes: TakeItem[];
  project: ProjectSummary | null;
  job: JobState;
  busy: boolean;
  onApplyWorkflow: (choice?: { analysisId: string; alternativeId: string }) => void;
  onBranchVideoChoices?: () => Promise<WorkflowBranchChoicesResult>;
  onSelectVariant?: (nextVariant: string) => void;
  onGeneratePreview: () => void;
  onApproveMontage: () => void;
  onExportVideo: () => void;
  onGoToPhase: (phase: 'content' | 'audio' | 'video') => void;
}

export function ReviewWorkspace({
  mode = 'classic',
  initialTool,
  onToolHandled,
  onGoToDelivery,
  workflow,
  takes,
  project,
  job,
  busy,
  onApplyWorkflow,
  onBranchVideoChoices,
  onSelectVariant,
  onGeneratePreview,
  onApproveMontage,
  onExportVideo,
  onGoToPhase,
}: ReviewWorkspaceProps) {
  const [quickCutOpen, setQuickCutOpen] = useState(false);
  const [soundDrawerOpen, setSoundDrawerOpen] = useState(false);
  const [playerTimeMs, setPlayerTimeMs] = useState(0);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [undoNotice, setUndoNotice] = useState<(QuickCutUndoState & { appliedRevision: number }) | null>(null);
  const [branchedVariants, setBranchedVariants] = useState<
    WorkflowBranchChoicesResult['created']
  >([]);
  const { content, audio, video, review } = workflow.phases;
  const audioClipsCount = project?.audio_clips?.length ?? 0;
  const videoChoices = video.selection?.video_choices ?? [];
  const allSelected = Boolean(
    content.selection && audio.selection && video.selection,
  );
  const revision = project?.revision ?? workflow.revision;
  const hasClips = (project?.clips.length ?? 0) > 0;
  const previewReady = Boolean(project?.preview_ready ?? review.preview_ready);
  const approved = Boolean(project?.approved ?? review.approved);
  const exportReady = Boolean(project?.export_ready ?? review.export_ready);
  const isJobRunning = job.status === 'running' || job.status === 'queued';
  const synced = Boolean(project && project.revision === workflow.revision);
  const blocked = busy || isJobRunning || !synced;
  const [trial, setTrial] = useState('');
  const [failedUrl, setFailedUrl] = useState('');
  const [duration, setDuration] = useState<{ url: string; ms: number } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const scope = JSON.stringify([workflow.session, workflow.variant, revision, workflow.workflow_version]);
  const [selectedChoiceKey, setSelectedChoiceKey] = useState('');
  const comparing = trial === scope && videoChoices.length > 1 && synced;
  const activeVideoChoice = (comparing || !hasClips
    ? videoChoices.find((c) => JSON.stringify([scope, c.analysis_id, c.alternative_id]) === selectedChoiceKey)
    : undefined) ?? videoChoices[0];
  useEffect(() => {
    if (!initialTool || !hasClips || blocked) return;
    if (videoRef.current) {
      videoRef.current.pause();
      setPlayerTimeMs(Math.round(videoRef.current.currentTime * 1000));
    }
    setTrial('');
    setSoundDrawerOpen(initialTool === 'sound');
    setQuickCutOpen(initialTool === 'cut' && !approved);
    onToolHandled?.();
  }, [initialTool, hasClips, blocked, approved, onToolHandled]);

  const previewUrl = previewReady
    ? mediaStreamUrl(workflow.session, workflow.variant, 'preview', revision)
    : '';
  const unavailable = previewReady && failedUrl === previewUrl;
  const playable = previewReady && !unavailable;
  const generate = () => {
    setFailedUrl('');
    setDuration(null);
    setAttempt((value) => value + 1);
    onGeneratePreview();
  };
  const apply = () => {
    if (blocked || !allSelected || approved) return;
    if (hasClips && !window.confirm('Ricreare la bozza con questa proposta? I tagli e i suoni modificati a mano potrebbero essere sostituiti.')) return;
    onApplyWorkflow(activeVideoChoice ? {
      analysisId: activeVideoChoice.analysis_id,
      alternativeId: activeVideoChoice.alternative_id,
    } : undefined);
  };
  const exportUrl = exportReady
    ? mediaStreamUrl(workflow.session, workflow.variant, 'export', revision)
    : '';

  const origin =
    video.selection?.content_alternative_id ??
    audio.selection?.content_alternative_id;
  const contentTitle =
    content.analysis?.alternatives.find(
      (a) => a.alternative_id === (origin ?? content.selection?.alternative_id),
    )?.title ?? content.selection?.title;

  const audioTitle =
    audio.selection?.video_sources?.find(
      (x) => x.content_alternative_id === origin,
    )?.title ??
    audio.analysis?.alternatives.find(
      (a) => a.alternative_id === audio.selection?.alternative_id,
    )?.title ??
    audio.selection?.title;

  const videoChoicesCount = video.selection?.video_choices?.length ?? 0;
  const videoTitleBase =
    video.analysis?.alternatives.find(
      (a) => a.alternative_id === video.selection?.alternative_id,
    )?.title ?? video.selection?.title;
  const videoTitle =
    videoTitleBase && videoChoicesCount > 1
      ? `${videoTitleBase} (+${videoChoicesCount - 1})`
      : videoTitleBase;

  const options = (
    <div className="pr-options">
      <section
        className="wf-review-summary-strip"
        aria-label="Riepilogo scelte bloccate"
      >
        <button
          type="button"
          className="wf-review-chip"
          onClick={() => onGoToPhase('content')}
        >
          <span className="wf-review-chip-label">1 · Montaggio</span>
          <span className="wf-review-chip-val">
            {contentTitle || 'In attesa'}
          </span>
          <span className="wf-review-chip-edit">Modifica</span>
        </button>

        <button
          type="button"
          className="wf-review-chip"
          onClick={() => onGoToPhase('audio')}
        >
          <span className="wf-review-chip-label">2 · Audio</span>
          <span className="wf-review-chip-val">
            {audioTitle || 'In attesa'}
          </span>
          <span className="wf-review-chip-edit">Modifica</span>
        </button>

        <button
          type="button"
          className="wf-review-chip"
          onClick={() => onGoToPhase('video')}
        >
          <span className="wf-review-chip-label">3 · Video</span>
          <span className="wf-review-chip-val">
            {videoTitle || 'In attesa'}
          </span>
          <span className="wf-review-chip-edit">Modifica</span>
        </button>
      </section>

      {hasClips && allSelected && !approved && (
        <button type="button" className="btn btn-outline btn-sm" disabled={blocked} onClick={apply}>
          Riapplica {activeVideoChoice?.title || videoTitleBase || 'le scelte'} alla bozza
        </button>
      )}
      <a className="btn btn-ghost btn-sm" href={advancedEditorUrl(workflow.session, workflow.variant)}>
        Apri Editor avanzato
      </a>
    </div>
  );

  const alternatives = (
    <div className="pr-options">
      {videoChoices.length > 1 ? (
        <section className="wf-review-multichoice" aria-label="Proposte video">
          <div className="wf-review-multichoice-head">
            <div>
              <p className="wf-eyebrow" style={{ margin: 0 }}>
                {videoChoices.length} proposte video
              </p>
              <p className="wf-muted" style={{ margin: '2px 0 0', fontSize: '12px' }}>
                {comparing ? 'Cambia proposta mantenendo la posizione del video.' : 'Scegli quale proposta applicare.'} Le varianti sono copie indipendenti.
              </p>
            </div>
            {onBranchVideoChoices ? (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={blocked}
                onClick={() => {
                  if (!window.confirm('Creare copie indipendenti delle proposte selezionate? Per confrontarle puoi restare nel montaggio corrente.')) return;
                  void onBranchVideoChoices().then((res) => {
                    setBranchedVariants(res.created);
                  }).catch(() => { /* App shows the mutation error. */ });
                }}
              >
                Crea {videoChoices.length} varianti separate
              </button>
            ) : null}
          </div>

          <div className="wf-review-multichoice-pills" role="group" aria-label="Confronta proposte video">
            {videoChoices.map((choice, idx) => {
              const key = JSON.stringify([scope, choice.analysis_id, choice.alternative_id]);
              const isSelected = activeVideoChoice === choice;
              return (
                <button
                  key={key}
                  type="button"
                  aria-pressed={isSelected}
                  className={`wf-source-pill${isSelected ? ' is-active' : ''}`}
                  disabled={blocked}
                  onClick={() => setSelectedChoiceKey(key)}
                >
                  {idx === 0 ? <span className="pill pill-accent">★ Preferita</span> : null}
                  <span>{choice.title || choice.alternative_id}</span>
                </button>
              );
            })}
            {comparing && activeVideoChoice && !approved ? (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={blocked || !allSelected}
                onClick={apply}
              >
                Applica «{activeVideoChoice.title || activeVideoChoice.alternative_id}» qui
              </button>
            ) : null}
          </div>

          {branchedVariants.length > 0 ? (
            <div className="wf-review-branched-row">
              <span className="wf-muted" style={{ fontSize: '12px' }}>
                Varianti create:
              </span>
              {branchedVariants.map((item) => (
                <button
                  key={item.variant}
                  type="button"
                  className="btn btn-outline btn-sm"
                  onClick={() => onSelectVariant?.(item.variant)}
                >
                  Apri {item.variant} →
                </button>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

    </div>
  );

  return (
    <div className={`wf-workspace pr-review${mode === 'classic' ? '' : ' pr-guided'}`}>
      <div className="wf-phase-head">
        {mode === 'classic' && <p className="wf-eyebrow">Fase 4 · Revisione e consegna</p>}
        <h1 className="wf-page-title">
          {mode === 'finish' ? 'Rifinisci il montaggio'
            : mode === 'delivery' ? 'Controlla e consegna'
            : <>Applica, guarda e <em>conferma il montaggio</em></>}
        </h1>
      </div>

      {review.stale_reason ? (
        <div className="wf-banner wf-banner-warn wf-banner-compact" role="alert">
          <span className="wf-banner-text">
            <strong>Attenzione:</strong> {review.stale_reason}
          </span>
        </div>
      ) : null}

      <QuickCutBanner
        workflow={workflow}
        revision={revision}
        notice={synced && !approved && !blocked && undoNotice?.appliedRevision === revision ? undoNotice : null}
        onDismiss={() => setUndoNotice(null)}
      />

      {job.status === 'error' && (job.kind === 'preview' || job.kind === 'export') &&
        job.session === workflow.session && job.variant === workflow.variant && job.revision === revision &&
        <div className="wf-banner wf-banner-error" role="alert">
          {job.kind === 'preview' ? 'Anteprima non riuscita. ' : 'Esportazione non riuscita. '}
          {job.error || 'Riprova.'}
        </div>}
      {isJobRunning ? (
        <div className="wf-banner wf-banner-info wf-banner-compact" role="status">
          <span
            className="wf-banner-text"
            style={{ display: 'flex', alignItems: 'center', gap: '10px' }}
          >
            <span className="wf-spinner" aria-hidden="true" />
            {job.kind === 'preview'
              ? 'Generazione anteprima video in corso…'
              : job.kind === 'export'
                ? 'Esportazione MP4 finale in corso…'
                : `Elaborazione in corso (${job.kind})…`}
          </span>
        </div>
      ) : null}

      <section className="wf-review-split" aria-label="Anteprima e consegna">
        <div className="wf-card wf-review-monitor">
          {comparing && activeVideoChoice ? (
            <div
              onTimeUpdateCapture={(e) => {
                if (e.target instanceof HTMLVideoElement) setPlayerTimeMs(Math.round(e.target.currentTime * 1000));
              }}
              onLoadedMetadataCapture={(e) => {
                if (e.target instanceof HTMLVideoElement && Number.isFinite(e.target.duration)) {
                  e.target.currentTime = Math.min(e.target.duration, playerTimeMs / 1000);
                }
              }}
            >
              <ChoiceMonitor
                key={JSON.stringify([scope, activeVideoChoice.analysis_id, activeVideoChoice.alternative_id])}
                workflow={workflow}
                choice={activeVideoChoice}
                revision={revision}
              />
            </div>
          ) : <>
          <div className="wf-card-header" style={{ marginBottom: '10px' }}>
            <div>
              <p className="wf-eyebrow">{hasClips ? 'Anteprima del montaggio salvato' : 'Anteprima'}</p>
              <h2 className="wf-card-title" style={{ fontSize: '15.5px' }}>
                {project && hasClips ? (
                  <>
                    Corpo <span className="mono">{formatMs(project.duration_ms)}</span>{' '}
                    ·{' '}
                    <span className="tabular">{project.clips.length} clip</span>
                    {' · rev '}
                    <span className="mono">{revision}</span>
                  </>
                ) : (
                  'Anteprima montaggio'
                )}
              </h2>
            </div>
            <div className="wf-alt-badges">
              <span className={`pill ${playable ? 'pill-keep' : 'pill-muted'}`}>
                {playable ? 'Pronta' : unavailable ? 'Errore' : 'Da generare'}
              </span>
              {hasClips && mode !== 'finish' ? (
                <>
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    disabled={blocked || approved}
                    onClick={() => { videoRef.current?.pause(); setQuickCutOpen(true); }}
                  >
                    ✂ Taglia / Velocità
                  </button>
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    disabled={blocked}
                    onClick={() => {
                      if (videoRef.current) {
                        videoRef.current.pause();
                        setPlayerTimeMs(Math.round(videoRef.current.currentTime * 1000));
                      }
                      setSoundDrawerOpen(true);
                    }}
                  >
                    ♪ Suoni ({audioClipsCount})
                  </button>
                </>
              ) : null}
            </div>
          </div>

          {playable ? (
            <div className="wf-video-frame">
              <video
                ref={videoRef}
                key={previewUrl + ':' + attempt}
                onError={() => setFailedUrl(previewUrl)}
                onLoadedMetadata={(e) => {
                  const el = e.currentTarget;
                  if (!Number.isFinite(el.duration)) return;
                  setDuration({ url: previewUrl, ms: Math.round(el.duration * 1000) });
                  el.currentTime = Math.min(el.duration, playerTimeMs / 1000);
                }}
                controls
                playsInline
                preload="metadata"
                src={previewUrl}
                onTimeUpdate={(e) => setPlayerTimeMs(Math.round(e.currentTarget.currentTime * 1000))}
                onSeeked={(e) => setPlayerTimeMs(Math.round(e.currentTarget.currentTime * 1000))}
              />
            </div>
          ) : (
            <div
              className="wf-video-frame"
              style={{ padding: '24px', textAlign: 'center' }}
            >
              <p className="wf-muted" style={{ margin: 0, maxWidth: '320px' }}>
                {unavailable ? 'Impossibile riprodurre il video. Riprova o rigenera l’anteprima.'
                  : hasClips
                  ? 'Premi «Genera anteprima» per renderizzare la bozza e controllarla qui.'
                  : 'Completa e applica le 3 fasi (Montaggio, Audio, Video) per generare l’anteprima.'}
              </p>
            </div>
          )}


          {playable && duration?.url === previewUrl && duration.ms > 6000 && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => {
              if (videoRef.current) videoRef.current.currentTime = (duration.ms - 6000) / 1000;
            }}>Vai agli ultimi 6 secondi</button>
          )}
          {unavailable && <button className="btn btn-outline btn-sm" type="button" onClick={() => setFailedUrl('')}>
            Riprova riproduzione
          </button>}
          </>}
        </div>

        <div className="wf-review-checklist" aria-label="Passi di consegna">
          {!synced && <p role="status" className="pr-info">In attesa della versione aggiornata del montaggio…</p>}
          {hasClips && project && (
            <ReviewSummary
              project={project}
              preference={videoChoices[0]?.title || videoTitleBase}
              comparing={comparing}
              duration={playable && duration?.url === previewUrl ? formatMs(duration.ms) : undefined}
              onToggle={() => {
                setDuration(null);
                setTrial(comparing ? '' : scope);
              }}
              canCompare={videoChoices.length > 1 && synced}
            />
          )}
          {comparing || (!hasClips && videoChoices.length > 1) ? alternatives : null}
          {!comparing && <>
            {!hasClips && (
              <div className="wf-review-step-row is-current">
                <div>
                  <h2 className="pr-step-title">Applica al montaggio</h2>
                  <p className="pr-info">{allSelected ? 'Crea la bozza dalle scelte salvate.' : 'Completa le scelte di montaggio, audio e video.'}</p>
                </div>
                <button className="btn btn-primary btn-sm" type="button" disabled={blocked || !allSelected || approved} onClick={apply}>
                  Applica{activeVideoChoice ? ' «' + (activeVideoChoice.title || activeVideoChoice.alternative_id) + '»' : ''}
                </button>
              </div>
            )}
            {mode !== 'delivery' && project && hasClips && (
              <UpperTitles key={revision} project={project} session={workflow.session}
                variant={workflow.variant} busy={blocked} cursor={playerTimeMs} />
            )}
            {hasClips && !playable && (
              <div className={`wf-review-step-row ${approved ? '' : 'is-current'}`}>
                <div>
                  <h2 className="pr-step-title">Genera anteprima</h2>
                  <p className="pr-info">Controlla tagli, audio e grafiche insieme.</p>
                </div>
                <button className={`btn btn-sm ${approved ? 'btn-outline' : 'btn-primary'}`} type="button" disabled={blocked} onClick={generate}>
                  {isJobRunning && job.kind === 'preview' ? 'Rendering…' : unavailable ? 'Rigenera' : 'Genera'}
                </button>
              </div>
            )}
            {mode === 'delivery' && hasClips && playable && duration?.url === previewUrl &&
              !blocked && (
              <DeliveryQuality workflow={workflow} attempt={attempt} />
            )}
            {hasClips && (playable || approved) && (
              mode === 'finish' && onGoToDelivery ? (
                <button type="button" className="btn btn-primary" disabled={blocked} onClick={onGoToDelivery}>Vai alla consegna</button>
              ) : approved ? (
                <div className="wf-review-step-row is-current">
                  <div>
                    <h2 className="pr-step-title">{exportReady ? 'MP4 pronto' : 'Esporta MP4'}</h2>
                    <p className="pr-info">Montaggio confermato · rev {revision}</p>
                  </div>
                  {exportReady ? (
                    <a className="btn btn-keep btn-sm" href={exportUrl} download={`pausio-${workflow.variant}.mp4`}>Scarica MP4</a>
                  ) : (
                    <button className="btn btn-primary btn-sm" type="button" disabled={blocked} onClick={onExportVideo}>
                      {isJobRunning && job.kind === 'export' ? 'Esportazione…' : 'Esporta MP4'}
                    </button>
                  )}
                </div>
              ) : (
                <div className="wf-review-step-row is-current">
                  <div>
                    <h2 className="pr-step-title">Conferma montaggio</h2>
                    <p className="pr-info">Guarda l’anteprima prima di confermare. La conferma blocca le modifiche alla revisione {revision} e abilita l’esportazione.</p>
                  </div>
                  <button className="btn btn-primary btn-sm" type="button" disabled={blocked || duration?.url !== previewUrl} onClick={onApproveMontage}>
                    Conferma
                  </button>
                </div>
              )
            )}
            <details className="pr-fold" open={!hasClips && !allSelected}>
              <summary>Scelte e strumenti avanzati</summary>
              {options}
              <div className="pr-actions">
                {playable && <button type="button" className="btn btn-outline btn-sm" disabled={blocked} onClick={generate}>Rigenera anteprima</button>}
                {approved && exportReady && <button type="button" className="btn btn-outline btn-sm" disabled={blocked} onClick={onExportVideo}>Esporta MP4</button>}
              </div>
            </details>
          </>}
        </div>
      </section>
      {project && hasClips ? (
        <>
          <QuickCutDrawer
            open={quickCutOpen && !approved}
            onClose={() => setQuickCutOpen(false)}
            step="review"
            workflow={workflow}
            takes={takes}
            clips={project.clips.map((c) => ({
              asset_id: c.source.sha256,
              start_ms: c.start_ms,
              end_ms: c.end_ms,
              reason: c.source.filename,
              speed_pct: c.speed_pct,
              muted: c.muted,
            }))}
            projectClips={project.clips}
            contextTitle={`Montaggio finale (rev ${revision})`}
            onSaved={({ commandsCount }) => {
              setUndoNotice({
                phase: 'review',
                appliedRevision: revision + (commandsCount ?? 1),
                commandsCount,
                text: 'Modifica applicata al montaggio finale.',
              });
            }}
          />
          <SoundTimelineDrawer
            open={soundDrawerOpen}
            onClose={() => setSoundDrawerOpen(false)}
            workflow={workflow}
            project={project}
            playerTimeMs={playerTimeMs}
            onSeekPlayer={(ms) => {
              setPlayerTimeMs(ms);
              if (videoRef.current && Number.isFinite(ms)) {
                videoRef.current.currentTime = ms / 1000;
              }
            }}
            onChanged={(text) => {
              setUndoNotice({
                phase: 'review',
                appliedRevision: revision + 1,
                commandsCount: 1,
                text,
              });
            }}
          />
        </>
      ) : null}
    </div>
  );
}
