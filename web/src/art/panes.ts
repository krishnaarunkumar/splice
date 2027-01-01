/** Where the panes of the window lie. Radius 1, and 0,0 is the middle. */
import { at, clamp, mix, type Point, TURN } from "./tools.ts";

export interface Pane {
  /** From and to, as angles and as distances from the middle. */
  a0: number;
  a1: number;
  r0: number;
  r1: number;
}

/** With more panes than this, a round stone is in the middle. */
export const HEART_FROM = 6;
const HEART = 0.11;

/**
 * Rings in file order: from the middle outwards and clockwise. The panes are about
 * square, for any number of them.
 */
export function layPanes(count: number): Pane[] {
  const heart = count > HEART_FROM ? HEART : 0;
  const side = Math.sqrt((Math.PI * (1 - heart * heart)) / count);
  const rings = clamp(Math.round((1 - heart) / side), 1, count);
  const deep = (1 - heart) / rings;
  const middles = Array.from({ length: rings }, (_, ring) => heart + (ring + 0.5) * deep);
  const total = middles.reduce((sum, middle) => sum + middle, 0);
  const panes: Pane[] = [];
  let area = 0;
  middles.forEach((middle, ring) => {
    area += middle / total;
    const from = panes.length;
    const isLast = ring === rings - 1;
    const to = isLast ? count : Math.max(from + 1, Math.round(count * area));
    const r0 = heart + ring * deep;
    for (let i = 0; i < to - from; i += 1) {
      const step = TURN / (to - from);
      panes.push({ a0: i * step, a1: (i + 1) * step, r0, r1: r0 + deep });
    }
  });
  return panes;
}

/** The glass of one pane, with round outer corners, inside its stone bars. */
export function paneShape({ a0, a1, r0, r1 }: Pane): Path2D {
  const path = new Path2D();
  const [low, high] = [r0 + 0.0125, r1 - 0.0125];
  if (a1 - a0 > TURN * 0.99) {
    path.arc(0, 0, high, 0, TURN);
    return path;
  }
  // The bar has the same width everywhere, so its angle is larger near the middle.
  const bar = (r: number) => Math.min(0.0085 / Math.max(r, 0.03), (a1 - a0) * 0.3);
  const corner = Math.min((high - low) * 0.34, (a1 - a0) * high * 0.3);
  const below = high - corner;
  const round = (corner / high) * 0.95;
  const left = (r: number): Point => at(a0 + bar(r), r);
  const right = (r: number): Point => at(a1 - bar(r), r);
  const up = -Math.PI / 2; // canvas angles begin on the right
  path.moveTo(...left(low));
  path.lineTo(...left(below));
  path.quadraticCurveTo(...left(high), ...at(a0 + bar(high) + round, high));
  path.arc(0, 0, high, a0 + bar(high) + round + up, a1 - bar(high) - round + up);
  path.quadraticCurveTo(...right(high), ...right(below));
  path.lineTo(...right(low));
  path.arc(0, 0, low, a1 - bar(low) + up, a0 + bar(low) + up, true);
  path.closePath();
  return path;
}

/** A place in the pane. Both parts are from 0 to 1. */
export function inPane(pane: Pane, across: number, outwards: number): Point {
  return at(mix(pane.a0, pane.a1, across), mix(pane.r0, pane.r1, outwards));
}

export function middleOf(pane: Pane): Point {
  return inPane(pane, 0.5, 0.5);
}
/** The round pool that a stream runs into. */
export function poolSize({ a0, a1, r0, r1 }: Pane): number {
  const high = r1 - r0 - 0.025;
  return Math.min(high, ((a1 - a0) * (r0 + r1)) / 2) * 0.33;
}
export interface Box {
  left: number;
  top: number;
  right: number;
  foot: number;
}
export function boxOf(pane: Pane): Box {
  if (pane.a1 - pane.a0 > TURN * 0.99) {
    return { left: -pane.r1, top: -pane.r1, right: pane.r1, foot: pane.r1 };
  }
  const points = Array.from({ length: 9 }, (_, i) => i / 8).flatMap((across) => [
    inPane(pane, across, 0),
    inPane(pane, across, 1),
  ]);
  const xs = points.map(([x]) => x);
  const ys = points.map(([, y]) => y);
  return {
    left: Math.min(...xs),
    top: Math.min(...ys),
    right: Math.max(...xs),
    foot: Math.max(...ys),
  };
}

const SAMPLES = 24;

/**
 * How high the glass stands if `level` of the pane is full. A pane is wider at one
 * end, so half of its height is not half of its glass. Gives the y of the surface.
 */
export function surfaceOf(pane: Pane): (level: number) => number {
  const heights: number[] = [];
  for (let i = 0; i < SAMPLES; i += 1) {
    for (let k = 0; k < SAMPLES; k += 1) {
      const across = (i + 0.5) / SAMPLES;
      // Further out there is more glass, so these points must be closer together.
      const r = Math.sqrt(mix(pane.r0 ** 2, pane.r1 ** 2, (k + 0.5) / SAMPLES));
      heights.push(at(mix(pane.a0, pane.a1, across), r)[1]);
    }
  }
  heights.sort((a, b) => b - a);
  const { top, foot } = boxOf(pane);
  return (level) => {
    if (level <= 0) {
      return foot;
    }
    return level >= 1 ? top : (heights[Math.floor(level * heights.length)] ?? top);
  };
}

export function paneAt(panes: readonly Pane[], [x, y]: Point): number {
  const r = Math.hypot(x, y);
  const angle = (Math.atan2(x, -y) + TURN) % TURN;
  return panes.findIndex(
    ({ a0, a1, r0, r1 }) => r >= r0 && r < r1 && angle >= a0 && angle < a1,
  );
}
