import {
  LoaderCircle,
  type LucideIcon,
  Pause,
  Play,
  RotateCcw,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { type Action, mainAction, goOnKind } from "../api/orders.ts";
import type { Download } from "../api/types.ts";
import { orders, useOrders } from "../live.ts";
import { lostText } from "../words.ts";

const LOOKS: Record<Action, { Icon: LucideIcon; now: string; running: string }> = {
  pause: { Icon: Pause, now: "Pause", running: "Pausing…" },
  resume: { Icon: Play, now: "Resume", running: "Resuming…" },
  retry: { Icon: RotateCcw, now: "Retry", running: "Retrying…" },
  cancel: { Icon: X, now: "Cancel", running: "Cancelling…" },
};

interface Props {
  download: Download;
  /** Without a connection nothing can be asked. */
  isLive: boolean;
  /** Called with every click, before anything happens. */
  onUse?: () => void;
}

/** Pause, Resume or Retry, and Cancel. They always stand there. */
export function FileButtons({ download, isLive, onUse }: Props) {
  const { running, problems } = useOrders();
  const [question, setQuestion] = useState<"cancel" | "go on" | null>(null);
  const { id, name, in_terminal } = download;
  const main = mainAction(download);
  const now = running.get(id);
  const problem = problems.get(id);
  const close = () => setQuestion(null);
  if (main === null) {
    return null;
  }
  const isOff = !isLive || in_terminal || now !== undefined;
  const use = (action: Action) => {
    onUse?.();
    if (action === "cancel") {
      setQuestion("cancel");
    } else if (action !== "pause" && goOnKind(download) !== "plain") {
      setQuestion("go on");
    } else {
      void orders.give(id, action);
    }
  };
  const button = (action: Action) => (
    <ActionButton
      action={action}
      name={name}
      isRunning={now === action}
      isOff={isOff}
      onClick={() => use(action)}
    />
  );
  return (
    <div className="file-buttons relative z-10">
      <div className="flex flex-wrap items-center gap-2">
        {/* Retrying goes over into the state "queued", whose button is Pause. The place
            stays the same, and so does the focus of the keyboard. */}
        {button(now && now !== "cancel" ? now : main)}
        {button("cancel")}
      </div>
      {in_terminal && (
        <p className="pt-1 text-soft">To pause it, press Ctrl+C in its terminal.</p>
      )}
      <div role="alert">
        {problem && (
          <p className="mt-2 border-l-3 border-warn pl-3">
            <span className="font-semibold">{problem.message}</span>
            {problem.action && <span className="block text-soft">{problem.action}</span>}
          </p>
        )}
      </div>
      {question === "cancel" && <CancelQuestion download={download} onClose={close} />}
      {question === "go on" && main !== "pause" && (
        <GoOnQuestion download={download} action={main} onClose={close} />
      )}
    </div>
  );
}

interface ButtonProps {
  action: Action;
  name: string;
  isRunning: boolean;
  isOff: boolean;
  onClick: () => void;
}

function ActionButton({ action, name, isRunning, isOff, onClick }: ButtonProps) {
  const { Icon, now, running } = LOOKS[action];
  const look =
    action === "cancel"
      ? "text-soft enabled:hover:text-text"
      : "bg-button not-aria-disabled:hover:bg-button-hover";
  return (
    <button
      type="button"
      // Not `disabled`, which would throw the keyboard back to the start of the page.
      aria-disabled={isOff}
      aria-label={`${isRunning ? running : now} ${name}`}
      onClick={() => !isOff && onClick()}
      className={`flex min-h-11 min-w-28 items-center justify-center gap-2 rounded-button px-3 text-base font-semibold wide:min-h-10 ${look} ${isOff ? "cursor-default" : "cursor-pointer"} ${isOff && !isRunning ? "opacity-55" : ""}`}
    >
      {isRunning ? (
        <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
      ) : (
        <Icon aria-hidden className="size-4" />
      )}
      {isRunning ? running : now}
    </button>
  );
}

type QuestionProps = { download: Download; onClose: () => void };

function CancelQuestion({ download, onClose }: QuestionProps) {
  const isEmpty = download.done_bytes === 0;
  return (
    <Question
      title={isEmpty ? "Cancel this download?" : "Delete the unfinished file?"}
      name={download.name}
      onClose={onClose}
      keep={isEmpty ? "Keep it" : "Keep the file"}
      choices={[
        {
          text: isEmpty ? "Cancel download" : "Delete and cancel",
          act: () => void orders.give(download.id, "cancel"),
        },
      ]}
    >
      {isEmpty ? "Nothing has been saved yet." : lostText(download)}
    </Question>
  );
}

/** Only the user knows if the old file may go, or if it is still the right one. */
function GoOnQuestion({
  download,
  action,
  onClose,
}: QuestionProps & { action: "resume" | "retry" }) {
  const isUnsure = goOnKind(download) === "maybe another";
  const goOn = (body: Record<string, boolean>) => () =>
    void orders.give(download.id, action, body);
  const again = {
    text: "Delete and start again",
    // The question below says that it may be another file.
    act: goOn(isUnsure ? { restart: true, delete_replaced: true } : { restart: true }),
  };
  const same = { text: "It is the same file", act: goOn({ same_file: true }) };
  return (
    <Question
      title={isUnsure ? "Is it still the same file?" : "Delete the file and start again?"}
      name={download.name}
      onClose={onClose}
      keep={isUnsure ? "Decide later" : "Keep the file"}
      choices={isUnsure ? [same, again] : [again]}
    >
      {isUnsure
        ? "Splice cannot tell whether the unfinished file was replaced by another one. If it was, starting again deletes that other file."
        : lostText(download)}
    </Question>
  );
}

interface Choices {
  title: string;
  name: string;
  /** The button that changes nothing. It is the first one for the keyboard. */
  keep: string;
  choices: { text: string; act: () => void }[];
  onClose: () => void;
  children: ReactNode;
}

/** The browser keeps the keyboard inside, and Escape closes it. */
function Question({ title, name, keep, choices, onClose, children }: Choices) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const box = dialog.current;
    if (box && !box.open) {
      box.showModal();
    }
  }, []);
  const close = () => dialog.current?.close();
  return (
    <dialog
      ref={dialog}
      aria-label={title}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && close()}
      className="question m-auto w-[min(30rem,calc(100vw-40px))] border border-edge bg-raised text-base text-text"
    >
      <div className="p-5">
        <h2 className="font-display text-title font-extrabold text-balance">{title}</h2>
        <p className="mt-2 font-semibold [overflow-wrap:anywhere]">{name}</p>
        <p className="mt-1 text-pretty text-soft">{children}</p>
        <div className="mt-5 flex flex-wrap gap-2">
          <button type="button" onClick={close} className="question-button">
            {keep}
          </button>
          {choices.map(({ text, act }) => (
            <button
              key={text}
              type="button"
              className="question-button"
              onClick={() => {
                act();
                close();
              }}
            >
              {text}
            </button>
          ))}
        </div>
      </div>
    </dialog>
  );
}
