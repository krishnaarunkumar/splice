import { useEffect, useState } from "react";

export function useReducedMotion(): boolean {
  const [query] = useState(() => matchMedia("(prefers-reduced-motion: reduce)"));
  const [isOn, setIsOn] = useState(query.matches);
  useEffect(() => {
    const change = () => setIsOn(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, [query]);
  return isOn;
}
