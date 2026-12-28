// Project shell: header (name, save state, AI Director, queue, menu), stepper
// with «Mappa», the step content, the detail sheet and project dialogs.
import { useIsMutating } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react';
import { ApiError } from '../api/client';
import { useApi } from '../api/context';
import { useTree } from '../api/queries';
import { STAGES, type NodeLight, type Step, type TreeProjection } from '../api/v3';
import { Icon } from '../design/icons';
import { isAnyModalOpen, Menu, type MenuItem } from '../design/overlays';
import { Badge, Button, EmptyState, Skeleton, StatusBanner } from '../design/primitives';
import { Stepper, type StepperItem } from '../design/Stepper';
import { useToast } from '../design/toast';
import { STEP_LABEL, STEP_ORDER, keptPhrase } from '../domain/copy';
import { formatCount } from '../domain/format';
import { finalRows, finalState, indexTree, newNodes, nextStep, prevStep, stageSummary, suggestedStep, type TreeIndex } from '../domain/tree';
import { StageBoard, isTypingTarget } from '../features/board/StageBoard';
import { ProposalDetail } from '../features/detail/ProposalDetail';
import { AskDirectorDialog } from '../features/director/AskDirectorDialog';
import { ExportStep } from '../features/export/ExportStep';
import { TreeMap } from '../features/map/TreeMap';
import { TakesStep } from '../features/takes/TakesStep';
import { errorMessage } from './actions';
import { DirectorPill } from './DirectorPill';
import { ProjectContext, type AskInit, type ProjectContextValue } from './project';
import { QueueIndicator } from './QueueIndicator';
import { closeNode, navigateTo, type Route } from './router';

export function ProjectScreen({ route }: { route: Route }) {
  const session = route.project as string;
  const tree = useTree(session);

  if (tree.isLoading) {
    return (
      <div className="ps-shell">
        <header className="ps-header">
          <a className="ps-header__back" href={homeHref(route)} onClick={goHome}>
            <Icon name="chevron-left" size={20} />
            <span className="ps-header__back-text">Progetti</span>
          </a>
        </header>
        <main className="ps-loading" aria-busy="true">
          <Skeleton lines={5} />
        </main>
      </div>
    );
  }
  if (!tree.data) {
    const error = tree.error;
    const notImplemented = error instanceof ApiError && error.code === 'not_implemented';
    const notFound = error instanceof ApiError && error.code === 'not_found';
    return (
      <div className="ps-shell">
        <header className="ps-header">
          <a className="ps-header__back" href={homeHref(route)} onClick={goHome}>
            <Icon name="chevron-left" size={20} />
            <span className="ps-header__back-text">Progetti</span>
          </a>
        </header>
        <main className="ps-main">
          <EmptyState
            icon="alert"
            title={notFound ? 'Progetto non trovato' : notImplemented ? 'Questa parte di Studio non è ancora attiva' : 'Non riesco a caricare il progetto'}
            actions={
              <>
                {!notFound && (
                  <Button variant="primary" icon="refresh" onClick={() => tree.refetch()}>
                    Riprova
                  </Button>
                )}
                <Button variant="secondary" onClick={() => navigateTo({ project: null, step: null, node: null })}>
                  Tutti i progetti
                </Button>
              </>
            }
          >
            {errorMessage(error)}
            {notImplemented && !route.demo && (
              <>
                {' '}
                Puoi intanto <a href="?demo=1">provare la demo</a>.
              </>
            )}
          </EmptyState>
        </main>
      </div>
    );
  }
  return <ProjectLoaded route={route} tree={tree.data} refreshError={tree.isError ? tree.error : null} />;
}

function homeHref(route: Route): string {
  return route.demo ? '?demo=1' : '?';
}

function goHome(event: ReactMouseEvent) {
  event.preventDefault();
  navigateTo({ project: null, step: null, node: null });
}

function ProjectLoaded({ route, tree, refreshError }: { route: Route; tree: TreeProjection; refreshError: unknown }) {
  const api = useApi();
  const toast = useToast();
  const index = useMemo(() => indexTree(tree), [tree]);
  const step: Step = route.step ?? suggestedStep(index);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const [highlight, setHighlight] = useState<{ id: string; nonce: number } | null>(null);
  const [ask, setAsk] = useState<AskInit | null>(null);
  const [mapOpen, setMapOpen] = useState(false);
  const prevTree = useRef<TreeProjection | null>(null);

  // Land on a concrete step so back/forward stay meaningful.
  useEffect(() => {
    if (!route.step) navigateTo({ step }, { replace: true });
  }, [route.step, step]);

  useEffect(() => {
    document.title = `${tree.project_title} · Pausio Studio${api.mode === 'demo' ? ' (demo)' : ''}`;
  }, [tree.project_title, api.mode]);

  const goToStep = useCallback((target: Step, highlightId?: string) => {
    navigateTo({ step: target, node: null });
    if (highlightId) setHighlight({ id: highlightId, nonce: Date.now() });
  }, []);

  // Live updates: new proposals from the Director, exports that finished.
  useEffect(() => {
    const prev = prevTree.current;
    prevTree.current = tree;
    if (!prev || prev.tree_version === tree.tree_version) return;
    const arrived = newNodes(prev, tree).filter((n) => n.origin !== 'author');
    if (arrived.length > 0) {
      setFresh((old) => {
        const next = new Set(old);
        for (const n of arrived) next.add(n.node_id);
        return next;
      });
      const first = arrived[0];
      toast.show({
        id: 'new-proposals',
        message: `${arrived.length === 1 ? '1 nuova proposta' : `${arrived.length} nuove proposte`} dall'AI Director`,
        tone: 'accent',
        action: { label: 'Mostra', onAction: () => goToStep(first.stage, first.node_id) },
      });
    }
    for (const final of tree.finals) {
      const before = prev.finals.find((f) => f.leaf_node_id === final.leaf_node_id);
      if (final.export.status === 'ready' && before && before.export.status !== 'ready') {
        toast.show({
          message: `Pronto da scaricare: ${final.title}`,
          tone: 'keep',
          action: { label: 'Vai a Esporta', onAction: () => goToStep('export') },
        });
      } else if (
        final.export.started_by === 'director' &&
        (final.export.status === 'queued' || final.export.status === 'running') &&
        before &&
        before.export.status !== 'queued' &&
        before.export.status !== 'running'
      ) {
        toast.show({ message: `Il Director ha avviato l'export di «${final.title}».` });
      }
    }
  }, [tree, toast, goToStep]);

  const markSeen = useCallback((ids: string[]) => {
    setFresh((old) => {
      if (!ids.some((id) => old.has(id))) return old;
      const next = new Set(old);
      for (const id of ids) next.delete(id);
      return next;
    });
  }, []);

  const openNode = useCallback((node: NodeLight | string) => {
    navigateTo({ node: typeof node === 'string' ? node : node.node_id }, { sheet: true });
  }, []);

  const clearHighlight = useCallback(() => setHighlight(null), []);
  const askDirector = useCallback((init: AskInit) => setAsk(init), []);
  const openMap = useCallback(() => setMapOpen(true), []);

  // [ and ] change step (never while typing or inside a dialog).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (isTypingTarget(event.target) || isAnyModalOpen()) return;
      if (event.key === ']') {
        const next = nextStep(step);
        if (next) {
          event.preventDefault();
          goToStep(next);
        }
      } else if (event.key === '[') {
        const prev = prevStep(step);
        if (prev) {
          event.preventDefault();
          goToStep(prev);
        }
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [step, goToStep]);

  const value: ProjectContextValue = useMemo(
    () => ({
      session: tree.session,
      tree,
      index,
      fresh,
      markSeen,
      highlight,
      clearHighlight,
      openNode,
      goToStep,
      askDirector,
      openMap,
    }),
    [tree, index, fresh, markSeen, highlight, clearHighlight, openNode, goToStep, askDirector, openMap],
  );

  const stepItems = useMemo(() => buildStepItems(index), [index]);

  return (
    <ProjectContext.Provider value={value}>
      <div className="ps-shell">
        <ProjectHeader tree={tree} index={index} route={route} onOpenMap={openMap} />
        <div className="ps-stepbar">
          <Stepper
            items={stepItems}
            current={step}
            onSelect={(key) => goToStep(key as Step)}
            extra={
              <Button variant="ghost" icon="map" onClick={openMap}>
                Mappa
              </Button>
            }
            compactExtraItems={[{ key: 'map', label: 'Mappa del progetto', icon: 'map', onSelect: openMap }]}
          />
        </div>
        {refreshError !== null && (
          <div className="ps-offline">
            <StatusBanner tone="warning" title="Aggiornamento non riuscito">
              {errorMessage(refreshError)} Mostro l&apos;ultima versione salvata; riprovo da solo.
            </StatusBanner>
          </div>
        )}
        <main id="main" className="ps-main" aria-label={STEP_LABEL[step]}>
          {step === 'takes' && <TakesStep />}
          {(STAGES as readonly string[]).includes(step) && <StageBoard key={step} stage={step as (typeof STAGES)[number]} />}
          {step === 'export' && <ExportStep />}
        </main>
      </div>
      <ProposalDetail nodeId={route.node} onClose={closeNode} />
      <AskDirectorDialog init={ask} onClose={() => setAsk(null)} />
      <TreeMap open={mapOpen} onClose={() => setMapOpen(false)} />
    </ProjectContext.Provider>
  );
}

function buildStepItems(index: TreeIndex): StepperItem[] {
  const tree = index.tree;
  return STEP_ORDER.map((step) => {
    if (step === 'takes') {
      const ready = tree.takes.filter((t) => t.prepared.transcript && !t.error).length;
      const preparing = tree.takes.some((t) => t.preparing);
      return {
        key: step,
        label: STEP_LABEL[step],
        count: tree.takes.length,
        state: tree.takes.length === 0 ? 'attention' : preparing ? 'waiting' : 'done',
        stateLabel:
          tree.takes.length === 0 ? 'aggiungi i video' : preparing ? 'preparazione in corso' : `${ready} di ${formatCount(tree.takes.length, 'video pronto', 'video pronti')}`,
      };
    }
    if (step === 'export') {
      const rows = finalRows(index);
      const states = rows.map(finalState);
      const toConfirm = states.filter((s) => s === 'ready_to_confirm' || s === 'reconfirm').length;
      const exported = states.filter((s) => s === 'exported').length;
      return {
        key: step,
        label: STEP_LABEL[step],
        count: rows.length,
        state: toConfirm > 0 ? 'attention' : rows.length > 0 && exported === rows.length ? 'done' : 'empty',
        stateLabel:
          rows.length === 0
            ? 'nessun video finale'
            : toConfirm > 0
              ? `${toConfirm} da confermare`
              : `${exported} di ${formatCount(rows.length, 'video esportato', 'video esportati')}`,
      };
    }
    const summary = stageSummary(index, step);
    const stateLabel =
      summary.state === 'attention'
        ? `tocca a te: ${summary.toChoose} da valutare`
        : summary.state === 'waiting'
          ? 'tocca al Director'
          : summary.state === 'done'
            ? keptPhrase(step, summary.kept)
            : 'ancora vuoto';
    return { key: step, label: STEP_LABEL[step], count: summary.kept, state: summary.state, stateLabel };
  });
}

function SaveState() {
  const saving = useIsMutating();
  return (
    <span className={['ps-save', saving ? 'is-saving' : ''].join(' ')} role="status">
      <span className="ps-save__dot" aria-hidden="true" />
      <span className="ps-save__text">{saving ? 'Salvataggio…' : 'Salvato'}</span>
    </span>
  );
}

function ProjectHeader({ tree, index, route, onOpenMap }: { tree: TreeProjection; index: TreeIndex; route: Route; onOpenMap: () => void }) {
  const api = useApi();
  const toast = useToast();
  const demo = api.demo;
  const items: MenuItem[] = [
    { key: 'brief', icon: 'info', label: 'Brief del progetto', description: 'A chi parli, cosa deve capire, durata', onSelect: () => navigateTo({ step: 'takes', node: null }) },
    { key: 'map', icon: 'map', label: 'Mappa del progetto', onSelect: onOpenMap },
    { key: 'home', icon: 'chevron-left', label: 'Tutti i progetti', onSelect: () => navigateTo({ project: null, step: null, node: null }) },
  ];
  if (demo) {
    const connected = demo.isDirectorConnected(tree.session);
    items.push(
      {
        key: 'demo-export',
        icon: 'download',
        label: 'Demo: il Director esporta i confermati',
        description: 'Simula l’export avviato dal Director (decisione 7).',
        onSelect: async () => {
          const count = await demo.directorExport(tree.session);
          toast.show({ message: count ? `Demo: il Director ha avviato ${formatCount(count, 'export', 'export')}.` : 'Demo: nessun video confermato da esportare.' });
        },
      },
      {
        key: 'demo-connect',
        icon: connected ? 'close' : 'check',
        label: connected ? 'Demo: scollega il Director' : 'Demo: ricollega il Director',
        description: 'Per vedere lo stato «non collegato».',
        onSelect: () => demo.setDirectorConnected(tree.session, !connected),
      },
      {
        key: 'demo-reset',
        icon: 'restore',
        label: 'Demo: ricomincia da capo',
        onSelect: () => {
          demo.reset();
          navigateTo({ project: null, step: null, node: null });
        },
      },
    );
  }
  return (
    <header className="ps-header">
      <a className="ps-header__back" href={homeHref(route)} onClick={goHome} aria-label="Tutti i progetti">
        <Icon name="chevron-left" size={20} />
      </a>
      <div className="ps-header__title">
        <span className="ps-header__brand" aria-hidden="true">
          Pausio
        </span>
        <div className="ps-header__name">
          <h1 className="ps-header__project" title={tree.project_title}>
            {tree.project_title}
          </h1>
          <span className="ps-header__sub">
            {api.mode === 'demo' && <Badge tone="info">Demo</Badge>}
            <SaveState />
          </span>
        </div>
      </div>
      <div className="ps-header__tools">
        <QueueIndicator tree={tree} index={index} />
        <DirectorPill tree={tree} />
        <Menu
          label="Menu del progetto"
          items={items}
          trigger={(props) => (
            <button {...props} type="button" className="ps-iconbtn ps-iconbtn--ghost" aria-label="Menu del progetto" title="Menu del progetto">
              <Icon name="dots" size={20} />
            </button>
          )}
        />
      </div>
    </header>
  );
}
