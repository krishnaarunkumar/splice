import assert from "node:assert/strict";
import { test } from "node:test";

import { ApiError, ask, UnreachableError } from "../src/api/client.ts";

async function asking(answer: () => Response): Promise<any> {
  const real = globalThis.fetch;
  globalThis.fetch = async () => answer();
  try {
    return await ask("GET", "/api/settings").catch((error: unknown) => error);
  } finally {
    globalThis.fetch = real;
  }
}

test("gives the JSON, or the texts of the error", async () => {
  assert.deepEqual(await asking(() => Response.json({ connections: 2 })), {
    connections: 2,
  });
  assert.equal(await asking(() => new Response(null, { status: 204 })), undefined);
  const fields = { code: "not_logged_in", message: "No.", action: "Log in." };
  const error = await asking(() => Response.json({ error: fields }, { status: 401 }));
  assert.ok(error instanceof ApiError);
  assert.deepEqual([error.status, error.message, error.action], [401, "No.", "Log in."]);
});

test("no answer, or one that is not from Splice, is unreachable", async () => {
  const broken = await asking(() => {
    throw new TypeError("fetch failed");
  });
  assert.ok(broken instanceof UnreachableError);
  // What Vite answers if only `make dev` runs.
  const vite = await asking(() => new Response("", { status: 502 }));
  assert.ok(vite instanceof UnreachableError);
});
