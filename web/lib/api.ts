'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

export const W = (v: number | null | undefined, unit = 'W') =>
  v === null || v === undefined || Number.isNaN(v)
    ? '—'
    : Math.abs(v) >= 1000
      ? `${(v / 1000).toFixed(2)} k${unit}`
      : `${Math.round(v)} ${unit}`;

export const N = (v: number | null | undefined, digits = 2, unit = '') =>
  v === null || v === undefined || Number.isNaN(v)
    ? '—'
    : `${v.toFixed(digits)}${unit ? ' ' + unit : ''}`;

export const clock = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

export const day = (iso: string) =>
  new Date(iso).toLocaleDateString([], { month: 'short', day: 'numeric' });

export type Fetched<T> = {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
};

/** GET a JSON endpoint, with an optional refresh interval. */
export function useApi<T>(path: string, refreshMs = 0): Fetched<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const alive = useRef(true);

  const reload = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    alive.current = true;
    const ctrl = new AbortController();
    (async () => {
      try {
        const r = await fetch(path, { signal: ctrl.signal, cache: 'no-store' });
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        const j = await r.json();
        if (alive.current) { setData(j); setError(null); }
      } catch (e: unknown) {
        if (alive.current && (e as Error).name !== 'AbortError') {
          setError((e as Error).message || 'request failed');
        }
      } finally {
        if (alive.current) setLoading(false);
      }
    })();
    return () => { alive.current = false; ctrl.abort(); };
  }, [path, tick]);

  useEffect(() => {
    if (!refreshMs) return;
    const id = setInterval(reload, refreshMs);
    return () => clearInterval(id);
  }, [refreshMs, reload]);

  return { data, error, loading, reload };
}

/** Live sample stream over server-sent events, with polling as a fallback. */
export function useLive<T>(refreshMs = 5000): Fetched<T> {
  const polled = useApi<T>('/api/live', refreshMs);
  const [streamed, setStreamed] = useState<T | null>(null);

  useEffect(() => {
    if (typeof EventSource === 'undefined') return;
    const es = new EventSource('/api/stream');
    es.onmessage = (ev) => {
      try { setStreamed(JSON.parse(ev.data)); } catch { /* keepalive */ }
    };
    es.onerror = () => es.close();   // polling still covers us
    return () => es.close();
  }, []);

  return { ...polled, data: streamed ?? polled.data };
}
