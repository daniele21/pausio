import { ProposalDetails, ChoiceBadge } from './ProposalDetails';
import { SignatureEnding } from './SignatureEnding';
import { BrandControl } from './BrandControl';
import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { fetchWorkflowAlternative, workflowPreviewFrameUrl } from '../api/client';
import type { TakeItem, VideoAlternative, VideoChoice, WorkflowState } from '../api/types';
import { formatMs, sumClipDurationMs } from '../utils/format';
import { AlternativePreview } from './AlternativePreview';
import { BatchPreviewButton, QueueStatusPill } from './PreviewQueueDrawer';
import { DetailTabs } from './DetailTabs';
import { QuickCutDrawer } from './QuickCutDrawer';
import { QuickCutBanner, type QuickCutUndoState } from './QuickCutBanner';

function endingMs(alt?: VideoAlternative | null) {
  const template = alt?.commands?.find(c => c.type === 'style.outro.set')?.payload.template;
  return template === 'A' ? 4600 : template === 'B' ? 2900 : 0;
}

const GRAPHIC_CMD_PREFIXES = [
  'graphic.overlay.',
  'scene.template.',
  'image.overlay.',
  'video.overlay.',
  'video.transform.',
  'video.transition.',
];

interface VideoWorkspaceProps {
  classic?: boolean;
  workflow: WorkflowState;
  takes: TakeItem[];
  selecting: boolean;
  onSelectAlternative: (
    analysisId: string,
    alternativeId: string,
    reason: string,
    videoChoices?: VideoChoice[],
  ) => void;
  onGoToAudio: () => void;
}

export function VideoWorkspace({
  classic = false,
  workflow,
  takes,
  selecting,
  onSelectAlternative,
  onGoToAudio,
}: VideoWorkspaceProps) {
  const audioPhase = workflow.phases.audio;
  const activeSources = audioPhase.selection?.video_sources ?? [];
  const previous = (workflow.previous_video_sources ?? []).filter(({ source }) =>
    !activeSources.some((active) => active.content_alternative_id === source.content_alternative_id),
  );
  const historicalSources = previous.map(({ source }) => source);
  const sources = [...activeSources, ...historicalSources];
  const saved = new Map(previous.map(p => [p.source.content_alternative_id, p.analysis]));
  const analysisFor = (id: string) => saved.get(id) ?? workflow.phases.video.by_source?.[id];
  const [showHistorical, setShowHistorical] = useState(false);
  const [tab, setTab] = useState('');
  const availableSources = classic || showHistorical || !activeSources.length ? sources : activeSources;
  const current =
    availableSources.find((s) => s.content_alternative_id === tab) ??
    availableSources.find(
      (s) =>
        s.content_alternative_id ===
        workflow.phases.video.selection?.content_alternative_id,
    ) ??
    availableSources[0];
  const historical = current && saved.has(current.content_alternative_id);
  const audioSel = current ?? audioPhase.selection;
  const lockedAudioAlt = audioPhase.analysis?.alternatives.find(
    (a) => a.alternative_id === audioSel?.alternative_id,
  );
  const audioDurationMs =
    audioSel?.duration_ms ??
    lockedAudioAlt?.duration_ms ??
    sumClipDurationMs(lockedAudioAlt?.clips);

  const phase = workflow.phases.video;
  const analysis = current
    ? analysisFor(current.content_alternative_id)
    : phase.analysis;
  const selection =
    !current ||
    phase.selection?.content_alternative_id === current.content_alternative_id
      ? phase.selection
      : null;
  const savedVideoChoices: VideoChoice[] = (
    phase.selection?.video_choices?.length
      ? phase.selection.video_choices
      : phase.selection
        ? [{ analysis_id: phase.selection.analysis_id, alternative_id: phase.selection.alternative_id }]
        : []
  ).map((c) => ({ analysis_id: c.analysis_id, alternative_id: c.alternative_id }));
  const [pickedChoices, setPickedChoices] = useState<VideoChoice[]>(savedVideoChoices);
  const choiceKey = (c: VideoChoice) => `${c.analysis_id}::${c.alternative_id}`;
  const savedKeysSignature = savedVideoChoices.map(choiceKey).join('|');
  useEffect(() => {
    setPickedChoices(savedVideoChoices);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workflow.session, workflow.variant, phase.selection?.selection_id, savedKeysSignature]);
  const pickedSet = new Set(pickedChoices.map(choiceKey));
  const choicesUnchanged =
    pickedChoices.length === savedVideoChoices.length &&
    pickedChoices.every((c, idx) => choiceKey(c) === choiceKey(savedVideoChoices[idx]));
  const togglePicked = (analysisId: string, alternativeId: string) => {
    const key = `${analysisId}::${alternativeId}`;
    setPickedChoices((prev) => {
      if (prev.some((c) => choiceKey(c) === key)) {
        return prev.filter((c) => choiceKey(c) !== key);
      }
      if (prev.length >= 8) return prev;
      return [...prev, { analysis_id: analysisId, alternative_id: alternativeId }];
    });
  };
  const promotePrimary = (analysisId: string, alternativeId: string) => {
    const key = `${analysisId}::${alternativeId}`;
    setPickedChoices((prev) => {
      const target = prev.find((c) => choiceKey(c) === key);
      if (!target) return prev;
      return [target, ...prev.filter((c) => choiceKey(c) !== key)];
    });
  };
  const findPickedMeta = (c: VideoChoice) => {
    for (const src of sources) {
      const a = analysisFor(src.content_alternative_id);
      if (a && a.analysis_id === c.analysis_id) {
        const alt = a.alternatives.find((x) => x.alternative_id === c.alternative_id);
        return {
          title: alt?.title ?? c.alternative_id,
          sourceId: src.content_alternative_id,
          sourceTitle: src.title,
          historical: saved.has(src.content_alternative_id),
        };
      }
    }
    const single = phase.analysis;
    if (single && single.analysis_id === c.analysis_id) {
      const alt = single.alternatives.find((x) => x.alternative_id === c.alternative_id);
      return {
        title: alt?.title ?? c.alternative_id,
        sourceId: '',
        sourceTitle: '',
        historical: false,
      };
    }
    return { title: c.alternative_id, sourceId: '', sourceTitle: '', historical: false };
  };
  const currentPickedMeta = pickedChoices.map((c) => ({ choice: c, ...findPickedMeta(c) }));
  const alternatives = [...(analysis?.alternatives ?? [])].sort(
    (a, b) => a.rank - b.rank,
  );

  const [inspectedId, setInspectedId] = useState<string>('');
  const pendingInspectId = useRef<string>('');
  const [reason, setReason] = useState<string>('');
  const [activeTab, setActiveTab] = useState<string>('beats');
  const [quickCutOpen, setQuickCutOpen] = useState(false);
  const [undoNotice, setUndoNotice] = useState<QuickCutUndoState | null>(null);
  const [beatFilter, setBeatFilter] = useState<'all' | 'visual' | 'camera'>('all');
  const [noteOpen, setNoteOpen] = useState(false);
  const showNote = noteOpen || (classic && Boolean(reason));
  const [previewToken, setPreviewToken] = useState<string | null>(null);
  const previewKey = JSON.stringify([workflow.session, workflow.variant, workflow.revision,
    analysis?.analysis_id, inspectedId, workflow.sound_profile?.version]);
  const [seekRequest, setSeekRequest] = useState<{ key: string; ms: number; seq: number } | null>(null);
  const styleLabel = (id?: string | null) => {
    if (!id) return 'Standard';
    const match = workflow.brand_catalog?.find((b) => b.profile_id === id);
    return match?.label ?? id.replace(/_/g, ' ');
  };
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

  // Guided mode saves one note for the whole selection, even across audio sources.
  const savedReason = classic
    ? (selection?.alternative_id === inspectedId ? selection.reason : '')
    : phase.selection?.reason;
  const noteScope = classic ? inspectedId : phase.selection?.selection_id;
  useEffect(() => {
    setReason(savedReason || '');
  }, [workflow.session, workflow.variant, savedReason, noteScope]);

  const inspectedSummary =
    alternatives.find((a) => a.alternative_id === inspectedId) ?? null;

  const detailQuery = useQuery({
    queryKey: [
      'workflow-alternative',
      workflow.session,
      workflow.variant,
      analysis?.analysis_id,
      inspectedId,
      workflow.sound_profile?.version,
      workflow.revision,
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

  const effectiveDurationMs =
    endingMs(detail) + (detail?.duration_ms ??
    (detail?.clips?.length ? sumClipDurationMs(detail.clips) : audioDurationMs));
  const videoEditClips = detail?.clips?.length ? detail.clips : detailQuery.data?.source_clips ?? [];
  const renderedVisuals =
    detailQuery.data?.alternative_id === inspectedId
      ? detailQuery.data.rendered_visuals ?? []
      : [];
  const mergedBeats = detail
    ? [...renderedVisuals, ...(detail.visual_beats ?? []).filter((beat) =>
        !renderedVisuals.some((v) => (v.kind === 'motion_a' || v.kind === 'motion_c') &&
          v.kind === beat.kind && v.output_start_ms === beat.output_start_ms),
      )].sort(
        (a, b) => a.output_start_ms - b.output_start_ms,
      )
    : [];
  const hasBuiltinVisuals =
    renderedVisuals.length > 0 || detail?.style_profile === 'ibrida_avorio';
  const isCameraBeat = (kind: string) => kind.toLowerCase() === 'camera';
  const visualOnlyCount = mergedBeats.filter((b) => !isCameraBeat(b.kind)).length;
  const cameraOnlyCount = mergedBeats.length - visualOnlyCount;
  const visibleBeats =
    beatFilter === 'visual'
      ? mergedBeats.filter((b) => !isCameraBeat(b.kind))
      : beatFilter === 'camera'
        ? mergedBeats.filter((b) => isCameraBeat(b.kind))
        : mergedBeats;
  const activeToken =
    previewToken ??
    (detailQuery.data?.alternative_id === inspectedId
      ? detailQuery.data.preview_token ?? null
      : null);

  if (!audioSel) {
    return (
      <div className="wf-empty">
        <p className="wf-eyebrow">{classic ? 'Fase 3 · Video' : 'Rifinitura · Immagine'}</p>
        <h2>{classic ? 'Blocca prima il ritmo audio' : 'Scegli prima il ritmo'}</h2>
        <p>
          La direzione visiva (sottotitoli, grafiche e punch-in) si ancora ai
          tempi di uscita del montaggio audio scelto.
        </p>
        <button
          type="button"
          className="btn btn-primary"
          onClick={onGoToAudio}
        >
          {classic ? 'Vai a Audio' : 'Vai a Ritmo'}
        </button>
      </div>
    );
  }

  return (
    <div className="wf-workspace">
      <div className="wf-context-bar wf-context-bar-compact">
        <div className="wf-context-top-row">
          {sources.length > 0 ? (
            <div
              className="wf-source-tabs"
              role="group"
              aria-label="Sorgenti audio per Video"
            >
              {(showHistorical || historical ? sources : activeSources.length ? activeSources : sources).map((source) => {
                const id = source.content_alternative_id;
                const name = workflow.phases.content.selection?.audio_sources?.find(
                  (s) => s.alternative_id === id,
                )?.title;
                const isCurrent = current === source;
                const ready = Boolean(analysisFor(id));
                const isHist = saved.has(id);
                return (
                  <button
                    type="button"
                    key={id}
                    aria-pressed={isCurrent}
                    className={`wf-source-pill${isCurrent ? ' is-active' : ''}`}
                    onClick={() => setTab(id)}
                  >
                    <span className="wf-source-pill-title">
                      {name && name !== source.title ? `${name} · ` : ''}
                      {source.title}
                    </span>
                    <span
                      className={`pill ${ready ? (isHist ? 'pill-muted' : 'pill-selected') : 'pill-muted'}`}
                    >
                      {ready
                        ? `${analysisFor(id)?.alternatives.length}${isHist ? ' · storico' : ''}`
                        : 'Da analizzare'}
                    </span>
                  </button>
                );
              })}
              {historicalSources.length > 0 && activeSources.length > 0 && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm wf-history-toggle"
                  aria-expanded={showHistorical || Boolean(historical)}
                  onClick={() => {
                    if (historical) {
                      pendingInspectId.current = '';
                      setTab('');
                      setShowHistorical(false);
                    } else {
                      setShowHistorical((prev) => !prev);
                    }
                  }}
                >
                  {showHistorical || historical
                    ? 'Nascondi storico'
                    : `Storico (${historicalSources.length})`}
                </button>
              )}
            </div>
          ) : (
            <div />
          )}

          <div className="wf-context-meta">
            <span>
              <strong>{classic ? 'Audio ✓' : historical ? 'Ritmo precedente' : 'Ritmo salvato ✓'}</strong> ·{' '}
              <span className="mono">{formatMs(audioDurationMs)}</span>
              {!current && lockedAudioAlt?.title ? ` · ${lockedAudioAlt.title}` : ''}
            </span>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={onGoToAudio}
            >
              {classic ? 'Rivedi Audio' : 'Rivedi ritmo'}
            </button>
          </div>
        </div>

        <BrandControl key={workflow.session + "/" + workflow.variant} workflow={workflow} />
      </div>

      <div className="wf-phase-head wf-phase-head-compact">
        <div className="wf-phase-head-inline">
          <p className="wf-eyebrow" style={{ margin: 0 }}>{classic ? 'Fase 3 · Video' : 'Rifinitura · Immagine'}</p>
          <h1 className="wf-page-title wf-page-title-compact">
            Scegli la <em>direzione visiva</em>
          </h1>
        </div>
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

      {current && analysis && detail && !historical && !phase.selection && !phase.stale_reason && (
        <SignatureEnding key={analysis.analysis_id + detail.alternative_id}
          workflow={workflow} source={current.content_alternative_id}
          analysisId={analysis.analysis_id} base={detail} full={alternatives.length >= 4}
          onCreated={id => { pendingInspectId.current = id; }} />
      )}

      <QuickCutBanner
        workflow={workflow}
        notice={undoNotice}
        onDismiss={() => setUndoNotice(null)}
        onGoToAudio={onGoToAudio}
      />

      {!analysis || alternatives.length === 0 ? (
        <div className="wf-empty">
          <h2>In attesa delle direzioni visive</h2>
          {classic ? (
            <p>
              Chiedi a ChatGPT o Claude di proporre fino a 3 direzioni visive
              sobrie e coerenti con il brief tramite{' '}
              <span className="wf-code-inline">pausio_save_editorial_analysis</span>
              .
            </p>
          ) : (
            <p>Chiedi a ChatGPT o Claude di proporre fino a tre stili visivi coerenti con il brief.</p>
          )}
        </div>
      ) : (
        <div className="wf-split">
          {/* Layer 1: minimal scannable comparison list */}
          <div className="wf-alt-col">
            {analysis ? (
              <div className="pq-list-bar">
                <BatchPreviewButton
                  session={workflow.session}
                  variant={workflow.variant}
                  revision={workflow.revision}
                  phase="video"
                  items={alternatives.map((a) => ({
                    analysisId: analysis.analysis_id,
                    alternativeId: a.alternative_id,
                  }))}
                  disabled={selecting || historical}
                />
              </div>
            ) : null}
            <div
              className="wf-alt-list"
              role="listbox"
              aria-label="Direzioni visive"
            >
            {alternatives.map((alt) => {
              const isInspected = alt.alternative_id === inspectedId;
              const altKey = analysis ? `${analysis.analysis_id}::${alt.alternative_id}` : '';
              const isPicked = Boolean(altKey && pickedSet.has(altKey));
              const wasSaved = savedVideoChoices.some((choice) => choiceKey(choice) === altKey);
              const isPrimary =
                pickedChoices.length > 0 && choiceKey(pickedChoices[0]) === altKey;
              const isLocked =
                selection?.analysis_id === analysis?.analysis_id &&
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
                    isPicked || (classic && isLocked) ? 'is-locked' : '',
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
                      {!classic ? (
                        <>
                          {isPrimary && <span className="pill pill-accent">★ Primaria</span>}
                          <ChoiceBadge picked={isPicked} saved={wasSaved} />
                        </>
                      ) : isPrimary ? (
                        <span className="pill pill-selected">★ Primaria</span>
                      ) : isPicked || isLocked ? (
                        <span className="pill pill-selected">Scelta ✓</span>
                      ) : null}
                      {alt.direction_label ? (
                        <span className="pill">{alt.direction_label}</span>
                      ) : null}
                      {analysis ? (
                        <QueueStatusPill
                          phase="video"
                          analysisId={analysis.analysis_id}
                          alternativeId={alt.alternative_id}
                          revision={workflow.revision}
                        />
                      ) : null}
                    </div>
                  </div>

                  <h3 className="wf-alt-title">{alt.title}</h3>

                  <div className="wf-alt-meta tabular">
                    <span className="mono">
                      {formatMs(
                        endingMs(alt) + (alt.duration_ms ??
                          (alt.clips?.length ? sumClipDurationMs(alt.clips) : audioDurationMs)),
                      )}
                    </span>
                    <span>{styleLabel(alt.style_profile)}</span>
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
              aria-label="Dettaglio direzione visiva"
            >
              <div className="wf-detail-with-preview">
                <AlternativePreview key={previewKey}
                  session={workflow.session}
                  variant={workflow.variant}
                  revision={workflow.revision}
                  phase="video"
                  analysisId={analysis.analysis_id}
                  alternativeId={detail.alternative_id}
                  initialToken={detailQuery.data?.preview_token}
                  durationLabel={formatMs(effectiveDurationMs)}
                  seekRequest={seekRequest?.key === previewKey ? seekRequest : null}
                  onTokenChange={setPreviewToken}
                />
                <div className="wf-detail-body">
                  <div className="wf-card-header" style={{ marginBottom: 0 }}>
                    <div>
                      <p className="wf-eyebrow">{!classic && 'Anteprima · '}Direzione #{detail.rank}</p>
                      <h2 className="wf-card-title">{detail.title}</h2>
                    </div>
                    <div className="wf-alt-badges">
                      {detail.direction_label ? (
                        <span className="pill pill-accent">
                          {detail.direction_label}
                        </span>
                      ) : null}
                      {!historical && videoEditClips.length ? (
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

                  <div className="wf-human-meta" aria-label="Caratteristiche principali">
                    <span className="mono wf-human-dur">{formatMs(effectiveDurationMs)}</span>
                    <span className="wf-human-sep" aria-hidden="true">·</span>
                    <span>{styleLabel(detail.style_profile)}</span>
                    {mergedBeats.length > 0 ? (
                      <>
                        <span className="wf-human-sep" aria-hidden="true">·</span>
                        <span className="tabular">{mergedBeats.length} visual</span>
                      </>
                    ) : null}
                    {workflow.sound_profile?.settings.director.automatic ? (
                      <>
                        <span className="wf-human-sep" aria-hidden="true">·</span>
                        <span className="pill pill-keep">
                          Audio {workflow.sound_profile.settings.intensity}
                        </span>
                      </>
                    ) : null}
                  </div>

                  <ProposalDetails classic={classic} detail={detail} heading="Perché sceglierla" />
                  {workflow.brand_profile === 'moltisanti_ac' && !historical &&
                   detailQuery.data?.alternative_id === inspectedId &&
                   !renderedVisuals.some((v) => v.kind === 'motion_a' || v.kind === 'motion_c') && (
                    <p className="wf-muted" role="status">
                      Nessuna scena A+C. Verifica tempi parola, spazio libero e direzione.
                      Puoi chiedere al Director un passaggio preciso.
                    </p>
                  )}

                  {(detail.visual_beats?.length ?? 0) > 0 &&
                  !hasBuiltinVisuals &&
                  !(detail.commands ?? []).some((c) =>
                    GRAPHIC_CMD_PREFIXES.some((p) => c.type.startsWith(p)),
                  ) ? (
                    <div className="wf-banner wf-banner-info wf-banner-compact" role="note">
                      <span className="wf-banner-text">
                        I beat visivi sono descrittivi: questa proposta contiene solo
                        comandi sottotitoli. Chiedi all’AI Director di aggiungere
                        comandi grafici (<span className="mono">graphic.overlay.add</span>,{' '}
                        <span className="mono">scene.template.add</span> o asset
                        HyperFrames) per vederli renderizzati nel video.
                      </span>
                    </div>
                  ) : null}

                  {historical ? <p className="wf-muted" style={{ margin: 0, fontSize: '12.5px' }}>Proposta precedente con il suo audio originale · Solo anteprima</p> :
                  <div className="wf-action-compact-wrap">
                    <div className="wf-action-inline">
                      {(() => {
                        const herePicked = pickedSet.has(`${analysis.analysis_id}::${detail.alternative_id}`);
                        return (
                          <button
                            type="button"
                            className={`btn btn-wrap ${herePicked ? 'btn-keep' : 'btn-primary'}`}
                            aria-pressed={herePicked}
                            disabled={selecting || (!herePicked && pickedChoices.length >= 8)}
                            onClick={() => togglePicked(analysis.analysis_id, detail.alternative_id)}
                          >
                            {herePicked ? 'Selezionata ✓ (rimuovi)' : '+ Aggiungi alla selezione'}
                          </button>
                        );
                      })()}
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        aria-expanded={showNote}
                        onClick={() => setNoteOpen((prev) => !prev)}
                      >
                        {showNote ? 'Nascondi nota' : reason ? 'Modifica nota' : '+ Nota'}
                      </button>
                    </div>
                    {!classic && pickedChoices.length >= 8 && (
                      <span className="wf-secondary" role="status">
                        Hai scelto 8 proposte. Rimuovine una per aggiungerne un’altra.
                      </span>
                    )}
                    {showNote && (
                      <input
                        type="text"
                        className="wf-input wf-selection-note"
                        aria-label="Nota sulla scelta (opzionale)"
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        placeholder="Nota opzionale sulla scelta…"
                        disabled={selecting}
                      />
                    )}
                  </div>}

                  <DetailTabs
                    ariaLabel="Ispezione direzione visiva"
                    active={activeTab}
                    onChange={setActiveTab}
                    tabs={[
                      {
                        id: 'beats',
                        label: renderedVisuals.length ? 'Visual e beat' : 'Storyboard',
                        count: mergedBeats.length,
                      },
                      { id: 'notes', label: 'Note e limiti' },
                      {
                        id: 'commands',
                        label: 'Dettagli tecnici',
                        count: detail.commands?.length ?? 0,
                      },
                    ]}
                  />

                  <div className="wf-tab-panel" role="tabpanel">
                {activeTab === 'beats' ? (
                  mergedBeats.length ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                      {visualOnlyCount > 0 && cameraOnlyCount > 0 ? (
                        <div className="wf-beat-filter" role="group" aria-label="Filtra visual e beat">
                          <button
                            type="button"
                            className={`wf-source-pill${beatFilter === 'all' ? ' is-active' : ''}`}
                            onClick={() => setBeatFilter('all')}
                          >
                            Tutti ({mergedBeats.length})
                          </button>
                          <button
                            type="button"
                            className={`wf-source-pill${beatFilter === 'visual' ? ' is-active' : ''}`}
                            onClick={() => setBeatFilter('visual')}
                          >
                            Visual ({visualOnlyCount})
                          </button>
                          <button
                            type="button"
                            className={`wf-source-pill${beatFilter === 'camera' ? ' is-active' : ''}`}
                            onClick={() => setBeatFilter('camera')}
                          >
                            Camera ({cameraOnlyCount})
                          </button>
                        </div>
                      ) : null}

                      <div className="wf-visual-grid">
                        {visibleBeats.map((beat, idx) => {
                          const sampleMs =
                            beat.output_start_ms +
                            Math.min(Math.floor(beat.duration_ms / 2), 1200);
                          const thumbUrl = activeToken
                            ? workflowPreviewFrameUrl(
                                workflow.session,
                                workflow.variant,
                                workflow.revision,
                                activeToken,
                                sampleMs,
                              )
                            : null;
                          return (
                            <button
                              key={`beat-${beat.output_start_ms}-${beat.kind}-${idx}`}
                              type="button"
                              className="wf-visual-card"
                              onClick={() =>
                                setSeekRequest((prev) => ({
                                  key: previewKey,
                                  ms: sampleMs,
                                  seq: (prev?.seq ?? 0) + 1,
                                }))
                              }
                              title={`Vai a ${formatMs(sampleMs)} nel video`}
                            >
                              <div className="wf-visual-thumb">
                                {thumbUrl ? (
                                  <img
                                    src={thumbUrl}
                                    alt={beat.label}
                                    loading="lazy"
                                  />
                                ) : (
                                  <span className="wf-visual-thumb-empty mono">
                                    9:16
                                  </span>
                                )}
                              </div>
                              <div className="wf-visual-info">
                                <div className="wf-visual-top">
                                  <span className="wf-beat-time mono">
                                    {formatMs(beat.output_start_ms)}
                                  </span>
                                  <span className="pill">{beat.kind}</span>
                                </div>
                                <strong className="wf-visual-title">
                                  {beat.label}
                                </strong>
                                <span className="wf-visual-dur mono">
                                  {(beat.duration_ms / 1000).toFixed(2)} s
                                </span>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ) : (
                    <p className="wf-muted" style={{ margin: 0 }}>
                      Nessun beat grafico previsto (solo volto e sottotitoli).
                    </p>
                  )
                ) : null}

                {activeTab === 'commands' ? (
                  detail.commands?.length ? (
                    <div className="wf-item-list">
                      {detail.commands.map((cmd, idx) => (
                        <div key={`cmd-${cmd.type}-${idx}`} className="wf-list-row">
                          <div className="wf-list-row-main">
                            <div className="wf-list-row-title mono">
                              {cmd.type}
                            </div>
                            <div className="wf-list-row-reason">
                              {Object.keys(cmd.payload || {}).join(', ') ||
                                'Nessun parametro'}
                            </div>
                          </div>
                          <span className="pill pill-muted tabular">
                            #{idx + 1}
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="wf-muted" style={{ margin: 0 }}>
                      Nessun comando tipizzato associato.
                    </p>
                  )
                ) : null}

                {activeTab === 'notes' ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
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
                    {!detail.identical_to &&
                    !detail.limitations &&
                    !detail.evidence_refs?.length ? (
                      <p className="wf-muted" style={{ margin: 0 }}>
                        Nessuna nota aggiuntiva dichiarata.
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
      )}

      {!historical && (pickedChoices.length > 0 || savedVideoChoices.length > 0) ? (
        <section className="wf-video-picked-bar" aria-label="Direzioni video selezionate">
          <div className="wf-video-picked-list">
            {!classic && pickedChoices.length > 0 && (
              <span className="wf-secondary" role="status">
                {choicesUnchanged ? 'Selezione salvata.' : 'Modifiche da salvare.'} Applica al montaggio in Consegna.
              </span>
            )}
            {currentPickedMeta.length === 0 ? (
              <span className="wf-muted" style={{ fontSize: '12.5px' }}>
                Seleziona una o più direzioni visive (anche da proposte audio diverse).
              </span>
            ) : (
              currentPickedMeta.map(({ choice, title, sourceId, sourceTitle, historical: archived }, idx) => (
                <div
                  key={choiceKey(choice)}
                  className={`wf-video-picked-chip${idx === 0 ? ' is-primary' : ''}`}
                >
                  <button
                    type="button"
                    className="wf-video-picked-jump"
                    onClick={() => {
                      if (archived) setShowHistorical(true);
                      if (sourceId) setTab(sourceId);
                      pendingInspectId.current = choice.analysis_id === analysis?.analysis_id ? '' : choice.alternative_id;
                      setInspectedId(choice.alternative_id);
                    }}
                  >
                    {idx === 0 ? <span className="pill pill-accent">★ Primaria</span> : null}
                    {sourceTitle ? <span className="wf-muted">{sourceTitle} ·</span> : null}
                    <strong>{title}</strong>
                  </button>
                  {idx > 0 ? (
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      title="Imposta come primaria per la revisione"
                      aria-label={`Imposta ${title} come primaria`}
                      disabled={selecting}
                      onClick={() => promotePrimary(choice.analysis_id, choice.alternative_id)}
                    >
                      ★
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    aria-label={`Rimuovi ${title}`}
                    disabled={selecting}
                    onClick={() => togglePicked(choice.analysis_id, choice.alternative_id)}
                  >
                    ×
                  </button>
                </div>
              ))
            )}
          </div>
          <button
            type="button"
            className={`btn btn-sm ${choicesUnchanged && pickedChoices.length > 0 ? 'btn-keep' : 'btn-primary'}`}
            disabled={selecting || pickedChoices.length === 0 || choicesUnchanged}
            onClick={() => {
              const primary = pickedChoices[0];
              onSelectAlternative(
                primary.analysis_id,
                primary.alternative_id,
                reason.trim(),
                pickedChoices,
              );
            }}
          >
            {selecting
              ? 'Salvataggio…'
              : choicesUnchanged && pickedChoices.length > 0
                ? classic ? `Selezione bloccata (${pickedChoices.length}) ✓` : `Selezione salvata (${pickedChoices.length}) ✓`
                : classic ? `Blocca selezione Video (${pickedChoices.length})` : `Salva selezione (${pickedChoices.length})`}
          </button>
        </section>
      ) : null}

      {!historical && detail && analysis && videoEditClips.length ? (
        <QuickCutDrawer
          open={quickCutOpen}
          onClose={() => setQuickCutOpen(false)}
          step="video"
          workflow={workflow}
          takes={takes}
          clips={videoEditClips}
          clipWords={detailQuery.data?.clip_words ?? detailQuery.data?.review?.clip_words}
          contextTitle={detail.title}
          alternatives={alternatives}
          analysisId={analysis.analysis_id}
          alternativeId={detail.alternative_id}
          contentAlternativeId={
            detailQuery.data?.audio_source?.content_alternative_id ??
            current?.content_alternative_id ??
            undefined
          }
          onSaved={({ createdAlternativeId, overwritten, previousAnalysisId, title }) => {
            if (createdAlternativeId) {
              pendingInspectId.current = createdAlternativeId;
              setInspectedId(createdAlternativeId);
            }
            setUndoNotice({
              phase: 'video',
              previousAnalysisId,
              text: overwritten
                ? `Proposta Video «${title ?? detail.title}» aggiornata mantenendo stile e sottotitoli.`
                : `Nuova proposta Video «${title ?? ''}» salvata mantenendo stile e sottotitoli.`,
            });
          }}
        />
      ) : null}
    </div>
  );
}
