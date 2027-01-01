/** The stone wall and its light. Every screen has it, painted once for each size. */
import { type Size, WIDE } from "./places.ts";
import {
  at,
  type Brush,
  clamp,
  fillWith,
  newSheet,
  randomFrom,
  type Random,
  TURN,
} from "./tools.ts";

/** Stone in more or less light. `warm` is how yellow the light is. */
export function stone(light: number, warm = 1.3, alpha = 1): string {
  const base = [118, 104 - 4 * (warm - 1), 88 - 14 * (warm - 1)];
  const color = base.map((value) => Math.round(clamp(value * light, 0, 255)));
  return `rgba(${color.join(",")},${alpha})`;
}

export function paintBricks(
  g: Brush,
  width: number,
  bottom: number,
  row: number,
  random: Random,
): void {
  for (let y = -4; y < bottom; y += row) {
    for (let x = -random() * row * 2; x < width; ) {
      const wide = row * random.range(1.5, 2.6);
      paintBrick(g, x, y, wide, row, random.range(0.36, 0.47));
      x += wide;
    }
  }
}

function paintBrick(
  g: Brush,
  x: number,
  y: number,
  wide: number,
  high: number,
  light: number,
): void {
  g.fillStyle = stone(light);
  g.fillRect(x, y, wide, high);
  // Light from above on its upper edge, then the dark joints.
  g.fillStyle = stone(0.58, 1.3, 0.5);
  g.fillRect(x + 2, y + 1.5, wide - 3, 1.6);
  g.fillStyle = "#0b0807c0";
  g.fillRect(x, y + high - 1.6, wide, 1.8);
  g.fillRect(x + wide - 1.6, y, 1.8, high);
}

/** Warm light around a flame. */
export function paintCandleGlow(
  g: Brush,
  size: Size,
  x: number,
  y: number,
  reach: number,
): void {
  g.save();
  g.globalCompositeOperation = "screen";
  fillWith(g, g.createRadialGradient(x, y, 0, x, y, reach), [
    [0, "#ffb35a70"],
    [0.12, "#ff9a4033"],
    [1, "#ff8a3000"],
  ]);
  g.fillRect(0, 0, size.width, size.height);
  g.restore();
}

/** Screens without the window: the same wall, with light from a window beside it. */
export function paintCalmWall(g: Brush, size: Size): void {
  const { width, height } = size;
  const row = clamp(height * 0.075, 44, 72);
  paintBricks(g, width, height, row, randomFrom(7));
  paintColoredLight(g, size);
  for (const x of [-0.02, 1.02]) {
    paintCandleGlow(g, size, width * x, height * 1.04, Math.max(width, height) * 0.6);
  }
  // Darker towards the top and the middle, where the text is.
  fillWith(g, g.createLinearGradient(0, 0, 0, height), [
    [0, "#080605c4"],
    [0.5, "#08060594"],
    [1, "#08060570"],
  ]);
  g.fillRect(0, 0, width, height);
}

// The main colours of four networks. Here they are only light and mean nothing.
const GLASS = ["#2460cf", "#c91d33", "#f0a417", "#189663"];

/** What falls through a coloured window onto a wall: soft, slanted and faint. */
function paintColoredLight(g: Brush, { width, height }: Size): void {
  const side = 320;
  const light = newSheet(side, side);
  light.translate(side / 2, side / 2);
  light.filter = "blur(8px)";
  const rings = 4;
  for (let ring = 0; ring < rings; ring += 1) {
    const count = 7 + ring * 6;
    for (let i = 0; i < count; i += 1) {
      light.fillStyle = GLASS[(i * 7 + ring * 3 + Math.floor(i / 3)) % GLASS.length] ?? "";
      light.fill(paneOfLight(i / count, 0.88 / count, ring * 34 + 12, 30));
    }
  }
  // On a narrow page it lies behind the text, so it must be fainter there.
  const isNarrow = width < WIDE;
  const reach = isNarrow ? width * 1.5 : Math.max(width * 0.5, height * 0.9);
  g.save();
  g.globalCompositeOperation = "screen";
  g.globalAlpha = isNarrow ? 0.2 : 0.36;
  // Slanted, because the light comes from high up on the left.
  g.transform(1, 0.16, -0.42, 1, width * (isNarrow ? 1 : 0.9), height * 0.3);
  g.drawImage(light.canvas, -reach / 2, -reach / 2, reach, reach);
  g.restore();
}

function paneOfLight(from: number, part: number, inner: number, deep: number): Path2D {
  const path = new Path2D();
  const [a, b] = [from * TURN, (from + part) * TURN];
  path.moveTo(...at(a, inner));
  path.lineTo(...at(a, inner + deep));
  path.lineTo(...at(b, inner + deep));
  path.lineTo(...at(b, inner));
  path.closePath();
  return path;
}
