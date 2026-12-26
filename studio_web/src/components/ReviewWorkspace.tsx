import { advancedEditorUrl, mediaStreamUrl } from '../api/client';
import type { JobState, ProjectSummary, WorkflowState } from '../api/types';
import { formatMs } from '../utils/format';

interface ReviewWorkspaceProps {
  workflow: WorkflowState;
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
  project,
  job,
  busy,
  onApplyWorkflow,
  onGeneratePreview,
  onApproveMontage,
  onExportVideo,
  onGoToPhase,
}: ReviewWorkspaceProps) {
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

  const origin = video.selection?.content_alternative_id ?? audio.selection?.content_alternative_id;
  const contentTitle =
    content.analysis?.alternatives.find(
      (a) => a.alternative_id === (origin ?? content.selection?.alternative_id),
    )?.title ?? content.selection?.title;

  const audioTitle = audio.selection?.video_sources?.find(x => x.content_alternative_id === origin)?.title ??
    audio.analysis?.alternatives.find(
      (a) => a.alternative_id === audio.selection?.alternative_id,
    )?.title ?? audio.selection?.title;

  const videoTitle =
    video.analysis?.alternatives.find(
      (a) => a.alternative_id === video.selection?.alternative_id,
    )?.title ?? video.selection?.title;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      <div>
        <p className="wf-eyebrow">Fase 4 · Revisione e consegna</p>
        <h1 className="wf-page-title">
          Applica, guarda e <em>conferma il montaggio</em>
        </h1>
        <p className="wf-secondary" style={{ marginTop: '6px', maxWidth: '720px' }}>
          Solo l’autore può confermare il montaggio ed esportare il file finale
          MP4. Ogni applicazione crea una bozza reversibile in{' '}
          <span className="mono">ProjectTape</span>.
        </p>
      </div>

      {review.stale_reason ? (
        <div className="wf-banner wf-banner-warn" role="alert">
          <span className="wf-banner-text">
            <strong>Attenzione:</strong> {review.stale_reason}
          </span>
        </div>
      ) : null}

      {isJobRunning ? (
        <div className="wf-banner wf-banner-info" role="status">
          <span className="wf-banner-text" style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span className="wf-spinner" aria-hidden="true" />
            {job.kind === 'preview'
              ? 'Generazione anteprima video in corso…'
              : job.kind === 'export'
                ? 'Esportazione MP4 finale in corso…'
                : `Elaborazione in corso (${job.kind})…`}
          </span>
        </div>
      ) : null}

      <section className="wf-summary-grid" aria-label="Riepilogo scelte bloccate">
        <div className={`wf-summary-card ${content.selection ? 'is-done' : ''}`}>
          <div className="wf-alt-top">
            <span className="wf-section-label">1 · Contenuto</span>
            <span className={`pill ${content.selection ? 'pill-selected' : 'pill-blocked'}`}>
              {content.selection ? 'Scelto ✓' : 'In attesa'}
            </span>
          </div>
          <strong style={{ fontSize: '14.5px' }}>
            {contentTitle || 'Nessuna proposta scelta'}
          </strong>
          {content.selection?.reason ? (
            <span className="wf-muted">{content.selection.reason}</span>
          ) : null}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ alignSelf: 'flex-start', paddingLeft: 0 }}
            onClick={() => onGoToPhase('content')}
          >
            Modifica
          </button>
        </div>

        <div className={`wf-summary-card ${audio.selection ? 'is-done' : ''}`}>
          <div className="wf-alt-top">
            <span className="wf-section-label">2 · Audio</span>
            <span className={`pill ${audio.selection ? 'pill-selected' : 'pill-blocked'}`}>
              {audio.selection ? 'Scelto ✓' : 'In attesa'}
            </span>
          </div>
          <strong style={{ fontSize: '14.5px' }}>
            {audioTitle || 'Nessun ritmo scelto'}
          </strong>
          {audio.selection?.reason ? (
            <span className="wf-muted">{audio.selection.reason}</span>
          ) : null}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ alignSelf: 'flex-start', paddingLeft: 0 }}
            onClick={() => onGoToPhase('audio')}
          >
            Modifica
          </button>
        </div>

        <div className={`wf-summary-card ${video.selection ? 'is-done' : ''}`}>
          <div className="wf-alt-top">
            <span className="wf-section-label">3 · Video</span>
            <span className={`pill ${video.selection ? 'pill-selected' : 'pill-blocked'}`}>
              {video.selection ? 'Scelto ✓' : 'In attesa'}
            </span>
          </div>
          <strong style={{ fontSize: '14.5px' }}>
            {videoTitle || 'Nessuna direzione scelta'}
          </strong>
          {video.selection?.reason ? (
            <span className="wf-muted">{video.selection.reason}</span>
          ) : null}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ alignSelf: 'flex-start', paddingLeft: 0 }}
            onClick={() => onGoToPhase('video')}
          >
            Modifica
          </button>
        </div>
      </section>

      <section className="wf-review-steps" aria-label="Passi di revisione ed esportazione">
        <div className={`wf-review-step ${hasClips ? 'is-complete' : ''}`}>
          <div>
            <p className="wf-eyebrow">Passo A</p>
            <h2 className="wf-card-title" style={{ marginBottom: '6px' }}>
              Applica al montaggio
            </h2>
            <p className="wf-muted" style={{ margin: 0 }}>
              Materializza le scelte confermate come bozza annullabile nella
              timeline (revisione <span className="mono">{revision}</span>).
            </p>
          </div>
          <button
            type="button"
            className="btn btn-outline btn-wrap"
            disabled={busy || isJobRunning || !allSelected || approved}
            onClick={onApplyWorkflow}
          >
            Applica al montaggio
          </button>
        </div>

        <div className={`wf-review-step ${previewReady ? 'is-complete' : ''}`}>
          <div>
            <p className="wf-eyebrow">Passo B</p>
            <h2 className="wf-card-title" style={{ marginBottom: '6px' }}>
              Genera anteprima
            </h2>
            <p className="wf-muted" style={{ margin: 0 }}>
              Esegue il render deterministico locale per controllare tagli,
              audio e grafiche sul video reale.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-outline btn-wrap"
            disabled={busy || isJobRunning || !hasClips}
            onClick={onGeneratePreview}
          >
            {isJobRunning && job.kind === 'preview'
              ? 'Rendering…'
              : 'Genera anteprima'}
          </button>
        </div>

        <div className={`wf-review-step ${approved ? 'is-complete' : ''}`}>
          <div>
            <p className="wf-eyebrow">Passo C · Solo autore</p>
            <h2 className="wf-card-title" style={{ marginBottom: '6px' }}>
              Conferma montaggio
            </h2>
            <p className="wf-muted" style={{ margin: 0 }}>
              {approved
                ? 'Montaggio confermato dall’autore. Pronto per esportare.'
                : 'Dopo aver rivisto l’anteprima, conferma esplicitamente per sbloccare l’esportazione.'}
            </p>
          </div>
          <button
            type="button"
            className={`btn btn-wrap ${approved ? 'btn-keep' : 'btn-primary'}`}
            disabled={busy || isJobRunning || !hasClips || approved}
            onClick={onApproveMontage}
          >
            {approved ? 'Montaggio confermato ✓' : 'Conferma montaggio'}
          </button>
        </div>

        <div className={`wf-review-step ${exportReady ? 'is-complete' : ''}`}>
          <div>
            <p className="wf-eyebrow">Passo D</p>
            <h2 className="wf-card-title" style={{ marginBottom: '6px' }}>
              Esporta MP4
            </h2>
            <p className="wf-muted" style={{ margin: 0 }}>
              Render finale dagli originali immutabili con audio e grafiche
              confermati.
            </p>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            <button
              type="button"
              className="btn btn-primary btn-wrap"
              disabled={busy || isJobRunning || !approved}
              onClick={onExportVideo}
            >
              {isJobRunning && job.kind === 'export'
                ? 'Esportazione…'
                : 'Esporta MP4'}
            </button>
            {exportReady ? (
              <a
                className="btn btn-keep btn-wrap"
                href={exportUrl}
                download={`pausio-${workflow.variant}.mp4`}
              >
                Scarica MP4
              </a>
            ) : null}
          </div>
        </div>
      </section>

      <section className="wf-card" aria-label="Anteprima renderizzata">
        <div className="wf-card-header">
          <div>
            <p className="wf-eyebrow">Monitor anteprima</p>
            <h2 className="wf-card-title">
              {project ? (
                <>
                  Montaggio ·{' '}
                  <span className="mono">{formatMs(project.duration_ms)}</span>{' '}
                  ·{' '}
                  <span className="tabular">{project.clips.length} clip</span>
                </>
              ) : (
                'Anteprima montaggio'
              )}
            </h2>
          </div>
          <span className={`pill ${previewReady ? 'pill-keep' : 'pill-muted'}`}>
            {previewReady ? 'Anteprima pronta' : 'Da generare'}
          </span>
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
          <div className="wf-video-frame" style={{ padding: '24px', textAlign: 'center' }}>
            <p className="wf-muted" style={{ margin: 0, maxWidth: '420px' }}>
              {hasClips
                ? 'Premi «Genera anteprima» per renderizzare la bozza corrente e controllarla qui prima della conferma finale.'
                : 'Completa e applica le 3 fasi (Contenuto, Audio, Video) per generare l’anteprima.'}
            </p>
          </div>
        )}
      </section>

      <div className="wf-footer-links">
        <span className="wf-muted">
          Serve intervenire manualmente su singoli tagli, livelli audio o layer?
        </span>
        <a
          className="btn btn-outline"
          href={advancedEditorUrl(workflow.session, workflow.variant)}
        >
          Apri nell’Editor avanzato
        </a>
      </div>
    </div>
  );
}
