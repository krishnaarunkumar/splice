import { useState } from "react";

import type { Download } from "./api/types.ts";
import type { Workshop } from "./art/workshop.ts";
import { live, useLive } from "./live.ts";
import { Connecting, KeptFiles, LoggedOut, Notice } from "./parts/ConnectionStates.tsx";
import { Header } from "./parts/Header.tsx";
import { type Mode, Room, usePageSize } from "./parts/Room.tsx";
import { Downloads } from "./screens/Downloads.tsx";
import { Working } from "./screens/Working.tsx";
import { useShown } from "./shown.ts";
import { networksOf } from "./shownGlass.ts";
import { isBusy } from "./words.ts";

/** The picture of the window is beside the text, or above it if the page is narrow. */
const TEXT_PLACE: Record<Mode, string> = {
  calm: "pb-13",
  quiet: "pb-13 pt-[334px] wide:w-[38%] wide:pt-0 wide:pr-0",
  working: "",
  finished: "",
};

export function App() {
  const state = useLive();
  const size = usePageSize();
  const [workshop, setWorkshop] = useState<Workshop | null>(null);
  const { shown, show, leave } = useShown(state);
  const { kind } = state.connection;
  const isLive = kind === "live";
  const isIn = kind !== "logged_out";
  const mode: Mode = !state.known || !isIn ? "calm" : modeOf(shown);
  const map = shown ? live.model.maps.get(shown.id) : undefined;
  const ofFile = shown && networksOf(shown, map, state.networks);
  const networks =
    ofFile?.named.length ?? state.networks.filter((item) => item.connected).length;
  const notice = (
    <>
      <Notice connection={state.connection} known={state.known} />
      <KeptFiles />
    </>
  );
  return (
    <>
      <Room mode={mode} size={size} networks={networks} onReady={setWorkshop} />
      <Header connection={state.connection} />
      <main className={`px-5 wide:px-[2.8%] ${TEXT_PLACE[mode]}`}>
        {!isIn && <LoggedOut />}
        {isIn && kind === "connecting" && !state.known && <Connecting />}
        {isIn && !shown && notice}
        {mode === "quiet" && <Downloads state={state} isLive={isLive} onShow={show} />}
        {mode !== "calm" && shown && ofFile && (
          <Working
            key={shown.id}
            download={shown}
            map={map}
            networks={ofFile.named}
            earlierPieces={ofFile.earlierPieces}
            others={[...state.downloads, ...state.completed].filter(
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

/** Without a fingerprint there is no picture, and then we stay at the window. */
function modeOf(shown: Download | null): Mode {
  if (!shown) {
    return "quiet";
  }
  return shown.state === "completed" && shown.sha256 ? "finished" : "working";
}
