import assert from "node:assert/strict";
import { test } from "node:test";

import { layPanes } from "../src/art/panes.ts";
import { FRAME, NARROW_HEIGHT, placeWindow } from "../src/art/places.ts";
import { TURN } from "../src/art/tools.ts";

test("the panes fill the window without gaps, for any number", () => {
  for (const count of [1, 2, 6, 7, 84, 399, 10_000]) {
    const panes = layPanes(count);
    assert.equal(panes.length, count);
    const area = panes.reduce(
      (sum, { a0, a1, r0, r1 }) => sum + ((a1 - a0) / TURN) * (r1 ** 2 - r0 ** 2),
      0,
    );
    const heart = count > 6 ? 0.11 ** 2 : 0;
    assert.ok(Math.abs(area - (1 - heart)) < 1e-9, `${count} panes: ${area}`);
  }
});

test("the window never covers the text or leaves the page", () => {
  const sizes = [
    [820, 600],
    [1366, 768],
    [1920, 1080],
    [1280, 500],
    [3840, 1080],
  ] as const;
  for (const [width, height] of sizes) {
    const { x, y, r, floor } = placeWindow({ width, height });
    const name = `${width}x${height}`;
    assert.ok(x - r * FRAME > width * 0.39, `${name} covers the text`);
    assert.ok(x + r * FRAME < width, `${name} is too far right`);
    assert.ok(y - r * FRAME >= 57, `${name} is under the navigation`);
    assert.ok(floor < height, `${name} has no floor`);
  }
  for (const width of [320, 390, 819]) {
    const { y, r } = placeWindow({ width, height: NARROW_HEIGHT });
    assert.ok(y + r * FRAME < NARROW_HEIGHT, `${width} is cut off`);
  }
});
