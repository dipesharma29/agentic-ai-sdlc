import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api, type RunDetail } from "../api";
import { ReplayLoader, SPEEDS, clampSeq, nextSeq, stepInterval, type Speed } from "../replay";

export interface Replay {
  /** The seq being shown, or null when showing the run as it is now (Live). */
  seq: number | null;
  playing: boolean;
  speed: Speed;
  /** The run at `seq`, once loaded. */
  data: RunDetail | null;
  error: string | null;
  loading: boolean;
  play: () => void;
  pause: () => void;
  seek: (seq: number) => void;
  setSpeed: (s: Speed) => void;
  live: () => void;
}

/**
 * Replay state for one run. Every step fetches `?upto=<seq>` with at most one request in
 * flight; late responses make it skip ahead. Changing run resets to Live.
 */
export function useReplay(
  runId: string | null,
  maxSeq: number,
  load: (id: string, seq: number) => Promise<RunDetail> = (id, seq) => api.run(id, seq),
): Replay {
  const [seq, setSeqState] = useState<number | null>(null);
  const seqRef = useRef<number | null>(null);
  const setSeq = useCallback((v: number | null) => {
    seqRef.current = v;
    setSeqState(v);
  }, []);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<Speed>(1);
  const [data, setData] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const loader = useRef<ReplayLoader<RunDetail> | null>(null);
  const loadRef = useRef(load);
  loadRef.current = load;

  useEffect(() => {
    setSeq(null);
    setPlaying(false);
    setData(null);
    setError(null);
    if (!runId) return;
    const l = new ReplayLoader<RunDetail>(
      (s) => loadRef.current(runId, s),
      (_s, d) => {
        setData(d);
        setError(null);
      },
      (e) => {
        setPlaying(false);
        setError(e instanceof Error ? e.message : String(e));
      },
    );
    loader.current = l;
    return () => {
      l.dispose();
      if (loader.current === l) loader.current = null;
    };
  }, [runId, setSeq]);

  const seek = useCallback(
    (s: number) => {
      const v = clampSeq(s, maxSeq);
      setSeq(v);
      loader.current?.request(v);
    },
    [maxSeq, setSeq],
  );

  // Playing: one step per tick; stops at the end.
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => {
      const n = nextSeq(seqRef.current, maxSeq);
      if (n == null) {
        setPlaying(false);
        return;
      }
      setSeq(n);
      loader.current?.request(n);
    }, stepInterval(speed));
    return () => clearInterval(t);
  }, [playing, speed, maxSeq, setSeq]);

  const play = useCallback(() => {
    if (maxSeq < 1) return;
    const cur = seqRef.current;
    // from Live or the end, start again at the beginning
    if (cur == null || cur >= maxSeq) {
      setSeq(1);
      loader.current?.request(1);
    }
    setPlaying(true);
  }, [maxSeq, setSeq]);

  const live = useCallback(() => {
    setPlaying(false);
    setSeq(null);
    setData(null);
    setError(null);
    loader.current?.reset();
  }, [setSeq]);

  return {
    seq,
    playing,
    speed,
    data,
    error,
    loading: seq != null && (data == null || (loader.current?.inFlight ?? false)),
    play,
    pause: () => setPlaying(false),
    seek,
    setSpeed,
    live,
  };
}

/** Play/pause, a slider over 1..max_seq, speed, and Live. Only for runs that are not live. */
export function ReplayBar({ replay, maxSeq }: { replay: Replay; maxSeq: number | null | undefined }) {
  const id = useId();
  if (!maxSeq || maxSeq < 1) {
    return (
      <div className="replay replay-off">
        <p className="note">Replay needs a newer console server.</p>
      </div>
    );
  }
  const at = replay.seq ?? maxSeq;
  return (
    <div className="replay" role="group" aria-label="Replay">
      <button
        type="button"
        className="btn btn-secondary btn-sm replay-play"
        onClick={replay.playing ? replay.pause : replay.play}
      >
        {replay.playing ? "Pause" : replay.seq == null ? "Replay" : "Play"}
      </button>
      <label className="sr-only" htmlFor={`${id}-seq`}>
        Replay position
      </label>
      <input
        id={`${id}-seq`}
        className="replay-range"
        type="range"
        min={1}
        max={maxSeq}
        step={1}
        value={at}
        onChange={(e) => replay.seek(Number(e.target.value))}
        aria-valuetext={`Step ${at} of ${maxSeq}`}
      />
      <span className="replay-pos" aria-hidden="true">
        {at}/{maxSeq}
      </span>
      <div className="segmented" role="group" aria-label="Speed">
        {SPEEDS.map((s) => (
          <button key={s} type="button" aria-pressed={replay.speed === s} onClick={() => replay.setSpeed(s)}>
            {s}x
          </button>
        ))}
      </div>
      <button type="button" className="btn btn-ghost btn-sm" onClick={replay.live} disabled={replay.seq == null}>
        Live
      </button>
      {/* announced on pause or scrub, not on every tick while playing */}
      <span className="sr-only" role="status">
        {replay.error
          ? `Replay stopped: ${replay.error}`
          : replay.seq == null || replay.playing
            ? ""
            : `Showing step ${replay.seq} of ${maxSeq}`}
      </span>
      {replay.error ? <p className="replay-err">Replay stopped: {replay.error}</p> : null}
    </div>
  );
}
