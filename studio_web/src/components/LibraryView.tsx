import { useEffect, useRef, useState } from 'react';
import type { SessionItem, TakeItem } from '../api/types';
import { formatMs } from '../utils/format';

interface LibraryViewProps {
  classic?: boolean;
  sessions: SessionItem[];
  session: string;
  variant: string;
  variants: string[];
  takes: TakeItem[];
  busy: boolean;
  uploading: boolean;
  uploadProgress: number | null;
  uploadStatus: string | null;
  onSelectSession: (next: string) => void;
  onSelectVariant: (next: string) => void;
  onCreateSession: (id: string, title: string) => void;
  onCreateVariant: (nextVariant: string) => void;
  onUploadFiles: (files: FileList | File[]) => void;
  onOpenWorkflow: () => void;
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 MB';
  const mb = bytes / (1024 * 1024);
  if (mb >= 100) return `${mb.toFixed(0)} MB`;
  return `${mb.toFixed(1)} MB`;
}

function takeMediaUrl(session: string, assetId: string, proxyKey?: string): string {
  const params = new URLSearchParams({ session, asset: assetId });
  if (proxyKey) params.set('proxy', proxyKey);
  return `/api/library/media?${params.toString()}`;
}

function slugify(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
}

export function LibraryView({
  classic = false,
  sessions,
  session,
  variant,
  variants,
  takes,
  busy,
  uploading,
  uploadProgress,
  uploadStatus,
  onSelectVariant,
  onCreateSession,
  onCreateVariant,
  onUploadFiles,
  onOpenWorkflow,
}: LibraryViewProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedId, setSelectedId] = useState<string>('');
  const [newSessionTitle, setNewSessionTitle] = useState('');
  const [newVariantName, setNewVariantName] = useState('');

  useEffect(() => {
    if (!takes.length) {
      setSelectedId('');
      return;
    }
    setSelectedId((prev) =>
      prev && takes.some((t) => t.asset_id === prev) ? prev : takes[0].asset_id,
    );
  }, [session, takes]);

  const projectName = sessions.find((item) => item.id === session)?.title || session;
  const activeTake = takes.find((t) => t.asset_id === selectedId) ?? takes[0] ?? null;
  const totalBytes = takes.reduce((acc, t) => acc + (t.size_bytes || 0), 0);
  const totalDurationMs = takes.reduce(
    (acc, t) => acc + (Number(t.metadata?.duration_ms) || 0),
    0,
  );

  const activeProxy = activeTake?.derived.find((d) => d.kind === 'proxy' && d.present);
  const activeVideoUrl =
    session && activeTake?.present
      ? takeMediaUrl(session, activeTake.asset_id, activeProxy?.cache_key)
      : '';

  const handleCreateSession = (e: React.FormEvent) => {
    e.preventDefault();
    const title = newSessionTitle.trim();
    if (!title) return;
    const id = slugify(title) || `session-${Date.now()}`;
    onCreateSession(id, title);
    setNewSessionTitle('');
  };

  const handleCreateVariant = (e: React.FormEvent) => {
    e.preventDefault();
    const name = slugify(newVariantName);
    if (!name) return;
    onCreateVariant(name);
    setNewVariantName('');
  };

  return (
    <div className="wf-workspace wf-lib-view">
      <div className="wf-lib-header">
        <div className="wf-phase-head">
          <p className="wf-eyebrow">{classic ? 'Libreria sessione' : 'Progetti'}</p>
          <h1 className="wf-page-title">
            {classic ? <>I tuoi <em>video sorgente</em></> : projectName}
          </h1>
          <p className="wf-secondary wf-phase-summary tabular">
            {takes.length} {classic ? 'take' : 'video'} · {formatMs(totalDurationMs)} · {formatBytes(totalBytes)}
            {classic
              ? (variants.length ? ` · ${variants.length} varianti` : '')
              : variant ? ` · Bozza attiva · ${variant}` : ' · Crea o scegli una bozza'}
          </p>
        </div>

        <div className="wf-lib-actions">
          <input
            ref={fileInputRef}
            type="file"
            accept="video/*"
            multiple
            hidden
            onChange={(e) => {
              if (e.target.files?.length) {
                onUploadFiles(Array.from(e.target.files));
                e.target.value = '';
              }
            }}
          />
          {(classic || takes.length > 0) && <button
            type="button"
            className="btn btn-outline btn-sm"
            disabled={!session || uploading || busy}
            onClick={() => fileInputRef.current?.click()}
          >
            {uploading ? 'Caricamento…' : '+ Importa video'}
          </button>}
          <button
            type="button"
            className={!classic && !takes.length ? 'btn btn-outline btn-sm' : 'btn btn-primary btn-sm'}
            disabled={!session || !variant || (!classic && uploading)}
            onClick={onOpenWorkflow}
          >
            {classic ? 'Apri Workflow' : 'Apri Studio'}
          </button>
        </div>
      </div>

      {uploading || uploadStatus ? (
        <div className="wf-banner wf-banner-info wf-banner-compact" role="status">
          <span className="wf-banner-text">
            {uploadStatus || 'Caricamento in corso…'}
            {uploadProgress !== null ? ` (${uploadProgress}%)` : ''}
          </span>
          {uploadProgress !== null ? (
            <progress
              max={100}
              value={uploadProgress}
              style={{ width: '160px', height: '8px', accentColor: 'var(--accent)' }}
            />
          ) : null}
        </div>
      ) : null}

      <details className="wf-lib-manage" open={!classic && !variant ? true : undefined}>
        <summary>{classic ? 'Nuova sessione o variante' : 'Gestisci progetti e bozze'}</summary>
        <div className="wf-lib-manage-grid">
          <form className="wf-lib-inline-form" onSubmit={handleCreateSession}>
            <input
              type="text"
              className="wf-input"
              aria-label={classic ? 'Nome nuova sessione' : 'Nome nuovo progetto'}
              placeholder={classic ? 'Nome nuova sessione…' : 'Nome nuovo progetto…'}
              value={newSessionTitle}
              onChange={(e) => setNewSessionTitle(e.target.value)}
              maxLength={120}
            />
            <button type="submit" className="btn btn-outline btn-sm" disabled={busy || !newSessionTitle.trim()}>
              {classic ? 'Crea sessione' : 'Crea progetto'}
            </button>
          </form>

          <form className="wf-lib-inline-form" onSubmit={handleCreateVariant}>
            <input
              type="text"
              className="wf-input"
              aria-label={classic ? 'Nome variante' : 'Nome bozza'}
              placeholder={classic ? 'es. versione-b' : 'Nome nuova bozza…'}
              value={newVariantName}
              onChange={(e) => setNewVariantName(e.target.value)}
              maxLength={60}
              disabled={!session}
            />
            <button type="submit" className="btn btn-outline btn-sm" disabled={busy || !session || !slugify(newVariantName)}>
              {classic ? 'Crea variante' : 'Crea bozza'}
            </button>
          </form>

          {variants.length > (classic || variant ? 1 : 0) ? (
            <div className="wf-lib-variants" aria-label={classic ? 'Varianti sessione' : 'Bozze'}>
              {variants.map((v) => (
                <button
                  key={v}
                  type="button"
                  className={`wf-source-pill${v === variant ? ' is-active' : ''}`}
                  aria-pressed={v === variant}
                  disabled={busy || uploading}
                  onClick={() => onSelectVariant(v)}
                >
                  {v}
                </button>
              ))}
            </div>
          ) : null}
        </div>
      </details>

      {!takes.length ? (
        <div className="wf-empty">
          <h2>{classic ? 'Nessun video in questa sessione' : 'Importa i tuoi video'}</h2>
          <p>
            {classic
              ? 'Importa una o più registrazioni MP4/MOV locali. Rimangono sul tuo Mac e non vengono mai caricate automaticamente.'
              : 'Scegli uno o più file MP4 o MOV, poi apri Studio. Gli originali restano sul tuo Mac.'}
          </p>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!session || uploading || busy}
            onClick={() => fileInputRef.current?.click()}
          >
            {uploading ? 'Caricamento…' : '+ Importa video'}
          </button>
        </div>
      ) : (
        <div className="wf-lib-split">
          <div className="wf-lib-list" role="listbox" aria-label="Registrazioni">
            {takes.map((take) => {
              const isSelected = activeTake?.asset_id === take.asset_id;
              const hasTranscript = take.derived.some(
                (d) => d.kind === 'transcript' && d.present,
              );
              const hasProxy = take.derived.some(
                (d) => d.kind === 'proxy' && d.present,
              );
              const duration = Number(take.metadata?.duration_ms) || 0;
              return (
                <button
                  key={take.asset_id}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  className={`wf-alt-card wf-lib-take${isSelected ? ' is-inspected' : ''}`}
                  onClick={() => setSelectedId(take.asset_id)}
                >
                  <div className="wf-alt-top">
                    <span className="wf-lib-take-name">{take.label}</span>
                    <span className="mono" style={{ fontSize: '12px', color: 'var(--ink-secondary)' }}>
                      {formatMs(duration)}
                    </span>
                  </div>
                  <div className="wf-alt-meta tabular">
                    <span>{formatBytes(take.size_bytes)}</span>
                    {take.metadata?.has_audio ? <span>Audio</span> : <span>Muto</span>}
                    {hasTranscript ? (
                      <span className="pill pill-keep">{classic ? 'ASR ✓' : 'Trascrizione ✓'}</span>
                    ) : null}
                    {hasProxy ? (
                      <span className="pill pill-muted">Proxy</span>
                    ) : null}
                    {!take.present ? (
                      <span className="pill pill-danger">Mancante</span>
                    ) : null}
                  </div>
                </button>
              );
            })}
          </div>

          {activeTake ? (
            <aside className="wf-detail-pane wf-lib-preview" aria-label="Anteprima sorgente">
              <div className="wf-detail-with-preview">
                <div className="wf-alt-preview">
                  <div className="wf-alt-preview-box">
                    {activeVideoUrl ? (
                      <video
                        key={activeVideoUrl}
                        controls
                        playsInline
                        preload="metadata"
                        src={activeVideoUrl}
                      />
                    ) : (
                      <span className="wf-muted" style={{ fontSize: '12px' }}>
                        File non disponibile
                      </span>
                    )}
                  </div>
                  {activeProxy ? (
                    <span className="wf-muted" style={{ fontSize: '11.5px' }}>
                      {classic ? 'Riproduzione da proxy leggero' : 'Riproduzione da copia leggera'}
                    </span>
                  ) : null}
                </div>

                <div className="wf-detail-body">
                  <div>
                    <p className="wf-eyebrow">Sorgente selezionata</p>
                    <h2 className="wf-card-title" style={{ overflowWrap: 'anywhere' }}>
                      {activeTake.label}
                    </h2>
                  </div>

                  <div className="wf-metrics-grid">
                    <div className="wf-metric-box">
                      <div className="wf-metric-label">Durata</div>
                      <div className="wf-metric-value mono">
                        {formatMs(Number(activeTake.metadata?.duration_ms) || 0)}
                      </div>
                    </div>
                    <div className="wf-metric-box">
                      <div className="wf-metric-label">Dimensione</div>
                      <div className="wf-metric-value tabular">
                        {formatBytes(activeTake.size_bytes)}
                      </div>
                    </div>
                    <div className="wf-metric-box">
                      <div className="wf-metric-label">Risoluzione</div>
                      <div className="wf-metric-value mono" style={{ fontSize: '14px' }}>
                        {activeTake.metadata?.width && activeTake.metadata?.height
                          ? `${activeTake.metadata.width}×${activeTake.metadata.height}`
                          : '—'}
                      </div>
                    </div>
                    <div className="wf-metric-box">
                      <div className="wf-metric-label">Audio</div>
                      <div className="wf-metric-value" style={{ fontSize: '14px' }}>
                        {activeTake.metadata?.has_audio ? 'Presente' : 'Assente'}
                      </div>
                    </div>
                  </div>

                  <div className="wf-lib-take-id">
                    <span className="wf-metric-label">SHA-256</span>
                    <span className="mono" style={{ fontSize: '11.5px', color: 'var(--muted)' }}>
                      {activeTake.asset_id.slice(0, 16)}…
                    </span>
                  </div>
                </div>
              </div>
            </aside>
          ) : null}
        </div>
      )}
    </div>
  );
}
