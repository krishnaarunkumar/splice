/** The channels around the window, and where the streams run. Only numbers, no painting. */
import { HEADER, type Size, WIDE } from "./places.ts";
import { at, clamp, mix, type Point, TURN } from "./tools.ts";

const RIM_START = 1.026;

/** Narrower from the eighth network on, so that the window does not become small. */
export function laneWidth(networks: number): number {
  return Math.min(0.037, 0.26 / Math.max(networks, 1));
}
/** Where the stone around the window ends. The panes have radius 1. */
export function rimFor(networks: number): number {
  return RIM_START + laneWidth(networks) * networks + 0.022;
}
/** The stream that passes the other mouths first has the inner channel. None cross. */
export function laneOf(index: number, networks: number, isNarrow: boolean): number {
  const slot = isNarrow ? index : networks - 1 - index;
  return RIM_START + laneWidth(networks) * (slot + 0.5);
}

export function clockwise(from: number, to: number): number {
  return (((to - from) % TURN) + TURN) % TURN;
}

/** The window while downloading, on the page. R is the radius of the panes. */
export interface GlassPlace {
  x: number;
  y: number;
  R: number;
}
export function placeGlass({ width, height }: Size, networks: number): GlassPlace {
  const rim = rimFor(networks);
  const room = height - HEADER;
  if (width < WIDE) {
    const R = Math.min(width * 0.47, room * 0.255) / rim;
    return { x: width / 2, y: height - R * rim - 8, R };
  }
  const R = Math.min(room * 0.485, width * 0.305) / rim;
  const x = Math.min(width * 0.968 - R * rim, width * 0.668);
  return { x, y: HEADER + room / 2, R };
}
/** How wide the text beside the window may be. */
export function boardWidth(size: Size, networks: number): number {
  const { x, R } = placeGlass(size, networks);
  return Math.min(size.width * 0.33, x - R * rimFor(networks) - size.width * 0.055);
}

/** Where a stream leaves its mark beside the list, and where it enters its channel. */
export interface Mouth {
  from: Point;
  lane: number;
  angle: number;
}
export function placeMouth(
  mark: Point,
  index: number,
  networks: number,
  isNarrow: boolean,
): Mouth {
  const rim = rimFor(networks);
  const after = networks - 1 - index;
  const [x, y] = mark;
  const lane = laneOf(index, networks, isNarrow);
  if (isNarrow) {
    const across = clamp(x / rim, -0.62 + index * 0.05, 0.62 - after * 0.05);
    return { from: mark, lane, angle: Math.asin(across) };
  }
  const down = clamp(Math.min(y / rim, 0.84 - after * 0.11), -0.8, 0.9);
  return { from: mark, lane, angle: -Math.PI / 2 - Math.asin(down) };
}

/** The line from the mark to the channel, if the glass has run `part` of it. */
export function runIn(mouth: Mouth, part: number): Point {
  const [x, y] = at(mouth.angle, mouth.lane);
  return [mix(mouth.from[0], x, part), mix(mouth.from[1], y, part)];
}
