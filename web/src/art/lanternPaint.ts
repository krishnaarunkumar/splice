/** The small window of the link checker, its lanterns and their light. */
import type { GlassState, Lantern } from "../shownLanterns.ts";
import { shortName } from "../words.ts";
import { paintChurch } from "./church.ts";
import { blend, type Dye } from "./colors.ts";
import { glowPicture, type PaneShape } from "./hotglass.ts";
import type { Flame } from "./lanternMotion.ts";
import { hangAt } from "./lanternMotion.ts";
import { paintMoonbeams, paintShade, paintStoneFace } from "./moonlight.ts";
import { layPanes } from "./panes.ts";
import { NARROW_CHECKER, type Size, WIDE, type WindowPlace } from "./places.ts";
import {
  at,
  type Brush,
  clamp,
  disc,
  fillWith,
  mix,
  newSheet,
  type Point,
  randomFrom,
  smooth,
  TURN,
} from "./tools.ts";
import { grain, paintBarsOf, shapeOf } from "./wall.ts";

/** No file stands behind these either. */
const PANES = layPanes(12).map(shapeOf);
const GLASS = new Path2D();
for (const { path } of PANES) {
  GLASS.addPath(path);
}
const MISSING = PANES[6] as PaneShape;
/** From the middle of the window to a lantern, if the radius is 1. */
const HANGS = 1.86;
const MOONLIGHT = 0.4;

/** The picture ends here. On a narrow page the form is below it. */
export function pictureHeight({ width, height }: Size): number {
  return width < WIDE ? NARROW_CHECKER : height;
}

/** Everything that does not move. */
export function paintLanternRoom(g: Brush, page: Size, place: WindowPlace): void {
  const size = { ...page, height: pictureHeight(page) };
  paintChurch(g, size, place);
  const moon = newSheet(size.width / 2, size.height / 2);
  moon.scale(0.5, 0.5);
  paintMoonbeams(moon, size, place, PANES.length);
  g.globalAlpha = MOONLIGHT;
  g.globalCompositeOperation = "screen";
  g.drawImage(moon.canvas, 0, 0, size.width, size.height);
  g.globalAlpha = 1;
  g.globalCompositeOperation = "source-over";
  onGlass(g, place, () => {
    paintStoneFace(g, 1.1);
    paintDarkGlass(g);
    paintBarsOf(g, PANES);
  });
  paintShade(g, size);
}

function onGlass(g: Brush, { x, y, r }: WindowPlace, paint: () => void): void {
  g.save();
  g.translate(x, y);
  g.scale(r, r);
  paint();
  g.restore();
}

function paintDarkGlass(g: Brush): void {
  g.save();
  g.clip(GLASS);
  fillWith(g, g.createLinearGradient(-0.6, -1, 0.5, 1), [
    [0, "#1d2940"],
    [0.45, "#101827"],
    [1, "#0a0f19"],
  ]);
  g.fillRect(-1, -1, 2, 2);
  g.globalCompositeOperation = "overlay";
  g.globalAlpha = 0.5;
  g.drawImage(grain(), -1, -1, 2, 2);
  g.restore();
}

const glows = new Map<string, HTMLCanvasElement>();

/** Painted once for each colour. */
function drawGlow(g: Brush, color: string, x: number, y: number, r: number, high = r): void {
  let picture = glows.get(color);
  if (!picture) {
    picture = glowPicture(color);
    glows.set(color, picture);
  }
  g.drawImage(picture, x - r, y - high, r * 2, high * 2);
}

export interface LanternPicture {
  place: WindowPlace;
  size: Size;
  lanterns: readonly Lantern[];
  flames: readonly Flame[];
}

const WARM = "#ffe3a6";

/** All the light in the room. What lies behind is painted first. */
export function drawLight(g: Brush, picture: LanternPicture): void {
  const { place, lanterns, flames } = picture;
  g.globalCompositeOperation = "lighter";
  lanterns.forEach(({ dye }, i) => {
    const flame = flames[i];
    if (flame && flame.through > 0) {
      drawFloorLight(g, picture, flame, i, dye);
    }
  });
  onGlass(g, place, () => {
    g.clip(GLASS);
    lanterns.forEach(({ dye }, i) => {
      const flame = flames[i];
      if (flame && flame.beam > 0) {
        drawSpot(g, flame, dye, lanterns.length);
      }
    });
  });
  lanterns.forEach(({ dye }, i) => {
    const flame = flames[i];
    if (flame && flame.beam > 0) {
      drawBeam(g, picture, flame, i, dye);
    }
  });
  g.globalCompositeOperation = "source-over";
  g.globalAlpha = 1;
}

/** Where the light of a network meets the glass. It fills more of it when it passes. */
function drawSpot(g: Brush, flame: Flame, dye: Dye, count: number): void {
  const { x, y, beam, reach, through, wide, white } = flame;
  if (wide > 0) {
    g.globalAlpha = wide * through * (1 - white);
    g.fillStyle = `${dye.main}b0`;
    g.fillRect(-1, -1, 2, 2);
  }
  g.globalAlpha = beam * smooth(reach * 2 - 1);
  const apart = Math.min(0.5, 1.6 / count);
  const r = mix(0.34, mix(apart, 1.3, Math.max(wide, white)), through);
  drawGlow(g, blend(dye.light, WARM, white), x, y, r);
  drawGlow(g, blend(dye.pale, WARM, white), x, y, r * 0.45);
}

function lanternPlace({ x, y, r }: WindowPlace, index: number, count: number): Point {
  const [dx, dy] = at(hangAt(index, count), HANGS * r);
  return [x + dx, y + dy];
}

/** A thin ray that becomes a little wider. */
function drawBeam(
  g: Brush,
  { place, lanterns }: LanternPicture,
  flame: Flame,
  index: number,
  dye: Dye,
): void {
  const from = lanternPlace(place, index, lanterns.length);
  const end: Point = [place.x + flame.x * place.r, place.y + flame.y * place.r];
  const to: Point = [mix(from[0], end[0], flame.reach), mix(from[1], end[1], flame.reach)];
  g.globalAlpha = flame.beam;
  const color = blend(dye.light, WARM, flame.white);
  fillWith(g, g.createLinearGradient(...from, ...to), [
    [0, `${color}d0`],
    [1, `${color}58`],
  ]);
  const wide = place.r * 0.075 * flame.reach;
  traceRay(g, from, to, place.r * 0.012, wide);
  g.fill();
  g.fillStyle = `${blend(dye.pale, WARM, flame.white)}70`;
  traceRay(g, from, to, place.r * 0.006, wide * 0.3);
  g.fill();
}

function traceRay(g: Brush, from: Point, to: Point, start: number, end: number): void {
  const long = Math.hypot(to[0] - from[0], to[1] - from[1]) || 1;
  const [u, v] = [(to[1] - from[1]) / long, (from[0] - to[0]) / long];
  g.beginPath();
  g.moveTo(from[0] + u * start, from[1] + v * start);
  g.lineTo(to[0] + u * end, to[1] + v * end);
  g.lineTo(to[0] - u * end, to[1] - v * end);
  g.lineTo(from[0] - u * start, from[1] - v * start);
  g.closePath();
}

interface FloorSpot {
  x: number;
  y: number;
  wide: number;
  high: number;
}

/** Light from the left lands on the right, because every ray crosses the window. */
function floorSpot(
  { place, size, lanterns }: LanternPicture,
  index: number,
  white: number,
): FloorSpot {
  const count = lanterns.length;
  const { x, r, floor } = place;
  const gap = Math.min(r * 1.5, (r * 4.6) / count);
  const wide = count === 1 ? r * 1.7 : Math.min(r, Math.max(gap * 0.6, r * 0.35));
  const all = whiteSpot(place, size);
  const own = x + ((count - 1) / 2 - index) * gap;
  const y = floor + (pictureHeight(size) - floor) * 0.42;
  return {
    x: mix(own, all.x, white),
    y: mix(y, all.y, white),
    wide: mix(wide, all.wide, white),
    high: mix(wide * 0.36, all.high, white),
  };
}

function whiteSpot({ x, r, floor }: WindowPlace, size: Size): FloorSpot {
  const isNarrow = size.width < WIDE;
  const wide = r * (isNarrow ? 2.9 : 2.25);
  const y = floor + (pictureHeight(size) - floor) * (isNarrow ? 0.43 : 0.45);
  return { x, y, wide, high: wide * (isNarrow ? 0.26 : 0.31) };
}

function drawFloorLight(
  g: Brush,
  picture: LanternPicture,
  { through, white, x, y }: Flame,
  index: number,
  dye: Dye,
): void {
  const { place } = picture;
  const spot = floorSpot(picture, index, white);
  const color = blend(dye.light, WARM, white);
  const from: Point = [place.x + x * place.r * 0.6, place.y + y * place.r * 0.6];
  const to: Point = [spot.x, mix(from[1], spot.y, through)];
  g.save();
  // Beside the window it is seen in the air, but it would only blind on the glass.
  const outside = new Path2D();
  outside.rect(0, 0, picture.size.width, pictureHeight(picture.size));
  outside.addPath(disc(place.x, place.y, place.r * 1.09));
  g.clip(outside, "evenodd");
  g.globalAlpha = through * mix(1, 0.6, white);
  fillWith(g, g.createLinearGradient(...from, ...to), [
    [0, `${color}00`],
    [0.35, `${color}40`],
    [1, `${color}14`],
  ]);
  traceRay(g, from, to, place.r * 0.3, spot.wide * 0.72);
  g.fill();
  g.restore();
  g.globalAlpha = smooth(through * 2 - 1);
  drawGlow(g, color, spot.x, spot.y, spot.wide * 1.25, spot.high * 1.25);
  drawGlow(g, blend(dye.main, WARM, white), spot.x, spot.y, spot.wide, spot.high);
}

const INK = "#221605";

/** One light from all of them, with the file in it. It is bright enough to read. */
export function drawWhiteLight(
  g: Brush,
  place: WindowPlace,
  size: Size,
  strength: number,
  file: { name: string; size: string } | null,
): void {
  if (strength <= 0) {
    return;
  }
  onGlass(g, place, () => {
    g.save();
    g.clip(GLASS);
    g.globalAlpha = strength;
    fillWith(g, g.createRadialGradient(0, 0, 0, 0, 0, 1.05), [
      [0, "#fffdf3"],
      [0.45, "#ffeec4f0"],
      [1, "#eebb6a90"],
    ]);
    g.fillRect(-1, -1, 2, 2);
    g.restore();
  });
  const { x, y, wide, high } = whiteSpot(place, size);
  g.save();
  g.translate(x, y);
  g.globalAlpha = strength;
  g.save();
  g.scale(1, high / wide);
  fillWith(g, g.createRadialGradient(0, 0, 0, 0, 0, wide), [
    [0, "#fffaf0"],
    [0.66, "#fff0ccf4"],
    [0.82, "#ffdf9c88"],
    [1, "#ffcf7a00"],
  ]);
  g.fillRect(-wide, -wide, wide * 2, wide * 2);
  g.restore();
  if (file) {
    g.globalAlpha = smooth(strength * 2 - 1);
    drawFile(g, file, wide * 1.42, high);
  }
  g.restore();
}

function drawFile(g: Brush, file: { name: string; size: string }, room: number, high: number) {
  g.fillStyle = INK;
  g.textAlign = "center";
  g.textBaseline = "middle";
  const large = clamp(high * 0.42, 17, 34);
  g.font = `800 ${large}px "Big Shoulders"`;
  // A little smaller first, and only then without its middle.
  const fit = clamp(room / g.measureText(file.name).width, 0.78, 1);
  g.font = `800 ${Math.max(large * fit, 16)}px "Big Shoulders"`;
  g.fillText(fitting(g, file.name, room), 0, file.size ? -high * 0.17 : 0);
  g.font = `600 ${clamp(high * 0.24, 13, 20)}px "Overpass"`;
  g.fillText(file.size, 0, high * 0.27);
}

function fitting(g: Brush, text: string, room: number): string {
  let longest = [...text].length;
  let short = text;
  while (g.measureText(short).width > room && longest > 6) {
    longest -= 1;
    short = shortName(text, longest);
  }
  return short;
}

/** A dark iron lantern on a chain, with coloured glass. */
export function drawLanterns(g: Brush, { place, lanterns, flames, size }: LanternPicture): void {
  const count = lanterns.length;
  const s = clamp(place.r * 0.15, 9, 26) * (count > 7 ? 0.8 : 1);
  lanterns.forEach((lantern, i) => {
    const [x, y] = lanternPlace(place, i, count);
    drawLantern(g, x, y, s, lantern.dye, flames[i]?.glow ?? 0);
  });
  const font = clamp(place.r * 0.125, 12.5, 17);
  g.font = `600 ${font}px "Overpass"`;
  g.textAlign = "center";
  g.textBaseline = "top";
  g.lineJoin = "round";
  lanterns.forEach(({ label }, i) => {
    const [x, y] = lanternPlace(place, i, count);
    const beside = [i - 1, i + 1]
      .filter((next) => next >= 0 && next < count)
      .map((next) => {
        const [nextX, nextY] = lanternPlace(place, next, count);
        const away = Math.abs(nextX - x);
        if (Math.abs(nextY - y) < font * 1.35) {
          return away - 8;
        }
        // A higher one and its name are above this name. A lower one is beside it.
        return nextY < y ? size.width : 2 * (away - s);
      });
    const toEdge = 2 * Math.min(x, size.width - x) - 8;
    const room = Math.min(size.width * 0.3, toEdge, ...beside);
    // At the sides the lanterns hang below each other, so there is room again.
    const text = fitting(g, label, Math.max(room, place.r * (count > 5 ? 0.55 : 0.75)));
    g.strokeStyle = "#0b0807d8";
    g.lineWidth = font * 0.35;
    g.strokeText(text, x, y + s * 1.35);
    g.fillStyle = "#f3ecda";
    g.fillText(text, x, y + s * 1.35);
  });
}

function drawLantern(g: Brush, x: number, y: number, s: number, dye: Dye, glow: number): void {
  g.save();
  g.translate(x, y);
  g.strokeStyle = "#0c0806";
  g.lineWidth = Math.max(1.5, s * 0.12);
  g.beginPath();
  g.moveTo(0, -y);
  g.lineTo(0, -s);
  g.stroke();
  g.strokeStyle = "#8a745980";
  g.lineWidth = Math.max(1, s * 0.05);
  g.setLineDash([s * 0.16, s * 0.16]);
  g.stroke();
  g.setLineDash([]);
  if (glow > 0) {
    g.globalCompositeOperation = "lighter";
    g.globalAlpha = glow;
    drawGlow(g, dye.light, 0, 0, s * 4.2);
    g.globalAlpha = 1;
    g.globalCompositeOperation = "source-over";
  }
  const glass = new Path2D();
  glass.moveTo(-s * 0.5, -s * 0.6);
  glass.lineTo(s * 0.5, -s * 0.6);
  glass.lineTo(s * 0.62, s * 0.3);
  glass.quadraticCurveTo(s * 0.6, s * 0.72, s * 0.3, s * 0.8);
  glass.lineTo(-s * 0.3, s * 0.8);
  glass.quadraticCurveTo(-s * 0.6, s * 0.72, -s * 0.62, s * 0.3);
  glass.closePath();
  // Its own colour can be seen without a light, but only just.
  const dark = blend(dye.deep, "#0d0a09", 0.5);
  fillWith(g, g.createRadialGradient(0, s * 0.15, 0, 0, s * 0.1, s * 0.95), [
    [0, blend(dark, blend(dye.pale, "#fff6dc", 0.6), glow)],
    [0.45, blend(dark, dye.light, glow)],
    [1, blend(dark, dye.main, glow)],
  ]);
  g.fill(glass);
  g.strokeStyle = "#0c0806";
  g.lineWidth = s * 0.13;
  g.stroke(glass);
  g.beginPath();
  g.moveTo(0, -s * 0.6);
  g.lineTo(0, s * 0.8);
  g.lineWidth = s * 0.07;
  g.stroke();
  g.fillStyle = "#2c2119";
  g.beginPath();
  g.moveTo(-s * 0.68, -s * 0.55);
  g.quadraticCurveTo(-s * 0.2, -s * 0.72, -s * 0.14, -s * 1.08);
  g.lineTo(s * 0.14, -s * 1.08);
  g.quadraticCurveTo(s * 0.2, -s * 0.72, s * 0.68, -s * 0.55);
  g.closePath();
  g.fill();
  g.fillRect(-s * 0.4, s * 0.78, s * 0.8, s * 0.16);
  g.strokeStyle = "#a08a6c90";
  g.lineWidth = Math.max(0.8, s * 0.05);
  g.stroke();
  g.restore();
}

/** What is different on the glass if no file came. */
export function drawMark(g: Brush, place: WindowPlace, glass: GlassState, strength: number): void {
  if (strength <= 0 || glass === "plain") {
    return;
  }
  onGlass(g, place, () => {
    g.globalAlpha = strength;
    if (glass === "barred") {
      drawBars(g, strength);
      return;
    }
    if (glass === "broken") {
      drawHole(g);
      return;
    }
    g.clip(GLASS);
    if (glass === "page") {
      drawPage(g);
    } else {
      drawMist(g);
    }
  });
}

/** The pale shine of a page with lines of text. */
function drawPage(g: Brush): void {
  fillWith(g, g.createLinearGradient(0, -0.7, 0, 0.7), [
    [0, "#dfe6f03c"],
    [1, "#dfe6f01c"],
  ]);
  g.beginPath();
  g.roundRect(-0.5, -0.68, 1, 1.36, 0.06);
  g.fill();
  g.strokeStyle = "#e8edf466";
  g.lineWidth = 0.02;
  g.stroke();
  g.lineCap = "round";
  g.lineWidth = 0.045;
  for (const [line, long] of [0.5, 0.74, 0.68, 0.74, 0.6, 0.72, 0.36].entries()) {
    const y = -0.5 + line * 0.165;
    g.strokeStyle = line === 0 ? "#e8edf490" : "#e8edf44c";
    g.beginPath();
    g.moveTo(-0.37, y);
    g.lineTo(-0.37 + long, y);
    g.stroke();
  }
}

/** An iron grille comes down in front of the glass. */
function drawBars(g: Brush, strength: number): void {
  g.clip(disc(0, 0, 1.01));
  g.translate(0, (strength - 1) * 1.2);
  for (const [color, wide, shift] of [
    ["#080605", 0.085, 0],
    ["#4b4038", 0.05, 0],
    ["#a5937c", 0.012, -0.014],
  ] as const) {
    g.strokeStyle = color;
    g.lineWidth = wide;
    g.beginPath();
    for (let i = -3; i <= 3; i += 1) {
      g.moveTo(i * 0.27 + shift, -2.4);
      g.lineTo(i * 0.27 + shift, 1.1);
    }
    for (const y of [-0.42, 0.42]) {
      g.moveTo(-1.1, y + shift);
      g.lineTo(1.1, y + shift);
    }
    g.stroke();
  }
}

/** One pane is not there. Only its broken edge is left. */
function drawHole(g: Brush): void {
  const { path, box } = MISSING;
  g.fillStyle = "#020203";
  g.fill(path);
  g.save();
  g.clip(path);
  const random = randomFrom(21);
  const [mx, my] = MISSING.middle;
  const reach = Math.max(box.right - box.left, box.foot - box.top) * 0.62;
  for (let i = 0; i < 13; i += 1) {
    const a = ((i + random.range(0.1, 0.5)) * TURN) / 13;
    const [out, tip] = [reach * 1.3, reach * random.range(0.42, 0.72)];
    g.beginPath();
    for (const [angle, r] of [[a, out], [a + 0.25, tip], [a + 0.5, out]] as const) {
      const [x, y] = at(angle, r);
      g.lineTo(mx + x, my + y);
    }
    g.closePath();
    g.fillStyle = i % 2 ? "#2a3a58" : "#1d2a42";
    g.fill();
    g.strokeStyle = "#c9d8f0a0";
    g.lineWidth = 0.011;
    g.stroke();
  }
  g.restore();
  g.strokeStyle = "#120c09";
  g.lineWidth = 0.012;
  g.stroke(path);
}

/** Nothing can be seen behind it. */
function drawMist(g: Brush): void {
  for (const [x, y, r] of [
    [-0.4, 0.35, 0.95],
    [0.45, 0.15, 0.85],
    [0, 0.7, 1],
    [-0.15, -0.35, 0.8],
  ] as const) {
    drawGlow(g, "#9fb0c8", x, y, r, r * 0.6);
  }
}
