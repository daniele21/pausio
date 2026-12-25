import { useState, type ChangeEvent, type FormEvent } from 'react';
import type { SessionItem, TakeItem } from '../api/types';
import { formatBytes, formatMs, slugifyId } from '../utils/format';

interface ProjectsEmptyProps {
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
      <div style={{ maxWidth: '1120px', width: '100%', margin: '0 auto' }}>
        <p className="wf-eyebrow">Workflow editoriale sequenziale</p>
        <h1 className="wf-page-title">
          Prepara una sessione e scegli <em>una fase alla volta</em>
        </h1>
        <p className="wf-secondary" style={{ maxWidth: '640px', marginTop: '8px' }}>
          Prima si blocca la storia (Contenuto), poi il ritmo e le pause (Audio),
          infine inquadrature e grafiche (Video). Ogni decisione è locale,
          reversibile e approvata solo dall’autore.
        </p>
      </div>

      {error ? (
        <div
          className="wf-banner wf-banner-error"
          role="alert"
          style={{ maxWidth: '1120px', width: '100%', margin: '0 auto' }}
        >
          <span className="wf-banner-text">{error}</span>
        </div>
      ) : null}

      <div className="wf-onboard-grid">
        <section className="wf-card">
          <p className="wf-eyebrow">Passo 1 · Sessione</p>
          <h2 className="wf-card-title" style={{ marginBottom: '12px' }}>
            Crea una nuova sessione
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
            <label className="wf-field">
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
              Crea sessione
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
              <span className="wf-section-label">Sessioni esistenti</span>
              {sessions.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`wf-alt-card ${item.id === session ? 'is-locked' : ''}`}
                  style={{ padding: '10px 12px' }}
                  onClick={() => onSelectSession(item.id)}
                >
                  <div className="wf-alt-top">
                    <strong style={{ fontSize: '13.5px' }}>
                      {item.title || item.id}
                    </strong>
                    <span className="pill tabular">{item.take_count} take</span>
                  </div>
                  <span className="wf-muted mono" style={{ fontSize: '11px' }}>
                    {item.id}
                  </span>
                </button>
              ))}
            </div>
          ) : null}
        </section>

        <section className="wf-card">
          <p className="wf-eyebrow">Passo 2 · Take sorgente</p>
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
                Sessione attiva:{' '}
                <strong className="mono">{session}</strong>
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
                Carica take video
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
                    Take importati ({takes.length})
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
                  Nessun take ancora caricato in questa sessione.
                </p>
              )}
            </div>
          )}
        </section>

        <section className="wf-card">
          <p className="wf-eyebrow">Passo 3 · Variante</p>
          <h2 className="wf-card-title" style={{ marginBottom: '12px' }}>
            Crea o apri una variante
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
                  <span className="wf-field-label">Nome variante</span>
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
                  Crea variante
                </button>
              </form>

              {variants.length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  <span className="wf-section-label">Varianti esistenti</span>
                  {variants.map((v) => (
                    <button
                      key={v}
                      type="button"
                      className="btn btn-outline"
                      style={{ justifyContent: 'space-between' }}
                      onClick={() => onSelectVariant(v)}
                    >
                      <span className="mono">{v}</span>
                      <span>Apri →</span>
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
