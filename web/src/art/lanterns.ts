/**
 * The scene of the link checker. The room is painted once for each size. Only the light
 * is painted again, and only while it moves.
 */
import type { LanternData } from "../shownLanterns.ts";
import { type LanternLight, moveLight, settleLight, startLight } from "./lanternMotion.ts";
import {
  drawLanterns,
  drawLight,
  drawMark,
  drawWhiteLight,
  paintLanternRoom,
  pictureHeight,
} from "./lanternPaint.ts";
import { placeSmallWindow, type Size, WIDE, type WindowPlace } from "./places.ts";
import { QUALITIES, type QualityKeeper } from "./quality.ts";
import { brushOf, resize } from "./tools.ts";

const LONG_BREAK = 0.5;
const SHARPEST_ROOM = 1.5;

export class LanternScene {
  private readonly room: HTMLCanvasElement;
  private readonly flow: HTMLCanvasElement;
  private readonly keeper: QualityKeeper;
  private size: Size = { width: 0, height: 0 };
  private place: WindowPlace = { x: 0, y: 0, r: 1, floor: 0 };
  private left = 0;
  private ratio = 1;
  private data: LanternData | null = null;
  private light: LanternLight = startLight(0);
  private isStill = false;
  private timer = 0;
  private last = 0;

  constructor(room: HTMLCanvasElement, flow: HTMLCanvasElement, keeper: QualityKeeper) {
    this.room = room;
    this.flow = flow;
    this.keeper = keeper;
    // The names of the networks are painted, and their font may still be on its way.
    void document.fonts.ready.then(() => this.data && this.draw());
  }

  /** `isStill` is for reduced motion: then every state is there at once. */
  show(data: LanternData, size: Size, isStill: boolean): void {
    const before = this.data;
    const isNew = before === null;
    this.data = data;
    this.isStill = isStill;
    if (size !== this.size) {
      this.size = size;
      this.paintRoom();
    }
    // Another set of lanterns hangs in other places, so nothing could move there.
    const names = (item: LanternData | null) => item?.lanterns.map(({ name }) => name).join();
    if (isNew || isStill || names(before) !== names(data)) {
      this.light = startLight(data.lanterns.length);
      settleLight(this.light, data);
    }
    this.draw();
    this.wake();
  }

  /** Stands still from now on, such as while the page walks to the big window. */
  stop(): void {
    cancelAnimationFrame(this.timer);
    this.timer = 0;
    this.keeper.rest();
  }

  /** The next time it begins again, without moving from an old result. */
  forget(): void {
    this.stop();
    this.data = null;
  }

  private paintRoom(): void {
    const { size, keeper } = this;
    const quality = QUALITIES[keeper.name];
    const hasChip = keeper.most > 30;
    this.place = placeSmallWindow(size);
    this.ratio = hasChip
      ? Math.min(devicePixelRatio, quality.sharp, quality.widest / size.width)
      : 1;
    const high = pictureHeight(size);
    const whole = { x: 0, y: 0, width: size.width, height: high };
    paintLanternRoom(
      resize(this.room, whole, Math.min(this.ratio, SHARPEST_ROOM)),
      size,
      this.place,
    );
    const { x, r } = this.place;
    // Nothing shines further than this.
    const reach = r * 3.1;
    this.left = size.width < WIDE ? 0 : Math.floor(x - reach);
    const right = Math.min(size.width, x + reach);
    const near = { x: this.left, y: 0, width: Math.ceil(right - this.left), height: high };
    resize(this.flow, near, this.ratio);
  }

  private wake(): void {
    if (!this.timer && !this.isStill) {
      this.last = performance.now() / 1000;
      this.keeper.rest();
      this.timer = requestAnimationFrame(this.frame);
    }
  }

  private readonly frame = (time: number): void => {
    const now = time / 1000;
    const { data, keeper } = this;
    if (!data) {
      this.timer = 0;
      return;
    }
    if (now - this.last < 1 / keeper.most - 0.004) {
      this.timer = requestAnimationFrame(this.frame);
      return;
    }
    if (now - this.last > LONG_BREAK) {
      keeper.rest();
    }
    const step = Math.min(now - this.last, 0.1);
    this.last = now;
    const isMoving = moveLight(this.light, data, now, step);
    if (keeper.frame(now)) {
      this.paintRoom();
    }
    this.draw();
    this.timer = isMoving ? requestAnimationFrame(this.frame) : 0;
  };

  private draw(): void {
    const { data, flow, place, size, light } = this;
    if (!data) {
      return;
    }
    const g = brushOf(flow);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, flow.width, flow.height);
    g.scale(this.ratio, this.ratio);
    g.translate(-this.left, 0);
    const picture = { place, size, lanterns: data.lanterns, flames: light.flames };
    drawLight(g, picture);
    drawMark(g, place, data.glass, light.mark);
    drawWhiteLight(g, place, size, light.white, data.file);
    drawLanterns(g, picture);
  }
}
