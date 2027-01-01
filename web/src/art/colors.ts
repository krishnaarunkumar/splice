/** The colours of the networks, and of hot glass that cools down. See docs/design.md. */
import { clamp, mix } from "./tools.ts";

export interface Dye {
  main: string;
  deep: string;
  light: string;
  pale: string;
  /** For the number on the main colour. */
  ink: string;
  /** 0 is plain. Only with more networks than colours. */
  pattern: number;
}

/** The server counts the same six. See COLORS in store/models.py. */
const DYES: readonly Omit<Dye, "pattern">[] = [
  { main: "#2460cf", deep: "#12357f", light: "#62a0ec", pale: "#bcd9f6", ink: "#ffffff" },
  { main: "#c91d33", deep: "#7c0f24", light: "#ee6156", pale: "#f7b8a6", ink: "#ffffff" },
  { main: "#f0a417", deep: "#b3640d", light: "#fad25c", pale: "#fbeab2", ink: "#221605" },
  { main: "#189663", deep: "#0b5641", light: "#5bca98", pale: "#c4edd2", ink: "#221605" },
  { main: "#8d45a0", deep: "#522467", light: "#bd87cf", pale: "#e4ccea", ink: "#ffffff" },
  { main: "#2fc3d0", deep: "#0d6273", light: "#7fe3e8", pale: "#cdf3f4", ink: "#221605" },
];
/** For glass whose network nobody knows. It is never shown with a number. */
export const UNKNOWN_DYE: Dye = {
  main: "#85807a",
  deep: "#4b4743",
  light: "#b5afa7",
  pale: "#e2ded8",
  ink: "#221605",
  pattern: 0,
};
/** Stripes, dots, a net. After them they begin again, and only the number is left. */
export const PATTERNS = 3;

export function dyeOf(color: number, pattern = 0): Dye {
  const dye = DYES[color % DYES.length];
  return dye
    ? { ...dye, pattern: pattern && ((pattern - 1) % PATTERNS) + 1 }
    : UNKNOWN_DYE;
}

function channels(color: string): number[] {
  return [1, 3, 5].map((i) => Number.parseInt(color.slice(i, i + 2), 16));
}

const mixed = new Map<string, string>();

export function blend(from: string, to: string, part: number): string {
  // The same few mixtures are needed in every frame.
  const key = `${from}${to}${Math.round(part * 100)}`;
  let color = mixed.get(key);
  if (color === undefined) {
    const end = channels(to);
    const parts = channels(from).map((value, i) =>
      Math.round(mix(value, end[i] ?? 0, part))
        .toString(16)
        .padStart(2, "0"),
    );
    color = `#${parts.join("")}`;
    mixed.set(key, color);
  }
  return color;
}

/** Yellow, orange, ember, and then the colour of the network. 0 is hot, 1 is cold. */
export function heat(coldness: number, dye: Dye): string {
  const steps: [number, string][] = [
    [0, "#ffe9ae"],
    [0.2, "#ffc04d"],
    [0.42, "#f47a22"],
    [0.64, blend("#a8360f", dye.deep, 0.45)],
    [0.84, blend(dye.main, dye.light, 0.35)],
    [1, blend(dye.main, "#0a0808", 0.14)],
  ];
  const t = clamp(coldness);
  const next = Math.max(1, steps.findIndex(([place]) => place >= t));
  const [from, a] = steps[next - 1] as [number, string];
  const [to, b] = steps[next] as [number, string];
  return blend(a, b, (t - from) / (to - from));
}
