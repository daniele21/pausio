import { useState } from 'react';
import { advancedEditorUrl, mediaStreamUrl } from '../api/client';
import type { JobState, ProjectSummary, TakeItem, WorkflowState } from '../api/types';
import { formatMs } from '../utils/format';
import { QuickCutDrawer } from './QuickCutDrawer';
import { QuickCutBanner, type QuickCutUndoState } from './QuickCutBanner';

interface ReviewWorkspaceProps {
  workflow: WorkflowState;
  takes: TakeItem[];
  project: ProjectSummary | null;
  job: JobState;
  busy: boolean;
  onApplyWorkflow: () => void;
  onGeneratePreview: () => void;
  onApproveMontage: () => void;
  onExportVideo: () => void;
  onGoToPhase: (phase: 'content' | 'audio' | 'video') => void;
}

export function ReviewWorkspace({
  workflow,
  takes,
  project,
  job,
  busy,
  onApplyWorkflow,
  onGeneratePreview,
  onApproveMontage,
  onExportVideo,
  onGoToPhase,
}: ReviewWorkspaceProps) {
  const [quickCutOpen, setQuickCutOpen] = useState(false);
  const [undoNotice, setUndoNotice] = useState<QuickCutUndoState | null>(null);
  const { content, audio, video, review } = workflow.phases;
  const allSelected = Boolean(
    content.selection && audio.selection && video.selection,
  );
  const revision = project?.revision ?? workflow.revision;
  const hasClips = (project?.clips.length ?? 0) > 0;
  const previewReady = Boolean(project?.preview_ready ?? review.preview_ready);
  const approved = Boolean(project?.approved ?? review.approved);
  const exportReady = Boolean(project?.export_ready ?? review.export_ready);
  const isJobRunning = job.status === 'running';

  const previewUrl = previewReady
    ? mediaStreamUrl(workflow.session, workflow.variant, 'preview', revision)
    : '';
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

  const videoTitle =
    video.analysis?.alternatives.find(
      (a) => a.alternative_id === video.selection?.alternative_id,
    )?.title ?? video.selection?.title;

  // Highlight only the single next required action
  const currentStep: 'apply' | 'preview' | 'approve' | 'export' | 'done' =
    !hasClips
      ? 'apply'
      : !previewReady
        ? 'preview'
        : !approved
          ? 'approve'
          : !exportReady
            ? 'export'
            : 'done';

  return (
    <div className="wf-workspace">
      <div className="wf-phase-head">
        <p className="wf-eyebrow">Fase 4 · Revisione e consegna</p>
        <h1 className="wf-page-title">
          Applica, guarda e <em>conferma il montaggio</em>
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
        notice={undoNotice}
        onDismiss={() => setUndoNotice(null)}
      />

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

      {/* Layer 1: single compact choices strip */}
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

      {/* Layer 2: 2-column player + linear 4-step checklist */}
      <section className="wf-review-split" aria-label="Anteprima e consegna">
        <div className="wf-card wf-review-monitor">
          <div className="wf-card-header" style={{ marginBottom: '10px' }}>
            <div>
              <p className="wf-eyebrow">Monitor anteprima</p>
              <h2 className="wf-card-title" style={{ fontSize: '15.5px' }}>
                {project ? (
                  <>
                    <span className="mono">{formatMs(project.duration_ms)}</span>{' '}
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
              <span className={`pill ${previewReady ? 'pill-keep' : 'pill-muted'}`}>
                {previewReady ? 'Pronta' : 'Da generare'}
              </span>
              {hasClips && !approved ? (
                <button
                  type="button"
                  className="btn btn-outline btn-sm"
                  disabled={busy}
                  onClick={() => setQuickCutOpen(true)}
                >
                  ✂ Taglia / Velocità
                </button>
              ) : null}
            </div>
          </div>

          {previewReady ? (
            <div className="wf-video-frame">
              <video
                key={previewUrl}
                controls
                playsInline
                preload="metadata"
                src={previewUrl}
              />
            </div>
          ) : (
            <div
              className="wf-video-frame"
              style={{ padding: '24px', textAlign: 'center' }}
            >
              <p className="wf-muted" style={{ margin: 0, maxWidth: '320px' }}>
                {hasClips
                  ? 'Premi «Genera anteprima» per renderizzare la bozza e controllarla qui.'
                  : 'Completa e applica le 3 fasi (Montaggio, Audio, Video) per generare l’anteprima.'}
              </p>
            </div>
          )}

          <div className="wf-footer-links">
            <span className="wf-muted" style={{ fontSize: '12px' }}>
              Serve rifinire a mano tagli o livelli?
            </span>
            <a
              className="btn btn-ghost btn-sm"
              href={advancedEditorUrl(workflow.session, workflow.variant)}
            >
              Apri Editor avanzato
            </a>
          </div>
        </div>

        <div className="wf-review-checklist" aria-label="Passi di consegna">
          <div className={`wf-review-step-row ${hasClips ? 'is-complete' : currentStep === 'apply' ? 'is-current' : ''}`}>
            <div style={{ minWidth: 0 }}>
              <div className="wf-review-step-title">
                <span className="wf-eyebrow" style={{ margin: 0 }}>1</span>
                <strong>Applica al montaggio</strong>
                {hasClips ? <span className="pill pill-keep">✓</span> : null}
              </div>
              <p className="wf-muted" style={{ margin: '2px 0 0', fontSize: '12px' }}>
                Crea una bozza reversibile in <span className="mono">ProjectTape</span>.
              </p>
            </div>
            <button
              type="button"
              className={`btn btn-sm ${currentStep === 'apply' ? 'btn-primary' : 'btn-outline'}`}
              disabled={busy || isJobRunning || !allSelected || approved}
              onClick={onApplyWorkflow}
            >
              Applica
            </button>
          </div>

          <div className={`wf-review-step-row ${previewReady ? 'is-complete' : currentStep === 'preview' ? 'is-current' : ''}`}>
            <div style={{ minWidth: 0 }}>
              <div className="wf-review-step-title">
                <span className="wf-eyebrow" style={{ margin: 0 }}>2</span>
                <strong>Genera anteprima</strong>
                {previewReady ? <span className="pill pill-keep">✓</span> : null}
              </div>
              <p className="wf-muted" style={{ margin: '2px 0 0', fontSize: '12px' }}>
                Render deterministico locale di tagli, audio e grafiche.
              </p>
            </div>
            <button
              type="button"
              className={`btn btn-sm ${currentStep === 'preview' ? 'btn-primary' : 'btn-outline'}`}
              disabled={busy || isJobRunning || !hasClips}
              onClick={onGeneratePreview}
            >
              {isJobRunning && job.kind === 'preview'
                ? 'Rendering…'
                : previewReady
                  ? 'Rigenera'
                  : 'Genera'}
            </button>
          </div>

          <div className={`wf-review-step-row ${approved ? 'is-complete' : currentStep === 'approve' ? 'is-current' : ''}`}>
            <div style={{ minWidth: 0 }}>
              <div className="wf-review-step-title">
                <span className="wf-eyebrow" style={{ margin: 0 }}>3 · Solo autore</span>
                <strong>Conferma montaggio</strong>
                {approved ? <span className="pill pill-keep">✓</span> : null}
              </div>
              <p className="wf-muted" style={{ margin: '2px 0 0', fontSize: '12px' }}>
                {approved
                  ? 'Montaggio confermato. Pronto per esportare.'
                  : 'Sblocca l’esportazione finale MP4.'}
              </p>
            </div>
            <button
              type="button"
              className={`btn btn-sm ${approved ? 'btn-keep' : currentStep === 'approve' ? 'btn-primary' : 'btn-outline'}`}
              disabled={busy || isJobRunning || !hasClips || approved}
              onClick={onApproveMontage}
            >
              {approved ? 'Confermato ✓' : 'Conferma'}
            </button>
          </div>

          <div className={`wf-review-step-row ${exportReady ? 'is-complete' : currentStep === 'export' ? 'is-current' : ''}`}>
            <div style={{ minWidth: 0 }}>
              <div className="wf-review-step-title">
                <span className="wf-eyebrow" style={{ margin: 0 }}>4</span>
                <strong>Esporta MP4</strong>
                {exportReady ? <span className="pill pill-keep">✓</span> : null}
              </div>
              <p className="wf-muted" style={{ margin: '2px 0 0', fontSize: '12px' }}>
                Render finale dagli originali immutabili.
              </p>
            </div>
            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              <button
                type="button"
                className={`btn btn-sm ${currentStep === 'export' ? 'btn-primary' : 'btn-outline'}`}
                disabled={busy || isJobRunning || !approved}
                onClick={onExportVideo}
              >
                {isJobRunning && job.kind === 'export'
                  ? 'Esportazione…'
                  : 'Esporta MP4'}
              </button>
              {exportReady ? (
                <a
                  className="btn btn-keep btn-sm"
                  href={exportUrl}
                  download={`pausio-${workflow.variant}.mp4`}
                >
                  Scarica MP4
                </a>
              ) : null}
            </div>
          </div>
        </div>
      </section>
      {project && hasClips && !approved ? (
        <QuickCutDrawer
          open={quickCutOpen}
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
              commandsCount,
              text: 'Modifica applicata al montaggio finale.',
            });
          }}
        />
      ) : null}
    </div>
  );
}
