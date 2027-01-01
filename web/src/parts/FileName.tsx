import { useState } from "react";

import { shortName } from "../words.ts";

const LONGEST = 56;

/** The whole name shows on hover, and in its place on keyboard focus. */
export function FileName({ name }: { name: string }) {
  const [whole, setWhole] = useState(false);
  const short = shortName(name, LONGEST);
  const style = "font-display text-name font-semibold break-words [overflow-wrap:anywhere]";
  if (short === name) {
    return <h3 className={style}>{name}</h3>;
  }
  return (
    <h3 className={style}>
      <span
        tabIndex={0}
        title={name}
        onFocus={() => setWhole(true)}
        onBlur={() => setWhole(false)}
      >
        {whole ? name : short}
      </span>
    </h3>
  );
}
