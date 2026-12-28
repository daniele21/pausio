// One generic board for Storie, Tagli, Grafica and Suono (plan §3.3/§3.4):
// the step question, groups by kept parent path, cards (recommended first),
// «Scartate (n)» collapsed, «Tocca a te / Tocca al Director», waiting states,
// and one sticky CTA «Continua alla … (n) →».
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { PARENT_STAGE, type NodeLight, type Stage } from '../../api/v3';
import { existingNoSound, useTreeActions } from '../../app/actions';
import { useDirectorGrant } from '../../app/directorGrant';
import { useProject } from '../../app/project';
import { Icon } from '../../design/icons';
import { isAnyModalOpen } from '../../design/overlays';
import { Badge, Button, EmptyState, StatusBanner, StickyActionBar } from '../../design/primitives';
import { CONTINUE_TO, DIRECTOR_ACTIVATE, NO_SOUND_ACTION, NONE_KEPT, STAGE_NOUNS, STEP_LABEL, STEP_QUESTION, keptPhrase, stageCount } from '../../domain/copy';
import { formatCount, relativeTime } from '../../domain/format';
import { groupTurn, groupsForStage, nextStep, pathLabel, stageSummary, type StageGroup } from '../../domain/tree';
import { CopyChatButton, CopyInstructionsButton, presenceText } from '../director/DirectorStatus';
import { DiscardedRow, ProposalCard } from './ProposalCard';
import './board.css';

export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
}

function groupKey(group: StageGroup): string {
  return group.parent ? group.parent.node_id : 'root';
}

export function StageBoard({ stage }: { stage: Stage }) {
  const project = useProject();
  const { tree, index, session, fresh, highlight, clearHighlight, openNode, goToStep, askDirector } = project;
  const actions = useTreeActions(session);
  const director = useDirectorGrant(tree);
  const groups = useMemo(() => groupsForStage(index, stage), [index, stage]);
  const summary = useMemo(() => stageSummary(index, stage), [index, stage]);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [openDiscarded, setOpenDiscarded] = useState<Set<string>>(new Set());
  const [flash, setFlash] = useState<string | null>(null);
  const boardRef = useRef<HTMLDivElement>(null);
  const parentStage = PARENT_STAGE[stage];
  const next = nextStep(stage);
  const nouns = STAGE_NOUNS[stage];

  // Highlight requested from the Mappa or a «Mostra» toast.
  useEffect(() => {
    if (!highlight) return;
    const group = groups.find((g) => g.active.some((n) => n.node_id === highlight.id) || g.discarded.some((n) => n.node_id === highlight.id));
    if (!group) {
      clearHighlight();
      openNode(highlight.id);
      return;
    }
    const key = groupKey(group);
    setCollapsed((prev) => {
      if (!prev.has(key)) return prev;
      const nextSet = new Set(prev);
      nextSet.delete(key);
      return nextSet;
    });
    if (group.discarded.some((n) => n.node_id === highlight.id)) setOpenDiscarded((prev) => new Set(prev).add(key));
    setFlash(highlight.id);
    clearHighlight();
  }, [highlight, groups, clearHighlight, openNode]);

  useEffect(() => {
    if (!flash) return;
    const el = boardRef.current?.querySelector<HTMLElement>(`[data-card-id="${CSS.escape(flash)}"], [data-discarded-id="${CSS.escape(flash)}"]`);
    if (el) {
      el.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
      (el.matches('[data-card-id]') ? el : el.querySelector<HTMLElement>('button'))?.focus({ preventScroll: true });
    }
    const timer = window.setTimeout(() => setFlash(null), 2600);
    return () => window.clearTimeout(timer);
  }, [flash]);

  const nodeById = useCallback((id: string) => index.byId.get(id), [index]);

  // Keyboard: J/K move between cards, Space keeps, Enter opens (plan §3.4).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (isTypingTarget(event.target) || isAnyModalOpen()) return;
      const board = boardRef.current;
      if (!board) return;
      const cards = Array.from(board.querySelectorAll<HTMLElement>('[data-card-id]'));
      const active = document.activeElement as HTMLElement | null;
      const currentCard = active?.closest<HTMLElement>('[data-card-id]') ?? null;
      const key = event.key.toLowerCase();
      if (key === 'j' || key === 'k') {
        if (cards.length === 0) return;
        event.preventDefault();
        const i = currentCard ? cards.indexOf(currentCard) : -1;
        const target = key === 'j' ? cards[Math.min(cards.length - 1, i + 1)] : cards[Math.max(0, i < 0 ? 0 : i - 1)];
        target.focus();
        target.scrollIntoView?.({ block: 'nearest' });
        return;
      }
      if (!currentCard || active !== currentCard) return;
      const node = nodeById(currentCard.dataset.cardId ?? '');
      if (!node) return;
      if (event.key === ' ' || event.key === 'Spacebar') {
        event.preventDefault();
        actions.toggleKeep(node);
      } else if (event.key === 'Enter') {
        event.preventDefault();
        openNode(node);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [actions, nodeById, openNode]);

  const toggleGroup = (key: string) =>
    setCollapsed((prev) => {
      const nextSet = new Set(prev);
      if (nextSet.has(key)) nextSet.delete(key);
      else nextSet.add(key);
      return nextSet;
    });

  const waitingGroups = groups.filter((g) => g.active.length === 0 && g.openRequests.length > 0);
  const stageRequests = tree.requests.filter((r) => r.status === 'open' && r.stage === stage);
  const latestRequest = [...stageRequests].sort((a, b) => b.created_at - a.created_at)[0];
  const noParents = parentStage !== null && groups.length === 0;
  const noStories = stage === 'story' && groups[0]?.active.length === 0 && groups[0]?.discarded.length === 0;
  const staleStories = stage === 'story' ? groups[0]?.active.filter((n) => n.stale.brief).length ?? 0 : 0;
  const directorOff = !tree.director.active;
  const parentNouns = parentStage ? STAGE_NOUNS[parentStage] : null;

  const ctaCount = summary.kept;
  const parentsWithKept = groups.filter((g) => g.kept.length > 0).length;
  const barSummary =
    ctaCount === 0
      ? 'Porta avanti almeno una proposta per continuare.'
      : parentNouns && groups.length > 0
        ? `${keptPhrase(stage, ctaCount)} da ${parentsWithKept} ${parentsWithKept === 1 ? parentNouns.one : parentNouns.many}`
        : keptPhrase(stage, ctaCount);

  return (
    <div className="ps-board" ref={boardRef}>
      <div className="ps-board__content">
        <header className="ps-stagehead">
          <div className="ps-stagehead__text">
            <p className="ps-stagehead__eyebrow">{STEP_LABEL[stage]}</p>
            <h1 className="ps-stagehead__title">{STEP_QUESTION[stage]}</h1>
            <TurnLine stage={stage} toChoose={summary.toChoose} toEvaluate={summary.toEvaluate} waiting={stageRequests.length} kept={summary.kept} />
          </div>
          {!noParents && (
            <Button variant="secondary" icon="chat" onClick={() => askDirector({ stage, targetId: null, kind: 'proposals' })}>
              Chiedi al Director…
            </Button>
          )}
        </header>

        {directorOff && (stageRequests.length > 0 || noStories) && (
          <StatusBanner
            tone="warning"
            title={director.available ? "L'AI Director non è attivo in questo progetto" : "L'AI Director non è collegato"}
            actions={
              <>
                {director.available && (
                  <Button variant="primary" size="sm" icon="check" onClick={director.grant} busy={director.granting} disabled={!director.canGrant}>
                    {DIRECTOR_ACTIVATE}
                  </Button>
                )}
                <CopyInstructionsButton title={tree.project_title} size="sm" />
              </>
            }
          >
            Le richieste restano salvate qui: il Director le trova quando lo attivi e si collega dalla chat.
          </StatusBanner>
        )}

        {!directorOff && waitingGroups.length > 0 && latestRequest && (
          <StatusBanner
            tone="info"
            icon="hourglass"
            title={
              stage === 'story'
                ? 'Tocca al Director: deve proporre le storie'
                : `Tocca al Director: ${formatCount(waitingGroups.length, parentNouns?.one ?? '', parentNouns?.many ?? '')} ${waitingGroups.length === 1 ? 'aspetta' : 'aspettano'} ${nouns.proposals}`
            }
            actions={
              <>
                <CopyChatButton requests={stageRequests} size="sm" />
                <Button
                  variant="ghost"
                  size="sm"
                  icon="plus"
                  onClick={() =>
                    askDirector({ stage, targetId: waitingGroups[0].parent?.node_id ?? null, kind: 'proposals' })
                  }
                >
                  Aggiungi indicazioni
                </Button>
              </>
            }
          >
            Richiesta inviata {relativeTime(latestRequest.created_at)} · Director {presenceText(tree)}
          </StatusBanner>
        )}

        {staleStories > 0 && (
          <StatusBanner tone="neutral" title={`${stageCount('story', staleStories)} create con un brief precedente`}>
            Restano valide. Se il brief è cambiato molto, chiedi al Director nuove storie.
          </StatusBanner>
        )}

        {noParents && parentStage && (
          <EmptyState
            icon="arrow-right"
            title={NONE_KEPT[parentStage]}
            actions={
              <Button variant="primary" onClick={() => goToStep(parentStage)}>
                Vai a {STEP_LABEL[parentStage]}
              </Button>
            }
          >
            Qui arrivano {nouns.proposals} per ogni {STAGE_NOUNS[parentStage].one} che porti avanti in {STEP_LABEL[parentStage]}.
          </EmptyState>
        )}

        {noStories && tree.takes.length === 0 && (
          <EmptyState
            icon="film"
            title="Prima il girato"
            actions={
              <Button variant="primary" onClick={() => goToStep('takes')}>
                Vai al Girato
              </Button>
            }
          >
            Il Director propone le storie leggendo i video e il brief. Aggiungi il girato per iniziare.
          </EmptyState>
        )}

        {noStories && tree.takes.length > 0 && stageRequests.length === 0 && (
          <EmptyState
            icon="spark"
            title="Ancora nessuna storia"
            actions={
              <>
                <Button variant="primary" icon="chat" onClick={() => askDirector({ stage: 'story', targetId: null, kind: 'proposals' })}>
                  Chiedi le storie al Director…
                </Button>
                {!directorOff && <CopyInstructionsButton title={tree.project_title} />}
              </>
            }
          >
            Le storie le propone l&apos;AI Director dal girato e dal brief. Pausio le misura e le conserva; tu scegli.
          </EmptyState>
        )}

        {!noParents && !(noStories && stageRequests.length === 0) && (
          <div className="ps-groups">
            {groups.map((group) => (
              <ProposalGroup
                key={groupKey(group)}
                group={group}
                stage={stage}
                showHeader={stage !== 'story'}
                collapsed={collapsed.has(groupKey(group))}
                onToggle={() => toggleGroup(groupKey(group))}
                discardedOpen={openDiscarded.has(groupKey(group))}
                onDiscardedToggle={(open) =>
                  setOpenDiscarded((prev) => {
                    const nextSet = new Set(prev);
                    if (open) nextSet.add(groupKey(group));
                    else nextSet.delete(groupKey(group));
                    return nextSet;
                  })
                }
                fresh={fresh}
                flash={flash}
                pending={actions.statusPending}
                onOpen={(n) => openNode(n)}
                onToggleKeep={(n) => actions.toggleKeep(n)}
                onDiscard={(n) => actions.setStatus(n, 'discarded')}
                onRestore={(n) => actions.setStatus(n, 'proposed')}
                onAsk={() => askDirector({ stage, targetId: group.parent?.node_id ?? null, kind: 'proposals' })}
                quickAction={
                  stage === 'sound' && group.parent && group.kept.length === 0 ? (
                    <NoSoundAction
                      busy={actions.exportWithoutSoundPending && actions.exportWithoutSoundTarget === group.parent.node_id}
                      disabled={actions.statusPending}
                      reuse={Boolean(existingNoSound(group.active))}
                      onClick={() => group.parent && actions.exportWithoutSound(group.parent)}
                    />
                  ) : null
                }
              />
            ))}
          </div>
        )}
      </div>

      {next && (
        <StickyActionBar label="Prossimo passo" summary={<span className="ps-num">{barSummary}</span>}>
          <Button variant="primary" size="lg" iconAfter="arrow-right" disabled={ctaCount === 0} onClick={() => goToStep(next)}>
            {CONTINUE_TO[next]}
            {ctaCount > 0 ? ` (${ctaCount})` : ''}
          </Button>
        </StickyActionBar>
      )}
    </div>
  );
}

function TurnLine({ stage, toChoose, toEvaluate, waiting, kept }: { stage: Stage; toChoose: number; toEvaluate: number; waiting: number; kept: number }) {
  if (toChoose > 0) {
    return (
      <p className="ps-turn ps-turn--author">
        <span className="ps-turn__dot" aria-hidden="true" />
        Tocca a te: {formatCount(toChoose, 'proposta da valutare', 'proposte da valutare')}
      </p>
    );
  }
  if (waiting > 0 && kept === 0) {
    return (
      <p className="ps-turn ps-turn--director">
        <Icon name="hourglass" size={15} />
        Tocca al Director: {formatCount(waiting, 'richiesta aperta', 'richieste aperte')}
      </p>
    );
  }
  if (kept > 0) {
    const extra = toEvaluate > 0 ? ` · ${formatCount(toEvaluate, 'altra proposta da vedere', 'altre proposte da vedere')}` : '';
    const asked = waiting > 0 ? ` · ${formatCount(waiting, 'richiesta al Director', 'richieste al Director')}` : '';
    return (
      <p className="ps-turn ps-turn--done">
        <Icon name="check" size={15} />
        {keptPhrase(stage, kept)}
        <span className="ps-turn__extra">
          {extra}
          {asked}
        </span>
      </p>
    );
  }
  return null;
}

function ProposalGroup({
  group,
  stage,
  showHeader,
  collapsed,
  onToggle,
  discardedOpen,
  onDiscardedToggle,
  fresh,
  flash,
  pending,
  onOpen,
  onToggleKeep,
  onDiscard,
  onRestore,
  onAsk,
  quickAction,
}: {
  quickAction?: ReactNode;
  group: StageGroup;
  stage: Stage;
  showHeader: boolean;
  collapsed: boolean;
  onToggle: () => void;
  discardedOpen: boolean;
  onDiscardedToggle: (open: boolean) => void;
  fresh: ReadonlySet<string>;
  flash: string | null;
  pending: boolean;
  onOpen: (node: NodeLight) => void;
  onToggleKeep: (node: NodeLight) => void;
  onDiscard: (node: NodeLight) => void;
  onRestore: (node: NodeLight) => void;
  onAsk: () => void;
}) {
  const { index, tree } = useProject();
  const directorOn = tree.director.active;
  const turn = groupTurn(group);
  const label = group.parent ? pathLabel(index, group.parent) : 'Storie';
  const story = group.parent ? index.byId.get(pathRootId(index, group.parent)) : undefined;
  const bodyId = `group-${group.parent?.node_id ?? 'root'}`;
  const toEvaluate = group.active.filter((n) => n.status === 'proposed').length;
  const request = group.openRequests[0];

  return (
    <section className={['ps-group', collapsed ? 'is-collapsed' : ''].join(' ')} aria-label={label}>
      {showHeader && (
        <header className="ps-group__header">
          <button type="button" className="ps-group__toggle" aria-expanded={!collapsed} aria-controls={bodyId} onClick={onToggle}>
            <Icon name="chevron-down" size={18} className="ps-group__chevron" />
            <span className="ps-group__heading">
              <span className="ps-group__path">{label}</span>
              {story && <span className="ps-group__story">«{story.title}»</span>}
            </span>
          </button>
          <div className="ps-group__meta">
            <TurnBadge turn={turn} kept={group.kept.length} toEvaluate={toEvaluate} stage={stage} />
            <span className="ps-group__count ps-num">{formatCount(group.active.length, 'proposta', 'proposte')}</span>
          </div>
        </header>
      )}
      <div id={bodyId} className="ps-group__body" hidden={collapsed}>
        {group.active.length === 0 ? (
          <div className="ps-group__waiting">
            {request ? (
              <>
                <span className="ps-group__waiting-text">
                  <Icon name="hourglass" size={16} />
                  {directorOn ? 'In attesa del Director' : 'Director non collegato'} · richiesta inviata {relativeTime(request.created_at)}
                  {request.note ? ` · «${request.note}»` : ''}
                </span>
                <CopyChatButton requests={[request]} size="sm" variant="ghost" />
              </>
            ) : (
              <>
                <span className="ps-group__waiting-text">Nessuna proposta per questo percorso.</span>
                <Button size="sm" variant="ghost" icon="chat" onClick={onAsk}>
                  Chiedi al Director…
                </Button>
              </>
            )}
          </div>
        ) : (
          <>
            <div className="ps-cards">
              {group.active.map((node) => (
                <ProposalCard
                  key={node.node_id}
                  node={node}
                  fresh={fresh.has(node.node_id)}
                  highlighted={flash === node.node_id}
                  pending={pending}
                  onOpen={() => onOpen(node)}
                  onToggleKeep={() => onToggleKeep(node)}
                  onDiscard={() => onDiscard(node)}
                />
              ))}
            </div>
            {request && (
              <p className="ps-group__more">
                <Icon name="hourglass" size={15} />
                {directorOn
                  ? `Hai chiesto altre proposte ${relativeTime(request.created_at)}: tocca al Director`
                  : `Hai chiesto altre proposte ${relativeTime(request.created_at)}: il Director le vedrà quando si collega`}
              </p>
            )}
          </>
        )}
        {quickAction && <div className="ps-group__quick">{quickAction}</div>}
        {group.discarded.length > 0 && (
          <div className="ps-group__discarded">
            <button
              type="button"
              className="ps-group__discarded-toggle"
              aria-expanded={discardedOpen}
              onClick={() => onDiscardedToggle(!discardedOpen)}
            >
              <Icon name="chevron-right" size={16} className="ps-group__discarded-chevron" />
              Scartate ({group.discarded.length})
            </button>
            {discardedOpen && (
              <ul className="ps-discarded-list">
                {group.discarded.map((node) => (
                  <DiscardedRow key={node.node_id} node={node} pending={pending} onOpen={() => onOpen(node)} onRestore={() => onRestore(node)} />
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

function pathRootId(index: ReturnType<typeof useProject>['index'], node: NodeLight): string {
  let current: NodeLight | undefined = node;
  while (current && current.parent_id) current = index.byId.get(current.parent_id);
  return current?.node_id ?? node.node_id;
}

function TurnBadge({ turn, kept, toEvaluate, stage }: { turn: ReturnType<typeof groupTurn>; kept: number; toEvaluate: number; stage: Stage }) {
  if (turn === 'author') return <Badge tone="accent">Tocca a te</Badge>;
  if (turn === 'director')
    return (
      <Badge tone="info" icon="hourglass">
        Tocca al Director
      </Badge>
    );
  if (turn === 'done')
    return (
      <Badge tone="keep" icon="check">
        {keptPhrase(stage, kept)}
        {toEvaluate > 0 ? ` · ${toEvaluate} da vedere` : ''}
      </Badge>
    );
  return <Badge>Nessuna proposta</Badge>;
}

/** Suono, per look group: the author's shortcut to a final video with the original voice only. */
function NoSoundAction({ busy, disabled, reuse, onClick }: { busy: boolean; disabled: boolean; reuse: boolean; onClick: () => void }) {
  return (
    <>
      <Button size="sm" variant="secondary" icon="download" busy={busy} disabled={disabled} onClick={onClick}>
        {NO_SOUND_ACTION}
      </Button>
      <span className="ps-group__quick-hint">
        {reuse ? 'Porta avanti la tua proposta «Senza suoni aggiunti».' : 'Solo la voce originale: niente sottofondo né effetti.'}
      </span>
    </>
  );
}
