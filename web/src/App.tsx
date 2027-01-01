import { useEffect, useMemo, useState } from "react";

import type { LiveState } from "./api/live.ts";
import type { Download } from "./api/types.ts";
import type { Workshop } from "./art/workshop.ts";
import { linkCheck, live, useLinkCheck, useLive } from "./live.ts";
import { Connecting, KeptFiles, LoggedOut, Notice } from "./parts/ConnectionStates.tsx";
import { Header } from "./parts/Header.tsx";
import { type Mode, Room, usePageSize } from "./parts/Room.tsx";
import { goTo, useScreen } from "./screen.ts";
import { Downloads } from "./screens/Downloads.tsx";
import { LinkChecker } from "./screens/LinkChecker.tsx";
import { Working } from "./screens/Working.tsx";
import { lanternsOf } from "./shownLanterns.ts";
import { useShown } from "./shown.ts";
import { networksOf } from "./shownGlass.ts";
import { busyFirst, isBusy } from "./words.ts";

/** The picture of the window is beside the text, or above it if the page is narrow. */
const TEXT_PLACE: Record<Mode, string> = {
  calm: "pb-13",
  checker: "pb-13 pt-[262px] wide:w-[42%] wide:pt-0 wide:pr-0",
  quiet: "pb-13 pt-[334px] wide:w-[38%] wide:pt-0 wide:pr-0",
  working: "",
  finished: "",
};

export function App() {
  const state = useLive();
  const size = usePageSize();
  const [workshop, setWorkshop] = useState<Workshop | null>(null);
  const isChecker = useScreen() === "link-checker";
  const { shown, show, leave } = useShown(state, !isChecker);
  const check = useLinkCheck();
  const lanterns = useMemo(() => lanternsOf(check, state.networks), [check, state.networks]);
  const opened = useOpenStarted(state, show);
  const { kind } = state.connection;
  const isLive = kind === "live";
  const isIn = kind !== "logged_out";
  const mode: Mode = !state.known || !isIn ? "calm" : isChecker ? "checker" : modeOf(shown);
  const map = shown ? live.model.maps.get(shown.id) : undefined;
  const ofFile = shown && networksOf(shown, map, state.networks);
  const networks =
    ofFile?.named.length ?? state.networks.filter((item) => item.connected).length;
  const notice = (
    <>
      <Notice connection={state.connection} known={state.known && !isChecker} />
      <KeptFiles />
    </>
  );
  return (
    <>
      <Room
        mode={mode}
        size={size}
        networks={networks}
        lanterns={lanterns}
        grows={shown !== null && shown.id === opened}
        onReady={setWorkshop}
      />
      <Header
        connection={state.connection}
        screen={isChecker ? "link-checker" : "downloads"}
        width={size.width}
      />
      <main className={`px-5 wide:px-[2.8%] ${TEXT_PLACE[mode]}`}>
        {!isIn && <LoggedOut />}
        {isIn && kind === "connecting" && !state.known && <Connecting />}
        {isIn && (isChecker || !shown) && notice}
        {isIn && isChecker && state.known && (
          <LinkChecker lanterns={lanterns.lanterns} isLive={isLive} />
        )}
        {mode === "quiet" && <Downloads state={state} isLive={isLive} onShow={show} />}
        {(mode === "working" || mode === "finished") && shown && ofFile && (
          <Working
            key={shown.id}
            download={shown}
            map={map}
            networks={ofFile.named}
            earlierPieces={ofFile.earlierPieces}
            others={busyFirst([...state.downloads, ...state.completed]).filter(
              (item) => item.id !== shown.id,
            )}
            isLive={isLive}
            size={size}
            workshop={workshop}
            onShow={show}
            onLeave={isBusy(state.downloads) || !isLive ? null : leave}
          >
            {notice}
          </Working>
        )}
      </main>
    </>
  );
}

/** The live updates are at most a quarter of a second behind the answer. */
const LISTED_WITHIN = 3000;

/**
 * Puts a download that was just started into the window, as soon as the page knows it.
 * Gives the last one, because the small window grows into its window.
 */
function useOpenStarted(state: LiveState, show: (download: Download) => void): number | null {
  const { started } = useLinkCheck();
  const [opened, setOpened] = useState<number | null>(null);
  const found = [...state.downloads, ...state.completed].find(
    (item) => item.id === started,
  );
  useEffect(() => {
    if (found) {
      show(found);
      setOpened(found.id);
      openDownloads();
    }
  }, [found]);
  useEffect(() => {
    if (started !== null) {
      // The connection may have broken. The list of files then shows it later.
      const timer = setTimeout(openDownloads, LISTED_WITHIN);
      return () => clearTimeout(timer);
    }
  }, [started]);
  return opened;
}

function openDownloads(): void {
  linkCheck.forget();
  goTo("downloads");
}

/** Without a fingerprint there is no picture, and then we stay at the window. */
function modeOf(shown: Download | null): Mode {
  if (!shown) {
    return "quiet";
  }
  return shown.state === "completed" && shown.sha256 ? "finished" : "working";
}
