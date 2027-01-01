import type { LiveState } from "../api/live.ts";
import type { Download } from "../api/types.ts";
import { ButtonLink } from "../parts/Button.tsx";
import { DownloadRow } from "../parts/DownloadRow.tsx";
import { NetworkList } from "../parts/Networks.tsx";

interface Props {
  state: LiveState;
  isLive: boolean;
  onShow: (download: Download) => void;
}

/** Nothing is downloading, so the empty window is beside the text. */
export function Downloads({ state, isLive, onShow }: Props) {
  const files = [...state.downloads].reverse().concat(state.completed);
  return (
    <>
      {isLive && <QuietMessage />}
      <div className={`grid gap-8 pt-8 ${isLive ? "" : "opacity-85"}`}>
        {files.length > 0 && <Files files={files} isLive={isLive} onShow={onShow} />}
        <section className="min-w-0">
          <h2 className="pb-2 text-step font-bold">Connected networks</h2>
          <NetworkList networks={state.networks} />
        </section>
      </div>
    </>
  );
}

function QuietMessage() {
  return (
    <section className="text-pretty wide:pt-8">
      <h1 className="font-display text-title font-extrabold">All is quiet</h1>
      <p className="mt-2 text-step">
        Nothing is downloading. Paste a link to start, and watch the window fill.
      </p>
      <div className="mt-5">
        <ButtonLink screen="link-checker">Check a link</ButtonLink>
      </div>
    </section>
  );
}

type FilesProps = Omit<Props, "state"> & { files: Download[] };

function Files({ files, isLive, onShow }: FilesProps) {
  return (
    <section className="min-w-0">
      <h2 className="pb-2 text-step font-bold">Files</h2>
      <ul>
        {files.map((download) => (
          <DownloadRow
            key={download.id}
            download={download}
            isLive={isLive}
            onShow={() => onShow(download)}
          />
        ))}
      </ul>
    </section>
  );
}
