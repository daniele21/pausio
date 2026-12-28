import { ProposalDetails, ChoiceBadge } from './ProposalDetails';
import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { fetchWorkflowAlternative } from '../api/client';
import type {
  AudioAlternative,
  AudioChoice,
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
import { useQuickAudio } from '../utils/quickAudio';
import { AlternativePreview } from './AlternativePreview';
import { BatchPreviewButton, QueueStatusPill } from './PreviewQueueDrawer';
import { DetailTabs } from './DetailTabs';
import { QuickCutDrawer } from './QuickCutDrawer';
import { QuickCutBanner, type QuickCutUndoState } from './QuickCutBanner';

interface AudioWorkspaceProps {
  classic?: boolean;
  workflow: WorkflowState;
  takes: TakeItem[];
  selecting: boolean;
  onSelectAlternative: (
    analysisId: string,
    alternativeId: string,
    reason: string,
    choices?: AudioChoice[],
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
  classic = false,
  workflow,
  takes,
  selecting,
  onSelectAlternative,
  onGoToContent,
}: AudioWorkspaceProps) {
  const contentPhase = workflow.phases.content;
  const phase = workflow.phases.audio;
  const videoPhase = workflow.phases.video;
  const sources = contentPhase.selection?.audio_sources ?? [];
  const [tab, setTab] = useState('');
  const current =
    sources.find((x) => x.alternative_id === tab) ??
    sources.find(
      (x) => x.alternative_id === phase.selection?.content_alternative_id,
    ) ??
    sources[0];
  const contentSel = current
    ? { ...current, clip_count: undefined }
    : contentPhase.selection;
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

  const analysis = current
    ? phase.by_source?.[current.alternative_id] ?? null
    : phase.analysis;
  const savedChoice = phase.selection?.video_sources?.find(
    (x) => x.content_alternative_id === current?.alternative_id,
  );
  const selection =
    savedChoice ??
    (!current ||
    phase.selection?.content_alternative_id === current.alternative_id
      ? phase.selection
      : null);
  const alternatives = [...(analysis?.alternatives ?? [])].sort(
    (a, b) => a.rank - b.rank,
  );

  // Unified picking state across all sources (replaces duplicate AudioCompare block)
  const groups =
    sources.map((source) => ({
      id: source.alternative_id,
      name: source.title,
      analysis: phase.by_source?.[source.alternative_id] ?? null,
    })) ?? [];
  const activeGroups = groups.length
    ? groups
    : [
        {
          id: 'single',
          name: contentPhase.selection?.title ?? 'Montaggio',
          analysis: phase.analysis,
        },
      ];
  const savedList =
    phase.selection?.video_sources ?? (phase.selection ? [phase.selection] : []);
  const initialPicked = Object.fromEntries(
    savedList.map((s) => [s.analysis_id, s.alternative_id]),
  );

  const [picked, setPicked] = useState<Record<string, string>>(initialPicked);
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState(phase.selection?.reason ?? '');
  const showNote = noteOpen || (classic && Boolean(note));
  const [inspectedId, setInspectedId] = useState<string>('');
  const pendingInspectId = useRef<string>('');
  const [activeTab, setActiveTab] = useState<string>('edges');
  const [quickCutOpen, setQuickCutOpen] = useState(false);
  const [undoNotice, setUndoNotice] = useState<QuickCutUndoState | null>(null);
  const quickAudio = useQuickAudio(workflow.session);

  useEffect(() => {
    setPicked(
      Object.fromEntries(
        savedList.map((s) => [s.analysis_id, s.alternative_id]),
      ),
    );
    setNote(phase.selection?.reason ?? '');
  }, [workflow.session, workflow.variant, phase.selection?.selection_id]);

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

  const choices: AudioChoice[] = activeGroups.flatMap(({ analysis: gAna }) => {
    if (!gAna) return [];
    const altId = picked[gAna.analysis_id];
    return gAna.alternatives.some((a) => a.alternative_id === altId)
      ? [{ analysis_id: gAna.analysis_id, alternative_id: altId }]
      : [];
  });
  const unchanged =
    choices.length === savedList.length &&
    choices.every((c) => initialPicked[c.analysis_id] === c.alternative_id);

  if (!contentSel) {
    return (
      <div className="wf-empty">
        <p className="wf-eyebrow">{classic ? 'Fase 2 · Audio' : 'Montaggio · Ritmo'}</p>
        <h2>{classic ? 'Blocca prima il contenuto' : 'Scegli prima il racconto'}</h2>
        <p>
          {classic
            ? 'Per confrontare il ritmo e le pause serve una struttura narrativa scelta nella fase Contenuto.'
            : 'Salva almeno una proposta per confrontare il ritmo e le pause.'}
        </p>
        <button
          type="button"
          className="btn btn-primary"
          onClick={onGoToContent}
        >
          {classic ? 'Vai a Contenuto' : 'Vai a Racconto'}
        </button>
      </div>
    );
  }

  return (
    <div className="wf-workspace">
      <div className="wf-context-bar">
        {sources.length > 1 ? (
          <div
            className="wf-source-tabs"
            role="group"
            aria-label="Montaggi in confronto"
          >
            {sources.map(({ alternative_id: id, title }) => {
              const gAna = phase.by_source?.[id];
              const isCurrent = current?.alternative_id === id;
              const isPickedHere = Boolean(gAna && picked[gAna.analysis_id]);
              const isChosen =
                phase.selection?.video_sources?.some(
                  (s) => s.content_alternative_id === id,
                ) || phase.selection?.content_alternative_id === id;
              const pending = !classic && gAna && (isPickedHere || isChosen) &&
                picked[gAna.analysis_id] !== initialPicked[gAna.analysis_id];
              const statusLabel = pending
                ? 'Da salvare'
                : isPickedHere || isChosen
                  ? (classic ? 'Scelto' : 'Salvato')
                  : gAna ? 'Pronta' : 'Da analizzare';
              return (
                <button
                  key={id}
                  type="button"
                  aria-pressed={isCurrent}
                  className={`wf-source-pill${isCurrent ? ' is-active' : ''}`}
                  onClick={() => {
                    if (!isCurrent) quickAudio.stop();
                    setTab(id);
                  }}
                >
                  <span className="wf-source-pill-title">{title}</span>
                  <span
                    className={`pill ${!pending && (isPickedHere || isChosen) ? 'pill-selected' : gAna ? 'pill-accent' : 'pill-muted'}`}
                  >
                    {statusLabel}
                  </span>
                </button>
              );
            })}
          </div>
        ) : (
          <div />
        )}

        <div className="wf-context-meta">
          <span>
            <strong>{classic ? 'Contenuto bloccato ✓' : 'Racconto salvato ✓'}</strong> ·{' '}
            <span className="tabular">{contentClipsCount} clip</span> ·{' '}
            <span className="mono">{formatMs(contentDurationMs)}</span>
            {lockedContentAlt?.title ? ` · ${lockedContentAlt.title}` : ''}
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onGoToContent}
          >
            {classic ? 'Rivedi Contenuto' : 'Rivedi racconto'}
          </button>
        </div>
      </div>

      <div className="wf-phase-head">
        <p className="wf-eyebrow">{classic ? 'Fase 2 · Audio' : 'Montaggio · Ritmo'}</p>
        <h1 className="wf-page-title">
          Confronta <em>ritmo, pause e raccordi</em>
        </h1>
        {analysis?.summary ? (
          <p className="wf-secondary wf-phase-summary">{analysis.summary}</p>
        ) : null}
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

      {quickAudio.message ? (
        <div className="wf-banner wf-banner-info wf-banner-compact" role="status">
          <span className="wf-banner-text">{quickAudio.message}</span>
        </div>
      ) : null}

      {/* Layer 1: single compact save bar replacing duplicate AudioCompare */}
      {activeGroups.some((g) => g.analysis) ? (
        <fieldset className="wf-selection-bar" disabled={selecting}>
          <div className="wf-selection-bar-main">
            <span className="wf-secondary" style={{ fontSize: '12.5px' }}>
              Spunta un ritmo per ogni montaggio ({choices.length}/
              {activeGroups.filter((g) => g.analysis).length} scelti) e usa{' '}
              <strong>Ascolta</strong> per valutare i raccordi senza effetti.
            </span>
            <div className="wf-selection-bar-actions">
              {showNote ? (
                <input
                  className="wf-input wf-selection-note"
                  aria-label="Nota sulla scelta audio"
                  placeholder="Nota opzionale…"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              ) : null}
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                aria-expanded={showNote}
                onClick={() => setNoteOpen((prev) => !prev)}
              >
                {showNote ? 'Nascondi nota' : note ? 'Modifica nota' : '+ Nota'}
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={!choices.length || unchanged || selecting}
                onClick={() =>
                  onSelectAlternative(
                    choices[0].analysis_id,
                    choices[0].alternative_id,
                    note.trim() || 'Ritmi audio selezionati',
                    sources.length > 0 ? choices : undefined,
                  )
                }
              >
                {unchanged && choices.length
                  ? 'Ritmi salvati ✓'
                  : classic ? `Porta in Video (${choices.length})` : `Salva e vai a Immagine (${choices.length})`}
              </button>
            </div>
          </div>
          {videoPhase.analysis && !unchanged ? (
            <p className="wf-selection-warn" role="alert">
              {classic ? 'Cambiando i ritmi dovrai aggiornare le direzioni Video.' : 'Se salvi, dovrai aggiornare le proposte visive.'}
            </p>
          ) : null}
        </fieldset>
      ) : null}

      {!analysis || alternatives.length === 0 ? (
        <div className="wf-empty">
          <h2>In attesa delle alternative di ritmo audio</h2>
          {classic ? (
            <p>
              Chiedi a ChatGPT o Claude di valutare le pause e la protezione delle
              parole per ciascun montaggio selezionato e di salvare fino a 4
              profili audio tramite{' '}
              <span className="wf-code-inline">pausio_save_editorial_analysis</span>
              .
            </p>
          ) : (
            <p>Chiedi a ChatGPT o Claude di proporre ritmi diversi per ogni montaggio, rispettando le parole e le pause.</p>
          )}
        </div>
      ) : (
        <div className="wf-split">
          {/* Layer 1: unified card list with inline Pick + Quick Listen */}
          <div className="wf-alt-col">
            <div className="pq-list-bar">
              <BatchPreviewButton
                session={workflow.session}
                variant={workflow.variant}
                revision={workflow.revision}
                phase="audio"
                items={activeGroups.flatMap((g) =>
                  (g.analysis?.alternatives ?? []).map((a) => ({
                    analysisId: g.analysis!.analysis_id,
                    alternativeId: a.alternative_id,
                  })),
                )}
                disabled={selecting || phase.status === 'stale'}
              />
            </div>
            <div
              className="wf-alt-list"
              role="listbox"
              aria-label="Alternative audio"
            >
            {alternatives.map((alt) => {
              const isInspected = alt.alternative_id === inspectedId;
              const isPicked =
                picked[analysis.analysis_id] === alt.alternative_id;
              const playKey = `${analysis.analysis_id}/${alt.alternative_id}`;
              const isPlaying = quickAudio.activeKey === playKey;
              const duration = alt.duration_ms ?? sumClipDurationMs(alt.clips);

              return (
                <div
                  key={alt.alternative_id}
                  role="option"
                  aria-selected={isInspected}
                  tabIndex={0}
                  className={[
                    'wf-alt-card',
                    'wf-audio-card',
                    isInspected ? 'is-inspected' : '',
                    isPicked ? 'is-locked' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')}
                  onClick={() => setInspectedId(alt.alternative_id)}
                  onKeyDown={(e) => {
                    if (e.target !== e.currentTarget) return;
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      setInspectedId(alt.alternative_id);
                    }
                  }}
                >
                  <div className="wf-alt-top">
                    <div className="wf-alt-badges">
                      <span className="pill tabular">#{alt.rank}</span>
                      {!classic && (
                        <ChoiceBadge
                          picked={isPicked}
                          saved={initialPicked[analysis.analysis_id] === alt.alternative_id}
                        />
                      )}
                      {alt.rank === 1 ? (
                        <span className="pill pill-accent">Consigliata</span>
                      ) : null}
                      <span
                        className={`pill ${alt.protected_words_ok ? 'pill-keep' : 'pill-danger'}`}
                      >
                        {alt.protected_words_ok ? (classic ? 'ASR OK' : 'Parole rispettate') : 'Da verificare'}
                      </span>
                      <QueueStatusPill
                        phase="audio"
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
                    <span>{formatRemovedSeconds(alt.pause_removed_ms)}</span>
                    <span>{alt.joins_count} raccordi</span>
                    {classic && <span>VAD: {alt.vad_profile || '—'}</span>}
                  </div>

                  <div
                    className="wf-audio-card-actions"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <label
                      className={`wf-select-chip${isPicked ? ' is-checked' : ''}`}
                    >
                      <input
                        type="checkbox"
                        checked={isPicked}
                        disabled={selecting}
                        aria-label={classic ? undefined : `Scegli il ritmo ${alt.title}`}
                        onChange={() =>
                          setPicked((prev) => ({
                            ...prev,
                            [analysis.analysis_id]:
                              prev[analysis.analysis_id] === alt.alternative_id
                                ? ''
                                : alt.alternative_id,
                          }))
                        }
                      />
                      <span className="wf-select-chip-check" aria-hidden="true">
                        {isPicked ? '✓' : '+'}
                      </span>
                      <span>{isPicked ? 'Selezionato' : 'Scegli'}</span>
                    </label>

                    <button
                      type="button"
                      className={`btn btn-sm ${isPlaying ? 'btn-primary' : 'btn-outline'}`}
                      onClick={() =>
                        isPlaying
                          ? quickAudio.stop()
                          : void quickAudio.play(playKey, alt.clips)
                      }
                    >
                      {isPlaying ? 'Stop' : 'Ascolta'}
                    </button>
                  </div>

                  {isPlaying ? (
                    <div
                      className="wf-audio-progress"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <input
                        type="range"
                        min={0}
                        max={Math.max(1, duration)}
                        value={Math.min(quickAudio.elapsed, duration)}
                        aria-label="Posizione ascolto audio"
                        onChange={(e) =>
                          void quickAudio.play(
                            playKey,
                            alt.clips,
                            Number(e.target.value),
                          )
                        }
                      />
                      <span className="wf-audio-elapsed mono tabular">
                        {formatMs(quickAudio.elapsed)}
                      </span>
                    </div>
                  ) : null}
                </div>
              );
            })}
            </div>
          </div>

          {/* Layer 2 (Video-first hero stage + side inspector with tabs) */}
          {detail ? (
            <article
              className="wf-detail-pane"
              aria-label="Dettaglio ritmo audio"
            >
              <div className="wf-detail-with-preview">
                <AlternativePreview
                  session={workflow.session}
                  variant={workflow.variant}
                  revision={workflow.revision}
                  phase="audio"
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
                      <p className="wf-eyebrow">{!classic && 'Anteprima · '}Alternativa #{detail.rank}</p>
                      <h2 className="wf-card-title">{detail.title}</h2>
                    </div>
                    <div className="wf-alt-badges">
                      <span
                        className={`pill ${detail.protected_words_ok ? 'pill-keep' : 'pill-danger'}`}
                      >
                        {detail.protected_words_ok ? (classic ? 'Tempi ASR OK' : 'Parole rispettate') : 'Da verificare'}
                      </span>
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
                      <div className="wf-metric-label">{classic ? 'Profilo VAD' : 'Rilevamento voce'}</div>
                      <div className="wf-metric-value" style={{ fontSize: '14px' }}>
                        {detail.vad_profile || '—'}
                      </div>
                    </div>
                  </div>

                  <ProposalDetails classic={classic} detail={detail} heading="Perché sceglierlo" />

                  <DetailTabs
                    ariaLabel="Ispezione ritmo audio"
                    active={activeTab}
                    onChange={setActiveTab}
                    tabs={[
                      {
                        id: 'edges',
                        label: 'Bordi da ascoltare',
                        count: detail.uncertain_edges?.length ?? 0,
                      },
                      {
                        id: 'clips',
                        label: 'Clip risultanti',
                        count: detail.clips?.length ?? 0,
                      },
                      { id: 'notes', label: 'Dettagli VAD e limiti' },
                    ]}
                  />

                  <div className="wf-tab-panel" role="tabpanel">
                {activeTab === 'edges' ? (
                  detail.uncertain_edges?.length ? (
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
                  )
                ) : null}

                {activeTab === 'clips' ? (
                  detail.clips?.length ? (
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
                  ) : (
                    <p className="wf-muted" style={{ margin: 0 }}>
                      Nessuna clip presente.
                    </p>
                  )
                ) : null}

                {activeTab === 'notes' ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                    <div className="wf-detail-section">
                      <h3 className="wf-section-label">Profilo VAD</h3>
                      <p className="wf-secondary" style={{ margin: 0 }}>
                        {detail.vad_profile || 'Non specificato'}
                      </p>
                    </div>
                    {detail.identical_to ? (
                      <div className="wf-detail-section">
                        <h3 className="wf-section-label">Equivalenza</h3>
                        <p className="wf-muted" style={{ margin: 0 }}>
                          Identica a {detail.identical_to}
                        </p>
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
                    {detail.evidence_refs?.length ? (
                      <div className="wf-detail-section">
                        <h3 className="wf-section-label">Evidenze</h3>
                        <div className="wf-ref-list">
                          {detail.evidence_refs.map((ref, idx) => (
                            <span key={`${ref}-${idx}`} className="wf-ref-chip">
                              {ref}
                            </span>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>
                ) : null}
                  </div>
                </div>
              </div>
            </article>
          ) : null}
        </div>
      )}

      {detail && analysis && detail.clips?.length ? (
        <QuickCutDrawer
          open={quickCutOpen}
          onClose={() => setQuickCutOpen(false)}
          step="audio"
          workflow={workflow}
          takes={takes}
          clips={detail.clips}
          clipWords={detailQuery.data?.clip_words ?? detailQuery.data?.review?.clip_words}
          contextTitle={detail.title}
          alternatives={alternatives}
          analysisId={analysis.analysis_id}
          alternativeId={detail.alternative_id}
          contentAlternativeId={current?.alternative_id}
          onSaved={({ createdAlternativeId, overwritten, previousAnalysisId, title }) => {
            if (createdAlternativeId) {
              pendingInspectId.current = createdAlternativeId;
              setInspectedId(createdAlternativeId);
            }
            setUndoNotice({
              phase: 'audio',
              previousAnalysisId,
              text: overwritten
                ? `Proposta Audio «${title ?? detail.title}» aggiornata.`
                : `Nuova proposta Audio «${title ?? ''}» salvata.`,
            });
          }}
        />
      ) : null}
    </div>
  );
}
