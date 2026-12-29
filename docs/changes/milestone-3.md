# Milestone 3: download engine

## 1. Summary
`splice get <url>` downloads one file over every network at the same time. The file
is split into pieces, and the workers of all networks take pieces from one queue, so
a faster network does more work. Networks can fail, leave and join during the
download, and temporary addresses are renewed. A server that cannot send parts is
used normally, over one network. No package was added.

## 2. Files
New in `src/downloader/engine/`:

| File | Why |
| --- | --- |
| `models.py` | Pieces, file versions, the request, all limits, and errors |
| `pieces.py` | Splits the file and decides who fetches which piece |
| `tasks.py` | Lets a running thread finish before a cancellation goes on |
| `storage.py` | The `.part` file, writing, free space, final name, checksum |
| `stats.py` | Speed, bytes and pieces of each network |
| `reply.py` | Judges a reply before its body is read |
| `fetch.py` | Sends one request and notices a stalled connection |
| `member.py` | What the engine remembers about one network |
| `address.py` | Renews a temporary address |
| `network.py` | The workers of one network |
| `supervisor.py` | Lets networks join and leave |
| `whole.py` | Downloads in one go when parts are not possible |
| `downloader.py` | One download from the link to the finished file |
| `command.py` | The `get` command and its progress display |

New in `tests/`: `engine_fakes.py`, `test_pieces.py`, `test_storage.py`,
`test_fetch.py`, `test_download.py`, `test_get_command.py`, `test_stress.py`.

Changed:

| File | Why |
| --- | --- |
| `src/downloader/cli.py` | The `get` command and its options |
| `src/downloader/probe/checker.py` | `_check_network` is now `check_network`, so the engine can use it |
| `src/downloader/probe/headers.py` | `_shorten` is now `shorten`, with a limit |
| `src/downloader/probe/verdict.py` | The next step now names `splice get` |
| `tests/link_fakes.py` | The fake server stops handlers whose client left |
| `tests/test_lab.py` | Downloads in the lab; `control` can undo several changes |
| `README.md`, `docs/architecture.md`, `docs/changes/milestone-2.md` | Match the code |

## 3. Functions
Everything in `engine/` is new. Methods are written as `Class.method`.

### `models.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `DownloadError` | New | Ends the whole download, with a text for the user | text | all of `engine` |
| `RemoteFileChangedError` | New | The remote file is another one now | difference | `_stop_if_changed`, `_usable_address` |
| `Piece` (dataclass) | New | Number, start and size | - | `split_file` |
| `Piece.last` (property) | New | The last byte itself | none → number | `fetch_piece`, `check_piece_reply` |
| `FileVersion` (dataclass) | New | Size, strong ETag, Last-Modified | - | `reply`, `address`, `supervisor`, `whole` |
| `FileVersion.of` | New | The version that the link check saw | `FileInfo` → version | `_in_pieces`, `_may_join`, `_usable_address`, `_use_network` |
| `FileVersion.difference` | New | What differs between two versions | version → text or `None` | `_stop_if_changed`, `_may_join`, `_usable_address` |
| `Checksum` (dataclass) | New | Algorithm and digits | - | `parse_checksum` |
| `DownloadRequest` (dataclass) | New | What the user asked for | - | `cli.main` |
| `Limits` (dataclass) | New | Every waiting time and limit | - | all of `engine` |

### `pieces.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `choose_piece_size` | New | 256 KB to 16 MB, normally 4 MB | file size, connections → size | `_in_pieces` |
| `split_file` | New | Cuts the file into pieces | file size, piece size → pieces | `_in_pieces` |
| `PieceState` (enum) | New | Waiting, fetching, writing, done | - | `PieceBoard` |
| `Attempt` (dataclass) | New | One worker fetching one piece | - | `next_attempt` |
| `Attempt.stop` | New | Ends an unwanted request at once | none | `claim` |
| `Attempt.seconds_left` | New | Estimates the time to the end | time → seconds | `_find_stuck` |
| `_Record` (dataclass) | New | State, attempts and failures of a piece | - | `PieceBoard` |
| `PieceBoard` | New | Hands out pieces, accepts each one once | pieces, limits, function giving working networks | `_in_pieces` |
| `PieceBoard.next_attempt` | New | Waits for a piece for this network | name, speed → `Attempt` | `_work` |
| `PieceBoard._take_waiting` | New | Takes a suitable piece from the queue | name → piece or `None` | `next_attempt` |
| `PieceBoard._untried_networks` | New | Working networks where it has not failed | record → names | `_take_waiting`, `count_failure` |
| `PieceBoard._find_stuck` | New | A piece we would finish sooner than its network | name, speed → piece or `None` | `next_attempt` |
| `PieceBoard._wait_for_work` | New | Short wait for the queue | none | `next_attempt` |
| `PieceBoard.claim` | New | Accepts one result and stops the other | attempt → yes/no | `_try_piece` |
| `PieceBoard.finish` | New | Marks a piece as written | attempt | `_store` |
| `PieceBoard.release` | New | Ends an attempt; an undone piece goes back | attempt | `_try_piece`, `_work` |
| `PieceBoard.avoid` | New | Prefers another network for this piece | attempt | `_note_failure` |
| `PieceBoard.count_failure` | New | Counts, and gives up at the limit | piece | `_note_failure`, `_network_is_fine` |

### `tasks.py`, `storage.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `finish_first` | New | Waits for a task even when cancelled, then passes the cancellation on | task → its result | `_in_thread`, `open_part_file`, `_try_piece`, `_complete`, `_receive`, `_write` |
| `StorageError` | New | A disk or folder problem | text | `_explain`, `create_part_file` |
| `ChecksumMismatchError` | New | The complete file is not the expected one | text | `verify_checksum` |
| `PartFile` (dataclass) | New | Open file, its path and the wanted name | - | `create_part_file` |
| `_explain` | New | Turns a disk error into a clear text | `OSError` → `StorageError` | the storage functions |
| `numbered_name` | New | `file (1).iso` and so on | name, number → name | `create_part_file`, `publish` |
| `create_part_file` | New | Checks free space, creates the file | folder, name, size → `PartFile` | `open_part_file`, in a thread |
| `write_at` | New | `os.pwrite` until everything is written | part, data, offset | `_store`, `_write`, in a thread |
| `cut_to` | New | Empties the file for a new start | part, size | `_receive`, in a thread |
| `publish` | New | Gives the file its real name | part → path | `_complete`, in a thread |
| `delete_unfinished_part` | New | **The only place that gives up a partial download**; milestone 4 changes it for resume | part | `_abandon`, in a thread |
| `_in_thread` | New | Runs a function in a thread to its end | function, arguments → result | `open_part_file`, `_abandon`, `verify_checksum` |
| `open_part_file` | New | Creates the file; deletes it after an error | folder, name, size → `PartFile` | `_in_pieces`, `_in_one_go` |
| `_abandon` | New | Deletes and closes | part | `open_part_file` |
| `parse_checksum` | New | Reads `sha256:<hex>` | text → `Checksum` | `cli._checksum` |
| `verify_checksum` | New | Reads the file in steps and compares | part, checksum | `_complete` |

### `stats.py`, `member.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `SmoothedSpeed` | New | Moving average of the speed | clock | `NetworkStats` |
| `SmoothedSpeed.add` | New | Adds received bytes | count | `add_bytes` |
| `SmoothedSpeed.read` | New | The speed now | none → bytes per second | `Download.progress` |
| `SmoothedSpeed._update` | New | Closes a sample after half a second | none | `add`, `read` |
| `NetworkStats` (dataclass) | New | Bytes, pieces, speeds | - | `Member` |
| `NetworkStats.extra_bytes` (property) | New | Received, but not in the file | none → bytes | `Download.progress` |
| `NetworkStats.add_check` | New | Counts what the link check read | count | `_may_join` |
| `NetworkStats.add_bytes` | New | Counts bytes as data used | count | `fetch_piece`, `BodyReader.read`, `add_check` |
| `NetworkStats.add_piece` | New | Counts a piece, updates the speed of one connection | size, seconds | `_store`, `WholeDownload.run` |
| `NetworkStatus` (enum) | New | The states shown to the user | - | `Member` |
| `Member` (dataclass) | New | One network during the whole download | - | `_run`, `_apply` |
| `Member.join`, `Member.leave` | New | Start and stop the clock of a network | none | `NetworkDownload.run`, `WholeDownload.run`; `leave` also by `_apply` |
| `Member.joined_seconds` | New | How long it took part | none → seconds | `leave`, `average_speed`, `WholeDownload.run` |
| `Member.average_speed` | New | Received bytes for each second it took part | none → bytes per second | `Download.progress` |
| `Member.is_paused` | New | Did the server ask it to wait? | none → yes/no | `is_working`, `_work`, `_wait_while_paused`, `_stop_if_hopeless` |
| `Member.is_working` | New | Joined, not paused, no recent failure | none → yes/no | `_working` |
| `Member.pause` | New | Waits, for `Retry-After` | seconds | `_wait_after`, `_may_join` |
| `Member.add_failure` | New | Counts failures in a row | start time → count | `_wait_after` |
| `Member.refuse` | New | Stops it for this download | text | `run`, `_may_join` |
| `backoff` | New | 1, 2, 4... up to 30 seconds | failures, limits, spread → seconds | `_wait_after`, `_use_network` |

### `reply.py`, `fetch.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `FailureKind` (enum) | New | What went wrong with a request | - | `RequestFailedError` |
| `RequestFailedError` | New | A request that may work later or elsewhere | kind, text, seconds | `reply`, `fetch`, `address`, `whole` |
| `parse_retry_after` | New | Reads seconds or a date | header → seconds or `None` | `_check_status`, `_usable_address`, `_may_join`, `_renew` |
| `_version` | New | The version in a reply | headers, size → `FileVersion` | `check_piece_reply`, `_check_full_reply`, `check_whole_reply` |
| `_stop_if_changed` | New | Raises if the version differs | two versions | the same three |
| `_is_encoded` | New | Is the body compressed? | headers → yes/no | the same three |
| `_bad` | New | Builds a `BAD_REPLY` failure | text → error | the same three |
| `_check_status` | New | Busy server or expired address | status, headers | `check_piece_reply`, `check_whole_reply` |
| `check_piece_reply` | New | Accepts only the exact piece | response, piece, version | `fetch_piece` |
| `_check_full_reply` | New | A 200 reply: changed file or failed piece | headers, version | `check_piece_reply` |
| `check_whole_reply` | New | Checks a reply with the whole file | response, version, html → size | `_receive` |
| `SupersededError` | New | The request was not needed any more | - | `fetch_piece` |
| `explained_errors` | New | Turns network errors into `RequestFailedError` | none | `fetch_piece`, `_use_network` |
| `BodyReader` | New | Reads chunks of at most 64 KB | response, timer, limits, counter | `fetch_piece`, `_receive` |
| `BodyReader.read` | New | The next chunk; moves the time limit | none → bytes | `fetch_piece`, `_receive` |
| `BodyReader._check_speed` | New | Treats a trickle as a stall | none | `read` |
| `open_reply` | New | Sends a request, always closes the reply | session, address, headers → response | `fetch_piece`, `_receive` |
| `fetch_piece` | New | Downloads and checks one piece | session, address, attempt, version, limits → bytes | `_try_piece` |

### `address.py`, `network.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `NetworkRefusedError` | New | This network may not have the file | text | `_usable_address`, `WholeDownload._renew` |
| `Address` (dataclass) | New | An address, and whether it has worked | - | `AddressBook` |
| `AddressBook` | New | The current address of one network, with a lock | original, current, version, limits | `_download` |
| `AddressBook.renew` | New | Follows the original link again, once at a time | session, failed address | `_recover` |
| `AddressBook._ask` | New | Sends that request with a time limit | session → `Reply` | `renew` |
| `_usable_address` | New | Checks the answer | reply, version → address | `renew` |
| `_NetworkLeftError` | New | Too many failures in a row | text | `_wait_after` |
| `PieceJob` (dataclass) | New | Board, file, connections, limits | - | `_in_pieces` |
| `NetworkDownload` | New | All workers of one network | platform, interface, member, job, addresses, version | `_download` |
| `NetworkDownload.run` | New | Runs until this network must stop | none | `_download` |
| `NetworkDownload._run_workers` | New | Opens the session, starts the workers | none | `run` |
| `NetworkDownload._work` | New | One worker: take, fetch, recover | session | `_run_workers` |
| `NetworkDownload._wait_while_paused` | New | Respects `Retry-After` | none | `_work` |
| `NetworkDownload._try_piece` | New | Fetches, claims and stores; always releases | session, attempt, address → failure or `None` | `_work` |
| `NetworkDownload._store` | New | Writes in a thread, then marks as done | attempt, data | `_try_piece` |
| `NetworkDownload._network_is_fine` | New | A good reply came, so earlier breaks count | address | `fetch_piece` |
| `NetworkDownload._note_failure` | New | Decides if a failure counts for the piece | attempt, address, kind | `_try_piece` |
| `NetworkDownload._recover` | New | Renews the address or waits | session, failure, attempt, address | `_work` |
| `NetworkDownload._wait_after` | New | Increasing waits; leaves at the limit | failure, start time | `_recover` |
| `_first_text` | New | The text of the first error in a group | group → text | `run` |

### `supervisor.py`, `whole.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Supervisor` | New | Owns the tasks of all networks | platform, address, version, job, members, first replies | `_in_pieces` |
| `Supervisor.run` | New | Returns when all pieces are on disk | none | `_in_pieces` |
| `Supervisor._watch` | New | Lists the networks every second | group | `run` |
| `Supervisor._apply` | New | Starts and cancels network tasks | interfaces, group | `_watch` |
| `Supervisor._serve` | New | Checks, downloads, checks again later | interface, member, reply, old task | `_apply` |
| `Supervisor._may_join` | New | Same file, and ranges work? | member, reply → yes/no | `_serve` |
| `Supervisor._download` | New | Runs one `NetworkDownload` | interface, member, reply | `_serve` |
| `Supervisor._stop_if_hopeless` | New | Ends when no network is left | none | `_watch` |
| `WholeDownload` | New | One connection, no pieces | platform, address, checks, members, part, limits | `_in_one_go` |
| `WholeDownload.run` | New | Tries the networks in order | none | `_in_one_go` |
| `WholeDownload._use_network` | New | Retries on one network | check, member | `run` |
| `WholeDownload._find` | New | Is it still connected? | name → interface | `_use_network` |
| `WholeDownload._try_once` | New | Opens a session for one try | interface, member, address, version | `_use_network` |
| `WholeDownload._renew` | New | Follows the link again before a retry | session → address | `_try_once` |
| `WholeDownload._receive` | New | Reads the file from its start | session, address, member, version | `_try_once` |
| `WholeDownload._write` | New | Writes 1 MB in a thread | data | `_receive` |

### `downloader.py`, `command.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `LinkRefusedError` | New | The link check found no file | report | `_run` |
| `DownloadResult`, `NetworkProgress`, `Progress` (dataclasses) | New | What is shown to the user | - | `Download` |
| `ChosenNetworks` | New | Hides networks the user did not choose | source, names | `_only` |
| `ChosenNetworks.list_interfaces` | New | The filtered list | none → interfaces | `check_link`, `_watch`, `_find`, `_report_missing` |
| `_only` | New | A platform with only some networks | platform, names → platform | `_run`, `_in_pieces` |
| `_has_ranges` | New | Can it send parts of a known size? | check → yes/no | `_run` |
| `Download` | New | One download | platform, request, limits, function for messages | `get_file` |
| `Download.progress` | New | A picture of this moment | none → `Progress` | `get_file`, `keep_showing` |
| `Download.run` | New | Gives the result or one clear error | none → `DownloadResult` | `get_file` |
| `Download._run` | New | Link check, then pieces or one go | none → `DownloadResult` | `run` |
| `Download._report_missing` | New | Names chosen networks that are away | names | `_run` |
| `Download._in_pieces` | New | Sets up the board and the supervisor | report, address, checks → path | `_run` |
| `Download._working` | New | Names of working networks | none → names | `PieceBoard._untried_networks` |
| `Download._in_one_go` | New | Sets up `WholeDownload` | report, address → path | `_run` |
| `Download._complete` | New | Checksum, then the real name | part → path | `_in_pieces`, `_in_one_go` |
| `format_size` | New | `1.5 KB` | bytes → text | `_network_line`, `format_progress`, `format_network_totals`, `_summary` |
| `_network_line` | New | One network as text | progress, width → text | `format_progress` |
| `format_progress` | New | All progress lines | `Progress` → lines | `show` |
| `ProgressPrinter` | New | Redraws a screen, or writes plain lines | - | `get_file` |
| `ProgressPrinter.tell` | New | Prints a message | text | `Download`, `get_file` |
| `ProgressPrinter.show` | New | Prints the progress | `Progress` | `keep_showing`, `get_file` |
| `ProgressPrinter._erase` | New | Removes the old progress from a screen | none | `tell`, `show` |
| `ProgressPrinter.keep_showing` | New | Shows it again and again | download | `get_file` |
| `format_network_totals` | New | The final line of each network, and the extra bytes | networks → lines | `get_file` |
| `_summary` | New | The last lines | result, seconds → text | `get_file` |
| `get_file` | New | Runs the download and the display together | platform, request | `run_get` |
| `run_get` | New | Prints errors and gives the exit code | platform, request → exit code | `cli.main` |

### `cli.py`, `probe/`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Command` (enum) | Changed | Now has `GET` | - | `build_parser`, `main` |
| `_connections`, `_network_names`, `_checksum` | New | Check the options | text → value | the parser |
| `_add_get` | New | Adds `get` and its options | subparsers | `build_parser` |
| `build_parser` | Changed | Calls `_add_get` | none → parser | `main` |
| `main` | Changed | Runs `run_get` for `get` | arguments → exit code | the `splice` command |
| `check_network` | Changed | Renamed from `_check_network` | as before | `check_link`, `_serve` |
| `shorten` | Changed | Renamed from `_shorten`; has a limit | name, bytes → name | `_sanitise`, `numbered_name` |

### Tests
- `engine_fakes.py`: `FileServer` can misbehave; `downloading` and `check_saved`
  download from it and compare SHA-256.
- `test_pieces.py`: sizes, duplicates, moving a piece to another network, giving up.
- `test_storage.py`: short writes, full disk, existing files, cancellation, checksum.
- `test_fetch.py`: wrong replies, changed files, an unread 200 reply, stalls.
- `test_download.py`: pieces out of order, lost and new networks, dropped
  connections, a slow last piece, all networks lost, which failures count, expired
  addresses, a server without ranges.
- `test_get_command.py`: output, options, no secrets.
- `test_stress.py`: 200 small downloads with random trouble; every write is recorded.
- `test_lab.py`: three real interfaces, unplugging, plugging in, a small stress test.

## 4. Flow
1. `main` calls `run_get`, then `get_file` starts `keep_showing` and `Download.run`.
2. `_run` calls `check_link`. Without ranges, `_in_one_go` runs `WholeDownload` and
   continues at step 7.
3. `_in_pieces` calls `choose_piece_size` and `split_file`, fills the queue of a
   `PieceBoard`, and creates the file with `open_part_file`.
4. `Supervisor.run` starts `_watch`. Every second `_apply` starts a `_serve` task for
   each new network and cancels the task of each lost one.
5. `_serve` calls `_may_join`, then `NetworkDownload.run` starts the workers. Each one
   repeats: `next_attempt`, `fetch_piece`, `claim`, `_store` (with `write_at` in a
   thread), `finish`, `release`.
6. After a failure `_note_failure` decides if it counts for the piece, `release` puts
   the piece back, and `_recover` renews the address or waits.
7. After the last piece, `_complete` calls `verify_checksum` and `publish`.

## 5. Decisions
- **No lock for pieces.** `claim` has no `await`, so the event loop cannot switch to
  another worker in the middle. The only `asyncio.Lock` is in `AddressBook`, because
  renewing an address waits for the server.
- **A piece is kept in memory until it is checked.** Then only the accepted copy is
  written. The cost is at most one piece (up to 16 MB) for each connection.
- **Two levels of `TaskGroup`.** An error inside a network's group stops only that
  network. An error that must end everything, such as a full disk, is not caught
  there and cancels all.
- **Threads** do everything on disk: free space, creating, `pwrite`, `fsync`, rename,
  checksum and delete. A thread cannot be cancelled, so `finish_first` waits for it.
- **What counts towards the 10 failures of a piece:** wrong replies, and broken
  connections if the network later proves to be fine. A lost network, a cancelled
  task, a stopped duplicate, 429, 503 and a missing connection do not count. The
  download gives up only when every working network has failed on the piece.
- **Changed files.** Size and strong ETag are compared on every reply; without a
  strong ETag, size and Last-Modified. An unexpected 200 for the same file is a failed
  piece, and its body is not read. A web page is no proof of a change, because it may
  be the login page of a Wi-Fi network.
- **The "best" single network** is the first one in the route order of Linux. No speed
  is known before the download.
- **Existing files are never replaced.** The new file gets a number. The final name is
  first reserved with an empty file, because `rename` would replace silently.
- **The `.part` file is deleted** after a failure or Ctrl+C. After a wrong checksum it
  is kept and its path is shown. If Ctrl+C comes during the very last step, the
  rename, the complete file stays.
- **Data used** counts body bytes, also of failed and duplicate pieces. HTTP headers,
  encryption and lookups are not included, so a phone bill can show a little more.
- **The final totals** show the bytes that are in the file, so the shares add up to
  100%. Duplicated and retried bytes are shown apart. The average speed uses all
  received bytes and only the time that the network took part.
- **The stress test was tested too.** With `claim` broken on purpose it reported a
  piece that was written twice. Its random choices can be repeated with the printed
  seed, but the timing of the system cannot.
- **Not tested:** a real internet server, HTTPS downloads, real phones, files above
  4 GB.
