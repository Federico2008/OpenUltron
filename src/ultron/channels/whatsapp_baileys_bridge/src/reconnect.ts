/** Reconnection with backoff: 1 s, 2 s, 4 s ... up to 60 s. No Baileys here. */

const FIRST_MS = 1000;
const MAX_MS = 60000;

/** Delay before the reconnection number `attempt` (0 is the first one). */
export function reconnectDelay(attempt: number): number {
  return Math.min(MAX_MS, FIRST_MS * 2 ** Math.max(0, attempt));
}

/** At most one pending reconnection; none at all after stop(). */
export class Reconnector {
  private attempt = 0;
  private timer: any = null;
  private stopped = false;

  constructor(
    private readonly start: () => void,
    private readonly setTimer: (fn: () => void, ms: number) => any = setTimeout,
    private readonly clearTimer: (timer: any) => void = clearTimeout,
  ) {}

  schedule(): void {
    if (this.stopped || this.timer !== null) return;
    const delay = reconnectDelay(this.attempt);
    this.attempt += 1;
    this.timer = this.setTimer(() => {
      this.timer = null;
      if (!this.stopped) this.start();
    }, delay);
  }

  /** WhatsApp answered: the next failure starts again from the short delay. */
  reset(): void {
    this.attempt = 0;
  }

  /** The user disconnected or logged out: never reconnect from here on. */
  stop(): void {
    this.stopped = true;
    if (this.timer !== null) this.clearTimer(this.timer);
    this.timer = null;
  }
}
