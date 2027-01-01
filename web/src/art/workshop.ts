/**
 * The window while downloading. React gives it the data and the places, and this class
 * paints. The wall changes only with the data; everything that moves is on a second
 * canvas, so a frame is cheap.
 */
import { type Break, breakPanes, drawFalling, FALL_SECONDS } from "./broken.ts";
import { blend, type Dye, UNKNOWN_DYE } from "./colors.ts";
import { Ending, type Finish, type FinishedWindow, type Stage } from "./ending.ts";
import {
  drawLevel,
  drawPool,
  drawPour,
  glowOf,
  glowPicture,
  type PaneShape,
  POUR,
} from "./hotglass.ts";
import { layPanes, type Pane, paneAt } from "./panes.ts";
import { type Size, WIDE } from "./places.ts";
import type { PaneState } from "./progress.ts";
import { QUALITIES, type Quality, type QualityKeeper } from "./quality.ts";
import {
  clockwise,
  type GlassPlace,
  laneWidth,
  placeGlass,
  placeMouth,
  rimFor,
} from "./rim.ts";
import {
  type Look,
  type Stream,
  strokeGutter,
  strokeStream,
  type StreamStyle,
  traceLine,
  traceStream,
} from "./streams.ts";
import {
  at,
  type Brush,
  brushOf,
  clamp,
  mix,
  newSheet,
  type Point,
  resize,
  smooth,
  TURN,
} from "./tools.ts";
import { churchBehind, paintBarsOf, paintPane, paintWall, shapeOf } from "./wall.ts";

export interface GlassNetwork {
  id: number;
  /** As in its row. It never changes, and neither does its colour. */
  number: number;
  dye: Dye;
  speed: number;
  isUnplugged: boolean;
}
export interface GlassData {
  /** Another number means another window. */
  download: number;
  /** Sorted by their number. */
  networks: GlassNetwork[];
  panes: PaneState[];
  /** False if it is paused, or if the connection is lost. Then no glass runs. */
  isRunning: boolean;
  /** How much of the finished file was read again, from 0 to 1. */
  checked: number;
  /** False if the file is only read for its fingerprint. Then nothing is compared. */
  isCompared: boolean;
  /** The whole file has arrived, so the end is near. */
  isReading: boolean;
  /** null as long as it is not over. */
  end: Finish | { kind: "wrong" } | null;
}

/** The glass of one network that runs into one pane. */
interface Drop {
  pane: number;
  network: number;
  angle: number;
  /** Two that race for one piece move apart. */
  goal: number;
  /** From the channel to the pane, and then how large the pool is, from 0 to 1. */
  long: number;
  grown: number;
}
interface OldDrop extends Drop {
  gone: number;
  /** The pane was left unfinished, so this glass goes cold. */
  isCold: boolean;
}
interface Pour {
  at: number;
  network: number;
  from: Point;
}

/** With hundreds of pieces a second, only some can be shown in every detail. */
const MOST_POURS = 24;
const FADE = 0.35;
const FADE_COLD = 0.9;
const STREAM_FADE = 1.1;
const GLINT = 0.45;
const WIDEST_WITHOUT_CHIP = 1920;
const LONG_BREAK = 0.5;
/** Soft light looks the same on a sheet with a quarter of the width, and costs little. */
const SOFT = 4;
/** The edge of a pane that was compared, and of one that was only read. */
const COMPARED = "#f0cf86";
const READ = "#a99d8c";

export class Workshop {
  private readonly wall: HTMLCanvasElement;
  private readonly flow: HTMLCanvasElement;
  private readonly keeper: QualityKeeper;
  private size: Size = { width: 0, height: 0 };
  private glass: GlassPlace = { x: 0, y: 0, R: 1 };
  /** The part of the page where glass can run. */
  private near = { x: 0, y: 0, width: 1, height: 1 };
  private ratio = 1;
  private data: GlassData | null = null;
  private panes: Pane[] = [];
  private shapes: PaneShape[] = [];
  /** What each pane looks like on the wall, so that none is painted twice. */
  private painted: string[] = [];
  private backs: (string | null)[] = [];
  private levels: number[] = [];
  /** Who worked on each pane last. Its glass keeps that colour while it sinks. */
  private lastWorkers: number[] = [];
  private marks: Point[] = [];
  private streams: Stream[] = [];
  private drops = new Map<string, Drop>();
  private leaving: OldDrop[] = [];
  /** Panes that a stream runs into right now. */
  private reached = new Set<number>();
  private pours = new Map<number, Pour>();
  private glints: { pane: number; at: number }[] = [];
  /** All soft lights of one frame. Each at full size took most of the time. */
  private softLight = newSheet(1, 1);
  private readonly glows = new Map<string, HTMLCanvasElement>();
  private checked = 0;
  private watched: number | null = null;
  private clock = 0;
  private timer = 0;
  private last = 0;
  /** Reduced motion: every state appears at once. */
  isStill = false;
  private quietUntil = 0;
  private readonly ending: Ending;
  /** After a wrong checksum: how each pane breaks, and when somebody saw it first. */
  private breaks: Break[] = [];
  private brokenAt: number | null = null;
  /** Downloads whose end was shown. It is played only once. */
  private readonly seen = new Set<number>();

  constructor(
    wall: HTMLCanvasElement,
    flow: HTMLCanvasElement,
    stage: Stage,
    keeper: QualityKeeper,
  ) {
    this.wall = wall;
    this.flow = flow;
    this.ending = new Ending(stage);
    this.keeper = keeper;
  }

  hasSeenEndOf(download: number): boolean {
    return this.seen.has(download);
  }

  get quality(): Quality {
    return QUALITIES[this.keeper.name];
  }

  /* ---------------- data ---------------- */

  show(data: GlassData, size: Size, marks: Point[]): void {
    this.clock = performance.now() / 1000;
    const before = this.data;
    const isNew = before?.download !== data.download;
    const isOtherWindow = isNew || before?.panes.length !== data.panes.length;
    const isOtherPlace =
      isNew ||
      before?.networks.length !== data.networks.length ||
      size.width !== this.size.width ||
      size.height !== this.size.height;
    this.data = data;
    this.size = size;
    if (isOtherWindow) {
      this.forget();
      this.panes = layPanes(data.panes.length);
      this.shapes = this.panes.map(shapeOf);
      this.levels = data.panes.map((pane) => pane.saved);
      this.backs = data.panes.map(() => null);
      this.checked = Math.floor(data.checked * data.panes.length);
    } else if (before) {
      this.compare(before.panes, data.panes);
    }
    const isNewEnd = (data.end?.kind ?? null) !== (before?.end?.kind ?? null);
    const isNewPicture = isOtherWindow || isOtherPlace || isNewEnd;
    if (isNewPicture) {
      this.ending.clear();
      this.breaks = [];
      this.breakWindow();
      this.paintAll();
    }
    if (data.isReading) {
      this.ending.prepare(this.finishedWindow());
    }
    // The rows of a finished file have other places, but its last glass still runs off.
    this.placeStreams(data.end && this.marks.length > 0 ? this.marks : marks);
    data.panes.forEach(({ workers }, i) => {
      this.lastWorkers[i] = workers[0] ?? this.lastWorkers[i] ?? 0;
    });
    this.updateDrops(before?.panes ?? []);
    this.updateChecked();
    this.paintChanges();
    if (isNewPicture) {
      this.showEnd();
    }
    if (this.clock < this.quietUntil) {
      this.draw();
    }
    this.wake();
  }

  watch(network: number | null): void {
    this.watched = network;
    this.wake();
  }

  /** The network of the pane at a place on the page, or null. */
  networkAt(x: number, y: number): number | null {
    const place: Point = [
      (x - this.glass.x) / this.glass.R,
      (y - this.glass.y) / this.glass.R,
    ];
    const pane = this.data?.panes[paneAt(this.panes, place)];
    const network = pane?.workers[0] ?? pane?.painter ?? 0;
    // Glass of an unknown network has no stream that could be watched.
    return this.networkOf(network) ? network : null;
  }

  /** While the page walks to the window, no glass runs yet. */
  waitFor(seconds: number): void {
    this.quietUntil = performance.now() / 1000 + seconds;
  }

  stop(): void {
    cancelAnimationFrame(this.timer);
    this.timer = 0;
    this.keeper.rest();
  }

  private breakWindow(): void {
    const { end, download } = this.data as GlassData;
    if (end?.kind === "wrong") {
      const isShort = this.isStill || this.seen.has(download);
      this.breaks = breakPanes(this.panes, this.shapes);
      this.brokenAt = isShort ? -Infinity : null;
      // Hot glass goes cold at once, and that is why it cracks.
      this.pours.clear();
      this.drops.clear();
    }
  }

  /** Played if it is new. Otherwise, such as in another size, the result is there. */
  private showEnd(): void {
    const { end, download } = this.data as GlassData;
    if (!end) {
      // It may have been tried again, and then its next end is new.
      this.seen.delete(download);
      return;
    }
    const isShort = this.isStill || this.seen.has(download);
    this.seen.add(download);
    if (end.kind !== "wrong") {
      this.ending.begin(end, this.finishedWindow(), isShort);
      this.hideWindow();
    }
  }

  private finishedWindow(): FinishedWindow {
    const { size, glass, wall, shapes } = this;
    return {
      size,
      glass,
      wall,
      shapes,
      church: churchBehind(size, glass),
      rim: rimFor(this.data?.networks.length ?? 0),
      sharp: this.ratio,
      morningSharp: this.quality.morning,
      hasChip: this.hasChip,
    };
  }

  private get hasChip(): boolean {
    return this.keeper.most > 30;
  }

  /** From further away, the church has a window of its own. */
  private hideWindow(): void {
    const isHidden = this.ending.hidesWall();
    for (const canvas of [this.wall, this.flow]) {
      canvas.style.visibility = isHidden ? "hidden" : "inherit";
    }
  }

  private forget(): void {
    this.streams = [];
    this.drops.clear();
    this.leaving = [];
    this.pours.clear();
    this.glints = [];
    this.lastWorkers = [];
    this.watched = null;
  }

  /** Nothing if nobody knows which network it was. */
  private networkOf(id: number): GlassNetwork | undefined {
    return this.data?.networks.find((item) => item.id === id);
  }

  private dyeFor(id: number): Dye {
    return this.networkOf(id)?.dye ?? UNKNOWN_DYE;
  }

  /** What happened to each pane since the last message. */
  private compare(before: readonly PaneState[], now: readonly PaneState[]): void {
    now.forEach((pane, i) => {
      const old = before[i];
      if (!old) {
        return;
      }
      if (pane.isDone) {
        this.backs[i] = null;
        if (!old.isDone && !this.isStill && this.pours.size < MOST_POURS) {
          const from = this.pourPlace(i);
          this.pours.set(i, { at: this.clock, network: pane.painter, from });
        }
      } else if (pane.waiting > old.waiting) {
        const left = old.workers.find((id) => !pane.workers.includes(id));
        this.backs[i] = left ? this.dyeFor(left).light : null;
      } else if (pane.workers.length > 0) {
        this.backs[i] = null;
      }
    });
  }

  private pourPlace(pane: number): Point {
    const drop = [...this.drops.values()].find((item) => item.pane === pane);
    return drop ? this.placeOf(drop) : (this.shapes[pane]?.middle ?? [0, 0]);
  }

  private placeOf({ pane, angle }: Drop): Point {
    const { r0, r1 } = this.panes[pane] as Pane;
    return at(angle, r0 === 0 && this.panes.length === 1 ? 0 : (r0 + r1) / 2);
  }

  private updateDrops(before: readonly PaneState[]): void {
    const { data } = this;
    if (!data) {
      return;
    }
    const wanted = new Set<string>();
    data.panes.forEach((pane, i) => {
      for (const network of data.isRunning && !pane.isDone ? pane.workers : []) {
        const key = `${i}:${network}`;
        if (this.networkOf(network)) {
          wanted.add(key);
          if (!this.drops.has(key)) {
            const angle = this.chooseAngle(i);
            const fresh = { pane: i, network, angle, goal: angle, long: 0, grown: 0 };
            this.drops.set(key, fresh);
          }
        }
      }
    });
    for (const [key, drop] of this.drops) {
      if (!wanted.has(key)) {
        this.drops.delete(key);
        const waited = before[drop.pane]?.waiting ?? 0;
        const isCold = (data.panes[drop.pane]?.waiting ?? 0) > waited;
        if (!this.isStill && drop.long === 1) {
          this.leaving.push({ ...drop, gone: this.clock, isCold });
        }
      }
    }
    this.spreadRacers();
  }

  /** Side by side, sorted by network so that they do not change places. */
  private spreadRacers(): void {
    const together = new Map<number, Drop[]>();
    for (const drop of this.drops.values()) {
      together.set(drop.pane, [...(together.get(drop.pane) ?? []), drop]);
    }
    for (const [pane, drops] of together) {
      if (drops.length > 1) {
        const { a0, a1 } = this.panes[pane] as Pane;
        drops.sort((a, b) => a.network - b.network);
        drops.forEach((drop, i) => {
          drop.goal = mix(a0, a1, (i + 0.5) / drops.length);
        });
      }
    }
  }

  /** A place in the pane where its stream does not run over another one. */
  private chooseAngle(pane: number): number {
    const { a0, a1 } = this.panes[pane] as Pane;
    const middle = (a0 + a1) / 2;
    const room = (a1 - a0) * 0.22;
    const others = [...this.drops.values()].map((drop) => drop.angle);
    const space = (angle: number) =>
      Math.min(9, ...others.map((other) => Math.abs(shortWay(angle - other))));
    let best = middle;
    for (const angle of [middle - room, middle + room]) {
      if (space(best) < 0.09 && space(angle) > space(best) + 0.02) {
        best = angle;
      }
    }
    return best;
  }

  private updateChecked(): void {
    const { data } = this;
    if (!data) {
      return;
    }
    const to = Math.floor(data.checked * data.panes.length);
    for (let pane = this.checked; pane < to && !this.isStill; pane += 1) {
      this.glints.push({ pane, at: this.clock });
    }
    this.checked = to;
  }

  /* ---------------- places ---------------- */

  /** `marks`: the middle of the numbers beside the list, on the page. */
  private placeStreams(marks: Point[]): void {
    const { data, size, glass } = this;
    if (!data) {
      return;
    }
    this.marks = marks;
    const isNarrow = size.width < WIDE;
    this.streams = data.networks.map((network, index) => {
      const old = this.streams.find((item) => item.network === network.id);
      const [x, y] = this.marks[index] ?? [glass.x, glass.y];
      const mark: Point = [(x - glass.x) / glass.R, (y - glass.y) / glass.R];
      const mouth = placeMouth(mark, index, data.networks.length, isNarrow);
      const fresh = { pipe: 0, reach: 0, run: 0, cold: null };
      // Plugged in again: its glass begins at the mark.
      const isBack = old !== undefined && old.cold !== null && !network.isUnplugged;
      const { pipe, reach, run, cold } = old && !isBack ? old : fresh;
      return {
        network: network.id,
        dye: network.dye,
        mouth,
        pipe,
        reach,
        run,
        speed: network.speed,
        cold: network.isUnplugged ? (cold ?? this.clock) : null,
      };
    });
  }

  private paintAll(): void {
    const { data, size, quality } = this;
    if (!data) {
      return;
    }
    const count = data.networks.length;
    this.glass = placeGlass(size, count);
    const { x, y, R } = this.glass;
    const rim = R * rimFor(count);
    this.ratio = this.hasChip
      ? Math.min(devicePixelRatio, quality.sharp, quality.widest / size.width)
      : // The exact size is the cheapest one, because nothing must be stretched.
        Math.min(1, WIDEST_WITHOUT_CHIP / size.width);
    const isNarrow = size.width < WIDE;
    const left = isNarrow ? 0 : Math.max(0, size.width * 0.2);
    const top = isNarrow ? Math.max(0, y - rim - 90) : 0;
    this.near = {
      x: left,
      y: top,
      width: Math.ceil(Math.min(size.width, x + rim + 30) - left),
      height: Math.ceil(size.height - top),
    };
    const wall = resize(this.wall, { x: 0, y: 0, ...size }, Math.min(this.ratio, 1.5));
    resize(this.flow, this.near, this.ratio);
    this.softLight = newSheet(this.flow.width / SOFT, this.flow.height / SOFT);
    paintWall(wall, size, this.glass, data.networks.map(({ dye }) => dye));
    this.onGlass(wall, () => paintBarsOf(wall, this.shapes));
    this.hideWindow();
    this.painted = [];
    this.paintChanges();
  }

  /** Paints with radius 1, and with 0,0 in the middle of the window. */
  private onGlass(g: Brush, paint: () => void): void {
    g.save();
    g.translate(this.glass.x, this.glass.y);
    g.scale(this.glass.R, this.glass.R);
    paint();
    g.restore();
  }

  /* ---------------- the wall ---------------- */

  private paintChanges(): void {
    const { data } = this;
    if (!data) {
      return;
    }
    const g = brushOf(this.wall);
    this.onGlass(g, () => {
      data.panes.forEach((pane, index) => {
        const pour = this.pours.get(index);
        // Under glass that is still hot, the pane stays dark until it has set.
        const isHot = pour !== undefined && this.clock - pour.at < POUR.set - 0.1;
        const broken = this.breaks[index];
        const isEmpty = broken?.isGone || (pane.isDone && isHot);
        const saved = isEmpty ? 0 : pane.saved;
        const back = this.backs[index] ?? null;
        const isChecked = index < this.checked && !broken;
        const edge = !isChecked ? null : data.isCompared ? COMPARED : READ;
        const crack = broken && !broken.isGone ? broken.crack : null;
        const dye = this.dyeFor(pane.painter);
        const key = [saved.toFixed(2), dye.main, dye.pattern, back, edge, !!broken];
        if (this.painted[index] === key.join()) {
          return;
        }
        this.painted[index] = key.join();
        const look = { index, saved, dye, back, edge, crack };
        paintPane(g, this.panes[index] as Pane, this.shapes[index] as PaneShape, look);
      });
    });
  }

  /* ---------------- what moves ---------------- */

  private wake(): void {
    if (!this.timer) {
      this.last = performance.now() / 1000;
      this.keeper.rest();
      this.timer = requestAnimationFrame(this.frame);
    }
  }

  /** `time` is the same for every frame of the screen. A clock of our own would shake,
      and then some frames would seem to come too early. */
  private readonly frame = (time: number): void => {
    const now = time / 1000;
    // Not every frame of the screen, if that would be more than we want to paint.
    if (now - this.last < 1 / this.keeper.most - 0.004) {
      this.timer = requestAnimationFrame(this.frame);
      return;
    }
    if (now < this.quietUntil && !this.isStill) {
      this.timer = requestAnimationFrame(this.frame);
      return;
    }
    if (now - this.last > LONG_BREAK) {
      this.keeper.rest();
    }
    // After a break or in a hidden tab, nothing may jump.
    const step = Math.min(now - this.last, 0.1);
    this.last = now;
    this.clock = now;
    this.brokenAt ??= now;
    this.move(step);
    this.paintChanges();
    this.ending.frame(now);
    this.hideWindow();
    if (!this.ending.hidesWall()) {
      this.draw();
    }
    // During an ending nothing is painted again. A new level counts from the next file.
    if (!this.data?.end && !this.ending.isPreparing && this.keeper.frame(now)) {
      this.paintAll();
    }
    this.timer = this.isMoving() ? requestAnimationFrame(this.frame) : 0;
  };

  private isMoving(): boolean {
    const { data } = this;
    if (!data || this.isStill) {
      return false;
    }
    return (
      data.isRunning ||
      this.ending.isRunning ||
      this.ending.isPreparing ||
      this.isFalling() ||
      this.pours.size + this.leaving.length + this.glints.length > 0 ||
      this.streams.some(
        ({ cold, pipe }) =>
          (cold === null && pipe > 0) ||
          (cold !== null && this.clock - cold < STREAM_FADE),
      ) ||
      this.levels.some((level, i) => Math.abs(level - this.levelOf(i)) > 0.002)
    );
  }

  private isFalling(): boolean {
    return this.breaks.length > 0 && this.fallTime() < FALL_SECONDS;
  }

  private fallTime(): number {
    return this.brokenAt === null ? 0 : this.clock - this.brokenAt;
  }

  /** Glass can only stand in a pane once its stream is there. */
  private levelOf(pane: number): number {
    const state = this.data?.panes[pane];
    return (this.reached.has(pane) ? state?.level : state?.saved) ?? 0;
  }

  private move(step: number): void {
    const { clock } = this;
    for (const [pane, pour] of this.pours) {
      if (clock - pour.at > POUR.end) {
        this.pours.delete(pane);
      }
    }
    this.glints = this.glints.filter((glint) => clock - glint.at < GLINT);
    this.leaving = this.leaving.filter(
      (drop) => clock - drop.gone < (drop.isCold ? FADE_COLD : FADE),
    );
    this.reached = new Set(
      [...this.drops.values()].filter((d) => d.grown > 0).map((drop) => drop.pane),
    );
    // Four messages a second would look like jumps. This never runs ahead of the data.
    const part = this.isStill ? 1 : 1 - Math.exp(-step * 7);
    this.levels = this.levels.map((level, i) => mix(level, this.levelOf(i), part));
    for (const stream of this.streams) {
      if (stream.cold === null) {
        this.moveStream(stream, step);
      }
    }
  }

  private moveStream(stream: Stream, step: number): void {
    const drops = [...this.drops.values()].filter(
      (drop) => drop.network === stream.network,
    );
    const wayTo = (drop: Drop) => clockwise(stream.mouth.angle, drop.angle);
    const goal = Math.max(0, ...drops.map(wayTo));
    const isOn = drops.length > 0;
    if (this.isStill) {
      stream.pipe = isOn ? 1 : 0;
      stream.reach = goal;
      for (const drop of drops) {
        drop.long = drop.grown = 1;
        drop.angle = drop.goal;
      }
      return;
    }
    stream.pipe = clamp(stream.pipe + (isOn ? step / 0.35 : -step / 0.6));
    if (stream.pipe === 1 || !isOn) {
      const rest = goal - stream.reach;
      const way = rest * (1 - Math.exp(-step * 6)) + Math.sign(rest) * step * 0.3;
      stream.reach += clamp(way, -Math.abs(rest), Math.abs(rest));
    }
    stream.run += (0.045 + (stream.speed / 1024 ** 2) * 0.045) * step;
    for (const drop of drops) {
      drop.angle = mix(drop.angle, drop.goal, 1 - Math.exp(-step * 6));
      if (stream.reach >= wayTo(drop) - 0.03) {
        drop.long = clamp(drop.long + step / 0.3);
        if (drop.long === 1) {
          drop.grown = clamp(drop.grown + step / 0.4);
        }
      }
    }
  }

  private draw(): void {
    const g = brushOf(this.flow);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, this.flow.width, this.flow.height);
    g.scale(this.ratio, this.ratio);
    g.translate(-this.near.x, -this.near.y);
    g.lineJoin = "round";
    g.lineCap = "round";
    this.onGlass(g, () => {
      this.drawWatched(g);
      const lane = laneWidth(this.streams.length);
      // At the end the rows have no marks any more.
      for (const { mouth } of this.data?.end ? [] : this.streams) {
        strokeGutter(g, mouth, lane);
      }
      // The watched one comes last, so that it is on top.
      const order = [...this.streams].sort(
        (a, b) =>
          Number(a.network === this.watched) - Number(b.network === this.watched),
      );
      for (const stream of order) {
        this.drawStream(g, stream);
      }
      this.drawLevels(g);
      for (const stream of order) {
        this.drawDrops(g, stream);
      }
      this.drawPours(g);
      this.drawGlints(g);
      this.drawFallingPanes(g);
    });
  }

  private styleOf(stream: Stream, isCold = stream.cold !== null): StreamStyle {
    const { halo, glints } = this.quality;
    let look: Look = "plain";
    if (this.watched !== null) {
      look = stream.network === this.watched ? "watched" : "dim";
    }
    return {
      lane: laneWidth(this.streams.length),
      dye: stream.dye,
      look,
      isCold,
      halo,
      glints: this.isStill ? "none" : glints ? "all" : "start",
    };
  }

  private drawStream(g: Brush, stream: Stream): void {
    const age = stream.cold === null ? 0 : (this.clock - stream.cold) / STREAM_FADE;
    if (!stream.pipe || age >= 1 || (stream.cold !== null && this.isStill)) {
      return;
    }
    g.globalAlpha = 1 - smooth(age);
    traceStream(g, stream);
    strokeStream(g, stream, this.styleOf(stream), () => traceStream(g, stream, 0));
    g.globalAlpha = 1;
  }

  /** The glass that has arrived in each pane, but is not safe yet. */
  private drawLevels(g: Brush): void {
    this.data?.panes.forEach((pane, i) => {
      const level = this.levels[i] ?? 0;
      const pour = this.pours.get(i);
      const isUnder = pour && this.clock - pour.at < POUR.spread;
      if ((pane.isDone && !isUnder) || (!isUnder && level <= pane.saved)) {
        return;
      }
      const network = this.lastWorkers[i] || pane.painter;
      const isBehind = this.watched !== null && network !== this.watched;
      g.globalAlpha = isBehind ? 0.45 : 1;
      const dye = this.dyeFor(network);
      const phase = this.isStill ? 0 : this.clock * 2.4 + i;
      const saved = isUnder ? 0 : pane.saved;
      drawLevel(g, this.shapes[i] as PaneShape, saved, level, dye, phase);
      g.globalAlpha = 1;
    });
  }

  private drawDrops(g: Brush, stream: Stream): void {
    const isMine = (drop: Drop) => drop.network === stream.network;
    const old = this.leaving.filter(isMine);
    const now = [...this.drops.values()].filter(isMine);
    for (const drop of old) {
      const way = (this.clock - drop.gone) / (drop.isCold ? FADE_COLD : FADE);
      g.globalAlpha = drop.isCold ? 1 - smooth(way) : 1;
      // The end of finished glass runs into the pane. Cold glass stays and fades.
      this.drawDrop(g, stream, drop, drop.isCold ? 0 : way, drop.isCold);
      if (drop.isCold) {
        this.drawPoolOf(g, drop, 1 - smooth(way));
      }
    }
    g.globalAlpha = 1;
    for (const drop of now) {
      this.drawDrop(g, stream, drop, 0, false);
    }
    for (const drop of now) {
      g.globalAlpha = this.styleOf(stream).look === "dim" ? 0.45 : 1;
      this.drawPoolOf(g, drop, 1);
      g.globalAlpha = 1;
    }
  }

  private drawDrop(
    g: Brush,
    stream: Stream,
    drop: Drop,
    from: number,
    isCold: boolean,
  ): void {
    if (drop.long <= 0) {
      return;
    }
    const deep = Math.hypot(...this.placeOf(drop));
    const placeAt = (part: number) => at(drop.angle, mix(stream.mouth.lane, deep, part));
    traceLine(g, placeAt(from), placeAt(drop.long));
    const isPale = isCold || stream.cold !== null;
    const style = this.styleOf(stream, isPale);
    strokeStream(g, stream, { ...style, glints: this.isStill ? "none" : "all" });
  }

  private drawPoolOf(g: Brush, drop: Drop, size: number): void {
    const shape = this.shapes[drop.pane] as PaneShape;
    const racers = this.data?.panes[drop.pane]?.workers.length ?? 1;
    const grown = 1 - (1 - drop.grown) ** 3;
    const network = this.networkOf(drop.network);
    const pool = {
      place: this.placeOf(drop),
      // Two that race for one pane need room for both numbers.
      size: Math.min(shape.pool, 0.2) * (racers > 1 ? 0.7 : 1) * size,
      grown,
      phase: this.isStill ? 0 : this.clock * 2.2 + drop.pane,
      number: String(network?.number ?? ""),
    };
    drawPool(g, shape, pool, network?.dye ?? UNKNOWN_DYE);
  }

  private drawPours(g: Brush): void {
    this.drawGlows(g);
    for (const [pane, pour] of this.pours) {
      const shape = this.shapes[pane] as PaneShape;
      drawPour(g, shape, pour.from, this.clock - pour.at, this.dyeFor(pour.network));
    }
  }

  private drawGlows(g: Brush): void {
    const soft = this.softLight;
    // The lights of many panes add up, and would hide the window.
    const less = 1 / (1 + Math.max(0, this.pours.size - 4) * 0.2);
    let [left, top, right, foot] = [Infinity, Infinity, -Infinity, -Infinity];
    soft.setTransform(1, 0, 0, 1, 0, 0);
    for (const [pane, pour] of this.pours) {
      const shape = this.shapes[pane] as PaneShape;
      const glow = glowOf(shape, this.clock - pour.at);
      if (!glow) {
        continue;
      }
      if (left === Infinity) {
        soft.clearRect(0, 0, soft.canvas.width, soft.canvas.height);
        soft.globalCompositeOperation = "lighter";
      }
      const scale = this.ratio / SOFT;
      const r = glow.r * this.glass.R * scale;
      const x = (this.glass.x + shape.middle[0] * this.glass.R - this.near.x) * scale;
      const y = (this.glass.y + shape.middle[1] * this.glass.R - this.near.y) * scale;
      soft.globalAlpha = glow.light * less;
      soft.drawImage(this.glowFor(pour.network), x - r, y - r, r * 2, r * 2);
      [left, top] = [Math.min(left, x - r), Math.min(top, y - r)];
      [right, foot] = [Math.max(right, x + r), Math.max(foot, y + r)];
    }
    if (left === Infinity) {
      return;
    }
    // Only the part with light, because the whole sheet would cost more.
    left = Math.max(0, Math.floor(left));
    top = Math.max(0, Math.floor(top));
    const width = Math.min(soft.canvas.width, Math.ceil(right)) - left;
    const height = Math.min(soft.canvas.height, Math.ceil(foot)) - top;
    g.save();
    g.setTransform(SOFT, 0, 0, SOFT, 0, 0);
    g.globalCompositeOperation = "lighter";
    g.drawImage(soft.canvas, left, top, width, height, left, top, width, height);
    g.restore();
  }

  private glowFor(network: number): HTMLCanvasElement {
    const dye = this.dyeFor(network);
    let glow = this.glows.get(dye.main);
    if (!glow) {
      glow = glowPicture(blend(dye.light, "#ffa64a", 0.55));
      this.glows.set(dye.main, glow);
    }
    return glow;
  }

  private drawFallingPanes(g: Brush): void {
    if (!this.isFalling()) {
      return;
    }
    this.breaks.forEach((broken, i) => {
      const pane = this.data?.panes[i];
      if (broken.isGone && pane) {
        const color = blend(this.dyeFor(pane.painter).main, "#0a0808", 0.15);
        drawFalling(g, this.shapes[i] as PaneShape, broken, color, this.fallTime());
      }
    });
  }

  private drawGlints(g: Brush): void {
    g.fillStyle = "#ffeebc";
    for (const { pane, at: start } of this.glints) {
      g.globalAlpha = clamp(1 - (this.clock - start) / GLINT) * 0.55;
      g.fill((this.shapes[pane] as PaneShape).path);
    }
    g.globalAlpha = 1;
  }

  /** The panes of the watched network get a light edge. The others step back. */
  private drawWatched(g: Brush): void {
    if (this.watched === null || !this.data) {
      return;
    }
    const mine = new Path2D();
    const others = new Path2D();
    this.data.panes.forEach((pane, i) => {
      if (pane.saved > 0) {
        const isMine = pane.painter === this.watched;
        (isMine ? mine : others).addPath((this.shapes[i] as PaneShape).path);
      }
    });
    g.fillStyle = "#080605a0";
    g.fill(others);
    g.strokeStyle = "#fff2cf";
    g.lineWidth = 0.01;
    g.stroke(mine);
  }
}

/** The same angle, between minus half a turn and half a turn. */
function shortWay(angle: number): number {
  return angle - Math.round(angle / TURN) * TURN;
}
