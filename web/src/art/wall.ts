/** The wall with the window while downloading. A pane is painted only if it changed. */
import { paintChurch } from "./church.ts";
import { blend, type Dye } from "./colors.ts";
import type { PaneShape } from "./hotglass.ts";
import {
  boxOf,
  HEART_FROM,
  inPane,
  middleOf,
  type Pane,
  paneShape,
  poolSize,
  surfaceOf,
} from "./panes.ts";
import { paintHeart, paintStoneFace } from "./moonlight.ts";
import { HEADER, placeWindow, type Size, WIDE, type WindowPlace } from "./places.ts";
import { type GlassPlace, laneOf, laneWidth, rimFor } from "./rim.ts";
import { type Brush, clamp, disc, fillWith, newSheet, randomFrom, TURN } from "./tools.ts";

export function shapeOf(pane: Pane): PaneShape {
  return {
    path: paneShape(pane),
    box: boxOf(pane),
    middle: middleOf(pane),
    pool: poolSize(pane),
    surface: surfaceOf(pane),
  };
}

/** The church that the window belongs to. We stand so close that we see little of it. */
export function churchBehind(size: Size, glass: GlassPlace): WindowPlace {
  if (size.width >= WIDE) {
    return placeWindow(size);
  }
  const r = glass.R * 0.8;
  const y = glass.y - glass.R * 0.1;
  return { x: glass.x, y, r, floor: Math.min(y + r * 1.3, size.height * 0.9) };
}

/** Everything but the panes. Each network has a channel, lightly in its colour. */
export function paintWall(
  g: Brush,
  size: Size,
  glass: GlassPlace,
  dyes: readonly Dye[],
): void {
  const networks = dyes.length;
  const place = churchBehind(size, glass);
  const zoom = glass.R / place.r;
  g.save();
  g.translate(glass.x - place.x * zoom, glass.y - place.y * zoom);
  g.scale(zoom, zoom);
  paintChurch(g, size, place);
  g.restore();
  paintTextShade(g, size);
  g.save();
  g.translate(glass.x, glass.y);
  g.scale(glass.R, glass.R);
  paintStoneFace(g, rimFor(networks));
  const lane = laneWidth(networks);
  for (const [i, dye] of dyes.entries()) {
    const circle = disc(0, 0, laneOf(i, networks, size.width < WIDE));
    g.strokeStyle = "#130d0a";
    g.lineWidth = lane * 0.72;
    g.stroke(circle);
    g.strokeStyle = blend(dye.deep, "#130d0a", 0.62);
    g.lineWidth = lane * 0.46;
    g.stroke(circle);
  }
  g.restore();
}

/** A dark side behind the text, as in the prototype. */
export function paintTextShade(g: Brush, { width, height }: Size): void {
  const isNarrow = width < WIDE;
  const [w, h] = isNarrow
    ? [width, HEADER + (height - HEADER) * 0.56]
    : [width * 0.46, height];
  fillWith(g, g.createLinearGradient(0, 0, isNarrow ? 0 : w, isNarrow ? h : 0), [
    [0, "#080605e8"],
    [isNarrow ? 0.68 : 0.52, "#080605c8"],
    [1, "#08060500"],
  ]);
  g.fillRect(0, 0, w, h);
}

/** The stone bars around the panes, and the round stone in the middle. */
export function paintBarsOf(g: Brush, shapes: readonly PaneShape[]): void {
  for (const { path } of shapes) {
    g.save();
    g.translate(0.002, 0.0035);
    g.strokeStyle = "#b39b7d66";
    g.lineWidth = 0.011;
    g.stroke(path);
    g.restore();
    g.strokeStyle = "#120c09";
    g.lineWidth = 0.009;
    g.stroke(path);
  }
  if (shapes.length > HEART_FROM) {
    paintHeart(g);
  }
}

export interface RestingPane {
  index: number;
  /** How much of it is set glass, from 0 to 1. */
  saved: number;
  dye: Dye;
  /** The colour of a network that left it unfinished. */
  back: string | null;
  /** The edge of a pane that was read again. null: not yet. */
  edge: string | null;
  /** Only after a wrong checksum. */
  crack: Path2D | null;
}

export function paintPane(
  g: Brush,
  pane: Pane,
  shape: PaneShape,
  look: RestingPane,
): void {
  const { box, path } = shape;
  const [wide, high] = [box.right - box.left + 0.02, box.foot - box.top + 0.02];
  g.save();
  g.clip(path);
  if (look.saved < 1) {
    paintNightSky(g, pane, look.index);
  }
  if (look.saved > 0) {
    g.save();
    g.beginPath();
    g.rect(box.left - 0.01, shape.surface(look.saved) - 0.01, wide, high);
    g.clip();
    paintSetGlass(g, pane, shape, look, wide, high);
    g.restore();
  }
  g.strokeStyle = "#0006";
  g.lineWidth = 0.022;
  g.stroke(path);
  if (look.back) {
    g.strokeStyle = look.back;
    g.lineWidth = 0.022;
    g.setLineDash([0.022, 0.016]);
    g.stroke(path);
  }
  if (look.crack) {
    g.strokeStyle = "#07060a";
    g.lineWidth = 0.0065;
    g.stroke(look.crack);
    g.strokeStyle = "#ffffff70";
    g.lineWidth = 0.002;
    g.translate(0.003, 0.003);
    g.stroke(look.crack);
  }
  g.restore();
  g.strokeStyle = look.edge ?? "#120c09";
  g.lineWidth = look.edge ? 0.0085 : 0.007;
  g.stroke(path);
}

function paintNightSky(g: Brush, pane: Pane, index: number): void {
  fillWith(g, g.createLinearGradient(0, -1, 0, 1), [
    [0, "#101a30"],
    [1, "#2a3c58"],
  ]);
  g.fillRect(-1, -1, 2, 2);
  const random = randomFrom(index + 1);
  // A file in one piece has the whole sky.
  const area = ((pane.a1 - pane.a0) * (pane.r1 ** 2 - pane.r0 ** 2)) / 2;
  const stars = clamp(Math.round(area * 25), 3, 70);
  for (let star = 0; star < stars; star += 1) {
    g.fillStyle = `rgba(226,234,255,${random.range(0.25, 0.75)})`;
    const place = inPane(pane, random.range(0.1, 0.9), random.range(0.1, 0.9));
    g.fill(disc(...place, random.range(0.0022, 0.0038)));
  }
}

const GRAIN = 900;

/** Cold glass. Hand-made, so no two panes have quite the same colour. */
function paintSetGlass(
  g: Brush,
  pane: Pane,
  { box, middle: [x, y] }: PaneShape,
  { index, dye }: RestingPane,
  wide: number,
  high: number,
): void {
  const vary = ((index * 7919) % 13) / 13 - 0.5;
  const color = blend(dye.main, vary > 0 ? dye.light : dye.deep, Math.abs(vary) * 0.6);
  const reach = (pane.r1 - pane.r0) * 0.95;
  const light = g.createRadialGradient(
    x - reach * 0.2, y - reach * 0.25, 0, x, y, reach,
  ); // prettier-ignore
  fillWith(g, light, [
    [0, blend(color, "#ffffff", 0.1)],
    [0.55, blend(color, "#0a0808", 0.2)],
    [1, blend(color, "#0a0808", 0.5)],
  ]);
  g.fillRect(box.left - 0.01, box.top - 0.01, wide, high);
  g.globalCompositeOperation = "overlay";
  g.globalAlpha = 0.8;
  const from = [GRAIN * (((index * 37) % 5) * 0.13), GRAIN * (((index * 17) % 6) * 0.1)];
  g.drawImage(
    grain(), from[0] ?? 0, from[1] ?? 0, 300, 300,
    box.left - 0.01, box.top - 0.01, wide, wide + high,
  ); // prettier-ignore
  if (dye.pattern > 0) {
    g.globalCompositeOperation = "source-over";
    paintPattern(g, dye, box.left - 0.01, box.top - 0.01, wide, high);
  }
}

const GAP = 0.036;

/** Painted into the glass: stripes, dots, or a net. They run through all panes. */
function paintPattern(
  g: Brush,
  dye: Dye,
  left: number,
  top: number,
  wide: number,
  high: number,
): void {
  g.globalAlpha = 0.75;
  g.strokeStyle = g.fillStyle = dye.pale;
  g.lineWidth = 0.008;
  const lines = new Path2D();
  const first = (from: number) => Math.floor(from / GAP) * GAP;
  if (dye.pattern === 2) {
    for (let x = first(left); x < left + wide; x += GAP) {
      for (let y = first(top); y < top + high; y += GAP) {
        lines.addPath(disc(x, y, 0.0075));
      }
    }
    g.fill(lines);
    return;
  }
  for (let x = first(left - top - high); x < left + wide - top; x += GAP) {
    lines.moveTo(x + top, top);
    lines.lineTo(x + top + high, top + high);
  }
  if (dye.pattern === 3) {
    for (let x = first(left + top); x < left + wide + top + high; x += GAP) {
      lines.moveTo(x - top, top);
      lines.lineTo(x - top - high, top + high);
    }
  }
  g.stroke(lines);
}

/** The pattern in hand-made glass. */
let grainPicture: HTMLCanvasElement | null = null;

/** Uneven, streaky glass with small bubbles, in grey. It is laid over the colours. */
export function grain(): HTMLCanvasElement {
  if (grainPicture) {
    return grainPicture;
  }
  const g = newSheet(GRAIN, GRAIN);
  const random = randomFrom(99);
  g.fillStyle = "#808080";
  g.fillRect(0, 0, GRAIN, GRAIN);
  g.filter = `blur(${GRAIN / 170}px)`;
  for (let i = 0; i < 620; i += 1) {
    const [x, y] = [random() * GRAIN, random() * GRAIN];
    const long = GRAIN * random.range(0.03, 0.16);
    const angle = random.range(-0.5, 0.5) + (i % 3 ? 0 : 1.4);
    const [dx, dy] = [long * Math.cos(angle), long * Math.sin(angle)];
    g.strokeStyle = random() < 0.5 ? "#ffffff30" : "#00000038";
    g.lineWidth = GRAIN * random.range(0.002, 0.011);
    g.beginPath();
    g.moveTo(x, y);
    const bend = random.range(-9, 9);
    g.quadraticCurveTo(x + dx / 2 + bend, y + dy / 2, x + dx, y + dy);
    g.stroke();
  }
  g.filter = "none";
  for (let i = 0; i < 340; i += 1) {
    g.fillStyle = random() < 0.6 ? "#ffffff66" : "#00000055";
    const r = GRAIN * random.range(0.0006, 0.0022);
    g.beginPath();
    g.arc(random() * GRAIN, random() * GRAIN, r, 0, TURN);
    g.fill();
  }
  grainPicture = g.canvas;
  return grainPicture;
}
