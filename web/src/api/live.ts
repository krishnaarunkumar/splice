import { ApiError, ask } from "./client.ts";
import { LiveModel, type ModelState } from "./model.ts";
import type { Download, LinkAnswer, LiveMessage } from "./types.ts";

/** How the page is connected to Splice. */
export type Connection =
  | { kind: "connecting" }
  | { kind: "live" }
  /** Broken, or Splice was killed. The page cannot know which. */
  | { kind: "lost"; since: Date | null }
  /** Splice said goodbye, so the downloads are paused and saved. */
  | { kind: "stopped"; since: Date }
  | { kind: "logged_out" };

export interface LiveState extends ModelState {
  connection: Connection;
}

/** The parts of a WebSocket that are used here, so that tests can have their own. */
export interface Socket {
  onmessage: ((event: MessageEvent) => void) | null;
  onclose: ((event: CloseEvent) => void) | null;
  close(): void;
}

export interface Surroundings {
  open(): Socket;
  isLoggedIn(): Promise<boolean>;
  /** Ends the login of this browser. Downloads go on. */
  logOut(): Promise<void>;
  /** null if it was removed. */
  find(id: number): Promise<Download | null>;
  /** Gives a function that stops it. */
  later(milliseconds: number, action: () => void): () => void;
}

const GOING_AWAY = 1001;
const LOGGED_OUT = 4401;
/** Soon at first, because most interruptions are short. */
const WAITS = [500, 1000, 2000, 4000];
const LONGEST_WAIT = 5000;
/** A server that accepts but says nothing is as bad as none. */
const FIRST_MESSAGE_WITHIN = 8000;

/** One live connection for the whole page, which is opened again if it breaks. */
export class LiveConnection {
  readonly model = new LiveModel();
  private state: LiveState;
  private readonly listeners = new Set<() => void>();
  private readonly around: Surroundings;
  private socket: Socket | null = null;
  private attempts = 0;
  /** Left the list while the connection was broken, and nobody knows yet why. */
  private readonly missing = new Set<number>();
  private stopWaiting: () => void = () => {};
  /** These belong to no download, so the model does not know them. */
  onLinkAnswer: (answer: LinkAnswer) => void = () => {};

  constructor(around: Surroundings = browser) {
    this.around = around;
    this.state = { ...this.model.state, connection: { kind: "connecting" } };
  }

  // For useSyncExternalStore of React. They are passed on without `this`.
  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  readonly getState = (): LiveState => this.state;

  connect = (): void => {
    this.hangUp();
    const socket = this.around.open();
    this.socket = socket;
    this.stopWaiting = this.around.later(FIRST_MESSAGE_WITHIN, () => {
      this.hangUp();
      void this.afterFailure();
    });
    let hasSpoken = false;
    socket.onmessage = ({ data }) => {
      if (!hasSpoken) {
        hasSpoken = true;
        this.stopWaiting();
      }
      const message = JSON.parse(data as string) as LiveMessage | LinkAnswer;
      if (message.type === "link_answer") {
        this.onLinkAnswer(message);
      } else {
        this.receive(message);
      }
    };
    socket.onclose = ({ code }) => {
      this.hangUp();
      this.closed(code, hasSpoken);
    };
  };

  /** The user may have logged in again in another tab. */
  checkLogin = async (): Promise<boolean> => {
    const loggedIn = await this.around.isLoggedIn().catch(() => false);
    if (loggedIn && this.state.connection.kind === "logged_out") {
      this.show({ kind: "connecting" });
      this.connect();
    }
    return loggedIn;
  };

  /** False if Splice did not answer. Then this browser is still logged in. */
  logOutHere = async (): Promise<boolean> => {
    try {
      await this.around.logOut();
    } catch (error) {
      const wasOut = error instanceof ApiError && error.status === 401;
      if (!wasOut) {
        return false;
      }
    }
    // The server closes every connection of this browser too, but do not wait for it.
    this.hangUp();
    this.logOut();
    return true;
  };

  /** Do not wait for the next try, because the user is looking now. */
  wake = (): void => {
    const { kind } = this.state.connection;
    if (kind === "logged_out") {
      void this.checkLogin();
    } else if (!this.socket && kind !== "connecting") {
      this.connect();
    }
  };

  private receive(message: LiveMessage): void {
    const before = this.model.state.downloads;
    if (!this.model.receive(message)) {
      // A new connection begins with everything, so nothing stays wrong.
      this.connect();
      return;
    }
    this.attempts = 0;
    this.show({ kind: "live" });
    if (message.type === "snapshot") {
      for (const { id } of before) {
        this.missing.add(id);
      }
      for (const { id } of message.downloads) {
        this.missing.delete(id);
      }
      for (const id of this.missing) {
        void this.findOut(id);
      }
    }
  }

  /** It left the list while the connection was broken. Was it completed? */
  private async findOut(id: number): Promise<void> {
    try {
      const found = await this.around.find(id);
      // Not if a logout came first. Then nothing may be shown any more.
      if (this.missing.delete(id)) {
        this.model.settle(id, found);
        this.show(this.state.connection);
      }
    } catch {
      // The connection broke again. The next snapshot asks once more.
    }
  }

  private closed(code: number, hasSpoken: boolean): void {
    if (code === LOGGED_OUT) {
      this.logOut();
    } else if (code === GOING_AWAY) {
      this.show({ kind: "stopped", since: new Date() });
      this.tryAgain();
    } else if (hasSpoken) {
      this.show({ kind: "lost", since: new Date() });
      this.tryAgain();
    } else {
      void this.afterFailure();
    }
  }

  /** Browsers do not say why a WebSocket was refused, so ask in the normal way. */
  private async afterFailure(): Promise<void> {
    const loggedIn = await this.around.isLoggedIn().catch(() => null);
    if (this.socket) {
      return; // connected again meanwhile
    }
    if (loggedIn === false) {
      this.logOut();
      return;
    }
    if (this.state.connection.kind === "connecting") {
      this.show({ kind: "lost", since: null });
    }
    this.tryAgain();
  }

  private tryAgain(): void {
    const wait = WAITS[this.attempts] ?? LONGEST_WAIT;
    this.attempts += 1;
    this.stopWaiting();
    this.stopWaiting = this.around.later(wait, this.connect);
  }

  private logOut(): void {
    this.stopWaiting();
    // Somebody else may sit here now.
    this.model.clear();
    this.missing.clear();
    this.show({ kind: "logged_out" });
  }

  private hangUp(): void {
    this.stopWaiting();
    if (this.socket) {
      this.socket.onmessage = this.socket.onclose = null;
      this.socket.close();
      this.socket = null;
    }
  }

  private show(connection: Connection): void {
    const same = connection.kind === this.state.connection.kind;
    this.state = {
      ...this.model.state,
      connection: same ? this.state.connection : connection,
    };
    for (const listener of this.listeners) {
      listener();
    }
  }
}

const browser: Surroundings = {
  open: () => new WebSocket(`ws://${location.host}/api/live`),
  async isLoggedIn() {
    try {
      await ask("GET", "/api/settings");
    } catch (error) {
      if (error instanceof ApiError) {
        return error.status !== 401;
      }
      throw error;
    }
    return true;
  },
  logOut: () => ask("POST", "/api/logout"),
  async find(id) {
    try {
      return await ask<Download>("GET", `/api/downloads/${id}`);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        return null;
      }
      throw error;
    }
  },
  later(milliseconds, action) {
    const timer = setTimeout(action, milliseconds);
    return () => clearTimeout(timer);
  },
};
