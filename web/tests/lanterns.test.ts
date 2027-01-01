import assert from "node:assert/strict";
import { test } from "node:test";

import { LinkCheck, type LinkCheckState } from "../src/api/linkCheck.ts";
import type { LinkReport, NetworkCheck } from "../src/api/types.ts";
import { dyeOf } from "../src/art/colors.ts";
import { hangAt, moveLight, settleLight, startLight } from "../src/art/lanternMotion.ts";
import { lanternsOf } from "../src/shownLanterns.ts";
import { network } from "./fakes.ts";

const NETWORKS = [network(1), network(2), network(3, { connected: false, color: null })];
const EMPTY = new LinkCheck({} as never).getState();

function answer(id: number, fields: Partial<NetworkCheck> = {}): NetworkCheck {
  return {
    name: `net${id}`,
    label: `Network ${id}`,
    type: "Wi-Fi",
    message: "",
    usable: true,
    ranges: true,
    tries: 1,
    size: 2048,
    ...fields,
  };
}

function finished(result: LinkReport["result"], networks: NetworkCheck[]): LinkCheckState {
  const file = { name: "a.iso", size: 2048, content_type: null, last_modified: null };
  const words = { explanation: "", next_step: "", reason: null, warnings: [] };
  const report = { result, file, networks, ...words };
  return { ...EMPTY, link: "x", answers: networks, report };
}

const shown = (state: LinkCheckState) => lanternsOf(state, NETWORKS);
const lights = (state: LinkCheckState) => shown(state).lanterns.map(({ light }) => light);

test("one lantern for each connected network, in the colour of its stream", () => {
  const { lanterns } = shown(EMPTY);
  assert.deepEqual(lanterns.map(({ name }) => name), ["net1", "net2"]);
  assert.deepEqual(lanterns.map(({ dye }) => dye), [dyeOf(0), dyeOf(1)]);
});

test("they follow what really happened", () => {
  assert.deepEqual(lights(EMPTY), ["off", "off"]);
  assert.deepEqual(lights({ ...EMPTY, link: " " }), ["off", "off"]);
  assert.deepEqual(lights({ ...EMPTY, link: "h" }), ["ready", "ready"]);
  const asking = { ...EMPTY, link: "h", isChecking: true };
  assert.deepEqual(lights(asking), ["asking", "asking"]);
  // Only the one that has answered.
  assert.deepEqual(lights({ ...asking, answers: [answer(2)] }), ["asking", "through"]);
  const bad = answer(1, { usable: false, ranges: false });
  assert.deepEqual(lights({ ...asking, answers: [bad] }), ["stopped", "asking"]);
});

test("only networks with the same file join, and only then it is named", () => {
  const good = shown(finished("ready_multi", [answer(1), answer(2, { ranges: false })]));
  assert.deepEqual(good.lanterns.map(({ joins }) => joins), [true, false]);
  assert.deepEqual(good.file, { name: "a.iso", size: "2.0 KB" });
  // Different files give this result too.
  const apart = shown(finished("single_network", [answer(1), answer(2)]));
  assert.deepEqual(apart.lanterns.map(({ light }) => light), ["through", "through"]);
  assert.ok(apart.lanterns.every(({ joins }) => !joins));
  assert.equal(apart.file, null);
});

test("every way to fail has its own glass", () => {
  const glass = (result: LinkReport["result"]) => shown(finished(result, [])).glass;
  const failures = [
    "web_page",
    "access_denied",
    "link_expired_or_missing",
    "unreachable",
  ] as const;
  assert.equal(new Set(failures.map(glass)).size, failures.length);
  assert.equal(glass("ready_multi"), "plain");
  assert.equal(glass("single_network"), "plain");
});

test("a result stays if its network is unplugged", () => {
  const state = finished("single_network", [answer(3)]);
  assert.deepEqual(shown(state).lanterns.map(({ name }) => name), ["net3"]);
});

test("searching never ends by itself, and lets no light through", () => {
  const data = shown({ ...EMPTY, link: "h", isChecking: true });
  const light = startLight(2);
  for (let time = 0; time < 60; time += 1 / 60) {
    assert.ok(moveLight(light, data, time, 1 / 60));
    for (const { through, x, y } of light.flames) {
      assert.equal(through, 0);
      assert.ok(Math.hypot(x, y) < 1);
    }
  }
});

test("a quick answer is shown in about a second, and then nothing moves", () => {
  const data = shown(finished("ready_multi", [answer(1), answer(2)]));
  const light = startLight(2);
  let time = 0;
  let isMoving = true;
  while (isMoving && time < 10) {
    isMoving = moveLight(light, data, time, 1 / 60);
    time += 1 / 60;
    if (light.white > 0.9 && time > 1.6) {
      break;
    }
  }
  assert.ok(light.white > 0.9 && time < 1.7, `${light.white} after ${time} s`);
  while (moveLight(light, data, time, 1 / 60)) {
    time += 1 / 60;
  }
  assert.ok(time < 4);
  assert.equal(light.white, 1);
});

test("a failed beam stops at the edge, and the glass gets its mark", () => {
  const bad = answer(1, { usable: false, ranges: false });
  const light = startLight(1);
  settleLight(light, shown(finished("access_denied", [bad])));
  const [flame] = light.flames;
  assert.ok(flame && Math.hypot(flame.x, flame.y) > 0.9);
  assert.deepEqual([flame?.through, light.white, light.mark], [0, 0, 1]);
});

test("without motion every state is complete at once", () => {
  const light = startLight(2);
  settleLight(light, shown(finished("ready_multi", [answer(1), answer(2)])));
  assert.equal(light.white, 1);
});

test("any number of lanterns hangs above the window", () => {
  for (const count of [1, 2, 3, 5, 9, 24]) {
    const places = Array.from({ length: count }, (_, i) => hangAt(i, count));
    assert.ok(Math.abs((places[0] ?? 9) + (places.at(-1) ?? 9)) < 1e-9);
    assert.ok(Math.max(...places) < 1.5);
  }
});
