import {
  EthernetPort,
  Globe,
  type LucideIcon,
  Network as NetworkIcon,
  Smartphone,
  Wifi,
} from "lucide-react";
import type { ReactNode } from "react";

import type { Network, NetworkCheck, NetworkType } from "../api/types.ts";
import { checkText } from "../linkWords.ts";
import { asSentence, networkText, sizeText } from "../words.ts";

const ICONS: Record<NetworkType, LucideIcon> = {
  "Wi-Fi": Wifi,
  Ethernet: EthernetPort,
  "USB tether": Smartphone,
  "USB network": NetworkIcon,
  Virtual: Globe,
};

/** The ones that are connected, with what Splice knows about them now. */
export function NetworkList({ networks }: { networks: readonly Network[] }) {
  const connected = networks.filter((network) => network.connected);
  if (connected.length === 0) {
    return (
      <p className="border-t border-line py-3 text-soft">
        No network is connected. Connect one to download.
      </p>
    );
  }
  return (
    <ul>
      {connected.map((network) => {
        const needsCare =
          network.reachability === "offline" || network.reachability === "login page";
        return (
          <Row
            key={network.id}
            network={network}
            right={networkText(network)}
            needsCare={needsCare}
          >
            {needsCare && network.reason && asSentence(network.reason)}
          </Row>
        );
      })}
    </ul>
  );
}

/** What each network found out about a link. */
export function CheckList({ checks }: { checks: readonly NetworkCheck[] }) {
  return (
    <ul>
      {checks.map((check) => (
        <Row
          key={check.name}
          network={check}
          right={check.size === null ? "" : sizeText(check.size)}
          needsCare={false}
        >
          <span className={check.usable ? "" : "text-warn"}>{checkText(check)}</span>
        </Row>
      ))}
    </ul>
  );
}

interface RowProps {
  network: Pick<Network, "label" | "type" | "name">;
  right: string;
  needsCare: boolean;
  /** One more line below the name. */
  children: ReactNode;
}

function Row({ network, right, needsCare, children }: RowProps) {
  const Icon = ICONS[network.type];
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
        <p className={`shrink-0 font-semibold tabular-nums ${needsCare ? "text-warn" : ""}`}>
          {right}
        </p>
      </div>
      {children && <p className="pt-1 pl-8 text-pretty text-soft">{children}</p>}
    </li>
  );
}
