import { MixDialog } from './SoundComparison';
import { useRef, useState } from 'react';
import { advancedEditorUrl } from '../api/client';
import type { PhaseKey, ProjectSummary, WorkflowState } from '../api/types';

export type Destination = PhaseKey | 'finish' | 'sound' | 'cut';
interface Props {
  workflow: WorkflowState;
  project: ProjectSummary | null;
  phase: PhaseKey;
  finishing: boolean;
  busy: boolean;
  pending: number;
  recentCount?: number;
  onOpenQueue?: () => void;
  go: (to: Destination) => void;
  brief: () => void;
  history: () => void;
  copy: (name: string) => void;
  undo: (action: 'undo' | 'redo') => void;
  openSounds: () => void;
}
export function GuidedNav({ workflow, project, phase, finishing, busy, pending, recentCount = 0, onOpenQueue, go, brief, history, copy, undo, openSounds }: Props) {
  const section = phase === 'review' ? finishing ? 1 : 2 : phase === 'video' ? 1 : 0;
  const clips = Boolean(project?.clips.length);
  const approved = project?.approved;
  const [mixRevision, compare] = useState<number>();
  const dialog = useRef<HTMLDialogElement>(null);
  const duplicate = useRef<HTMLDialogElement>(null);
  const [query, search] = useState('');
  function askCopy() { duplicate.current?.showModal(); }
  const tools: [string, () => void, boolean?][] = [
    ['Racconto e selezione delle riprese', () => go('content')],
    ['Ritmo e pause', () => go('audio')],
    ['Immagine, grafica e outro', () => go('video')],
    ['Suoni, musica ed effetti sul video', () => go('sound'), !clips || busy],
    ['Taglia e cambia velocità', () => go('cut'), !clips || approved || busy],
    ['Identità sonora, regia e mix', openSounds],
    ['Anteprima ed esportazione MP4', () => go('review')],
    ['Brief', brief, approved],
    ['Storico delle proposte', history],
    ['Crea una copia indipendente', askCopy, busy || !clips],
    ['Annulla ultima modifica', () => undo('undo'), !project?.can_undo || approved || busy],
    ['Ripeti modifica', () => undo('redo'), !project?.can_redo || approved || busy],
  ];
  const filter = (s: string) => s.toLowerCase().includes(query.trim().toLowerCase());
  return <nav className="guided" aria-label="Studio guidato">
    <div className="guide-row">
      <div role="tablist" aria-label="Sequenza fasi">
        {['Montaggio', 'Rifinitura', 'Consegna'].map((name, i) =>
          <button key={name} type="button" role="tab" aria-selected={section === i}
            onClick={() => go(i === 2 ? 'review' : i === 1 ? clips ? 'finish' : 'video'
              : workflow.active_phase === 'audio' ? 'audio' : 'content')}>
            <span>{i+1} · </span>{name}
          </button>)}
      </div>
      {(pending > 0 || recentCount > 0) && onOpenQueue && (
        <button
          type="button"
          className={`btn btn-outline btn-sm pq-nav-btn${pending > 0 ? ' is-active' : ''}`}
          role="status"
          onClick={onOpenQueue}
        >
          {pending > 0 ? (
            <>
              <span className="wf-spinner wf-spinner-sm" aria-hidden="true" />
              <span>Coda anteprime · {pending}</span>
            </>
          ) : (
            <span>Anteprime ({recentCount})</span>
          )}
        </button>
      )}
      <button className="btn btn-outline btn-sm" onClick={() => {search(''); dialog.current?.showModal();}}>Strumenti</button>
    </div>
    <div className="guide-actions">
      {section === 0 && <>
        <button aria-pressed={phase === 'content'} onClick={() => go('content')}>Racconto</button>
        <button aria-pressed={phase === 'audio'} onClick={() => go('audio')}>Ritmo</button>
        <button onClick={brief} disabled={approved}>Brief</button>
      </>}
      {section === 1 && <>
        <button aria-pressed={phase === 'video'} onClick={() => go('video')}>Immagine</button>
        <button aria-pressed={phase === 'review'} onClick={() => go('finish')}>{clips ? 'Anteprima' : 'Applica le scelte'}</button>
        <button disabled={!clips || busy} onClick={() => go('sound')}>Suoni</button>
        <button disabled={!clips || approved || busy} onClick={() => go('cut')}>Taglia e regola velocità</button>
        {clips && project && <button disabled={busy} onClick={() => compare(project.revision)}>Confronta mix</button>}
        {!clips && <small>Applica le scelte per aggiungere suoni e modificare i tagli.</small>}
      </>}
      {section === 2 && <button onClick={() => go(clips ? 'finish' : 'video')}>Torna a Rifinitura</button>}
      <button onClick={history}>Storico</button>
      {approved && <button className="guide-copy" disabled={busy} onClick={askCopy}>Modifica una copia</button>}
    </div>
    {mixRevision != null && project && mixRevision === project.revision && !busy &&
      <MixDialog session={workflow.session} variant={workflow.variant} revision={mixRevision}
        close={() => compare(undefined)} />}
    <dialog ref={dialog} aria-label="Strumenti dello Studio">
      <form method="dialog"><strong>Strumenti</strong><button>Chiudi</button></form>
      <input type="search" autoFocus aria-label="Cerca strumenti" placeholder="Cerca uno strumento…" value={query} onChange={e => search(e.target.value)}/>
      {tools.filter(([label]) => filter(label)).map(([label, action, disabled]) =>
        <button key={label} disabled={disabled} onClick={() => {dialog.current?.close(); action();}}>{label}</button>)}
      {filter('Editor avanzato sottotitoli testo trascrizione timeline') &&
        <a href={advancedEditorUrl(workflow.session, workflow.variant)}>Editor avanzato · testo, sottotitoli e timeline</a>}
    </dialog>
    <dialog ref={duplicate} aria-label="Crea una copia indipendente">
      <strong>Crea una copia modificabile</strong>
      <p>La copia conserva montaggio, suoni applicati e stile. Le proposte, le anteprime e la conferma restano nell’originale.</p>
      <form onSubmit={e => {
        e.preventDefault();
        copy(String(new FormData(e.currentTarget).get('name')));
        duplicate.current?.close();
      }}>
        <label>Nome della copia<input autoFocus required name="name" maxLength={60} pattern="[a-z0-9][a-z0-9_\-]{0,59}" placeholder="es. nuovo-mix" title="Lettere minuscole, numeri, trattini e trattini bassi"/></label>
        <button type="button" onClick={() => duplicate.current?.close()}>Annulla</button>
        <button className="btn btn-primary" disabled={busy}>Crea copia</button>
      </form>
    </dialog>
  </nav>;
}
