/** Everything that the page says about its data, without React, so that it is tested. */
import type { Download, Network, NetworkShare } from "./api/types.ts";

const UNITS = ["KB", "MB", "GB", "TB"];

/** Counts like the command, where 1 KB is 1024 bytes. */
export function sizeText(bytes: number): string {
  if (bytes < 1024) {
    return bytes === 1 ? "1 byte" : `${Math.round(bytes)} bytes`;
  }
  let value = bytes / 1024;
  let unit = 0;
  // 1023.6 would be written as 1024.
  while (value >= 1023.5 && unit < UNITS.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value < 9.95 ? 1 : 0)} ${UNITS[unit]}`;
}

/** At least in KB, because nobody thinks in bytes a second. */
export function speedText(speed: number): string {
  return speed < 1024 ? `${(speed / 1024).toFixed(1)} KB/s` : `${sizeText(speed)}/s`;
}

/** "92 of 378 MB", or "812 MB of 2.9 GB" if the units differ. */
export function amountText({ done_bytes, total_bytes }: Download): string {
  const done = sizeText(done_bytes);
  if (total_bytes === null) {
    return `${done} so far`;
  }
  const total = sizeText(total_bytes);
  const [number, unit] = done.split(" ");
  return `${total.endsWith(` ${unit}`) ? number : done} of ${total}`;
}

/** Rounded down, because 100% may only stand there when everything has arrived. */
export function percentOf(part: number, whole: number | null): number | null {
  return whole ? Math.min(100, Math.floor((part / whole) * 100)) : null;
}

/** A long name loses its middle, because its ending says what the file is. */
export function shortName(name: string, longest: number): string {
  const letters = [...name];
  if (letters.length <= longest) {
    return name;
  }
  const ending = Math.floor((longest - 3) * 0.4);
  const start = longest - 3 - ending;
  return `${letters.slice(0, start).join("")}...${letters.slice(-ending).join("")}`;
}

const ALGORITHMS: Record<string, string> = {
  sha512: "SHA-512",
  sha384: "SHA-384",
  sha256: "SHA-256",
  sha224: "SHA-224",
  sha1: "SHA-1",
  md5: "MD5",
};

/** Anybody can make another file with the same code. So these only show that nothing
    was damaged by accident, and the file is never called verified. */
const WEAK: ReadonlySet<string> = new Set(["MD5", "SHA-1"]);

function algorithmOf(checksum: string | null): string {
  const name = checksum?.split(":")[0] ?? "";
  return ALGORITHMS[name] ?? name;
}

/** `isLive` is false if the data is old. Then nothing may sound like now. */
export function stateText(download: Download, isLive: boolean): string {
  const { done_bytes, total_bytes, speed } = download;
  const amount = amountText(download);
  switch (download.state) {
    case "queued":
      return "Waiting for another download to finish.";
    case "checking":
      return "Checking the link on every network.";
    case "downloading":
      if (download.in_terminal) {
        return `${amount}, in a terminal`;
      }
      return isLive && speed !== null ? `${amount}, ${speedText(speed)}` : amount;
    case "paused":
      if (download.error) {
        return download.error.message;
      }
      // Without a known size it may have to begin again, so nothing is promised.
      if (done_bytes === 0) {
        return "Paused.";
      }
      return total_bytes === null
        ? `Paused. ${amount}.`
        : `Paused. ${amount} are safe.`;
    case "waiting_for_network":
      return "No network is connected. Connect one to go on.";
    case "verifying":
      return verifyingText(download);
    case "completed":
      return completedText(download);
    case "failed":
      return download.checksum_result === "wrong"
        ? "Wrong checksum. Do not open it."
        : (download.error?.message ?? "This download failed.");
    case "cancelled":
      return "Cancelled.";
  }
}

function verifyingText(download: Download): string {
  const percent = readPercent(download);
  const what =
    download.checksum === null
      ? "Reading the file for its fingerprint"
      : `Comparing with your ${algorithmOf(download.checksum)} checksum`;
  return percent === null ? `${what}.` : `${what}: ${percent}%`;
}

/** It failed, or it was paused because the user has to decide something. */
export function needsUser({ state, error }: Download): boolean {
  return state === "failed" || (state === "paused" && error !== null);
}

/** What the question before deleting has to name. */
export function lostText({ done_bytes }: Download): string {
  return `${sizeText(done_bytes)} are lost.`;
}

/** How much of the finished file was read again. null: a terminal does not tell. */
export function readPercent(download: Download): number | null {
  const { state, verified_bytes, done_bytes } = download;
  return state === "verifying" && verified_bytes !== null
    ? percentOf(verified_bytes, done_bytes)
    : null;
}

export interface Verdict {
  /** `matches`: only with a weak checksum, so there is no seal. */
  kind: "verified" | "matches" | "plain" | "wrong";
  title: string;
  text: string;
}

const NOT_COMPARED =
  "No checksum was given, so it could not be compared with the original.";

/** The end of a download in large letters. null: it is not over, or it failed. */
export function verdictOf(download: Download): Verdict | null {
  const { state, checksum_result, checksum } = download;
  if (state === "failed" && checksum_result === "wrong") {
    const text = "This is not the file you expected. Do not open it.";
    return { kind: "wrong", title: "Wrong checksum", text };
  }
  if (state !== "completed") {
    return null;
  }
  if (checksum_result === "matches") {
    const name = algorithmOf(checksum);
    if (WEAK.has(name)) {
      const text = `It was not damaged by accident. ${name} cannot show if somebody changed it on purpose.`;
      return { kind: "matches", title: weakText(name), text };
    }
    const title = `${name} matches`;
    return { kind: "verified", title, text: "Verified." };
  }
  const text = checksum_result === "not_given" ? NOT_COMPARED : "";
  return { kind: "plain", title: "Complete.", text };
}

function weakText(name: string): string {
  return `Matches the ${name} checksum`;
}

function completedText(download: Download): string {
  const size = sizeText(download.done_bytes);
  const name = algorithmOf(download.checksum);
  switch (download.checksum_result) {
    case "matches":
      return WEAK.has(name)
        ? `${weakText(name)}. ${size}.`
        : `${name} matches. Verified. ${size}.`;
    case "not_given":
      return `Complete. ${NOT_COMPARED} ${size}.`;
    default:
      return `Complete. ${size}.`;
  }
}

/** Files that run or wait come first. The others keep their order. */
export function busyFirst(downloads: readonly Download[]): Download[] {
  return [...downloads].sort((a, b) => Number(isBusy([b])) - Number(isBusy([a])));
}

const AT_REST: ReadonlySet<string> = new Set([
  "paused",
  "failed",
  "completed",
  "cancelled",
]);

/** True if a download runs, or will go on by itself. */
export function isBusy(downloads: readonly Download[]): boolean {
  return downloads.some((download) => !AT_REST.has(download.state));
}

export function networkText(network: Network): string {
  switch (network.reachability) {
    case "online":
      return "Online";
    case "checking":
      return "Checking";
    case "login page":
      return "Needs a login";
    case "offline":
      return "No internet";
    case null:
      return "Not connected";
  }
}

/** The command puts some reasons behind a colon. Here they stand alone. */
export function asSentence(text: string): string {
  const ending = /[.!?]$/.test(text) ? "" : ".";
  return text.charAt(0).toUpperCase() + text.slice(1) + ending;
}

export function timeText(time: Date): string {
  return time.toLocaleTimeString("en-GB");
}

/** Below this, the time left would be a number of days that means nothing. */
const STANDS_STILL = 1024;

/** "about 45 s left". Empty almost without a speed, because then nobody can know it. */
export function leftText({ done_bytes, total_bytes, speed }: Download): string {
  if (total_bytes === null || speed === null || speed < STANDS_STILL) {
    return "";
  }
  const seconds = Math.max(1, Math.round((total_bytes - done_bytes) / speed));
  if (seconds < 90) {
    return `about ${seconds} s left`;
  }
  const minutes = Math.round(seconds / 60);
  if (minutes < 90) {
    return `about ${minutes} min left`;
  }
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `about ${hours} hours left` : `about ${Math.round(hours / 24)} days left`;
}

/** What stands in the row of a network while it brings nothing. */
export function shareText({ status }: NetworkShare): string {
  switch (status) {
    case "checking":
      return "Checking";
    case "waiting":
      return "Waiting";
    case "disconnected":
      return "Unplugged";
    case "stopped":
      return "Not used";
    default:
      return "";
  }
}
