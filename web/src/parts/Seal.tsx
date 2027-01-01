const TEETH = 24;

/** The edge of wax that ran out under the stamp. */
const EDGE = Array.from({ length: TEETH * 2 }, (_, i) => {
  const angle = (i * Math.PI) / TEETH;
  const r = i % 2 ? 47 : 42.5;
  return `${(50 + r * Math.sin(angle)).toFixed(2)},${(50 - r * Math.cos(angle)).toFixed(2)}`;
}).join(" ");

/** Only for a file that matches its SHA-256 or SHA-512. The words beside it say the same. */
export function Seal() {
  return (
    <svg viewBox="0 0 100 100" aria-hidden className="seal">
      <polygon points={EDGE} fill="currentColor" stroke="currentColor" strokeWidth="5" strokeLinejoin="round" />
      <circle cx="50" cy="50" r="35" fill="none" stroke="#17100c" strokeWidth="2.5" />
      <path d="M33 51.5 45 63.5 68 38" fill="none" stroke="#17100c" strokeWidth="9" />
    </svg>
  );
}
