// Replay stepping (DASHBOARD_SPEC.md, "ReplayBar"). Pure logic, no React.

export type Speed = 1 | 2 | 4;
export const SPEEDS: Speed[] = [1, 2, 4];

/** Time between steps at 1x. One step is one audit record. */
export const BASE_STEP_MS = 400;

export function stepInterval(speed: Speed): number {
  return Math.round(BASE_STEP_MS / speed);
}

/** Next seq while playing; null once the end is reached (playing stops there). */
export function nextSeq(current: number | null, max: number): number | null {
  if (max < 1) return null;
  if (current == null) return 1;
  if (current >= max) return null;
  return current + 1;
}

/** Clamp a slider value to 1..max. */
export function clampSeq(v: number, max: number): number {
  if (!Number.isFinite(v)) return 1;
  return Math.min(Math.max(1, Math.round(v)), Math.max(1, max));
}

/**
 * Fetches the run at a seq with at most one request in flight. A request made while one is
 * in flight only moves the target; when the response lands, the newest target is fetched
 * next (intermediate steps are skipped). A response is never applied after `dispose`, nor
 * after `reset` when it was requested before it (a stale step must not reappear).
 */
export class ReplayLoader<T> {
  private target: number | null = null;
  private shown: number | null = null;
  private busy = false;
  private disposed = false;
  /** Bumped by reset(): responses from an older generation are dropped. */
  private gen = 0;

  constructor(
    private readonly load: (seq: number) => Promise<T>,
    private readonly onData: (seq: number, data: T) => void,
    private readonly onError: (e: unknown) => void = () => {},
  ) {}

  get inFlight(): boolean {
    return this.busy;
  }

  get pending(): number | null {
    return this.target;
  }

  request(seq: number): void {
    if (this.disposed) return;
    this.target = seq;
    if (!this.busy) void this.pump();
  }

  /** Forget what is shown, so the next request always fetches (used on "Live"). */
  reset(): void {
    this.gen += 1;
    this.target = null;
    this.shown = null;
  }

  dispose(): void {
    this.disposed = true;
  }

  private async pump(): Promise<void> {
    while (!this.disposed && this.target != null && this.target !== this.shown) {
      const seq = this.target;
      const gen = this.gen;
      this.busy = true;
      try {
        const data = await this.load(seq);
        if (this.disposed) return;
        if (gen !== this.gen) continue; // reset while in flight: drop it, fetch the new target if any
        this.shown = seq;
        this.onData(seq, data);
      } catch (e) {
        if (this.disposed) return;
        if (gen !== this.gen) continue;
        this.onError(e);
        this.target = this.shown;
        return;
      } finally {
        this.busy = false;
      }
    }
  }
}
