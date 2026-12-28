// The one 9:16 player of Studio v3 (plan §3.4 «Un solo player»). It switches
// between sources (Proposta / Originale / Confronto) instead of stacking
// players, never autoplays, and shows the real render state of each source.
// In the demo there is no media: a clearly labelled simulation stands in.
import { useEffect, useRef, useState } from 'react';
import type { JobStatus } from '../api/v3';
import { Icon } from '../design/icons';
import { Button, ProgressBar, Segmented } from '../design/primitives';
import { formatDuration } from '../domain/format';
import './media.css';

export interface PlayerSource {
  key: string;
  label: string;
  status: JobStatus;
  url: string | null;
  /** Queue position when queued. */
  position?: number;
  durationMs?: number;
  /** Starts the render of this source (shown when there is no preview yet). */
  onCreate?: () => void;
  creating?: boolean;
}

export interface SeekRequest {
  ms: number;
  nonce: number;
}

export function Player9x16({
  sources,
  title,
  seek,
  initialKey,
}: {
  sources: PlayerSource[];
  title: string;
  seek?: SeekRequest | null;
  initialKey?: string;
}) {
  const [activeKey, setActiveKey] = useState(initialKey ?? sources[0]?.key ?? '');
  const active = sources.find((s) => s.key === activeKey) ?? sources[0];

  useEffect(() => {
    if (!sources.some((s) => s.key === activeKey) && sources[0]) setActiveKey(sources[0].key);
  }, [sources, activeKey]);

  if (!active) return null;

  return (
    <div className="ps-player">
      {sources.length > 1 && (
        <Segmented
          label="Cosa guardi"
          value={active.key}
          options={sources.map((s) => ({ value: s.key, label: s.label }))}
          onChange={setActiveKey}
        />
      )}
      <div className="ps-player__frame">
        <PlayerSurface key={active.key} source={active} title={title} seek={seek ?? null} />
      </div>
    </div>
  );
}

function PlayerSurface({ source, title, seek }: { source: PlayerSource; title: string; seek: SeekRequest | null }) {
  if (source.status === 'ready' && source.url) {
    if (source.url.startsWith('demo:')) return <SimulatedVideo source={source} title={title} seek={seek} />;
    return <RealVideo source={source} title={title} seek={seek} />;
  }
  if (source.status === 'queued' || source.status === 'running') {
    return (
      <div className="ps-player__state" role="status">
        <Icon name="hourglass" size={26} />
        <strong>{source.status === 'running' ? 'Anteprima in corso…' : 'Anteprima in coda'}</strong>
        {source.status === 'queued' && source.position ? <span className="ps-muted ps-num">Posizione {source.position}</span> : null}
        <ProgressBar label={source.status === 'running' ? 'Render in corso' : 'In coda'} />
      </div>
    );
  }
  if (source.status === 'failed') {
    return (
      <div className="ps-player__state">
        <Icon name="alert" size={26} />
        <strong>Anteprima non riuscita</strong>
        <span className="ps-muted">Riprova; se succede ancora, guarda il terminale di Pausio.</span>
        {source.onCreate && (
          <Button variant="secondary" icon="refresh" onClick={source.onCreate} busy={source.creating}>
            Riprova
          </Button>
        )}
      </div>
    );
  }
  return (
    <div className="ps-player__state">
      <Icon name="film" size={26} />
      <strong>Nessuna anteprima</strong>
      <span className="ps-muted">Si crea solo su richiesta: il render costa tempo.</span>
      {source.onCreate && (
        <Button variant="secondary" icon="play" onClick={source.onCreate} busy={source.creating}>
          Crea anteprima
        </Button>
      )}
    </div>
  );
}

function RealVideo({ source, title, seek }: { source: PlayerSource; title: string; seek: SeekRequest | null }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const video = ref.current;
    if (!video || !seek) return;
    video.currentTime = Math.max(0, seek.ms - 1500) / 1000;
    void video.play().catch(() => undefined);
  }, [seek]);
  if (error) {
    return (
      <div className="ps-player__state" role="alert">
        <Icon name="alert" size={26} />
        <strong>Il browser non riesce a riprodurre questa anteprima</strong>
        <a className="ps-player__link" href={source.url ?? undefined} download>
          Scarica il file per guardarlo
        </a>
      </div>
    );
  }
  return (
    <video
      ref={ref}
      className="ps-player__video"
      src={source.url ?? undefined}
      controls
      preload="metadata"
      playsInline
      aria-label={`${source.label}: ${title}`}
      onError={() => setError(true)}
    />
  );
}

/** Demo stand-in: no real media exists, so it says so and only simulates time. */
function SimulatedVideo({ source, title, seek }: { source: PlayerSource; title: string; seek: SeekRequest | null }) {
  const duration = source.durationMs ?? 30000;
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  useEffect(() => {
    if (!playing) return;
    const started = Date.now() - position;
    const timer = window.setInterval(() => {
      const next = Date.now() - started;
      if (next >= duration) {
        setPosition(duration);
        setPlaying(false);
      } else setPosition(next);
    }, 200);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, duration]);
  useEffect(() => {
    if (!seek) return;
    setPosition(Math.max(0, Math.min(duration, seek.ms - 1500)));
    setPlaying(true);
  }, [seek, duration]);
  const pct = Math.min(100, (position / duration) * 100);
  return (
    <div className="ps-player__sim">
      <span className="ps-player__sim-tag">Anteprima simulata · demo</span>
      <span className="ps-player__sim-title">{title}</span>
      <span className="ps-player__sim-source">{source.label}</span>
      <div className="ps-player__sim-controls">
        <button
          type="button"
          className="ps-player__sim-play"
          aria-label={playing ? 'Pausa' : 'Riproduci'}
          onClick={() => {
            if (position >= duration) setPosition(0);
            setPlaying((p) => !p);
          }}
        >
          <Icon name={playing ? 'pause' : 'play'} size={22} />
        </button>
        <div className="ps-player__sim-bar" aria-hidden="true">
          <span style={{ width: `${pct}%` }} />
        </div>
        <span className="ps-num ps-player__sim-time">
          {formatDuration(position)} / {formatDuration(duration)}
        </span>
      </div>
    </div>
  );
}
