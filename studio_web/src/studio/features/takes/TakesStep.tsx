// Girato: «Il materiale è pronto?» — takes with their real preparation state
// and errors, coverage from the last stories, the brief, and the CTA.
// «Prepara tutto» and per-take «Prepara» call prepareTakes once: the server
// runs the missing proxy → transcript → audio-check batches one after the
// other. Upload controls appear only when the adapter can perform them.
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import { useApi } from '../../api/context';
import { qk, setPreparationData } from '../../api/queries';
import { PREPARE_KINDS, type CoverageStatus, type Preparation, type Take } from '../../api/v3';
import { errorMessage } from '../../app/actions';
import { useProject } from '../../app/project';
import { acceptTakes, useTakesAccepted } from '../../app/sessionMemory';
import { Icon } from '../../design/icons';
import { Button, Chip, EmptyState, ProgressBar, StatusBanner, StickyActionBar } from '../../design/primitives';
import { useToast } from '../../design/toast';
import { PREP_LABEL, PREP_NOUN, STEP_QUESTION } from '../../domain/copy';
import { formatCount, formatDuration } from '../../domain/format';
import { isTakeReady, missingKinds, notApplicable, takesKey, takesSummary } from '../../domain/takes';
import { BriefCard } from './BriefCard';
import './takes.css';

const COVERAGE: Record<CoverageStatus, { label: string; tone: 'keep' | 'neutral' | 'warning' | 'danger' }> = {
  included: { label: 'Usato nelle storie', tone: 'keep' },
  excluded: { label: 'Non usato nelle storie', tone: 'neutral' },
  missing_transcript: { label: 'Valutato senza trascrizione', tone: 'warning' },
  unusable: { label: 'Non utilizzabile', tone: 'danger' },
};

/** «Trascrizione 1 di 2 · poi controllo audio». */
export function preparationText(prep: Preparation): string {
  if (!prep.kind) return 'Preparazione in corso…';
  const current = `${PREP_LABEL[prep.kind]} ${Math.min(prep.done + 1, Math.max(prep.total, 1))} di ${prep.total}`;
  const next = prep.next.map((k) => PREP_NOUN[k]).join(', ');
  return next ? `${current} · poi ${next}` : current;
}

export function TakesStep() {
  const { tree, session, goToStep } = useProject();
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const fileRef = useRef<HTMLInputElement>(null);
  const [upload, setUpload] = useState<{ name: string; percent: number } | null>(null);
  const takes = tree.takes;
  const key = takesKey(takes);
  const accepted = useTakesAccepted(session, key);
  const summary = takesSummary(tree, accepted);
  const totalMs = takes.reduce((sum, t) => sum + t.duration_ms, 0);
  const transcribable = takes.filter((t) => t.has_audio);
  const transcribed = transcribable.filter((t) => t.prepared.transcript).length;
  const preparing = summary.state === 'preparing';
  const needsWork = takes.some((t) => !t.preparing && missingKinds(t).length > 0);
  const coverage = new Map(tree.coverage.map((c) => [c.asset_id, c]));
  const takesApi = api.takes;

  const prepare = useMutation({
    mutationFn: (vars: { assetIds?: string[]; key: string }) => api.prepareTakes(session, vars.assetIds),
    onSuccess: (result, vars) => {
      setPreparationData(qc, session, result);
      if (!result.started) {
        toast.show({ message: 'Niente da preparare: è già tutto pronto.', tone: 'keep' });
        return;
      }
      const count = new Set(result.steps.flatMap((s) => s.asset_ids)).size;
      const what = result.steps.map((s) => PREP_NOUN[s.kind]).join(', ');
      toast.show({
        message: `Preparazione avviata${vars.assetIds ? '' : ` per ${formatCount(count, 'video', 'video')}`}: ${what}.`,
        tone: 'keep',
      });
      void qc.invalidateQueries({ queryKey: qk.tree(session) });
    },
    onError: (error) => {
      const busy = error instanceof ApiError && error.code === 'busy';
      toast.show({ message: busy ? `Un'altra elaborazione è in corso: riprova quando finisce.` : `Preparazione non avviata: ${errorMessage(error)}`, tone: 'danger' });
      void qc.invalidateQueries({ queryKey: qk.tree(session) });
    },
  });
  const busyKey = prepare.isPending ? prepare.variables?.key : null;

  const onFiles = async (files: FileList | null) => {
    if (!takesApi || !files || files.length === 0) return;
    for (const file of Array.from(files)) {
      setUpload({ name: file.name, percent: 0 });
      try {
        await takesApi.uploadTake(session, file, (percent) => setUpload({ name: file.name, percent }));
        toast.show({ message: `Aggiunto: ${file.name}`, tone: 'keep' });
      } catch (error) {
        toast.show({ message: `${file.name}: ${errorMessage(error)}`, tone: 'danger' });
      }
    }
    setUpload(null);
    if (fileRef.current) fileRef.current.value = '';
    await qc.invalidateQueries({ queryKey: qk.tree(session) });
  };

  const addButton = takesApi ? (
    <>
      <input
        ref={fileRef}
        type="file"
        accept="video/*,.mov,.mp4,.m4v,.webm,.mkv"
        multiple
        className="ps-visually-hidden"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => void onFiles(e.target.files)}
      />
      <Button variant={takes.length === 0 ? 'primary' : 'secondary'} icon="plus" onClick={() => fileRef.current?.click()} busy={upload !== null}>
        Aggiungi video
      </Button>
    </>
  ) : null;

  const barSummary =
    takes.length === 0
      ? 'Aggiungi almeno un video per iniziare.'
      : summary.ready === takes.length
        ? 'Tutto pronto per le storie.'
        : preparing
          ? `Preparazione in corso: ${summary.ready} di ${formatCount(takes.length, 'video pronto', 'video pronti')}.`
          : `${summary.ready} di ${formatCount(takes.length, 'video pronto', 'video pronti')}: puoi continuare così, il Director userà ciò che è pronto.`;

  const onContinue = () => {
    // Continuing with takes not fully prepared is an explicit «va bene così».
    if (summary.ready < takes.length) acceptTakes(session, key);
    goToStep('story');
  };

  return (
    <div className="ps-board">
      <div className="ps-board__content">
        <header className="ps-stagehead">
          <div className="ps-stagehead__text">
            <p className="ps-stagehead__eyebrow">Girato</p>
            <h1 className="ps-stagehead__title">{STEP_QUESTION.takes}</h1>
            {takes.length > 0 && (
              <p className="ps-takes__summary ps-num">
                {formatCount(takes.length, 'video', 'video')} · {formatDuration(totalMs)} · trascritti {transcribed}/{transcribable.length}
                <span className="ps-takes__meter" aria-hidden="true">
                  {takes.map((t) => (
                    <span key={t.asset_id} className={isTakeReady(t) ? 'is-on' : t.error ? 'is-error' : ''} />
                  ))}
                </span>
              </p>
            )}
            {takes.length > 0 && <TakesTurn state={summary.state} toPrepare={summary.toPrepare} acceptedAsIs={summary.acceptedAsIs} />}
          </div>
          <div className="ps-takes__actions">
            {needsWork && takes.length > 0 && (
              <Button
                variant={summary.state === 'todo' ? 'primary' : 'secondary'}
                icon="refresh"
                onClick={() => prepare.mutate({ key: 'all' })}
                busy={busyKey === 'all'}
                disabled={preparing || prepare.isPending}
              >
                {preparing ? 'Preparazione in corso…' : 'Prepara tutto'}
              </Button>
            )}
            {takes.length > 0 && addButton}
          </div>
        </header>

        {tree.preparation.running && (
          <div className="ps-takes__upload" role="status">
            <span className="ps-truncate">{preparationText(tree.preparation)}</span>
            <span className="ps-num">
              {tree.preparation.done}/{tree.preparation.total}
            </span>
            <ProgressBar value={tree.preparation.total ? tree.preparation.done : null} max={Math.max(1, tree.preparation.total)} label={preparationText(tree.preparation)} />
          </div>
        )}

        {!tree.preparation.running && tree.preparation.error && (
          <StatusBanner
            tone="danger"
            title={tree.preparation.error}
            actions={
              <Button size="sm" variant="secondary" icon="refresh" busy={busyKey === 'all'} onClick={() => prepare.mutate({ key: 'all' })}>
                Riprova
              </Button>
            }
          >
            Le preparazioni già concluse restano salvate; riprova per completare le altre.
          </StatusBanner>
        )}

        {upload && (
          <div className="ps-takes__upload" role="status">
            <span className="ps-truncate">Caricamento di {upload.name}</span>
            <span className="ps-num">{upload.percent}%</span>
            <ProgressBar value={upload.percent} max={100} label={`Caricamento di ${upload.name}`} />
          </div>
        )}

        {takes.length === 0 ? (
          <EmptyState icon="upload" title="Aggiungi il girato" actions={addButton}>
            {takesApi
              ? 'Scegli uno o più video. Restano sul tuo computer: Pausio li copia nello spazio privato del progetto.'
              : 'Questa versione non permette di importare video da qui.'}
          </EmptyState>
        ) : (
          <ul className="ps-takes">
            {takes.map((take) => (
              <TakeCard
                key={take.asset_id}
                take={take}
                coverage={coverage.get(take.asset_id)}
                busy={busyKey === take.asset_id}
                disabled={preparing || prepare.isPending}
                onPrepare={() => prepare.mutate({ assetIds: [take.asset_id], key: take.asset_id })}
              />
            ))}
          </ul>
        )}

        <BriefCard />
      </div>
      <StickyActionBar label="Prossimo passo" summary={barSummary}>
        <Button variant="primary" size="lg" iconAfter="arrow-right" disabled={takes.length === 0} onClick={onContinue}>
          Continua alle Storie
        </Button>
      </StickyActionBar>
    </div>
  );
}

function TakesTurn({ state, toPrepare, acceptedAsIs }: { state: ReturnType<typeof takesSummary>['state']; toPrepare: number; acceptedAsIs: boolean }) {
  if (state === 'preparing') {
    return (
      <p className="ps-turn ps-turn--director">
        <Icon name="hourglass" size={15} />
        Preparazione in corso: puoi intanto scrivere il brief
      </p>
    );
  }
  if (state === 'todo') {
    return (
      <p className="ps-turn ps-turn--author">
        <span className="ps-turn__dot" aria-hidden="true" />
        Tocca a te: {formatCount(toPrepare, 'video da preparare', 'video da preparare')}
      </p>
    );
  }
  if (state === 'done') {
    return (
      <p className="ps-turn ps-turn--done">
        <Icon name="check" size={15} />
        {acceptedAsIs ? 'Continui con i video pronti' : 'Tutto pronto'}
      </p>
    );
  }
  return null;
}

function TakeCard({
  take,
  coverage,
  busy,
  disabled,
  onPrepare,
}: {
  take: Take;
  coverage: { status: CoverageStatus; reason: string } | undefined;
  busy: boolean;
  disabled: boolean;
  onPrepare: () => void;
}) {
  const missing = missingKinds(take);
  return (
    <li className={['ps-take', take.error ? 'has-error' : '', isTakeReady(take) ? 'is-ready' : ''].join(' ')}>
      <div className="ps-take__head">
        <span className="ps-take__thumb" aria-hidden="true">
          <Icon name="film" size={18} />
        </span>
        <div className="ps-take__title">
          <strong>{take.label}</strong>
          <span className="ps-muted ps-num">
            {formatDuration(take.duration_ms)}
            {take.has_audio ? '' : ' · senza audio'}
          </span>
        </div>
      </div>
      <ul className="ps-take__prep" aria-label="Preparazione">
        {PREPARE_KINDS.map((kind) => {
          const na = notApplicable(take, kind);
          const done = take.prepared[kind];
          return (
            <li key={kind} className={done ? 'is-done' : na ? 'is-na' : ''}>
              <Icon name={done ? 'check' : 'chevron-right'} size={14} />
              {PREP_LABEL[kind]}
              <span className="ps-visually-hidden">{done ? ': fatto' : na ? ': non serve, video senza audio' : ': da fare'}</span>
            </li>
          );
        })}
      </ul>
      {take.preparing && (
        <div className="ps-take__progress" role="status">
          <span>In preparazione…</span>
          <ProgressBar label={`Preparazione di ${take.label}`} />
        </div>
      )}
      {take.error && !take.preparing && (
        <StatusBanner
          tone="danger"
          title={take.error}
          actions={
            missing.length > 0 ? (
              <Button size="sm" variant="secondary" icon="refresh" busy={busy} disabled={disabled} onClick={onPrepare}>
                Riprova
              </Button>
            ) : undefined
          }
        >
          {missing.includes('transcript')
            ? 'Il Director può usarlo solo a campione finché non è trascritto.'
            : 'Riprova; se succede ancora controlla il terminale di Pausio.'}
        </StatusBanner>
      )}
      {!take.error && !take.preparing && missing.length > 0 && (
        <Button size="sm" variant="ghost" icon="refresh" busy={busy} disabled={disabled} onClick={onPrepare}>
          Prepara
          <span className="ps-take__missing">: {missing.map((k) => PREP_NOUN[k]).join(', ')}</span>
        </Button>
      )}
      {coverage && (
        <div className="ps-take__coverage">
          <Chip tone={COVERAGE[coverage.status].tone}>{COVERAGE[coverage.status].label}</Chip>
          {coverage.reason && !take.error && <span className="ps-take__reason">{coverage.reason}</span>}
        </div>
      )}
    </li>
  );
}
