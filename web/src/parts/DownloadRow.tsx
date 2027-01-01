import type { Download } from "../api/types.ts";
import { needsUser, percentOf, readPercent, stateText } from "../words.ts";
import { FileButtons } from "./FileButtons.tsx";
import { FileName } from "./FileName.tsx";

interface Props {
  download: Download;
  isLive: boolean;
  /** Puts it into the window. */
  onShow?: (() => void) | undefined;
}

/** A download that does not have the window. */
export function DownloadRow({ download, isLive, onShow }: Props) {
  // Everything has arrived while it is read again, so this is the progress that counts.
  const percent =
    readPercent(download) ?? percentOf(download.done_bytes, download.total_bytes);
  const { error } = download;
  const failed = needsUser(download);
  // At the end the words say it all, and 100% of a wrong file would look like success.
  const isOver = failed || download.state === "completed";
  return (
    <li className="relative border-t border-line py-3 has-[.show:hover]:bg-line">
      <div className="flex items-start gap-5">
        <div className="min-w-0 flex-1">
          <FileName name={download.name} />
          {onShow && (
            // It lies over the whole row, so that the row stays plain text for readers.
            <button
              type="button"
              aria-label={`Show ${download.name} in the window`}
              title={download.name}
              className="show absolute inset-0 cursor-pointer"
              onClick={onShow}
            />
          )}
          <p className={failed ? "mt-1 border-l-3 border-warn pl-3" : "text-soft"}>
            <span className={failed ? "font-semibold" : "tabular-nums"}>
              {stateText(download, isLive)}
            </span>
            {failed && error?.action && (
              <span className="block text-soft">{error.action}</span>
            )}
          </p>
        </div>
        {percent !== null && !isOver && (
          <p className="font-display text-number font-extrabold tabular-nums">
            {percent}
            <small className="text-[0.52em] font-semibold">%</small>
          </p>
        )}
      </div>
      {percent !== null && !isOver && (
        <ProgressLine percent={percent} name={download.name} />
      )}
      {download.state !== "completed" && (
        <div className="mt-2">
          <FileButtons download={download} isLive={isLive} />
        </div>
      )}
    </li>
  );
}

/** Without an end that is known, there is no line. */
export function ProgressLine({ percent, name }: { percent: number; name: string }) {
  return (
    <div
      role="progressbar"
      aria-label={name}
      aria-valuenow={percent}
      className="mt-2 h-1 bg-line"
    >
      {/* React sets this from code, which the rules of the page allow. */}
      <div className="h-full bg-text" style={{ width: `${percent}%` }} />
    </div>
  );
}
