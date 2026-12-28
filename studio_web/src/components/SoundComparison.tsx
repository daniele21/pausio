import { useQuery } from '@tanstack/react-query';
import { apiPost } from '../api/client';
import { useEffect, useRef, useState } from 'react';

export type ComparisonRow = {
  level: string;
  selected: boolean;
  summary: string;
  count?: number;
  added?: number;
  removed?: number;
  missing?: string[];
  preview_key?: string | null;
};

type Props = {
  expanded?: boolean;
  rows: ComparisonRow[];
  session: string;
  variant: string;
  revision: number;
  version: number;
};

export function SoundComparison({ expanded, rows, session, variant, revision, version }: Props) {
  const player = useRef<HTMLVideoElement>(null);
  const request = useRef<AbortController | null>(null);
  const [loading, setLoading] = useState('');
  const [active, setActive] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const video = player.current;
    return () => {
      request.current?.abort();
      if (video?.src) URL.revokeObjectURL(video.src);
    };
  }, []);

  function closePlayer() {
    request.current?.abort();
    const video = player.current;
    if (video?.src) {
      video.pause();
      URL.revokeObjectURL(video.src);
      video.removeAttribute('src');
      video.load();
    }
    setLoading('');
    setActive('');
    setError('');
  }

  async function listen(row: ComparisonRow, label: string) {
    const video = player.current;
    if (!video || !row.preview_key) return;
    const position = video.ended ? 0 : video.currentTime;
    closePlayer();
    const controller = new AbortController();
    request.current = controller;
    setLoading(label);
    try {
      const response = await fetch('/api/library/sound-monitor', {
        method: 'POST',
        signal: controller.signal,
        headers: { 'X-Pausio-Client': 'studio', 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session, variant, revision, version, intensity: row.level, preview_key: row.preview_key,
        }),
      });
      if (!response.ok) {
        const problem = await response.json().catch(() => null);
        throw new Error(problem?.error || 'Anteprima non disponibile. Ricalcola il confronto.');
      }
      const media = await response.blob();
      if (controller.signal.aborted) return;
      video.src = URL.createObjectURL(media);
      video.currentTime = position;
      setActive(label);
      await video.play();
    } catch (e) {
      if (!controller.signal.aborted) {
        setError(video.src ? 'Premi Play nel lettore per ascoltare.' :
          e instanceof Error ? e.message : 'Anteprima non disponibile.');
      }
    } finally {
      if (!controller.signal.aborted) setLoading('');
    }
  }

  return (
    <details open={expanded} onToggle={(e) => { if (!e.currentTarget.open) closePlayer(); }}>
      <summary>Confronta le tre intensità sulla stessa bozza</summary>
      <p>Ascolta lo stesso punto con mix diversi. Video, grafiche, chiusura e clip manuali restano invariati.</p>
      <div style={{ display: 'grid', gap: 12, gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 220px), 1fr))' }}>
        {rows.map((row, i) => {
          const label = `${'ABC'[i]} · ${row.level}`;
          return (
            <section key={row.level} style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
              <strong>{label}{row.selected ? ' · salvata' : ''}</strong>
              {row.count !== undefined && (
                <p>{row.count} {row.count === 1 ? 'evento' : 'eventi'}{!row.selected && (
                  row.added || row.removed
                    ? ` · +${row.added} / −${row.removed} rispetto al piano salvato`
                    : ' · stessi eventi del piano salvato'
                )}</p>
              )}
              <p className="sp-card-hint">{row.summary}</p>
              {row.preview_key === null && <p>Ascolto sospeso per proteggere il mix esistente. Sincronizza i suoni mancanti e riprova.</p>}
              {row.preview_key && (
                <button className="btn btn-outline btn-sm" type="button" disabled={!!loading}
                  aria-pressed={active === label} onClick={() => void listen(row, label)}>
                  Ascolta {label}{row.missing?.length ? ' · parziale' : ''}
                </button>
              )}
            </section>
          );
        })}
      </div>
      {loading && (
        <p role="status">Preparo {loading}…{' '}
          <button type="button" className="btn btn-outline btn-sm" onClick={closePlayer}>Annulla</button>
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {active && <p role="status">In ascolto · {active}</p>}
      <video ref={player} hidden={!active} controls playsInline aria-label="Anteprima confronto audio"
        style={{ width: '100%', maxHeight: '40vh', background: '#05090e', objectFit: 'contain' }} />
      <p>L’ascolto non cambia la bozza. Per usare un’altra intensità selezionala nelle preferenze, salva e ricalcola.</p>
    </details>
  );
}

export function MixDialog({ session, variant, revision, close }: {
  session: string; variant: string; revision: number; close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const modal = ref.current;
    document.querySelectorAll('main video, main audio').forEach(el => {
      if (el instanceof HTMLMediaElement) el.pause();
    });
    modal?.showModal();
    return () => modal?.close();
  }, []);
  const plan = useQuery({
    queryKey: ['mix-dialog', session, variant, revision],
    gcTime: 0, retry: false, refetchOnWindowFocus: false,
    queryFn: async () => {
      const library = await apiPost<{version:number; revision:number}>(
        '/api/library/get-sound-library', { session, variant });
      if (library.revision !== revision) throw new Error('Montaggio cambiato. Aggiorna lo Studio.');
      const result = await apiPost<{version:number; revision:number; comparison:ComparisonRow[]}>(
        '/api/library/plan-sound-direction', {session, variant, revision, version: library.version});
      if (result.revision !== revision || result.version !== library.version || !result.comparison?.length) {
        throw new Error('Confronto non disponibile. Controlla l’identità sonora in Stile.');
      }
      return result;
    },
  });
  return (
    <dialog ref={ref} className="mix-dialog" aria-label="Confronta mix" onCancel={close}>
      <form><strong>Confronta mix · rev {revision}</strong><button type="button" onClick={close}>Chiudi</button></form>
      {plan.isFetching ? <p role="status">Calcolo le tre proposte…</p>
        : plan.isError ? <><p role="alert">{plan.error.message}</p>
          <button onClick={() => void plan.refetch()}>Riprova</button></>
        : plan.data && <SoundComparison expanded rows={plan.data.comparison}
          session={session} variant={variant} revision={revision} version={plan.data.version}/>}
      <p>Trovi le preferenze in Stile → Identità sonora → Regia e preferenze.</p>
    </dialog>
  );
}
