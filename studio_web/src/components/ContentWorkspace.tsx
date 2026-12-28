import { ProposalDetails, ChoiceBadge } from './ProposalDetails';
import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { fetchWorkflowAlternative } from '../api/client';
import type {
  ContentAlternative,
  TakeCoverageStatus,
  TakeItem,
  WorkflowState,
} from '../api/types';
import {
  TAKE_COVERAGE_LABELS,
  formatMs,
  resolveTakeLabel,
  sumClipDurationMs,
} from '../utils/format';
import { AlternativePreview } from './AlternativePreview';
import { BatchPreviewButton, QueueStatusPill } from './PreviewQueueDrawer';
import { CutReview } from './CutReview';
import { DetailTabs } from './DetailTabs';
import { QuickCutDrawer } from './QuickCutDrawer';
import { QuickCutBanner, type QuickCutUndoState } from './QuickCutBanner';

interface ContentWorkspaceProps {
  classic?: boolean;
  workflow: WorkflowState;
  takes: TakeItem[];
  selecting: boolean;
  onSelectAlternative: (
    analysisId: string,
    alternativeId: string,
    reason: string,
    alternativeIds?: string[],
  ) => void;
  onStartDirector?: () => void;
  directorActive: boolean;
}

function coveragePillClass(status: TakeCoverageStatus): string {
  switch (status) {
    case 'included':
      return 'pill pill-keep';
    case 'missing_transcript':
      return 'pill pill-accent';
    case 'unusable':
      return 'pill pill-danger';
    case 'excluded':
    default:
      return 'pill pill-muted';
  }
}

export function ContentWorkspace({
  classic = false,
  workflow,
  takes,
  selecting,
  onSelectAlternative,
  onStartDirector,
  directorActive,
}: ContentWorkspaceProps) {
  const phase = workflow.phases.content;
  const analysis = phase.analysis;
  const selection = phase.selection;
  const alternatives = [...(analysis?.alternatives ?? [])].sort(
    (a, b) => a.rank - b.rank,
  );

  const [inspectedId, setInspectedId] = useState<string>('');
  const pendingInspectId = useRef<string>('');
  const [noteOpen, setNoteOpen] = useState(false);
  const [reason, setReason] = useState<string>('');
  const showNote = noteOpen || (classic && Boolean(reason));
  const [activeTab, setActiveTab] = useState<string>('transcript');
  const [quickCutOpen, setQuickCutOpen] = useState(false);
  const [undoNotice, setUndoNotice] = useState<QuickCutUndoState | null>(null);

  useEffect(() => {
    if (!alternatives.length) {
      setInspectedId('');
      return;
    }
    if (
      pendingInspectId.current &&
      alternatives.some((a) => a.alternative_id === pendingInspectId.current)
    ) {
      setInspectedId(pendingInspectId.current);
      pendingInspectId.current = '';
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

  const lockedIds =
    selection && selection.analysis_id === analysis?.analysis_id
      ? selection.audio_sources?.map((source) => source.alternative_id) ?? [
          selection.alternative_id,
        ]
      : [];
  const [ids, setIds] = useState<string[]>([]);
  useEffect(() => {
    setIds(lockedIds);
    setReason(selection?.reason ?? '');
  }, [analysis?.analysis_id, selection?.selection_id]);
  const toggleChoice = (id: string) => {
    setIds((prev) => prev.includes(id) ? prev.filter((value) => value !== id) : [...prev, id]);
  };
  const unchanged =
    ids.length === lockedIds.length &&
    ids.every((id) => lockedIds.includes(id));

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

  const detail: ContentAlternative | null =
    detailQuery.data?.alternative &&
    detailQuery.data.alternative_id === inspectedId
      ? {
          ...(inspectedSummary ?? ({} as ContentAlternative)),
          ...(detailQuery.data.alternative as ContentAlternative),
        }
      : inspectedSummary;

  const isLockedSelection = Boolean(
    selection &&
      analysis &&
      selection.analysis_id === analysis.analysis_id &&
      lockedIds.includes(inspectedId) &&
      phase.status === 'selected',
  );

  const hasDownstreamProgress =
    workflow.phases.audio.analysis !== null ||
    workflow.phases.audio.selection !== null ||
    workflow.phases.video.analysis !== null ||
    workflow.phases.video.selection !== null;

  const takeCoverage = analysis?.take_coverage ?? [];

  if (!analysis || alternatives.length === 0) {
    return (
      <div className="wf-empty">
        <p className="wf-eyebrow">{classic ? 'Fase 1 · Montaggio' : 'Montaggio · Racconto'}</p>
        <h2>Nessuna proposta narrativa disponibile</h2>
        {classic ? (
          <p>
            {directorActive
              ? 'AI Director è attivo. Chiedi a ChatGPT o Claude di analizzare le trascrizioni dei take e salvare fino a 4 proposte narrative con '
              : 'Avvia AI Director per collegare ChatGPT o Claude a questa variante, poi chiedi di analizzare le trascrizioni dei take con '}
            <span className="wf-code-inline">pausio_save_editorial_analysis</span>
            .
          </p>
        ) : (
          <p>{directorActive ? 'Chiedi a ChatGPT o Claude di creare fino a quattro proposte partendo dalle trascrizioni.' : 'Avvia AI Director e chiedi a ChatGPT o Claude di proporti un montaggio.'}</p>
        )}
        {!directorActive && onStartDirector ? (
          <button
            type="button"
            className="btn btn-primary"
            onClick={onStartDirector}
          >
            Avvia AI Director
          </button>
        ) : null}
      </div>
    );
  }

  const cutsCount = detailQuery.data?.review?.cuts?.length ?? 0;
  const clipAndExclusionCount =
    (detail?.clips?.length ?? 0) + (detail?.exclusions?.length ?? 0);

  return (
    <div className="wf-workspace">
      <div className="wf-phase-head-row">
        <div className="wf-phase-head">
          <p className="wf-eyebrow">{classic ? 'Fase 1 · Montaggio' : 'Montaggio · Racconto'}</p>
          <h1 className="wf-page-title">
            Scegli la <em>struttura narrativa</em>
          </h1>
          {analysis.summary ? (
            <p className="wf-secondary wf-phase-summary">{analysis.summary}</p>
          ) : null}
        </div>
      </div>

      {phase.stale_reason ? (
        <div className="wf-banner wf-banner-warn wf-banner-compact" role="alert">
          <span className="wf-banner-text">
            <strong>Da rivalutare:</strong> {phase.stale_reason}
          </span>
        </div>
      ) : null}

      <QuickCutBanner
        workflow={workflow}
        notice={undoNotice}
        onDismiss={() => setUndoNotice(null)}
      />

      {/* Layer 1: compact forwarding selection bar */}
      <fieldset className="wf-selection-bar" disabled={selecting}>
        <div className="wf-selection-bar-main">
          <div className="wf-selection-bar-chips">
            <span className="wf-section-label wf-selection-label">
              {classic ? 'Porta in Audio:' : 'Quali vuoi confrontare?'}
            </span>
            <div
              className="wf-chip-group"
              role="group"
              aria-label="Versioni per l’analisi Audio"
            >
              {alternatives.map(({ alternative_id: id, title, rank }) => {
                const checked = ids.includes(id);
                return (
                  <label
                    key={id}
                    className={`wf-select-chip${checked ? ' is-checked' : ''}`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleChoice(id)}
                    />
                    <span className="wf-select-chip-check" aria-hidden="true">
                      {checked ? '✓' : '+'}
                    </span>
                    <span className="wf-select-chip-text">
                      #{rank} {title}
                    </span>
                  </label>
                );
              })}
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() =>
                setIds(
                  ids.length === alternatives.length
                    ? []
                    : alternatives.map((a) => a.alternative_id),
                )
              }
            >
              {ids.length === alternatives.length ? 'Nessuna' : 'Tutte'}
            </button>
          </div>

          <div className="wf-selection-bar-actions">
            {showNote ? (
              <input
                className="wf-input wf-selection-note"
                aria-label="Nota sulla scelta"
                placeholder="Nota opzionale…"
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
            ) : null}
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-expanded={showNote}
              onClick={() => setNoteOpen((prev) => !prev)}
            >
              {showNote ? 'Nascondi nota' : reason ? 'Modifica nota' : '+ Nota'}
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={!ids.length || unchanged}
              onClick={() =>
                onSelectAlternative(
                  analysis.analysis_id,
                  ids[0],
                  reason.trim() || 'Confronto audio',
                  ids,
                )
              }
            >
              {unchanged && ids.length
                ? 'Selezione salvata ✓'
                : classic ? `Porta in Audio (${ids.length})` : `Salva e vai a Ritmo (${ids.length})`}
            </button>
          </div>
        </div>
        {hasDownstreamProgress && !unchanged ? (
          <p className="wf-selection-warn" role="alert">
            {classic ? 'Cambiando selezione dovrai ripetere le analisi Audio e Video.' : 'Se salvi, dovrai aggiornare le proposte di ritmo e immagine.'}
          </p>
        ) : null}
      </fieldset>

      <div className="wf-split">
        {/* Layer 1: minimal scannable comparison list */}
        <div className="wf-alt-col">
          <div className="pq-list-bar">
            <BatchPreviewButton
              session={workflow.session}
              variant={workflow.variant}
              revision={workflow.revision}
              phase="content"
              items={alternatives.map((a) => ({
                analysisId: analysis.analysis_id,
                alternativeId: a.alternative_id,
              }))}
              disabled={selecting}
            />
          </div>
          <div
            className="wf-alt-list"
            role="listbox"
            aria-label="Proposte narrative"
          >
          {alternatives.map((alt) => {
            const isInspected = alt.alternative_id === inspectedId;
            const isLocked =
              selection?.analysis_id === analysis.analysis_id &&
              lockedIds.includes(alt.alternative_id);
            const duration = alt.duration_ms ?? sumClipDurationMs(alt.clips);
            const clipCount = alt.clip_count ?? alt.clips?.length ?? 0;

            return (
              <button
                key={alt.alternative_id}
                type="button"
                role="option"
                aria-selected={isInspected}
                className={[
                  'wf-alt-card',
                  isInspected ? 'is-inspected' : '',
                  (classic ? isLocked : ids.includes(alt.alternative_id)) ? 'is-locked' : '',
                ]
                  .filter(Boolean)
                  .join(' ')}
                onClick={() => setInspectedId(alt.alternative_id)}
              >
                <div className="wf-alt-top">
                  <div className="wf-alt-badges">
                    <span className="pill tabular">#{alt.rank}</span>
                    {alt.is_reference ? (
                      <span className="pill pill-muted">Originale</span>
                    ) : alt.rank === 1 ? (
                      <span className="pill pill-accent">Consigliata</span>
                    ) : null}
                    {!classic ? (
                      <ChoiceBadge picked={ids.includes(alt.alternative_id)} saved={isLocked} />
                    ) : isLocked ? (
                      <span className="pill pill-selected">Scelta ✓</span>
                    ) : null}
                    <QueueStatusPill
                      phase="content"
                      analysisId={analysis.analysis_id}
                      alternativeId={alt.alternative_id}
                      revision={workflow.revision}
                    />
                  </div>
                  <span
                    className="mono"
                    style={{ fontSize: '12px', color: 'var(--ink-secondary)' }}
                  >
                    {formatMs(duration)}
                  </span>
                </div>

                <h3 className="wf-alt-title">{alt.title}</h3>

                <div className="wf-alt-meta tabular">
                  <span>{clipCount} clip</span>
                  {alt.editorial_removed_ms ? (
                    <span>
                      Edit -{((alt.editorial_removed_ms || 0) / 1000).toFixed(1)}s
                    </span>
                  ) : null}
                  {alt.acoustic_removed_ms ? (
                    <span>
                      Pause -{((alt.acoustic_removed_ms || 0) / 1000).toFixed(1)}s
                    </span>
                  ) : null}
                  {alt.protected_words_ok === true ? (
                    <span style={{ color: 'var(--keep)' }}>ASR OK</span>
                  ) : alt.protected_words_ok === false ? (
                    <span style={{ color: 'var(--danger)' }}>Da verificare</span>
                  ) : null}
                </div>
              </button>
            );
          })}
          </div>
        </div>

        {/* Layer 2 (Video-first hero stage + side inspector with tabs) */}
        {detail ? (
          <article
            className="wf-detail-pane"
            aria-label="Dettaglio proposta narrativa"
          >
            <div className="wf-detail-with-preview">
              <AlternativePreview
                session={workflow.session}
                variant={workflow.variant}
                revision={workflow.revision}
                phase="content"
                analysisId={analysis.analysis_id}
                alternativeId={detail.alternative_id}
                initialToken={detailQuery.data?.preview_token}
                durationLabel={formatMs(
                  detail.duration_ms ?? sumClipDurationMs(detail.clips),
                )}
              />
              <div className="wf-detail-body">
                <div className="wf-card-header" style={{ marginBottom: 0 }}>
                  <div>
                    <p className="wf-eyebrow">{!classic && 'Anteprima · '}Proposta #{detail.rank}</p>
                    <h2 className="wf-card-title">{detail.title}</h2>
                  </div>
                  <div className="wf-alt-badges">
                    {!detail.is_reference && detail.rank === 1 ? (
                      <span className="pill pill-accent">Consigliata</span>
                    ) : null}
                    {altStatusBadge(classic && isLockedSelection, detail.identical_to)}
                    {!classic && (
                      <button
                        type="button"
                        className="btn btn-outline btn-sm"
                        disabled={selecting}
                        aria-pressed={ids.includes(inspectedId)}
                        onClick={() => toggleChoice(inspectedId)}
                      >
                        {ids.includes(inspectedId) ? 'Rimuovi dalla selezione' : '+ Aggiungi alla selezione'}
                      </button>
                    )}
                    {detail.clips?.length ? (
                      <button
                        type="button"
                        className="btn btn-outline btn-sm"
                        disabled={selecting || phase.status === 'stale'}
                        onClick={() => setQuickCutOpen(true)}
                      >
                        ✂ Taglia / Velocità
                      </button>
                    ) : null}
                  </div>
                </div>

                {detailQuery.isFetching && !detail.assembled_text ? (
                  <div
                    className="wf-muted"
                    style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                  >
                    <span className="wf-spinner" aria-hidden="true" />
                    Caricamento dettagli…
                  </div>
                ) : null}

                <div className="wf-metrics-grid">
                  <div className="wf-metric-box">
                    <div className="wf-metric-label">Durata</div>
                    <div className="wf-metric-value mono">
                      {formatMs(
                        detail.duration_ms ?? sumClipDurationMs(detail.clips),
                      )}
                    </div>
                  </div>
                  <div className="wf-metric-box">
                    <div className="wf-metric-label">Clip</div>
                    <div className="wf-metric-value tabular">
                      {detail.clip_count ?? detail.clips?.length ?? 0}
                    </div>
                  </div>
                  <div className="wf-metric-box">
                    <div className="wf-metric-label">Esclusioni</div>
                    <div className="wf-metric-value tabular">
                      {detail.exclusions?.length ?? 0}
                    </div>
                  </div>
                  {detail.joins_count !== undefined ? (
                    <div className="wf-metric-box">
                      <div className="wf-metric-label">Giunzioni</div>
                      <div className="wf-metric-value tabular">
                        {detail.joins_count}
                      </div>
                    </div>
                  ) : null}
                </div>

                <ProposalDetails classic={classic} detail={detail} heading="Perché sceglierla" />

                <DetailTabs
                  ariaLabel="Ispezione proposta narrativa"
                  active={activeTab}
                  onChange={setActiveTab}
                  tabs={[
                    { id: 'transcript', label: 'Trascrizione' },
                    { id: 'cuts', label: 'Tagli e ripristino', count: cutsCount },
                    {
                      id: 'clips',
                      label: 'Clip ed esclusioni',
                      count: clipAndExclusionCount,
                    },
                    {
                      id: 'coverage',
                      label: 'Copertura take e note',
                      count: takeCoverage.length,
                    },
                  ]}
                />

                <div className="wf-tab-panel" role="tabpanel">
              {activeTab === 'transcript' ? (
                detail.assembled_text ? (
                  <div className="wf-transcript-box">{detail.assembled_text}</div>
                ) : (
                  <p className="wf-muted" style={{ margin: 0 }}>
                    Testo montato non disponibile per questa proposta.
                  </p>
                )
              ) : null}

              {activeTab === 'cuts' ? (
                detail.clips?.length ? (
                  <CutReview
                    key={analysis.analysis_id + ':' + detail.alternative_id}
                    workflow={workflow}
                    detail={detail}
                    alternatives={alternatives}
                    takes={takes}
                    review={detailQuery.data?.review}
                    disabled={selecting || phase.status === 'stale'}
                    onCreatedAlternative={(newAltId) => {
                      pendingInspectId.current = newAltId;
                      setInspectedId(newAltId);
                    }}
                  />
                ) : (
                  <p className="wf-muted" style={{ margin: 0 }}>
                    Nessuna clip da ispezionare.
                  </p>
                )
              ) : null}

              {activeTab === 'clips' ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  {detail.clips?.length ? (
                    <div className="wf-detail-section">
                      <h3 className="wf-section-label">
                        Sequenza clip sorgente ({detail.clips.length})
                      </h3>
                      <div className="wf-item-list">
                        {detail.clips.map((clip, idx) => (
                          <div
                            key={`${clip.asset_id}-${clip.start_ms}-${clip.end_ms}-${idx}`}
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

                  {detail.exclusions?.length ? (
                    <div className="wf-detail-section">
                      <h3 className="wf-section-label">
                        Esclusioni ({detail.exclusions.length})
                      </h3>
                      <div className="wf-item-list">
                        {detail.exclusions.map((clip, idx) => (
                          <div
                            key={`ex-${clip.asset_id}-${clip.start_ms}-${idx}`}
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
                            <span
                              className="wf-list-row-time mono"
                              style={{ color: 'var(--muted)' }}
                            >
                              {formatMs(clip.start_ms)} – {formatMs(clip.end_ms)}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <p className="wf-muted" style={{ margin: 0 }}>
                      Nessuna esclusione registrata.
                    </p>
                  )}
                </div>
              ) : null}

              {activeTab === 'coverage' ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  {takeCoverage.length > 0 ? (
                    <div className="wf-detail-section">
                      <h3 className="wf-section-label">
                        Copertura take ({takeCoverage.length})
                      </h3>
                      <div className="wf-coverage-list">
                        {takeCoverage.map((item) => (
                          <div key={item.asset_id} className="wf-coverage-item">
                            <span className="wf-coverage-name">
                              {resolveTakeLabel(item.asset_id, takes)}
                            </span>
                            <span className={coveragePillClass(item.status)}>
                              {TAKE_COVERAGE_LABELS[item.status] || item.status}
                            </span>
                            {item.reason ? (
                              <span
                                className="wf-muted"
                                style={{ fontSize: '11.5px' }}
                              >
                                {item.reason}
                              </span>
                            ) : null}
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {detail.evidence_refs?.length ? (
                    <div className="wf-detail-section">
                      <h3 className="wf-section-label">Riferimenti ed evidenze</h3>
                      <div className="wf-ref-list">
                        {detail.evidence_refs.map((ref, idx) => (
                          <span key={`${ref}-${idx}`} className="wf-ref-chip">
                            {ref}
                          </span>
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

                  {!takeCoverage.length &&
                  !detail.evidence_refs?.length &&
                  !detail.limitations ? (
                    <p className="wf-muted" style={{ margin: 0 }}>
                      Nessuna nota aggiuntiva per questa proposta.
                    </p>
                  ) : null}
                </div>
              ) : null}
                </div>
              </div>
            </div>
          </article>
        ) : null}
      </div>

      {detail && detail.clips?.length ? (
        <QuickCutDrawer
          open={quickCutOpen}
          onClose={() => setQuickCutOpen(false)}
          step="content"
          workflow={workflow}
          takes={takes}
          clips={detail.clips}
          clipWords={detailQuery.data?.clip_words ?? detailQuery.data?.review?.clip_words}
          contextTitle={detail.title}
          alternatives={alternatives}
          analysisId={analysis.analysis_id}
          alternativeId={detail.alternative_id}
          onSaved={({ createdAlternativeId, overwritten, previousAnalysisId, title }) => {
            if (createdAlternativeId) {
              pendingInspectId.current = createdAlternativeId;
              setInspectedId(createdAlternativeId);
            }
            setUndoNotice({
              phase: 'content',
              previousAnalysisId,
              text: overwritten
                ? `Proposta «${title ?? detail.title}» aggiornata.`
                : `Nuova proposta «${title ?? ''}» salvata.`,
            });
          }}
        />
      ) : null}
    </div>
  );
}

function altStatusBadge(isLocked: boolean, identicalTo: string | null) {
  if (isLocked) return <span className="pill pill-selected">Bloccata ✓</span>;
  if (identicalTo) {
    return <span className="pill pill-muted">Identica a {identicalTo}</span>;
  }
  return null;
}
