import {
  EthernetPort,
  Globe,
  type LucideIcon,
  Network as NetworkIcon,
  Smartphone,
  Wifi,
} from "lucide-react";

import type { LiveState } from "../api/live.ts";
import type { Download, Network, NetworkType } from "../api/types.ts";
import { Command } from "../parts/Command.tsx";
import { DownloadRow } from "../parts/DownloadRow.tsx";
import { asSentence, networkText } from "../words.ts";

const ICONS: Record<NetworkType, LucideIcon> = {
  "Wi-Fi": Wifi,
  Ethernet: EthernetPort,
  "USB tether": Smartphone,
  "USB network": NetworkIcon,
  Virtual: Globe,
};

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
        <Networks networks={state.networks.filter((network) => network.connected)} />
      </div>
    </>
  );
}

function QuietMessage() {
  return (
    <section className="text-pretty wide:pt-8">
      <h1 className="font-display text-title font-extrabold">All is quiet</h1>
      <p className="mt-2 text-step">
        Nothing is downloading. Start a download in a terminal, and watch it here:
      </p>
      <Command text="splice add LINK" />
    </section>
  );
}

function Networks({ networks }: { networks: Network[] }) {
  return (
    <section className="min-w-0">
      <h2 className="pb-2 text-step font-bold">Connected networks</h2>
      {networks.length === 0 ? (
        <p className="border-t border-line py-3 text-soft">
          No network is connected. Connect one to download.
        </p>
      ) : (
        <ul>
          {networks.map((network) => (
            <NetworkRow key={network.id} network={network} />
          ))}
        </ul>
      )}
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

function NetworkRow({ network }: { network: Network }) {
  const Icon = ICONS[network.type];
  const needsCare =
    network.reachability === "offline" || network.reachability === "login page";
  return (
    <li className="border-t border-line py-3">
      <div className="flex items-center gap-3">
        <Icon aria-hidden className="size-5 shrink-0 text-soft" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-step font-semibold" title={network.label}>
            {network.label}
          </p>
          <p className="truncate text-soft">
            {network.type}, {network.name}
          </p>
        </div>
        <p className={`shrink-0 font-semibold ${needsCare ? "text-warn" : ""}`}>
          {networkText(network)}
        </p>
      </div>
      {needsCare && network.reason && (
        <p className="pt-1 pl-8 text-soft">{asSentence(network.reason)}</p>
      )}
    </li>
  );
}
