import {
  type CSSProperties,
  type ReactNode,
  type RefObject,
  useEffect,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
} from "react";

import type { PieceMap } from "../api/model.ts";
import type { Download } from "../api/types.ts";
import { dyeOf, UNKNOWN_DYE } from "../art/colors.ts";
import { HEADER, type Size, WIDE } from "../art/places.ts";
import { boardWidth, placeGlass, rimFor } from "../art/rim.ts";
import type { Point } from "../art/tools.ts";
import type { Workshop } from "../art/workshop.ts";
import { DownloadRow, ProgressLine } from "../parts/DownloadRow.tsx";
import { FileButtons } from "../parts/FileButtons.tsx";
import { useReducedMotion } from "../parts/useReducedMotion.ts";
import { Seal } from "../parts/Seal.tsx";
import { useOrders } from "../live.ts";
import { glassOf, glassText, isInOneGo, type Joined, percentsOf } from "../shownGlass.ts";
import {
  amountText,
  leftText,
  needsUser,
  percentOf,
  readPercent,
  shareText,
  shortName,
  speedText,
  stateText,
  type Verdict,
  verdictOf,
} from "../words.ts";

interface Props {
  download: Download;
  map: PieceMap | undefined;
  networks: Joined[];
  earlierPieces: number;
  others: Download[];
  isLive: boolean;
  size: Size;
  workshop: Workshop | null;
  onShow: (download: Download) => void;
  /** Only if nothing runs, because otherwise the window would come back at once. */
  onLeave: (() => void) | null;
  /** What is wrong with the connection, if anything. */
  children: ReactNode;
}

/** One download has the window. Its words and its networks are beside it. */
export function Working(props: Props) {
  const { networks, earlierPieces } = props;
  const { download, map, others, isLive, size, workshop, onShow, onLeave } = props;
  const board = useRef<HTMLDivElement>(null);
  const notice = useRef<HTMLDivElement>(null);
  const noticeHeight = useHeight(notice);
  const [, placeAgain] = useReducer((count: number) => count + 1, 0);
  const [watched, setWatched] = useState<number | null>(null);
  const isNarrow = size.width < WIDE;
  const width = isNarrow ? undefined : boardWidth(size, networks.length);
  const calm = useReducedMotion();
  const problem = useOrders().problems.get(download.id);
  const verdict = verdictOf(download);
  const isComplete = download.state === "completed";
  const shares = percentsOf([
    ...networks.map((network) => network.saved_bytes),
    // Without it, the others would seem to have brought everything.
    unnamedBytes(download),
  ]);

  useFittingText(board, [
    download.id,
    download.name,
    download.state,
    networks.length,
    earlierPieces > 0,
    others.length,
    size.width,
    size.height,
    isLive,
    noticeHeight,
    problem?.message ?? "",
    onLeave !== null,
  ], placeAgain);
  // Every message and every change of the layout can move or change something.
  useLayoutEffect(() => {
    if (board.current && workshop) {
      workshop.isStill = calm;
      workshop.show(glassOf(download, map, isLive, networks), size, marksIn(board.current));
    }
  });
  useEffect(() => workshop?.watch(watched), [workshop, watched]);
  // Before the next download begins to paint, and not after it.
  useLayoutEffect(() => () => workshop?.stop(), [workshop]);
  useEffect(() => {
    const end = (event: KeyboardEvent) => event.key === "Escape" && setWatched(null);
    addEventListener("keydown", end);
    return () => removeEventListener("keydown", end);
  }, []);
  const watch = (network: number | null) =>
    setWatched((now) => (now === network ? null : network));

  return (
    <div
      className="working"
      style={{ height: isNarrow ? undefined : size.height - HEADER }}
      // The rows do the same for the keyboard.
      onClick={(event) => {
        if (!(event.target as Element).closest("button, h1, dialog")) {
          watch(workshop?.networkAt(event.pageX, event.pageY) ?? null);
        }
      }}
    >
      <div
        ref={board}
        className={[
          "board",
          networks.length > 3 ? "many" : "",
          networks.length > 6 ? "crowd" : "",
          others.length > 0 && !isNarrow ? "full" : "",
          verdict ? "over" : "",
          isLive ? "" : "old opacity-85",
        ].join(" ")}
        style={{ width, height: isNarrow ? narrowBoard(size, networks.length) : undefined }}
      >
        <h1 className="file" />
        <div ref={notice}>{props.children}</div>
        {verdict ? (
          <Ending
            key={verdict.kind}
            download={download}
            verdict={verdict}
            isNew={!calm && !workshop?.hasSeenEndOf(download.id)}
          />
        ) : (
          <Progress {...{ download, map, isLive, networks, watched }} />
        )}
        <div className="actions">
          {/* A click on them says that this is the file to watch. */}
          <FileButtons
            download={download}
            isLive={isLive}
            onUse={() => onShow(download)}
          />
          {onLeave && (
            <button type="button" className="plain-button text-base" onClick={onLeave}>
              Back to all files
            </button>
          )}
        </div>
        {isComplete && networks.length > 0 && <h2 className="who">Who fetched it</h2>}
        {/* Nobody cares who brought the wrong file. The places stay for the workshop. */}
        <ul
          aria-label="Networks of this download"
          className="networks"
          hidden={verdict?.kind === "wrong"}
        >
          {networks.map((network, i) => (
            <NetworkRow
              key={network.id}
              network={network}
              isLive={isLive}
              hasAll={download.state === "verifying"}
              isInOneGo={isInOneGo(download, map)}
              share={isComplete ? (shares[i] ?? 0) : null}
              watched={watched}
              onWatch={() => watch(network.id)}
            />
          ))}
        </ul>
        {earlierPieces > 0 && verdict?.kind !== "wrong" && <Earlier pieces={earlierPieces} />}
        {!isNarrow && <Others downloads={others} isLive={isLive} onShow={onShow} />}
      </div>
      {isNarrow && (
        <>
          <div style={{ height: size.height - HEADER - narrowBoard(size, networks.length) }} />
          <Others downloads={others} isLive={isLive} onShow={onShow} />
        </>
      )}
    </div>
  );
}

type ProgressProps = Pick<Props, "download" | "map" | "isLive" | "networks"> & {
  watched: number | null;
};

function Progress({ download, map, isLive, networks, watched }: ProgressProps) {
  const { state, done_bytes, total_bytes, speed } = download;
  const isFailed = needsUser(download);
  const read = readPercent(download);
  const isRunning = state === "downloading";
  const percent = percentOf(done_bytes, total_bytes);
  const amount = amountText(download);
  const rate =
    isRunning && isLive && speed
      ? [speedText(speed), leftText(download)].filter(Boolean).join(", ")
      : "";
  // Without any number above it, this is the main text.
  const isAlone = total_bytes === null && done_bytes === 0;
  const words = isRunning
    ? isLive
      ? glassText(download, map, watched, networks)
      : ""
    : stateText(download, isLive);
  return (
    <div className="progress">
      {percent !== null && !isFailed && (
        <p className="percent">
          {percent}
          <small>%</small>
        </p>
      )}
      {!isFailed && (total_bytes !== null || done_bytes > 0) && (
        <p className={percent === null ? "amount alone" : "amount"}>{amount}</p>
      )}
      {isRunning && <p className="left">{rate}</p>}
      <p role="status" className={isFailed ? "failure" : isAlone ? "state alone" : "state"}>
        {words}
      </p>
      {read !== null && <ProgressLine percent={read} name="Reading the finished file" />}
      {isFailed && download.error?.action && (
        <p className="state">{download.error.action}</p>
      )}
    </div>
  );
}

interface EndingProps {
  download: Download;
  verdict: Verdict;
  /** The picture comes first, and then the words. */
  isNew: boolean;
}

function Ending({ download, verdict, isNew }: EndingProps) {
  // The workshop marks it as seen at once, but the words are still on their way.
  const [isLate] = useState(isNew);
  const { kind, title, text } = verdict;
  const { sha256, error } = download;
  const window = kind === "plain" ? "The pale window" : "This window";
  return (
    <div role="status" className={`verdict ${kind} ${isLate ? "late" : ""}`}>
      <p className="title">{title}</p>
      {kind === "verified" && <Seal />}
      <p className="detail">
        {text}{" "}
        {sha256 && (
          <span title={`SHA-256: ${sha256}`}>
            {window} was made from the file's own fingerprint: {sha256.slice(0, 8)}…
          </span>
        )}
        {kind === "wrong" && error?.action}
      </p>
    </div>
  );
}

interface RowProps {
  /** Everything has arrived, so the last speeds say nothing any more. */
  hasAll: boolean;
  /** Then the others are not asked again. */
  isInOneGo: boolean;
  /** Percent of the file. null as long as it is not complete. */
  share: number | null;
  network: Joined;
  isLive: boolean;
  watched: number | null;
  onWatch: () => void;
}

function NetworkRow(props: RowProps) {
  const { network, isLive, hasAll, isInOneGo, share, watched, onWatch } = props;
  const { speed, status, note, label } = network;
  const dye = dyeOf(network.color, network.pattern);
  const [number, unit] = speedText(speed ?? 0).split(" ");
  const isWatched = watched === network.id;
  const isOut = status === "disconnected" || status === "stopped";
  const look = [
    isWatched ? "watched" : watched === null ? "" : "behind",
    isOut ? "out" : "",
  ];
  const rest = hasAll && !isOut
    ? "Done"
    : isInOneGo && status === "checking"
      ? "Not needed"
      : shareText(network);
  // The finished window has no streams, so there is nothing to watch.
  const Row = share === null ? "button" : "div";
  const use =
    share === null
      ? ({ type: "button", "aria-pressed": isWatched, onClick: onWatch } as const)
      : {};
  return (
    <li className={look.join(" ")}>
      <Row {...use} className="row" title={note ?? label}>
        <b>{label}</b>
        {share !== null ? (
          <span className="speed">{shareOfFile(network, share)}</span>
        ) : isLive && !hasAll && status === "downloading" && speed !== null ? (
          <span className="speed">
            {number} <small>{unit}</small>
          </span>
        ) : (
          <span className="status">{isLive && rest}</span>
        )}
        {/* React sets these from code, which the rules of the page allow. */}
        <i
          data-mark
          data-pattern={dye.pattern || undefined}
          style={
            { "--dye": dye.main, "--ink": dye.ink, "--pale": dye.pale } as CSSProperties
          }
        >
          {network.number}
        </i>
      </Row>
    </li>
  );
}

function shareOfFile({ saved_bytes }: Joined, share: number): string {
  return share === 0 && saved_bytes > 0 ? "<1%" : `${share}%`;
}

function unnamedBytes({ networks }: Download): number {
  return networks
    .filter((network) => network.number === null)
    .reduce((sum, network) => sum + network.saved_bytes, 0);
}

/** Old records have only an interface name, which any network could have had. So this
    is no row of a network: it has no number, no stream and no speed. */
function Earlier({ pieces }: { pieces: number }) {
  return (
    <p className="earlier">
      <span>Earlier, network unknown</span>
      <span>{pieces === 1 ? "1 piece" : `${pieces.toLocaleString("en")} pieces`}</span>
      <i aria-hidden style={{ background: UNKNOWN_DYE.main }} />
    </p>
  );
}

interface OthersProps {
  downloads: Download[];
  isLive: boolean;
  onShow: (download: Download) => void;
}

function Others({ downloads, isLive, onShow }: OthersProps) {
  if (downloads.length === 0) {
    return null;
  }
  return (
    <section className="others">
      <h2>Other files</h2>
      <ul>
        {downloads.map((download) => (
          <DownloadRow
            key={download.id}
            download={download}
            isLive={isLive}
            onShow={() => onShow(download)}
          />
        ))}
      </ul>
    </section>
  );
}

/** The window begins 20 px above the end of the board, so nothing touches it. */
function narrowBoard(size: Size, networks: number): number {
  return Math.max(260, windowTop(size, networks) - HEADER - 20);
}
function windowTop(size: Size, networks: number): number {
  const { y, R } = placeGlass(size, networks);
  return y - R * rimFor(networks);
}

/** Where the streams begin: the middle of each number, on the page. */
function marksIn(board: HTMLElement): Point[] {
  return [...board.querySelectorAll("[data-mark]")].map((mark): Point => {
    const box = mark.getBoundingClientRect();
    return [
      box.left + box.width / 2 + scrollX,
      box.top + box.height / 2 + scrollY,
    ];
  });
}

/** First a smaller file name, then all texts smaller. */
const FITS = [1, 0.93, 0.86, 0.8, 0.74, 0.68, 0.62];

function useFittingText(
  board: RefObject<HTMLDivElement | null>,
  key: (string | number | boolean)[],
  onLateFit: () => void,
): void {
  useLayoutEffect(() => {
    const box = board.current;
    const title = box?.querySelector<HTMLElement>(".file");
    if (!box || !title) {
      return;
    }
    const fit = () => {
      for (const step of FITS) {
        box.style.setProperty("--fit", String(step));
        writeName(title, String(key[1]));
        if (box.scrollHeight <= box.clientHeight) {
          return;
        }
      }
    };
    fit();
    // The first time, the letters may still be on their way, and have another width.
    let isGone = false;
    document.fonts.ready.then(() => {
      if (!isGone) {
        fit();
        onLateFit();
      }
    });
    return () => {
      isGone = true;
    };
  }, key);
}

/** At most two lines. It is measured, so React does not write this text. */
function writeName(title: HTMLElement, name: string): void {
  const most = Number.parseFloat(getComputedStyle(title).lineHeight) * 2 + 1;
  const fits = (longest: number) => {
    title.textContent = shortName(name, longest);
    return title.getBoundingClientRect().height <= most;
  };
  let high = [...name].length;
  if (!fits(high)) {
    let low = 12;
    while (low < high) {
      const middle = Math.ceil((low + high) / 2);
      if (fits(middle)) {
        low = middle;
      } else {
        high = middle - 1;
      }
    }
    fits(low);
  }
  const isCut = title.textContent !== name;
  title.title = isCut ? name : "";
  if (isCut) {
    title.tabIndex = 0;
    title.setAttribute("aria-label", name);
    title.onfocus = () => {
      title.textContent = name;
    };
    title.onblur = () => writeName(title, name);
  } else {
    title.removeAttribute("tabindex");
    title.removeAttribute("aria-label");
    title.onfocus = title.onblur = null;
  }
}

/** The notice grows by itself after some seconds, and moves everything below it. */
function useHeight(part: RefObject<HTMLElement | null>): number {
  const [height, setHeight] = useState(0);
  useEffect(() => {
    if (part.current) {
      const observer = new ResizeObserver(([entry]) => {
        setHeight(entry?.contentRect.height ?? 0);
      });
      observer.observe(part.current);
      return () => observer.disconnect();
    }
  }, [part]);
  return height;
}
