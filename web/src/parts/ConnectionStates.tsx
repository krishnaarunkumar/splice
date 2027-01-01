import { type ReactNode, useEffect, useRef, useState } from "react";

import type { Connection } from "../api/live.ts";
import { live, orders, useOrders } from "../live.ts";
import { timeText } from "../words.ts";
import { Command } from "./Command.tsx";

function Button({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="min-h-11 cursor-pointer rounded-button bg-button px-5 font-semibold hover:bg-button-hover wide:min-h-10"
    >
      {children}
    </button>
  );
}

export function Connecting() {
  return <p className="appear-late pt-8 text-step text-soft">Connecting to Splice…</p>;
}

/** Most interruptions are over sooner. Instructions would only alarm the user. */
const HELP_AFTER = 4000;

function useIsLater(milliseconds: number): boolean {
  const [isLater, setIsLater] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setIsLater(true), milliseconds);
    return () => clearTimeout(timer);
  }, [milliseconds]);
  return isLater;
}

/** Says why the page stands still. The old data stays below it, if there is any. */
export function Notice({ connection, known }: { connection: Connection; known: boolean }) {
  if (connection.kind === "stopped") {
    return (
      <Message title="Splice was stopped">
        <p>Its downloads are paused and saved. To go on, start it in a terminal:</p>
        <StartHelp since={known ? connection.since : null} />
      </Message>
    );
  }
  return connection.kind === "lost" ? (
    <Lost since={known ? connection.since : null} />
  ) : null;
}

/** After a cancel. Splice never deletes a file that may be another one. */
export function KeptFiles() {
  const { kept } = useOrders();
  if (kept.length === 0) {
    return null;
  }
  return (
    <Message title="Cancelled, but the unfinished file was kept">
      <p>It may be another file now. If you do not need it, delete it yourself:</p>
      {kept.map((path) => (
        <p key={path} className="font-semibold [overflow-wrap:anywhere]">
          {path}
        </p>
      ))}
      <button type="button" className="question-button mt-2" onClick={orders.forgetKept}>
        Close
      </button>
    </Message>
  );
}

function Lost({ since }: { since: Date | null }) {
  const needsHelp = useIsLater(HELP_AFTER);
  return (
    <Message title={since ? "Connection lost" : "Splice does not answer"}>
      <p>
        {needsHelp
          ? "Still trying. Splice is probably not running. Start it in a terminal:"
          : "Trying to connect again…"}
      </p>
      {needsHelp && <StartHelp since={since} />}
    </Message>
  );
}

function Message({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section
      aria-live="polite"
      className="mt-8 max-w-[46rem] border-l-3 border-warn pl-5 text-step text-pretty"
    >
      <h2 className="mb-2 font-display text-title font-extrabold">{title}</h2>
      {children}
    </section>
  );
}

function StartHelp({ since }: { since: Date | null }) {
  return (
    <>
      <Command text="splice serve" />
      <p className="text-base text-soft">
        This page connects by itself as soon as Splice runs.
        {since && ` Below is how it was at ${timeText(since)}.`}
      </p>
      <div className="mt-3 text-base">
        <Button onClick={live.wake}>Try now</Button>
      </div>
    </>
  );
}

export function LoggedOut() {
  const [stillOut, setStillOut] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  // What had the keyboard may be gone now. A screen reader begins here too.
  useEffect(() => title.current?.focus(), []);
  const check = async () => setStillOut(!(await live.checkLogin()));
  return (
    <section className="max-w-[44rem] text-pretty pt-8 wide:pt-13">
      <h1
        ref={title}
        tabIndex={-1}
        className="font-display text-title font-extrabold outline-none"
      >
        This browser is logged out
      </h1>
      <p className="mt-2 text-step text-soft">
        Your downloads are not affected. To see them again:
      </p>
      <ol className="mt-5 list-decimal space-y-5 pl-5 text-step marker:font-bold">
        <li className="pl-2">
          Open a terminal on this computer and run:
          <Command text="splice login" />
        </li>
        <li className="pl-2">
          In this browser, open the link that it prints. It works once, for 10 minutes.
        </li>
      </ol>
      <div className="mt-8 flex flex-wrap items-center gap-x-5 gap-y-2">
        <Button onClick={() => void check()}>Check again</Button>
        <p role="status" className="font-semibold text-warn">
          {stillOut && "Not logged in yet. Open the link first."}
        </p>
      </div>
    </section>
  );
}
