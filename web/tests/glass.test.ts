import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { PieceMap } from "../src/api/model.ts";
import type { Download, NetworkShare, PieceFields } from "../src/api/types.ts";
import { dyeOf, PATTERNS, UNKNOWN_DYE } from "../src/art/colors.ts";
import { boxOf, layPanes, middleOf, paneAt, surfaceOf } from "../src/art/panes.ts";
import { HEADER } from "../src/art/places.ts";
import { MOST_PANES, readPanes } from "../src/art/progress.ts";
import { QualityKeeper } from "../src/art/quality.ts";
import { boardWidth, laneOf, laneWidth, placeGlass, placeMouth, rimFor } from "../src/art/rim.ts";
import { choose, isLeavingSoon } from "../src/shown.ts";
import { glassOf as readGlass, glassText as readText, networksOf, percentsOf } from "../src/shownGlass.ts";
import { download, network } from "./fakes.ts";

const sorted = (item: Download) => networksOf(item, undefined, item.networks.map(({ id }) => network(id))).named; // prettier-ignore
function glassOf(item: Download, map: PieceMap | undefined, isLive: boolean) {
  return readGlass(item, map, isLive, sorted(item));
}
function glassText(item: Download, map: PieceMap | undefined, watched: number | null) {
  return readText(item, map, watched, sorted(item));
}

function mapOf(count: number, change: Partial<PieceFields>): PieceMap {
  const map = new PieceMap(count);
  map.apply({ piece_size: 100, ...change });
  return map;
}
/** By default its number is its ID, and its colour follows. */
function share(id: number, fields: Partial<NetworkShare> = {}): NetworkShare {
  return {
    id,
    label: `Network ${id}`,
    recognised: true,
    number: id,
    color: (id - 1) % 6,
    pattern: Math.floor((id - 1) / 6),
    name: `net${id}`,
    type: "Wi-Fi",
    status: "downloading",
    note: null,
    speed: 1000,
    average_speed: 1000,
    bytes_used: 0,
    saved_bytes: 0,
    extra_bytes: 0,
    pieces: 0,
    ...fields,
  };
}

test("glass rises with the real bytes, and is full only when it is safe", () => {
  const map = mapOf(4, {
    pieces: [[0, 1, 3, 7], [1, 1, 1, 7], [2, 1, 2, 8], [3, 1, 0, null]], // prettier-ignore
    fetching: [[1, 7, 40]],
  });
  const [safe, fetching, saving, waiting] = readPanes(map, 400);
  assert.deepEqual([safe?.level, safe?.isDone, safe?.painter], [1, true, 7]);
  assert.deepEqual([fetching?.level, fetching?.workers], [0.4, [7]]);
  // All bytes arrived, but they are not on the disk yet.
  assert.deepEqual([saving?.level, saving?.isDone], [0.95, false]);
  assert.deepEqual([waiting?.level, waiting?.waiting], [0, 1]);
});

test("in a race the level follows the one that is ahead", () => {
  const map = mapOf(1, { pieces: [[0, 1, 1, 7]], fetching: [[0, 7, 30], [0, 9, 60]] }); // prettier-ignore
  const [pane] = readPanes(map, 100);
  assert.deepEqual([pane?.level, pane?.workers], [0.6, [9, 7]]);
});

test("the last piece is smaller", () => {
  const map = mapOf(2, { pieces: [[0, 2, 1, 7]], fetching: [[1, 7, 25]] });
  assert.equal(readPanes(map, 150)[1]?.level, 0.5);
});

test("with many pieces a pane stands for several, and none is lost", () => {
  const count = 1003;
  const map = mapOf(count, { pieces: [[0, 500, 3, 1]], fetching: [] });
  const panes = readPanes(map, count * 100);
  assert.equal(panes.length, MOST_PANES);
  const part = panes.reduce((sum, pane) => sum + pane.saved, 0) / MOST_PANES;
  assert.ok(Math.abs(part - 500 / count) < 0.005, String(part));
  assert.equal(panes.reduce((sum, pane) => sum + pane.waiting, 0), 503);
  // Finished and half finished pieces count together.
  const two = mapOf(800, {
    pieces: [[0, 1, 3, 1], [1, 1, 1, 2]], // prettier-ignore
    fetching: [[1, 2, 50]],
  });
  const [first] = readPanes(two, 80_000);
  assert.deepEqual([first?.saved, first?.level, first?.isDone], [0.5, 0.75, false]);
});

test("half of the glass is half of the pane, wherever it is", () => {
  const panes = layPanes(95);
  for (const pane of panes) {
    const surface = surfaceOf(pane);
    const { top, foot } = boxOf(pane);
    const heights = [0, 0.2, 0.5, 0.8, 1].map(surface);
    assert.equal(heights[0], foot);
    assert.equal(heights[4], top);
    heights.reduce((below, y) => {
      assert.ok(y <= below && y >= top - 1e-9 && y <= foot + 1e-9);
      return y;
    });
  }
  // The whole round window: its middle is exactly half.
  const [round] = layPanes(1);
  assert.ok(round && Math.abs(surfaceOf(round)(0.5)) < 0.05);
});

test("a click finds the pane below it", () => {
  const panes = layPanes(95);
  panes.forEach((pane, i) => assert.equal(paneAt(panes, middleOf(pane)), i));
  assert.equal(paneAt(panes, [1.2, 0]), -1);
});

test("channels and streams have room for any number of networks", () => {
  const sizes = [[1366, 768], [1920, 1080], [820, 600], [390, 844]] as const; // prettier-ignore
  for (const count of [0, 1, 2, 3, 5, 8, 20]) {
    const lanes = Array.from({ length: count }, (_, i) => laneOf(i, count, false));
    lanes.forEach((lane, i) => {
      const next = lanes[i + 1];
      assert.ok(lane > 1 && lane < rimFor(count));
      assert.ok(next === undefined || lane - next > laneWidth(count) * 0.99);
    });
    assert.ok(rimFor(count) < 1.32);
    for (const [width, height] of sizes) {
      const size = { width, height };
      const { x, y, R } = placeGlass(size, count);
      const rim = R * rimFor(count);
      assert.ok(R > 100 && x + rim <= width && y + rim <= height && y - rim >= HEADER);
      if (width >= 820) {
        assert.ok(boardWidth(size, count) > 200);
        assert.ok(width * 0.028 + boardWidth(size, count) < x - rim);
      }
      for (let i = 0; i < count; i += 1) {
        const { angle } = placeMouth([-2, 0.3 * i], i, count, width < 820);
        assert.ok(Number.isFinite(angle));
      }
    }
  }
});

test("no glass runs while the data is old or the download rests", () => {
  const item = download(1, { networks: [share(9), share(4, { status: "disconnected" })] });
  const glass = glassOf(item, undefined, true);
  assert.deepEqual(glass.networks.map(({ id, isUnplugged }) => [id, isUnplugged]), [[4, true], [9, false]]); // prettier-ignore
  assert.ok(glass.isRunning);
  assert.equal(glassOf(item, undefined, false).isRunning, false);
  assert.equal(glassOf(item, undefined, false).networks[1]?.speed, 0);
  for (const state of ["paused", "waiting_for_network", "failed"] as const) {
    assert.equal(glassOf({ ...item, state }, undefined, true).isRunning, false);
  }
});

test("an unknown size never looks like progress", () => {
  const item = download(1, { done_bytes: 500, total_bytes: null, networks: [share(1)] });
  const { panes } = glassOf(item, new PieceMap(0), true);
  assert.deepEqual(panes.map(({ level, workers }) => [level, workers]), [[0, [1]]]);
  const known = glassOf({ ...item, total_bytes: 1000 }, undefined, true);
  assert.equal(known.panes[0]?.level, 0.5);
});

test("reading shows its real progress, and only a comparison is called one", () => {
  const item = download(1, { state: "verifying", done_bytes: 1000, verified_bytes: 500 });
  const reading = glassOf(item, undefined, true);
  assert.equal(reading.checked, 0.5);
  assert.ok(!reading.isCompared);
  const comparing = glassOf({ ...item, checksum: "sha256:ab" }, undefined, true);
  assert.equal(comparing.checked, 0.5);
  assert.ok(comparing.isCompared);
  const wrong = { ...item, state: "failed", checksum_result: "wrong" } as const;
  assert.equal(glassOf(wrong, undefined, true).checked, 0);
});

test("the words say what the picture shows", () => {
  const item = download(1, { networks: [share(1), share(2)] });
  const race = mapOf(1, { pieces: [[0, 1, 1, 1]], fetching: [[0, 1, 5], [0, 2, 9]] }); // prettier-ignore
  assert.equal(glassText(item, race, null), "Network 1 and Network 2 race for the same piece. The first one wins."); // prettier-ignore
  const gone = { ...item, networks: [share(1), share(2, { status: "disconnected" })] };
  assert.equal(glassText(gone, race, null), "Network 2 is unplugged. The other networks go on."); // prettier-ignore
  const many = { ...item, networks: [share(1), ...[2, 3, 4].map((id) => share(id, { status: "disconnected" }))] }; // prettier-ignore
  assert.equal(glassText(many, race, null), "3 networks are unplugged. The other networks go on."); // prettier-ignore
  const all = { ...item, networks: [share(1, { status: "disconnected" })] };
  assert.equal(glassText(all, race, null), "Network 1 is unplugged.");
  assert.ok(glassText(item, new PieceMap(1200), null).startsWith("1,200 pieces. Each pane stands for about 3")); // prettier-ignore
  const some = mapOf(3, { pieces: [[0, 1, 3, 2], [1, 1, 1, 2]], fetching: [[1, 2, 5]] }); // prettier-ignore
  assert.equal(glassText(item, some, 2), "Network 2 brought 1 piece, and is fetching 1. They have a light edge."); // prettier-ignore
  // A file without parts, and two networks that could bring it.
  const whole = new PieceMap(0);
  assert.match(glassText({ ...item, done_bytes: 5 }, whole, null), /one go, so only one network/);
  assert.equal(glassText({ ...item, done_bytes: 0 }, whole, null), "");
  assert.equal(glassText(item, some, null), "");
});

test("one download keeps the window until it ends", () => {
  const first = download(1, { state: "queued" });
  const second = download(2);
  const both = { downloads: [first, second], completed: [] };
  const choice = choose(both, null);
  assert.deepEqual(choice, { id: 2, byUser: false, wasOver: false });
  // Another one starts, but the window does not jump.
  const now = { downloads: [download(1), second], completed: [] };
  assert.equal(choose(now, choice), choice);
  // A click wins, even for a paused one.
  const clicked = { id: 1, byUser: true, wasOver: false };
  const paused = { downloads: [download(1, { state: "paused" }), second], completed: [] };
  assert.equal(choose(paused, clicked), clicked);
  // Its end is shown, even if another one runs.
  const done = download(2, { state: "completed" });
  assert.equal(choose({ downloads: [], completed: [done] }, choice), choice);
  const last = { downloads: [download(1)], completed: [done] };
  assert.equal(choose(last, choice), choice);
  assert.ok(isLeavingSoon(done, choice, last.downloads));
  assert.deepEqual(choose(last, null), { id: 1, byUser: false, wasOver: false });
  // It was deleted.
  assert.equal(choose({ downloads: [], completed: [] }, choice), null);
});

test("only an end that came by itself leaves the window again", () => {
  const byItself = { id: 1, byUser: false, wasOver: false };
  const opened = { id: 1, byUser: true, wasOver: true };
  const done = download(1, { state: "completed" });
  assert.ok(isLeavingSoon(done, byItself, []));
  assert.ok(!isLeavingSoon(done, opened, [download(2)]));
  // A failure needs the user, so it only makes room for a download that runs.
  const failed = download(1, { state: "failed" });
  assert.ok(!isLeavingSoon(failed, byItself, [failed]));
  assert.ok(isLeavingSoon(failed, byItself, [failed, download(2)]));
  assert.ok(!isLeavingSoon(download(1), byItself, []));
});

test("only a finished file with a fingerprint has a picture", () => {
  const sha256 = "ab".repeat(32);
  const end = (fields: object) =>
    glassOf(download(1, { done_bytes: 1000, ...fields }), undefined, true).end;
  const done = { state: "completed", sha256 };
  assert.equal(end({ ...done, checksum_result: "matches" })?.kind, "verified");
  assert.equal(end({ ...done, checksum_result: "not_given" })?.kind, "plain");
  assert.equal(end({ ...done, sha256: null }), null);
  assert.deepEqual(end({ state: "failed", checksum_result: "wrong" }), { kind: "wrong" });
  assert.equal(end({ state: "failed" }), null);
  assert.equal(end({ state: "verifying", sha256 }), null);
});

test("the shares are whole numbers and 100 together", () => {
  assert.deepEqual(percentsOf([1, 1, 1]), [34, 33, 33]);
  assert.deepEqual(percentsOf([999, 1, 0]), [100, 0, 0]);
  assert.deepEqual(percentsOf([0, 0]), [0, 0]);
  assert.deepEqual(percentsOf([]), []);
});

test("automatic quality goes down after two slow periods, but not after a break", () => {
  const run = (keeper: QualityKeeper, from: number, seconds: number, rate: number) => {
    for (let i = 0; i <= seconds * rate; i += 1) {
      keeper.frame(from + i / rate);
    }
  };
  const keeper = new QualityKeeper(true, null);
  run(keeper, 0, 9, 60);
  assert.equal(keeper.name, "high");
  keeper.rest();
  run(keeper, 100, 2.2, 20);
  assert.equal(keeper.name, "high");
  run(keeper, 102.3, 2.2, 20);
  assert.equal(keeper.name, "medium");
  const fixed = new QualityKeeper(true, "high");
  run(fixed, 0, 9, 10);
  assert.equal(fixed.name, "high");
  assert.deepEqual([new QualityKeeper(false, null).name, new QualityKeeper(false, "x").most], ["low", 30]); // prettier-ignore
});

/** As in a real database: two old records that are only an interface name. */
function withOldRecords(pieces: number): Download {
  const old = { recognised: false, status: null, speed: 0, pieces } as const;
  const never = { number: null, color: null, pattern: null } as const;
  return download(2, {
    state: "paused",
    networks: [
      share(1, { ...old, ...never, label: "enp5s0f4u2" }),
      share(2, { ...old, ...never, label: "wlan0" }),
      share(7, { label: "Pixel 8", status: null, number: 2, color: 4, pattern: 0 }),
      share(9, { label: "Home Wi-Fi", status: null, number: 1, color: 1, pattern: 0 }),
    ],
  });
}
type Named = { id: number; number: number };
const places = (named: Named[]) => named.map(({ id, number }) => [id, number]);

test("a network that joined keeps its row, number and colour, whatever happens", () => {
  const looks: unknown[] = [];
  const away = network(7, { connected: false });
  for (const [status, isConnected] of [["downloading", true], ["disconnected", false], ["checking", true], ["downloading", true]] as const) { // prettier-ignore
    // The phone never finished a piece.
    const item = download(1, {
      networks: [share(7, { number: 1, color: 4, status }), share(3, { number: 2, color: 0 })],
    });
    const { named } = networksOf(item, mapOf(4, {}), [network(3), isConnected ? network(7) : away]); // prettier-ignore
    const glass = readGlass(item, mapOf(4, {}), true, named);
    looks.push(glass.networks.map(({ id, number, dye }) => [id, number, dye.main]));
    assert.equal(glass.networks[0]?.isUnplugged, status === "disconnected");
  }
  for (const look of looks) {
    assert.deepEqual(look, looks[0]);
  }
});

test("a paused download also knows what is unplugged", () => {
  const item = download(1, {
    state: "paused",
    networks: [share(1, { status: null }), share(2, { status: null })],
  });
  const statuses = (now: Download) =>
    networksOf(now, undefined, [network(1), network(2, { connected: false })]).named.map(
      ({ status }) => status,
    );
  assert.deepEqual(statuses(item), [null, "disconnected"]);
  // At the end it does not matter any more.
  assert.deepEqual(statuses({ ...item, state: "completed" }), [null, null]);
  // While the link is checked, the server has not looked at the networks yet.
  const gone = item.networks.map((one) => ({ ...one, status: "disconnected" }) as const);
  const checking = { ...item, state: "checking", networks: gone } as const;
  assert.deepEqual(statuses(checking), ["checking", "disconnected"]);
});

test("pieces of old records are one group, without a stream or a number", () => {
  const item = withOldRecords(6);
  const now = [network(7), network(9)];
  const before = networksOf(item, undefined, now);
  assert.deepEqual([places(before.named), before.earlierPieces], [[[9, 1], [7, 2]], 12]);
  // 2 is such a record, and for 0 nobody wrote anything down.
  const map = mapOf(10, { pieces: [[0, 3, 3, 2], [3, 2, 3, 0], [5, 1, 3, 7]] }); // prettier-ignore
  const { named, earlierPieces } = networksOf(item, map, now);
  assert.equal(earlierPieces, 5);
  const glass = readGlass(item, map, true, named);
  assert.deepEqual(places(glass.networks), [[9, 1], [7, 2]]);
  // Without old pieces there is no such line.
  assert.equal(networksOf(withOldRecords(0), undefined, now).earlierPieces, 0);
});

test("the words never say that an old record is unplugged", () => {
  const item = withOldRecords(6);
  item.state = "downloading";
  item.networks = item.networks.map((one) => ({
    ...one,
    status: one.id === 9 ? "downloading" : "disconnected",
  }));
  const { named } = networksOf(item, undefined, [network(9)]);
  assert.equal(readText(item, undefined, null, named), "Pixel 8 is unplugged. The other networks go on."); // prettier-ignore
});

test("after a restart the pieces of the first try do not count", () => {
  const found = networksOf(withOldRecords(6), mapOf(4, { pieces: [[0, 4, 0, null]] }), []);
  assert.deepEqual([places(found.named), found.earlierPieces], [[[9, 1], [7, 2]], 0]);
});

test("two hotspots with the same name are one row", () => {
  const item = download(1, {
    networks: [share(1, { status: "disconnected", speed: 0, pieces: 1 }), share(1, { speed: 700, pieces: 2 })], // prettier-ignore
  });
  const { named } = networksOf(item, undefined, [network(1)]);
  assert.deepEqual(
    named.map(({ number, status, speed, pieces }) => [number, status, speed, pieces]),
    [[1, "downloading", 700, 3]],
  );
});

test("every colour and pattern is another one, and grey means unknown", () => {
  const server = readFileSync("../src/downloader/store/models.py", "utf8");
  const colors = Number(/^COLORS = (\d+)$/m.exec(server)?.[1]);
  const looks = new Set<string>();
  for (let pattern = 0; pattern <= PATTERNS; pattern += 1) {
    for (let color = 0; color < colors; color += 1) {
      const dye = dyeOf(color, pattern);
      looks.add(`${dye.main} ${dye.pattern}`);
      assert.notEqual(dye.main, UNKNOWN_DYE.main);
    }
  }
  assert.equal(looks.size, colors * (PATTERNS + 1));
  // After the last pattern the first one comes again, and never plain glass.
  assert.equal(dyeOf(0, PATTERNS + 1).pattern, 1);
});
