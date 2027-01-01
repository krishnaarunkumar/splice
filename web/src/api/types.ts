/** What the server sends. The fields are explained in docs/api.md. */

export interface ApiErrorFields {
  code: string | null;
  message: string;
  /** The next step for the user. */
  action: string | null;
}

export type NetworkType =
  | "Wi-Fi"
  | "Ethernet"
  | "USB tether"
  | "USB network"
  | "Virtual";

export interface Network {
  id: number;
  label: string;
  recognised: boolean;
  /** Its interface, such as wlan0. */
  name: string;
  type: NetworkType;
  connected: boolean;
  ip: string | null;
  reachability: "checking" | "online" | "login page" | "offline" | null;
  reason: string | null;
  /** How a new download would show it now. null: it is not connected. */
  color: number | null;
  pattern: number | null;
  limit: {
    daily_bytes: number | null;
    used_today: number;
    enforced: boolean;
  };
}

export interface NetworkShare {
  id: number;
  label: string;
  /** False if only its interface name is known, such as in old records. */
  recognised: boolean;
  /** Its place and its look in this download. They never change. null: never joined. */
  number: number | null;
  color: number | null;
  /** 0 is plain glass. */
  pattern: number | null;
  name: string;
  type: NetworkType;
  status:
    | "checking"
    | "downloading"
    | "waiting"
    | "disconnected"
    | "stopped"
    | null;
  note: string | null;
  speed: number | null;
  average_speed: number;
  bytes_used: number;
  saved_bytes: number;
  extra_bytes: number;
  pieces: number;
}

export type DownloadState =
  | "queued"
  | "checking"
  | "downloading"
  | "paused"
  | "waiting_for_network"
  | "verifying"
  | "completed"
  | "failed"
  | "cancelled";

/** A download without its piece map, which the model keeps separately. */
export interface Download {
  id: number;
  state: DownloadState;
  in_terminal: boolean;
  name: string;
  folder: string;
  path: string | null;
  url: string;
  created_at: string;
  completed_at: string | null;
  chosen_networks: string[] | null;
  connections: number;
  checksum: string | null;
  checksum_result: "matches" | "wrong" | "not_given" | null;
  sha256: string | null;
  done_bytes: number;
  total_bytes: number | null;
  speed: number | null;
  verified_bytes: number | null;
  networks: NetworkShare[];
  messages: string[];
  error: ApiErrorFields | null;
}

/** First piece, how many, state, and the number of the network. */
export type PieceRun = [number, number, number, number | null];
/** Piece, network and received bytes. */
export type PieceProgress = [number, number, number];

export interface PieceFields {
  piece_count: number;
  piece_size: number | null;
  fetching: PieceProgress[];
  pieces: PieceRun[];
}

export type FullDownload = Download & PieceFields;
/** Only what changed. An unknown number is a new download, with every field. */
export type DownloadChange = { id: number } & Partial<FullDownload>;

export type LiveMessage =
  | {
      type: "snapshot";
      seq: number;
      networks: Network[];
      downloads: FullDownload[];
    }
  | {
      type: "changes";
      seq: number;
      networks?: Network[];
      downloads?: DownloadChange[];
      gone?: number[];
    };

export type LinkResult =
  | "ready_multi"
  | "single_network"
  | "web_page"
  | "access_denied"
  | "link_expired_or_missing"
  | "unreachable"
  | "invalid_url";

/** What one network found out about a link. */
export interface NetworkCheck {
  name: string;
  label: string;
  type: NetworkType;
  message: string;
  usable: boolean;
  /** It can download parts of the file, and not only all of it. */
  ranges: boolean;
  tries: number;
  size: number | null;
}

export interface LinkReport {
  result: LinkResult;
  explanation: string;
  next_step: string;
  /** Why only one network can be used. */
  reason: string | null;
  warnings: string[];
  file: {
    name: string;
    size: number | null;
    content_type: string | null;
    last_modified: string | null;
  } | null;
  networks: NetworkCheck[];
}

/** One network has answered. It comes while the others are still asked. */
export interface LinkAnswer {
  type: "link_answer";
  /** The name that the page gave to its check. */
  watch: string;
  network: NetworkCheck;
}
