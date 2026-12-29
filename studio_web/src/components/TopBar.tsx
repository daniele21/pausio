import { useState } from 'react';
import { advancedEditorUrl } from '../api/client';
import type { McpAccessSummary, SessionItem } from '../api/types';

export type StudioArea = 'library' | 'workflow' | 'brand' | 'sound';

interface TopBarProps {
  classic: boolean;
  toggle: () => void;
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
  classic, toggle,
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
  const [more, expand] = useState(false);
  const directorActiveHere = Boolean(
    mcpAccess?.active &&
      mcpAccess.session === session &&
      mcpAccess.director &&
      (mcpAccess.full_director || mcpAccess.variant === variant),
  );

  const directorActiveElsewhere = Boolean(
    mcpAccess?.active && !directorActiveHere,
  );

  return (
    <header className="wf-topbar">
      <div className="wf-topbar-left">
        <a href="/workflow/" className="wf-brand" aria-label="Pausio Workflow">
          <img
            src="/favicon.svg"
            alt=""
            width={28}
            height={28}
            className="wf-brand-logo"
            aria-hidden="true"
          />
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
            {classic ? 'Libreria' : 'Progetti'}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeArea === 'workflow'}
            className={`wf-area-tab${activeArea === 'workflow' ? ' is-active' : ''}`}
            onClick={() => onAreaChange('workflow')}
          >
            {classic ? 'Workflow' : 'Studio'}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={(activeArea === 'brand' || (!classic && activeArea === 'sound'))}
            className={`wf-area-tab${(activeArea === 'brand' || (!classic && activeArea === 'sound')) ? ' is-active' : ''}`}
            onClick={() => onAreaChange('brand')}
          >
            {classic ? 'Brand Kit' : 'Stile'}
          </button>
          {classic &&           <button
            type="button"
            role="tab"
            aria-selected={activeArea === 'sound'}
            aria-label="Identità sonora"
            className={`wf-area-tab${activeArea === 'sound' ? ' is-active' : ''}`}
            onClick={() => onAreaChange('sound')}
          >
            Suoni
          </button>}
        </div>

        <span className="wf-divider" aria-hidden="true" />

        <div className="wf-selectors">
          <label className="wf-select-wrap">
            <span className="wf-select-label">{classic ? 'Sessione' : 'Progetto'}</span>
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
              <span className="wf-select-label">{classic ? 'Variante' : 'Bozza'}</span>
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

      {!classic && <button className="btn btn-ghost btn-sm guide-more" aria-expanded={more}
        onClick={() => expand(!more)}>{more ? 'Chiudi' : directorActiveHere ? 'AI autorizzata · Opzioni' : 'AI e opzioni'}</button>}
      <div className={'wf-topbar-right' + (more ? ' guide-open' : '')}>
        {directorActiveHere ? (
          <>
            <span
              className="wf-director-pill"
              role="status"
              title={
                mcpAccess?.full_director
                  ? 'AI Director attivo su tutte le bozze non confermate di questo progetto'
                  : 'AI Director attivo su questa bozza'
              }
            >
              <span className="wf-status-dot" aria-hidden="true" />
              {classic ? 'AI Director attivo' : 'AI autorizzata'}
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
                ? 'Sposta la concessione AI Director su questo progetto'
                : 'Avvia sessione completa AI Director su tutte le bozze non confermate di questo progetto')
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
        <button type="button" className="btn btn-ghost btn-sm" onClick={toggle}>
          {classic ? 'Vista guidata' : 'Vista classica'}
        </button>
      </div>
    </header>
  );
}
