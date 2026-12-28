// Girato: «Il materiale è pronto?» — takes with their real preparation state
// and errors, coverage from the last stories, the brief, and the CTA.
// Upload/preparation controls appear only when the adapter can perform them.
import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { useApi } from '../../api/context';
import type { PrepareKind } from '../../api/extras';
import { qk } from '../../api/queries';
import type { CoverageStatus, Take } from '../../api/v3';
import { errorMessage } from '../../app/actions';
import { useProject } from '../../app/project';
import { Icon } from '../../design/icons';
import { Button, Chip, EmptyState, ProgressBar, StatusBanner, StickyActionBar } from '../../design/primitives';
import { useToast } from '../../design/toast';
import { STEP_QUESTION } from '../../domain/copy';
import { formatCount, formatDuration } from '../../domain/format';
import { BriefCard } from './BriefCard';
import './takes.css';

const PREP_ORDER: { kind: PrepareKind; key: keyof Take['prepared']; label: string }[] = [
  { kind: 'proxy', key: 'proxy', label: 'Copia leggera' },
  { kind: 'transcript', key: 'transcript', label: 'Trascrizione' },
  { kind: 'audio-qc', key: 'audio_qc', label: 'Controllo audio' },
];

const PREP_NOUN: Record<PrepareKind, string> = {
  proxy: 'copia leggera',
  transcript: 'trascrizione',
  'audio-qc': 'controllo audio',
};

function firstMissing(take: Take): PrepareKind | null {
  return PREP_ORDER.find((p) => !take.prepared[p.key])?.kind ?? null;
}

function isReady(take: Take): boolean {
  return take.prepared.proxy && take.prepared.transcript && take.prepared.audio_qc && !take.error;
}

const COVERAGE: Record<CoverageStatus, { label: string; tone: 'keep' | 'neutral' | 'warning' | 'danger' }> = {
  included: { label: 'Usato nelle storie', tone: 'keep' },
  excluded: { label: 'Non usato nelle storie', tone: 'neutral' },
  missing_transcript: { label: 'Valutato senza trascrizione', tone: 'warning' },
  unusable: { label: 'Non utilizzabile', tone: 'danger' },
};

export function TakesStep() {
  const { tree, session, goToStep } = useProject();
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const fileRef = useRef<HTMLInputElement>(null);
  const [upload, setUpload] = useState<{ name: string; percent: number } | null>(null);
  const [busyKind, setBusyKind] = useState<string | null>(null);
  const takes = tree.takes;
  const totalMs = takes.reduce((sum, t) => sum + t.duration_ms, 0);
  const transcribed = takes.filter((t) => t.prepared.transcript).length;
  const ready = takes.filter(isReady).length;
  const preparing = takes.some((t) => t.preparing);
  const missingKinds = PREP_ORDER.filter((p) => takes.some((t) => !t.prepared[p.key] && !t.preparing));
  const coverage = new Map(tree.coverage.map((c) => [c.asset_id, c]));
  const takesApi = api.takes;

  const refresh = () => qc.invalidateQueries({ queryKey: qk.tree(session) });

  const prepare = async (kind: PrepareKind, assetIds: string[], key: string) => {
    if (!takesApi || assetIds.length === 0) return;
    setBusyKind(key);
    try {
      await takesApi.prepareTakes(session, assetIds, kind);
      toast.show({ message: `Preparazione avviata: ${PREP_NOUN[kind]} di ${formatCount(assetIds.length, 'video', 'video')}.`, tone: 'keep' });
      await refresh();
    } catch (error) {
      toast.show({ message: `Preparazione non avviata: ${errorMessage(error)}`, tone: 'danger' });
    } finally {
      setBusyKind(null);
    }
  };

  const prepareAll = () => {
    const next = missingKinds[0];
    if (!next) return;
    void prepare(
      next.kind,
      takes.filter((t) => !t.prepared[next.key] && !t.preparing).map((t) => t.asset_id),
      'all',
    );
  };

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
    await refresh();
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
      : ready === takes.length
        ? 'Tutto pronto per le storie.'
        : `${ready} di ${formatCount(takes.length, 'video pronto', 'video pronti')}: puoi continuare, il Director userà ciò che è pronto.`;

  return (
    <div className="ps-board">
      <div className="ps-board__content">
        <header className="ps-stagehead">
          <div className="ps-stagehead__text">
            <p className="ps-stagehead__eyebrow">Girato</p>
            <h1 className="ps-stagehead__title">{STEP_QUESTION.takes}</h1>
            {takes.length > 0 && (
              <p className="ps-takes__summary ps-num">
                {formatCount(takes.length, 'video', 'video')} · {formatDuration(totalMs)} · trascritti {transcribed}/{takes.length}
                <span className="ps-takes__meter" aria-hidden="true">
                  {takes.map((t) => (
                    <span key={t.asset_id} className={t.prepared.transcript ? 'is-on' : t.error ? 'is-error' : ''} />
                  ))}
                </span>
              </p>
            )}
          </div>
          <div className="ps-takes__actions">
            {takesApi && missingKinds.length > 0 && takes.length > 0 && (
              <Button variant="secondary" icon="refresh" onClick={prepareAll} busy={busyKind === 'all'} disabled={preparing}>
                {preparing ? 'Preparazione in corso…' : 'Prepara tutto'}
              </Button>
            )}
            {takes.length > 0 && addButton}
          </div>
        </header>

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
            {takes.map((take) => {
              const missing = firstMissing(take);
              const cov = coverage.get(take.asset_id);
              return (
                <li key={take.asset_id} className={['ps-take', take.error ? 'has-error' : '', isReady(take) ? 'is-ready' : ''].join(' ')}>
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
                    {PREP_ORDER.map((p) => (
                      <li key={p.key} className={take.prepared[p.key] ? 'is-done' : ''}>
                        <Icon name={take.prepared[p.key] ? 'check' : 'chevron-right'} size={14} />
                        {p.label}
                        <span className="ps-visually-hidden">{take.prepared[p.key] ? ': fatto' : ': da fare'}</span>
                      </li>
                    ))}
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
                        takesApi && missing ? (
                          <Button
                            size="sm"
                            variant="secondary"
                            icon="refresh"
                            busy={busyKind === take.asset_id}
                            disabled={preparing}
                            onClick={() => void prepare(missing, [take.asset_id], take.asset_id)}
                          >
                            Riprova
                          </Button>
                        ) : undefined
                      }
                    >
                      {missing === 'transcript'
                        ? 'Il Director può usarlo solo a campione finché non è trascritto.'
                        : 'Riprova; se succede ancora controlla il terminale di Pausio.'}
                    </StatusBanner>
                  )}
                  {!take.error && !take.preparing && missing && takesApi && (
                    <Button size="sm" variant="ghost" icon="refresh" busy={busyKind === take.asset_id} disabled={preparing} onClick={() => void prepare(missing, [take.asset_id], take.asset_id)}>
                      Prepara: {PREP_NOUN[missing]}
                    </Button>
                  )}
                  {cov && (
                    <div className="ps-take__coverage">
                      <Chip tone={COVERAGE[cov.status].tone}>{COVERAGE[cov.status].label}</Chip>
                      {cov.reason && !take.error && <span className="ps-take__reason">{cov.reason}</span>}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        <BriefCard />
      </div>
      <StickyActionBar label="Prossimo passo" summary={barSummary}>
        <Button variant="primary" size="lg" iconAfter="arrow-right" disabled={takes.length === 0} onClick={() => goToStep('story')}>
          Continua alle Storie
        </Button>
      </StickyActionBar>
    </div>
  );
}
