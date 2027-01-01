import { type CSSProperties, useLayoutEffect, useRef, useState } from "react";

import { paintChurch } from "../art/church.ts";
import type { Stage } from "../art/ending.ts";
import { paintMoonbeams, paintMoonWindow, paintShade } from "../art/moonlight.ts";
import { LanternScene } from "../art/lanterns.ts";
import { NARROW_HEIGHT, placeSmallWindow, placeWindow, type Size, WIDE, type WindowPlace } from "../art/places.ts";
import { hasGraphicsChip, QUALITY_KEY, QualityKeeper } from "../art/quality.ts";
import { placeGlass } from "../art/rim.ts";
import { paintCalmWall } from "../art/stone.ts";
import { type Brush, brushOf } from "../art/tools.ts";
import { Workshop } from "../art/workshop.ts";
import type { LanternData } from "../shownLanterns.ts";
import { useReducedMotion } from "./useReducedMotion.ts";

/** Sharper than this cannot be seen on stone, but it costs memory and time. */
const SHARPEST = 1.5;
const WIDEST = 2560;
const AFTER_RESIZE = 150;
/** Seconds. The glass starts when we have almost arrived. See index.css. */
const WALK_IN = 1.3;

/** Only a wall, the empty church in moonlight, the small window of the link checker, the
    window at work, or the church with the finished window. */
export type Mode = "calm" | "quiet" | "checker" | "working" | "finished";

interface Props {
  mode: Mode;
  size: Size;
  /** The stone around the window has a channel for each. */
  networks: number;
  lanterns: LanternData;
  /** The small window of the link checker becomes the one of this download. */
  grows: boolean;
  onReady: (workshop: Workshop) => void;
}

/**
 * The room behind every screen. When a download starts, we walk from the moonlit church
 * to its window. Both pictures are zoomed together, so that the window of one always
 * lies on the window of the other while they change over.
 */
export function Room(props: Props) {
  const { mode, size, networks, lanterns, grows, onReady } = props;
  const calm = useRef<HTMLCanvasElement>(null);
  const church = useRef<HTMLCanvasElement>(null);
  const smallRoom = useRef<HTMLCanvasElement>(null);
  const smallLight = useRef<HTMLCanvasElement>(null);
  const wall = useRef<HTMLCanvasElement>(null);
  const flow = useRef<HTMLCanvasElement>(null);
  const world = useRef<HTMLDivElement>(null);
  const shop = useRef<Workshop>(null);
  const scene = useRef<LanternScene>(null);
  const isStill = useReducedMotion();
  const painted = useRef<Size>(null);
  const isNarrow = size.width < WIDE;
  const walk = useWalk(mode, grows);

  // Before the browser shows anything, so that the page is never black.
  useLayoutEffect(() => {
    if (calm.current) {
      paintCalmWall(prepare(calm.current, size), size);
    }
  }, [size]);
  useLayoutEffect(() => {
    if (church.current && mode === "quiet" && painted.current !== size) {
      const area = isNarrow ? { ...size, height: NARROW_HEIGHT } : size;
      paintNight(prepare(church.current, area), area);
      painted.current = size;
    }
  }, [size, isNarrow, mode]);
  useLayoutEffect(() => {
    const layers = world.current?.querySelectorAll("canvas") ?? [];
    const [night, morning, picture] = layers;
    if (wall.current && flow.current && world.current && night && morning && picture) {
      const stage: Stage = { world: world.current, night, morning, picture };
      const wish = localStorage.getItem(QUALITY_KEY);
      const keeper = new QualityKeeper(hasGraphicsChip(), wish);
      const workshop = new Workshop(wall.current, flow.current, stage, keeper);
      shop.current = workshop;
      if (smallRoom.current && smallLight.current) {
        scene.current = new LanternScene(smallRoom.current, smallLight.current, keeper);
      }
      onReady(workshop);
      return () => {
        workshop.stop();
        scene.current?.forget();
      };
    }
  }, [onReady]);
  useLayoutEffect(() => {
    if (mode === "working" && (walk === "walk-in" || walk === "grow")) {
      shop.current?.waitFor(WALK_IN);
    }
  }, [mode, walk]);

  useLayoutEffect(() => {
    if (mode === "checker") {
      scene.current?.show(lanterns, size, isStill);
    } else {
      // It is still seen while it grows, so the picture stays as it was.
      scene.current?.forget();
    }
  }, [mode, lanterns, size, isStill]);

  const way = between(placeWindow(size), size, networks);
  const small = between(placeSmallWindow(size), size, networks);
  const isWorking = mode === "working" || mode === "finished";
  return (
    <>
      <canvas ref={calm} aria-hidden className="pointer-events-none fixed top-0 left-0 -z-20" />
      <div
        aria-hidden
        className={`room ${walk} ${isNarrow ? "absolute" : "fixed"}`}
        style={{ height: size.height }}
      >
        <canvas
          ref={church}
          className="layer"
          style={layer(mode === "quiet", way.toWork)}
        />
        <div className="layer" style={layer(mode === "checker", small.toWork)}>
          <canvas ref={smallRoom} className="absolute" />
          <canvas ref={smallLight} className="absolute" />
        </div>
        <div className="layer work" style={layer(isWorking, mode === "checker" ? small.toChurch : way.toChurch)}>
          <canvas ref={wall} className="absolute" />
          <canvas ref={flow} className="absolute" />
          {/* Painted by art/ending.ts. */}
          <div ref={world} className="world">
            <canvas />
            <canvas />
            <canvas />
          </div>
        </div>
      </div>
    </>
  );
}

/** Nothing moves when the page opens or a screen changes. Only a start grows. */
function useWalk(
  mode: Mode,
  grows: boolean,
): "" | "walk-in" | "grow" | "walk-back" | "nightfall" | "daybreak" {
  const [walk, setWalk] = useState({ mode, from: mode });
  if (walk.mode !== mode) {
    setWalk({ mode, from: walk.mode });
  }
  if (walk.from === "calm" || mode === "calm") {
    return "";
  }
  if (mode === "checker") {
    return "";
  }
  if (walk.from === "checker") {
    return !grows || mode === "quiet" ? "" : mode === "finished" ? "daybreak" : "grow";
  }
  if (walk.from === "finished") {
    // We already stand in the church, so only the light changes.
    return mode === "quiet" ? "nightfall" : "";
  }
  if (walk.from === "quiet") {
    return mode === "finished" ? "daybreak" : "walk-in";
  }
  return "walk-back";
}

function layer(isShown: boolean, away: string): CSSProperties {
  return isShown
    ? { opacity: 1, visibility: "visible", transform: "none" }
    : { opacity: 0, visibility: "hidden", transform: away };
}

/** Puts the window of one picture onto the window of the other. */
function between(church: WindowPlace, size: Size, networks: number) {
  const glass = placeGlass(size, networks);
  const zoom = glass.R / church.r;
  const move = (x: number, y: number, scale: number) =>
    `translate(${x}px, ${y}px) scale(${scale})`;
  return {
    toWork: move(glass.x - church.x * zoom, glass.y - church.y * zoom, zoom),
    toChurch: move(church.x - glass.x / zoom, church.y - glass.y / zoom, 1 / zoom),
  };
}

function paintNight(g: Brush, size: Size): void {
  const place = placeWindow(size);
  paintChurch(g, size, place);
  paintMoonWindow(g, place);
  paintMoonbeams(g, size, place);
  paintShade(g, size);
}

function prepare(canvas: HTMLCanvasElement, { width, height }: Size): Brush {
  const scale = Math.min(devicePixelRatio, SHARPEST, WIDEST / width);
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  const g = brushOf(canvas);
  g.scale(scale, scale);
  return g;
}

export function usePageSize(): Size {
  const [size, setSize] = useState(readSize);
  useLayoutEffect(() => {
    let timer = 0;
    const later = () => {
      clearTimeout(timer);
      timer = window.setTimeout(() => setSize(readSize()), AFTER_RESIZE);
    };
    window.addEventListener("resize", later);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("resize", later);
    };
  }, []);
  return size;
}

function readSize(): Size {
  return { width: innerWidth, height: innerHeight };
}
