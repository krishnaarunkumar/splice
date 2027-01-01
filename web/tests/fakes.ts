import { ApiError, UnreachableError } from "../src/api/client.ts";
import type { Socket, Surroundings } from "../src/api/live.ts";
import type {
  Download,
  FullDownload,
  LiveMessage,
  Network,
} from "../src/api/types.ts";

export function network(id: number, fields: Partial<Network> = {}): Network {
  return {
    id,
    label: `Network ${id}`,
    recognised: true,
    name: `net${id}`,
    type: "Wi-Fi",
    connected: true,
    ip: "192.168.1.5",
    reachability: "online",
    reason: null,
    color: id - 1,
    pattern: 0,
    limit: { daily_bytes: null, used_today: 0, enforced: false },
    ...fields,
  };
}

export function download(
  id: number,
  fields: Partial<FullDownload> = {},
): FullDownload {
  return {
    id,
    state: "downloading",
    in_terminal: false,
    name: `file${id}.iso`,
    folder: "/files",
    path: null,
    url: "https://host/file.iso",
    created_at: "2027-01-01T10:00:00+00:00",
    completed_at: null,
    chosen_networks: null,
    connections: 2,
    checksum: null,
    checksum_result: null,
    sha256: null,
    done_bytes: 0,
    total_bytes: 1000,
    speed: null,
    verified_bytes: null,
    networks: [],
    messages: [],
    error: null,
    piece_count: 4,
    piece_size: 250,
    fetching: [],
    pieces: [[0, 4, 0, null]],
    ...fields,
  };
}

export function snapshot(
  seq: number,
  downloads: FullDownload[] = [],
  networks: Network[] = [network(1)],
): LiveMessage {
  return { type: "snapshot", seq, networks, downloads };
}

class FakeSocket implements Socket {
  onmessage: Socket["onmessage"] = null;
  onclose: Socket["onclose"] = null;
  isClosed = false;

  close(): void {
    this.isClosed = true;
  }
  say(message: LiveMessage): void {
    this.onmessage?.({ data: JSON.stringify(message) } as MessageEvent);
  }
  end(code: number): void {
    this.onclose?.({ code } as CloseEvent);
  }
}

/** A server and a clock that do only what the test says. */
export class FakeAround implements Surroundings {
  readonly sockets: FakeSocket[] = [];
  /** null: the server does not answer. */
  loggedIn: boolean | null = true;
  readonly found = new Map<number, Download | null | Error>();
  readonly asked: number[] = [];
  private timers: { wait: number; action: () => void }[] = [];

  open(): FakeSocket {
    const socket = new FakeSocket();
    this.sockets.push(socket);
    return socket;
  }
  async isLoggedIn(): Promise<boolean> {
    if (this.loggedIn === null) {
      throw new Error("no answer");
    }
    return this.loggedIn;
  }
  async logOut(): Promise<void> {
    if (this.loggedIn === null) {
      throw new UnreachableError();
    }
    if (!this.loggedIn) {
      const fields = { code: "not_logged_in", message: "No.", action: null };
      throw new ApiError(401, fields);
    }
    this.loggedIn = false;
  }
  async find(id: number): Promise<Download | null> {
    this.asked.push(id);
    const found = this.found.get(id) ?? null;
    if (found instanceof Error) {
      throw found;
    }
    return found;
  }
  later(wait: number, action: () => void): () => void {
    const timer = { wait, action };
    this.timers.push(timer);
    return () => {
      this.timers = this.timers.filter((other) => other !== timer);
    };
  }

  get last(): FakeSocket {
    const socket = this.sockets.at(-1);
    if (!socket) {
      throw new Error("The page never connected.");
    }
    return socket;
  }
  get waits(): number[] {
    return this.timers.map((timer) => timer.wait);
  }
  /** Lets the time of every timer pass. */
  pass(): void {
    const due = this.timers;
    this.timers = [];
    for (const { action } of due) {
      action();
    }
  }
}

/** Lets answers arrive that were already given. */
export function settled(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0));
}
