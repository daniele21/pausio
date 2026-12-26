import { useEffect, useRef, useState } from 'react';
import type { AudioAlternative, AudioChoice, WorkflowState } from '../api/types';
import { formatMs, sumClipDurationMs } from '../utils/format';

type Props = {
  workflow: WorkflowState;
  busy: boolean;
  onSave: (id:string, alt:string, note:string, choices?:AudioChoice[]) => void;
};

export function AudioCompare({workflow, busy, onSave}: Props) {
  const {content, audio, video} = workflow.phases;
  const groups = content.selection?.audio_sources?.map(source => ({
    name: source.title, analysis: audio.by_source?.[source.alternative_id]
  })) ?? [{name: content.selection?.title ?? 'Montaggio', analysis: audio.analysis}];
  const saved = audio.selection?.video_sources ?? (audio.selection ? [audio.selection] : []);
  const initial = Object.fromEntries(saved.map(s => [s.analysis_id, s.alternative_id]));
  const [picked, setPicked] = useState(initial);
  const [note, setNote] = useState(audio.selection?.reason ?? '');
  const [active, setActive] = useState('');
  const [message, setMessage] = useState('');
  const [elapsed, setElapsed] = useState(0);
  const ctx = useRef<AudioContext | null>(null);
  const buffers = useRef(new Map<string, AudioBuffer>());
  const stop = useRef(() => {});
  useEffect(() => () => {
    stop.current();
    void ctx.current?.close();
    ctx.current = null;
    buffers.current.clear();
  }, []);

  async function play(key:string, alt:AudioAlternative, offset=0) {
    stop.current();
    const controller = new AbortController();
    const nodes: AudioBufferSourceNode[] = [];
    let timer = 0;
    stop.current = () => {
      controller.abort();
      window.clearInterval(timer);
      nodes.forEach(node => node.stop());
    };
    setActive(key);
    setElapsed(offset);
    setMessage('Preparazione audio…');
    try {
      const context = ctx.current ??= new AudioContext();
      await context.resume();
      const cache = buffers.current;
      const clips = alt.clips;
      if (!clips.length) throw Error();
      for (const id of new Set(clips.map(c => c.asset_id))) {
        if (controller.signal.aborted) return;
        if (cache.has(id)) continue;
        const url = '/api/library/media?' + new URLSearchParams({session:workflow.session, asset:id});
        const response = await fetch(url, {signal:controller.signal});
        if (!response.ok) throw Error();
        const buffer = await context.decodeAudioData(await response.arrayBuffer());
        if (controller.signal.aborted) return;
        cache.set(id, buffer);
      }
      if (controller.signal.aborted) return;
      const start = context.currentTime + 0.06;
      let cursor = 0;
      for (const c of clips) {
        const skip = Math.max(0, offset - cursor);
        const length = c.end_ms - c.start_ms;
        if (length > skip) {
          const node = context.createBufferSource();
          node.buffer = cache.get(c.asset_id)!;
          if (node.buffer.duration * 1000 + 50 < c.end_ms) throw Error();
          node.connect(context.destination);
          node.start(start + Math.max(0,cursor-offset)/1000, (c.start_ms+skip)/1000, (length-skip)/1000);
          nodes.push(node);
        }
        cursor += length;
      }
      setMessage('');
      timer = window.setInterval(() => {
        const now = offset + Math.max(0,context.currentTime-start)*1000;
        if (now >= cursor) { stop.current(); setActive(''); }
        else setElapsed(Math.round(now));
      }, 80);
    } catch {
      if (controller.signal.aborted) return;
      stop.current();
      setActive('');
      setMessage('Audio non disponibile. Controlla la sorgente e il codec nel browser.');
    }
  }

  const choices = groups.flatMap(({analysis}) => {
    if (!analysis) return [];
    const alternative_id = picked[analysis.analysis_id];
    return analysis.alternatives.some(a => a.alternative_id === alternative_id)
      ? [{analysis_id:analysis.analysis_id, alternative_id}] : [];
  });
  const unchanged = choices.length === saved.length &&
    choices.every(c => initial[c.analysis_id] === c.alternative_id);
  if (!groups.some(g => g.analysis)) return null;
  return (
    <section className="wf-audio-compare" aria-label="Confronta i ritmi">
      <div className="wf-audio-compare-head">
        <div>
          <strong>Confronta i ritmi</strong>
          <p className="wf-muted" style={{ margin: '2px 0 0' }}>
            Ascolta i tagli senza effetti. Scegli al massimo un ritmo per montaggio.
          </p>
        </div>
        {message ? (
          <span className="pill pill-muted" role="status">
            {message}
          </span>
        ) : null}
      </div>

      <div className="wf-audio-compare-grid">
        {groups.map(({ name, analysis }, i) => (
          <fieldset key={i} className="wf-audio-group">
            <legend className="wf-audio-group-title">{name}</legend>
            {!analysis ? (
              <span className="wf-muted" style={{ fontSize: '12px' }}>
                Da analizzare
              </span>
            ) : null}
            {analysis?.alternatives.map((alt) => {
              const id = analysis.analysis_id;
              const key = id + '/' + alt.alternative_id;
              const isPicked = picked[id] === alt.alternative_id;
              const isPlaying = active === key;
              const duration = sumClipDurationMs(alt.clips);
              return (
                <div
                  key={key}
                  className={`wf-audio-option${isPicked ? ' is-picked' : ''}${isPlaying ? ' is-playing' : ''}`}
                >
                  <div className="wf-audio-option-row">
                    <label className="wf-audio-option-label">
                      <input
                        type="checkbox"
                        disabled={busy}
                        checked={isPicked}
                        onChange={(e) =>
                          setPicked({
                            ...picked,
                            [id]: e.target.checked ? alt.alternative_id : '',
                          })
                        }
                      />
                      <span className="wf-select-chip-check" aria-hidden="true">
                        {isPicked ? '✓' : '+'}
                      </span>
                      <span className="wf-audio-option-title">{alt.title}</span>
                    </label>
                    <span className="mono wf-audio-duration">
                      {formatMs(duration)}
                    </span>
                    <button
                      type="button"
                      className={`btn btn-sm ${isPlaying ? 'btn-primary' : 'btn-outline'}`}
                      aria-label={
                        (isPlaying ? 'Ferma ' : 'Ascolta ') +
                        name +
                        ' · ' +
                        alt.title
                      }
                      onClick={() => {
                        if (isPlaying) {
                          stop.current();
                          setActive('');
                          setMessage('');
                        } else {
                          void play(key, alt);
                        }
                      }}
                    >
                      {isPlaying ? 'Ferma' : 'Ascolta'}
                    </button>
                  </div>
                  {isPlaying ? (
                    <div className="wf-audio-scrubber">
                      <input
                        aria-label="Posizione audio"
                        type="range"
                        min={0}
                        max={duration}
                        value={elapsed}
                        disabled={!!message}
                        onChange={(e) =>
                          void play(key, alt, Number(e.target.value))
                        }
                      />
                      <span className="mono wf-audio-elapsed">
                        {formatMs(elapsed)}
                      </span>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </fieldset>
        ))}
      </div>

      <div className="wf-selection-bar-actions wf-audio-compare-footer">
        <input
          className="wf-input wf-selection-note"
          aria-label="Nota sulla scelta"
          value={note}
          placeholder="Nota opzionale…"
          onChange={(e) => setNote(e.target.value)}
        />
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || !choices.length || unchanged}
          onClick={() =>
            onSave(
              choices[0].analysis_id,
              choices[0].alternative_id,
              note.trim() || 'Scelta Audio',
              content.selection?.audio_sources ? choices : undefined,
            )
          }
        >
          {unchanged && choices.length
            ? 'Selezione salvata ✓'
            : `Porta in Video (${choices.length})`}
        </button>
      </div>
      {video.analysis && !unchanged ? (
        <p className="wf-selection-warn" role="alert">
          Cambiando selezione dovrai rivalutare il Video.
        </p>
      ) : null}
    </section>
  );
}
