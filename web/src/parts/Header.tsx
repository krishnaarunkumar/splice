import {
  CircleStop,
  LoaderCircle,
  LockKeyhole,
  type LucideIcon,
  Radio,
  Unplug,
} from "lucide-react";

import type { Connection } from "../api/live.ts";
import { HeaderMenu } from "./HeaderMenu.tsx";

const STATUS: Record<Connection["kind"], { icon: LucideIcon; word: string }> = {
  connecting: { icon: LoaderCircle, word: "Connecting" },
  live: { icon: Radio, word: "Live" },
  lost: { icon: Unplug, word: "Reconnecting" },
  stopped: { icon: CircleStop, word: "Stopped" },
  logged_out: { icon: LockKeyhole, word: "Logged out" },
};

/** Only screens that are finished. The others are added when they are built. */
const SCREENS = [{ name: "Downloads", address: "#downloads" }];

export function Header({ connection }: { connection: Connection }) {
  const { icon: Icon, word } = STATUS[connection.kind];
  const needsCare = connection.kind !== "live" && connection.kind !== "connecting";
  return (
    <header className="flex min-h-14 items-center gap-4 border-b border-line px-5 wide:gap-8 wide:px-[2.8%]">
      <span className="font-display text-title font-black">Splice</span>
      {connection.kind !== "logged_out" && (
        <nav aria-label="Screens" className="min-w-0 self-stretch overflow-x-auto overflow-y-hidden">
          <ul className="flex h-full gap-5">
            {SCREENS.map(({ name, address }) => (
              <li key={name}>
                <a
                  href={address}
                  aria-current="page"
                  className="flex h-full min-h-13 items-center border-b-3 border-transparent pt-[3px] font-semibold -outline-offset-3 aria-[current=page]:border-text"
                >
                  {name}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      )}
      <p
        role="status"
        className={`ml-auto flex shrink-0 items-center gap-2 font-semibold ${needsCare ? "text-warn" : "text-soft"}`}
      >
        <Icon aria-hidden className="size-5" />
        {/* On the narrowest phones only the icon is seen, unless something is wrong. */}
        <span className={needsCare ? "" : "max-[359px]:sr-only"}>{word}</span>
      </p>
      {connection.kind !== "logged_out" && <HeaderMenu />}
    </header>
  );
}
