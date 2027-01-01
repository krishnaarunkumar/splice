import type {
  Download,
  DownloadChange,
  LiveMessage,
  Network,
  PieceFields,
  PieceProgress,
} from "./types.ts";

/** The state of every piece. It changes in place, because there can be 10,000. */
export class PieceMap {
  readonly states: Uint8Array;
  /** The number of the network, or 0 if there is none. */
  readonly networks: Int32Array;
  pieceSize: number | null = null;
  fetching: PieceProgress[] = [];

  constructor(count: number) {
    this.states = new Uint8Array(count);
    this.networks = new Int32Array(count);
  }

  apply(change: Partial<PieceFields>): void {
    this.pieceSize = change.piece_size ?? this.pieceSize;
    this.fetching = change.fetching ?? this.fetching;
    for (const [first, count, state, network] of change.pieces ?? []) {
      this.states.fill(state, first, first + count);
      this.networks.fill(network ?? 0, first, first + count);
    }
  }
}

/** What the page shows. Never changed, always replaced, so React sees each change. */
export interface ModelState {
  networks: Network[];
  downloads: Download[];
  /** Completed while this page was open. They have left the list of the server. */
  completed: Download[];
  /** False until the first snapshot. An empty list would be a guess before it. */
  known: boolean;
}

const EMPTY: ModelState = {
  networks: [],
  downloads: [],
  completed: [],
  known: false,
};
const MOST_COMPLETED = 5;

/** Puts the live messages together, as docs/api.md tells a page to do. */
export class LiveModel {
  state: ModelState = EMPTY;
  readonly maps = new Map<number, PieceMap>();
  private seq = -1;

  clear(): void {
    this.state = EMPTY;
    this.maps.clear();
    this.seq = -1;
  }

  /** False if a message is missing. Then only a new connection helps. */
  receive(message: LiveMessage): boolean {
    if (message.type === "changes" && message.seq !== this.seq + 1) {
      return false;
    }
    this.seq = message.seq;
    if (message.type === "snapshot") {
      this.maps.clear();
      this.state = { ...this.state, networks: message.networks, downloads: [] };
    }
    let { downloads } = this.state;
    for (const change of message.downloads ?? []) {
      downloads = this.withChange(downloads, change);
    }
    // One that is tried again is in the list of the server again.
    const isListed = new Set(downloads.map((item) => item.id));
    const completed = this.state.completed.filter((item) => !isListed.has(item.id));
    this.state = {
      networks: message.networks ?? this.state.networks,
      downloads,
      completed,
      known: true,
    };
    if (message.type === "changes" && message.gone) {
      this.leave(message.gone);
    }
    return true;
  }

  /** What became of a download that left while nobody listened. null: removed. */
  settle(id: number, found: Download | null): void {
    if (this.state.downloads.some((item) => item.id === id)) {
      return;
    }
    const others = this.state.completed.filter((item) => item.id !== id);
    // It comes with its pieces, and they belong into the maps.
    const [last] = found ? this.withChange([], found) : [];
    this.state = { ...this.state, completed: withCompleted(others, last ?? null) };
  }

  private withChange(downloads: Download[], change: DownloadChange): Download[] {
    const { piece_count, piece_size, fetching, pieces, ...fields } = change;
    if (piece_count !== undefined) {
      // Another number of pieces is another file.
      this.maps.set(change.id, new PieceMap(piece_count));
    }
    this.maps.get(change.id)?.apply({
      ...(piece_size !== undefined && { piece_size }),
      ...(fetching && { fetching }),
      ...(pieces && { pieces }),
    });
    const old = downloads.find((item) => item.id === change.id);
    if (!old) {
      return [...downloads, fields as Download];
    }
    if (Object.keys(fields).length === 1) {
      return downloads; // only pieces changed
    }
    return downloads.map((item) => (item === old ? { ...old, ...fields } : item));
  }

  private leave(gone: number[]): void {
    let { downloads, completed } = this.state;
    for (const id of gone) {
      const last = downloads.find((item) => item.id === id);
      completed = withCompleted(completed, last ?? null);
      downloads = downloads.filter((item) => item.id !== id);
    }
    // A completed one is still shown for a moment, with its panes.
    const isShown = new Set([...downloads, ...completed].map((item) => item.id));
    for (const id of this.maps.keys()) {
      if (!isShown.has(id)) {
        this.maps.delete(id);
      }
    }
    this.state = { ...this.state, downloads, completed };
  }
}

function withCompleted(list: Download[], last: Download | null): Download[] {
  // A removed or cancelled one was ended by the user, who does not need to see it.
  return last?.state === "completed"
    ? [last, ...list].slice(0, MOST_COMPLETED)
    : list;
}
