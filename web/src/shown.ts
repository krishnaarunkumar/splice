/** Which download has the window. */
import { useEffect, useState } from "react";

import type { LiveState } from "./api/live.ts";
import type { Download } from "./api/types.ts";
import { ENDING_SECONDS } from "./art/ending.ts";
import { isBusy } from "./words.ts";

export interface Choice {
  id: number;
  /** A click counts more than a download that only happens to run. */
  byUser: boolean;
  /** Opened when it was over. Then only the user closes it. */
  wasOver: boolean;
}

/** After this time the room becomes quiet again: the ending, and time to read it. */
const STAY_AFTER_END = (ENDING_SECONDS + 6) * 1000;
const FIRST: readonly string[] = ["downloading", "verifying"];

type Lists = Pick<LiveState, "downloads" | "completed">;

export function choose({ downloads, completed }: Lists, last: Choice | null) {
  const now = downloads.find((item) => item.id === last?.id);
  const over = completed.find((item) => item.id === last?.id);
  // Its end is always shown, even if others run. useShown() lets it go after a while.
  if (over || now?.state === "failed" || (now && (last?.byUser || isBusy([now])))) {
    return last;
  }
  const busy = downloads.filter((item) => isBusy([item]));
  const next = busy.find((item) => FIRST.includes(item.state)) ?? busy[0];
  // A paused one stays, unless another one runs already.
  if (now && (!next || !FIRST.includes(next.state))) {
    return last;
  }
  return next ? { id: next.id, byUser: false, wasOver: false } : null;
}

function isOver({ state }: Download): boolean {
  return state === "completed" || state === "failed";
}

/** True if the window should be given up after a while. */
export function isLeavingSoon(
  shown: Download | null,
  choice: Choice | null,
  downloads: readonly Download[],
): boolean {
  if (!shown || !isOver(shown) || choice?.wasOver) {
    return false;
  }
  // A failure needs the user, so it only makes room for a download that runs.
  return shown.state === "completed" || downloads.some((item) => FIRST.includes(item.state));
}

/** `isSeen` is false while another screen is open. */
export function useShown(state: LiveState, isSeen: boolean) {
  const [last, setLast] = useState<Choice | null>(null);
  const choice = choose(state, last);
  const shown =
    [...state.downloads, ...state.completed].find((item) => item.id === choice?.id) ??
    null;
  useEffect(() => setLast(choice), [choice]);
  // Its ending waits until somebody can see it, so the window has to wait too.
  const isLeaving = isSeen && isLeavingSoon(shown, choice, state.downloads);
  useEffect(() => {
    if (!isLeaving) {
      return;
    }
    let timer = 0;
    // The ending waits for a hidden tab, so this time has to wait too.
    const start = () => {
      clearTimeout(timer);
      if (!document.hidden) {
        timer = window.setTimeout(() => setLast(null), STAY_AFTER_END);
      }
    };
    start();
    document.addEventListener("visibilitychange", start);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", start);
    };
  }, [isLeaving, shown?.id]);
  return {
    shown,
    show: (download: Download) =>
      setLast({ id: download.id, byUser: true, wasOver: isOver(download) }),
    leave: () => setLast(null),
  };
}
