/** What the small window of the link checker shows. Only from real answers. */
import type { LinkCheckState } from "./api/linkCheck.ts";
import type { LinkReport, Network, NetworkCheck } from "./api/types.ts";
import { type Dye, dyeOf, UNKNOWN_DYE } from "./art/colors.ts";
import { canStart } from "./linkWords.ts";
import { sizeText } from "./words.ts";

/** `off`: no link yet. `asking`: no answer yet, and nothing more is known. */
export type Light = "off" | "ready" | "asking" | "through" | "stopped";

export interface Lantern {
  /** Its interface. */
  name: string;
  label: string;
  dye: Dye;
  light: Light;
  /** Its light becomes a part of the white one. */
  joins: boolean;
}

/** Each way to fail looks a little different. The words say what happened. */
export type GlassState = "plain" | "page" | "barred" | "broken" | "mist";

export interface LanternData {
  lanterns: Lantern[];
  glass: GlassState;
  /** Stands in the white light. null: there is none. */
  file: { name: string; size: string } | null;
}

export function lanternsOf(check: LinkCheckState, networks: readonly Network[]): LanternData {
  const { report, answers, isChecking } = check;
  const isJoined = report?.result === "ready_multi";
  const quiet: Light = isChecking ? "asking" : check.link.trim() ? "ready" : "off";
  const lanterns = shownNetworks(report, networks).map(({ name, label }): Lantern => {
    const answer = answers.find((item) => item.name === name);
    const light = answer ? (answer.usable ? "through" : "stopped") : quiet;
    const joins = isJoined && answer?.ranges === true;
    return { name, label, dye: dyeFor(name, networks), light, joins };
  });
  const file = isJoined ? report.file : null;
  return {
    lanterns,
    glass: glassOf(report),
    file: file && {
      name: file.name,
      size: file.size === null ? "" : sizeText(file.size),
    },
  };
}

/** A result stays as it was, also if a network is unplugged after it. */
function shownNetworks(
  report: LinkReport | null,
  networks: readonly Network[],
): readonly Pick<NetworkCheck, "name" | "label">[] {
  return report ? report.networks : networks.filter((network) => network.connected);
}

/** The colour that its stream will have in the big window. */
export function dyeFor(name: string, networks: readonly Network[]): Dye {
  const network = networks.find((item) => item.connected && item.name === name);
  return typeof network?.color === "number"
    ? dyeOf(network.color, network.pattern ?? 0)
    : UNKNOWN_DYE;
}

function glassOf(report: LinkReport | null): GlassState {
  if (!report || canStart(report)) {
    return "plain";
  }
  switch (report.result) {
    case "web_page":
      return "page";
    case "access_denied":
      return "barred";
    case "link_expired_or_missing":
      return "broken";
    default:
      return "mist";
  }
}
