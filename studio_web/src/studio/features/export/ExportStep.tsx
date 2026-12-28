// Esporta: «Quali video esporti?» — one row per complete kept path. Confirm
// is human-only (one or many, decision 3), bound to the composed digest;
// export runs only for confirmed, unchanged videos and may be started by the
// Director (decision 7). The batch dialog lists the exact videos.
import { useQueryClient } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { ApiError } from '../../api/client';
import { useApi } from '../../api/context';
import { qk } from '../../api/queries';
import { errorMessage, useTreeActions } from '../../app/actions';
import { useProject } from '../../app/project';
import { Icon } from '../../design/icons';
import { Dialog } from '../../design/overlays';
import { Button, Chip, Disclosure, EmptyState, StatusBanner, StickyActionBar } from '../../design/primitives';
import { useToast } from '../../design/toast';
import { FINALS_PER_CALL, RENDER_NODES_PER_CALL, STEP_QUESTION } from '../../domain/copy';
import { formatCount, formatDuration } from '../../domain/format';
import { finalRows, finalState, type FinalRow, type FinalState } from '../../domain/tree';
import { useReadiness } from '../detail/ProposalDetail';
import './export.css';

const CONFIRMABLE: FinalState[] = ['ready_to_confirm', 'reconfirm'];
const EXCLUDED_REASON: Partial<Record<FinalState, string>> = {
  needs_preview: 'serve prima l’anteprima',
  preview_running: 'anteprima in corso',
  preview_failed: 'anteprima non riuscita',
  exporting: 'già in esportazione',
  exported: 'già esportato',
};
const EXPORTABLE: FinalState[] = ['confirmed', 'export_failed'];

function chunk<T>(items: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out;
}

export function ExportStep() {
  const { index, session, openNode, goToStep } = useProject();
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const actions = useTreeActions(session);
  const rows = useMemo(() => finalRows(index), [index]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [dialogOpen, setDialogOpen] = useState(false);
  const [busyRow, setBusyRow] = useState<string | null>(null);

  const states = new Map(rows.map((row) => [row.leafId, finalState(row)]));
  const selectedRows = rows.filter((row) => selected.has(row.leafId));
  const selectedForPreview = selectedRows.filter((row) => states.get(row.leafId) === 'needs_preview' || states.get(row.leafId) === 'preview_failed');
  const selectedForExport = selectedRows.filter((row) => {
    const state = states.get(row.leafId) as FinalState;
    return CONFIRMABLE.includes(state) || EXPORTABLE.includes(state);
  });
  const toConfirm = rows.filter((row) => CONFIRMABLE.includes(states.get(row.leafId) as FinalState)).length;
  const allSelected = rows.length > 0 && selected.size === rows.length;

  const refresh = () => qc.invalidateQueries({ queryKey: qk.tree(session) });

  const toggle = (leafId: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(leafId)) next.delete(leafId);
      else next.add(leafId);
      return next;
    });

  const confirmOne = async (row: FinalRow) => {
    if (!row.final) return;
    setBusyRow(row.leafId);
    try {
      await api.approveFinals(session, [{ leaf_node_id: row.leafId, composed_digest: row.final.composed_digest }]);
      toast.show({ message: `Confermato: ${row.title}`, tone: 'keep' });
    } catch (error) {
      toast.show({ message: staleMessage(error, row.title), tone: 'danger' });
    } finally {
      setBusyRow(null);
      await refresh();
    }
  };

  const exportOne = async (row: FinalRow) => {
    setBusyRow(row.leafId);
    try {
      await api.exportFinals(session, [row.leafId]);
      toast.show({ message: `Export avviato: ${row.title}`, tone: 'keep' });
    } catch (error) {
      toast.show({ message: `Export non avviato: ${errorMessage(error)}`, tone: 'danger' });
    } finally {
      setBusyRow(null);
      await refresh();
    }
  };

  const createPreviews = (targets: FinalRow[]) => {
    const ids = targets.map((row) => row.leafId);
    for (const part of chunk(ids, RENDER_NODES_PER_CALL)) actions.render.mutate({ nodeIds: part, kind: 'preview' });
    toast.show({ message: `${formatCount(ids.length, 'anteprima', 'anteprime')} in coda.` });
  };

  if (rows.length === 0) {
    return (
      <div className="ps-board">
        <div className="ps-board__content">
          <header className="ps-stagehead">
            <div className="ps-stagehead__text">
              <p className="ps-stagehead__eyebrow">Esporta</p>
              <h1 className="ps-stagehead__title">{STEP_QUESTION.export}</h1>
            </div>
          </header>
          <EmptyState
            icon="film"
            title="Ancora nessun video finale"
            actions={
              <Button variant="primary" onClick={() => goToStep('sound')}>
                Vai al Suono
              </Button>
            }
          >
            Un video finale nasce quando porti avanti un percorso completo: storia, taglio, grafica e suono.
          </EmptyState>
        </div>
      </div>
    );
  }

  const qcIssues = rows.reduce((sum, row) => sum + (row.final?.readiness?.errors ?? 0) + (row.final?.readiness?.warnings ?? 0), 0);

  return (
    <div className="ps-board">
      <div className="ps-board__content">
        <header className="ps-stagehead">
          <div className="ps-stagehead__text">
            <p className="ps-stagehead__eyebrow">Esporta</p>
            <h1 className="ps-stagehead__title">{STEP_QUESTION.export}</h1>
            {toConfirm > 0 ? (
              <p className="ps-turn ps-turn--author">
                <span className="ps-turn__dot" aria-hidden="true" />
                Tocca a te: {formatCount(toConfirm, 'video da confermare', 'video da confermare')}
              </p>
            ) : (
              <p className="ps-export__lead">Guarda l&apos;anteprima, conferma, poi esporta. La conferma è solo tua.</p>
            )}
          </div>
        </header>

        <div className="ps-finals" role="group" aria-label="Video finali">
          <label className="ps-finals__all">
            <input
              type="checkbox"
              checked={allSelected}
              ref={(el) => {
                if (el) el.indeterminate = selected.size > 0 && !allSelected;
              }}
              onChange={() => setSelected(allSelected ? new Set() : new Set(rows.map((r) => r.leafId)))}
            />
            <span className="ps-num">Tutti ({rows.length})</span>
          </label>
          <ul className="ps-finals__list">
            {rows.map((row) => (
              <FinalVideoRow
                key={row.leafId}
                row={row}
                state={states.get(row.leafId) as FinalState}
                selected={selected.has(row.leafId)}
                busy={busyRow === row.leafId}
                demo={api.mode === 'demo'}
                downloadUrl={row.final?.export.url ?? api.mediaUrl(session, { leaf_node_id: row.leafId, kind: 'export' })}
                onToggle={() => toggle(row.leafId)}
                onWatch={() => row.leaf && openNode(row.leaf)}
                onPreview={() => createPreviews([row])}
                onConfirm={() => void confirmOne(row)}
                onExport={() => void exportOne(row)}
                onDemoDownload={() => toast.show({ message: 'Demo: non esiste un file reale da scaricare.' })}
              />
            ))}
          </ul>
        </div>

        <Disclosure
          summary="Controllo qualità"
          meta={<span className="ps-num">{qcIssues === 0 ? 'nessun avviso' : formatCount(qcIssues, 'avviso', 'avvisi')}</span>}
        >
          <QualitySummary rows={rows} />
        </Disclosure>
      </div>

      <StickyActionBar
        label="Azioni sui video selezionati"
        summary={<span className="ps-num">{selected.size === 0 ? 'Seleziona i video da confermare ed esportare.' : formatCount(selected.size, 'selezionato', 'selezionati')}</span>}
      >
        {selectedForPreview.length > 0 && (
          <Button variant="secondary" icon="play" onClick={() => createPreviews(selectedForPreview)}>
            Crea anteprime ({selectedForPreview.length})
          </Button>
        )}
        <Button variant="primary" size="lg" disabled={selectedForExport.length === 0} onClick={() => setDialogOpen(true)}>
          Conferma ed esporta selezionati ({selectedForExport.length})…
        </Button>
      </StickyActionBar>

      {dialogOpen && (
        <ConfirmExportDialog
          rows={selectedForExport}
          excluded={selectedRows.filter((row) => !selectedForExport.includes(row))}
          states={states}
          onClose={() => setDialogOpen(false)}
          onDone={() => {
            setDialogOpen(false);
            setSelected(new Set());
          }}
        />
      )}
    </div>
  );
}

function staleMessage(error: unknown, title: string): string {
  if (error instanceof ApiError && error.code === 'stale_version') return `«${title}» è cambiato dopo l'anteprima: riguardalo e conferma di nuovo.`;
  return `Conferma non riuscita: ${errorMessage(error)}`;
}

const STATE_CHIP: Record<FinalState, { label: string; tone: 'neutral' | 'keep' | 'accent' | 'warning' | 'danger' | 'info'; icon?: 'check' | 'hourglass' | 'alert' }> = {
  needs_preview: { label: 'Anteprima da creare', tone: 'neutral' },
  preview_running: { label: 'Anteprima in corso', tone: 'info', icon: 'hourglass' },
  preview_failed: { label: 'Anteprima non riuscita', tone: 'danger', icon: 'alert' },
  ready_to_confirm: { label: 'Anteprima pronta', tone: 'accent' },
  reconfirm: { label: 'Cambiato dopo la conferma', tone: 'warning', icon: 'alert' },
  confirmed: { label: 'Confermato', tone: 'keep', icon: 'check' },
  exporting: { label: 'In esportazione', tone: 'info', icon: 'hourglass' },
  exported: { label: 'Esportato', tone: 'keep', icon: 'check' },
  export_failed: { label: 'Export non riuscito', tone: 'danger', icon: 'alert' },
};

function FinalVideoRow({
  row,
  state,
  selected,
  busy,
  demo,
  downloadUrl,
  onToggle,
  onWatch,
  onPreview,
  onConfirm,
  onExport,
  onDemoDownload,
}: {
  row: FinalRow;
  state: FinalState;
  selected: boolean;
  busy: boolean;
  demo: boolean;
  downloadUrl: string;
  onToggle: () => void;
  onWatch: () => void;
  onPreview: () => void;
  onConfirm: () => void;
  onExport: () => void;
  onDemoDownload: () => void;
}) {
  const chip = STATE_CHIP[state];
  const byDirector = row.final?.export.started_by === 'director';
  const errors = row.final?.readiness?.errors ?? 0;
  const confirmedBefore = state === 'exported' || state === 'exporting' || state === 'export_failed';
  const checkboxId = `final-${row.leafId}`;
  return (
    <li className={['ps-final', selected ? 'is-selected' : '', state === 'exported' ? 'is-done' : ''].join(' ')}>
      <input id={checkboxId} type="checkbox" className="ps-final__check" checked={selected} onChange={onToggle} aria-label={`Seleziona ${row.title}`} />
      <div className="ps-final__main">
        <label htmlFor={checkboxId} className="ps-final__title">
          {row.title}
        </label>
        <div className="ps-final__meta">
          <span className="ps-num ps-final__duration">{formatDuration(row.durationMs)}</span>
          <Chip tone={chip.tone} icon={chip.icon}>
            {chip.label}
            {state === 'exporting' && byDirector ? ' · avviato dal Director' : ''}
          </Chip>
          {confirmedBefore && (
            <Chip tone="keep" icon="check">
              Confermato
            </Chip>
          )}
          {state === 'exported' && byDirector && <span className="ps-muted ps-final__by">avviato dal Director</span>}
          {errors > 0 && (
            <Chip tone="danger" icon="alert">
              Controllo qualità: {formatCount(errors, 'errore', 'errori')}
            </Chip>
          )}
          {!row.pathKept && <span className="ps-muted ps-final__by">percorso non più portato avanti</span>}
        </div>
      </div>
      <div className="ps-final__actions">
        {row.leaf && (state === 'ready_to_confirm' || state === 'reconfirm' || state === 'confirmed' || state === 'exported' || state === 'exporting') && (
          <Button variant="ghost" icon="play" onClick={onWatch}>
            Guarda
          </Button>
        )}
        {(state === 'needs_preview' || state === 'preview_failed') && row.leaf && (
          <Button variant="secondary" icon={state === 'preview_failed' ? 'refresh' : 'play'} onClick={onPreview}>
            {state === 'preview_failed' ? 'Riprova anteprima' : 'Crea anteprima'}
          </Button>
        )}
        {(state === 'ready_to_confirm' || state === 'reconfirm') && (
          <Button variant="secondary" icon="check" busy={busy} onClick={onConfirm}>
            Conferma
          </Button>
        )}
        {(state === 'confirmed' || state === 'export_failed') && (
          <Button variant="secondary" icon="download" busy={busy} onClick={onExport}>
            {state === 'export_failed' ? 'Riprova export' : 'Esporta'}
          </Button>
        )}
        {state === 'exported' &&
          (demo ? (
            <Button variant="keep" icon="download" onClick={onDemoDownload}>
              Scarica
            </Button>
          ) : (
            <a className="ps-btn ps-btn--keep ps-btn--md" href={downloadUrl} download>
              <Icon name="download" size={18} />
              <span className="ps-btn__label">Scarica</span>
            </a>
          ))}
      </div>
    </li>
  );
}

function ConfirmExportDialog({
  rows,
  excluded,
  states,
  onClose,
  onDone,
}: {
  rows: FinalRow[];
  excluded: FinalRow[];
  states: Map<string, FinalState>;
  onClose: () => void;
  onDone: () => void;
}) {
  const { session } = useProject();
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toApprove = rows.filter((row) => CONFIRMABLE.includes(states.get(row.leafId) as FinalState));

  const run = async () => {
    setBusy(true);
    setError(null);
    let approved = false;
    try {
      for (const part of chunk(toApprove, FINALS_PER_CALL)) {
        await api.approveFinals(
          session,
          part.map((row) => ({ leaf_node_id: row.leafId, composed_digest: row.final?.composed_digest ?? '' })),
        );
        approved = true;
      }
      for (const part of chunk(rows, FINALS_PER_CALL)) {
        await api.exportFinals(
          session,
          part.map((row) => row.leafId),
        );
      }
      toast.show({ message: `${formatCount(rows.length, 'video confermato', 'video confermati')} · export avviato.`, tone: 'keep' });
      await qc.invalidateQueries({ queryKey: qk.tree(session) });
      onDone();
    } catch (err) {
      const base = err instanceof ApiError && err.code === 'stale_version' ? "Un video è cambiato dopo l'anteprima: riguardalo e riprova." : errorMessage(err);
      setError(approved ? `${base} Le conferme già date restano salvate.` : base);
      await qc.invalidateQueries({ queryKey: qk.tree(session) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      title={`Confermi ed esporti ${formatCount(rows.length, 'video', 'video')}?`}
      description="La conferma è solo tua e vale per la versione che hai visto. Dopo, anche il Director potrà avviarne l'export, ma non potrà cambiarli."
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Annulla
          </Button>
          <Button variant="primary" icon="check" busy={busy} onClick={() => void run()}>
            Conferma ed esporta ({rows.length})
          </Button>
        </>
      }
    >
      <ul className="ps-confirm-list" aria-label="Video da confermare ed esportare">
        {rows.map((row) => (
          <li key={row.leafId}>
            <span className="ps-confirm-list__title">{row.title}</span>
            <span className="ps-num ps-muted">{formatDuration(row.durationMs)}</span>
            <span className="ps-muted ps-confirm-list__state">{CONFIRMABLE.includes(states.get(row.leafId) as FinalState) ? 'da confermare' : 'già confermato'}</span>
          </li>
        ))}
      </ul>
      {excluded.length > 0 && (
        <div className="ps-muted">
          <p>Non inclusi ({excluded.length}):</p>
          <ul className="ps-confirm-excluded">
            {excluded.map((row) => (
              <li key={row.leafId}>
                {row.title} — {EXCLUDED_REASON[states.get(row.leafId) as FinalState] ?? 'non pronto'}
              </li>
            ))}
          </ul>
        </div>
      )}
      {error && (
        <StatusBanner tone="danger" title="Operazione non completata">
          {error}
        </StatusBanner>
      )}
    </Dialog>
  );
}

function QualitySummary({ rows }: { rows: FinalRow[] }) {
  const [openId, setOpenId] = useState<string | null>(null);
  return (
    <ul className="ps-qc">
      {rows.map((row) => {
        const r = row.final?.readiness;
        const warnings = row.leaf?.warnings ?? [];
        return (
          <li key={row.leafId} className="ps-qc__row">
            <div className="ps-qc__head">
              <span className="ps-qc__title">{row.title}</span>
              <span className="ps-num ps-muted">
                {r ? `${formatCount(r.errors, 'errore', 'errori')}, ${formatCount(r.warnings, 'avviso', 'avvisi')}` : 'non ancora controllato'}
              </span>
              {row.leaf && row.final && (
                <Button size="sm" variant="ghost" onClick={() => setOpenId(openId === row.leafId ? null : row.leafId)} aria-expanded={openId === row.leafId}>
                  {openId === row.leafId ? 'Nascondi' : 'Dettagli'}
                </Button>
              )}
            </div>
            {warnings.length > 0 && (
              <ul className="ps-qc__warnings">
                {warnings.map((w) => (
                  <li key={w.code + (w.output_ms ?? '')}>
                    <Icon name="alert" size={14} /> {w.message}
                  </li>
                ))}
              </ul>
            )}
            {openId === row.leafId && <ReadinessDetails leafId={row.leafId} />}
          </li>
        );
      })}
    </ul>
  );
}

function ReadinessDetails({ leafId }: { leafId: string }) {
  const { session } = useProject();
  const readiness = useReadiness(session, leafId, true);
  if (readiness.isLoading) return <p className="ps-muted">Controllo in corso…</p>;
  if (readiness.isError) return <p className="ps-field__error">{errorMessage(readiness.error)}</p>;
  const data = readiness.data ?? {};
  const checks = Array.isArray(data.checks) ? (data.checks as { label?: unknown; ok?: unknown }[]) : [];
  const messages = Array.isArray(data.messages) ? (data.messages as unknown[]).filter((m): m is string => typeof m === 'string') : [];
  if (checks.length === 0 && messages.length === 0) return <p className="ps-muted">Nessun dettaglio disponibile.</p>;
  return (
    <ul className="ps-qc__checks">
      {checks.map((check, i) => (
        <li key={i} className={check.ok ? 'is-ok' : 'is-bad'}>
          <Icon name={check.ok ? 'check' : 'alert'} size={14} />
          {String(check.label ?? '')}
          <span className="ps-visually-hidden">{check.ok ? ': ok' : ': da controllare'}</span>
        </li>
      ))}
      {messages.map((m) => (
        <li key={m} className="is-bad">
          <Icon name="alert" size={14} />
          {m}
        </li>
      ))}
    </ul>
  );
}
