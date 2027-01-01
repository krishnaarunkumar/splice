import assert from "node:assert/strict";
import { test } from "node:test";

import { breakPanes } from "../src/art/broken.ts";
import { dyeOf } from "../src/art/colors.ts";
import { ENDING_SECONDS, sceneAt } from "../src/art/ending.ts";
import { layPanes } from "../src/art/panes.ts";
import { type Glass, KINDS, paintPicture } from "../src/art/picture.ts";
import type { Brush } from "../src/art/tools.ts";

/** Writes down every line, because Node cannot paint. */
class FakePath {
  readonly lines: string[] = [];
  constructor() {
    return new Proxy(this, {
      get: (path, name) =>
        name === "lines"
          ? path.lines
          : (...places: unknown[]) => path.lines.push(`${String(name)} ${places}`),
    });
  }
}
Object.assign(globalThis, { Path2D: FakePath });

/** All shapes and colours of a picture, as one text. */
function pictureOf(sha256: string, glass: Glass[]): { kind: number; text: string } {
  const text: string[] = [];
  const brush = {
    fillStyle: "",
    fill: (path: FakePath) => text.push(brush.fillStyle, ...path.lines),
    stroke: () => {},
  };
  const kind = paintPicture(brush as unknown as Brush, sha256, glass);
  return { kind, text: text.join("\n") };
}

const glass = (...percents: number[]): Glass[] =>
  percents.map((percent, i) => ({ dye: dyeOf(i), percent }));
const shaOf = (first: number) => first.toString(16).padStart(2, "0") + "5c".repeat(31);

test("the same file with the same shares always gives the same picture", () => {
  KINDS.forEach((_, kind) => {
    const picture = pictureOf(shaOf(kind), glass(60, 30, 10));
    assert.equal(picture.kind, kind);
    assert.deepEqual(pictureOf(shaOf(kind), glass(60, 30, 10)), picture);
    // Nobody knows in which order the networks come next time.
    assert.deepEqual(pictureOf(shaOf(kind), glass(60, 30, 10).reverse()), picture);
    assert.ok(!picture.text.includes("NaN"), `kind ${kind}`);
  });
});

test("every digit and every share changes the picture", () => {
  const { text } = pictureOf(shaOf(0), glass(60, 40));
  const last = `${shaOf(0).slice(0, -1)}d`;
  assert.notEqual(pictureOf(last, glass(60, 40)).text, text);
  assert.notEqual(pictureOf(shaOf(0), glass(90, 10)).text, text);
  // One that brought nothing is not in it.
  assert.equal(pictureOf(shaOf(0), glass(60, 40, 0)).text, text);
});

test("one network is enough, and so are many", () => {
  KINDS.forEach((_, kind) => {
    for (const count of [1, 2, 9]) {
      const { text } = pictureOf(shaOf(kind), glass(...Array<number>(count).fill(11)));
      assert.ok(text.length > 1000 && !text.includes("NaN"), `${kind}, ${count}`);
    }
  });
});

test("the sun rises before we step back, and at the end nothing moves", () => {
  assert.deepEqual(sceneAt(0), { sun: 0, back: 0, light: 0 });
  assert.ok(sceneAt(1.5).sun > 0.4);
  assert.equal(sceneAt(1.5).back, 0);
  assert.deepEqual(sceneAt(ENDING_SECONDS), { sun: 1, back: 1, light: 1 });
  assert.deepEqual(sceneAt(Infinity), { sun: 1, back: 1, light: 1 });
});

test("about a third of a broken window falls out, but never all of it", () => {
  const broken = (count: number) => {
    const panes = layPanes(count);
    const shapes = panes.map(() => ({ middle: [0, 0] }));
    return breakPanes(panes, shapes as never).filter((pane) => pane.isGone).length;
  };
  const part = broken(400) / 400;
  assert.ok(part > 0.28 && part < 0.44, String(part));
  assert.equal(broken(1), 0);
});
