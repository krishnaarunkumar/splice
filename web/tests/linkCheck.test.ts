import assert from "node:assert/strict";
import { test } from "node:test";

import { ApiError, UnreachableError } from "../src/api/client.ts";
import { LinkCheck, type LinkSurroundings } from "../src/api/linkCheck.ts";
import type { LinkReport, NetworkCheck } from "../src/api/types.ts";
import { readChecksum } from "../src/checksum.ts";
import { canStart, checkText, fileText, reportTitle } from "../src/linkWords.ts";
import { screenOf } from "../src/screen.ts";
import { settled } from "./fakes.ts";

const LINK = "https://host/a.iso";

function report(fields: Partial<LinkReport> = {}): LinkReport {
  return {
    result: "ready_multi",
    explanation: "It works.",
    next_step: "Download it.",
    reason: null,
    warnings: [],
    file: { name: "a.iso", size: 2048, content_type: null, last_modified: null },
    networks: [],
    ...fields,
  };
}

/** A server that answers only when the test says so. */
class FakeServer implements LinkSurroundings {
  readonly checked: string[] = [];
  readonly created: unknown[] = [];
  private readonly replies: ((answer: unknown) => void)[] = [];

  watch = "";

  check(url: string, watch: string): Promise<LinkReport> {
    this.watch = watch;
    this.checked.push(url);
    return this.wait<LinkReport>();
  }
  create(url: string, checksum: string | null): Promise<{ id: number }> {
    this.created.push([url, checksum]);
    return this.wait<{ id: number }>();
  }
  /** Answers the oldest request. */
  async answer(answer: unknown): Promise<void> {
    this.replies.shift()?.(answer);
    await settled();
  }
  private wait<T>(): Promise<T> {
    return new Promise((resolve, reject) => {
      this.replies.push((answer) =>
        answer instanceof Error ? reject(answer) : resolve(answer as T),
      );
    });
  }
}

function pasted(link = LINK) {
  const server = new FakeServer();
  const page = new LinkCheck(server);
  page.setLink(link);
  return { server, page };
}

async function ready(checksum = "") {
  const { server, page } = pasted();
  page.setChecksum(checksum);
  void page.check();
  await server.answer(report());
  return { server, page };
}

test("spaces and lines around the link are ignored, also for the download", async () => {
  const { server, page } = pasted(`\n  ${LINK} \r\n`);
  void page.check();
  void page.check(); // a second click
  assert.ok(page.getState().isChecking);
  await server.answer(report());
  assert.equal(page.getState().isChecking, false);
  void page.start();
  void page.start();
  assert.deepEqual(server.checked, [LINK]);
  assert.deepEqual(server.created, [[LINK, null]]);
});

test("a mistake in a field is shown there, and nothing is asked", () => {
  for (const [link, words] of [
    ["  ", /Paste a link/],
    [`${LINK}\n${LINK}`, /one link at a time/],
    [`${LINK}${"x".repeat(8000)}`, /too long/],
  ] as const) {
    const { server, page } = pasted(link);
    void page.check();
    assert.match(page.getState().linkProblem ?? "", words);
    assert.deepEqual(server.checked, []);
  }
  const { server, page } = pasted();
  page.setChecksum("abc");
  void page.check();
  assert.match(page.getState().checksumProblem ?? "", /has 3 characters/);
  assert.deepEqual(server.checked, []);
  page.setChecksum("");
  assert.equal(page.getState().checksumProblem, null);
});

test("what the server calls no web address stands below the field", async () => {
  const { server, page } = pasted("example.com/a.iso");
  void page.check();
  const words = { explanation: "No address.", next_step: "Give a full link." };
  await server.answer(report({ result: "invalid_url", file: null, ...words }));
  assert.equal(page.getState().linkProblem, "No address. Give a full link.");
  assert.equal(page.getState().report, null);
});

test("a result never stands beside another link", async () => {
  const { server, page } = await ready();
  page.setLink(`${LINK}2`);
  assert.equal(page.getState().report, null);
  await page.start();
  assert.deepEqual(server.created, []);
  // Changed while it is checked: the first answer is for the old link.
  void page.check();
  page.setLink(`${LINK}3`);
  void page.check();
  await server.answer(report({ explanation: "old" }));
  assert.equal(page.getState().report, null);
  assert.ok(page.getState().isChecking);
  await server.answer(report({ explanation: "new" }));
  assert.equal(page.getState().report?.explanation, "new");
});

test("a link that does not work cannot be started", async () => {
  const { server, page } = pasted();
  void page.check();
  await server.answer(report({ result: "web_page", file: null }));
  await page.start();
  assert.deepEqual(server.created, []);
});

test("the checksum can be added after the check, and keeps the result", async () => {
  const { server, page } = await ready();
  page.setChecksum("xyz");
  void page.start();
  assert.match(page.getState().checksumProblem ?? "", /letters a to f/);
  assert.ok(page.getState().report);
  page.setChecksum("A".repeat(32));
  void page.start();
  assert.deepEqual(server.created, [[LINK, `md5:${"a".repeat(32)}`]]);
});

test("the button is locked until the window is open", async () => {
  const { server, page } = await ready();
  void page.start();
  page.setLink("https://host/other");
  await server.answer({ id: 7 });
  const { started, isStarting, link } = page.getState();
  assert.deepEqual([started, isStarting, link], [7, true, LINK]);
  page.forget();
  assert.deepEqual([page.getState().started, page.getState().link], [null, ""]);
});

test("a refusal and a silent server are explained", async () => {
  const { server, page } = await ready();
  void page.start();
  const fields = { code: "stopping", message: "Splice is stopping.", action: null };
  await server.answer(new ApiError(503, fields));
  assert.equal(page.getState().problem?.message, "Splice is stopping.");
  assert.equal(page.getState().isStarting, false);
  void page.start();
  await server.answer(new UnreachableError());
  assert.match(page.getState().problem?.action ?? "", /may have been started/);
  void page.check();
  await server.answer(new UnreachableError());
  assert.match(page.getState().problem?.action ?? "", /Check the link again/);
});

test("after a logout a late answer changes nothing", async () => {
  const { server, page } = pasted();
  void page.check();
  page.forget();
  await server.answer(report());
  assert.equal(page.getState().report, null);
});

test("a checksum is understood with and without its name", () => {
  const digits = (length: number) => "aB".repeat(length / 2);
  for (const [text, value] of [
    ["", null],
    [` ${digits(64)}\n`, `sha256:${digits(64).toLowerCase()}`],
    [digits(128), `sha512:${digits(128).toLowerCase()}`],
    [digits(40), `sha1:${digits(40).toLowerCase()}`],
    [`SHA-256: ${digits(64)}`, `sha256:${digits(64).toLowerCase()}`],
    [`md5:${digits(32)}`, `md5:${digits(32).toLowerCase()}`],
  ] as const) {
    assert.deepEqual(readChecksum(text), { value, problem: null });
  }
  for (const [text, words] of [
    [digits(62), /has 62 characters\. SHA-256 has 64, SHA-512 has 128/],
    [`sha256:${digits(40)}`, /has 40 characters\. SHA-256 has 64 characters/],
    ["sha256:", /has 0 characters/],
    ["https://host/a.iso.sha256", /This is a link/],
    [`crc32:${digits(8)}`, /Before the colon/],
    [`:${digits(64)}`, /Before the colon/],
    [`${digits(64)}  a.iso`, /without the file name/],
  ] as const) {
    const { value, problem } = readChecksum(text);
    assert.equal(value, null);
    assert.match(problem ?? "", words);
  }
});

test("every result has a title, and only two can be downloaded", () => {
  const results = ["ready_multi", "single_network", "web_page", "access_denied", "link_expired_or_missing", "unreachable", "invalid_url"] as const; // prettier-ignore
  const titles = results.map((result) => reportTitle(report({ result })));
  assert.equal(new Set(titles).size, results.length);
  assert.deepEqual(
    results.filter((result) => canStart(report({ result }))),
    ["ready_multi", "single_network"],
  );
  assert.equal(reportTitle(report({ result: "unreachable" })), "No network");
});

test("a network says what it found in simple words", () => {
  const check: NetworkCheck = {
    name: "wlan0",
    label: "Home",
    type: "Wi-Fi",
    message: "No answer in time",
    usable: false,
    ranges: false,
    tries: 3,
    size: null,
  };
  assert.equal(checkText(check), "No answer in time. Tried 3 times.");
  assert.equal(checkText({ ...check, tries: 1 }), "No answer in time.");
  const works = { ...check, usable: true, ranges: true, message: "Ranges work" };
  assert.equal(checkText(works), "Can download parts of the file.");
});

test("the details leave out what the server did not say", () => {
  const file = { name: "a", size: null, content_type: null, last_modified: "nonsense" };
  assert.equal(fileText(file), "Size unknown");
  const last_modified = "Fri, 01 Jan 2027 12:00:00 GMT";
  const known = { name: "a", size: 2048, content_type: "text/plain", last_modified };
  assert.equal(fileText(known), "2.0 KB, text/plain, last changed 1 January 2027");
});

test("an answer counts as soon as it comes, but only for this check", async () => {
  const { server, page } = pasted();
  void page.check();
  const network = { name: "net1", usable: true } as NetworkCheck;
  page.hear({ type: "link_answer", watch: "another page", network });
  assert.deepEqual(page.getState().answers, []);
  page.hear({ type: "link_answer", watch: server.watch, network });
  assert.deepEqual(page.getState().answers, [network]);
  await server.answer(report({ networks: [network] }));
  // It can also come late. The report has it already.
  page.hear({ type: "link_answer", watch: server.watch, network });
  assert.deepEqual(page.getState().answers, [network]);
  void page.check();
  assert.deepEqual(page.getState().answers, []);
});

test("the address says which screen is open", () => {
  assert.equal(screenOf("#link-checker"), "link-checker");
  for (const hash of ["", "#downloads", "#nothing"]) {
    assert.equal(screenOf(hash), "downloads");
  }
});
