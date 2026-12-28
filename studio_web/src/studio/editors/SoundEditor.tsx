// SoundEditor (Suono): the placed sounds on the output clock of the path,
// background music on/off/level, gain or removal per event. The result is one
// `commands replace` with the full audio command list. «Ascolta» seeks the
// single Player. Placing new sounds is the Director's job.
import { useMemo, useState } from 'react';
import { useNodeDetail } from '../api/queries';
import type { NodeDetail, NodeLight, NodeSection } from '../api/v3';
import { errorMessage } from '../app/actions';
import { useProject } from '../app/project';
import { Button, Skeleton, StatusBanner } from '../design/primitives';
import { formatDb, formatSeconds, formatTimecode } from '../domain/format';
import type { SeekRequest } from '../media/Player9x16';
import type { CreatedDerived } from './deriveFlow';
import { EditorFrame } from './EditorFrame';
import { EditorPlayer } from './EditorPlayer';
import { EMPTY_DRAFT, GAIN_MAX_DB, GAIN_MIN_DB, applySoundDraft, clampGain, sameCommands, soundCommands, soundRows, type SoundDraft, type SoundRow } from './soundModel';

export const SOUND_SECTIONS: NodeSection[] = ['events', 'metrics'];

const BUS_LABEL: Record<string, string> = { music: 'Sottofondo', sfx: 'Effetto', riser: 'Salita', voiceover: 'Voce aggiunta' };

/** True when the proposal has placed sounds the editor can change. */
export function hasEditableSound(payload: Record<string, unknown>): boolean {
  return soundRows(soundCommands(payload)).length > 0;
}

export function SoundEditor({ node, onClose, onCreated }: { node: NodeLight; onClose: () => void; onCreated: (created: CreatedDerived) => void }) {
  const { session } = useProject();
  const detail = useNodeDetail(session, node.node_id, SOUND_SECTIONS);
  if (detail.data) return <SoundBody node={node} detail={detail.data} onClose={onClose} onCreated={onCreated} />;
  return (
    <EditorFrame node={node} edit={null} dirty={false} hint="Carico i suoni…" preview={null} footerSummary={null} defaultTitle={node.title} onClose={onClose} onCreated={onCreated}>
      {detail.isError ? (
        <StatusBanner
          tone="danger"
          title="Suoni non disponibili"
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

function GainSlider({ label, value, onChange, disabled }: { label: string; value: number; onChange: (db: number) => void; disabled?: boolean }) {
  return (
    <label className="ps-range">
      <span>Volume</span>
      <input
        type="range"
        min={GAIN_MIN_DB}
        max={GAIN_MAX_DB}
        step={1}
        value={value}
        disabled={disabled}
        aria-label={label}
        aria-valuetext={formatDb(value)}
        onChange={(event) => onChange(clampGain(Number(event.target.value)))}
      />
      <span className="ps-range__value ps-num" aria-hidden="true">
        {formatDb(value)}
      </span>
    </label>
  );
}

function SoundBody({ node, detail, onClose, onCreated }: { node: NodeLight; detail: NodeDetail; onClose: () => void; onCreated: (created: CreatedDerived) => void }) {
  const { askDirector } = useProject();
  const commands = useMemo(() => soundCommands(detail.payload), [detail.payload]);
  const rows = useMemo(() => soundRows(commands), [commands]);
  const music = rows.filter((r) => r.music);
  const events = rows.filter((r) => !r.music);
  const settings = (detail.payload.settings ?? {}) as { music?: string | null };
  const [draft, setDraft] = useState<SoundDraft>(EMPTY_DRAFT);
  const [seek, setSeek] = useState<SeekRequest | null>(null);
  const canListen = node.preview.status === 'ready';
  const next = useMemo(() => applySoundDraft(commands, draft), [commands, draft]);
  const changed = !sameCommands(next, commands);
  const edit = changed ? ({ kind: 'commands', mode: 'replace', commands: next } as const) : null;
  const musicGain = draft.musicGainDb ?? music[0]?.gainDb ?? -20;
  const ask = () => askDirector({ stage: 'sound', targetId: node.node_id, kind: 'variant', fromNodeId: node.node_id });
  const listen = (ms: number) => setSeek({ ms, nonce: Date.now() });

  const setGain = (row: SoundRow, db: number) =>
    setDraft((prev) => {
      const gains = { ...prev.gains };
      if (db === row.gainDb) delete gains[row.id];
      else gains[row.id] = db;
      return { ...prev, gains };
    });
  const toggleRemoved = (row: SoundRow) =>
    setDraft((prev) => {
      const removed = new Set(prev.removed);
      if (removed.has(row.id)) removed.delete(row.id);
      else removed.add(row.id);
      return { ...prev, removed };
    });

  const changes: string[] = [];
  if (music.length > 0 && !draft.musicOn) changes.push('Sottofondo: tolto');
  else if (music.length > 0 && draft.musicGainDb !== null && draft.musicGainDb !== music[0].gainDb) changes.push(`Sottofondo: ${formatDb(music[0].gainDb)} → ${formatDb(draft.musicGainDb)}`);
  for (const row of events) {
    if (draft.removed.has(row.id)) changes.push(`Togli: ${BUS_LABEL[row.bus] ?? row.bus} a ${formatTimecode(row.startMs)}`);
    else if (draft.gains[row.id] !== undefined) changes.push(`${BUS_LABEL[row.bus] ?? row.bus} a ${formatTimecode(row.startMs)}: ${formatDb(row.gainDb)} → ${formatDb(draft.gains[row.id])}`);
  }
  const preview = edit ? (
    <ul className="ps-change">
      {changes.map((line) => (
        <li key={line}>
          <span className="ps-change__value">{line}</span>
        </li>
      ))}
      <li className="ps-muted">La voce originale non cambia. Ascolta l&apos;anteprima della nuova proposta prima di portarla avanti.</li>
    </ul>
  ) : null;

  return (
    <EditorFrame
      node={node}
      edit={edit}
      dirty={changed}
      hint="Regola il volume del sottofondo o di un evento, oppure toglilo. Ogni nuova proposta raccoglie tutte queste regolazioni."
      preview={preview}
      footerSummary={changes.length === 1 ? changes[0] : `${changes.length} regolazioni`}
      defaultTitle={`${node.title} · comandi`}
      aside={<EditorPlayer node={node} seek={seek} />}
      onClose={onClose}
      onCreated={onCreated}
    >
      <section className="ps-editor__section" aria-labelledby={`music-${node.node_id}`}>
        <h3 id={`music-${node.node_id}`} className="ps-editor__heading">
          Sottofondo
        </h3>
        {music.length > 0 ? (
          <div className="ps-music">
            <div className="ps-music__row">
              <label className="ps-check">
                <input type="checkbox" checked={draft.musicOn} onChange={(event) => setDraft((prev) => ({ ...prev, musicOn: event.target.checked }))} />
                Sottofondo attivo
              </label>
              <span className="ps-muted">
                {music.map((m) => m.label).join(', ')} · da {formatTimecode(music[0].startMs)} per {formatSeconds(music[0].durationMs)}
              </span>
            </div>
            <div className="ps-music__row">
              <GainSlider
                label="Volume del sottofondo"
                value={musicGain}
                disabled={!draft.musicOn}
                onChange={(db) => setDraft((prev) => ({ ...prev, musicGainDb: db === music[0].gainDb ? null : db }))}
              />
              <Button size="sm" variant="ghost" icon="play" disabled={!canListen} onClick={() => listen(music[0].startMs + 1500)}>
                Ascolta
              </Button>
            </div>
            <p className="ps-editor__hint">Sotto la voce di solito sta tra −24 e −18 dB.</p>
          </div>
        ) : settings.music ? (
          <StatusBanner tone="info" title={`Il Director ha indicato il sottofondo «${settings.music}» senza piazzarlo`}>
            Non c&apos;è un brano sulla linea del tempo da regolare qui. Chiedi al Director di piazzarlo se lo vuoi.
          </StatusBanner>
        ) : (
          <p className="ps-muted">Nessun sottofondo in questa proposta.</p>
        )}
      </section>

      <section className="ps-editor__section" aria-labelledby={`events-${node.node_id}`}>
        <h3 id={`events-${node.node_id}`} className="ps-editor__heading">
          Eventi sonori <span className="ps-muted ps-num">({events.length})</span>
        </h3>
        <p className="ps-editor__lead">I tempi sono quelli del video finito. Tempi e suoni li sceglie il Director; qui ne regoli il volume o li togli.</p>
        {events.length === 0 ? (
          <p className="ps-muted">Nessun effetto o accento: solo voce{music.length ? ' e sottofondo' : ''}.</p>
        ) : (
          <ul className="ps-items">
            {events.map((row) => {
              const removed = draft.removed.has(row.id);
              const gain = draft.gains[row.id] ?? row.gainDb;
              const kind = BUS_LABEL[row.bus] ?? row.bus;
              return (
                <li key={row.id} className={['ps-item', removed ? 'is-removed' : '', draft.gains[row.id] !== undefined && !removed ? 'is-changed' : ''].join(' ')}>
                  <span className="ps-item__time ps-num">{formatTimecode(row.startMs)}</span>
                  <span className="ps-item__body">
                    <span className="ps-item__title">{row.label}</span>
                    <span className="ps-item__sub ps-num">
                      {kind} · {formatSeconds(row.durationMs)}
                      {row.muted ? ' · muto' : ''}
                      {removed ? ' · verrà tolto' : ''}
                    </span>
                  </span>
                  <span className="ps-item__actions">
                    <Button size="sm" variant="ghost" icon="play" disabled={!canListen} onClick={() => listen(row.startMs)} aria-label={`Ascolta ${kind} a ${formatTimecode(row.startMs)}`}>
                      Ascolta
                    </Button>
                    <Button
                      size="sm"
                      variant={removed ? 'secondary' : 'ghost'}
                      icon={removed ? 'restore' : 'trash'}
                      onClick={() => toggleRemoved(row)}
                      aria-label={`${removed ? 'Rimetti' : 'Togli'} ${kind} a ${formatTimecode(row.startMs)}`}
                    >
                      {removed ? 'Rimetti' : 'Togli'}
                    </Button>
                  </span>
                  {!removed && (
                    <span className="ps-item__gain">
                      <GainSlider label={`Volume di ${kind} a ${formatTimecode(row.startMs)}`} value={gain} onChange={(db) => setGain(row, db)} />
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <div>
          <Button variant="secondary" icon="chat" onClick={ask}>
            Chiedi al Director un suono…
          </Button>
        </div>
      </section>
      {!canListen && <p className="ps-editor__hint">Per ascoltare serve l&apos;anteprima della proposta: creala dal player.</p>}
    </EditorFrame>
  );
}
