/** The streams of hot glass: from the list, around the window and into the panes. */
import { blend, type Dye } from "./colors.ts";
import { type Mouth, runIn } from "./rim.ts";
import { at, type Brush, clamp, type Point } from "./tools.ts";

const MB = 1024 * 1024;
const UP = -Math.PI / 2; // canvas angles begin on the right

/** The glass of one network. */
export interface Stream {
  network: number;
  dye: Dye;
  mouth: Mouth;
  /** From the mark to the channel, from 0 to 1. */
  pipe: number;
  /** How far it runs in its channel, as an angle. */
  reach: number;
  /** Moves the bright drops. */
  run: number;
  /** When it was unplugged. */
  cold: number | null;
  /** Bytes a second. */
  speed: number;
}

export type Look = "plain" | "watched" | "dim";

export interface StreamStyle {
  lane: number;
  dye: Dye;
  look: Look;
  isCold: boolean;
  halo: boolean;
  /** Without them the picture stands still. */
  glints: "all" | "start" | "none";
}

export function traceStream(g: Brush, stream: Stream, reach = stream.reach): void {
  const { mouth } = stream;
  g.beginPath();
  g.moveTo(...mouth.from);
  g.lineTo(...runIn(mouth, stream.pipe));
  if (reach > 0.001) {
    g.arc(0, 0, mouth.lane, mouth.angle + UP, mouth.angle + reach + UP);
  }
}

export function traceLine(g: Brush, from: Point, to: Point): void {
  g.beginPath();
  g.moveTo(...from);
  g.lineTo(...to);
}

/** Paints the line that was just traced. `again` traces a shorter one for the drops. */
export function strokeStream(
  g: Brush,
  { speed, run }: Stream,
  style: StreamStyle,
  again?: () => void,
): void {
  const { dye, look, isCold } = style;
  const isPale = isCold || look === "dim";
  const wide =
    style.lane *
    (0.42 + 0.26 * clamp(speed / MB / 8)) *
    (look === "watched" ? 1.18 : 1);
  const line = (color: string, width: number) => {
    g.strokeStyle = color;
    g.lineWidth = width;
    g.stroke();
  };
  if (look === "watched") {
    line("#fff6dc", wide * 1.75);
  } else if (style.halo && !isPale) {
    const before = g.globalAlpha;
    g.globalAlpha = before * 0.2;
    line(blend(dye.main, "#ff8a30", 0.35), wide * 3.2);
    g.globalAlpha = before;
  }
  line("#0d0806", wide * 1.42);
  if (isPale) {
    line(
      isCold ? blend(dye.deep, "#3a3632", 0.6) : blend(dye.deep, "#17100c", 0.35),
      wide,
    );
    return;
  }
  line(dye.main, wide);
  line(blend(dye.light, "#ffe2a0", 0.3), wide * 0.42);
  if (dye.pattern > 0) {
    // Dark bands. More of them together for every further pattern.
    const bands = Array.from({ length: dye.pattern * 2 }, () => 0.012);
    g.lineCap = "butt";
    g.setLineDash([...bands.slice(0, -1), 0.06]);
    line(dye.deep, wide);
    g.setLineDash([]);
    g.lineCap = "round";
  }
  if (style.glints === "none") {
    return;
  }
  if (style.glints === "start") {
    again?.();
  }
  g.setLineDash([0.05, 0.25]);
  g.lineDashOffset = -run;
  line("#fffbe9", wide * 0.4);
  g.setLineDash([]);
}

/** The stone gutter that the glass of a network runs in, from the list to the window. */
export function strokeGutter(g: Brush, mouth: Mouth, lane: number): void {
  for (const [wide, color] of [
    [1.06, "#120c09"],
    [0.9, "#5d4c3c"],
    [0.62, "#1c1410"],
  ] as const) {
    traceLine(g, mouth.from, at(mouth.angle, mouth.lane));
    g.strokeStyle = color;
    g.lineWidth = lane * wide;
    g.stroke();
  }
}
