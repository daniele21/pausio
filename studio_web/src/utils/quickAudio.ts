import { useEffect, useRef, useState } from 'react';
import type { ClipRange } from '../api/types';

export function useQuickAudio(session: string) {
  const [activeKey, setActiveKey] = useState('');
  const [message, setMessage] = useState('');
  const [elapsed, setElapsed] = useState(0);
  const ctxRef = useRef<AudioContext | null>(null);
  const buffersRef = useRef(new Map<string, AudioBuffer>());
  const stopRef = useRef<() => void>(() => {});

  useEffect(() => () => {
    stopRef.current();
    void ctxRef.current?.close();
    ctxRef.current = null;
    buffersRef.current.clear();
  }, [session]);

  function stop() {
    stopRef.current();
    setActiveKey('');
  }

  async function play(key: string, clips: ClipRange[], offset = 0) {
    stopRef.current();
    const controller = new AbortController();
    const nodes: AudioBufferSourceNode[] = [];
    let timer = 0;
    stopRef.current = () => {
      controller.abort();
      window.clearInterval(timer);
      nodes.forEach((node) => {
        try {
          node.stop();
        } catch {
          // already stopped
        }
      });
    };
    setActiveKey(key);
    setElapsed(offset);
    setMessage('Preparazione audio…');
    try {
      const context = (ctxRef.current ??= new AudioContext());
      await context.resume();
      const cache = buffersRef.current;
      if (!clips.length) throw Error();
      for (const id of new Set(clips.map((c) => c.asset_id))) {
        if (controller.signal.aborted) return;
        if (cache.has(id)) continue;
        const url =
          '/api/library/media?' + new URLSearchParams({ session, asset: id });
        const response = await fetch(url, { signal: controller.signal });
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
          node.start(
            start + Math.max(0, cursor - offset) / 1000,
            (c.start_ms + skip) / 1000,
            (length - skip) / 1000,
          );
          nodes.push(node);
        }
        cursor += length;
      }
      setMessage('');
      timer = window.setInterval(() => {
        const now = offset + Math.max(0, context.currentTime - start) * 1000;
        if (now >= cursor) {
          stopRef.current();
          setActiveKey('');
        } else {
          setElapsed(Math.round(now));
        }
      }, 80);
    } catch {
      if (controller.signal.aborted) return;
      stopRef.current();
      setActiveKey('');
      setMessage(
        'Audio non disponibile. Controlla la sorgente e il codec nel browser.',
      );
    }
  }

  return { activeKey, message, elapsed, play, stop };
}
