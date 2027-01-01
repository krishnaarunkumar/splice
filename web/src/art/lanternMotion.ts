/** How the light of the lanterns moves. Only numbers, no painting. */
import type { Lantern, LanternData, Light } from "../shownLanterns.ts";
import { at, clamp, type Point } from "./tools.ts";

/** Everything is from 0 to 1, or a place with the radius of the glass as 1. */
export interface Flame {
  /** How bright the lantern burns. */
  glow: number;
  /** How far its beam reaches towards the glass. */
  reach: number;
  /** How strong the beam is. */
  beam: number;
  /** Its light behind the glass and on the floor. */
  through: number;
  /** How much of the glass it fills. All of it, if it is the only light. */
  wide: number;
  /** How much of it has become white. */
  white: number;
  /** Where the beam meets the glass. */
  x: number;
  y: number;
}

export interface LanternLight {
  flames: Flame[];
  /** The one white light of all that join. */
  white: number;
  /** What is different on a glass that stays dark. */
  mark: number;
}

const GLOW: Record<Light, number> = { off: 0, ready: 0.4, asking: 0.8, through: 1, stopped: 0.16 };
const BEAM: Record<Light, number> = { off: 0, ready: 0, asking: 0.7, through: 1, stopped: 0.3 };

/** About the seconds for two thirds of the way. Short, so that no answer is held up. */
const PACE = { glow: 0.16, reach: 0.13, beam: 0.18, through: 0.2, white: 0.26, place: 0.2 };
const SEARCHING = 0.6;
/** Nobody sees less than this. */
const SAME = 0.004;

export function startLight(count: number): LanternLight {
  return { flames: Array.from({ length: count }, unlit), white: 0, mark: 0 };
}

function unlit(): Flame {
  return { glow: 0, reach: 0, beam: 0, through: 0, wide: 0, white: 0, x: 0, y: 0 };
}

/** The lanterns hang in an arch above the window. Gives the angle of each one. */
export function hangAt(index: number, count: number): number {
  const step = Math.min(0.77, 2.6 / Math.max(count - 1, 1));
  return (index - (count - 1) / 2) * step;
}

/** Where a beam goes. The slow search only says that there is no answer yet. */
function aimOf(lantern: Lantern, index: number, count: number, time: number): Point {
  const angle = hangAt(index, count);
  switch (lantern.light) {
    case "asking":
      return [
        0.58 * Math.sin(time * 0.62 + index * 2.1),
        0.5 * Math.sin(time * 0.47 + index * 1.3 + 0.8),
      ];
    case "through":
      // Lights that do not join must not touch, or they would look white together.
      return at(angle, lantern.joins || count === 1 ? 0.32 : 0.66);
    default:
      // At the edge of the glass, where a beam stops.
      return at(angle, 0.97);
  }
}

/**
 * Moves everything closer to what is known now. It always begins from what is seen, so
 * an answer can come at any time. True if something still moves.
 */
export function moveLight(
  light: LanternLight,
  { lanterns, glass }: LanternData,
  time: number,
  step: number,
): boolean {
  let isMoving = false;
  const near = (value: number, goal: number, pace: number) => {
    if (Math.abs(goal - value) < SAME) {
      return goal;
    }
    isMoving = true;
    return goal + (value - goal) * Math.exp(-step / pace);
  };
  const lit = lanterns.filter((lantern) => lantern.light === "through").length;
  const isOnly = lit === 1 && lanterns.every((lantern) => lantern.light !== "asking");
  lanterns.forEach((lantern, i) => {
    const flame = light.flames[i] ?? (light.flames[i] = unlit());
    const isAsking = lantern.light === "asking";
    // Typing ends a check. Then the beam goes out, and does not move back.
    const hasBeam = BEAM[lantern.light] > 0;
    if (hasBeam) {
      const [x, y] = aimOf(lantern, i, lanterns.length, time);
      if (flame.beam === 0) {
        [flame.x, flame.y] = [x, y];
      }
      const pace = isAsking ? SEARCHING : PACE.place;
      flame.x = near(flame.x, x, pace);
      flame.y = near(flame.y, y, pace);
    }
    isMoving ||= isAsking;
    flame.glow = near(flame.glow, GLOW[lantern.light], PACE.glow);
    flame.beam = near(flame.beam, BEAM[lantern.light], PACE.beam);
    flame.reach = flame.beam === 0 ? 0 : near(flame.reach, 1, PACE.reach);
    // Light can only come through after it has arrived.
    const hasArrived = lantern.light === "through" && flame.reach > 0.9;
    flame.through = near(flame.through, hasArrived ? 1 : 0, PACE.through);
    flame.wide = near(flame.wide, hasArrived && isOnly ? 1 : 0, PACE.through);
    const isWhite = lantern.joins && flame.through > 0.6;
    flame.white = near(flame.white, isWhite ? 1 : 0, PACE.white);
  });
  light.flames.length = lanterns.length;
  const joining = light.flames.filter((_, i) => lanterns[i]?.joins);
  light.white = clamp(joining.length && Math.min(...joining.map((flame) => flame.white)));
  light.mark = near(light.mark, glass === "plain" ? 0 : 1, PACE.white);
  return isMoving;
}

/** Reduced motion, or a page that was just opened: the result is there at once. */
export function settleLight(light: LanternLight, data: LanternData): void {
  for (let i = 0; i < 5; i += 1) {
    moveLight(light, data, 0, Infinity);
  }
}
