/**
 * The picture in the finished window. The SHA-256 of the file chooses one of seven kinds
 * and every shape in it. The networks give the colours, and a network that fetched more
 * is seen more often. So the same file with the same shares always gives the same
 * picture. Never change the order of the random numbers: old pictures would change too.
 *
 * Everything is painted with radius 1, and 0,0 is the middle. From the prototype.
 */
import type { Dye } from "./colors.ts";
import { at, type Brush, disc, type FileRandom, mix, type Point, randomOfFile, TURN } from "./tools.ts"; // prettier-ignore

export interface Glass {
  dye: Dye;
  /** Whole percent, as the page shows them. A few bytes more change nothing. */
  percent: number;
}

const CLEAR = ["#f4efd9", "#e2e8da"] as const;
const LEAD = "#100d0d";
const UP = -Math.PI / 2; // canvas angles begin on the right

/** 0 is the main colour, then deep, light and pale. */
type Shade = 0 | 1 | 2 | 3;
/** A colour of one network, as its place in the list. */
type Net = number;

interface Tools {
  random: FileRandom;
  put(path: Path2D, color: string, lead?: number): void;
  color(shade: Shade, net?: Net): string;
  /** Any network, but not this one if there is another. */
  next(not?: Net): Net;
}

/* ---------------- shapes ---------------- */

function polygon(points: readonly Point[]): Path2D {
  const path = new Path2D();
  points.forEach(([x, y], i) => (i ? path.lineTo(x, y) : path.moveTo(x, y)));
  path.closePath();
  return path;
}

function sector(a0: number, a1: number, r0: number, r1: number): Path2D {
  const path = new Path2D();
  path.arc(0, 0, r1, a0 + UP, a1 + UP);
  path.arc(0, 0, r0, a1 + UP, a0 + UP, true);
  path.closePath();
  return path;
}

/** A leaf that points outwards. `belly`: where it is widest, from 0 to 1. */
function petal(a: number, r0: number, r1: number, wide: number, belly = 0.6): Path2D {
  const middle = mix(r0, r1, belly);
  const early = mix(r0, middle, 0.35);
  const late = mix(middle, r1, 0.72);
  const [start, end] = [at(a, r0), at(a, r1)];
  const [left, right] = [at(a - wide, middle), at(a + wide, middle)];
  const path = new Path2D();
  path.moveTo(...start);
  path.bezierCurveTo(...at(a - wide * 0.9, early), ...left, ...left);
  path.quadraticCurveTo(...at(a - wide * 0.45, late), ...end);
  path.quadraticCurveTo(...at(a + wide * 0.45, late), ...right);
  path.bezierCurveTo(...right, ...at(a + wide * 0.9, early), ...start);
  path.closePath();
  return path;
}

const SQUARE: readonly Point[] = [[-1.1, -1.1], [1.1, -1.1], [1.1, 1.1], [-1.1, 1.1]]; // prettier-ignore
const NEIGHBOURS = 26;

/** Around each point a cell, cut out by the middle lines to its neighbours. */
function cellsAround(points: readonly Point[]): Point[][] {
  return points.map(([x, y], i) => {
    const near = points
      .map(([u, v], j) => ({ place: [u, v] as Point, far: (u - x) ** 2 + (v - y) ** 2, j }))
      .filter(({ far, j }) => j !== i && far > 1e-9)
      .sort((a, b) => a.far - b.far)
      .slice(0, NEIGHBOURS);
    let cell = [...SQUARE];
    for (const { place } of near) {
      cell = cutAway(cell, [x, y], place);
    }
    return cell;
  });
}

/** Keeps the side of `cell` that is closer to `mine` than to `other`. */
function cutAway(cell: readonly Point[], mine: Point, other: Point): Point[] {
  const [x, y] = mine;
  const [u, v] = other;
  const middle = (u * u + v * v - x * x - y * y) / 2;
  const sideOf = ([a, b]: Point) => a * (u - x) + b * (v - y) - middle;
  return cell.flatMap((from, k) => {
    const to = cell[(k + 1) % cell.length] as Point;
    const [s, t] = [sideOf(from), sideOf(to)];
    const kept: Point[] = s <= 0 ? [from] : [];
    if (s * t < 0) {
      const part = s / (s - t);
      kept.push([mix(from[0], to[0], part), mix(from[1], to[1], part)]);
    }
    return kept;
  });
}

/** `action` for 0 to `count` - 1. */
function times(count: number, action: (i: number) => void): void {
  for (let i = 0; i < count; i += 1) {
    action(i);
  }
}

/* ---------------- the seven kinds ---------------- */

function petals({ random, put, color, next }: Tools): void {
  const count = random.pick([8, 10, 12, 16]);
  const layers = random.whole(4, 6);
  const belly = random.range(0.52, 0.74);
  const clear = random.whole(0, layers - 1);
  const step = TURN / count;
  put(disc(0, 0, 1), color(1, next()));
  times(count * 2, (i) => put(sector((i * step) / 2, ((i + 1) * step) / 2, 0.5, 1), color(1)));
  times(layers, (k) => {
    const r1 = 1.02 - (k * 0.82) / layers;
    const r0 = r1 * random.range(0.12, 0.3);
    const wide = step * random.range(0.44, 0.6);
    const net = next();
    const inner = next(net);
    times(count, (i) => {
      const a = (i + (k % 2) / 2) * step;
      put(petal(a, r0, r1, wide, belly), color(k % 2 ? 0 : 1, net));
      const [from, to] = [mix(r0, r1, 0.25), mix(r0, r1, 0.86)];
      const fill = k === clear ? CLEAR[0] : color(2, inner);
      put(petal(a, from, to, wide * 0.56, belly), fill);
    });
  });
  const net = next();
  put(disc(0, 0, 0.15), color(1, net));
  times(count, (i) => put(petal(i * step, 0.02, 0.14, step * 0.4), color(2, net)));
  put(disc(0, 0, 0.045), CLEAR[0]);
}

/** Cut stones: every ray has a light and a dark side. */
function star({ random, put, color, next }: Tools): void {
  const count = random.pick([6, 8, 9, 10, 12]);
  const layers = random.whole(4, 6);
  const sharp = random.range(0.5, 0.72);
  const step = TURN / count;
  let net = next();
  const ground = net;
  times(count * 4, (i) =>
    put(sector((i * step) / 4, ((i + 1) * step) / 4, 0.3, 1), color(i % 2 ? 1 : 0, ground)),
  );
  times(layers, (k) => {
    const far = 1 - (k * 0.84) / layers;
    const deep = far * sharp;
    const half = (k % 2) / 2;
    const isPale = k % 3 === 2;
    net = next(net);
    times(count, (i) => {
      const a = (i + half) * step;
      const tip = at(a, far);
      put(polygon([[0, 0], at(a - step / 2, deep), tip]), color(isPale ? 3 : 2, net));
      put(polygon([[0, 0], tip, at(a + step / 2, deep)]), color(isPale ? 2 : 0, net));
    });
    if (k === 1) {
      times(count, (i) => {
        const place = at((i + half + 0.5) * step, ((deep + 1) / 2) * 0.98);
        put(disc(...place, 0.055), CLEAR[0]);
      });
    }
  });
  put(disc(0, 0, 0.09), CLEAR[0]);
  put(disc(0, 0, 0.05), color(0));
}

function kaleidoscope({ random, put, color, next }: Tools): void {
  const count = random.pick([5, 6, 7, 8]);
  const step = TURN / count;
  const points: Point[] = [];
  const colors: string[] = [];
  times(random.whole(9, 15), (seed) => {
    const a = (random.range(0.06, 0.94) * step) / 2;
    const far = Math.sqrt(random.range(0.015, 1));
    const net = next();
    const isClear = random() < 0.14;
    const fill = isClear
      ? (CLEAR[seed % 2] as string)
      : color(random.pick<Shade>([0, 0, 1, 2, 3]), net);
    times(count, (i) => {
      points.push(at(i * step - a, far), at(i * step + a, far));
      colors.push(fill, fill);
    });
  });
  putCells(cellsAround(points), put, (i) => colors[i] as string);
  const net = next();
  times(count, (i) => put(petal(i * step, 0.01, 0.26, step * 0.3), color(i % 2 ? 0 : 2, net)));
  put(disc(0, 0, 0.05), CLEAR[0]);
}

function putCells(
  cells: Point[][],
  put: Tools["put"],
  colorOf: (i: number) => string,
  lead?: number,
): void {
  cells.forEach((cell, i) => {
    if (cell.length > 2) {
      put(polygon(cell), colorOf(i), lead);
    }
  });
}

/** A picture: sun, sky, land, and one thing that stands in it. */
function landscape(tools: Tools): void {
  const { random, put, color, next } = tools;
  const sun: Point = [random.range(-0.45, 0.45), random.range(-0.45, -0.12)];
  const sky = next();
  paintSky(tools, sun, sky, next(sky));
  const hills = random.whole(4, 6);
  const thing = random.pick([paintPeaks, paintTree, paintBoat]);
  const waves = Array.from({ length: hills }, () => ({
    often: random.range(1.4, 3.6),
    start: random() * 7,
    high: random.range(0.03, 0.11),
  }));
  if (thing === paintPeaks) {
    thing(tools, sun[0], sky);
  }
  let last = sky;
  waves.forEach(({ often, start, high }, k) => {
    const yAt = (x: number) =>
      0.16 + (k * 0.78) / hills + high * Math.sin(x * often + start);
    const parts = random.whole(5, 8);
    const shift = random();
    const net = next(last);
    last = net;
    times(parts + 2, (i) => {
      const x0 = -1.1 + ((i - 1 + shift) * 2.2) / parts;
      const x1 = x0 + 2.2 / parts;
      const ridge = Array.from({ length: 9 }, (_, m): Point => {
        const x = mix(x0, x1, m / 8);
        return [x, yAt(x)];
      });
      const shade = ((i + k + 2) % 3) as Shade;
      put(polygon([...ridge, [x1 + 0.12, 1.2], [x0 + 0.12, 1.2]]), color(shade, net));
    });
  });
  if (thing !== paintPeaks) {
    thing(tools, sun[0], last);
  }
}

function paintSky(tools: Tools, [sx, sy]: Point, sky: Net, glow: Net): void {
  const { random, put, color } = tools;
  const rays = random.whole(9, 15) * 2;
  const turn = random();
  const ray = (i: number, far: number): Point => {
    const a = ((i + turn) * TURN) / rays;
    return [sx + far * Math.cos(a), sy + far * Math.sin(a)];
  };
  times(rays, (i) =>
    put(polygon([[sx, sy], ray(i, 2.4), ray(i + 1, 2.4)]), color(i % 2 ? 0 : 2, sky)),
  );
  for (const [far, isInner] of [[0.62, false], [0.44, true]] as const) { // prettier-ignore
    times(rays, (i) => {
      const tip = ray(i + 0.5, far * 1.05);
      const shape = polygon([[sx, sy], ray(i, far), tip, ray(i + 1, far)]);
      const shade = isInner ? (i % 2 ? 3 : 2) : i % 2 ? 2 : 0;
      put(shape, color(shade, isInner || i % 2 ? glow : sky));
    });
  }
  put(disc(sx, sy, 0.27), color(2, glow));
  put(disc(sx, sy, 0.19), CLEAR[0]);
}

function paintPeaks({ put, color, next }: Tools, sun: number, last: Net): void {
  const place = -sun * 1.2;
  for (const [x, high] of [[place - 0.1, 0.85], [place + 0.42, 0.6], [place - 0.55, 0.55]] as const) { // prettier-ignore
    const net = next(last);
    const top = 0.35 - high;
    const wide = high * 0.62;
    const down = (part: number) => top + high * part;
    put(polygon([[x, top], [x - wide, 0.5], [x + wide * 0.1, 0.5]]), color(2, net));
    put(polygon([[x, top], [x + wide * 0.1, 0.5], [x + wide, 0.5]]), color(1, net));
    const snow: Point[] = [
      [x, top],
      [x - wide * 0.3, down(0.33)],
      [x - wide * 0.08, down(0.24)],
      [x + wide * 0.1, down(0.36)],
      [x + wide * 0.3, down(0.33)],
    ];
    put(polygon(snow), CLEAR[1]);
  }
}

function paintBoat({ put, color, next }: Tools, sun: number, last: Net): void {
  const [x, y] = [-sun * 0.8, 0.3];
  const net = next(last);
  put(polygon([[x, y - 0.62], [x + 0.02, y - 0.04], [x + 0.4, y - 0.04]]), CLEAR[0]); // prettier-ignore
  put(polygon([[x - 0.03, y - 0.54], [x - 0.03, y - 0.04], [x - 0.3, y - 0.04]]), color(2, net)); // prettier-ignore
  put(polygon([[x - 0.4, y], [x + 0.46, y], [x + 0.3, y + 0.15], [x - 0.26, y + 0.15]]), color(1, net)); // prettier-ignore
}

const GOLDEN_ANGLE = 2.399963;

function paintTree({ put, color, next }: Tools, sun: number, last: Net): void {
  const [x, y] = [-sun * 0.9 || 0.3, 0.34];
  const net = next(last);
  const leaf = next(net);
  put(polygon([[x - 0.035, y - 0.5], [x + 0.035, y - 0.5], [x + 0.09, y + 0.3], [x - 0.09, y + 0.3]]), color(1, net)); // prettier-ignore
  const shades: Shade[] = [0, 2, 3];
  times(26, (k) => {
    const a = k * GOLDEN_ANGLE;
    const far = 0.31 * Math.sqrt(k / 26 + 0.02);
    const place: Point = [x + far * Math.cos(a) * 1.1, y - 0.55 + far * Math.sin(a)];
    const fill = k % 5 ? color(shades[k % 3] as Shade, leaf) : color(2, next(leaf));
    put(disc(...place, 0.085), fill);
  });
}

function sunflower({ random, put, color, next }: Tools): void {
  const count = random.whole(190, 280);
  const arms = random.pick([8, 13, 21]);
  const nets = Array.from({ length: arms }, () => next());
  const shades = random.pick<Shade[]>([[0, 2], [0, 1, 2], [1, 0, 2, 3]]); // prettier-ignore
  const band = (arms * random.whole(3, 7)) / 4;
  const points = Array.from({ length: count }, (_, i) =>
    at(i * GOLDEN_ANGLE, Math.sqrt((i + 0.5) / count) * 1.04),
  );
  const colorOf = (i: number) =>
    i < 9 ? CLEAR[0] : color(shades[Math.floor(i / band) % shades.length] as Shade, nets[i % arms]);
  putCells(cellsAround(points), put, colorOf, 0.011);
}

/** Round lights, each with leaves of three to six. */
function foils({ random, put, color, next }: Tools): void {
  const count = random.pick([6, 7, 8, 9]);
  const step = TURN / count;
  const ground = next();
  const rows = 5;
  for (let k = rows - 1; k >= 0; k -= 1) {
    times(count * 4, (i) => {
      const a = ((i + k / 2) * step) / 4;
      const shape = sector(a, a + step / 4, k / rows, (k + 1) / rows);
      put(shape, color(((i + k) % 2) as Shade, ground));
    });
  }
  const light = ([x, y]: Point, size: number, turn: number, leaves: number) => {
    const outer = next(ground);
    const inner = next(outer);
    put(disc(x, y, size), color(0, outer));
    put(disc(x, y, size * 0.86), color(1, inner));
    times(leaves, (i) => {
      const [u, v] = at(turn + (i * TURN) / leaves, size * 0.46);
      const isPale = i % 2 === 1 && leaves % 2 === 0;
      put(disc(x + u, y + v, size * 0.34), color(isPale ? 3 : 2, inner));
    });
    put(disc(x, y, size * 0.24), CLEAR[0]);
    put(disc(x, y, size * 0.12), color(0, outer));
  };
  const big = Math.min(0.3, Math.sin(Math.PI / count) * 0.7);
  const large = random.whole(3, 6);
  times(count, (i) => light(at(i * step, 0.67), big, i * step, large));
  const small = random.whole(3, 6);
  times(count, (i) => {
    const a = (i + 0.5) * step;
    light(at(a, 0.9), 0.085, a, small);
  });
  light([0, 0], 0.66 - big, 0, count);
}

/** Rows of feathers with eyes, like a peacock. */
function feathers({ random, put, color, next }: Tools): void {
  const count = random.pick([7, 9, 12, 16, 20]);
  const rows = random.whole(3, 7);
  const belly = random.range(0.42, 0.8);
  const wide = (TURN / count) * random.range(0.44, 0.6);
  const isRound = random() < 0.5;
  const nets = [next(), next(), next()];
  const long = (0.9 / rows) * 1.9;
  put(disc(0, 0, 1), color(1, nets[0]));
  times(rows, (k) => {
    const tip = 1.06 - (k * 0.9) / rows;
    const net = nets[k % 3];
    const second = next(net);
    const eye = next(second);
    times(count, (i) => {
      const a = ((i + (k % 2) / 2) * TURN) / count;
      const feather = (from: number, to: number, part: number) =>
        petal(a, tip - long * from, tip - long * to, wide * part, belly);
      put(feather(1, 0, 1), color(k % 2 ? 1 : 0, net));
      put(feather(0.8, 0.09, 0.72), color(2, second));
      put(feather(0.62, 0.17, 0.46), color(1, eye));
      if (isRound) {
        const place = at(a, tip - long * 0.34);
        put(disc(...place, long * 0.15), color(3, net));
        put(disc(...place, long * 0.07), color(1, eye));
      } else {
        put(petal(a, tip - long * 0.5, tip - long * 0.24, wide * 0.2), CLEAR[0]);
      }
    });
  });
  const net = next();
  const step = TURN / count;
  put(disc(0, 0, 0.15), color(0, net));
  times(count, (i) => put(petal(i * step, 0.02, 0.14, step * 0.4), color(3, net)));
  put(disc(0, 0, 0.04), color(1, net));
}

export const KINDS = [petals, star, kaleidoscope, landscape, sunflower, foils, feathers];

/* ---------------- one picture ---------------- */

/** Paints the picture of a file, and gives the place of its kind in KINDS. */
export function paintPicture(g: Brush, sha256: string, glass: readonly Glass[]): number {
  const random = randomOfFile(sha256);
  // Always in the same order, whoever joined first. A small share is still seen.
  const used = glass.filter(({ percent }) => percent > 0).sort(byColor);
  const weights = used.map(({ percent }) => percent ** 0.6);
  const sum = weights.reduce((total, weight) => total + weight, 0);
  const one = (): Net => {
    let rest = random() * sum;
    const found = weights.findIndex((weight) => (rest -= weight) <= 0);
    return found < 0 ? used.length - 1 : found;
  };
  const next = (not?: Net): Net => {
    for (let tries = 0; tries < 8; tries += 1) {
      const net = one();
      if (net !== not || used.length === 1) {
        return net;
      }
    }
    return not === 0 ? 1 : 0;
  };
  const color = (shade: Shade = 0, net: Net = next()): string => {
    const { dye } = used[net] as Glass;
    const base = [dye.main, dye.deep, dye.light, dye.pale][shade] as string;
    // Hand-made glass is never quite even.
    const light = random.range(0.9, 1.1);
    const parts = [1, 3, 5].map((i) =>
      Math.min(255, Math.floor(Number.parseInt(base.slice(i, i + 2), 16) * light)),
    );
    return `rgb(${parts.join(",")})`;
  };
  const put = (path: Path2D, fill: string, lead = 0.013): void => {
    g.fillStyle = fill;
    g.fill(path);
    g.strokeStyle = "#00000030";
    g.lineWidth = lead * 3.4;
    g.stroke(path);
    g.strokeStyle = LEAD;
    g.lineWidth = lead;
    g.stroke(path);
  };
  g.lineJoin = "round";
  const kind = Number.parseInt(sha256.slice(0, 2), 16) % KINDS.length;
  KINDS[kind]?.({ random, put, color, next });
  return kind;
}

function byColor(a: Glass, b: Glass): number {
  return a.dye.main < b.dye.main
    ? -1
    : a.dye.main > b.dye.main
      ? 1
      : a.dye.pattern - b.dye.pattern || b.percent - a.percent;
}
