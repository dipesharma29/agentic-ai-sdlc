import { useCallback, useEffect, useRef, useState } from "react";

export const POLL_MS = 2000;

export interface Resource<T> {
  data: T | undefined;
  error: Error | null;
  loading: boolean;
  reload: () => Promise<void>;
}

function useDocumentVisible(): boolean {
  const [visible, setVisible] = useState(() => typeof document === "undefined" || !document.hidden);
  useEffect(() => {
    const on = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  return visible;
}

/**
 * Load once, then poll every 2 s while `live` is true and the tab is visible.
 * Poll refreshes keep the previous data (no skeleton flash); a poll error keeps the data
 * and only surfaces when there is nothing to show.
 */
export function useResource<T>(
  load: () => Promise<T>,
  deps: unknown[],
  live: boolean | ((d: T | undefined) => boolean),
  intervalMs: number = POLL_MS,
): Resource<T> {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;
  const gen = useRef(0);
  const visible = useDocumentVisible();

  const run = useCallback(async () => {
    const my = gen.current;
    try {
      const next = await loadRef.current();
      if (my !== gen.current) return;
      setData(next);
      setError(null);
    } catch (e) {
      if (my !== gen.current) return;
      setError(e instanceof Error ? e : new Error(String(e)));
    } finally {
      if (my === gen.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    gen.current += 1;
    setData(undefined);
    setError(null);
    setLoading(true);
    void run();
  }, deps);

  const isLive = typeof live === "function" ? live(data) : live;

  useEffect(() => {
    if (!isLive || !visible) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      await run();
      if (!stopped) timer = setTimeout(tick, intervalMs);
    };
    timer = setTimeout(tick, intervalMs);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [isLive, visible, run, intervalMs]);

  return { data, error, loading, reload: run };
}

/** Re-render every second while `on` (live durations between polls are not needed: each poll re-renders). */
export function useNow(on: boolean, every = 1000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => setNow(new Date()), every);
    return () => clearInterval(t);
  }, [on, every]);
  return now;
}

/** Ask before leaving the page while `dirty` (an unsent comment or edit). */
export function useLeaveWarning(dirty: boolean): void {
  useEffect(() => {
    if (!dirty) return;
    const onLeave = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onLeave);
    return () => window.removeEventListener("beforeunload", onLeave);
  }, [dirty]);
}
