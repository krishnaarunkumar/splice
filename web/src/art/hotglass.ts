/** Hot glass in a pane: the pool, the level that rises, and how it sets. */
import { blend, type Dye, heat } from "./colors.ts";
import type { Box } from "./panes.ts";
import {
  type Brush,
  clamp,
  fillWith,
  mix,
  newSheet,
  type Point,
  smooth,
  TURN,
} from "./tools.ts";

/** What is needed of a pane to paint in it. */
export interface PaneShape {
  path: Path2D;
  box: Box;
  middle: Point;
  pool: number;
  surface: (level: number) => number;
}

/** Seconds after a pane is safe on the disk. */
export const POUR = { spread: 0.85, cool: 1.75, set: 1.85, end: 2.35 };

/** How far below its surface the glass is still bright. */
const HOT_DEPTH = 0.11;

/** A soft round light. A picture costs much less than a gradient in every frame. */
export function glowPicture(color: string): HTMLCanvasElement {
  const g = newSheet(96, 96);
  fillWith(g, g.createRadialGradient(48, 48, 0, 48, 48, 48), [
    [0, `${color}b0`],
    [0.3, `${color}62`],
    [0.62, `${color}1e`],
    [1, `${color}00`],
  ]);
  g.fillRect(0, 0, 96, 96);
  return g.canvas;
}

/** A round pool with a soft, moving edge. */
function tracePool(g: Brush, x: number, y: number, r: number, uneven: number, phase: number) {
  const count = 14;
  const points = Array.from({ length: count }, (_, i): Point => {
    const a = (i * TURN) / count;
    const wave = 0.6 * Math.sin(a * 3 + phase) + 0.4 * Math.sin(a * 5 - phase * 1.4);
    const q = r * (1 + uneven * wave);
    return [x + q * Math.cos(a), y + q * Math.sin(a)];
  });
  const half = (i: number): Point => {
    const [a, b] = [points[i % count] as Point, points[(i + 1) % count] as Point];
    return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  };
  g.beginPath();
  g.moveTo(...half(count - 1));
  points.forEach((point, i) => g.quadraticCurveTo(...point, ...half(i)));
  g.closePath();
}

/** Browsers draw letters below one point badly, so they are painted large and shrunk. */
function letter(g: Brush, text: string, x: number, y: number, size: number, color: string) {
  g.save();
  g.translate(x, y);
  g.scale(size / 100, size / 100);
  g.font = '900 100px "Big Shoulders"';
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillStyle = color;
  g.fillText(text, 0, 0);
  g.restore();
}

export interface Pool {
  place: Point;
  size: number;
  /** From 0 to 1, while the stream arrives. */
  grown: number;
  phase: number;
  number: string;
}

/** Where the stream lands, with the number of its network. */
export function drawPool(g: Brush, pane: PaneShape, pool: Pool, dye: Dye): void {
  const [x, y] = pool.place;
  const r = pool.size * pool.grown;
  if (r < 0.004) {
    return;
  }
  g.save();
  g.clip(pane.path);
  tracePool(g, x, y, r * 1.16, 0.05, pool.phase);
  g.fillStyle = blend(dye.deep, "#000000", 0.25);
  g.fill();
  tracePool(g, x, y, r, 0.05, pool.phase);
  fillWith(g, g.createRadialGradient(x, y - r * 0.2, 0, x, y, r), [
    [0, "#fff3c9"],
    [0.5, blend(dye.light, "#ffd27a", 0.45)],
    [1, dye.main],
  ]);
  g.fill();
  if (pool.grown > 0.9) {
    letter(g, pool.number, x, y + r * 0.08, r * 1.5, "#1a0f08");
  }
  g.restore();
}

/** Glass that has arrived: from the surface at `level` down to what is already set. */
export function drawLevel(
  g: Brush,
  pane: PaneShape,
  saved: number,
  level: number,
  dye: Dye,
  phase: number,
): void {
  if (level - saved < 0.002) {
    return;
  }
  const { left, right } = pane.box;
  const top = pane.surface(level);
  const foot = saved > 0 ? pane.surface(saved) : pane.box.foot;
  const wave = Math.min(0.004, (foot - top) * 0.2);
  g.save();
  g.clip(pane.path);
  traceSurface(g, left, right, top, wave, phase);
  g.lineTo(right, foot);
  g.lineTo(left, foot);
  g.closePath();
  fillWith(g, g.createLinearGradient(0, top, 0, top + HOT_DEPTH), [
    [0, dye.light],
    [0.4, blend(dye.main, dye.light, 0.35)],
    [1, blend(dye.main, dye.deep, 0.3)],
  ]);
  g.fill();
  // Only the surface is hot. Orange mixed into blue glass would become grey.
  g.strokeStyle = "#ff9a3c";
  g.lineWidth = 0.02;
  traceSurface(g, left, right, top + 0.004, wave, phase);
  g.stroke();
  g.strokeStyle = "#ffe9ae";
  g.lineWidth = 0.008;
  traceSurface(g, left, right, top, wave, phase);
  g.stroke();
  g.restore();
}

function traceSurface(
  g: Brush,
  left: number,
  right: number,
  y: number,
  wave: number,
  phase: number,
): void {
  g.beginPath();
  for (let i = 0; i <= 8; i += 1) {
    g.lineTo(mix(left, right, i / 8), y + wave * Math.sin(phase + i * 1.1));
  }
}

/** Safe on the disk: the glass runs into every corner, glows, and cools from the edge. */
export function drawPour(
  g: Brush,
  pane: PaneShape,
  from: Point,
  age: number,
  dye: Dye,
  glow: HTMLCanvasElement,
  light: number,
): void {
  const { box, middle } = pane;
  const full = Math.hypot(box.right - box.left, box.foot - box.top) * 0.62;
  const spread = smooth((age / POUR.spread) * 0.5 + 0.5) * 2 - 1;
  const cold = clamp((age - 0.3) / POUR.cool);
  const x = mix(from[0], middle[0], spread);
  const y = mix(from[1], middle[1], spread);
  const r = mix(pane.pool, full * 1.2, spread);
  drawGlow(g, middle, full * 2.2, light * brightness(age), glow);
  g.save();
  g.globalAlpha = 1 - smooth((age - POUR.set) / (POUR.end - POUR.set));
  g.clip(pane.path);
  // The edge touches the cold stone first.
  fillWith(g, g.createRadialGradient(x, y, 0, x, y, Math.min(r, full)), [
    [0, heat(cold * 0.95, dye)],
    [0.45, heat(0.1 + cold * 1.1, dye)],
    [0.8, heat(0.26 + cold * 1.3, dye)],
    [1, heat(0.42 + cold * 1.4, dye)],
  ]);
  if (spread < 0.97) {
    tracePool(g, x, y, r, 0.11 * (1 - spread), 2 + age * 4);
    g.fill();
    g.strokeStyle = "#ffdf94";
    g.lineWidth = 0.007;
    g.stroke();
  } else {
    g.fillRect(box.left, box.top, box.right - box.left, box.foot - box.top);
  }
  drawFolds(g, x, y, r, full, age, cold);
  drawGleam(g, middle, full, age);
  g.restore();
}

/** Its light falls on the stone around it. */
function drawGlow(g: Brush, [x, y]: Point, r: number, light: number, glow: HTMLCanvasElement) {
  if (light > 0.01) {
    g.save();
    g.globalCompositeOperation = "lighter";
    g.globalAlpha = light * 0.75;
    g.drawImage(glow, x - r, y - r, r * 2, r * 2);
    g.restore();
  }
}

function brightness(age: number): number {
  return smooth(age / 0.35) * (1 - smooth(age - 0.55));
}

/** Folds in the thick glass, pulled outwards while it runs. */
function drawFolds(
  g: Brush,
  x: number,
  y: number,
  r: number,
  full: number,
  age: number,
  cold: number,
): void {
  if (cold >= 0.62) {
    return;
  }
  const before = g.globalAlpha;
  g.globalAlpha = before * (1 - cold / 0.62) * 0.34;
  for (let k = 0; k < 3; k += 1) {
    const d = r * (0.26 + 0.24 * k);
    g.strokeStyle = k % 2 ? "#d2580f" : "#fff3c6";
    g.lineWidth = full * (k % 2 ? 0.13 : 0.07);
    g.beginPath();
    g.ellipse(x, y, d, d * 0.8, k * 2.3 + x * 5 + age * 0.8, 0, 3.9);
    g.stroke();
  }
  g.globalAlpha = before;
}

/** One gleam when it sets. */
function drawGleam(g: Brush, [x, y]: Point, full: number, age: number): void {
  const way = (age - 1.45) / 0.55;
  if (way <= 0 || way >= 1) {
    return;
  }
  const shift = mix(-1.3, 1.3, way) * full;
  g.globalAlpha = 0.42 * Math.sin(way * Math.PI);
  g.strokeStyle = "#fff6dc";
  g.lineWidth = full * 0.18;
  g.beginPath();
  g.moveTo(x + shift - full * 0.5, y + full);
  g.lineTo(x + shift + full * 0.5, y - full);
  g.stroke();
}
