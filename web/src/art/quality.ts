/** How much is painted. Slow computers get less, and the download needs them too. */
export interface Quality {
  /** Picture points for one point of the page, at most. */
  sharp: number;
  /** In picture points, for large screens. */
  widest: number;
  /** Soft light around the streams. */
  halo: boolean;
  /** Bright drops in the whole stream, or only where they are cheap. */
  glints: boolean;
  /** Sharpness of the church in the morning. It is stone in soft light. */
  morning: number;
}
export const QUALITIES = {
  high: { sharp: 2, widest: 2560, halo: true, glints: true, morning: 0.8 },
  medium: { sharp: 1.25, widest: 1920, halo: true, glints: true, morning: 0.7 },
  low: { sharp: 1, widest: 1366, halo: false, glints: false, morning: 0.5 },
} satisfies Record<string, Quality>;
export type QualityName = keyof typeof QUALITIES;
const ORDER: readonly QualityName[] = ["high", "medium", "low"];

/** Saved in the browser. The settings screen will offer it. */
export const QUALITY_KEY = "splice.quality";

export function hasGraphicsChip(): boolean {
  const canvas = document.createElement("canvas");
  return !!canvas.getContext("webgl2", { failIfMajorPerformanceCaveat: true });
}

const PERIOD = 2;
const SLOW_PERIODS = 2;

/** Starts high, and goes one level down after two slow periods. */
export class QualityKeeper {
  name: QualityName;
  /** Frames a second, at most. Without a chip the processor paints every point. */
  readonly most: number;
  private readonly isAuto: boolean;
  private frames = 0;
  private since: number | null = null;
  private slow = 0;

  constructor(hasChip: boolean, wish: string | null) {
    this.most = hasChip ? 60 : 30;
    const fixed = ORDER.find((name) => name === wish);
    this.isAuto = fixed === undefined;
    this.name = fixed ?? (hasChip ? "high" : "low");
  }

  /** After a break, the time without frames must not count as slow. */
  rest(): void {
    this.since = null;
  }

  /** Call it for each frame, with the time in seconds. True if the level changed. */
  frame(now: number): boolean {
    if (this.since === null) {
      this.since = now;
      this.frames = 0;
      return false;
    }
    this.frames += 1;
    const time = now - this.since;
    if (time < PERIOD) {
      return false;
    }
    const isSlow = this.frames / time < this.most * 0.75;
    this.slow = isSlow ? this.slow + 1 : 0;
    this.since = now;
    this.frames = 0;
    const next = ORDER[ORDER.indexOf(this.name) + 1];
    if (!this.isAuto || this.slow < SLOW_PERIODS || next === undefined) {
      return false;
    }
    this.name = next;
    this.slow = 0;
    return true;
  }
}
