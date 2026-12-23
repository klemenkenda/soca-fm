// How finely the picture is drawn, by how fast this device is: lighter as soon as frames come late, finer again only
// after a good while, and each time more slowly, so that it does not go to and fro.

/** From fine to light: the share of the flakes, points of the flakes' canvas for one of the screen, frames for one
 *  painting of the snow, and the least time between two changes of the numbers, ms. */
export const LEVELS = [
  { flakes: 1, points: 1.5, every: 2, words: 40 },
  { flakes: 0.6, points: 1, every: 3, words: 80 },
  { flakes: 0.38, points: 0.75, every: 4, words: 130 },
  { flakes: 0.22, points: 0.5, every: 6, words: 200 },
] as const;

/** Longer than this between two frames is late, shorter is in time, ms. Between them nothing changes. */
const [LATE, FINE] = [25, 18.5];

export class Pace {
  level = 0;
  private mean = 16.7;
  private good = 0;
  private wait = 6000;
  private since = 0;
  /** Tells how long the last frame took; true when the level has changed. */
  frame(ms: number): boolean {
    // a long pause is no slow device: a hidden tab, or the page while it loads
    if (ms > 400) return false;
    this.mean += (ms - this.mean) * 0.12;
    this.since += ms;
    this.good = this.mean < FINE ? this.good + ms : 0;
    if (this.mean > LATE && this.since > 350 && this.level < LEVELS.length - 1) {
      this.level++;
      this.since = 0;
      return true;
    }
    if (this.good > this.wait && this.level > 0) {
      this.level--;
      this.since = this.good = 0;
      this.wait = Math.min(60_000, this.wait * 2);
      return true;
    }
    return false;
  }
}

/** One for the page: the picture measures, and the numbers beside it follow. */
export const pace = new Pace();
