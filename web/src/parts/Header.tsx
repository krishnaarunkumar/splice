import {
  CircleStop,
  LoaderCircle,
  LockKeyhole,
  type LucideIcon,
  Radio,
  Unplug,
} from "lucide-react";
import { useEffect, useRef } from "react";

import type { Connection } from "../api/live.ts";
import { type ScreenId, SCREENS } from "../screen.ts";
import { HeaderMenu } from "./HeaderMenu.tsx";

const STATUS: Record<Connection["kind"], { icon: LucideIcon; word: string }> = {
  connecting: { icon: LoaderCircle, word: "Connecting" },
  live: { icon: Radio, word: "Live" },
  lost: { icon: Unplug, word: "Reconnecting" },
  stopped: { icon: CircleStop, word: "Stopped" },
  logged_out: { icon: LockKeyhole, word: "Logged out" },
};

interface Props {
  connection: Connection;
  screen: ScreenId;
  /** Of the page. */
  width: number;
}

export function Header({ connection, screen, width }: Props) {
  const { icon: Icon, word } = STATUS[connection.kind];
  const current = useRef<HTMLAnchorElement>(null);
  // On a narrow page not all names fit beside each other.
  useEffect(() => current.current?.scrollIntoView({ block: "nearest" }), [screen, width]);
  const needsCare = connection.kind !== "live" && connection.kind !== "connecting";
  return (
    <header className="flex min-h-14 items-center gap-2.5 border-b border-line px-5 wide:gap-8 wide:px-[2.8%]">
      <span className="font-display text-title font-black">Splice</span>
      {connection.kind !== "logged_out" && (
        <nav aria-label="Screens" className="min-w-0 self-stretch overflow-x-auto overflow-y-hidden [scrollbar-width:none]">
          <ul className="flex h-full gap-3 wide:gap-5">
            {SCREENS.map(({ id, name }) => (
              <li key={id}>
                <a
                  ref={id === screen ? current : undefined}
                  href={`#${id}`}
                  aria-current={id === screen ? "page" : undefined}
                  className="flex h-full min-h-13 items-center whitespace-nowrap border-b-3 border-transparent pt-[3px] font-semibold -outline-offset-3 aria-[current=page]:border-text"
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
        // On a phone the names of the screens need the room. If something is wrong, the
        // icon is seen, and a notice below says it in words.
        className={`ml-auto flex shrink-0 items-center gap-2 font-semibold ${needsCare ? "text-warn" : "text-soft max-[449px]:sr-only"}`}
      >
        <Icon aria-hidden className="size-5" />
        <span className={connection.kind === "logged_out" ? "" : "max-[449px]:sr-only"}>{word}</span>
      </p>
      {connection.kind !== "logged_out" && <HeaderMenu />}
    </header>
  );
}
