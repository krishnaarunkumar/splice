import { LoaderCircle } from "lucide-react";
import type { ReactNode } from "react";

import type { ScreenId } from "../screen.ts";

const SHAPE =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-button px-5 font-semibold wide:min-h-10";
const PLAIN = "bg-button not-aria-disabled:hover:bg-button-hover";
/** At most one on a screen: the next thing to do. */
const MAIN = "bg-text text-on-text not-aria-disabled:hover:bg-soft";

interface Props {
  onClick?: () => void;
  type?: "button" | "submit";
  isMain?: boolean;
  isOff?: boolean;
  /** Something that it started is not finished yet. */
  isBusy?: boolean;
  children: ReactNode;
}

export function Button(props: Props) {
  const { onClick, type = "button", isMain, isOff = false, isBusy, children } = props;
  return (
    <button
      type={type}
      // Not `disabled`, which would throw the keyboard back to the start of the page.
      aria-disabled={isOff}
      onClick={(event) => {
        if (isOff) {
          event.preventDefault();
        } else {
          onClick?.();
        }
      }}
      className={`${SHAPE} ${isMain ? MAIN : PLAIN} ${isOff ? "cursor-default" : "cursor-pointer"} ${isOff && !isBusy ? "opacity-55" : ""}`}
    >
      {isBusy && (
        <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
      )}
      {children}
    </button>
  );
}

/** Looks like the main button, but leads to another screen. */
export function ButtonLink({ screen, children }: { screen: ScreenId; children: ReactNode }) {
  return (
    <a href={`#${screen}`} className={`${SHAPE} ${MAIN}`}>
      {children}
    </a>
  );
}
