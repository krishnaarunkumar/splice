/** Small helpers for painting. Taken over from the prototype in docs/design. */

export const TURN = Math.PI * 2;

export type Brush = CanvasRenderingContext2D;
export type Point = [number, number];

export function clamp(value: number, low = 0, high = 1): number {
  return Math.min(high, Math.max(low, value));
}
export function mix(from: number, to: number, part: number): number {
  return from + (to - from) * part;
}
export function smooth(value: number): number {
  const x = clamp(value);
  return x * x * (3 - 2 * x);
}

/** A place on a circle around 0,0. Angle 0 is at the top, and it runs clockwise. */
export function at(angle: number, radius: number): Point {
  return [radius * Math.sin(angle), -radius * Math.cos(angle)];
}
export function disc(x: number, y: number, radius: number): Path2D {
  const path = new Path2D();
  path.arc(x, y, radius, 0, TURN);
  return path;
}

export interface Random {
  (): number;
  range(low: number, high: number): number;
}

/** Always the same numbers for the same seed, so that the wall never changes. */
export function randomFrom(seed: number): Random {
  let state = seed | 0;
  const next = () => {
    // mulberry32
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return Object.assign(next, {
    range: (low: number, high: number) => low + next() * (high - low),
  });
}

export interface FileRandom extends Random {
  /** Both ends can come. */
  whole(low: number, high: number): number;
  pick<T>(from: readonly T[]): T;
}

/** Numbers that only depend on the SHA-256 of a file. All of its digits count. */
export function randomOfFile(sha256: string): FileRandom {
  let [a, b, c, d] = [0x9e3779b9 | 0, 0x243f6a88 | 0, 0xb7e15162 | 0, 1];
  const next = () => {
    // sfc32
    const t = (((a + b) | 0) + d) | 0;
    d = (d + 1) | 0;
    a = b ^ (b >>> 9);
    b = (c + (c << 3)) | 0;
    c = (c << 21) | (c >>> 11);
    c = (c + t) | 0;
    return (t >>> 0) / 4294967296;
  };
  for (const word of sha256.match(/.{8}/g) ?? []) {
    const value = Number.parseInt(word, 16) | 0;
    a ^= value;
    b = (b + value) | 0;
    for (let i = 0; i < 6; i += 1) {
      next();
    }
  }
  return Object.assign(next, {
    range: (low: number, high: number) => low + next() * (high - low),
    whole: (low: number, high: number) => low + Math.floor(next() * (high - low + 1)),
    pick: <T>(from: readonly T[]) => from[Math.floor(next() * from.length)] as T,
  });
}

/** A picture that is not on the page, to paint with. */
export function newSheet(width: number, height: number): Brush {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width));
  canvas.height = Math.max(1, Math.round(height));
  return brushOf(canvas);
}
export function brushOf(canvas: HTMLCanvasElement): Brush {
  const brush = canvas.getContext("2d");
  if (!brush) {
    throw new Error("This browser cannot paint.");
  }
  return brush;
}

/** Gives a canvas its place on the page. Painting then uses the points of the page. */
export function resize(
  canvas: HTMLCanvasElement,
  place: { x: number; y: number; width: number; height: number },
  scale: number,
): Brush {
  canvas.width = Math.round(place.width * scale);
  canvas.height = Math.round(place.height * scale);
  Object.assign(canvas.style, {
    left: `${place.x}px`,
    top: `${place.y}px`,
    width: `${place.width}px`,
    height: `${place.height}px`,
  });
  const g = brushOf(canvas);
  g.scale(scale, scale);
  return g;
}

/** Colours with their places, such as [0, "#000"], [1, "#fff"]. */
export type Stops = [number, string][];
export function fillWith(g: Brush, paint: CanvasGradient, stops: Stops): void {
  for (const [place, color] of stops) {
    paint.addColorStop(place, color);
  }
  g.fillStyle = paint;
}
