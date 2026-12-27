import { advancedEditorUrl } from '../api/client';
import type { McpAccessSummary, SessionItem } from '../api/types';

export type StudioArea = 'library' | 'workflow' | 'brand' | 'sound';

interface TopBarProps {
  sessions: SessionItem[];
  variants: string[];
  session: string;
  variant: string;
  activeArea: StudioArea;
  onAreaChange: (area: StudioArea) => void;
  mcpAccess?: McpAccessSummary | null;
  canStartDirector: boolean;
  directorBusy: boolean;
  directorHint?: string;
  onSessionChange: (nextSession: string) => void;
  onVariantChange: (nextVariant: string) => void;
  onStartDirector: () => void;
  onRevokeDirector: () => void;
}

export function TopBar({
  sessions,
  variants,
  session,
  variant,
  activeArea,
  onAreaChange,
  mcpAccess,
  canStartDirector,
  directorBusy,
  directorHint,
  onSessionChange,
  onVariantChange,
  onStartDirector,
  onRevokeDirector,
}: TopBarProps) {
  const directorActiveHere = Boolean(
    mcpAccess?.active &&
      mcpAccess.session === session &&
      mcpAccess.variant === variant &&
      mcpAccess.director,
  );

  const directorActiveElsewhere = Boolean(
    mcpAccess?.active && !directorActiveHere,
  );

  return (
    <header className="wf-topbar">
      <div className="wf-topbar-left">
        <a href="/workflow/" className="wf-brand" aria-label="Pausio Workflow">
          <span className="wf-brand-icon" aria-hidden="true">
            <span />
            <i />
            <span />
          </span>
          <span className="wf-brand-word">
            pausio<span className="wf-brand-dot">.</span>
          </span>
        </a>

        <span className="wf-divider" aria-hidden="true" />

        <div className="wf-area-tabs" role="tablist" aria-label="Area Studio">
          <button
            type="button"
            role="tab"
            aria-selected={activeArea === 'library'}
            className={`wf-area-tab${activeArea === 'library' ? ' is-active' : ''}`}
            onClick={() => onAreaChange('library')}
          >
            Libreria
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeArea === 'workflow'}
            className={`wf-area-tab${activeArea === 'workflow' ? ' is-active' : ''}`}
            onClick={() => onAreaChange('workflow')}
          >
            Workflow
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeArea === 'brand'}
            className={`wf-area-tab${activeArea === 'brand' ? ' is-active' : ''}`}
            onClick={() => onAreaChange('brand')}
          >
            Brand Kit
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeArea === 'sound'}
            aria-label="Identità sonora"
            className={`wf-area-tab${activeArea === 'sound' ? ' is-active' : ''}`}
            onClick={() => onAreaChange('sound')}
          >
            Suoni
          </button>
        </div>

        <span className="wf-divider" aria-hidden="true" />

        <div className="wf-selectors">
          <label className="wf-select-wrap">
            <span className="wf-select-label">Sessione</span>
            <select
              className="wf-select"
              aria-label="Sessione"
              value={session}
              onChange={(e) => onSessionChange(e.target.value)}
            >
              <option value="">Seleziona…</option>
              {sessions.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.title || item.id} ({item.take_count})
                </option>
              ))}
            </select>
          </label>

          {session ? (
            <label className="wf-select-wrap">
              <span className="wf-select-label">Variante</span>
              <select
                className="wf-select"
                aria-label="Variante"
                value={variant}
                onChange={(e) => onVariantChange(e.target.value)}
              >
                <option value="">Seleziona…</option>
                {variants.map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </div>
      </div>

      <div className="wf-topbar-right">
        {directorActiveHere ? (
          <>
            <span className="wf-director-pill" role="status">
              <span className="wf-status-dot" aria-hidden="true" />
              AI Director attivo
            </span>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              disabled={directorBusy}
              onClick={onRevokeDirector}
            >
              Revoca
            </button>
          </>
        ) : (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={!canStartDirector || directorBusy}
            title={
              directorHint ||
              (directorActiveElsewhere
                ? 'Sposta la concessione AI Director su questa variante'
                : 'Avvia sessione completa AI Director su questa variante')
            }
            onClick={onStartDirector}
          >
            <span
              className={`wf-status-dot ${canStartDirector ? '' : 'muted'}`}
              aria-hidden="true"
            />
            {directorBusy ? 'Avvio…' : 'Avvia AI Director'}
          </button>
        )}

        <a
          className="btn btn-outline btn-sm"
          href={advancedEditorUrl(session, variant)}
        >
          Editor avanzato
        </a>
      </div>
    </header>
  );
}
