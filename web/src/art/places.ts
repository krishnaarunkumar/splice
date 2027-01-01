/** From here on the text is above the window, and not beside it. */
export const WIDE = 820;
/** The navigation has this height. */
export const HEADER = 57;

export interface Size {
  width: number;
  height: number;
}

/** The round window in the church: its middle, its radius, and where the floor begins. */
export interface WindowPlace {
  x: number;
  y: number;
  r: number;
  floor: number;
}

/** The stone frame is wider than the window by this much. */
export const FRAME = 1.29;
/** On a narrow page the church is a picture above the text. */
export const NARROW_HEIGHT = 390;

/** The part of a narrow page that shows the small window. */
export const NARROW_CHECKER = 318;

/** The small window of the link checker. Lanterns hang above it, and need this room. */
export function placeSmallWindow({ width, height }: Size): WindowPlace {
  if (width < WIDE) {
    const r = Math.min(width * 0.13, 52);
    const y = HEADER + r * 2.35;
    return { x: width / 2, y, r, floor: y + r * FRAME };
  }
  const r = Math.min(height * 0.15, width * 0.105);
  const y = Math.max(HEADER + r * 2.5, height * 0.4);
  return { x: width * 0.72, y, r, floor: y + r * FRAME };
}

export function placeWindow({ width, height }: Size): WindowPlace {
  if (width < WIDE) {
    const r = Math.min(width * 0.3, 105);
    const y = HEADER + r * FRAME + 6;
    return { x: width / 2, y, r, floor: y + r * FRAME };
  }
  // The text has the left 36%. The frame must fit between it and the right edge.
  const r = Math.min(height * 0.27, width * 0.21);
  const y = Math.max(HEADER + r * FRAME + 6, height * 0.43);
  return { x: width * 0.68, y, r, floor: Math.min(y + r * 1.3, height * 0.9) };
}
