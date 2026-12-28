// TextCutEditor (Storie and Tagli): transcript-first editing. The author
// selects words or pauses (mouse, keyboard or the time strip), then stages one
// edit: «Taglia» → cut_range on the exact word clock, «Velocità» → speed,
// «Ripristina» on a removed piece → restore_cut. Boundaries are always word
// or clip edges; clips without verified word timing cannot be cut.
import { useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react';
import { useNodeDetail } from '../api/queries';
import type { ClipRef, CutRef, DeriveEdit, NodeLight, NodeSection, WordRef } from '../api/v3';
import { errorMessage } from '../app/actions';
import { useProject } from '../app/project';
import { Button, Segmented, Skeleton, StatusBanner } from '../design/primitives';
import { formatDelta, formatDuration, formatSeconds, formatTimecode } from '../domain/format';
import type { SeekRequest } from '../media/Player9x16';
import type { CreatedDerived } from './deriveFlow';
import { EditorFrame } from './EditorFrame';
import { EditorPlayer } from './EditorPlayer';
import {
  UNALIGNED_MESSAGE,
  buildTokens,
  canCut,
  clipSpeed,
  cutEdit,
  describeSelection,
  estimate,
  speedEdit,
  stripWindow,
  tokensInRange,
  tokensText,
  type Selection,
  type Token,
} from './textCutModel';

export const TEXT_SECTIONS: NodeSection[] = ['text', 'words', 'clips', 'cuts', 'evidence'];
const SPEEDS = [50, 75, 100, 125, 150, 200] as const;

interface Pending {
  edit: DeriveEdit;
  kind: 'cut' | 'speed' | 'restore';
  keys: Set<string>;
  text: string;
  durationMs: number;
}

export function TextCutEditor({ node, onClose, onCreated }: { node: NodeLight; onClose: () => void; onCreated: (created: CreatedDerived) => void }) {
  const { session } = useProject();
  const detail = useNodeDetail(session, node.node_id, TEXT_SECTIONS);
  const body = detail.data ? (
    <TextCutBody node={node} clips={detail.data.sections.clips ?? []} words={detail.data.sections.words ?? []} cuts={detail.data.sections.cuts ?? []} evidence={detail.data.sections.evidence} onClose={onClose} onCreated={onCreated} />
  ) : null;
  if (body) return body;
  return (
    <EditorFrame node={node} edit={null} dirty={false} hint="Carico il testo…" preview={null} footerSummary={null} defaultTitle={node.title} onClose={onClose} onCreated={onCreated}>
      {detail.isError ? (
        <StatusBanner
          tone="danger"
          title="Testo non disponibile"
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

function alignedTakes(clips: ClipRef[], words: WordRef[], evidence: Record<string, unknown> | undefined): Record<string, boolean> {
  const out: Record<string, boolean> = {};
  const rows = Array.isArray(evidence?.takes) ? (evidence?.takes as { asset_id?: unknown; transcript?: unknown }[]) : [];
  for (const row of rows) if (typeof row.asset_id === 'string') out[row.asset_id] = row.transcript === true;
  for (const clip of clips) if (out[clip.asset_id] === undefined) out[clip.asset_id] = words.some((w) => w.asset_id === clip.asset_id);
  return out;
}

function TextCutBody({
  node,
  clips,
  words,
  cuts,
  evidence,
  onClose,
  onCreated,
}: {
  node: NodeLight;
  clips: ClipRef[];
  words: WordRef[];
  cuts: CutRef[];
  evidence: Record<string, unknown> | undefined;
  onClose: () => void;
  onCreated: (created: CreatedDerived) => void;
}) {
  const { tree } = useProject();
  const aligned = useMemo(() => alignedTakes(clips, words, evidence), [clips, words, evidence]);
  const tokens = useMemo(() => buildTokens(clips, words, cuts, aligned), [clips, words, cuts, aligned]);
  const [active, setActive] = useState<number | null>(null);
  const [anchor, setAnchor] = useState<number | null>(null);
  const [focus, setFocus] = useState<number | null>(null);
  const [speedOpen, setSpeedOpen] = useState(false);
  const [speedPct, setSpeedPct] = useState(150);
  const [muted, setMuted] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [seek, setSeek] = useState<SeekRequest | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const idBase = `tok-${node.node_id}`;

  const selection = useMemo(() => describeSelection(tokens, clips, anchor, focus), [tokens, clips, anchor, focus]);
  const selectedKeys = useMemo(() => {
    if (anchor === null || focus === null) return new Set<string>();
    const lo = Math.min(anchor, focus);
    const hi = Math.max(anchor, focus);
    return new Set(tokens.slice(lo, hi + 1).map((t) => t.key));
  }, [tokens, anchor, focus]);
  const takeLabel = (assetId: string) => tree.takes.find((t) => t.asset_id === assetId)?.label ?? 'Take';
  const anyUnaligned = tokens.some((t) => t.kind === 'unaligned');

  const select = (index: number, extend: boolean) => {
    setActive(index);
    if (extend && anchor !== null) setFocus(index);
    else {
      setAnchor(index);
      setFocus(index);
    }
    setSpeedOpen(false);
  };

  const stage = (kind: Pending['kind']) => {
    let edit: DeriveEdit | null = null;
    let text = '';
    let keys = new Set<string>();
    let durationMs = 0;
    if (kind === 'restore' && selection.kind === 'restore' && selection.token.cut) {
      edit = { kind: 'restore_cut', cut_id: selection.token.cut.cut_id };
      text = selection.token.text;
      keys = new Set([selection.token.key]);
      durationMs = selection.token.endMs - selection.token.startMs;
    } else if (selection.kind === 'range') {
      if (kind === 'cut' && !canCut(selection, clips).ok) return;
      if (kind === 'speed' && speedPct === clipSpeed(clips, selection.clip) && !muted) return;
      edit = kind === 'cut' ? cutEdit(selection) : speedEdit(selection, speedPct, muted);
      text = tokensText(selection.tokens);
      keys = new Set(selection.tokens.map((t) => t.key));
      durationMs = selection.endMs - selection.startMs;
    }
    if (!edit) return;
    setPending({ edit, kind, keys, text, durationMs });
    setSpeedOpen(false);
  };

  const onKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (tokens.length === 0) return;
    const current = active ?? -1;
    const move = (next: number) => {
      event.preventDefault();
      const clamped = Math.max(0, Math.min(tokens.length - 1, next));
      setActive(clamped);
      if (event.shiftKey) {
        if (anchor === null) setAnchor(current < 0 ? clamped : current);
        setFocus(clamped);
      } else {
        setAnchor(clamped);
        setFocus(clamped);
      }
      document.getElementById(`${idBase}-${clamped}`)?.scrollIntoView?.({ block: 'nearest' });
    };
    switch (event.key) {
      case 'ArrowRight':
      case 'ArrowDown':
        move(current + 1);
        break;
      case 'ArrowLeft':
      case 'ArrowUp':
        move(current < 0 ? 0 : current - 1);
        break;
      case 'Home':
        move(0);
        break;
      case 'End':
        move(tokens.length - 1);
        break;
      case ' ':
        event.preventDefault();
        if (current >= 0) select(current, event.shiftKey);
        else move(0);
        break;
      case 'Delete':
      case 'Backspace':
        event.preventDefault();
        stage('cut');
        break;
      case 'Enter':
        if (selection.kind === 'restore') {
          event.preventDefault();
          stage('restore');
        }
        break;
      default:
    }
  };

  const est = pending ? estimate(clips, pending.edit, cuts) : null;
  const afterMs = est ? Math.max(0, node.metrics.duration_ms + est.deltaMs) : node.metrics.duration_ms;
  const cutBlocked = selection.kind === 'range' ? canCut(selection, clips) : null;
  const defaultTitle = `${node.title} · ${pending?.kind === 'restore' ? 'ripristino' : pending?.kind === 'speed' ? `velocità ${String(speedOfPending(pending) / 100).replace('.', ',')}x` : 'taglio'}`;

  const preview = pending ? (
    <ul className="ps-change">
      <li>
        <span className="ps-change__label">{pending.kind === 'cut' ? 'Togli' : pending.kind === 'restore' ? 'Rimetti' : 'Velocità'}</span>
        <span className="ps-change__value">
          {pending.kind === 'speed' ? `${String(speedOfPending(pending) / 100).replace('.', ',')}×${mutedOfPending(pending) ? ' · audio muto' : ''} su ` : ''}
          {pending.text ? (
            <span className={['ps-change__quote', pending.kind === 'cut' ? 'ps-change__removed' : ''].join(' ')}>«{pending.text}»</span>
          ) : (
            `una pausa di ${formatSeconds(pending.durationMs)}`
          )}
        </span>
      </li>
      <li>
        <span className="ps-change__label">Durata</span>
        <span className="ps-change__value ps-num">
          {formatDuration(node.metrics.duration_ms)} → {formatDuration(afterMs)} {est ? `(${formatDelta(est.deltaMs)})` : ''}
        </span>
      </li>
      {est && est.joinsDelta !== 0 && (
        <li>
          <span className="ps-change__label">Raccordi</span>
          <span className="ps-change__value ps-num">
            {est.joinsDelta > 0 ? `+${est.joinsDelta} da ascoltare` : `${est.joinsDelta} (frasi riunite)`}
          </span>
        </li>
      )}
      <li>
        <Button size="sm" variant="ghost" icon="undo" onClick={() => setPending(null)}>
          Annulla questa modifica
        </Button>
      </li>
    </ul>
  ) : null;

  const footerSummary = pending
    ? `${pending.kind === 'cut' ? 'Taglio' : pending.kind === 'restore' ? 'Ripristino' : 'Velocità'} · ${formatDuration(node.metrics.duration_ms)} → ${formatDuration(afterMs)}${est && est.joinsDelta > 0 ? ` · +${est.joinsDelta} raccordo` : ''}`
    : null;

  let clipCounter = -1;
  return (
    <EditorFrame
      node={node}
      edit={pending?.edit ?? null}
      dirty={pending !== null}
      hint={
        <>
          Seleziona nel testo le parole o le pause da cambiare, poi scegli <strong>Taglia</strong>, <strong>Velocità</strong> o, su un pezzo già tolto, <strong>Ripristina</strong>.
          Ogni nuova proposta contiene una modifica.
        </>
      }
      preview={preview}
      footerSummary={footerSummary}
      defaultTitle={defaultTitle}
      aside={<EditorPlayer node={node} seek={seek} />}
      onClose={onClose}
      onCreated={onCreated}
    >
      <section className="ps-editor__section" aria-labelledby={`${idBase}-h`}>
        <h3 id={`${idBase}-h`} className="ps-editor__heading">
          Testo {node.stage === 'cut' ? 'del taglio' : 'della storia'}
        </h3>
        <p className="ps-editor__lead">
          Le parole hanno i tempi reali della trascrizione: i tagli cadono sempre tra una parola e l&apos;altra. I pezzi barrati sono già tolti da questa proposta.
        </p>
        <p className="ps-editor__keys" id={`${idBase}-keys`}>
          <kbd>←</kbd> <kbd>→</kbd> sposta · <kbd>Maiusc</kbd>+<kbd>←</kbd>/<kbd>→</kbd> estende · <kbd>Canc</kbd> taglia · <kbd>Invio</kbd> ripristina un pezzo tolto
        </p>
        {anyUnaligned && (
          <StatusBanner tone="warning" title="Alcune frasi non hanno parole allineate">
            Senza i tempi delle parole Pausio non sa dove finisce una parola: lì il taglio non è consentito. Puoi cambiare la velocità dell&apos;intera frase o chiedere al Director.
          </StatusBanner>
        )}
        {tokens.length === 0 ? (
          <p className="ps-muted">Questa proposta non ha frasi da modificare.</p>
        ) : (
          <div
            ref={listRef}
            className="ps-transcript"
            role="listbox"
            aria-multiselectable="true"
            aria-label="Testo: parole e pause"
            aria-describedby={`${idBase}-keys`}
            aria-activedescendant={active !== null ? `${idBase}-${active}` : undefined}
            tabIndex={0}
            onKeyDown={onKeyDown}
          >
            {tokens.map((token, i) => {
              const header = token.clip >= 0 && token.clip !== clipCounter ? token.clip : null;
              if (header !== null) clipCounter = token.clip;
              const pendingClass = pending?.keys.has(token.key) ? `is-pending-${pending.kind}` : '';
              return (
                <span key={token.key}>
                  {header !== null && (
                    <span className="ps-transcript__clip ps-num" aria-hidden="true">
                      Frase {header + 1} · {formatTimecode(clips[header].output_start_ms)}
                    </span>
                  )}
                  <span
                    id={`${idBase}-${i}`}
                    role="option"
                    aria-selected={selectedKeys.has(token.key)}
                    aria-label={tokenLabel(token, takeLabel)}
                    className={['ps-tok', `ps-tok--${token.kind}`, selectedKeys.has(token.key) ? 'is-selected' : '', active === i ? 'is-active' : '', pendingClass].join(' ')}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={(event) => {
                      select(i, event.shiftKey);
                      listRef.current?.focus({ preventScroll: true });
                    }}
                  >
                    {tokenText(token)}
                  </span>{' '}
                </span>
              );
            })}
          </div>
        )}
      </section>

      <SelectionBar
        selection={selection}
        clips={clips}
        cutCheck={cutBlocked}
        speedOpen={speedOpen}
        speedPct={speedPct}
        muted={muted}
        pending={pending}
        takeLabel={takeLabel}
        onCut={() => stage('cut')}
        onRestore={() => stage('restore')}
        onOpenSpeed={() => {
          if (selection.kind === 'range') {
            const current = clipSpeed(clips, selection.clip);
            setSpeedPct(current === 100 ? 150 : 100);
          }
          setMuted(false);
          setSpeedOpen(true);
        }}
        onSpeed={setSpeedPct}
        onMuted={setMuted}
        onApplySpeed={() => stage('speed')}
        onListen={(ms) => setSeek({ ms, nonce: Date.now() })}
        canListen={node.preview.status === 'ready'}
      />

      {selection.kind === 'range' && (
        <TimeStrip
          clip={clips[selection.clip]}
          clipIndex={selection.clip}
          tokens={tokens}
          selection={selection}
          pending={pending}
          takeLabel={takeLabel(selection.assetId)}
          onSelect={(lo, hi) => {
            setAnchor(lo);
            setFocus(hi);
            setActive(hi);
          }}
        />
      )}
    </EditorFrame>
  );
}

function speedOfPending(pending: Pending | null): number {
  return pending && pending.edit.kind === 'speed' ? pending.edit.speed_pct : 100;
}

function mutedOfPending(pending: Pending): boolean {
  return pending.edit.kind === 'speed' && pending.edit.muted === true;
}

function tokenText(token: Token): string {
  switch (token.kind) {
    case 'word':
      return token.text;
    case 'pause':
      return `pausa ${formatSeconds(token.endMs - token.startMs)}`;
    case 'cut':
      return token.text || `pausa tolta ${formatSeconds(token.endMs - token.startMs)}`;
    case 'unaligned':
      return `parole non allineate · ${formatSeconds(token.endMs - token.startMs)}`;
  }
}

function tokenLabel(token: Token, takeLabel: (assetId: string) => string): string {
  const where = `${takeLabel(token.assetId)} ${formatTimecode(token.startMs)}`;
  switch (token.kind) {
    case 'word':
      return `${token.text}, ${where}`;
    case 'pause':
      return `Pausa di ${formatSeconds(token.endMs - token.startMs)}, ${where}`;
    case 'cut':
      return `Già tolto: ${token.text || `pausa di ${formatSeconds(token.endMs - token.startMs)}`}, ${where}`;
    case 'unaligned':
      return `Frase senza parole allineate, ${formatSeconds(token.endMs - token.startMs)}, ${where}`;
  }
}

function SelectionBar({
  selection,
  clips,
  cutCheck,
  speedOpen,
  speedPct,
  muted,
  pending,
  takeLabel,
  onCut,
  onRestore,
  onOpenSpeed,
  onSpeed,
  onMuted,
  onApplySpeed,
  onListen,
  canListen,
}: {
  selection: Selection;
  clips: ClipRef[];
  cutCheck: ReturnType<typeof canCut> | null;
  speedOpen: boolean;
  speedPct: number;
  muted: boolean;
  pending: Pending | null;
  takeLabel: (assetId: string) => string;
  onCut: () => void;
  onRestore: () => void;
  onOpenSpeed: () => void;
  onSpeed: (pct: number) => void;
  onMuted: (muted: boolean) => void;
  onApplySpeed: () => void;
  onListen: (ms: number) => void;
  canListen: boolean;
}) {
  const samePending = Boolean(
    pending && (selection.kind === 'restore' ? pending.keys.has(selection.token.key) && pending.keys.size === 1 : selection.kind === 'range' && selection.tokens.every((t) => pending.keys.has(t.key)) && selection.tokens.length === pending.keys.size),
  );
  const replaceNote =
    pending && !samePending ? (
      <p className="ps-editor__hint" role="note">
        Una nuova proposta contiene una modifica: scegliendo un&apos;azione qui sostituisci quella in sospeso.
      </p>
    ) : null;
  if (selection.kind === 'none') return null;
  if (selection.kind === 'invalid') {
    return (
      <div className="ps-selbar" role="status">
        <p className="ps-selbar__what">{selection.reason}</p>
      </div>
    );
  }
  if (selection.kind === 'restore') {
    const token = selection.token;
    const restorable = token.cut?.restorable !== false;
    return (
      <div className="ps-selbar" role="region" aria-label="Pezzo tolto selezionato">
        <p className="ps-selbar__what">
          Tolto da questa proposta: {token.text ? <strong>«{token.text}»</strong> : <>una pausa</>} · <span className="ps-num">{formatSeconds(token.endMs - token.startMs)}</span>
          <span className="ps-muted ps-num">
            {' '}
            · {takeLabel(token.assetId)} {formatTimecode(token.startMs)}–{formatTimecode(token.endMs)}
          </span>
        </p>
        <div className="ps-selbar__actions">
          <Button variant="secondary" icon="restore" onClick={onRestore} disabled={!restorable}>
            Ripristina
          </Button>
          {!restorable && <span className="ps-muted">Questo pezzo non si può rimettere.</span>}
        </div>
        {replaceNote}
      </div>
    );
  }
  const seconds = formatSeconds(selection.endMs - selection.startMs);
  const text = tokensText(selection.tokens);
  const current = clipSpeed(clips, selection.clip);
  return (
    <div className="ps-selbar" role="region" aria-label="Selezione">
      <p className="ps-selbar__what">
        Selezione: {text ? <strong>«{text}»</strong> : selection.unaligned ? <>frase senza parole allineate</> : <>una pausa</>} · <span className="ps-num">{seconds}</span>
        <span className="ps-muted ps-num">
          {' '}
          · {takeLabel(selection.assetId)} {formatTimecode(selection.startMs)}–{formatTimecode(selection.endMs)}
          {current !== 100 ? ` · ora ${String(current / 100).replace('.', ',')}×` : ''}
        </span>
      </p>
      <div className="ps-selbar__actions">
        <Button variant="secondary" onClick={onCut} disabled={!cutCheck?.ok}>
          Taglia
        </Button>
        <Button variant="secondary" onClick={onOpenSpeed} aria-expanded={speedOpen}>
          Velocità…
        </Button>
        <Button variant="ghost" icon="play" onClick={() => onListen(selection.outputMs)} disabled={!canListen} title={canListen ? undefined : 'Serve l’anteprima della proposta'}>
          Ascolta
        </Button>
      </div>
      {cutCheck && !cutCheck.ok && (
        <p className={cutCheck.reason === UNALIGNED_MESSAGE ? 'ps-editor__hint ps-unaligned' : 'ps-editor__hint'} role="note">
          {cutCheck.reason}
        </p>
      )}
      {replaceNote}
      {speedOpen && (
        <div className="ps-selbar__speed">
          <Segmented
            label="Velocità della selezione"
            value={String(speedPct)}
            options={SPEEDS.map((pct) => ({ value: String(pct), label: `${String(pct / 100).replace('.', ',')}×` }))}
            onChange={(value) => onSpeed(Number(value))}
          />
          <label className="ps-check">
            <input type="checkbox" checked={muted} onChange={(event) => onMuted(event.target.checked)} />
            Audio muto
          </label>
          <Button variant="secondary" onClick={onApplySpeed} disabled={speedPct === current && !muted}>
            Applica
          </Button>
        </div>
      )}
    </div>
  );
}

function TimeStrip({
  clip,
  clipIndex,
  tokens,
  selection,
  pending,
  takeLabel,
  onSelect,
}: {
  clip: ClipRef;
  clipIndex: number;
  tokens: Token[];
  selection: Extract<Selection, { kind: 'range' }>;
  pending: Pending | null;
  takeLabel: string;
  onSelect: (lo: number, hi: number) => void;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const drag = useRef<{ from: number; window: { startMs: number; endMs: number } } | null>(null);
  const [frozen, setFrozen] = useState<{ startMs: number; endMs: number } | null>(null);
  const view = frozen ?? stripWindow(clip, selection);
  const span = Math.max(1, view.endMs - view.startMs);
  const pct = (ms: number) => `${((Math.max(view.startMs, Math.min(view.endMs, ms)) - view.startMs) / span) * 100}%`;
  const width = (a: number, b: number) => `${((Math.min(view.endMs, b) - Math.max(view.startMs, a)) / span) * 100}%`;
  const words = tokens.filter((t) => t.clip === clipIndex && t.kind === 'word' && t.endMs > view.startMs && t.startMs < view.endMs);
  const pendingRange = pending && pending.edit.kind !== 'restore_cut' && pending.edit.kind !== 'caption_text' && 'start_ms' in pending.edit && pending.edit.asset_id === clip.asset_id ? pending.edit : null;

  const timeAt = (clientX: number, win: { startMs: number; endMs: number }) => {
    const rect = trackRef.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return win.startMs;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return win.startMs + ratio * (win.endMs - win.startMs);
  };
  const apply = (a: number, b: number) => {
    const range = tokensInRange(tokens, clipIndex, a, b);
    if (range) onSelect(range[0], range[1]);
  };
  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    const win = view;
    drag.current = { from: timeAt(event.clientX, win), window: win };
    setFrozen(win);
    event.currentTarget.setPointerCapture?.(event.pointerId);
    apply(drag.current.from, drag.current.from);
  };
  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    apply(drag.current.from, timeAt(event.clientX, drag.current.window));
  };
  const end = () => {
    drag.current = null;
    setFrozen(null);
  };

  return (
    <div className="ps-strip">
      <p className="ps-visually-hidden">
        Striscia del tempo di {takeLabel} da {formatTimecode(view.startMs)} a {formatTimecode(view.endMs)}: barre = parole, spazi = pause. Trascina per selezionare; i bordi si agganciano alle parole.
      </p>
      <div ref={trackRef} className="ps-strip__track" aria-hidden="true" onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={end} onPointerCancel={end}>
        {words.map((w) => (
          <span key={w.key} className="ps-strip__word" style={{ left: pct(w.startMs), width: width(w.startMs, w.endMs) }} title={w.text} />
        ))}
        {pendingRange && pendingRange.end_ms > view.startMs && pendingRange.start_ms < view.endMs && (
          <span className="ps-strip__pending" style={{ left: pct(pendingRange.start_ms), width: width(pendingRange.start_ms, pendingRange.end_ms) }} />
        )}
        <span className="ps-strip__sel" style={{ left: pct(selection.startMs), width: width(selection.startMs, selection.endMs) }} />
      </div>
      <div className="ps-strip__scale ps-num" aria-hidden="true">
        <span>
          {takeLabel} · {formatTimecode(view.startMs)}
        </span>
        <span>{formatTimecode(view.endMs)}</span>
      </div>
    </div>
  );
}
