import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { sendProjectCommand } from '../api/client';
import type { ProjectSummary, TitleGraphic } from '../api/types';
import { formatMs } from '../utils/format';

type Props = {
  project: ProjectSummary;
  session: string;
  variant: string;
  busy: boolean;
  cursor: number;
};

export function UpperTitles({ project, session, variant, busy, cursor }: Props) {
  const client = useQueryClient();
  const graphics = project.graphic_overlays ?? [];
  const titles = graphics.filter(g => g.kind === 'tip' && g.y_pct <= 35);
  const [draft, setDraft] = useState<TitleGraphic | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [remove, setRemove] = useState(false);
  const clips = project.clips;
  const clip = clips.find(c => (c.clip_id ?? c.id) === draft?.segment_id);
  const disabled = busy || saving || project.approved;
  const editing = titles.some(g => g.id === draft?.id);
  function begin(index: number, at?: number) {
    const c = clips[index];
    const id = c?.clip_id ?? c?.id;
    if (!c || !id) return;
    const rate = (c.speed_pct ?? 100) / 100;
    const start = Math.max(c.start_ms, Math.min(c.end_ms - Math.ceil(410 * Math.max(rate, 1)),
      c.start_ms + Math.round(((at ?? c.output_start_ms) - c.output_start_ms) * rate)));
    setDraft({id: draft?.id ?? crypto.randomUUID().replace(/-/g, ''), kind: 'tip',
      animation: 'slide', color: '#4BF6CB', text: '', font_size: 64, x_pct: 74, y_pct: 13,
      ...draft, segment_id: id, start_ms: start, end_ms: Math.min(c.end_ms, start + Math.round(1700 * rate))});
    setError('');
  }
  async function save(deleting = false) {
    if (!draft || disabled || !clip) return;
    const duration = draft.end_ms - draft.start_ms;
    if (!deleting && (!draft.text.trim() || duration < 400 || duration > 12000 ||
      Math.round(duration * 100 / (clip.speed_pct ?? 100)) < 400)) {
      setError('Inserisci un titolo e scegli almeno 400 ms visibili nella stessa clip (massimo 12 s di sorgente).');
      return;
    }
    setSaving(true);
    setError('');
    try {
      await sendProjectCommand(session, variant, project.revision,
        'graphic.overlay.' + (deleting ? 'remove' : editing ? 'update' : 'add'),
        deleting ? {graphic_id: draft.id} : {graphic: {...draft, text: draft.text.trim()}});
      setDraft(null);
      setRemove(false);
      await Promise.all(['library-state', 'workflow-state'].map(key =>
        client.invalidateQueries({queryKey: [key, session, variant]})));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Salvataggio non riuscito.');
    } finally { setSaving(false); }
  }
  const rate = (clip?.speed_pct ?? 100) / 100;
  const start = clip?.output_start_ms ?? 0;
  const time = (ms: number) => start + Math.round((ms - (clip?.start_ms ?? 0)) / rate);
  return <details className="pr-fold">
    <summary>Titoli superiori ({titles.length})</summary>
    <p className="pr-info">I titoli seguono le clip. Le parole evidenziate nei sottotitoli restano indipendenti. Rigenera l’anteprima dopo le modifiche.</p>
    {!draft && <div className="pr-options">
      {titles.map(g => {
        const c = clips.find(x => (x.clip_id ?? x.id) === g.segment_id);
        return c && <button className="btn btn-outline" type="button" disabled={disabled} key={g.id}
          onClick={() => {setError(''); setDraft(g);}}>
          {formatMs(c.output_start_ms + Math.round((g.start_ms - c.start_ms)*100/(c.speed_pct ?? 100)))} · {g.text}
        </button>;
      })}
      <button className="btn btn-primary" type="button" disabled={disabled || graphics.length >= 12}
        onClick={() => begin(Math.max(0, clips.findIndex(c => cursor >= c.output_start_ms && cursor < c.output_end_ms)), cursor)}>
        Aggiungi titolo al cursore
      </button>
    </div>}
    {draft && clip && <form className="pr-title-form" onSubmit={e => {e.preventDefault(); void save();}}>
      <fieldset disabled={disabled}>
        <label>Titolo<input required maxLength={100} value={draft.text} onChange={e => setDraft({...draft,text:e.target.value})}/></label>
        <label>Clip<select value={clips.indexOf(clip)} onChange={e => begin(Number(e.target.value))}>
          {clips.map((c,i) => <option key={i} value={i}>{i+1} · {formatMs(c.output_start_ms)} – {formatMs(c.output_end_ms)}</option>)}
        </select></label>
        {(['start_ms','end_ms'] as const).map(key => <label key={key}>{key === 'start_ms' ? 'Inizio' : 'Fine'} nel video (ms)
          <input type="number" required min={start} max={clip.output_end_ms} key={draft.segment_id} defaultValue={time(draft[key])}
            onChange={e => setDraft({...draft,[key]: Number(e.target.value) === clip.output_end_ms ? clip.end_ms : clip.start_ms + Math.round((Number(e.target.value)-start)*rate)})}/>
        </label>)}
        {([['x_pct','Orizzontale',15,85],['y_pct','Verticale',8,35],['font_size','Dimensione',36,104]] as const).map(([key,label,min,max]) =>
          <label key={key}>{label} · {draft[key]}{key==='font_size'?' px':'%'}
            <input type="range" min={min} max={max} value={draft[key]} onChange={e => setDraft({...draft,[key]:Number(e.target.value)})}/>
          </label>)}
        <label>Entrata<select value={draft.animation} onChange={e => setDraft({...draft,animation:e.target.value})}>
          <option value="slide">Scorrimento</option><option value="fade">Dissolvenza</option><option value="pop">Zoom</option>
        </select></label>
        <button className="btn btn-primary" type="submit">Salva titolo</button>
        <button type="button" className="btn btn-outline" onClick={() => {setDraft(null);setRemove(false);setError('');}}>Annulla</button>
        {editing && <button type="button" className="btn btn-outline" onClick={() => remove ? void save(true) : setRemove(true)}>
          {remove ? 'Conferma rimozione' : 'Rimuovi titolo'}
        </button>}
      </fieldset>
    </form>}
    {error && <p role="alert">{error}</p>}
  </details>;
}
