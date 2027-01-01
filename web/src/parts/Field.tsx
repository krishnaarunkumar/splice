import { type RefObject, useId } from "react";

interface Props {
  box: RefObject<HTMLTextAreaElement | null>;
  label: string;
  help?: string;
  placeholder?: string;
  rows: number;
  value: string;
  /** What is wrong with the value, in words. */
  problem: string | null;
  isLocked: boolean;
  onChange: (value: string) => void;
  onEnter: () => void;
}

/** For long codes and links. They break anywhere, so that all of it can be seen. */
export function Field(props: Props) {
  const { box, label, help, rows, value, problem, isLocked, onChange, onEnter } = props;
  const id = useId();
  return (
    <div className="mb-5">
      <label htmlFor={id} className="block pb-1 text-step font-semibold">
        {label}
      </label>
      {help && (
        <p id={`${id}-help`} className="pb-2 text-pretty text-soft">
          {help}
        </p>
      )}
      <textarea
        ref={box}
        id={id}
        rows={rows}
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
        className="block w-full resize-y border border-edge bg-raised px-3 py-2 text-step [overflow-wrap:anywhere] placeholder:text-soft aria-invalid:border-warn"
      />
      <p id={`${id}-problem`} role="alert" className="font-semibold text-pretty text-warn">
        {problem && <span className="block pt-2">{problem}</span>}
      </p>
    </div>
  );
}
