// Shared L3 editor frame (plan §3.2): a full-screen drawer titled «Modifica
// “X”» that explains the rule (a new proposal, the original stays), shows
// what will change, validates the pending edit with `dry_run` (server errors
// inline) and offers one primary action, «Crea nuova proposta». Closing with
// unsaved changes asks first; Esc follows the same path.
import { useId, useRef, useState, type ReactNode } from 'react';
import type { DeriveEdit, FieldError, NodeLight } from '../api/v3';
import { errorMessage } from '../app/actions';
import { useProject } from '../app/project';
import { Dialog, FullDrawer } from '../design/overlays';
import { Button, Spinner, StatusBanner } from '../design/primitives';
import { deriveErrors, useCreateDerived, useDeriveCheck, type CheckState, type CreatedDerived } from './deriveFlow';
import './editors.css';

export interface EditorFrameProps {
  node: NodeLight;
  /** The single pending typed edit, or null when nothing changed yet. */
  edit: DeriveEdit | null;
  /** Local reason why the current change cannot be sent (no dry run then). */
  blocked?: string | null;
  /** Unsaved work exists (may be true while `edit` is null, e.g. an incomplete form). */
  dirty: boolean;
  /** Shown in «Cosa cambia» while there is no edit. */
  hint: ReactNode;
  /** «Cosa cambia»: before → after of the pending edit. */
  preview: ReactNode;
  /** One line for the action bar. */
  footerSummary: ReactNode;
  /** Name the server will give the new proposal (placeholder of the name field). */
  defaultTitle: string;
  /** Above «Cosa cambia» (the player). */
  aside?: ReactNode;
  children: ReactNode;
  onClose: () => void;
  onCreated: (created: CreatedDerived) => void;
}

const TITLE_MAX = 120;

export function EditorFrame({ node, edit, blocked = null, dirty, hint, preview, footerSummary, defaultTitle, aside, children, onClose, onCreated }: EditorFrameProps) {
  const { session } = useProject();
  const [name, setName] = useState('');
  const [confirming, setConfirming] = useState(false);
  const keepEditingRef = useRef<HTMLButtonElement>(null);
  const statusId = useId();
  const nameId = useId();
  const title = name.trim() ? name.trim().slice(0, TITLE_MAX) : undefined;
  const sendable = blocked ? null : edit;
  const check = useDeriveCheck(session, node.node_id, sendable, title);
  const create = useCreateDerived(session, node, onCreated);
  const commitErrors: FieldError[] | null = create.error ? deriveErrors(create.error) : null;

  const requestClose = () => {
    if (create.isPending) return;
    if (dirty || name.trim()) setConfirming(true);
    else onClose();
  };

  const canCreate = Boolean(sendable) && check.status === 'ok' && !create.isPending;
  const submit = () => {
    if (!sendable || !canCreate) return;
    create.mutate({ edit: sendable, title });
  };

  return (
    <FullDrawer open onClose={requestClose} title={`Modifica “${node.title}”`} description="Le modifiche creano una nuova proposta; l'originale resta.">
      <div className="ps-editor">
        <div className="ps-editor__scroll">
          <div className="ps-editor__grid">
            <div className="ps-editor__main">{children}</div>
            <aside className="ps-editor__aside" aria-label="Anteprima e verifica">
              {aside}
              <section className="ps-editor__panel" aria-labelledby={`${statusId}-h`}>
                <h3 id={`${statusId}-h`} className="ps-editor__panel-title">
                  Cosa cambia
                </h3>
                {edit || blocked ? preview : <div className="ps-editor__hint">{hint}</div>}
                <div id={statusId} className="ps-editor__status" role="status" aria-live="polite">
                  <CheckView blocked={blocked} hasEdit={Boolean(edit)} check={check} commitErrors={commitErrors} commitError={create.error} />
                </div>
                <div className="ps-editor__name">
                  <label htmlFor={nameId}>Nome della nuova proposta (facoltativo)</label>
                  <input
                    id={nameId}
                    type="text"
                    className="ps-input"
                    value={name}
                    maxLength={TITLE_MAX}
                    placeholder={defaultTitle}
                    onChange={(event) => setName(event.target.value.replace(/[\r\n\t]/g, ' '))}
                  />
                </div>
              </section>
            </aside>
          </div>
        </div>
        <footer className="ps-editor__footer">
          <div className="ps-editor__footer-summary ps-num">{edit ? footerSummary : 'Nessuna modifica in sospeso'}</div>
          <div className="ps-editor__footer-actions">
            <Button variant="quiet" onClick={requestClose} disabled={create.isPending}>
              Annulla
            </Button>
            <Button variant="primary" onClick={submit} disabled={!canCreate} busy={create.isPending} aria-describedby={statusId}>
              Crea nuova proposta
            </Button>
          </div>
        </footer>
      </div>
      <Dialog
        open={confirming}
        onClose={() => setConfirming(false)}
        title="Scartare la modifica?"
        size="sm"
        initialFocusRef={keepEditingRef}
        description="La modifica non è ancora diventata una proposta: se chiudi, la perdi. La proposta originale non cambia comunque."
        footer={
          <>
            <Button ref={keepEditingRef} variant="secondary" onClick={() => setConfirming(false)}>
              Continua a modificare
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                setConfirming(false);
                onClose();
              }}
            >
              Scarta la modifica
            </Button>
          </>
        }
      />
    </FullDrawer>
  );
}

function CheckView({
  blocked,
  hasEdit,
  check,
  commitErrors,
  commitError,
}: {
  blocked: string | null;
  hasEdit: boolean;
  check: CheckState;
  commitErrors: FieldError[] | null;
  commitError: unknown;
}) {
  if (blocked) {
    return (
      <StatusBanner tone="warning" title="Questa modifica non si può fare qui">
        {blocked}
      </StatusBanner>
    );
  }
  if (commitErrors) return <ErrorList title="Pausio non ha creato la proposta" errors={commitErrors} />;
  if (commitError) {
    return (
      <StatusBanner tone="danger" title="Proposta non creata">
        {errorMessage(commitError)}
      </StatusBanner>
    );
  }
  if (!hasEdit || check.status === 'idle') return null;
  if (check.status === 'checking') return <Spinner label="Verifico la modifica…" />;
  if (check.status === 'ok') {
    return (
      <p className="ps-editor__ok">
        <span aria-hidden="true">✓ </span>Verificata da Pausio: pronta per diventare una nuova proposta.
      </p>
    );
  }
  if (check.status === 'unavailable') {
    return (
      <StatusBanner tone="warning" title="Verifica non disponibile">
        {check.message}
      </StatusBanner>
    );
  }
  return <ErrorList title="Pausio non accetta questa modifica" errors={check.errors} />;
}

function ErrorList({ title, errors }: { title: string; errors: FieldError[] }) {
  return (
    <StatusBanner tone="danger" title={title}>
      <ul className="ps-editor__errors">
        {errors.map((error, i) => (
          <li key={`${error.field}-${i}`}>
            {error.message}
            {error.field && error.field !== 'edit' && <span className="ps-editor__field ps-mono"> {error.field}</span>}
          </li>
        ))}
      </ul>
    </StatusBanner>
  );
}
