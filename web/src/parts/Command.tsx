import { Check, Copy } from "lucide-react";
import { useState } from "react";

/** A command for the terminal, which can be copied with one click. */
export function Command({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      // The browser did not allow it. The text can still be selected by hand.
    }
  };
  return (
    <span className="my-2 flex w-fit items-stretch border border-edge bg-raised">
      <code className="flex items-center px-3 pt-0.5 font-sans text-step font-semibold select-all">{text}</code>
      <button
        type="button"
        onClick={() => void copy()}
        onBlur={() => setCopied(false)}
        aria-label={copied ? "Copied" : `Copy ${text}`}
        className="flex min-h-11 w-28 cursor-pointer items-center justify-center gap-2 bg-button text-base font-semibold hover:bg-button-hover wide:min-h-10"
      >
        {copied ? (
          <Check aria-hidden className="size-4" />
        ) : (
          <Copy aria-hidden className="size-4" />
        )}
        <span aria-live="polite">{copied ? "Copied" : "Copy"}</span>
      </button>
    </span>
  );
}
