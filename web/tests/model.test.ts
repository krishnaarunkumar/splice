import assert from "node:assert/strict";
import { test } from "node:test";

import { LiveModel } from "../src/api/model.ts";
import { download, network, snapshot } from "./fakes.ts";

test("changes replace only the fields that are there", () => {
  const model = new LiveModel();
  assert.ok(!model.state.known);
  model.receive(snapshot(7, [download(1), download(2)]));
  const before = model.state;
  assert.ok(before.known);
  assert.ok(
    model.receive({
      type: "changes",
      seq: 8,
      downloads: [{ id: 1, done_bytes: 500 }],
    }),
  );
  assert.equal(model.state.downloads[0]?.done_bytes, 500);
  assert.equal(model.state.downloads[0]?.name, "file1.iso");
  // React compares them, so a change must be a new object and the rest the old one.
  assert.equal(before.downloads[0]?.done_bytes, 0);
  assert.equal(model.state.downloads[1], before.downloads[1]);
  assert.equal(model.state.networks, before.networks);
});

test("a missing message is noticed", () => {
  const model = new LiveModel();
  assert.ok(!model.receive({ type: "changes", seq: 1 }));
  model.receive(snapshot(1, [download(1)]));
  const change = { type: "changes", downloads: [{ id: 1, done_bytes: 9 }] } as const;
  assert.ok(!model.receive({ ...change, seq: 3, downloads: [...change.downloads] }));
  assert.equal(model.state.downloads[0]?.done_bytes, 0);
});

test("a new download comes and a completed one stays visible", () => {
  const model = new LiveModel();
  model.receive(snapshot(1, [download(1)]));
  model.receive({
    type: "changes",
    seq: 2,
    downloads: [{ id: 1, state: "completed" }, download(2)],
    gone: [1],
  });
  assert.deepEqual(
    model.state.downloads.map((item) => item.id),
    [2],
  );
  assert.deepEqual(
    model.state.completed.map((item) => [item.id, item.state]),
    [[1, "completed"]],
  );
  // Its panes are still shown for a moment.
  assert.ok(model.maps.has(1));
});

test("a cancelled or removed download disappears", () => {
  const model = new LiveModel();
  model.receive(snapshot(1, [download(1), download(2)]));
  model.receive({
    type: "changes",
    seq: 2,
    downloads: [{ id: 1, state: "cancelled" }],
    gone: [1, 2],
  });
  assert.deepEqual(model.state.downloads, []);
  assert.deepEqual(model.state.completed, []);
  assert.equal(model.maps.size, 0);
});

test("a snapshot forgets what was there before", () => {
  const model = new LiveModel();
  model.receive(snapshot(1, [download(1), download(2)]));
  model.receive(snapshot(9, [download(2, { done_bytes: 700 })], [network(5)]));
  assert.deepEqual(
    model.state.downloads.map((item) => [item.id, item.done_bytes]),
    [[2, 700]],
  );
  assert.equal(model.state.networks[0]?.id, 5);
  assert.deepEqual([...model.maps.keys()], [2]);
});

test("the piece map takes runs, and a new piece count forgets it", () => {
  const model = new LiveModel();
  const first = download(1, { pieces: [[0, 2, 3, 5], [2, 2, 0, null]] });
  model.receive(snapshot(1, [first]));
  const map = model.maps.get(1);
  assert.deepEqual([...(map?.states ?? [])], [3, 3, 0, 0]);
  const fetching: [number, number, number][] = [[2, 7, 100]];
  model.receive({
    type: "changes",
    seq: 2,
    downloads: [{ id: 1, pieces: [[2, 1, 1, 7]], fetching }],
  });
  assert.deepEqual([...(map?.states ?? [])], [3, 3, 1, 0]);
  assert.deepEqual([...(map?.networks ?? [])], [5, 5, 7, 0]);
  assert.deepEqual(map?.fetching, fetching);
  model.receive({
    type: "changes",
    seq: 3,
    downloads: [{ id: 1, piece_count: 2, piece_size: 500, pieces: [[0, 2, 0, null]] }],
  });
  assert.deepEqual([...(model.maps.get(1)?.states ?? [])], [0, 0]);
  assert.equal(model.maps.get(1)?.pieceSize, 500);
});
