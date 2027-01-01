/** A wrong checksum: every pane cracks, and a third of them falls out. No picture. */
import type { PaneShape } from "./hotglass.ts";
import type { Pane } from "./panes.ts";
import { type Brush, randomFrom, TURN } from "./tools.ts";

export interface Break {
  crack: Path2D;
  isGone: boolean;
  /** How the pane falls. */
  wait: number;
  aside: number;
  spin: number;
}

const GONE = 0.36;
/** Seconds until the last one has left the page. */
export const FALL_SECONDS = 2.6;

export function breakPanes(panes: readonly Pane[], shapes: readonly PaneShape[]): Break[] {
  const random = randomFrom(9);
  return panes.map(({ r0, r1 }, i) => {
    const long = (r1 - r0) * 0.8 * 0.3;
    const arms = Math.floor(random.range(3, 6));
    const turn = random() * TURN;
    const crack = new Path2D();
    for (let arm = 0; arm < arms; arm += 1) {
      let [x, y] = shapes[i]?.middle ?? [0, 0];
      let angle = turn + (arm * TURN) / arms;
      crack.moveTo(x, y);
      for (let part = 0; part < 4; part += 1) {
        angle += random.range(-0.5, 0.5);
        x += Math.cos(angle) * long;
        y += Math.sin(angle) * long;
        crack.lineTo(x, y);
      }
    }
    return {
      crack,
      // A window of one pane would be empty.
      isGone: random() < GONE && panes.length > 1,
      wait: random.range(0.25, 1),
      aside: random.range(-0.12, 0.12),
      spin: random.range(-2.4, 2.4),
    };
  });
}

/** One pane on its way down, `time` seconds after the end. */
export function drawFalling(
  g: Brush,
  { path, middle: [x, y] }: PaneShape,
  { wait, aside, spin }: Break,
  color: string,
  time: number,
): void {
  const t = Math.max(0, time - wait);
  g.save();
  g.translate(x + aside * t, y + 2.4 * t * t);
  g.rotate(spin * t);
  g.translate(-x, -y);
  g.fillStyle = color;
  g.fill(path);
  if (t > 0) {
    g.strokeStyle = "#ffffff50";
    g.lineWidth = 0.004;
    g.stroke(path);
  }
  g.restore();
}
