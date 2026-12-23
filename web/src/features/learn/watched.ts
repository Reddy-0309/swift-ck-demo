export type Range = [number, number];

/**
 * Notes which stretches really played. A jump starts a new stretch, so skipped parts never count.
 * The service checks the total against its own clock.
 */
export class Watched {
  private ranges: Range[] = [];
  private at: number | null = null;

  tick(time: number, rate: number) {
    const step = this.at === null ? -1 : time - this.at;
    const last = this.ranges.at(-1);
    // The browser reports about four times a second, and once a second in a hidden tab.
    if (last && step >= 0 && step <= 1.5 * Math.max(1, rate)) last[1] = time;
    else this.ranges.push([time, time]);
    this.at = time;
  }

  stop() {
    this.at = null;
  }

  /** What was noted since the last call. */
  take(): Range[] {
    const out = this.ranges.filter(([a, b]) => b > a);
    this.ranges = this.at === null ? [] : [[this.at, this.at]];
    return out;
  }
}
