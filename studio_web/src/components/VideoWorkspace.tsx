import { BrandControl } from './BrandControl';
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlternativePreview } from './AlternativePreview';
import { fetchWorkflowAlternative } from '../api/client';
import type { VideoAlternative, WorkflowState } from '../api/types';
import { formatMs, sumClipDurationMs } from '../utils/format';

interface VideoWorkspaceProps {
  workflow: WorkflowState;
  selecting: boolean;
  onSelectAlternative: (
    analysisId: string,
    alternativeId: string,
    reason: string,
  ) => void;
  onGoToAudio: () => void;
}

export function VideoWorkspace({
  workflow,
  selecting,
  onSelectAlternative,
  onGoToAudio,
}: VideoWorkspaceProps) {
  const audioPhase = workflow.phases.audio;
  const sources = audioPhase.selection?.video_sources ?? [];
  const [tab, setTab] = useState('');
  const current = sources.find(s => s.content_alternative_id === tab)
    ?? sources.find(s => s.content_alternative_id === workflow.phases.video.selection?.content_alternative_id)
    ?? sources[0];
  const audioSel = current ?? audioPhase.selection;
  const lockedAudioAlt = audioPhase.analysis?.alternatives.find(
    (a) => a.alternative_id === audioSel?.alternative_id,
  );
  const audioClipsCount =
    audioSel?.clip_count ??
    lockedAudioAlt?.clip_count ??
    lockedAudioAlt?.clips?.length ??
    0;
  const audioDurationMs =
    audioSel?.duration_ms ??
    lockedAudioAlt?.duration_ms ??
    sumClipDurationMs(lockedAudioAlt?.clips);

  const phase = workflow.phases.video;
  const analysis = current ? phase.by_source?.[current.content_alternative_id] : phase.analysis;
  const selection = !current || phase.selection?.content_alternative_id === current.content_alternative_id
    ? phase.selection : null;
  const alternatives = [...(analysis?.alternatives ?? [])].sort(
    (a, b) => a.rank - b.rank,
  );

  const [inspectedId, setInspectedId] = useState<string>('');
  const [reason, setReason] = useState<string>('');

  useEffect(() => {
    if (!alternatives.length) {
      setInspectedId('');
      return;
    }
    if (
      selection?.alternative_id &&
      alternatives.some((a) => a.alternative_id === selection.alternative_id)
    ) {
      setInspectedId(selection.alternative_id);
      return;
    }
    setInspectedId((prev) =>
      prev && alternatives.some((a) => a.alternative_id === prev)
        ? prev
        : alternatives[0].alternative_id,
    );
  }, [analysis?.analysis_id, selection?.alternative_id, alternatives.length]);

  useEffect(() => {
    if (selection && selection.alternative_id === inspectedId) {
      setReason(selection.reason || '');
    } else {
      setReason('');
    }
  }, [inspectedId, selection?.alternative_id, selection?.reason]);

  const inspectedSummary =
    alternatives.find((a) => a.alternative_id === inspectedId) ?? null;

  const detailQuery = useQuery({
    queryKey: [
      'workflow-alternative',
      workflow.session,
      workflow.variant,
      analysis?.analysis_id,
      inspectedId,
    ],
    queryFn: () =>
      fetchWorkflowAlternative(
        workflow.session,
        workflow.variant,
        analysis!.analysis_id,
        inspectedId,
      ),
    enabled: Boolean(analysis?.analysis_id && inspectedId),
    staleTime: 30_000,
  });

  const detail: VideoAlternative | null =
    detailQuery.data?.alternative &&
    detailQuery.data.alternative_id === inspectedId
      ? {
          ...(inspectedSummary ?? ({} as VideoAlternative)),
          ...(detailQuery.data.alternative as VideoAlternative),
        }
      : inspectedSummary;

  const isLockedSelection = Boolean(
    selection &&
      analysis &&
      selection.analysis_id === analysis.analysis_id &&
      selection.alternative_id === inspectedId &&
      phase.status === 'selected',
  );

  if (!audioSel) {
    return (
      <div className="wf-empty">
        <p className="wf-eyebrow">Fase 3 · Video</p>
        <h2>Blocca prima il ritmo audio</h2>
        <p>
          La direzione visiva (sottotitoli, grafiche e punch-in) si ancora ai
          tempi di uscita del montaggio audio scelto.
        </p>
        <button
          type="button"
          className="btn btn-primary"
          onClick={onGoToAudio}
        >
          Vai a Audio
        </button>
      </div>
    );
  }

  return (
    <div className="wf-workspace">
      <div className="wf-context-bar">
        <BrandControl key={workflow.session + "/" + workflow.variant} workflow={workflow} />
        {sources.length > 0 ? (
          <div className="wf-source-tabs" role="group" aria-label="Sorgenti audio per Video">
            {sources.map((source) => {
              const id = source.content_alternative_id;
              const name = workflow.phases.content.selection?.audio_sources?.find(
                (s) => s.alternative_id === id,
              )?.title;
              const isCurrent = current === source;
              const ready = Boolean(phase.by_source?.[id]);
              return (
                <button
                  type="button"
                  key={id}
                  aria-pressed={isCurrent}
                  className={`wf-source-pill${isCurrent ? ' is-active' : ''}`}
                  onClick={() => setTab(id)}
                >
                  <span className="wf-source-pill-title">
                    {name ? `${name} · ` : ''}
                    {source.title}
                  </span>
                  <span className={`pill ${ready ? 'pill-selected' : 'pill-muted'}`}>
                    {ready ? 'Pronta' : 'Da analizzare'}
                  </span>
                </button>
              );
            })}
          </div>
        ) : <div />}

        <div className="wf-context-meta">
          <span>
            <strong>Audio bloccato ✓</strong> ·{' '}
            <span className="tabular">{audioClipsCount} clip</span> ·{' '}
            <span className="mono">{formatMs(audioDurationMs)}</span>
            {!current && lockedAudioAlt?.title ? ` · ${lockedAudioAlt.title}` : ''}
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onGoToAudio}
          >
            Rivedi Audio
          </button>
        </div>
      </div>

      <div className="wf-phase-head">
        <p className="wf-eyebrow">Fase 3 · Video</p>
        <h1 className="wf-page-title">
          Scegli la <em>direzione visiva</em>
        </h1>
        {analysis?.summary ? (
          <p className="wf-secondary wf-phase-summary">
            {analysis.summary}
          </p>
        ) : null}
      </div>

      {phase.stale_reason ? (
        <div className="wf-banner wf-banner-warn" role="alert">
          <span className="wf-banner-text">
            <strong>Da rivalutare:</strong> {phase.stale_reason}
          </span>
        </div>
      ) : null}

      {!analysis || alternatives.length === 0 ? (
        <div className="wf-empty">
          <h2>In attesa delle direzioni visive</h2>
          <p>
            Chiedi a ChatGPT o Claude di proporre fino a 3 direzioni visive
            sobrie e coerenti con il brief tramite{' '}
            <span className="wf-code-inline">
              pausio_save_editorial_analysis
            </span>
            .
          </p>
        </div>
      ) : (
        <div className="wf-split">
          <div className="wf-alt-list" role="listbox" aria-label="Direzioni visive">
            {alternatives.map((alt) => {
              const isInspected = alt.alternative_id === inspectedId;
              const isLocked =
                selection?.analysis_id === analysis.analysis_id &&
                selection?.alternative_id === alt.alternative_id;

              return (
                <button
                  key={alt.alternative_id}
                  type="button"
                  role="option"
                  aria-selected={isInspected}
                  className={[
                    'wf-alt-card',
                    isInspected ? 'is-inspected' : '',
                    isLocked ? 'is-locked' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')}
                  onClick={() => setInspectedId(alt.alternative_id)}
                >
                  <div className="wf-alt-top">
                    <div className="wf-alt-badges">
                      <span className="pill tabular">#{alt.rank}</span>
                      {alt.rank === 1 ? (
                        <span className="pill pill-accent">Consigliata</span>
                      ) : null}
                      {isLocked ? (
                        <span className="pill pill-selected">Scelta ✓</span>
                      ) : null}
                      {alt.direction_label ? (
                        <span className="pill">{alt.direction_label}</span>
                      ) : null}
                    </div>
                  </div>

                  <h3 className="wf-alt-title">{alt.title}</h3>

                  <div className="wf-alt-meta tabular">
                    <span>Stile: {alt.style_profile || '—'}</span>
                    <span>{alt.visual_beats?.length ?? 0} beat visivi</span>
                    <span>{alt.commands?.length ?? 0} comandi</span>
                  </div>

                  {alt.identical_to ? (
                    <span className="pill pill-muted" style={{ alignSelf: 'flex-start' }}>
                      Identica a {alt.identical_to}
                    </span>
                  ) : null}

                  {alt.rationale ? (
                    <p className="wf-alt-copy">{alt.rationale}</p>
                  ) : null}
                </button>
              );
            })}
          </div>

          {detail ? (
            <article className="wf-detail-pane" aria-label="Dettaglio direzione visiva">
              <div className="wf-card-header" style={{ marginBottom: 0 }}>
                <div>
                  <p className="wf-eyebrow">Direzione #{detail.rank}</p>
                  <h2 className="wf-card-title">{detail.title}</h2>
                </div>
                {detail.direction_label ? (
                  <span className="pill pill-accent">{detail.direction_label}</span>
                ) : null}
              </div>

              <div className="wf-detail-with-preview">
                <AlternativePreview
                  session={workflow.session}
                  variant={workflow.variant}
                  revision={workflow.revision}
                  phase="video"
                  analysisId={analysis.analysis_id}
                  alternativeId={detail.alternative_id}
                  initialToken={detailQuery.data?.preview_token}
                />
                <div className="wf-detail-body">
                  <div className="wf-metrics-grid">
                    <div className="wf-metric-box">
                      <div className="wf-metric-label">Profilo stile</div>
                      <div className="wf-metric-value" style={{ fontSize: '14px' }}>
                        {detail.style_profile || '—'}
                      </div>
                    </div>
                    <div className="wf-metric-box">
                      <div className="wf-metric-label">Beat visivi</div>
                      <div className="wf-metric-value tabular">
                        {detail.visual_beats?.length ?? 0}
                      </div>
                    </div>
                    <div className="wf-metric-box">
                      <div className="wf-metric-label">Comandi tipizzati</div>
                      <div className="wf-metric-value tabular">
                        {detail.commands?.length ?? 0}
                      </div>
                    </div>
                  </div>

                  {detail.rationale ? (
                    <div className="wf-detail-section">
                      <h3 className="wf-section-label">Motivazione</h3>
                      <p className="wf-secondary" style={{ margin: 0 }}>{detail.rationale}</p>
                    </div>
                  ) : null}

                  {detail.tradeoffs ? (
                    <div className="wf-detail-section">
                      <h3 className="wf-section-label">Compromessi</h3>
                      <p className="wf-secondary" style={{ margin: 0 }}>{detail.tradeoffs}</p>
                    </div>
                  ) : null}
                </div>
              </div>

              <div className="wf-detail-section">
                <h3 className="wf-section-label">
                  Storyboard beat visivi ({detail.visual_beats?.length ?? 0})
                </h3>
                {detail.visual_beats?.length ? (
                  <div className="wf-item-list">
                    {detail.visual_beats.map((beat, idx) => (
                      <div
                        key={`beat-${beat.output_start_ms}-${idx}`}
                        className="wf-beat-row"
                      >
                        <div>
                          <div className="wf-beat-time mono">
                            {formatMs(beat.output_start_ms)}
                          </div>
                          <div className="wf-beat-dur mono">
                            {(beat.duration_ms / 1000).toFixed(2)} s
                          </div>
                        </div>
                        <div style={{ minWidth: 0 }}>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center' }}>
                            <strong style={{ fontSize: '13.5px' }}>
                              {beat.label}
                            </strong>
                            <span className="pill">{beat.kind}</span>
                          </div>
                          {beat.reason ? (
                            <div className="wf-list-row-reason">
                              {beat.reason}
                            </div>
                          ) : null}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="wf-muted" style={{ margin: 0 }}>
                    Nessun beat grafico previsto (solo volto e sottotitoli).
                  </p>
                )}
              </div>

              {detail.limitations ? (
                <div className="wf-detail-section">
                  <h3 className="wf-section-label">Limiti dichiarati</h3>
                  <p className="wf-muted" style={{ margin: 0 }}>
                    {detail.limitations}
                  </p>
                </div>
              ) : null}

              <div className="wf-action-box">
                <label className="wf-field">
                  <span className="wf-field-label">
                    Nota sulla scelta (opzionale)
                  </span>
                  <input
                    type="text"
                    className="wf-input"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Es. Grafiche essenziali e leggibili sul volto"
                    disabled={selecting}
                  />
                </label>

                <button
                  type="button"
                  className={`btn btn-lg btn-wrap ${isLockedSelection ? 'btn-keep' : 'btn-primary'}`}
                  disabled={selecting || isLockedSelection}
                  onClick={() =>
                    onSelectAlternative(
                      analysis.analysis_id,
                      detail.alternative_id,
                      reason.trim(),
                    )
                  }
                >
                  {selecting
                    ? 'Salvataggio scelta…'
                    : isLockedSelection
                      ? 'Direzione visiva scelta ✓'
                      : 'Scegli questa direzione visiva'}
                </button>
              </div>
            </article>
          ) : null}
        </div>
      )}
    </div>
  );
}
