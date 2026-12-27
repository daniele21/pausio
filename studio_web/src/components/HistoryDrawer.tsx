import { useEffect, useState } from 'react';
import { fetchWorkflowAlternative } from '../api/client';
import type {
  AlternativeDetail,
  ArchivedRecord,
  EditablePhaseKey,
  WorkflowState,
} from '../api/types';
import { formatMs, PHASE_LABELS } from '../utils/format';

interface HistoryDrawerProps {
  open: boolean;
  workflow: WorkflowState;
  restoring: boolean;
  error: string | null;
  onClose: () => void;
  onRestore: (analysisId: string, targetVariant?: string) => void;
}

type PhaseFilter = 'all' | EditablePhaseKey;

function formatDate(raw: number | string | undefined): string {
  if (!raw) return '—';
  const ts = typeof raw === 'number' ? raw * 1000 : Date.parse(String(raw));
  if (!Number.isFinite(ts)) return '—';
  return new Date(ts).toLocaleString('it-IT', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function actorLabel(actor: string | undefined): string {
  if (actor === 'mcp') return 'AI Director';
  if (actor === 'studio') return 'Studio';
  return actor || '—';
}

function phaseLabel(phase: EditablePhaseKey | undefined): string {
  if (!phase) return '—';
  return PHASE_LABELS[phase]?.title ?? phase;
}

function staleReasonLabel(reasons: string[] | undefined): string | null {
  if (!reasons?.length) return null;
  const map: Record<string, string> = {
    superseded: 'Sostituita da versione più recente',
    brief_changed: 'Brief cambiato',
    takes_changed: 'Take cambiati',
    content_changed: 'Montaggio cambiato',
    audio_changed: 'Audio cambiato',
    content_not_selected: 'Montaggio non bloccato',
    audio_not_selected: 'Audio non bloccato',
  };
  return reasons.map((r) => map[r] ?? r).join(' · ');
}

function slugify(raw: string): string {
  return raw
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60);
}

export function HistoryDrawer({
  open,
  workflow,
  restoring,
  error,
  onClose,
  onRestore,
}: HistoryDrawerProps) {
  const [filter, setFilter] = useState<PhaseFilter>('all');
  const [inspected, setInspected] = useState<{
    analysisId: string;
    alternativeId: string;
  } | null>(null);
  const [inspectedDetail, setInspectedDetail] = useState<AlternativeDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [branchingId, setBranchingId] = useState<string | null>(null);
  const [targetName, setTargetName] = useState('');

  useEffect(() => {
    if (!open) return;
    setInspected(null);
    setInspectedDetail(null);
    setDetailError(null);
    setBranchingId(null);
    setTargetName('');
  }, [open, workflow.session, workflow.variant]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const archivedAnalyses = workflow.archived_analyses ?? [];
  const archivedSelections = workflow.archived_selections ?? [];
  const filtered =
    filter === 'all'
      ? archivedAnalyses
      : archivedAnalyses.filter((item) => item.phase === filter);

  const handleInspect = async (analysisId: string, alternativeId: string) => {
    if (
      inspected?.analysisId === analysisId &&
      inspected?.alternativeId === alternativeId
    ) {
      setInspected(null);
      setInspectedDetail(null);
      setDetailError(null);
      return;
    }
    setInspected({ analysisId, alternativeId });
    setInspectedDetail(null);
    setDetailError(null);
    setLoadingDetail(true);
    try {
      const detail = await fetchWorkflowAlternative(
        workflow.session,
        workflow.variant,
        analysisId,
        alternativeId,
      );
      setInspectedDetail(detail);
    } catch (err) {
      setDetailError(
        err instanceof Error ? err.message : 'Impossibile leggere i dettagli.',
      );
    } finally {
      setLoadingDetail(false);
    }
  };

  const openBranch = (item: ArchivedRecord) => {
    if (!item.analysis_id) return;
    if (branchingId === item.analysis_id) {
      setBranchingId(null);
      setTargetName('');
      return;
    }
    const base = slugify(`${workflow.variant}-v${item.version ?? 'old'}`);
    setBranchingId(item.analysis_id);
    setTargetName(base);
  };

  return (
    <div
      className="wf-drawer-backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        className="wf-drawer wf-history-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="wf-history-title"
      >
        <div className="wf-drawer-head">
          <div>
            <p className="wf-eyebrow" style={{ margin: 0 }}>
              {workflow.variant} · append-only
            </p>
            <h2 id="wf-history-title" className="wf-card-title">
              Storico proposte
            </h2>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            Chiudi
          </button>
        </div>

        <div className="wf-drawer-body">
          <p className="wf-muted" style={{ margin: 0 }}>
            Ogni analisi precedente resta salvata. Ripristinare crea una nuova
            versione senza cancellare quella attuale.
          </p>

          <div className="wf-history-filters" role="group" aria-label="Filtra per fase">
            {(['all', 'content', 'audio', 'video'] as PhaseFilter[]).map((key) => {
              const count =
                key === 'all'
                  ? archivedAnalyses.length
                  : archivedAnalyses.filter((a) => a.phase === key).length;
              return (
                <button
                  key={key}
                  type="button"
                  className={`wf-source-pill${filter === key ? ' is-active' : ''}`}
                  onClick={() => setFilter(key)}
                >
                  {key === 'all' ? 'Tutte' : phaseLabel(key)} ({count})
                </button>
              );
            })}
          </div>

          {error ? (
            <div className="wf-banner wf-banner-error wf-banner-compact" role="alert">
              <span className="wf-banner-text">{error}</span>
            </div>
          ) : null}

          {!filtered.length ? (
            <div className="wf-empty" style={{ padding: '24px 16px' }}>
              <p style={{ margin: 0 }}>
                Nessuna analisi archiviata per questo filtro.
              </p>
            </div>
          ) : (
            <div className="wf-history-list">
              {filtered.map((item) => {
                const anaId = item.analysis_id ?? '';
                const reasonText = staleReasonLabel(item.stale_reasons);
                const alts = item.alternatives ?? [];
                const isBranching = branchingId === anaId;
                const inspectedHere =
                  inspected && inspected.analysisId === anaId;

                return (
                  <article key={anaId} className="wf-history-item">
                    <div className="wf-history-item-head">
                      <div className="wf-alt-badges">
                        <span className="pill tabular">v{item.version ?? '?'}</span>
                        <span className="pill pill-accent">
                          {phaseLabel(item.phase)}
                        </span>
                        <span className="pill pill-muted">
                          {actorLabel(item.actor)}
                        </span>
                      </div>
                      <span className="wf-muted mono" style={{ fontSize: '11px' }}>
                        {formatDate(item.created_at)}
                      </span>
                    </div>

                    {reasonText ? (
                      <p className="wf-history-reason">{reasonText}</p>
                    ) : null}

                    {item.summary ? (
                      <p className="wf-history-summary">{item.summary}</p>
                    ) : null}

                    {alts.length > 0 ? (
                      <div className="wf-history-alts">
                        {alts.map((alt) => {
                          const selected =
                            inspected?.analysisId === anaId &&
                            inspected?.alternativeId === alt.alternative_id;
                          return (
                            <button
                              key={alt.alternative_id}
                              type="button"
                              className={`wf-source-pill${selected ? ' is-active' : ''}`}
                              onClick={() =>
                                void handleInspect(anaId, alt.alternative_id)
                              }
                            >
                              <span>
                                #{alt.rank} {alt.title}
                              </span>
                              {alt.duration_ms ? (
                                <span className="mono" style={{ opacity: 0.78 }}>
                                  {formatMs(alt.duration_ms)}
                                </span>
                              ) : null}
                            </button>
                          );
                        })}
                      </div>
                    ) : null}

                    {inspectedHere ? (
                      <div className="wf-history-detail">
                        {loadingDetail ? (
                          <span className="wf-muted" style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
                            <span className="wf-spinner wf-spinner-sm" aria-hidden="true" />
                            Caricamento dettagli…
                          </span>
                        ) : detailError ? (
                          <span style={{ color: 'var(--danger)', fontSize: '12px' }}>
                            {detailError}
                          </span>
                        ) : inspectedDetail ? (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                            <strong style={{ fontSize: '13px' }}>
                              {inspectedDetail.alternative.title}
                            </strong>
                            {inspectedDetail.alternative.rationale ? (
                              <p className="wf-secondary" style={{ margin: 0, fontSize: '12px' }}>
                                {inspectedDetail.alternative.rationale}
                              </p>
                            ) : null}
                            {'assembled_text' in inspectedDetail.alternative &&
                            inspectedDetail.alternative.assembled_text ? (
                              <div
                                className="wf-transcript-box"
                                style={{ maxHeight: '140px', fontSize: '12px' }}
                              >
                                {inspectedDetail.alternative.assembled_text}
                              </div>
                            ) : null}
                            {'visual_beats' in inspectedDetail.alternative &&
                            inspectedDetail.alternative.visual_beats?.length ? (
                              <span className="wf-muted" style={{ fontSize: '11.5px' }}>
                                {inspectedDetail.alternative.visual_beats.length} beat visivi ·{' '}
                                {inspectedDetail.alternative.commands?.length ?? 0} comandi
                              </span>
                            ) : null}
                          </div>
                        ) : null}
                      </div>
                    ) : null}

                    <div className="wf-history-actions">
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={restoring || !anaId}
                        onClick={() => onRestore(anaId)}
                      >
                        Ripristina qui
                      </button>
                      <button
                        type="button"
                        className="btn btn-outline btn-sm"
                        disabled={restoring || !anaId}
                        onClick={() => openBranch(item)}
                      >
                        {isBranching ? 'Annulla' : 'Apri in nuova variante'}
                      </button>
                    </div>

                    {isBranching ? (
                      <form
                        className="wf-lib-inline-form"
                        style={{ maxWidth: '100%' }}
                        onSubmit={(e) => {
                          e.preventDefault();
                          const clean = slugify(targetName);
                          if (!clean) return;
                          onRestore(anaId, clean);
                        }}
                      >
                        <input
                          type="text"
                          className="wf-input"
                          value={targetName}
                          onChange={(e) => setTargetName(e.target.value)}
                          placeholder="es. rattle-recupero"
                          maxLength={60}
                          disabled={restoring}
                        />
                        <button
                          type="submit"
                          className="btn btn-keep btn-sm"
                          disabled={restoring || !slugify(targetName)}
                        >
                          Crea e ripristina
                        </button>
                      </form>
                    ) : null}
                  </article>
                );
              })}
            </div>
          )}

          {archivedSelections.length > 0 ? (
            <details className="wf-lib-manage" style={{ marginTop: '8px' }}>
              <summary>Scelte archiviate ({archivedSelections.length})</summary>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                {archivedSelections.map((sel, idx) => (
                  <div
                    key={sel.selection_id ?? idx}
                    className="wf-list-row"
                    style={{ padding: '7px 10px' }}
                  >
                    <div className="wf-list-row-main">
                      <div className="wf-list-row-title" style={{ fontSize: '12.5px' }}>
                        {phaseLabel(sel.phase)} · {sel.title || sel.alternative_id || '—'}
                      </div>
                      {sel.reason ? (
                        <div className="wf-list-row-reason">{sel.reason}</div>
                      ) : null}
                    </div>
                    <span className="wf-muted mono" style={{ fontSize: '11px' }}>
                      v{sel.version ?? '?'}
                    </span>
                  </div>
                ))}
              </div>
            </details>
          ) : null}
        </div>
      </section>
    </div>
  );
}
