# Milestone 2: link checker

## 1. Summary
`splice check <url>` asks every network for the first byte of a file at the same
time, without downloading it. It gives one of seven results, with a plain
explanation, a next step and the details for each network. A `single_network`
result also saves why, which milestone 3 will need. No package was added.

## 2. Files
New in `src/downloader/probe/`:

| File | Why |
| --- | --- |
| `models.py` | The results, reasons and per-network details |
| `headers.py` | Checks addresses and reads untrusted headers |
| `request.py` | Sends the request over one network and follows redirects |
| `verdict.py` | Turns all the replies into one result |
| `checker.py` | Checks every network at the same time |
| `command.py` | Prints the report for the `check` command |

New in `tests/`: `link_fakes.py`, `test_link_check.py`, `test_probe_headers.py`,
`test_check_command.py`.

Changed:

| File | Why |
| --- | --- |
| `src/downloader/cli.py` | The `check` command and its option |
| `src/downloader/netif/command.py` | `_flatten` is now `flatten_errors`, so `probe` can use it |
| `tests/test_lab.py` | One link check on the three lab networks |
| `README.md`, `docs/architecture.md`, `docs/changes/milestone-1.md` | Match the code |

## 3. Functions

### `src/downloader/cli.py`, `netif/command.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Command` (enum) | Changed | Now has `CHECK` | - | `build_parser`, `main` |
| `build_parser` | Changed | Adds `check` with `url` and `--include-virtual` | none → parser | `main` |
| `main` | Changed | Runs `run_check` for `check` | arguments → exit code | the `splice` command |
| `flatten_errors` | Changed | Renamed from `_flatten` | group → errors | `run_networks`, `run_check` |

### `models.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `LinkResult` (enum) | New | The seven overall results | - | `verdict`, `command` |
| `SingleReason` (enum) | New | Why only one network can be used | - | `verdict` |
| `Outcome` (enum) | New | What happened on one network | - | `request`, `checker`, `verdict` |
| `FileInfo` (dataclass) | New | Name, size, ETag, type, last change | - | `_read_file_reply` |
| `FileInfo.strong_etag` (property) | New | The ETag, only if it is strong | none → text or `None` | `judge` |
| `Reply` (dataclass) | New | Outcome, message, status, final address, file, Retry-After, answered | - | `request_link`, `failure` |
| `NetworkCheck` (dataclass) | New | A network and its `Reply` | - | `check_network` |
| `LinkReport` (dataclass) | New | Result, explanation, next step, address, checks, reason, warning | - | `judge`, `invalid_url` |

### `headers.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `is_web_address` | New | HTTP(S) with a host and no password | address → yes/no | `check_link`, `_follow` |
| `redact_url` | New | Hides query, fragment and password | address → text | `format_report`, `_network_lines` |
| `clean` | New | Removes control characters | text → text | `redact_url`, `_sanitise`, `_read_file_reply`, `_follow` |
| `parse_first_byte_range` | New | Strict `Content-Range` check | header → valid, size | `_read_file_reply` |
| `parse_length` | New | Reads `Content-Length` | header → number or `None` | `_read_file_reply` |
| `is_html` | New | Is this an HTML type? | header → yes/no | `_read_file_reply` |
| `looks_like_html_file` | New | Does the path end like an HTML file? | address → yes/no | `_read_file_reply` |
| `safe_filename` | New | A name that is safe to create | header, address → name | `_read_file_reply` |
| `_sanitise` | New | Removes folders, control characters and outer dots | text → name | `safe_filename` |
| `shorten` | New | Cuts to a number of bytes (255), keeping the ending | name, limit → name | `_sanitise` |

### `request.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Trace` (dataclass) | New | Current address and redirect count | - | `check_network` |
| `_status_reply` | New | Outcome and message for an error status | status → outcome, text | `_follow` |
| `_read_file_reply` | New | Reads a 200 or 206 reply | response, two addresses → `Reply` | `_follow` |
| `_follow` | New | Sends requests and follows redirects | session, trace → `Reply` | `_request` |
| `_bad_redirect` | New | Reply for an unusable redirect | status, address → `Reply` | `_follow`, `_request` |
| `failure` | New | Reply when no final answer came | trace, outcome, text → `Reply` | `_request`, `_ask_once`, `check_network` |
| `request_link` | New | Asks once; `_request` explains errors since milestone 4 | session, trace → `Reply` | `_ask_once` |

### `verdict.py`, `checker.py`, `command.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `judge` | New | Picks the overall result | address, checks → `LinkReport` | `check_link` |
| `_single_reason` | New | Why ranges work on fewer than two | checks, count → `SingleReason` | `_judge` |
| `_single` | New | Builds a `single_network` report | address, checks, reason → `LinkReport` | `_judge` |
| `_no_file` | New | Result when no network gets the file | address, checks → `LinkReport` | `_judge` |
| `invalid_url` | New | Report for a bad address | none → `LinkReport` | `check_link` |
| `check_network` | New | Checks one network within its time limit; up to three tries since milestone 4 | platform, interface, address, limits → `NetworkCheck` | `check_link`, `Supervisor._serve` (milestone 3) |
| `check_link` | New | Checks all networks | platform, address → `LinkReport` | `run_check`, `Download._check_link` (milestone 5), `replace_link` (milestone 4) |
| `_network_lines` | New | Text for one network | check, address → lines | `format_report` |
| `format_report` | New | The whole report as text | `LinkReport` → text | `run_check` |
| `run_check` | New | Runs the check and prints it | platform, address → exit code | `cli.main` |

### Tests
- `link_fakes.py`: `source_address`, `SourceAddressBinder`, `networks`, `serve`
  and `part` make fake networks and local servers.
- `test_link_check.py`: ranges, a huge 200 reply, redirects, spaces, HTML, error
  statuses, Retry-After, wrong or unknown sizes, different files, one working
  network, hanging and refused connections, bad addresses.
- `test_probe_headers.py`: `Content-Range`, file names, hidden secrets.
- `test_check_command.py`: printed report, exit codes, no secrets in output.
- `test_lab.py`: `test_link_check_uses_every_network`.

## 4. Flow
1. `main` calls `linux_platform`, then `run_check`, which starts `check_link`.
2. `check_link` calls `is_web_address`. A bad address gives `invalid_url`.
3. It calls `check_support` and `list_interfaces`, then starts one
   `check_network` task per network.
4. Each task calls `_ask_once`, which uses `servers_for`, `open_session` and
   `request_link`, and calls it again if there was no answer (milestone 4). `_follow`
   sends the request and follows redirects; `_read_file_reply` or `_status_reply`
   explains the answer.
5. `judge` compares the replies, using `_single` or `_no_file` when needed.
6. `format_report` turns the report into text.

## 5. Decisions
- **`GET` for one byte, never `HEAD`.** It tests what a download will really do.
- **The body is hardly read.** At most one byte of a correct 206 reply is read,
  and nothing of any other reply. `close()` then drops the connection.
- **Redirects are followed by our code**, so that their bodies are not read and
  the last address is known. The limit is 10.
- **One time limit per network** (15 seconds), covering DNS, redirects and retries. A
  network problem becomes that network's result, so no other check is cancelled.
- **Any difference in size or strong ETag means one network**, even if most
  networks agree. Mixing two files would corrupt the download.
- **No strong ETag still allows `ready_multi`**, with a warning that only the
  sizes were compared.
- **`unreachable` covers other replies.** The seven results are fixed, so 416,
  429 and server errors use it. The explanation then says that the server
  answered, and each network keeps the real status.
- **Which result wins** when no network gets the file: `access_denied`, then
  `link_expired_or_missing`, then `web_page`, then `unreachable`.
- **HTML is judged by the original address.** A file link that ends up on a login
  page is a `web_page`, even if that page's name ends in `.html`.
- **Secrets.** Addresses are printed without query strings, addresses with a
  password are refused, and error texts from aiohttp are never copied.
- **Not tested:** a real internet server, HTTPS certificate refusal in the link
  checker, and real phones.
