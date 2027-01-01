import { useSyncExternalStore } from "react";

import { ask } from "./api/client.ts";
import { LiveConnection, type LiveState } from "./api/live.ts";
import { LinkCheck, type LinkCheckState } from "./api/linkCheck.ts";
import { Orders, type OrderState } from "./api/orders.ts";

/** One for the whole page. It lives outside React, so no screen can close it. */
export const live = new LiveConnection();

/** Also outside React: the same download can have its buttons in two places. */
export const orders = new Orders({
  send: (id, action, body) => ask("POST", `/api/downloads/${id}/${action}`, body),
  stateOf: (id) => live.getState().downloads.find((item) => item.id === id)?.state,
  later: (milliseconds, action) => void setTimeout(action, milliseconds),
});

/** Also outside React, so that a look at Downloads does not lose the pasted link. */
export const linkCheck = new LinkCheck({
  check: (url, watch) => ask("POST", "/api/link-check", { url, watch }),
  create: (url, checksum) => ask("POST", "/api/downloads", { url, checksum }),
});

export function startLive(): void {
  live.subscribe(orders.look);
  live.onLinkAnswer = linkCheck.hear;
  live.subscribe(() => {
    // Somebody else may sit here now.
    if (live.getState().connection.kind === "logged_out") {
      linkCheck.forget();
    }
  });
  live.connect();
  // After a login in another tab, or after the computer slept.
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      live.wake();
    }
  });
  window.addEventListener("focus", live.wake);
}

export function useLive(): LiveState {
  return useSyncExternalStore(live.subscribe, live.getState);
}

export function useOrders(): OrderState {
  return useSyncExternalStore(orders.subscribe, orders.getState);
}

export function useLinkCheck(): LinkCheckState {
  return useSyncExternalStore(linkCheck.subscribe, linkCheck.getState);
}
