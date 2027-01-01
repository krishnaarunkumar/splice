/** From the pieces of the server to the panes of the window. Nothing here is guessed. */
import type { PieceMap } from "../api/model.ts";

const WORKING = 1;
const SAVING = 2;
const SAFE = 3;

/** With more pieces than this, a pane stands for several. Smaller ones have no number. */
export const MOST_PANES = 400;
/** docs/api.md: not full before everything is safe on the disk. */
const ALMOST_FULL = 0.95;

export interface PaneState {
  /** How much of it is safe on the disk, from 0 to 1. */
  saved: number;
  /** The same together with what has only arrived. */
  level: number;
  isDone: boolean;
  /** Who brought most of the safe part. 0: nobody recorded it. */
  painter: number;
  /** The networks that work on it now. The one that is ahead comes first. */
  workers: number[];
  /** Pieces that nobody fetches. If there are more than before, one came back. */
  waiting: number;
}

export function paneCount(pieces: number): number {
  return Math.min(pieces, MOST_PANES);
}

export function readPanes(map: PieceMap, totalBytes: number): PaneState[] {
  const pieces = map.states.length;
  const count = paneCount(pieces);
  const received = receivedBy(map);
  const panes: PaneState[] = [];
  for (let pane = 0; pane < count; pane += 1) {
    const from = Math.floor((pane * pieces) / count);
    const to = Math.floor(((pane + 1) * pieces) / count);
    panes.push(readPane(map, totalBytes, received, from, to));
  }
  return panes;
}

type Received = Map<number, Map<number, number>>;

function receivedBy(map: PieceMap): Received {
  const received: Received = new Map();
  for (const [piece, network, bytes] of map.fetching) {
    const racers = received.get(piece) ?? new Map<number, number>();
    racers.set(network, bytes);
    received.set(piece, racers);
  }
  return received;
}

function readPane(
  map: PieceMap,
  totalBytes: number,
  received: Received,
  from: number,
  to: number,
): PaneState {
  const size = map.pieceSize ?? totalBytes;
  const savedBy = new Map<number, number>();
  const arrivedBy = new Map<number, number>();
  let [whole, saved, arrived, waiting] = [0, 0, 0, 0];
  for (let piece = from; piece < to; piece += 1) {
    const bytes = Math.min(size, totalBytes - piece * size);
    const network = map.networks[piece] ?? 0;
    const state = map.states[piece];
    whole += bytes;
    if (state === SAFE) {
      saved += bytes;
      add(savedBy, network, bytes);
    } else if (state === SAVING) {
      arrived += bytes;
      add(arrivedBy, network, bytes);
    } else if (state === WORKING) {
      const racers = received.get(piece) ?? new Map<number, number>();
      // Only one of them will deliver it, so they are never added up.
      arrived += Math.min(bytes, Math.max(0, ...racers.values()));
      add(arrivedBy, network, 0);
      for (const [racer, count] of racers) {
        add(arrivedBy, racer, count);
      }
    } else {
      waiting += 1;
    }
  }
  const isDone = saved === whole;
  return {
    saved: isDone ? 1 : saved / whole,
    level: isDone ? 1 : Math.min(ALMOST_FULL, (saved + arrived) / whole),
    isDone,
    painter: mostFirst(savedBy)[0] ?? 0,
    workers: mostFirst(arrivedBy),
    waiting,
  };
}

function add(sums: Map<number, number>, key: number, bytes: number): void {
  sums.set(key, (sums.get(key) ?? 0) + bytes);
}
function mostFirst(sums: Map<number, number>): number[] {
  return [...sums].sort((a, b) => b[1] - a[1] || a[0] - b[0]).map(([key]) => key);
}

/** A file without pieces is one pane. Its level is unknown if its size is. */
export function wholeFile(
  doneBytes: number,
  totalBytes: number | null,
  workers: number[],
): PaneState {
  const share = totalBytes ? Math.min(ALMOST_FULL, doneBytes / totalBytes) : 0;
  return { saved: 0, level: share, isDone: false, painter: 0, workers, waiting: 0 };
}
