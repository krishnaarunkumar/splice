/** Which screen is open. It stands in the address, so Back and bookmarks work. */
import { useLayoutEffect, useSyncExternalStore } from "react";

/** Only screens that are finished. The others are added when they are built. */
export const SCREENS = [
  { id: "downloads", name: "Downloads" },
  { id: "link-checker", name: "Link checker" },
] as const;

export type ScreenId = (typeof SCREENS)[number]["id"];

/** An unknown or missing name leads to the first screen. */
export function screenOf(hash: string): ScreenId {
  return SCREENS.find(({ id }) => `#${id}` === hash)?.id ?? SCREENS[0].id;
}

export function goTo(screen: ScreenId): void {
  location.hash = screen;
}

function subscribe(listener: () => void): () => void {
  addEventListener("hashchange", listener);
  return () => removeEventListener("hashchange", listener);
}

export function useScreen(): ScreenId {
  const screen = useSyncExternalStore(subscribe, () => screenOf(location.hash));
  // Otherwise a screen would begin where the last one was scrolled to.
  useLayoutEffect(() => scrollTo(0, 0), [screen]);
  return screen;
}
