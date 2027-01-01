/** The link that the user pasted, what Splice found out about it, and its start. */
import { readChecksum } from "../checksum.ts";
import { canStart } from "../linkWords.ts";
import { type Problem, problemOf } from "./orders.ts";
import type { LinkAnswer, LinkReport, NetworkCheck } from "./types.ts";

export interface LinkCheckState {
  link: string;
  checksum: string;
  /** They stand below their fields. */
  linkProblem: string | null;
  checksumProblem: string | null;
  isChecking: boolean;
  isStarting: boolean;
  /** What is known so far. While it is checked, each one comes when it is ready. */
  answers: readonly NetworkCheck[];
  /** Always about the link that stands in the field. */
  report: LinkReport | null;
  /** Splice itself could not check or start it. */
  problem: Problem | null;
  /** The number of the new download, until the page shows it. */
  started: number | null;
}

export interface LinkSurroundings {
  /** `watch` is the name of this check in the live answers. */
  check(url: string, watch: string): Promise<LinkReport>;
  create(url: string, checksum: string | null): Promise<{ id: number }>;
}

const EMPTY: LinkCheckState = {
  link: "",
  checksum: "",
  linkProblem: null,
  checksumProblem: null,
  isChecking: false,
  isStarting: false,
  answers: [],
  report: null,
  problem: null,
  started: null,
};
/** The server takes no longer ones. */
const LONGEST_LINK = 8000;

export class LinkCheck {
  private state = EMPTY;
  /** Goes up when an answer that is still on its way is not wanted any more. */
  private round = 0;
  private watch = "";
  private readonly listeners = new Set<() => void>();
  private readonly around: LinkSurroundings;

  constructor(around: LinkSurroundings) {
    this.around = around;
  }

  // For useSyncExternalStore of React. They are passed on without `this`.
  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  readonly getState = (): LinkCheckState => this.state;

  /** An old result must never stand beside another link. */
  setLink = (link: string): void => {
    if (this.state.isStarting) {
      return;
    }
    this.round += 1;
    const { checksum, checksumProblem } = this.state;
    this.change({ ...EMPTY, link, checksum, checksumProblem });
  };

  setChecksum = (checksum: string): void => {
    if (!this.state.isStarting) {
      this.change({ checksum, checksumProblem: null });
    }
  };

  check = async (): Promise<void> => {
    if (this.state.isChecking || this.state.isStarting) {
      return;
    }
    const link = this.state.link.trim();
    const linkProblem = problemOfLink(link);
    const checksumProblem = readChecksum(this.state.checksum).problem;
    this.change({ linkProblem, checksumProblem, report: null, answers: [], problem: null });
    if (linkProblem || checksumProblem) {
      return;
    }
    const round = ++this.round;
    this.watch = crypto.randomUUID();
    this.change({ isChecking: true });
    try {
      const report = await this.around.check(link, this.watch);
      if (round === this.round) {
        const isLink = report.result !== "invalid_url";
        this.change({
          isChecking: false,
          report: isLink ? report : null,
          answers: report.networks,
          linkProblem: isLink ? null : `${report.explanation} ${report.next_step}`,
        });
      }
    } catch (error) {
      if (round === this.round) {
        const problem = problemOf(error, "Check the link again when the page is connected.");
        this.change({ isChecking: false, answers: [], problem });
      }
    }
  };

  /** One network has answered, and the others are still asked. */
  hear = ({ watch, network }: LinkAnswer): void => {
    if (this.state.isChecking && watch === this.watch) {
      this.change({ answers: [...this.state.answers, network] });
    }
  };

  /** Only a link that was checked and works. */
  start = async (): Promise<void> => {
    const { report, isChecking, isStarting, link } = this.state;
    if (!report || !canStart(report) || isChecking || isStarting) {
      return;
    }
    const { value, problem: checksumProblem } = readChecksum(this.state.checksum);
    this.change({ checksumProblem, problem: null });
    if (checksumProblem) {
      return;
    }
    const round = ++this.round;
    this.change({ isStarting: true });
    try {
      const { id } = await this.around.create(link.trim(), value);
      if (round === this.round) {
        // The button stays locked. forget() comes when the window is open.
        this.change({ started: id });
      }
    } catch (error) {
      if (round === this.round) {
        // It may have been started, so a second click could download it twice.
        const problem = problemOf(error, "Look at Downloads first: it may have been started.");
        this.change({ isStarting: false, problem });
      }
    }
  };

  forget = (): void => {
    this.round += 1;
    if (this.state !== EMPTY) {
      this.change(EMPTY);
    }
  };

  private change(fields: Partial<LinkCheckState>): void {
    this.state = fields === EMPTY ? EMPTY : { ...this.state, ...fields };
    for (const listener of this.listeners) {
      listener();
    }
  }
}

/** Only what the server cannot explain as well. It decides what a web address is. */
function problemOfLink(link: string): string | null {
  if (link === "") {
    return "Paste a link first.";
  }
  if (/[\r\n]/.test(link)) {
    return "This has more than one line. Paste one link at a time.";
  }
  return link.length > LONGEST_LINK
    ? `This link is too long. Splice can use up to ${LONGEST_LINK} characters.`
    : null;
}
