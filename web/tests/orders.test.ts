import assert from "node:assert/strict";
import { test } from "node:test";

import { ApiError, UnreachableError } from "../src/api/client.ts";
import {
  goOnKind,
  mainAction,
  Orders,
  type OrderSurroundings,
} from "../src/api/orders.ts";
import type { DownloadState } from "../src/api/types.ts";
import { download, settled } from "./fakes.ts";

type Answer = { kept_file?: string | null } | Error;

/** A server that answers only when the test says so. */
class FakeServer implements OrderSurroundings {
  readonly sent: unknown[] = [];
  state: DownloadState | undefined = "downloading";
  private reply: (answer: Answer) => void = () => {};
  private timer: () => void = () => {};

  send(...order: unknown[]): Promise<{ kept_file?: string | null }> {
    this.sent.push(order);
    return new Promise((resolve, reject) => {
      this.reply = (answer) =>
        answer instanceof Error ? reject(answer) : resolve(answer);
    });
  }
  stateOf(): DownloadState | undefined {
    return this.state;
  }
  later(_: number, action: () => void): void {
    this.timer = action;
  }
  async answer(answer: Answer): Promise<void> {
    this.reply(answer);
    await settled();
  }
  pass(): void {
    this.timer();
  }
}

test("a click is seen at once, and a second one does nothing", async () => {
  const server = new FakeServer();
  const orders = new Orders(server);
  void orders.give(1, "pause");
  assert.equal(orders.getState().running.get(1), "pause");
  void orders.give(1, "pause");
  void orders.give(1, "cancel");
  assert.deepEqual(server.sent, [[1, "pause", {}]]);
  // The answer alone is not enough, or the old button would come back for a moment.
  await server.answer({});
  assert.equal(orders.getState().running.get(1), "pause");
  server.state = "paused";
  orders.look();
  assert.equal(orders.getState().running.size, 0);
});

test("the new state can come before the answer", async () => {
  const server = new FakeServer();
  const orders = new Orders(server);
  void orders.give(1, "pause");
  server.state = "paused";
  orders.look();
  assert.equal(orders.getState().running.get(1), "pause");
  await server.answer({});
  assert.equal(orders.getState().running.size, 0);
});

test("a button is never locked for ever", async () => {
  const server = new FakeServer();
  server.state = "failed";
  const orders = new Orders(server);
  void orders.give(1, "retry");
  await server.answer({});
  assert.equal(orders.getState().running.size, 1);
  server.pass(); // it failed again before the page saw it
  assert.equal(orders.getState().running.size, 0);
});

test("a refusal is shown with its next step until the next click", async () => {
  const server = new FakeServer();
  const orders = new Orders(server);
  void orders.give(1, "pause");
  const fields = { code: "in_use", message: "In use.", action: "Pause it there." };
  await server.answer(new ApiError(409, fields));
  const problem = { message: "In use.", action: "Pause it there." };
  assert.deepEqual(orders.getState().problems.get(1), problem);
  assert.equal(orders.getState().running.size, 0);
  void orders.give(1, "pause");
  assert.equal(orders.getState().problems.size, 0);
  await server.answer(new UnreachableError());
  assert.equal(orders.getState().problems.get(1)?.message, "Splice does not answer.");
});

test("a file that was not deleted is named", async () => {
  const server = new FakeServer();
  const orders = new Orders(server);
  void orders.give(1, "cancel");
  await server.answer({ kept_file: "/files/a.iso.part" });
  assert.deepEqual(orders.getState().kept, ["/files/a.iso.part"]);
  orders.forgetKept();
  assert.deepEqual(orders.getState().kept, []);
});

test("every state has its button", () => {
  const main = (state: DownloadState) => mainAction(download(1, { state }));
  const running = ["queued", "checking", "downloading", "waiting_for_network", "verifying"]; // prettier-ignore
  for (const state of running) {
    assert.equal(main(state as DownloadState), "pause", state);
  }
  assert.equal(main("paused"), "resume");
  assert.equal(main("failed"), "retry");
  assert.equal(main("completed"), null);
  assert.equal(main("cancelled"), null);
});

test("a retry that deletes something asks first", () => {
  const kind = (code: string) =>
    goOnKind(download(1, { error: { code, message: "", action: null } }));
  assert.equal(kind("download_failed"), "plain");
  for (const code of ["wrong_checksum", "file_changed", "cannot_continue"]) {
    assert.equal(kind(code), "from zero", code);
  }
  assert.equal(kind("part_may_be_another"), "maybe another");
});
