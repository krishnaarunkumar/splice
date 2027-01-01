import { type RefObject, useId } from "react";

interface Props {
  box: RefObject<HTMLTextAreaElement | null>;
  label: string;
  help?: string;
  placeholder?: string;
  /** As high as two lines, also when it is empty. */
  isLarge?: boolean;
  value: string;
  /** What is wrong with the value, in words. */
  problem: string | null;
  isLocked: boolean;
  onChange: (value: string) => void;
  onEnter: () => void;
}

/** For long codes and links. They break anywhere, so that all of it can be seen. */
export function Field(props: Props) {
  const { box, label, help, isLarge, value, problem, isLocked, onChange, onEnter } = props;
  const id = useId();
  return (
    <div className="mb-3">
      <label htmlFor={id} className="block pb-1 font-semibold">
        {label}
      </label>
      {help && (
        <p id={`${id}-help`} className="pb-1.5 text-pretty text-soft">
          {help}
        </p>
      )}
      <textarea
        ref={box}
        id={id}
        rows={1}
        value={value}
        placeholder={props.placeholder}
        readOnly={isLocked}
        spellCheck={false}
        autoCapitalize="none"
        autoComplete="off"
        aria-invalid={problem !== null}
        aria-describedby={`${help ? `${id}-help ` : ""}${id}-problem`}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          // Neither a link nor a checksum has a second line.
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            onEnter();
          }
        }}
        // It grows with its text. 48px is the smallest height that is easy to touch.
        className={`${isLarge ? "min-h-17" : "min-h-12"} block w-full field-sizing-content resize-none rounded-pane border border-edge bg-raised px-3 py-2 [overflow-wrap:anywhere] placeholder:text-soft aria-invalid:border-warn`}
      />
      <p id={`${id}-problem`} role="alert" className="font-semibold text-pretty text-warn">
        {problem && <span className="block pt-2">{problem}</span>}
      </p>
    </div>
  );
}
