import { LogOut, type LucideIcon, Menu } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";

import { live } from "../live.ts";

interface Item {
  name: string;
  icon: LucideIcon;
  /** Gives what went wrong, or null. */
  act: () => Promise<string | null>;
}

/** Settings comes before Log out, as soon as that screen is finished. */
const ITEMS: readonly Item[] = [{ name: "Log out", icon: LogOut, act: logOut }];

/** It asks nothing: no download stops, and `splice login` leads back. */
async function logOut(): Promise<string | null> {
  return (await live.logOutHere())
    ? null
    : "Splice does not answer, so this browser is still logged in.";
}

export function HeaderMenu() {
  const [isOpen, setIsOpen] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const items = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    setProblem(null);
    items.current[0]?.focus();
    const closeBeside = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) {
        setIsOpen(false);
      }
    };
    document.addEventListener("pointerdown", closeBeside);
    return () => document.removeEventListener("pointerdown", closeBeside);
  }, [isOpen]);

  const onKey = (event: KeyboardEvent) => {
    if (!isOpen) {
      return;
    }
    const at = items.current.indexOf(document.activeElement as HTMLButtonElement);
    const goals: Record<string, number> = {
      ArrowDown: at + 1,
      ArrowUp: Math.max(at, 0) - 1,
      Home: 0,
      End: -1,
    };
    const goal = goals[event.key];
    if (goal !== undefined) {
      event.preventDefault();
      items.current.at(goal % ITEMS.length)?.focus();
    } else if (event.key === "Escape") {
      // Only the menu closes. A watched network stays watched.
      event.nativeEvent.stopPropagation();
      setIsOpen(false);
      button.current?.focus();
    } else if (event.key === "Tab") {
      setIsOpen(false);
    }
  };

  return (
    <div ref={box} className="relative -mr-3 ml-auto shrink-0 wide:mr-0 wide:-ml-4" onKeyDown={onKey}>
      <button
        ref={button}
        type="button"
        aria-label="Menu"
        title="Menu"
        aria-haspopup="menu"
        aria-expanded={isOpen}
        onClick={() => setIsOpen(!isOpen)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" && !isOpen) {
            event.preventDefault();
            setIsOpen(true);
          }
        }}
        className="grid size-11 cursor-pointer place-items-center rounded-button hover:bg-button-hover aria-expanded:bg-button wide:size-10"
      >
        <Menu aria-hidden className="size-5" />
      </button>
      {isOpen && (
        <div className="absolute top-full right-0 z-10 mt-1 w-max max-w-[min(20rem,85vw)] rounded-button border border-edge bg-raised p-1">
          <div role="menu" aria-label="Menu">
            {ITEMS.map(({ name, icon: Icon, act }, index) => (
              <button
                key={name}
                ref={(item) => {
                  items.current[index] = item;
                }}
                type="button"
                role="menuitem"
                tabIndex={-1}
                onClick={() => void act().then(setProblem)}
                className="flex min-h-11 w-full min-w-40 cursor-pointer items-center gap-3 rounded-button px-3 text-left font-semibold -outline-offset-3 hover:bg-button-hover wide:min-h-10"
              >
                <Icon aria-hidden className="size-5" />
                {name}
              </button>
            ))}
          </div>
          <p role="status" className="font-semibold text-pretty text-warn">
            {problem && <span className="block px-3 py-2">{problem}</span>}
          </p>
        </div>
      )}
    </div>
  );
}
