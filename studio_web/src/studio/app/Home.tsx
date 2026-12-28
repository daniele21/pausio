// Home «Progetti»: list, create, empty and error states.
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useRef, useState } from 'react';
import { ApiError } from '../api/client';
import { useApi } from '../api/context';
import { qk, useProjects } from '../api/queries';
import { Icon } from '../design/icons';
import { Badge, Button, EmptyState, Skeleton, StatusBanner } from '../design/primitives';
import { formatCount, relativeTime } from '../domain/format';
import { errorMessage } from './actions';
import { navigateTo } from './router';

export function Home({ demo }: { demo: boolean }) {
  const api = useApi();
  const qc = useQueryClient();
  const projects = useProjects();
  const [title, setTitle] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();

  useEffect(() => {
    document.title = `Progetti · Pausio Studio${api.mode === 'demo' ? ' (demo)' : ''}`;
  }, [api.mode]);

  const create = useMutation({
    mutationFn: (name: string) => api.createProject(name),
    onSuccess: async (project) => {
      setTitle('');
      await qc.invalidateQueries({ queryKey: qk.projects });
      navigateTo({ project: project.session, step: 'takes', node: null });
    },
  });

  const list = projects.data?.projects ?? [];
  const notImplemented = projects.error instanceof ApiError && projects.error.code === 'not_implemented';

  const form = (
    <form
      className="ps-home__create"
      onSubmit={(e) => {
        e.preventDefault();
        if (title.trim()) create.mutate(title.trim());
        else inputRef.current?.focus();
      }}
    >
      <label htmlFor={inputId} className="ps-field__label">
        Nuovo progetto
      </label>
      <div className="ps-home__create-row">
        <input
          ref={inputRef}
          id={inputId}
          className="ps-field__input"
          maxLength={120}
          value={title}
          placeholder="Es. Password manager"
          onChange={(e) => setTitle(e.target.value)}
        />
        <Button type="submit" variant="primary" icon="plus" busy={create.isPending}>
          Crea
        </Button>
      </div>
      {create.isError && <p className="ps-field__error">{errorMessage(create.error)}</p>}
    </form>
  );

  return (
    <div className="ps-shell">
      <header className="ps-header ps-header--home">
        <div className="ps-header__title">
          <span className="ps-header__brand ps-header__brand--home">Pausio</span>
          <span className="ps-header__product">Studio</span>
          {demo && <Badge tone="info">Demo</Badge>}
        </div>
        {!demo && (
          // Capture (teleprompter recording) stays a separate static page.
          <a className="ps-btn ps-btn--ghost ps-btn--sm" href="/capture">
            <span className="ps-btn__label">Registra un take</span>
          </a>
        )}
      </header>
      <main className="ps-main ps-home">
        <div className="ps-home__intro">
          <h1 className="ps-stagehead__title">Progetti</h1>
          <p className="ps-secondary">Dal girato ai video finali: il Director propone, tu scegli e confermi.</p>
        </div>

        {projects.isLoading && <Skeleton lines={3} />}

        {projects.isError && (
          <StatusBanner
            tone={notImplemented ? 'warning' : 'danger'}
            title={notImplemented ? 'Il nuovo Studio non è ancora collegato a questo Pausio' : 'Non riesco a caricare i progetti'}
            actions={
              <>
                <Button size="sm" variant="secondary" icon="refresh" onClick={() => projects.refetch()}>
                  Riprova
                </Button>
                {!demo && (
                  <a className="ps-btn ps-btn--ghost ps-btn--sm" href="?demo=1">
                    <span className="ps-btn__label">Prova la demo</span>
                  </a>
                )}
              </>
            }
          >
            {errorMessage(projects.error)}
          </StatusBanner>
        )}

        {projects.isSuccess && list.length === 0 && (
          <EmptyState icon="film" title="Nessun progetto ancora">
            Dai un nome al progetto, poi aggiungi il girato.
            {form}
          </EmptyState>
        )}

        {list.length > 0 && (
          <>
            <ul className="ps-projects">
              {list.map((project) => (
                <li key={project.session}>
                  <a
                    className="ps-project"
                    href={`?${demo ? 'demo=1&' : ''}project=${encodeURIComponent(project.session)}`}
                    onClick={(e) => {
                      e.preventDefault();
                      navigateTo({ project: project.session, step: null, node: null });
                    }}
                  >
                    <span className="ps-project__icon" aria-hidden="true">
                      <Icon name="film" size={20} />
                    </span>
                    <span className="ps-project__text">
                      <span className="ps-project__title">{project.project_title}</span>
                      <span className="ps-project__meta ps-num">
                        {formatCount(project.takes, 'video', 'video')}
                        {project.finals_ready > 0 ? ` · ${formatCount(project.finals_ready, 'video esportato', 'video esportati')}` : ''}
                        {project.updated_at ? ` · aggiornato ${relativeTime(project.updated_at)}` : ''}
                      </span>
                    </span>
                    <Icon name="chevron-right" size={20} />
                  </a>
                </li>
              ))}
            </ul>
            {form}
          </>
        )}
      </main>
    </div>
  );
}
