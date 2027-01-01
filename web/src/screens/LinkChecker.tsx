import { type ReactNode, useEffect, useRef } from "react";

import type { Problem } from "../api/orders.ts";
import type { LinkReport, Network } from "../api/types.ts";
import { WIDE } from "../art/places.ts";
import { canStart, fileDetails, reportTitle } from "../linkWords.ts";
import { linkCheck, useLinkCheck } from "../live.ts";
import { Button } from "../parts/Button.tsx";
import { Field } from "../parts/Field.tsx";
import { FileName } from "../parts/FileName.tsx";
import { CheckList, NetworkList } from "../parts/Networks.tsx";

interface Props {
  networks: readonly Network[];
  /** Without a connection nothing can be asked. */
  isLive: boolean;
}

/** The link on the left, and what Splice found out on the right or below it. */
export function LinkChecker({ networks, isLive }: Props) {
  const { isChecking, report, problem } = useLinkCheck();
  return (
    <div className="grid max-w-[84rem] gap-8 pt-8 wide:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] wide:gap-13 wide:pt-13">
      <LinkForm isLive={isLive} />
      {/* Always there, because a screen reader only notices changes inside it. */}
      <div aria-live="polite" className="min-w-0">
        {isChecking && <Checking networks={networks} />}
        {report && <Result report={report} isLive={isLive} />}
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
      <p className="mt-2 mb-5 text-step text-pretty text-soft">
        Paste the direct link to a file. Splice asks every network if it can download it.
      </p>
      <Field
        box={linkBox}
        label="Link"
        rows={4}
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
        rows={2}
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

/** The server answers only when every network is ready, so there is no progress. */
function Checking({ networks }: { networks: readonly Network[] }) {
  const isAny = networks.some((network) => network.connected);
  return (
    <section className="appear-late">
      <h2 className="font-display text-title font-extrabold">Asking your networks</h2>
      <p className="mt-2 mb-5 text-step text-pretty text-soft">
        {isAny && "This takes at most about 15 seconds, if one does not answer."}
      </p>
      <NetworkList networks={networks} />
    </section>
  );
}

function Result({ report, isLive }: { report: LinkReport; isLive: boolean }) {
  const { isStarting, problem } = useLinkCheck();
  const { file, networks } = report;
  const isReady = canStart(report);
  const section = useRef<HTMLElement>(null);
  // On a narrow page it is below the form, where nobody would see it.
  useEffect(() => {
    if (innerWidth < WIDE) {
      section.current?.scrollIntoView();
    }
  }, []);
  return (
    <section ref={section} className="scroll-mt-5">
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
        <div className="mt-5 border-t border-line pt-3">
          <FileName name={file.name} />
          <dl className="mt-1 flex flex-wrap gap-x-8 gap-y-2">
            {fileDetails(file).map(([name, value]) => (
              <div key={name} className="min-w-0">
                <dt className="text-soft">{name}</dt>
                <dd className="font-semibold [overflow-wrap:anywhere]">{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {isReady && (
        <div className="mt-5">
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
      {networks.length > 0 && (
        <div className="mt-8">
          <h3 className="pb-2 text-step font-bold">What each network found</h3>
          <CheckList checks={networks} />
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
