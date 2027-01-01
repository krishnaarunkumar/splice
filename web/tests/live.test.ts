import assert from "node:assert/strict";
import { test } from "node:test";

import { LiveConnection } from "../src/api/live.ts";
import { download, FakeAround, network, settled, snapshot } from "./fakes.ts";

function connected() {
  const around = new FakeAround();
  const live = new LiveConnection(around);
  live.connect();
  around.last.say(snapshot(1, [download(1), download(2)]));
  return { around, live, kind: () => live.getState().connection.kind };
}

test("connecting, then live with the first message", () => {
  const around = new FakeAround();
  const live = new LiveConnection(around);
  let told = 0;
  live.subscribe(() => (told += 1));
  live.connect();
  assert.equal(live.getState().connection.kind, "connecting");
  around.last.say(snapshot(1, [download(1)]));
  assert.equal(live.getState().connection.kind, "live");
  assert.equal(live.getState().downloads.length, 1);
  assert.equal(told, 1);
  assert.deepEqual(around.waits, []);
});

test("after a broken connection the page has the new data", () => {
  const { around, live, kind } = connected();
  around.last.end(1006);
  assert.equal(kind(), "lost");
  // The old data stays, and the page says that it is old.
  assert.equal(live.getState().downloads.length, 2);
  around.pass();
  assert.equal(around.sockets.length, 2);
  const now = [download(1, { done_bytes: 900 }), download(3)];
  // The server began to count again, because it was started again.
  around.last.say(snapshot(0, now, [network(9)]));
  assert.equal(kind(), "live");
  assert.deepEqual(
    live.getState().downloads.map((item) => [item.id, item.done_bytes]),
    [
      [1, 900],
      [3, 0],
    ],
  );
  assert.equal(live.getState().networks[0]?.id, 9);
});

test("what was completed meanwhile is shown, what was removed is not", async () => {
  const { around, live } = connected();
  around.found.set(1, download(1, { state: "completed" }));
  around.last.end(1006);
  around.pass();
  around.last.say(snapshot(1));
  await settled();
  assert.deepEqual(around.asked, [1, 2]);
  assert.deepEqual(live.getState().downloads, []);
  assert.deepEqual(
    live.getState().completed.map((item) => item.id),
    [1],
  );
});

test("a question that got no answer is asked again", async () => {
  const { around, live } = connected();
  around.found.set(1, new Error("broke again"));
  around.last.end(1006);
  around.pass();
  around.last.say(snapshot(1));
  await settled();
  around.found.set(1, download(1, { state: "completed" }));
  around.last.end(1006);
  around.pass();
  around.last.say(snapshot(1));
  await settled();
  assert.equal(live.getState().completed[0]?.id, 1);
});

test("it waits longer after each failure, and never gives up", async () => {
  const { around, kind } = connected();
  around.loggedIn = null;
  around.last.end(1006);
  const waits: number[] = [];
  for (let turn = 0; turn < 6; turn += 1) {
    waits.push(...around.waits);
    around.pass();
    around.last.end(1006);
    await settled();
  }
  assert.deepEqual(waits, [500, 1000, 2000, 4000, 5000, 5000]);
  assert.equal(kind(), "lost");
  around.pass();
  around.last.say(snapshot(1));
  assert.equal(kind(), "live");
  around.last.end(1006);
  assert.deepEqual(around.waits, [500]);
});

test("a stopped server is not called a broken connection", async () => {
  const { around, kind } = connected();
  around.loggedIn = null;
  around.last.end(1001);
  assert.equal(kind(), "stopped");
  around.pass();
  around.last.end(1006);
  await settled();
  assert.equal(kind(), "stopped");
  around.pass();
  around.last.say(snapshot(1));
  assert.equal(kind(), "live");
});

test("a logout removes everything from the page and stops trying", async () => {
  const { around, live, kind } = connected();
  around.last.end(4401);
  assert.equal(kind(), "logged_out");
  assert.ok(!live.getState().known);
  assert.deepEqual(live.getState().downloads, []);
  assert.deepEqual(around.waits, []);
  around.loggedIn = false;
  assert.equal(await live.checkLogin(), false);
  assert.equal(around.sockets.length, 1);
  // The user opened the login link in another tab and comes back.
  around.loggedIn = true;
  live.wake();
  await settled();
  assert.equal(around.sockets.length, 2);
  around.last.say(snapshot(1));
  assert.equal(kind(), "live");
});

test("logged out while the connection was broken", async () => {
  const { around, kind } = connected();
  around.last.end(1006);
  around.loggedIn = false;
  around.pass();
  around.last.end(1006);
  await settled();
  assert.equal(kind(), "logged_out");
  assert.deepEqual(around.waits, []);
});

test("an answer that comes after a logout is not shown", async () => {
  const { around, live } = connected();
  around.found.set(1, download(1, { state: "completed" }));
  around.last.end(1006);
  around.pass();
  around.last.say(snapshot(1));
  around.last.end(4401);
  await settled();
  assert.deepEqual(live.getState().completed, []);
});

test("a missing message leads to a new connection", () => {
  const { around, kind } = connected();
  const old = around.last;
  old.say({ type: "changes", seq: 5 });
  assert.ok(old.isClosed);
  assert.equal(around.sockets.length, 2);
  assert.equal(kind(), "live");
});

test("a server that accepts but says nothing is left", async () => {
  const around = new FakeAround();
  const live = new LiveConnection(around);
  live.connect();
  const silent = around.last;
  around.pass();
  await settled();
  assert.ok(silent.isClosed);
  assert.equal(live.getState().connection.kind, "lost");
  assert.deepEqual(around.waits, [500]);
});

test("looking at the page tries at once, but only one time", () => {
  const { around, live } = connected();
  live.wake();
  assert.equal(around.sockets.length, 1);
  around.last.end(1006);
  live.wake();
  live.wake();
  assert.equal(around.sockets.length, 2);
});

test("logging out forgets everything at once, and does not connect again", async () => {
  const { around, live, kind } = connected();
  const socket = around.last;
  assert.equal(await live.logOutHere(), true);
  assert.equal(kind(), "logged_out");
  assert.ok(socket.isClosed);
  assert.deepEqual([live.getState().downloads, around.waits], [[], []]);
  // Another tab may have been quicker. The result is the same.
  const other = connected();
  other.around.loggedIn = false;
  assert.equal(await other.live.logOutHere(), true);
  assert.equal(other.kind(), "logged_out");
});

test("without an answer nobody is told that they are logged out", async () => {
  const { around, live, kind } = connected();
  around.last.end(1006);
  around.loggedIn = null;
  assert.equal(await live.logOutHere(), false);
  assert.equal(kind(), "lost");
  // It still tries to connect.
  assert.equal(around.waits.length, 1);
  assert.equal(live.getState().downloads.length, 2);
});
