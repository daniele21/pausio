// LookEditor (Grafica): «Sottotitoli» (correct cue text → caption_text, only
// when the proposal has explicit cues), «Stile» (brand/style profile → brand)
// and «Elementi» (remove graphic/scene commands → commands replace). Adding
// elements is the Director's job: «Chiedi al Director un elemento…» opens the
// request dialog. One kind of change per new proposal.
import { useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useNodeDetail } from '../api/queries';
import type { DeriveEdit, NodeDetail, NodeLight, NodeSection } from '../api/v3';
import { errorMessage } from '../app/actions';
import { useProject } from '../app/project';
import { Button, Skeleton, StatusBanner } from '../design/primitives';
import { formatSeconds, formatTimecode } from '../domain/format';
import type { SeekRequest } from '../media/Player9x16';
import type { CreatedDerived } from './deriveFlow';
import { EditorFrame } from './EditorFrame';
import { EditorPlayer } from './EditorPlayer';
import { STYLE_CATALOG, captionCues, captionEdit, captionTextError, lookCommands, lookElements, withoutElements, type Cue } from './lookModel';

export const LOOK_SECTIONS: NodeSection[] = ['beats', 'metrics'];

type Tab = 'captions' | 'style' | 'elements';
const TAB_LABEL: Record<Tab, string> = { captions: 'Sottotitoli', style: 'Stile', elements: 'Elementi' };
const TABS: Tab[] = ['captions', 'style', 'elements'];

export function LookEditor({ node, onClose, onCreated }: { node: NodeLight; onClose: () => void; onCreated: (created: CreatedDerived) => void }) {
  const { session } = useProject();
  const detail = useNodeDetail(session, node.node_id, LOOK_SECTIONS);
  if (detail.data) return <LookBody node={node} detail={detail.data} onClose={onClose} onCreated={onCreated} />;
  return (
    <EditorFrame node={node} edit={null} dirty={false} hint="Carico la grafica…" preview={null} footerSummary={null} defaultTitle={node.title} onClose={onClose} onCreated={onCreated}>
      {detail.isError ? (
        <StatusBanner
          tone="danger"
          title="Grafica non disponibile"
          actions={
            <Button size="sm" variant="secondary" icon="refresh" onClick={() => detail.refetch()}>
              Riprova
            </Button>
          }
        >
          {errorMessage(detail.error)}
        </StatusBanner>
      ) : (
        <Skeleton lines={6} />
      )}
    </EditorFrame>
  );
}

function LookBody({ node, detail, onClose, onCreated }: { node: NodeLight; detail: NodeDetail; onClose: () => void; onCreated: (created: CreatedDerived) => void }) {
  const { tree, askDirector } = useProject();
  const commands = useMemo(() => lookCommands(detail.payload), [detail.payload]);
  const cues = useMemo(() => captionCues(commands), [commands]);
  const elements = useMemo(() => lookElements(commands), [commands]);
  const currentStyle = typeof detail.payload.style_profile === 'string' ? detail.payload.style_profile : '';
  const [tab, setTab] = useState<Tab>(cues && cues.length > 0 ? 'captions' : elements.length > 0 ? 'elements' : 'style');
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [style, setStyle] = useState<string | null>(null);
  const [removed, setRemoved] = useState<Set<string>>(new Set());
  const [seek, setSeek] = useState<SeekRequest | null>(null);
  const tabRefs = useRef<Record<Tab, HTMLButtonElement | null>>({ captions: null, style: null, elements: null });

  const caption = useMemo(() => (cues ? captionEdit(cues, drafts) : { edit: null, error: null, changed: 0 }), [cues, drafts]);
  const changedIn: Record<Tab, boolean> = {
    captions: Object.keys(drafts).length > 0 && (caption.changed > 0 || caption.error !== null),
    style: style !== null && style !== currentStyle,
    elements: removed.size > 0,
  };
  const editingTab = TABS.find((t) => changedIn[t]) ?? null;

  let edit: DeriveEdit | null = null;
  let blocked: string | null = null;
  if (editingTab === 'captions') {
    edit = caption.edit;
    blocked = caption.error;
  } else if (editingTab === 'style' && style) {
    edit = { kind: 'brand', style_profile: style };
  } else if (editingTab === 'elements') {
    edit = { kind: 'commands', mode: 'replace', commands: withoutElements(commands, removed) };
  }

  const resetTab = (target: Tab) => {
    if (target === 'captions') setDrafts({});
    if (target === 'style') setStyle(null);
    if (target === 'elements') setRemoved(new Set());
  };

  const styleLabel = (id: string) => STYLE_CATALOG.find((s) => s.id === id)?.label ?? (id ? `Profilo «${id}»` : 'nessuno');
  const takeLabel = (assetId: string) => tree.takes.find((t) => t.asset_id === assetId)?.label ?? 'Take';

  const onTabKey = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    const index = TABS.indexOf(tab);
    let next: Tab | null = null;
    if (event.key === 'ArrowRight') next = TABS[(index + 1) % TABS.length];
    if (event.key === 'ArrowLeft') next = TABS[(index + TABS.length - 1) % TABS.length];
    if (event.key === 'Home') next = TABS[0];
    if (event.key === 'End') next = TABS[TABS.length - 1];
    if (!next) return;
    event.preventDefault();
    setTab(next);
    tabRefs.current[next]?.focus();
  };

  const lockedBy = editingTab && editingTab !== tab ? editingTab : null;
  const lockBanner = lockedBy ? (
    <StatusBanner
      tone="info"
      title={`Hai già una modifica in «${TAB_LABEL[lockedBy]}»`}
      actions={
        <Button size="sm" variant="secondary" onClick={() => resetTab(lockedBy)}>
          Annulla la modifica in «{TAB_LABEL[lockedBy]}»
        </Button>
      }
    >
      Una nuova proposta contiene un solo tipo di modifica. Crea prima questa proposta, poi modifica quella nuova.
    </StatusBanner>
  ) : null;

  const changedCues = cues ? cues.filter((c) => drafts[c.index] !== undefined && drafts[c.index].trim() !== c.text.trim()) : [];
  const removedElements = elements.filter((e) => removed.has(e.key));
  const preview =
    editingTab === 'captions' ? (
      <ul className="ps-change">
        {changedCues.slice(0, 4).map((cue) => (
          <li key={cue.index}>
            <span className="ps-change__label ps-num">Sottotitolo {cue.index + 1}</span>
            <span className="ps-change__value">
              <span className="ps-change__removed">«{cue.text}»</span> → «{drafts[cue.index].trim()}»
            </span>
          </li>
        ))}
        {changedCues.length > 4 && <li className="ps-muted">e altri {changedCues.length - 4}</li>}
        <li className="ps-muted">I tempi delle parole restano quelli della trascrizione.</li>
      </ul>
    ) : editingTab === 'style' && style ? (
      <ul className="ps-change">
        <li>
          <span className="ps-change__label">Stile</span>
          <span className="ps-change__value">
            {styleLabel(currentStyle)} → {styleLabel(style)}
          </span>
        </li>
        <li className="ps-muted">Testi dei sottotitoli, elementi e chiusura restano; cambia la presentazione.</li>
      </ul>
    ) : editingTab === 'elements' ? (
      <ul className="ps-change">
        {removedElements.map((element) => (
          <li key={element.key}>
            <span className="ps-change__label">Togli</span>
            <span className="ps-change__value">
              {element.kind} · {element.title}
            </span>
          </li>
        ))}
        <li>
          <span className="ps-change__label">Elementi</span>
          <span className="ps-change__value ps-num">
            {elements.length} → {elements.length - removedElements.length}
          </span>
        </li>
      </ul>
    ) : null;

  const footerSummary =
    editingTab === 'captions'
      ? `${caption.changed} ${caption.changed === 1 ? 'sottotitolo corretto' : 'sottotitoli corretti'}`
      : editingTab === 'style' && style
        ? `Stile: ${styleLabel(style)}`
        : editingTab === 'elements'
          ? `${removedElements.length} ${removedElements.length === 1 ? 'elemento tolto' : 'elementi tolti'}`
          : null;
  const defaultTitle = `${node.title} · ${editingTab === 'style' && style ? styleLabel(style) : editingTab === 'captions' && caption.edit?.kind === 'caption_text' ? 'sottotitoli' : 'comandi'}`;

  return (
    <EditorFrame
      node={node}
      edit={edit}
      blocked={blocked}
      dirty={editingTab !== null}
      hint="Correggi un sottotitolo, scegli un altro stile o togli un elemento grafico. Ogni nuova proposta contiene un tipo di modifica."
      preview={preview}
      footerSummary={footerSummary}
      defaultTitle={defaultTitle}
      aside={<EditorPlayer node={node} seek={seek} />}
      onClose={onClose}
      onCreated={onCreated}
    >
      <div className="ps-tabs" role="tablist" aria-label="Cosa modifichi" onKeyDown={onTabKey}>
        {TABS.map((t) => (
          <button
            key={t}
            ref={(el) => {
              tabRefs.current[t] = el;
            }}
            type="button"
            role="tab"
            id={`look-tab-${t}`}
            aria-selected={tab === t}
            aria-controls={`look-panel-${t}`}
            tabIndex={tab === t ? 0 : -1}
            onClick={() => setTab(t)}
          >
            {TAB_LABEL[t]}
            {changedIn[t] && (
              <>
                <span className="ps-tabs__dot" aria-hidden="true" />
                <span className="ps-visually-hidden"> (modificato)</span>
              </>
            )}
          </button>
        ))}
      </div>

      <div className="ps-tabpanel" role="tabpanel" id={`look-panel-${tab}`} aria-labelledby={`look-tab-${tab}`} tabIndex={0}>
        {lockBanner}
        {tab === 'captions' && (
          <CaptionsPanel
            cues={cues}
            drafts={drafts}
            disabled={lockedBy !== null}
            takeLabel={takeLabel}
            onDraft={(index, text) =>
              setDrafts((prev) => {
                const next = { ...prev, [index]: text };
                const cue = cues?.find((c) => c.index === index);
                if (cue && text === cue.text) delete next[index];
                return next;
              })
            }
            onAsk={() => askDirector({ stage: 'look', targetId: node.node_id, kind: 'variant', fromNodeId: node.node_id })}
          />
        )}
        {tab === 'style' && (
          <fieldset className="ps-styles" disabled={lockedBy !== null}>
            <legend className="ps-editor__lead">
              Lo stile decide carattere, colori e animazione di sottotitoli e schede. Stile attuale: <strong>{styleLabel(currentStyle)}</strong>.
            </legend>
            {STYLE_CATALOG.map((option) => (
              <label key={option.id} className="ps-style">
                <input
                  type="radio"
                  name={`style-${node.node_id}`}
                  value={option.id}
                  aria-label={`${option.label}${option.id === currentStyle ? ' (attuale)' : ''}`}
                  aria-describedby={`style-${node.node_id}-${option.id}`}
                  checked={(style ?? currentStyle) === option.id}
                  onChange={() => setStyle(option.id === currentStyle ? null : option.id)}
                />
                <span className="ps-style__text">
                  <span className="ps-style__label">
                    {option.label}
                    {option.id === currentStyle ? <span className="ps-muted"> · attuale</span> : null}
                  </span>
                  <span className="ps-style__desc" id={`style-${node.node_id}-${option.id}`}>
                    {option.description}
                  </span>
                  <span className="ps-style__swatch" aria-hidden="true">
                    {option.swatch.map((color) => (
                      <span key={color} style={{ background: color }} />
                    ))}
                  </span>
                </span>
              </label>
            ))}
          </fieldset>
        )}
        {tab === 'elements' && (
          <section className="ps-editor__section" aria-label="Elementi grafici">
            <p className="ps-editor__lead">
              Puoi togliere un elemento. Tempi e contenuti li decide il Director, legati a quello che dici: per aggiungerne o cambiarne uno, chiediglielo.
            </p>
            {elements.length === 0 ? (
              <p className="ps-muted">Questa grafica non ha elementi oltre ai sottotitoli.</p>
            ) : (
              <ul className="ps-items">
                {elements.map((element) => {
                  const isRemoved = removed.has(element.key);
                  return (
                    <li key={element.key} className={['ps-item', isRemoved ? 'is-removed' : ''].join(' ')}>
                      <span className="ps-item__time">
                        {element.outputMs !== null ? (
                          <button
                            type="button"
                            className="ps-linkbtn ps-num"
                            onClick={() => setSeek({ ms: element.outputMs ?? 0, nonce: Date.now() })}
                            disabled={node.preview.status !== 'ready'}
                            aria-label={`Guarda da ${formatTimecode(element.outputMs)}`}
                          >
                            {formatTimecode(element.outputMs)}
                          </button>
                        ) : element.anchored ? (
                          <span className="ps-muted">sul parlato</span>
                        ) : (
                          <span className="ps-muted">—</span>
                        )}
                      </span>
                      <span className="ps-item__body">
                        <span className="ps-item__title">{element.title}</span>
                        <span className="ps-item__sub">
                          {element.kind}
                          {element.durationMs ? ` · ${formatSeconds(element.durationMs)}` : ''}
                          {isRemoved ? ' · verrà tolto' : ''}
                        </span>
                      </span>
                      <span className="ps-item__actions">
                        <Button
                          size="sm"
                          variant={isRemoved ? 'secondary' : 'ghost'}
                          icon={isRemoved ? 'restore' : 'trash'}
                          disabled={lockedBy !== null}
                          aria-label={`${isRemoved ? 'Rimetti' : 'Togli'}: ${element.kind} ${element.title}`}
                          onClick={() =>
                            setRemoved((prev) => {
                              const next = new Set(prev);
                              if (next.has(element.key)) next.delete(element.key);
                              else next.add(element.key);
                              return next;
                            })
                          }
                        >
                          {isRemoved ? 'Rimetti' : 'Togli'}
                        </Button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
            <div>
              <Button variant="secondary" icon="chat" onClick={() => askDirector({ stage: 'look', targetId: node.node_id, kind: 'variant', fromNodeId: node.node_id })}>
                Chiedi al Director un elemento…
              </Button>
            </div>
          </section>
        )}
      </div>
    </EditorFrame>
  );
}

function CaptionsPanel({
  cues,
  drafts,
  disabled,
  takeLabel,
  onDraft,
  onAsk,
}: {
  cues: Cue[] | null;
  drafts: Record<number, string>;
  disabled: boolean;
  takeLabel: (assetId: string) => string;
  onDraft: (index: number, text: string) => void;
  onAsk: () => void;
}) {
  if (!cues || cues.length === 0) {
    return (
      <div className="ps-editor__section">
        <StatusBanner tone="info" title="Qui non ci sono testi da correggere">
          Questa grafica usa i sottotitoli generati dalla trascrizione al momento del render: la proposta non contiene il testo dei sottotitoli, quindi non c&apos;è nulla da correggere in
          Pausio. Se una parola è sbagliata, chiedi al Director una versione con i sottotitoli scritti.
        </StatusBanner>
        <div>
          <Button variant="secondary" icon="chat" onClick={onAsk}>
            Chiedi al Director…
          </Button>
        </div>
      </div>
    );
  }
  return (
    <section className="ps-editor__section" aria-label="Sottotitoli">
      <p className="ps-editor__lead">Correggi il testo come deve apparire. I tempi restano quelli delle parole pronunciate. Massimo 300 caratteri, su una riga.</p>
      <ol className="ps-cues">
        {cues.map((cue) => {
          const value = drafts[cue.index] ?? cue.text;
          const changed = drafts[cue.index] !== undefined && value.trim() !== cue.text.trim();
          const error = changed ? captionTextError(value) : null;
          const inputId = `cue-${cue.index}`;
          return (
            <li key={cue.index} className={['ps-cue', changed ? 'is-changed' : ''].join(' ')}>
              <span className="ps-cue__index ps-num" aria-hidden="true">
                {cue.index + 1}
              </span>
              <input
                id={inputId}
                aria-label={`Sottotitolo ${cue.index + 1}`}
                className="ps-input"
                value={value}
                disabled={disabled}
                maxLength={300}
                aria-invalid={error ? true : undefined}
                aria-describedby={`${inputId}-meta`}
                onChange={(event) => onDraft(cue.index, event.target.value)}
              />
              <Button size="sm" variant="ghost" icon="undo" disabled={!changed || disabled} onClick={() => onDraft(cue.index, cue.text)} aria-label={`Ripristina il sottotitolo ${cue.index + 1}`}>
                <span className="ps-visually-hidden">Ripristina</span>
              </Button>
              <span id={`${inputId}-meta`} className="ps-cue__meta ps-num">
                {error ? <span className="ps-field-error">{error} </span> : null}
                {takeLabel(cue.assetId)} · {formatTimecode(cue.startMs)}–{formatTimecode(cue.endMs)} (tempo del girato)
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
