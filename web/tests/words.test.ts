import assert from "node:assert/strict";
import { test } from "node:test";

import {
  amountText,
  asSentence,
  busyFirst,
  isBusy,
  leftText,
  needsUser,
  percentOf,
  readPercent,
  shortName,
  sizeText,
  speedText,
  stateText,
  verdictOf,
} from "../src/words.ts";
import type { DownloadState } from "../src/api/types.ts";
import { download } from "./fakes.ts";

test("sizes", () => {
  const sizes = [0, 1, 1023, 1024, 152 * 1024 ** 2, 1024 ** 2 - 1, 1.44 * 1024 ** 3];
  assert.deepEqual(sizes.map(sizeText), [
    "0 bytes",
    "1 byte",
    "1023 bytes",
    "1.0 KB",
    "152 MB",
    "1.0 MB",
    "1.4 GB",
  ]);
});

test("100% only when everything arrived", () => {
  assert.equal(percentOf(999, 1000), 99);
  assert.equal(percentOf(1000, 1000), 100);
  assert.equal(percentOf(5, null), null);
});

test("a long name keeps its ending", () => {
  assert.equal(shortName("short.iso", 20), "short.iso");
  const short = shortName("blender-5.0.0-linux-and-more-x64.tar.xz", 24);
  assert.equal(short, "blender-5.0.0...4.tar.xz");
  assert.equal(short.length, 24);
});

test("nothing is called safe if nothing is there", () => {
  const paused = download(1, { state: "paused" });
  assert.equal(stateText(paused, true), "Paused.");
  const some = { ...paused, done_bytes: 512, total_bytes: 1024 };
  assert.equal(stateText(some, true), "Paused. 512 bytes of 1.0 KB are safe.");
});

test("a reason becomes a sentence", () => {
  assert.equal(asSentence("open a browser"), "Open a browser.");
  assert.equal(asSentence("Done."), "Done.");
});

test("the window is empty only if nothing will go on by itself", () => {
  const busy = (...states: DownloadState[]) =>
    isBusy(states.map((state, i) => download(i, { state })));
  assert.ok(!busy());
  assert.ok(!busy("paused", "failed", "completed", "cancelled"));
  for (const state of ["queued", "checking", "waiting_for_network", "verifying"]) {
    assert.ok(busy("paused", state as DownloadState), state);
  }
});

test("an old speed is not shown", () => {
  const running = download(1, { done_bytes: 512, total_bytes: 1024, speed: 12 * 1024 ** 2 });
  assert.equal(stateText(running, true), "512 bytes of 1.0 KB, 12 MB/s");
  assert.equal(stateText(running, false), "512 bytes of 1.0 KB");
});

test("only a checksum that matches is called verified", () => {
  const done = download(1, { state: "completed", done_bytes: 1024 });
  const text = (fields: object) => stateText({ ...done, ...fields }, true);
  assert.equal(
    text({ checksum: "sha512:ab", checksum_result: "matches" }),
    "SHA-512 matches. Verified. 1.0 KB.",
  );
  for (const [id, name] of [["md5", "MD5"], ["sha1", "SHA-1"]]) {
    const weak = { checksum: `${id}:ab`, checksum_result: "matches" };
    assert.equal(text(weak), `Matches the ${name} checksum. 1.0 KB.`);
    const verdict = verdictOf({ ...done, ...weak } as typeof done);
    assert.equal(verdict?.kind, "matches");
    assert.equal(verdict?.title, `Matches the ${name} checksum`);
    assert.ok(!/verified/i.test(verdict?.text ?? ""));
  }
  const plain = text({ checksum_result: "not_given" });
  assert.equal(
    plain,
    "Complete. No checksum was given, so it could not be compared with the original. 1.0 KB.",
  );
  assert.ok(!/verified/i.test(plain));
  assert.equal(text({}), "Complete. 1.0 KB.");
});

test("reading without a checksum is not called comparing", () => {
  const reading = download(1, {
    state: "verifying",
    done_bytes: 1000,
    verified_bytes: 420,
  });
  assert.equal(stateText(reading, true), "Reading the file for its fingerprint: 42%");
  assert.equal(
    stateText({ ...reading, checksum: "sha256:ab" }, true),
    "Comparing with your SHA-256 checksum: 42%",
  );
});

test("amounts share their unit, and speeds are at least in KB", () => {
  const MB = 1024 ** 2;
  const some = download(1, { done_bytes: 92 * MB, total_bytes: 378 * MB });
  assert.equal(amountText(some), "92 of 378 MB");
  assert.equal(amountText({ ...some, total_bytes: 3000 * MB }), "92 MB of 2.9 GB");
  assert.equal(amountText({ ...some, total_bytes: null }), "92 MB so far");
  assert.deepEqual([0, 512, 2 * MB].map(speedText), ["0.0 KB/s", "0.5 KB/s", "2.0 MB/s"]);
});

test("the time left is only said if there is a speed", () => {
  const some = download(1, { done_bytes: 0, total_bytes: 900_000, speed: 20_000 });
  const left = (speed: number | null) => leftText({ ...some, speed });
  assert.equal(left(20_000), "about 45 s left");
  assert.equal(left(2000), "about 8 min left");
  const large = { ...some, total_bytes: 4_000_000_000 };
  assert.equal(leftText({ ...large, speed: 100_000 }), "about 11 hours left");
  assert.equal(leftText({ ...large, speed: 10_000 }), "about 5 days left");
  // Almost nothing arrives, so nobody knows it.
  assert.deepEqual([left(1000), left(0), left(null)], ["", "", ""]);
});

test("files that run stand above those that are over", () => {
  const states = ["failed", "paused", "downloading", "completed", "queued"];
  const files = states.map((state, i) => download(i, { state } as object));
  assert.deepEqual(busyFirst(files).map(({ id }) => id), [2, 4, 0, 1, 3]);
});

test("the verdict is only there at the end", () => {
  const verdict = (fields: object) => verdictOf(download(1, fields));
  const good = { state: "completed", checksum: "sha256:ab", checksum_result: "matches" };
  assert.deepEqual(verdict(good), { kind: "verified", title: "SHA-256 matches", text: "Verified." }); // prettier-ignore
  assert.equal(verdict({ state: "completed", checksum_result: "not_given" })?.kind, "plain");
  assert.equal(verdict({ state: "failed", checksum_result: "wrong" })?.kind, "wrong");
  assert.equal(verdict({ state: "failed" }), null);
  assert.equal(verdict({ state: "verifying" }), null);
});

test("without numbers from a terminal, no percentage is made up", () => {
  const reading = download(1, { state: "verifying", done_bytes: 1000 });
  assert.equal(readPercent(reading), null);
  assert.equal(stateText(reading, true), "Reading the file for its fingerprint.");
});

test("a pause that needs a decision says why", () => {
  const error = { code: "cannot_continue", message: "It is not there.", action: "Start again." }; // prettier-ignore
  const paused = download(1, { state: "paused", done_bytes: 5 });
  assert.ok(!needsUser(paused));
  assert.ok(needsUser({ ...paused, error }));
  assert.equal(stateText({ ...paused, error }, true), "It is not there.");
});
