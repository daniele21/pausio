import { useState, type ChangeEvent, type FormEvent } from 'react';
import type { SessionItem, TakeItem } from '../api/types';
import { formatBytes, formatMs, slugifyId } from '../utils/format';

interface ProjectsEmptyProps {
  classic?: boolean;
  sessions: SessionItem[];
  session: string;
  takes: TakeItem[];
  variants: string[];
  busy: boolean;
  uploadProgress: number | null;
  uploadStatus: string | null;
  error: string | null;
  onSelectSession: (id: string) => void;
  onSelectVariant: (variant: string) => void;
  onCreateSession: (id: string, title: string) => void;
  onCreateVariant: (variant: string) => void;
  onUploadFiles: (files: File[]) => void;
}

export function ProjectsEmpty({
  classic = false,
  sessions,
  session,
  takes,
  variants,
  busy,
  uploadProgress,
  uploadStatus,
  error,
  onSelectSession,
  onSelectVariant,
  onCreateSession,
  onCreateVariant,
  onUploadFiles,
}: ProjectsEmptyProps) {
  const [newTitle, setNewTitle] = useState('');
  const [newSessionId, setNewSessionId] = useState('');
  const [newVariant, setNewVariant] = useState('bozza-1');

  const projectName = sessions.find((item) => item.id === session)?.title || session;
  const [customId, setCustomId] = useState(false);

  function handleCreateSession(event: FormEvent) {
    event.preventDefault();
    const title = newTitle.trim();
    if (!title) return;
    const id = slugifyId(newSessionId || title) || `sessione-${Date.now()}`;
    onCreateSession(id, title);
    setNewTitle('');
    setNewSessionId('');
  }

  function handleCreateVariant(event: FormEvent) {
    event.preventDefault();
    const cleaned = slugifyId(newVariant);
    if (!cleaned) return;
    onCreateVariant(cleaned);
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const files = event.target.files ? Array.from(event.target.files) : [];
    event.target.value = '';
    if (files.length) onUploadFiles(files);
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      <div style={{ maxWidth: !classic && !session ? '560px' : '1120px', width: '100%', margin: '0 auto' }}>
        {classic ? (
          <>
            <p className="wf-eyebrow">Workflow editoriale sequenziale</p>
            <h1 className="wf-page-title">
              Prepara una sessione e scegli <em>una fase alla volta</em>
            </h1>
            <p className="wf-secondary" style={{ maxWidth: '640px', marginTop: '8px' }}>
              Prima si blocca la storia (Contenuto), poi il ritmo e le pause (Audio),
              infine inquadrature e grafiche (Video). Ogni decisione è locale,
              reversibile e approvata solo dall’autore.
            </p>
          </>
        ) : (
          <>
            <p className="wf-eyebrow">Progetti</p>
            <h1 className="wf-page-title">
              {session ? <>Continua con <em>{projectName}</em></> : <>Crea il tuo <em>progetto</em></>}
            </h1>
            <p className="wf-secondary" style={{ marginTop: '8px' }}>
              {session
                ? 'Importa i video e apri una bozza per iniziare il montaggio.'
                : 'Scegli un titolo. Prepariamo la prima bozza e poi potrai importare i video.'}
            </p>
          </>
        )}
      </div>

      {error ? (
        <div
          className="wf-banner wf-banner-error"
          role="alert"
          style={{ maxWidth: !classic && !session ? '560px' : '1120px', width: '100%', margin: '0 auto' }}
        >
          <span className="wf-banner-text">{error}</span>
        </div>
      ) : null}

      <div className="wf-onboard-grid" style={!classic && !session ? { maxWidth: '560px', marginInline: 'auto' } : undefined}>
        <section className="wf-card">
          {classic && <p className="wf-eyebrow">Passo 1 · Sessione</p>}
          <h2 className="wf-card-title" style={{ marginBottom: '12px' }}>
            {classic ? 'Crea una nuova sessione' : 'Nuovo progetto'}
          </h2>
          <form
            onSubmit={handleCreateSession}
            style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}
          >
            <label className="wf-field">
              <span className="wf-field-label">Titolo</span>
              <input
                type="text"
                className="wf-input"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder="Es. Reel sicurezza password"
                required
              />
            </label>
            {!classic && (
              <button type="button" className="btn btn-ghost btn-sm"
                aria-expanded={customId} onClick={() => setCustomId((open) => !open)}>
                {customId ? 'Nascondi identificativo' : 'Personalizza identificativo'}
              </button>
            )}
            <label className="wf-field" style={!classic && !customId ? { display: 'none' } : undefined}>
              <span className="wf-field-label">
                Identificativo (opzionale)
              </span>
              <input
                type="text"
                className="wf-input mono"
                value={newSessionId}
                onChange={(e) => setNewSessionId(e.target.value)}
                placeholder={slugifyId(newTitle) || 'reel-sicurezza'}
              />
            </label>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || !newTitle.trim()}
            >
              {classic ? 'Crea sessione' : 'Crea progetto'}
            </button>
          </form>

          {sessions.length > 0 ? (
            <div
              style={{
                marginTop: '16px',
                paddingTop: '14px',
                borderTop: '1px solid var(--border-soft)',
                display: 'flex',
                flexDirection: 'column',
                gap: '8px',
              }}
            >
              <span className="wf-section-label">{classic ? 'Sessioni esistenti' : 'Progetti esistenti'}</span>
              {sessions.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`wf-alt-card ${item.id === session ? 'is-locked' : ''}`}
                  style={{ padding: '10px 12px' }}
                  aria-pressed={item.id === session}
                  disabled={busy}
                  onClick={() => onSelectSession(item.id)}
                >
                  <div className="wf-alt-top">
                    <strong style={{ fontSize: '13.5px' }}>
                      {item.title || item.id}
                    </strong>
                    <span className="pill tabular">{item.take_count} {classic ? 'take' : 'video'}</span>
                  </div>
                  <span className="wf-muted mono" style={{ fontSize: '11px' }}>
                    {item.id}
                  </span>
                </button>
              ))}
            </div>
          ) : null}
        </section>

        {(classic || session) && <section className="wf-card">
          <p className="wf-eyebrow">{classic ? 'Passo 2 · Take sorgente' : 'Video'}</p>
          <h2 className="wf-card-title" style={{ marginBottom: '12px' }}>
            Carica i video originali
          </h2>

          {!session ? (
            <p className="wf-muted">
              Crea o seleziona una sessione a sinistra per caricare i file video
              locali (i file restano immutabili su questo Mac).
            </p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              <p className="wf-secondary" style={{ margin: 0 }}>
                {classic ? 'Sessione attiva' : 'Progetto'} · <strong>{classic ? session : projectName}</strong>
              </p>

              <label className="wf-file-label" aria-disabled={busy}>
                <input
                  type="file"
                  accept="video/*"
                  multiple
                  disabled={busy}
                  className="wf-file-input"
                  onChange={handleFileChange}
                />
                {classic ? 'Carica take video' : '+ Importa video'}
              </label>

              {uploadProgress !== null ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  <progress
                    className="wf-progress"
                    max={100}
                    value={uploadProgress}
                  />
                  <span className="wf-muted tabular">
                    {uploadStatus || `Caricamento… ${uploadProgress}%`}
                  </span>
                </div>
              ) : uploadStatus ? (
                <span className="wf-muted">{uploadStatus}</span>
              ) : null}

              {takes.length > 0 ? (
                <div className="wf-item-list">
                  <span className="wf-section-label">
                    {classic ? 'Take importati' : 'Video importati'} ({takes.length})
                  </span>
                  {takes.map((take) => (
                    <div key={take.asset_id} className="wf-list-row">
                      <div className="wf-list-row-main">
                        <div className="wf-list-row-title">{take.label}</div>
                        <div className="wf-list-row-reason tabular">
                          {formatMs(take.metadata.duration_ms)} ·{' '}
                          {formatBytes(take.size_bytes)}
                        </div>
                      </div>
                      <span
                        className={`pill ${take.present ? 'pill-keep' : 'pill-danger'}`}
                      >
                        {take.present ? 'disponibile' : 'mancante'}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="wf-muted" style={{ margin: 0 }}>
                  {classic ? 'Nessun take ancora caricato in questa sessione.' : 'Nessun video importato.'}
                </p>
              )}
            </div>
          )}
        </section>}

        {(classic || session) && <section className="wf-card">
          <p className="wf-eyebrow">{classic ? 'Passo 3 · Variante' : 'Bozze'}</p>
          <h2 className="wf-card-title" style={{ marginBottom: '12px' }}>
            {classic ? 'Crea o apri una variante' : 'Crea o apri una bozza'}
          </h2>

          {!session ? (
            <p className="wf-muted">
              Prima seleziona una sessione. Ogni variante conserva il proprio
              percorso editoriale separato.
            </p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <form
                onSubmit={handleCreateVariant}
                style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}
              >
                <label className="wf-field">
                  <span className="wf-field-label">{classic ? 'Nome variante' : 'Nome bozza'}</span>
                  <input
                    type="text"
                    className="wf-input mono"
                    value={newVariant}
                    onChange={(e) => setNewVariant(e.target.value)}
                    placeholder="bozza-1"
                    required
                  />
                </label>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={busy || !slugifyId(newVariant)}
                >
                  {classic ? 'Crea variante' : 'Crea bozza'}
                </button>
              </form>

              {variants.length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  <span className="wf-section-label">{classic ? 'Varianti esistenti' : 'Bozze esistenti'}</span>
                  {variants.map((v) => (
                    <button
                      key={v}
                      type="button"
                      className="btn btn-outline"
                      style={{ justifyContent: 'space-between' }}
                      disabled={busy}
                      onClick={() => onSelectVariant(v)}
                    >
                      <span className="mono">{v}</span>
                      <span>{classic ? 'Apri →' : 'Apri Studio'}</span>
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          )}
        </section>}
      </div>
    </div>
  );
}
