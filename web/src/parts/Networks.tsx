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
import type { Lantern } from "../shownLanterns.ts";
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

interface ChecksProps {
  /** With the colour of their lanterns. */
  lanterns: readonly Lantern[];
  answers: readonly NetworkCheck[];
}

/** What each network found out about a link, or that it has not answered yet. */
export function CheckList({ lanterns, answers }: ChecksProps) {
  return (
    <ul>
      {lanterns.map(({ name, label, dye }) => {
        const check = answers.find((item) => item.name === name);
        const isBad = check !== undefined && !check.usable;
        return (
          <li key={name} className="border-t border-line py-2">
            <div className="flex items-center gap-3">
              {/* React sets this from code, which the rules of the page allow. */}
              <span
                aria-hidden
                className="size-4 shrink-0 rounded-full border-2 border-lead"
                style={{ background: dye.main }}
              />
              <p className="min-w-0 flex-1 truncate font-semibold" title={label}>
                {label}
                {label !== name && <span className="text-soft"> {name}</span>}
              </p>
              <p className="shrink-0 font-semibold tabular-nums">
                {typeof check?.size === "number" && sizeText(check.size)}
              </p>
            </div>
            <p className={`pl-7 text-pretty ${isBad ? "text-warn" : "text-soft"}`}>
              {check ? checkText(check) : "Waiting for an answer."}
            </p>
          </li>
        );
      })}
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
