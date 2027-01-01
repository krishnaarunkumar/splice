/** The few parts of Node that the tests use, so that no package is needed for them. */
declare module "node:test" {
  export function test(name: string, run: () => void | Promise<void>): void;
}
declare module "node:assert/strict" {
  const assert: {
    equal(found: unknown, expected: unknown, message?: string): void;
    deepEqual(found: unknown, expected: unknown, message?: string): void;
    notEqual(found: unknown, expected: unknown, message?: string): void;
    ok(found: unknown, message?: string): void;
    match(found: string, expected: RegExp, message?: string): void;
  };
  export default assert;
}
declare module "node:fs" {
  export function readFileSync(path: string, encoding: "utf8"): string;
}
