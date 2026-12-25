import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { fetchWorkflowAlternative } from '../api/client';
import type {
  AudioAlternative,
  TakeItem,
  UncertainEdgeStatus,
  WorkflowState,
} from '../api/types';
import {
  EDGE_STATUS_LABELS,
  formatMs,
  formatRemovedSeconds,
  resolveTakeLabel,
  sumClipDurationMs,
} from '../utils/format';

interface AudioWorkspaceProps {
  workflow: WorkflowState;
  takes: TakeItem[];
  selecting: boolean;
  onSelectAlternative: (
    analysisId: string,
    alternativeId: string,
    reason: string,
  ) => void;
  onGoToContent: () => void;
}

function edgePillClass(status: UncertainEdgeStatus): string {
  switch (status) {
    case 'ok':
      return 'pill pill-keep';
    case 'tight':
      return 'pill pill-accent';
    case 'clipped':
      return 'pill pill-danger';
    case 'unknown':
    default:
      return 'pill pill-muted';
  }
}

export function AudioWorkspace({
  workflow,
  takes,
  selecting,
  onSelectAlternative,
  onGoToContent,
}: AudioWorkspaceProps) {
  const contentPhase = workflow.phases.content;
  const phase = workflow.phases.audio;
  const sources = contentPhase.selection?.audio_sources ?? [];
  const [tab, setTab] = useState('');
  const current = sources.find(x => x.alternative_id === tab)
    ?? sources.find(x => x.alternative_id === phase.selection?.content_alternative_id)
    ?? sources[0];
  const contentSel = current ? {...current, clip_count: undefined} : contentPhase.selection;
  const lockedContentAlt = contentPhase.analysis?.alternatives.find(
    (a) => a.alternative_id === contentSel?.alternative_id,
  );
  const contentClipsCount =
    contentSel?.clip_count ??
    lockedContentAlt?.clip_count ??
    lockedContentAlt?.clips?.length ??
    0;
  const contentDurationMs =
    contentSel?.duration_ms ??
    lockedContentAlt?.duration_ms ??
    sumClipDurationMs(lockedContentAlt?.clips);

  const analysis = current ? phase.by_source?.[current.alternative_id] ?? null : phase.analysis;
  const selection = !current || phase.selection?.content_alternative_id === current.alternative_id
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

  const detail: AudioAlternative | null =
    detailQuery.data?.alternative &&
    detailQuery.data.alternative_id === inspectedId
      ? {
          ...(inspectedSummary ?? ({} as AudioAlternative)),
          ...(detailQuery.data.alternative as AudioAlternative),
        }
      : inspectedSummary;

  const isLockedSelection = Boolean(
    selection &&
      analysis &&
      selection.analysis_id === analysis.analysis_id &&
      selection.alternative_id === inspectedId &&
      phase.status === 'selected',
  );

  const hasDownstreamProgress =
    workflow.phases.video.analysis !== null ||
    workflow.phases.video.selection !== null;

  if (!contentSel) {
    return (
      <div className="wf-empty">
        <p className="wf-eyebrow">Fase 2 · Audio</p>
        <h2>Blocca prima il contenuto</h2>
        <p>
          Per confrontare il ritmo e le pause serve una struttura narrativa
          scelta nella fase Contenuto.
        </p>
        <button
          type="button"
          className="btn btn-primary"
          onClick={onGoToContent}
        >
          Vai a Contenuto
        </button>
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {sources.length > 1 && <div role="group" aria-label="Montaggi in confronto"
        style={{display:'flex', flexWrap:'wrap', gap:8}}>
        {sources.map(({alternative_id: id, title}) => (
          <button key={id} type="button" aria-pressed={current?.alternative_id === id}
            className={current?.alternative_id === id ? 'btn btn-primary btn-wrap' : 'btn btn-ghost btn-wrap'}
            onClick={() => setTab(id)}>
            {title} · {phase.selection?.content_alternative_id === id ? 'Scelta' :
              phase.by_source?.[id] ? 'Pronta' : 'Da analizzare'}
          </button>
        ))}
      </div>}
      <div className="wf-locked-strip">
        <span>
          <strong>Contenuto bloccato ✓</strong> ·{' '}
          <span className="tabular">{contentClipsCount} clip</span> ·{' '}
          <span className="mono">{formatMs(contentDurationMs)}</span>
          {lockedContentAlt?.title ? ` · ${lockedContentAlt.title}` : ''}
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={onGoToContent}
        >
          Rivedi Contenuto
        </button>
      </div>

      <div>
        <p className="wf-eyebrow">Fase 2 · Audio</p>
        <h1 className="wf-page-title">
          Confronta <em>ritmo, pause e raccordi</em>
        </h1>
        {analysis?.summary ? (
          <p className="wf-secondary" style={{ marginTop: '6px', maxWidth: '780px' }}>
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
          <h2>In attesa delle alternative di ritmo audio</h2>
          <p>
            Chiedi a ChatGPT o Claude di valutare le pause e la protezione
            delle parole per ciascun montaggio selezionato e di salvare fino a
            4 profili audio per montaggio tramite{' '}
            <span className="wf-code-inline">
              pausio_save_editorial_analysis
            </span>
            .
          </p>
        </div>
      ) : (
        <div className="wf-split">
          <div className="wf-alt-list" role="listbox" aria-label="Alternative audio">
            {alternatives.map((alt) => {
              const isInspected = alt.alternative_id === inspectedId;
              const isLocked =
                selection?.analysis_id === analysis.analysis_id &&
                selection?.alternative_id === alt.alternative_id;
              const duration =
                alt.duration_ms ?? sumClipDurationMs(alt.clips);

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
                      <span
                        className={`pill ${alt.protected_words_ok ? 'pill-keep' : 'pill-danger'}`}
                      >
                        {alt.protected_words_ok
                          ? 'Tempi ASR OK'
                          : 'Da verificare'}
                      </span>
                    </div>
                    <span className="mono" style={{ fontSize: '12px', color: 'var(--ink-secondary)' }}>
                      {formatMs(duration)}
                    </span>
                  </div>

                  <h3 className="wf-alt-title">{alt.title}</h3>

                  <div className="wf-alt-meta tabular">
                    <span>{formatRemovedSeconds(alt.pause_removed_ms)}</span>
                    <span>{alt.joins_count} raccordi</span>
                    <span>VAD: {alt.vad_profile || '—'}</span>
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
            <article className="wf-detail-pane" aria-label="Dettaglio ritmo audio">
              <div className="wf-card-header" style={{ marginBottom: 0 }}>
                <div>
                  <p className="wf-eyebrow">Alternativa #{detail.rank}</p>
                  <h2 className="wf-card-title">{detail.title}</h2>
                </div>
                <span
                  className={`pill ${detail.protected_words_ok ? 'pill-keep' : 'pill-danger'}`}
                >
                  {detail.protected_words_ok
                    ? 'Tempi ASR OK'
                    : 'Da verificare'}
                </span>
              </div>

              <div className="wf-metrics-grid">
                <div className="wf-metric-box">
                  <div className="wf-metric-label">Durata risultante</div>
                  <div className="wf-metric-value mono">
                    {formatMs(detail.duration_ms ?? sumClipDurationMs(detail.clips))}
                  </div>
                </div>
                <div className="wf-metric-box">
                  <div className="wf-metric-label">Pause rimosse</div>
                  <div className="wf-metric-value mono">
                    {formatRemovedSeconds(detail.pause_removed_ms)}
                  </div>
                </div>
                <div className="wf-metric-box">
                  <div className="wf-metric-label">Raccordi</div>
                  <div className="wf-metric-value tabular">
                    {detail.joins_count}
                  </div>
                </div>
                <div className="wf-metric-box">
                  <div className="wf-metric-label">Profilo VAD</div>
                  <div className="wf-metric-value" style={{ fontSize: '14px' }}>
                    {detail.vad_profile || '—'}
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

              <div className="wf-detail-section">
                <h3 className="wf-section-label">
                  Bordi da ascoltare ({detail.uncertain_edges?.length ?? 0})
                </h3>
                {detail.uncertain_edges?.length ? (
                  <div className="wf-item-list">
                    {detail.uncertain_edges.map((edge, idx) => (
                      <div
                        key={`edge-${edge.output_ms}-${idx}`}
                        className="wf-list-row"
                      >
                        <div className="wf-list-row-main">
                          <div className="wf-list-row-title mono">
                            {formatMs(edge.output_ms)}
                          </div>
                          <div className="wf-list-row-reason">
                            {edge.reason}
                          </div>
                        </div>
                        <span className={edgePillClass(edge.status)}>
                          {EDGE_STATUS_LABELS[edge.status] || edge.status}
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="wf-muted" style={{ margin: 0 }}>
                    Nessun bordo incerto segnalato da questa proposta.
                  </p>
                )}
              </div>

              {detail.clips?.length ? (
                <div className="wf-detail-section">
                  <h3 className="wf-section-label">
                    Clip dopo il taglio pause ({detail.clips.length})
                  </h3>
                  <div className="wf-item-list">
                    {detail.clips.map((clip, idx) => (
                      <div
                        key={`ac-${clip.asset_id}-${clip.start_ms}-${idx}`}
                        className="wf-list-row"
                      >
                        <div className="wf-list-row-main">
                          <div className="wf-list-row-title">
                            {resolveTakeLabel(clip.asset_id, takes)}
                          </div>
                          {clip.reason ? (
                            <div className="wf-list-row-reason">
                              {clip.reason}
                            </div>
                          ) : null}
                        </div>
                        <span className="wf-list-row-time mono">
                          {formatMs(clip.start_ms)} – {formatMs(clip.end_ms)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              {detail.limitations ? (
                <div className="wf-detail-section">
                  <h3 className="wf-section-label">Limiti dichiarati</h3>
                  <p className="wf-muted" style={{ margin: 0 }}>
                    {detail.limitations}
                  </p>
                </div>
              ) : null}

              <div className="wf-action-box">
                {selection && !isLockedSelection && hasDownstreamProgress ? (
                  <div className="wf-banner wf-banner-warn">
                    <span className="wf-banner-text">
                      Cambiare il ritmo audio segnerà la fase Video come da
                      rivalutare.
                    </span>
                  </div>
                ) : null}

                <label className="wf-field">
                  <span className="wf-field-label">
                    Nota sulla scelta (opzionale)
                  </span>
                  <input
                    type="text"
                    className="wf-input"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Es. Raccordi naturali senza tagliare le finali"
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
                      ? 'Ritmo audio scelto ✓'
                      : 'Scegli questo ritmo audio'}
                </button>
              </div>
            </article>
          ) : null}
        </div>
      )}
    </div>
  );
}
