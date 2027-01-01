/** What the link checker says, without React, so that it is tested. */
import type { LinkReport, NetworkCheck } from "./api/types.ts";
import { asSentence, sizeText } from "./words.ts";

/** The server explains the result. This is its title in a few words. */
export function reportTitle({ result, networks }: LinkReport): string {
  switch (result) {
    case "ready_multi":
      return "Ready for several networks";
    case "single_network":
      return "Ready for one network";
    case "web_page":
      return "No file at this link";
    case "access_denied":
      return "The server refused";
    case "link_expired_or_missing":
      return "File not found";
    case "unreachable":
      return networks.length === 0 ? "No network" : "The file did not come";
    case "invalid_url":
      return "Not a link";
  }
}

export function canStart({ result }: LinkReport): boolean {
  return result === "ready_multi" || result === "single_network";
}

/** "Ranges work" is right, but says nothing to most people. */
export function checkText({ usable, ranges, message, tries }: NetworkCheck): string {
  if (ranges) {
    return "Can download parts of the file.";
  }
  const text = asSentence(message);
  return !usable && tries > 1 ? `${text} Tried ${tries} times.` : text;
}

/** Name and value. What the server did not tell is left out, except for the size. */
export function fileDetails(file: NonNullable<LinkReport["file"]>): [string, string][] {
  const { size, content_type, last_modified } = file;
  const changed = last_modified === null ? NaN : Date.parse(last_modified);
  const details: [string, string][] = [
    ["Size", size === null ? "The server does not say" : sizeText(size)],
  ];
  if (content_type) {
    details.push(["Type", content_type]);
  }
  if (!Number.isNaN(changed)) {
    const day = { day: "numeric", month: "long", year: "numeric" } as const;
    details.push(["Last changed", new Date(changed).toLocaleDateString("en-GB", day)]);
  }
  return details;
}
