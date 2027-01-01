/** What the window shows of one download. Only from what the server says. */
import type { PieceMap } from "./api/model.ts";
import type { Download, Network, NetworkShare } from "./api/types.ts";
import { dyeOf, UNKNOWN_DYE } from "./art/colors.ts";
import { paneCount, type PaneState, readPanes, wholeFile } from "./art/progress.ts";
import type { Glass } from "./art/picture.ts";
import type { GlassData } from "./art/workshop.ts";

/** Empty panes while the pieces are not known yet. The same as in the quiet window. */
const UNKNOWN = 84;
const EMPTY_PANE: PaneState = {
  saved: 0,
  level: 0,
  isDone: false,
  painter: 0,
  workers: [],
  waiting: 1,
};

const SAVING = 2;
const SAFE = 3;

/** A network that has its number and its colour in this download. */
export interface Joined extends NetworkShare {
  number: number;
  color: number;
  pattern: number;
}

export interface FileNetworks {
  /** All that joined the download, by their number. It counts from 1 without gaps. */
  named: Joined[];
  /** Pieces of networks that nobody can name any more. */
  earlierPieces: number;
}

/**
 * A network that joined stays in the list until the download ends, also while it is
 * away. Old records never joined, because nobody knows which network they were.
 */
export function networksOf(
  download: Download,
  map: PieceMap | undefined,
  networks: readonly Network[],
): FileNetworks {
  const connected = new Set(networks.filter((n) => n.connected).map((n) => n.id));
  const pieces = piecesBy(download, map);
  const joined = download.networks
    .filter((share): share is Joined => share.number !== null)
    .map((share) => ({ ...share, status: statusOf(share, download, connected) }));
  const named = withoutTwins(joined).sort((a, b) => a.number - b.number);
  for (const { id } of named) {
    pieces.delete(id);
  }
  const earlierPieces = [...pieces.values()].reduce((sum, count) => sum + count, 0);
  return { named, earlierPieces };
}

/** While it does not download, only the list of networks knows what is plugged in. */
function statusOf(
  { id, status }: NetworkShare,
  { state }: Download,
  connected: ReadonlySet<number>,
): NetworkShare["status"] {
  if (state === "checking" && status === "disconnected" && connected.has(id)) {
    return "checking";
  }
  const isOver = state === "completed" || state === "failed" || state === "cancelled";
  return status === null && !isOver && !connected.has(id) ? "disconnected" : status;
}

const BUSIEST = ["downloading", "checking", "waiting", "stopped", "disconnected", null];

/** Two hotspots with the same name are one network for Splice, so they are one row. */
function withoutTwins(networks: Joined[]): Joined[] {
  const found = new Map<number, Joined>();
  for (const share of networks) {
    const twin = found.get(share.number);
    if (twin) {
      const isBusier = BUSIEST.indexOf(share.status) < BUSIEST.indexOf(twin.status);
      found.set(share.number, {
        ...(isBusier ? share : twin),
        speed: (twin.speed ?? 0) + (share.speed ?? 0),
        pieces: twin.pieces + share.pieces,
        saved_bytes: twin.saved_bytes + share.saved_bytes,
      });
    } else {
      found.set(share.number, share);
    }
  }
  return [...found.values()];
}

/** From the pieces themselves, because the totals also count a try before a restart. */
function piecesBy(download: Download, map: PieceMap | undefined): Map<number, number> {
  if (!map || map.states.length === 0) {
    return new Map(download.networks.map(({ id, pieces }) => [id, pieces]));
  }
  const found = new Map<number, number>();
  map.states.forEach((state, piece) => {
    if (state === SAVING || state === SAFE) {
      const network = map.networks[piece] ?? 0;
      found.set(network, (found.get(network) ?? 0) + 1);
    }
  });
  return found;
}

export function glassOf(
  download: Download,
  map: PieceMap | undefined,
  isLive: boolean,
  networks: Joined[],
): GlassData {
  const { state, checksum, done_bytes, verified_bytes } = download;
  const isReading = state === "verifying" && done_bytes > 0;
  return {
    download: download.id,
    networks: networks.map((network) => ({
      id: network.id,
      number: network.number,
      dye: dyeOf(network.color, network.pattern),
      speed: isLive ? (network.speed ?? 0) : 0,
      isUnplugged: network.status === "disconnected",
    })),
    panes: panesOf(download, map),
    isRunning: isLive && state === "downloading" && !download.in_terminal,
    checked: isReading ? (verified_bytes ?? 0) / done_bytes : 0,
    isCompared: checksum !== null,
    isReading,
    end: endOf(download),
  };
}

/** An old record has no fingerprint, and then there is no picture either. */
function endOf(download: Download): GlassData["end"] {
  const { state, checksum_result, sha256 } = download;
  if (state === "failed" && checksum_result === "wrong") {
    return { kind: "wrong" };
  }
  if (state !== "completed" || sha256 === null) {
    return null;
  }
  const kind = checksum_result === "matches" ? "verified" : "plain";
  return { kind, sha256, glass: glassIn(download) };
}

/** Only from what the database keeps, so that a restart changes nothing. */
function glassIn({ networks }: Download): Glass[] {
  const percents = percentsOf(networks.map((share) => share.saved_bytes));
  const glass = networks.map(({ color, pattern }, i) => ({
    dye: color === null ? UNKNOWN_DYE : dyeOf(color, pattern ?? 0),
    percent: percents[i] ?? 0,
  }));
  // Nobody recorded who brought it.
  return glass.some(({ percent }) => percent > 0)
    ? glass
    : [{ dye: UNKNOWN_DYE, percent: 100 }];
}

/** Whole numbers that are 100 together. The largest rests are rounded up. */
export function percentsOf(parts: readonly number[]): number[] {
  const whole = parts.reduce((sum, part) => sum + part, 0);
  if (whole === 0) {
    return parts.map(() => 0);
  }
  const exact = parts.map((part) => (part / whole) * 100);
  const percents = exact.map(Math.floor);
  const missing = 100 - percents.reduce((sum, percent) => sum + percent, 0);
  const rest = (i: number) => (exact[i] ?? 0) - (percents[i] ?? 0);
  const order = parts.map((_, i) => i).sort((a, b) => rest(b) - rest(a) || a - b);
  for (const i of order.slice(0, missing)) {
    percents[i] = (percents[i] ?? 0) + 1;
  }
  return percents;
}

function panesOf(download: Download, map: PieceMap | undefined): PaneState[] {
  const { state, done_bytes, total_bytes } = download;
  if (map && map.states.length > 0) {
    return readPanes(map, total_bytes ?? done_bytes);
  }
  if (state === "queued" || state === "checking" || done_bytes === 0) {
    return Array.from({ length: UNKNOWN }, () => EMPTY_PANE);
  }
  if (state === "completed") {
    return [{ ...EMPTY_PANE, saved: 1, level: 1, isDone: true, waiting: 0 }];
  }
  const workers = download.networks
    .filter((network) => network.status === "downloading")
    .map((network) => network.id);
  return [wholeFile(done_bytes, total_bytes, workers)];
}

/** The server cannot send parts, so one network brings the whole file. */
export function isInOneGo(download: Download, map: PieceMap | undefined): boolean {
  const { state, done_bytes } = download;
  return state === "downloading" && done_bytes > 0 && !map?.states.length;
}

/** What happens in the window right now, in words. Empty if it explains itself. */
export function glassText(
  download: Download,
  map: PieceMap | undefined,
  watched: number | null,
  networks: NetworkShare[],
): string {
  if (download.in_terminal) {
    return "A terminal runs this download, and shows its speed.";
  }
  const names = new Map(networks.map(({ id, label }) => [id, label]));
  const watchedName = watched === null ? undefined : names.get(watched);
  if (watched !== null && watchedName !== undefined) {
    return watchText(watched, watchedName, map);
  }
  const gone = networks.filter(({ status }) => status === "disconnected");
  if (gone.length > 0) {
    // More names would push the rows out of a small page. The rows say which ones.
    const list =
      gone.length > 2
        ? `${gone.length} networks`
        : listed(gone.map(({ label }) => label));
    const others = gone.length < networks.length;
    return `${list} ${gone.length > 1 ? "are" : "is"} unplugged.${others ? " The other networks go on." : ""}`;
  }
  if (isInOneGo(download, map)) {
    return networks.length > 1
      ? "This server sends the file in one go, so only one network can bring it."
      : "This server sends the file in one go.";
  }
  const racers = racersIn(map).map((id) => names.get(id) ?? "Another network");
  if (racers.length > 1) {
    return `${listed(racers)} race for the same piece. The first one wins.`;
  }
  const pieces = map?.states.length ?? 0;
  const count = paneCount(pieces);
  if (pieces > count) {
    return `${pieces.toLocaleString("en")} pieces. Each pane stands for about ${Math.round(pieces / count)}.`;
  }
  return "";
}

function watchText(id: number, name: string, map: PieceMap | undefined): string {
  let done = 0;
  map?.states.forEach((state, piece) => {
    done += state === SAFE && map.networks[piece] === id ? 1 : 0;
  });
  const now = new Set(map?.fetching.filter(([, network]) => network === id)).size;
  const pieces = done === 1 ? "1 piece" : `${done.toLocaleString("en")} pieces`;
  return `${name} brought ${pieces}, and is fetching ${now}. They have a light edge.`;
}

function racersIn(map: PieceMap | undefined): number[] {
  const seen = new Map<number, number>();
  for (const [piece, network] of map?.fetching ?? []) {
    const other = seen.get(piece);
    if (other !== undefined) {
      return [other, network].sort((a, b) => a - b);
    }
    seen.set(piece, network);
  }
  return [];
}

/** "A", "A and B", or "A, B and C". */
function listed(names: string[]): string {
  const last = names.at(-1) ?? "";
  return names.length < 2 ? last : `${names.slice(0, -1).join(", ")} and ${last}`;
}
