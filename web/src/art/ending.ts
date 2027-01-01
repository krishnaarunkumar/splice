/**
 * The end of a good download: the sun rises behind the window and shows its picture, and
 * we step back to see the church in its light. Only finished pictures are moved and mixed,
 * so a frame is cheap. They are painted in small steps, one in each frame.
 */
import { paintChurch } from "./church.ts";
import type { PaneShape } from "./hotglass.ts";
import { HEART_FROM } from "./panes.ts";
import { type Glass, paintPicture } from "./picture.ts";
import type { Size, WindowPlace } from "./places.ts";
import type { GlassPlace } from "./rim.ts";
import { type Brush, brushOf, clamp, disc, fillWith, mix, newSheet, smooth } from "./tools.ts";
import { grain, paintTextShade } from "./wall.ts";

/** `plain`: nobody gave a checksum, so the glass is frosted and the light is grey. */
export interface Finish {
  kind: "verified" | "plain";
  sha256: string;
  glass: Glass[];
}

/** The layers of the page. `world` holds the other three. */
export interface Stage {
  world: HTMLElement;
  night: HTMLCanvasElement;
  morning: HTMLCanvasElement;
  picture: HTMLCanvasElement;
}

/** The window as it was while downloading, and how sharp everything is painted. */
export interface FinishedWindow {
  size: Size;
  wall: HTMLCanvasElement;
  shapes: readonly PaneShape[];
  /** Close, as while downloading. */
  glass: GlassPlace;
  /** The same window in the church, from further away. */
  church: WindowPlace;
  /** Where the stone around the panes ends, if their radius is 1. */
  rim: number;
  sharp: number;
  morningSharp: number;
  hasChip: boolean;
}

export interface Scene {
  /** How far the sun has risen behind the window. */
  sun: number;
  /** How far we stepped back. */
  back: number;
  /** How bright the church is. */
  light: number;
}

const SUN = { from: 0.35, long: 2.3 };
const BACK = { from: 1.5, long: 3.1 };
const LIGHT = { from: 1.5, long: 2.4 };
/** Seconds until nothing moves any more. */
export const ENDING_SECONDS = 4.8;

export function sceneAt(time: number): Scene {
  const part = ({ from, long }: { from: number; long: number }) =>
    clamp((time - from) / long);
  return { sun: part(SUN), back: smooth(part(BACK)), light: smooth(part(LIGHT)) };
}

export class Ending {
  private readonly stage: Stage;
  private window: FinishedWindow | null = null;
  private steps: (() => void)[] = [];
  /** The church without the sun and with it. They need most of the time. */
  private nightWall: Brush | null = null;
  private morningWall: Brush | null = null;
  private glassOnly: HTMLCanvasElement | null = null;
  private beams: HTMLCanvasElement | null = null;
  private start: number | null = null;
  private isOn = false;
  private isBack = false;
  isOver = false;

  constructor(stage: Stage) {
    this.stage = stage;
  }

  get isRunning(): boolean {
    return this.isOn && !this.isOver;
  }

  /** While the file is read, so that the ending can begin without waiting. */
  prepare(window: FinishedWindow): void {
    if (!this.isOn && !this.nightWall && this.steps.length === 0) {
      this.window = window;
      this.steps = this.churches();
    }
  }

  get isPreparing(): boolean {
    return !this.isOn && this.steps.length > 0;
  }

  /** `isShort`: show the result at once. It was seen before, or nothing may move. */
  begin(finish: Finish, window: FinishedWindow, isShort: boolean): void {
    this.window = window;
    this.isOn = true;
    this.isOver = false;
    this.start = null;
    const isPlain = finish.kind === "plain";
    this.steps = [
      ...this.churches(),
      () => this.paintPicture(finish),
      () => this.finishPicture(isPlain),
      () => this.shineOnStone(isPlain),
      () => this.putNight(),
      () => this.paintBeams(isPlain),
      () => this.putMorning(),
    ];
    if (isShort) {
      while (this.steps.length > 0) {
        this.steps.shift()?.();
      }
      this.isOver = true;
      this.place(sceneAt(Infinity));
    }
  }

  /** One frame. The time begins when everything is painted and somebody looks. */
  frame(now: number): void {
    const step = this.steps.shift();
    if (step) {
      step();
      return;
    }
    if (!this.isRunning) {
      return;
    }
    this.start ??= now;
    const time = now - this.start;
    this.place(sceneAt(time));
    this.isOver = time >= ENDING_SECONDS;
  }

  /** Back to the window while downloading. Large pictures are given back. */
  clear(): void {
    this.steps = [];
    this.isOn = this.isOver = this.isBack = false;
    this.window = this.nightWall = this.morningWall = null;
    this.glassOnly = this.beams = null;
    const { world, night, morning, picture } = this.stage;
    world.style.visibility = "hidden";
    for (const canvas of [night, morning, picture]) {
      canvas.width = canvas.height = 0;
    }
  }

  /** We have left the close wall, so it need not be mixed in any more. */
  hidesWall(): boolean {
    return this.isOn && (this.isOver || (this.start !== null && this.isBack));
  }

  private place({ sun, back, light }: Scene): void {
    const { world, night, morning, picture } = this.stage;
    const { glass, church, hasChip } = this.the();
    const zoom = mix(glass.R / church.r, 1, back);
    const [x, y] = [(glass.x - church.x) * (1 - back), (glass.y - church.y) * (1 - back)];
    world.style.visibility = "visible";
    world.style.transformOrigin = `${church.x}px ${church.y}px`;
    world.style.transform =
      back === 1 ? "none" : `translate(${x}px, ${y}px) scale(${zoom})`;
    this.isBack = back > 0;
    // Never more layers than needed. Each one has to be mixed in every frame.
    show(night, back > 0 && light < 1);
    show(morning, back > 0 && light > 0);
    // Without a chip the picture that is already in the church is enough.
    show(picture, sun > 0 && (hasChip ? back < 1 : back === 0));
    morning.style.opacity = String(light);
    picture.style.opacity = String(smooth(sun * 2.2));
    picture.style.clipPath =
      sun < 1 ? `circle(${(1 - (1 - sun) ** 3) * 112}% at 50% 100%)` : "none";
  }

  private the(): FinishedWindow {
    if (!this.window) {
      throw new Error("The ending has no window.");
    }
    return this.window;
  }

  /* ---------------- the steps ---------------- */

  private churches(): (() => void)[] {
    const paint = (isMorning: boolean) => {
      const { size, church, hasChip, sharp, morningSharp } = this.the();
      // Without a chip, a picture of the exact size is the cheapest one.
      const night = hasChip ? Math.min(sharp * 1.1, 1920 / size.width) : sharp;
      const g = scaledSheet(size, isMorning ? morningSharp : night);
      paintChurch(g, size, church, isMorning);
      return g;
    };
    return [
      () => {
        this.nightWall ??= paint(false);
      },
      () => {
        this.morningWall ??= paint(true);
      },
    ];
  }

  private paintPicture({ sha256, glass }: Finish): void {
    const { glass: close, church, rim, sharp } = this.the();
    const half = church.r * rim;
    const points = Math.round(half * 2 * sharp * (close.R / church.r));
    const { picture } = this.stage;
    picture.width = picture.height = points;
    Object.assign(picture.style, {
      left: `${church.x - half}px`,
      top: `${church.y - half}px`,
      width: `${half * 2}px`,
      height: `${half * 2}px`,
    });
    const g = brushOf(picture);
    const scale = points / 2 / rim;
    g.setTransform(scale, 0, 0, scale, points / 2, points / 2);
    g.save();
    g.clip(disc(0, 0, 0.992));
    paintPicture(g, sha256, glass);
    g.restore();
  }

  /** Hand-made glass with the sun behind it, or frosted glass under a grey sky. */
  private finishPicture(isPlain: boolean): void {
    const { shapes } = this.the();
    const { picture } = this.stage;
    const g = brushOf(picture);
    g.save();
    g.clip(disc(0, 0, 0.992));
    if (isPlain) {
      frost(g);
    }
    const tint = (mode: GlobalCompositeOperation, x: number, y: number, from: string, to: string) => { // prettier-ignore
      g.globalCompositeOperation = mode;
      fillWith(g, g.createRadialGradient(x, y, 0, x, y, 1.35), [
        [0, from],
        [1, to],
      ]);
      g.fillRect(-1, -1, 2, 2);
    };
    g.globalCompositeOperation = "overlay";
    g.globalAlpha = 0.75;
    g.drawImage(grain(), -1, -1, 2, 2);
    if (isPlain) {
      tint("soft-light", 0.1, 0.35, "#e8eef060", "#10161c70");
    } else {
      tint("soft-light", 0.1, 0.35, "#fff7dc", "#3a281858");
      g.globalAlpha = 1;
      tint("color-dodge", 0, 0.25, "#5c5344", "#3a342c");
    }
    g.restore();
    // The pieces stay visible as fine bars.
    const bars = new Path2D();
    for (const { path } of shapes) {
      bars.addPath(path);
    }
    if (shapes.length > HEART_FROM) {
      bars.addPath(disc(0, 0, 0.084));
    }
    g.strokeStyle = "#0d090877";
    g.lineWidth = 0.006;
    g.stroke(bars);
    g.strokeStyle = "#0d0908";
    g.lineWidth = 0.014;
    g.stroke(disc(0, 0, 0.994));
  }

  /** Coloured light on the stone around the glass. */
  private shineOnStone(isPlain: boolean): void {
    const { rim } = this.the();
    const { picture } = this.stage;
    const small = newSheet(400, 400);
    small.drawImage(picture, 0, 0, 400, 400);
    const cut = 200 / rim;
    const glass = newSheet(300, 300);
    glass.drawImage(small.canvas, 200 - cut, 200 - cut, cut * 2, cut * 2, 0, 0, 300, 300);
    this.glassOnly = glass.canvas;
    const spill = newSheet(200, 200);
    spill.filter = "blur(3px)";
    spill.drawImage(small.canvas, 0, 0, 200, 200);
    const g = brushOf(picture);
    g.save();
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.globalCompositeOperation = "lighter";
    g.globalAlpha = isPlain ? 0.12 : 0.3;
    g.drawImage(spill.canvas, 0, 0, picture.width, picture.width);
    g.restore();
  }

  private putNight(): void {
    const { night } = this.stage;
    const from = this.nightWall as Brush;
    const g = fill(night, this.the().size, from.canvas.width, from.canvas.height);
    g.drawImage(from.canvas, 0, 0);
    this.putWindow(g);
  }

  /** Soft light, so it is painted very small and enlarged only once. */
  private paintBeams(isPlain: boolean): void {
    const { size, church } = this.the();
    const g = scaledSheet(size, 0.25);
    g.fillStyle = "#000";
    g.fillRect(0, 0, size.width, size.height);
    const strength = isPlain ? 0.45 : 1;
    paintSunlight(g, size, church, this.glassOnly as HTMLCanvasElement, strength, isPlain);
    this.beams = g.canvas;
  }

  private putMorning(): void {
    const { size } = this.the();
    const { morning } = this.stage;
    const from = this.morningWall as Brush;
    const g = fill(morning, size, from.canvas.width, from.canvas.height);
    g.drawImage(from.canvas, 0, 0);
    g.globalCompositeOperation = "screen";
    g.imageSmoothingQuality = "high";
    g.drawImage(this.beams as HTMLCanvasElement, 0, 0, morning.width, morning.height);
    g.globalCompositeOperation = "source-over";
    this.putWindow(g);
  }

  /** Both churches get the window and its picture, so only two pictures are mixed. */
  private putWindow(g: Brush): void {
    const { size, wall, glass, church, rim } = this.the();
    const scale = g.canvas.width / size.width;
    const sharp = wall.width / size.width;
    const close = glass.R * rim;
    const far = church.r * rim;
    const [x, y, wide] = [church.x - far, church.y - far, far * 2];
    g.setTransform(scale, 0, 0, scale, 0, 0);
    g.save();
    g.clip(disc(church.x, church.y, far - 0.5));
    g.drawImage(
      wall,
      (glass.x - close) * sharp, (glass.y - close) * sharp, close * 2 * sharp, close * 2 * sharp,
      x, y, wide, wide,
    ); // prettier-ignore
    g.drawImage(this.stage.picture, x, y, wide, wide);
    g.restore();
    paintTextShade(g, size);
  }
}

function show(canvas: HTMLCanvasElement, isOn: boolean): void {
  canvas.style.visibility = isOn ? "inherit" : "hidden";
}

function scaledSheet({ width, height }: Size, scale: number): Brush {
  const g = newSheet(width * scale, height * scale);
  g.scale(scale, scale);
  return g;
}

function fill(canvas: HTMLCanvasElement, size: Size, width: number, height: number): Brush {
  canvas.width = width;
  canvas.height = height;
  canvas.style.width = `${size.width}px`;
  canvas.style.height = `${size.height}px`;
  return brushOf(canvas);
}

function frost(g: Brush): void {
  const { width } = g.canvas;
  const copy = newSheet(width, width);
  copy.filter = `saturate(.62) brightness(1.1) blur(${(width / 260).toFixed(1)}px)`;
  copy.drawImage(g.canvas, 0, 0);
  g.save();
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.drawImage(copy.canvas, 0, 0);
  g.restore();
  g.fillStyle = "#dfe6e42e";
  g.fillRect(-1, -1, 2, 2);
}

/** The light that the window throws through the air and over the floor. */
function paintSunlight(
  g: Brush,
  { width, height }: Size,
  { x, y, r, floor }: WindowPlace,
  glass: HTMLCanvasElement,
  strength: number,
  isGrey: boolean,
): void {
  const soft = newSheet(300, 300);
  soft.filter = "blur(2px) saturate(1.5)";
  soft.drawImage(glass, 0, 0, 300, 300);
  const power = strength * exposure(soft);
  const glow = isGrey
    ? ["#dfe6ee4d", "#cdd6df1f", "#cdd6df00"]
    : ["#ffdf9f66", "#ffcf8026", "#ffc27000"];
  fillWith(g, g.createRadialGradient(x, y, r * 0.9, x, y, r * 2.7), [
    [0, glow[0] as string],
    [0.4, glow[1] as string],
    [1, glow[2] as string],
  ]);
  g.fillRect(0, 0, width, height);
  g.globalCompositeOperation = "screen";
  const steps = 40;
  for (let i = 2; i < steps; i += 1) {
    const t = i / steps;
    const wide = 2 * r * (1 + t * 1.7);
    g.globalAlpha = 0.075 * power * (1 - t * 0.7);
    const left = x - r * 2.1 * t - wide / 2;
    const top = y + (height - y) * 1.1 * t - wide / 2;
    g.drawImage(soft.canvas, left, top, wide, wide);
  }
  // On the floor the picture lies upside down, line by line wider towards us.
  const line = 1.5;
  for (let down = floor; down < height; down += line) {
    const t = (down - floor) / (height - floor);
    const wide = 2 * r * (1.05 + 1.5 * t);
    g.globalAlpha = Math.min(1, 0.8 * power) * (1 - 0.2 * t) * smooth(t * 6);
    const left = x - r * 0.9 * t - wide / 2;
    g.drawImage(soft.canvas, 0, 299 * (1 - t), 300, 1.4, left, down, wide, line + 0.4);
  }
  g.globalAlpha = 1;
  g.globalCompositeOperation = "source-over";
}

/** As in a camera: a pale window must not burn out, and a dark one must still be seen. */
function exposure(soft: Brush): number {
  const points = soft.getImageData(60, 60, 180, 180).data;
  let sum = 0;
  let count = 0;
  for (let i = 0; i < points.length; i += 16) {
    const [red, green, blue] = points.subarray(i, i + 3) as unknown as [number, number, number]; // prettier-ignore
    sum += red * 0.3 + green * 0.59 + blue * 0.11;
    count += 1;
  }
  return clamp(118 / Math.max(sum / count, 1), 0.5, 1.6);
}
