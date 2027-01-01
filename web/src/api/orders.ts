/** What the user asked Splice to do with a download, until the page shows the result. */
import { ApiError } from "./client.ts";
import type { Download, DownloadState } from "./types.ts";

export type Action = "pause" | "resume" | "retry" | "cancel";

export interface Problem {
  message: string;
  action: string | null;
}
export interface OrderState {
  running: ReadonlyMap<number, Action>;
  problems: ReadonlyMap<number, Problem>;
  /** Unfinished files that were not deleted, because they may be other ones. */
  kept: readonly string[];
}

type Body = Record<string, boolean>;

export interface OrderSurroundings {
  send(id: number, action: Action, body: Body): Promise<{ kept_file?: string | null }>;
  /** undefined: it is not in the list any more. */
  stateOf(id: number): DownloadState | undefined;
  later(milliseconds: number, action: () => void): void;
}

interface Waiting {
  before: DownloadState | undefined;
  isAnswered: boolean;
}

/** The new state comes at most a quarter of a second after the answer. */
const STATE_WITHIN = 1000;

/**
 * A button is locked from the click until the new state is there. Otherwise it would
 * show the old action again for a moment after the answer, and a second click would hit
 * something else.
 */
export class Orders {
  private state: OrderState = { running: new Map(), problems: new Map(), kept: [] };
  private readonly waiting = new Map<number, Waiting>();
  private readonly listeners = new Set<() => void>();
  private readonly around: OrderSurroundings;

  constructor(around: OrderSurroundings) {
    this.around = around;
  }

  // For useSyncExternalStore of React. They are passed on without `this`.
  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  readonly getState = (): OrderState => this.state;

  /** Does nothing if the last click on this download is not answered yet. */
  give = async (id: number, action: Action, body: Body = {}): Promise<void> => {
    if (this.waiting.has(id)) {
      return;
    }
    const waiting = { before: this.around.stateOf(id), isAnswered: false };
    this.waiting.set(id, waiting);
    this.change((next) => {
      next.running.set(id, action);
      next.problems.delete(id);
    });
    try {
      const { kept_file } = await this.around.send(id, action, body);
      waiting.isAnswered = true;
      if (kept_file) {
        this.change((next) => next.kept.push(kept_file));
      }
      // A retry can fail so quickly that the page never sees another state.
      this.around.later(STATE_WITHIN, () => {
        if (this.waiting.get(id) === waiting) {
          this.finish(id);
        }
      });
      this.look();
    } catch (error) {
      this.finish(id);
      this.change((next) => next.problems.set(id, problemOf(error, LOOK_LATER)));
    }
  };

  /** Call it when the downloads changed. */
  look = (): void => {
    for (const [id, { before, isAnswered }] of this.waiting) {
      if (isAnswered && this.around.stateOf(id) !== before) {
        this.finish(id);
      }
    }
  };

  forgetKept = (): void => this.change((next) => next.kept.splice(0));

  private finish(id: number): void {
    this.waiting.delete(id);
    this.change((next) => next.running.delete(id));
  }

  private change(
    action: (next: {
      running: Map<number, Action>;
      problems: Map<number, Problem>;
      kept: string[];
    }) => void,
  ): void {
    const { running, problems, kept } = this.state;
    const next = {
      running: new Map(running),
      problems: new Map(problems),
      kept: [...kept],
    };
    action(next);
    this.state = next;
    for (const listener of this.listeners) {
      listener();
    }
  }
}

const LOOK_LATER =
  "Wait until the page is connected again, and look if it was done.";

/** `ifSilent` is the next step if nobody answered, because then the server gives none. */
export function problemOf(error: unknown, ifSilent: string): Problem {
  if (error instanceof ApiError) {
    return { message: error.message, action: error.action };
  }
  return { message: "Splice does not answer.", action: ifSilent };
}

/** The button that stands first. null: nothing is left to do. */
export function mainAction({ state }: Download): Exclude<Action, "cancel"> | null {
  switch (state) {
    case "paused":
      return "resume";
    case "failed":
      return "retry";
    case "completed":
    case "cancelled":
      return null;
    default:
      return "pause";
  }
}

/** What a retry or a resume has to ask first, from the code of the error. */
export function goOnKind({ error }: Download): "plain" | "from zero" | "maybe another" {
  switch (error?.code) {
    case "file_changed":
    case "wrong_checksum":
    case "cannot_continue":
      return "from zero";
    case "part_may_be_another":
      return "maybe another";
    default:
      return "plain";
  }
}
