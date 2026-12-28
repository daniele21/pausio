// Step-specific L2 content: Storie → text + clips; Tagli → joins + cuts;
// Grafica → visual beats; Suono → sound events. Times are output time unless
// labelled as take (source) time.
import type { ClipRef, NodeDetail, NodeLight } from '../../api/v3';
import { useProject } from '../../app/project';
import { Icon } from '../../design/icons';
import { Button, Chip, Disclosure } from '../../design/primitives';
import { EDGE_LABEL } from '../../domain/copy';
import { formatDb, formatDuration, formatSeconds, formatTimecode } from '../../domain/format';

export function StageContent({
  node,
  detail,
  canSeek,
  onSeek,
  onCreatePreview,
}: {
  node: NodeLight;
  detail: NodeDetail;
  canSeek: boolean;
  onSeek: (ms: number) => void;
  onCreatePreview: () => void;
}) {
  const s = detail.sections;
  switch (node.stage) {
    case 'story':
      return (
        <>
          {s.text && (
            <section className="ps-detail__section" aria-labelledby={`${node.node_id}-text`}>
              <h3 id={`${node.node_id}-text`} className="ps-detail__heading">
                Testo
              </h3>
              <blockquote className="ps-detail__quote">{s.text}</blockquote>
              <p className="ps-detail__note">Ricomposto dalle parole reali delle trascrizioni.</p>
            </section>
          )}
          <ClipList clips={s.clips ?? []} title="Frasi dal girato" open />
        </>
      );
    case 'cut': {
      const joins = s.joins ?? [];
      // Same rule as the server's risky_joins (card metric): tight + clipped.
      // «unknown» joins are «da verificare», not «a rischio».
      const risky = joins.filter((j) => j.status === 'tight' || j.status === 'clipped').length;
      const cuts = s.cuts ?? [];
      return (
        <>
          <section className="ps-detail__section" aria-labelledby={`${node.node_id}-joins`}>
            <h3 id={`${node.node_id}-joins`} className="ps-detail__heading">
              Raccordi da ascoltare <span className="ps-muted ps-num">({joins.length}{risky ? `, ${risky} a rischio` : ''})</span>
            </h3>
            {!canSeek && joins.length > 0 && (
              <p className="ps-detail__note">
                Per ascoltarli serve l&apos;anteprima.{' '}
                <button type="button" className="ps-linkbtn" onClick={onCreatePreview}>
                  Crea anteprima
                </button>
              </p>
            )}
            {joins.length === 0 ? (
              <p className="ps-muted">Nessun raccordo: il taglio tiene le frasi intere.</p>
            ) : (
              <ul className="ps-rows">
                {joins.map((join) => (
                  <li key={join.output_ms} className={['ps-row', join.status !== 'ok' ? 'is-risky' : ''].join(' ')}>
                    <span className="ps-row__time ps-num">{formatTimecode(join.output_ms)}</span>
                    <span className="ps-row__text">{join.reason}</span>
                    <Chip tone={join.status === 'ok' ? 'keep' : join.status === 'unknown' ? 'neutral' : 'warning'} icon={join.status === 'ok' ? 'check' : 'alert'}>
                      {EDGE_LABEL[join.status]}
                    </Chip>
                    <Button size="sm" variant="ghost" icon="play" disabled={!canSeek} onClick={() => onSeek(join.output_ms)} aria-label={`Ascolta il raccordo a ${formatTimecode(join.output_ms)}`}>
                      Ascolta
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <Disclosure summary="Pause e frasi tolte" meta={<span className="ps-num">{cuts.length}</span>}>
            {cuts.length === 0 ? (
              <p className="ps-muted">Nessun taglio.</p>
            ) : (
              <ul className="ps-rows">
                {cuts.map((cut) => (
                  <li key={cut.cut_id} className="ps-row">
                    <span className="ps-row__time ps-num">{formatSeconds(cut.end_ms - cut.start_ms)}</span>
                    <span className="ps-row__text">
                      {cut.kind === 'acoustic' ? 'Pausa' : 'Frase'}
                      {cut.text ? ` «${cut.text}»` : ''}
                      <TakeRange assetId={cut.asset_id} start={cut.start_ms} end={cut.end_ms} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Disclosure>
          <ClipList clips={s.clips ?? []} title="Frasi tenute" />
        </>
      );
    }
    case 'look': {
      const beats = s.beats ?? [];
      return (
        <section className="ps-detail__section" aria-labelledby={`${node.node_id}-beats`}>
          <h3 id={`${node.node_id}-beats`} className="ps-detail__heading">
            Momenti grafici <span className="ps-muted ps-num">({beats.length})</span>
          </h3>
          {beats.length === 0 ? (
            <p className="ps-muted">Solo sottotitoli, nessun elemento grafico.</p>
          ) : (
            <ul className="ps-rows">
              {beats.map((beat, i) => (
                <li key={`${beat.output_start_ms}-${i}`} className="ps-row">
                  <SeekTime ms={beat.output_start_ms} canSeek={canSeek} onSeek={onSeek} />
                  <span className="ps-row__text">
                    <strong className="ps-row__kind">{capitalize(beat.kind)}</strong> «{beat.label}»
                    <span className="ps-row__sub">
                      {beat.reason} · {formatSeconds(beat.duration_ms)}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      );
    }
    case 'sound': {
      const events = s.events ?? [];
      return (
        <section className="ps-detail__section" aria-labelledby={`${node.node_id}-events`}>
          <h3 id={`${node.node_id}-events`} className="ps-detail__heading">
            Eventi sonori <span className="ps-muted ps-num">({events.length})</span>
          </h3>
          {events.length === 0 ? (
            <p className="ps-muted">Nessun suono aggiunto: resta la voce originale.</p>
          ) : (
            <ul className="ps-rows">
              {events.map((event, i) => (
                <li key={`${event.output_start_ms}-${i}`} className="ps-row">
                  <SeekTime ms={event.output_start_ms} canSeek={canSeek} onSeek={onSeek} />
                  <span className="ps-row__text">
                    <strong className="ps-row__kind">{capitalize(event.kind)}</strong> {event.label}
                    <span className="ps-row__sub ps-num">
                      fino a {formatDuration(event.output_start_ms + event.duration_ms)}
                      {event.gain_db !== undefined ? ` · ${formatDb(event.gain_db)}` : ''}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      );
    }
  }
}

function SeekTime({ ms, canSeek, onSeek }: { ms: number; canSeek: boolean; onSeek: (ms: number) => void }) {
  if (!canSeek) return <span className="ps-row__time ps-num">{formatTimecode(ms)}</span>;
  return (
    <button type="button" className="ps-row__time ps-row__time--btn ps-num" onClick={() => onSeek(ms)} aria-label={`Vai a ${formatTimecode(ms)}`}>
      <Icon name="play" size={10} />
      {formatTimecode(ms)}
    </button>
  );
}

function ClipList({ clips, title, open = false }: { clips: ClipRef[]; title: string; open?: boolean }) {
  if (clips.length === 0) return null;
  return (
    <Disclosure summary={title} meta={<span className="ps-num">{clips.length}</span>} defaultOpen={open}>
      <ol className="ps-rows ps-rows--numbered">
        {clips.map((clip, i) => (
          <li key={`${clip.asset_id}-${clip.start_ms}-${i}`} className="ps-row">
            <span className="ps-row__time ps-num">{formatDuration(clip.output_start_ms)}</span>
            <span className="ps-row__text">
              {clip.reason}
              <TakeRange assetId={clip.asset_id} start={clip.start_ms} end={clip.end_ms} />
              {clip.speed_pct && clip.speed_pct !== 100 ? <span className="ps-row__sub ps-num">velocità {clip.speed_pct}%</span> : null}
            </span>
          </li>
        ))}
      </ol>
    </Disclosure>
  );
}

function TakeRange({ assetId, start, end }: { assetId: string; start: number; end: number }) {
  const { tree } = useProject();
  const take = tree.takes.find((t) => t.asset_id === assetId);
  return (
    <span className="ps-row__sub ps-num">
      {take ? take.label : 'Take non trovato'} · {formatTimecode(start)}–{formatTimecode(end)}
    </span>
  );
}

function capitalize(text: string): string {
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}
