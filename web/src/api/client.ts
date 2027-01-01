import type { ApiErrorFields } from "./types.ts";

/** The server answered, and said no. Its texts are written for the user. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly action: string | null;

  constructor(status: number, fields: ApiErrorFields) {
    super(fields.message);
    this.name = "ApiError";
    this.status = status;
    this.code = fields.code;
    this.action = fields.action;
  }
}

/** Nobody answered. Splice is stopped, or it is just starting. */
export class UnreachableError extends Error {
  constructor() {
    super("Splice does not answer.");
    this.name = "UnreachableError";
  }
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

/** Gives the JSON of the reply, or undefined if it has none. */
export async function ask<T>(
  method: Method,
  path: string,
  body?: unknown,
): Promise<T> {
  let reply: Response;
  try {
    reply = await fetch(path, {
      method,
      ...(body !== undefined && {
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    });
  } catch {
    throw new UnreachableError();
  }
  if (reply.status === 204) {
    return undefined as T;
  }
  const isJson = reply.headers.get("Content-Type")?.startsWith("application/json");
  if (!isJson) {
    // Not from Splice. With `make dev`, Vite says this if Splice is not running.
    throw new UnreachableError();
  }
  const found: unknown = await reply.json();
  if (!reply.ok) {
    throw new ApiError(reply.status, (found as { error: ApiErrorFields }).error);
  }
  return found as T;
}
