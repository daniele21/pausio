// «Chiedi al Director» (plan §3.3): Pausio cannot write in the chat, so the
// request is stored in Pausio (the Director reads it over MCP) and the ready
// chat message is copied to the clipboard at the same time.
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { PARENT_STAGE, type DirectorRequest } from '../../api/v3';
import { errorMessage, useCreateRequest } from '../../app/actions';
import { useProject, type AskInit } from '../../app/project';
import { Dialog } from '../../design/overlays';
import { Button, StatusBanner } from '../../design/primitives';
import { useToast } from '../../design/toast';
import { NOTE_MAX, QUICK_NOTES, STAGE_NOUNS, STEP_LABEL } from '../../domain/copy';
import { groupsForStage, pathLabel } from '../../domain/tree';
import './director.css';

export function AskDirectorDialog({ init, onClose }: { init: AskInit | null; onClose: () => void }) {
  const open = init !== null;
  return open ? <AskDirectorForm init={init} onClose={onClose} /> : null;
}

function AskDirectorForm({ init, onClose }: { init: AskInit; onClose: () => void }) {
  const { session, index, tree } = useProject();
  const toast = useToast();
  const mutation = useCreateRequest(session);
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const noteId = useId();
  const targetId = useId();
  const from = init.fromNodeId ? index.byId.get(init.fromNodeId) : undefined;
  const [kind, setKind] = useState<'proposals' | 'variant'>(init.kind);
  const [target, setTarget] = useState<string>(init.targetId ?? '');
  const [note, setNote] = useState('');
  const [manualCopy, setManualCopy] = useState<DirectorRequest | null>(null);

  const stage = init.stage;
  const parentStage = PARENT_STAGE[stage];
  const groupTargets = useMemo(
    () => (parentStage ? groupsForStage(index, stage).map((g) => g.parent).filter((p): p is NonNullable<typeof p> => p !== null) : []),
    [index, stage, parentStage],
  );

  useEffect(() => {
    if (from) {
      if (kind === 'variant') setTarget(from.node_id);
      else setTarget(from.parent_id ?? '');
    }
  }, [kind, from]);

  const targetNode = target ? index.byId.get(target) ?? null : null;
  const showTargetPicker = !from && init.targetId === null && stage !== 'story' && groupTargets.length > 0;
  const forLabel =
    kind === 'variant' && from
      ? pathLabel(index, from)
      : targetNode
        ? pathLabel(index, targetNode)
        : stage === 'story'
          ? 'tutto il progetto'
          : `tutti i percorsi di ${STEP_LABEL[stage]}`;

  const toggleQuick = (chip: string) => {
    setNote((current) => {
      const parts = current
        .split(/[,.;]\s*/)
        .map((p) => p.trim())
        .filter(Boolean);
      const has = parts.some((p) => p.toLowerCase() === chip.toLowerCase());
      const nextParts = has ? parts.filter((p) => p.toLowerCase() !== chip.toLowerCase()) : [...parts, chip];
      return nextParts.join(', ').slice(0, NOTE_MAX);
    });
    noteRef.current?.focus();
  };

  const submit = () => {
    mutation.mutate(
      { stage, targetId: kind === 'variant' ? from?.node_id ?? null : target || null, kind, note: note.trim() },
      {
        onSuccess: ({ request, copied }) => {
          if (copied) {
            toast.show({
              message: 'Richiesta inviata. Messaggio copiato: incollalo nella chat del Director.',
              tone: 'keep',
            });
            onClose();
          } else {
            setManualCopy(request);
          }
        },
      },
    );
  };

  if (manualCopy) {
    return (
      <Dialog
        open
        onClose={onClose}
        title="Richiesta inviata"
        footer={
          <Button variant="primary" onClick={onClose}>
            Fatto
          </Button>
        }
      >
        <p>Il browser non ha permesso la copia automatica. Seleziona il messaggio e incollalo nella chat del Director:</p>
        <textarea className="ps-field__input ps-ask__manual" readOnly value={manualCopy.chat_message} rows={5} onFocus={(e) => e.currentTarget.select()} />
      </Dialog>
    );
  }

  const nouns = STAGE_NOUNS[stage];
  return (
    <Dialog
      open
      onClose={onClose}
      title="Chiedi al Director"
      initialFocusRef={noteRef}
      description={
        <span>
          La richiesta resta in Pausio e il Director la legge dalla chat. Copio anche il messaggio da incollare.
          {!tree.director.active && <strong> Il Director ora non è collegato: la troverà quando si collega.</strong>}
        </span>
      }
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Annulla
          </Button>
          <Button variant="primary" icon="chat" onClick={submit} busy={mutation.isPending}>
            Invia richiesta
          </Button>
        </>
      }
    >
      {showTargetPicker ? (
        <div className="ps-field">
          <label className="ps-field__label" htmlFor={targetId}>
            Per
          </label>
          <select id={targetId} className="ps-field__input" value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">Tutti i percorsi di {STEP_LABEL[stage]}</option>
            {groupTargets.map((p) => (
              <option key={p.node_id} value={p.node_id}>
                {pathLabel(index, p)}
              </option>
            ))}
          </select>
        </div>
      ) : (
        <p className="ps-ask__for">
          <span className="ps-muted">Per:</span> <strong>{forLabel}</strong>
        </p>
      )}

      {from && (
        <fieldset className="ps-ask__kinds">
          <legend className="ps-field__label">Cosa chiedi</legend>
          <label className="ps-radio">
            <input type="radio" name="ask-kind" checked={kind === 'proposals'} onChange={() => setKind('proposals')} />
            <span>
              Nuove {nouns.proposals}
              <span className="ps-radio__hint">
                {from.parent_id ? `accanto a quelle per «${pathLabel(index, index.byId.get(from.parent_id) ?? from)}»` : 'per tutto il progetto'}
              </span>
            </span>
          </label>
          <label className="ps-radio">
            <input type="radio" name="ask-kind" checked={kind === 'variant'} onChange={() => setKind('variant')} />
            <span>
              Una nuova versione di «{from.title}»
              <span className="ps-radio__hint">parte da questa proposta e la cambia come indichi</span>
            </span>
          </label>
        </fieldset>
      )}

      <div className="ps-field">
        <label className="ps-field__label" htmlFor={noteId}>
          Indicazioni <span className="ps-muted">(facoltative)</span>
        </label>
        <textarea
          ref={noteRef}
          id={noteId}
          className="ps-field__input"
          rows={3}
          maxLength={NOTE_MAX}
          value={note}
          placeholder="Es. più contrasto sui numeri, niente zoom"
          onChange={(e) => setNote(e.target.value)}
        />
        <div className="ps-ask__chips" role="group" aria-label="Suggerimenti rapidi">
          <span className="ps-muted">Suggerimenti rapidi:</span>
          {QUICK_NOTES.map((chip) => {
            const active = note.toLowerCase().includes(chip.toLowerCase());
            return (
              <button key={chip} type="button" className={['ps-quick', active ? 'is-on' : ''].join(' ')} aria-pressed={active} onClick={() => toggleQuick(chip)}>
                {chip}
              </button>
            );
          })}
        </div>
      </div>

      {mutation.isError && (
        <StatusBanner tone="danger" title="Richiesta non inviata">
          {errorMessage(mutation.error)}
        </StatusBanner>
      )}
    </Dialog>
  );
}
