/** The empty window at night: dark glass, the moon behind it, and its light. */
import { inPane, layPanes, type Pane, paneShape } from "./panes.ts";
import { type Size, WIDE, type WindowPlace } from "./places.ts";
import {
  at,
  type Brush,
  disc,
  fillWith,
  newSheet,
  randomFrom,
  smooth,
  TURN,
} from "./tools.ts";

/** No file stands behind these. It is only how the window is built. */
const EMPTY_PANES = 84;
const RIM = 1.1;
const MOON = { x: 0.34, y: -0.36, r: 0.17 };

export function paintMoonWindow(g: Brush, { x, y, r }: WindowPlace): void {
  g.save();
  g.translate(x, y);
  g.scale(r, r);
  paintStoneFace(g, RIM);
  paintEmptyChannel(g);
  const panes = layPanes(EMPTY_PANES);
  const shapes = panes.map(paneShape);
  paintGlass(g, panes, shapes);
  for (const shape of shapes) {
    paintBars(g, shape);
  }
  paintHeart(g);
  g.restore();
}

/** Only what light comes through, without the stone. */
function paintGlass(g: Brush, panes: Pane[], shapes: Path2D[]): void {
  const glass = new Path2D();
  for (const shape of shapes) {
    glass.addPath(shape);
  }
  g.save();
  g.clip(glass);
  paintSky(g);
  panes.forEach((pane, i) => {
    const random = randomFrom(i + 1);
    for (let star = 0; star < 3; star += 1) {
      g.fillStyle = `rgba(226,234,255,${random.range(0.25, 0.75)})`;
      const place = inPane(pane, random.range(0.15, 0.85), random.range(0.15, 0.85));
      g.fill(disc(...place, random.range(0.0025, 0.0048)));
    }
  });
  paintMoon(g);
  g.restore();
}

/** The stone that holds the panes. */
export function paintStoneFace(g: Brush, rim: number): void {
  const random = randomFrom(11);
  fillWith(g, g.createRadialGradient(-0.3, 0.5, 0.1, 0, 0, 1.2), [
    [0, "#7d6a55"],
    [1, "#4a3f35"],
  ]);
  g.fill(disc(0, 0, rim));
  for (let i = 0; i < 1500; i += 1) {
    const [x, y] = at(random() * TURN, Math.sqrt(random()) * (rim - 0.02));
    g.fillStyle = random() < 0.5 ? "#0000001c" : "#ffffff12";
    g.fillRect(x, y, random.range(0.003, 0.02), random.range(0.002, 0.008));
  }
  g.strokeStyle = "#0008";
  g.lineWidth = 0.012;
  g.stroke(disc(0, 0, rim - 0.006));
}

/** The channel that the glass of a network will run through. */
function paintEmptyChannel(g: Brush): void {
  g.strokeStyle = "#130d0a";
  g.lineWidth = 0.027;
  g.stroke(disc(0, 0, 1.045));
}

function paintSky(g: Brush): void {
  fillWith(g, g.createLinearGradient(0, -1, 0, 1), [
    [0, "#0d1730"],
    [1, "#22355a"],
  ]);
  g.fillRect(-1, -1, 2, 2);
}

function paintMoon(g: Brush): void {
  const { x, y, r } = MOON;
  fillWith(g, g.createRadialGradient(x, y, r * 0.8, x, y, 1.25), [
    [0, "#dbe7ffa0"],
    [0.12, "#a9c3f255"],
    [0.45, "#7f9fd824"],
    [1, "#7f9fd800"],
  ]);
  g.fillRect(-1, -1, 2, 2);
  fillWith(g, g.createRadialGradient(x - r * 0.3, y - r * 0.3, 0, x, y, r), [
    [0, "#fffdf2"],
    [0.75, "#eef0ea"],
    [1, "#cfd9e8"],
  ]);
  g.fill(disc(x, y, r));
  g.fillStyle = "#b9c3d455";
  for (const [u, v, q] of [
    [-0.3, -0.1, 0.26],
    [0.28, 0.3, 0.2],
    [0.22, -0.42, 0.14],
  ] as const) {
    g.fill(disc(x + u * r, y + v * r, q * r));
  }
}

/** A dark line around the glass, and light on the stone beside it. */
function paintBars(g: Brush, shape: Path2D): void {
  g.save();
  g.translate(0.002, 0.0035);
  g.strokeStyle = "#b39b7d66";
  g.lineWidth = 0.011;
  g.stroke(shape);
  g.restore();
  g.strokeStyle = "#120c09";
  g.lineWidth = 0.009;
  g.stroke(shape);
}

export function paintHeart(g: Brush): void {
  g.fillStyle = "#8a7459";
  g.fill(disc(0, 0, 0.092));
  g.strokeStyle = "#1a120d";
  g.lineWidth = 0.008;
  g.stroke(disc(0, 0, 0.092));
  for (let i = 0; i < 6; i += 1) {
    const middle = (i * TURN) / 6;
    g.fillStyle = i % 2 ? "#a58c6c" : "#5c4c3b";
    g.beginPath();
    g.moveTo(...at(middle, 0.008));
    g.quadraticCurveTo(...at(middle - 0.6, 0.055), ...at(middle, 0.082));
    g.quadraticCurveTo(...at(middle + 0.6, 0.055), ...at(middle, 0.008));
    g.fill();
  }
}

const LIGHT_SIDE = 300;
const BEAM_SCALE = 3;
const BEAM_STRENGTH = 5;

/** The glass as a small picture. Everything between the panes stays dark. */
function paintLightPicture(count: number): HTMLCanvasElement {
  const g = newSheet(LIGHT_SIDE, LIGHT_SIDE);
  g.filter = "blur(2px)";
  const panes = layPanes(count);
  const sharp = newSheet(LIGHT_SIDE, LIGHT_SIDE);
  sharp.scale(LIGHT_SIDE / 2, LIGHT_SIDE / 2);
  sharp.translate(1, 1);
  paintGlass(sharp, panes, panes.map(paneShape));
  g.drawImage(sharp.canvas, 0, 0);
  return g.canvas;
}

/** What the moon throws through the window: through the air and onto the floor. */
export function paintMoonbeams(
  g: Brush,
  size: Size,
  place: WindowPlace,
  panes = EMPTY_PANES,
): void {
  const light = paintLightPicture(panes);
  g.save();
  // Not over the window itself, because it would look dusty.
  const outside = new Path2D();
  outside.rect(0, 0, size.width, size.height);
  outside.addPath(disc(place.x, place.y, place.r * RIM));
  g.clip(outside, "evenodd");
  paintAir(g, size, place, light);
  paintFloorLight(g, size, place, light);
  g.restore();
}

function paintAir(
  g: Brush,
  size: Size,
  { x, y, r }: WindowPlace,
  light: HTMLCanvasElement,
): void {
  fillWith(g, g.createRadialGradient(x, y, r * RIM, x, y, r * 2.4), [
    [0, "#9dbcf52e"],
    [0.3, "#8fb0ee14"],
    [1, "#8fb0ee00"],
  ]);
  g.fillRect(0, 0, size.width, size.height);
  // Forty very faint layers would lose their colour, because each one is rounded. So
  // they are put together brightly in a small picture, which is then laid on once.
  const beam = newSheet(size.width / BEAM_SCALE, size.height / BEAM_SCALE);
  beam.scale(1 / BEAM_SCALE, 1 / BEAM_SCALE);
  beam.globalCompositeOperation = "lighter";
  const steps = 40;
  for (let i = 4; i < steps; i += 1) {
    const way = i / steps;
    const wide = 2 * r * (1 + way * 1.3);
    beam.globalAlpha = (BEAM_STRENGTH / steps) * (1 - way * 0.7);
    const left = x - r * 1.5 * way - wide / 2;
    const top = y + (size.height - y) * 1.1 * way - wide / 2;
    beam.drawImage(light, left, top, wide, wide);
  }
  g.globalCompositeOperation = "screen";
  g.globalAlpha = 0.34;
  g.drawImage(beam.canvas, 0, 0, size.width, size.height);
}

/** The window lies upside down on the floor, and wider towards us. */
function paintFloorLight(
  g: Brush,
  size: Size,
  { x, r, floor }: WindowPlace,
  light: HTMLCanvasElement,
): void {
  const first = Math.ceil(floor);
  const deep = size.height - first;
  // Whole lines of the page that do not overlap. Otherwise stripes can be seen.
  const step = 1 / g.getTransform().a;
  for (let line = 0; line < deep; line += step) {
    const way = line / deep;
    const wide = 2 * r * (1.05 + 1.3 * way);
    g.globalAlpha = 0.95 * (1 - 0.2 * way) * smooth(way * 6);
    const from = (LIGHT_SIDE - 1) * (1 - way);
    const left = x - r * 0.8 * way - wide / 2;
    g.drawImage(light, 0, from, LIGHT_SIDE, 1, left, first + line, wide, step);
  }
}

/** The dark side behind the text. It is part of the picture, so it costs nothing. */
export function paintShade(g: Brush, { width, height }: Size): void {
  if (width < WIDE) {
    // The church ends softly, and the wall goes on below it.
    g.save();
    g.globalCompositeOperation = "destination-out";
    fillWith(g, g.createLinearGradient(0, height * 0.86, 0, height), [
      [0, "#0000"],
      [1, "#000"],
    ]);
    g.fillRect(0, height * 0.86, width, height * 0.14);
    g.restore();
    return;
  }
  fillWith(g, g.createLinearGradient(0, 0, width * 0.5, 0), [
    [0, "#080605d8"],
    [0.68, "#080605bc"],
    [1, "#08060500"],
  ]);
  g.fillRect(0, 0, width * 0.5, height);
}
