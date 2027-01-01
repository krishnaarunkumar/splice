/** The church around the window, at night with a few candles. From the prototype. */
import type { Size, WindowPlace } from "./places.ts";
import { paintBricks, paintCandleGlow, stone } from "./stone.ts";
import { type Brush, disc, fillWith, randomFrom, TURN } from "./tools.ts";

const SIDES = [-1, 1];

const NIGHT = ["#050407d8", "#07050690", "#08050470"] as const;
const MORNING = ["#0a070a96", "#1009064a", "#0b070540"] as const;

export function paintChurch(
  g: Brush,
  size: Size,
  place: WindowPlace,
  isMorning = false,
): void {
  const row = size.height * 0.052;
  paintBricks(g, size.width, place.floor + row, row, randomFrom(3));
  paintArches(g, size, place);
  paintFrame(g, place);
  paintFloor(g, size, place);
  const span = Math.max(place.r * 1.55, size.width * 0.27);
  paintRibs(g, place, span);
  paintPillars(g, size, place, span);
  const air = isMorning ? MORNING : NIGHT;
  fillWith(g, g.createLinearGradient(0, 0, 0, size.height), [
    [0, air[0]],
    [0.55, air[1]],
    [1, air[2]],
  ]);
  g.fillRect(0, 0, size.width, size.height);
  paintCandles(g, size, place, span);
}

/** Blind arches below the window. */
function paintArches(g: Brush, size: Size, { x: middle, y, r, floor }: WindowPlace): void {
  const top = y + r * 1.13;
  const high = floor - top;
  const wide = Math.max(high * 0.62, 16);
  g.fillStyle = "#120d0a";
  g.strokeStyle = stone(0.66, 1.4);
  g.lineWidth = Math.max(1.5, high * 0.05);
  const first = middle - Math.round(size.width / wide) * wide;
  for (let x = first; x < size.width + wide; x += wide) {
    const [left, right] = [x + wide * 0.14, x + wide * 0.86];
    g.beginPath();
    g.moveTo(left, floor);
    g.lineTo(left, top + high * 0.5);
    g.quadraticCurveTo(left, top + high * 0.22, x + wide / 2, top + high * 0.08);
    g.quadraticCurveTo(right, top + high * 0.22, right, top + high * 0.5);
    g.lineTo(right, floor);
    g.fill();
    g.stroke();
  }
}

/** Ten rings of stone, each a little deeper in the wall. */
function paintFrame(g: Brush, { x, y, r }: WindowPlace): void {
  const light = [0.7, 0.3, 0.48];
  for (let ring = 9; ring >= 0; ring -= 1) {
    g.fillStyle = stone(light[ring % 3] ?? 0, 1.35);
    g.fill(disc(x, y, r * (1.1 + ring * 0.021)));
  }
}

/** Stone tiles that run towards us. */
function paintFloor(g: Brush, size: Size, { x, y, r, floor }: WindowPlace): void {
  const random = randomFrom(5);
  const deep = size.height - floor;
  const rows = 11;
  const vanishing = y + r * 0.55;
  const lineOf = (row: number) => floor + deep * (row / (rows - 1)) ** 1.9;
  const placeOf = (tile: number, line: number) =>
    x + (tile * r * 0.42 * (line - vanishing)) / (floor - vanishing);
  g.strokeStyle = "#0a0706";
  g.lineWidth = 1.2;
  for (let row = 0; row < rows; row += 1) {
    const [far, close] = [lineOf(row), lineOf(row + 1) + 1];
    for (let tile = -16; tile < 16; tile += 1) {
      const isLight = (row + tile) % 2 !== 0;
      g.fillStyle = stone(isLight ? random.range(0.4, 0.45) : random.range(0.26, 0.3));
      g.beginPath();
      g.moveTo(placeOf(tile, far), far);
      g.lineTo(placeOf(tile + 1, far), far);
      g.lineTo(placeOf(tile + 1, close), close);
      g.lineTo(placeOf(tile, close), close);
      g.closePath();
      g.fill();
      g.stroke();
    }
  }
}

/** The ribs of the vault above the window. */
function paintRibs(g: Brush, { x, y, r }: WindowPlace, span: number): void {
  const lines = [
    [0.1, 0.2],
    [0.075, 0.62],
    [0.03, 0.9],
  ] as const;
  g.lineCap = "round";
  for (const side of SIDES) {
    for (const [wide, light] of lines) {
      g.strokeStyle = stone(light, 1.35);
      g.lineWidth = r * wide;
      g.beginPath();
      g.moveTo(x + side * span, y - r * 0.5);
      g.quadraticCurveTo(x + side * span * 0.92, y - r * 1.2, x, y - r * 1.62);
      g.stroke();
    }
  }
}

function paintPillars(g: Brush, size: Size, place: WindowPlace, span: number): void {
  const deep = size.height - place.floor;
  for (const side of SIDES) {
    const far = place.x + side * span;
    const close = place.x + side * span * 1.52;
    paintPillar(g, far, place.r * 0.24, place.floor + deep * 0.18, side);
    paintPillar(g, close, place.r * 0.4, place.floor + deep * 0.75, side);
  }
}

/** A bundle of five round shafts on one foot. `side`: where it stands, left is -1. */
function paintPillar(g: Brush, x: number, wide: number, foot: number, side: number): void {
  const shafts = [
    [-0.36, 0.34],
    [0.36, 0.34],
    [-0.17, 0.42],
    [0.17, 0.42],
    [0, 0.46],
  ] as const;
  // The light comes from the window, so it falls on the inner side.
  const light = side < 0 ? [0.24, 0.52, 0.92, 0.34] : [0.34, 0.92, 0.52, 0.24];
  for (const [shift, part] of shafts) {
    const left = x + shift * wide - (part * wide) / 2;
    const paint = g.createLinearGradient(left, 0, left + part * wide, 0);
    fillWith(
      g,
      paint,
      light.map((value, i) => [i / 3, stone(value, 1.4)]),
    );
    g.fillRect(left, -5, part * wide, foot + 5);
  }
  g.fillStyle = stone(0.5, 1.4);
  g.fillRect(x - wide * 0.62, foot - wide * 0.3, wide * 1.24, wide * 0.3);
  g.fillStyle = stone(0.8, 1.4);
  g.fillRect(x - wide * 0.62, foot - wide * 0.3, wide * 1.24, 2.5);
}

/** Three on each side, and the light that they give. */
function paintCandles(g: Brush, size: Size, place: WindowPlace, span: number): void {
  const { x: middle, r, floor } = place;
  const deep = size.height - floor;
  const candles = SIDES.flatMap((side) =>
    [0, 1, 2].map((i) => ({
      x: middle + side * (span * 0.86 - i * r * 0.1),
      foot: floor + deep * 0.1 - i * 3,
      high: r * (0.1 + 0.04 * ((i * 2) % 3)),
    })),
  );
  for (const { x, foot, high } of candles) {
    paintCandleGlow(g, size, x, foot - high, r * 1.25);
  }
  const wide = r * 0.03;
  for (const { x, foot, high } of candles) {
    g.fillStyle = "#d8c7a2";
    g.fillRect(x - wide / 2, foot - high + wide, wide, high);
    g.fillStyle = "#fff0c0";
    g.beginPath();
    g.ellipse(x, foot - high, wide * 0.34, wide * 0.95, 0, 0, TURN);
    g.fill();
  }
}
