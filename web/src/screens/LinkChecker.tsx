import { type ReactNode, useEffect, useRef } from "react";

import type { Problem } from "../api/orders.ts";
import type { LinkReport } from "../api/types.ts";
import { canStart, fileText, reportTitle } from "../linkWords.ts";
import { linkCheck, useLinkCheck } from "../live.ts";
import { Button } from "../parts/Button.tsx";
import { Field } from "../parts/Field.tsx";
import { FileName } from "../parts/FileName.tsx";
import { CheckList } from "../parts/Networks.tsx";
import type { Lantern } from "../shownLanterns.ts";

interface Props {
  lanterns: readonly Lantern[];
  /** Without a connection nothing can be asked. */
  isLive: boolean;
}

/** The form with its answer. The scene beside it is painted by Room.tsx. */
export function LinkChecker({ lanterns, isLive }: Props) {
  const { isChecking, answers, report, problem } = useLinkCheck();
  return (
    <div className="pt-5 wide:pt-8">
      <LinkForm isLive={isLive} />
      {/* Always there, because a screen reader only notices changes inside it. */}
      <div aria-live="polite" className="mt-5">
        {isChecking && (
          <section className="appear-late">
            <h2 className="pb-2 text-step font-bold">Asking your networks</h2>
            <CheckList lanterns={lanterns} answers={answers} />
          </section>
        )}
        {report && <Result report={report} lanterns={lanterns} isLive={isLive} />}
        {!report && problem && <ProblemText problem={problem} />}
      </div>
    </div>
  );
}

function LinkForm({ isLive }: { isLive: boolean }) {
  const state = useLinkCheck();
  const { link, checksum, isChecking, isStarting, report } = state;
  const linkBox = useRef<HTMLTextAreaElement>(null);
  const checksumBox = useRef<HTMLTextAreaElement>(null);
  // So that the link can be pasted at once.
  useEffect(() => {
    if (linkCheck.getState().link === "") {
      linkBox.current?.focus();
    }
  }, []);
  const check = () => {
    if (isLive) {
      void linkCheck.check();
      // Mistakes that are found at once are known already.
      const { linkProblem, checksumProblem } = linkCheck.getState();
      const wrong = linkProblem ? linkBox : checksumProblem ? checksumBox : null;
      wrong?.current?.focus();
    }
  };
  return (
    <form
      noValidate
      className="min-w-0"
      onSubmit={(event) => {
        event.preventDefault();
        check();
      }}
    >
      <h1 className="font-display text-title font-extrabold">Link checker</h1>
      <p className="mt-1 mb-3 text-pretty text-soft">
        Paste the direct link to a file. Splice asks every network for it.
      </p>
      <Field
        box={linkBox}
        label="Link"
        rows={2}
        value={link}
        placeholder="https://"
        problem={state.linkProblem}
        isLocked={isStarting}
        onChange={linkCheck.setLink}
        onEnter={check}
      />
      <Field
        box={checksumBox}
        label="Checksum, optional"
        help="A code from the site of the file. It proves that your copy is exact."
        rows={1}
        value={checksum}
        problem={state.checksumProblem}
        isLocked={isStarting}
        onChange={linkCheck.setChecksum}
        onEnter={check}
      />
      <Button
        type="submit"
        // Then the next thing to do is to start it.
        isMain={!report || !canStart(report)}
        isOff={!isLive || isChecking || isStarting}
        isBusy={isChecking}
      >
        {isChecking ? "Checking…" : "Check link"}
      </Button>
    </form>
  );
}

interface ResultProps {
  report: LinkReport;
  lanterns: readonly Lantern[];
  isLive: boolean;
}

function Result({ report, lanterns, isLive }: ResultProps) {
  const { isStarting, problem } = useLinkCheck();
  const { file } = report;
  const isReady = canStart(report);
  const top = useRef<HTMLDivElement>(null);
  // On a narrow or low page it is below the form, where nobody would see it.
  useEffect(() => top.current?.scrollIntoView({ block: "nearest" }), []);
  return (
    <section>
      <div ref={top} className="scroll-my-5">
        <Words title={reportTitle(report)} isGood={isReady}>
          <p className="text-step">{report.explanation}</p>
          <p className="mt-1 text-soft">{report.next_step}</p>
        </Words>
        {report.warnings.map((warning) => (
          <p key={warning} className="mt-3 border-l-3 border-warn pl-3 text-pretty">
            {warning}
          </p>
        ))}
        {isReady && file && (
          <div className="mt-3">
            <FileName name={file.name} />
            <p className="text-soft [overflow-wrap:anywhere]">{fileText(file)}</p>
          </div>
        )}
        {isReady && (
          <div className="mt-3">
            <Button
              isMain
              isOff={!isLive || isStarting}
              isBusy={isStarting}
              onClick={() => void linkCheck.start()}
            >
              {isStarting ? "Starting…" : "Start download"}
            </Button>
            {problem && <ProblemText problem={problem} />}
          </div>
        )}
      </div>
      {lanterns.length > 0 && (
        <div className="mt-5">
          <h3 className="pb-2 text-step font-bold">What each network found</h3>
          <CheckList lanterns={lanterns} answers={report.networks} />
        </div>
      )}
    </section>
  );
}

interface WordsProps {
  title: string;
  isGood: boolean;
  children: ReactNode;
}

function Words({ title, isGood, children }: WordsProps) {
  return (
    <div className={`text-pretty ${isGood ? "" : "border-l-3 border-warn pl-5"}`}>
      <h2 className="mb-2 font-display text-title font-extrabold">{title}</h2>
      {children}
    </div>
  );
}

/** Splice did not do what the user asked for. */
function ProblemText({ problem }: { problem: Problem }) {
  return (
    <p className="mt-3 border-l-3 border-warn pl-3 text-pretty">
      <span className="font-semibold">{problem.message}</span>
      {problem.action && <span className="block text-soft">{problem.action}</span>}
    </p>
  );
}
