/** Reads a pasted checksum, so that a mistake is seen before anything is downloaded. */

/** The same ones as CHECKSUM_LENGTHS in engine/storage.py. */
const KINDS = [
  { id: "sha256", name: "SHA-256", length: 64 },
  { id: "sha512", name: "SHA-512", length: 128 },
  { id: "sha1", name: "SHA-1", length: 40 },
  { id: "md5", name: "MD5", length: 32 },
] as const;

export type ChecksumReading =
  /** As the server wants it, such as "sha256:ab12…". null: none was given. */
  | { value: string | null; problem: null }
  | { value: null; problem: string };

/** With or without its name in front. Every length belongs to only one of them. */
export function readChecksum(text: string): ChecksumReading {
  const given = text.trim().toLowerCase();
  if (given === "") {
    return { value: null, problem: null };
  }
  if (given.includes("://")) {
    return wrong("This is a link, not a checksum. Open it and copy the code from there.");
  }
  const colon = given.lastIndexOf(":");
  const digits = given.slice(colon + 1).trim();
  const prefix = given.slice(0, Math.max(colon, 0)).trim();
  const named = KINDS.find(({ id }) => id === prefix.replaceAll("-", ""));
  if (colon >= 0 && !named) {
    return wrong("Before the colon, write SHA-256, SHA-512, SHA-1 or MD5.");
  }
  if (!/^[0-9a-f]*$/.test(digits)) {
    return wrong(
      "A checksum has only the digits 0 to 9 and the letters a to f. Copy it without the file name.",
    );
  }
  const kind = named ?? KINDS.find(({ length }) => length === digits.length);
  if (kind?.length !== digits.length) {
    const rule = named
      ? `${named.name} has ${named.length} characters.`
      : `${KINDS.map(({ name, length }) => `${name} has ${length}`).join(", ")} characters.`;
    return wrong(`This checksum has ${digits.length} characters. ${rule}`);
  }
  return { value: `${kind.id}:${digits}`, problem: null };
}

function wrong(problem: string): ChecksumReading {
  return { value: null, problem };
}
