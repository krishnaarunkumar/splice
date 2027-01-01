# Milestone 6: the dashboard

Parts 1 to 8 are built: what the API was missing for the design, serving the built page, the
development page, the base of the dashboard with its live connection, the glass window while
downloading, the endings with the buttons of a file, the link checker with its scene,
and a final review.
The page of the link checker needed no Python code. Its scene needed two small additions.

## 1. Summary
Every finished file is now read once more before it gets its final name, also without a checksum.
This gives its SHA-256, from which the dashboard will draw the picture of the file. The result of the
checksum, the SHA-256 and the time of completion are kept in the database and sent by the API. Live
updates now also say how many bytes of each running piece have arrived, for every network that
fetches it. `make build` puts the built page into the Python package, and the server shows it to
logged-in browsers.

`make dev` can now use the API. No Python code was changed for this.

The new command `splice add LINK` gives a download to the running server from a terminal. The page shows
it live, as if it was started there.

A network now keeps its number and its colour in a download until that ends. Both are in the database, so a
pause or a restart of the server does not change them.

Between parts 2 and 3, an older bug was fixed: a kill in the last moment could leave an empty file with
the right name, and the download became `test (1).bin`. Splice no longer creates an empty file.

The server now sends the answer of each network during a link check, as soon as it comes. It also says which
colour a new download would give each connected network, so the lanterns of the link checker have the right ones.

A link check that gets no answer now says why: a dead network, a DNS problem, a server that is down or a slow
server. Before, a silent DNS server was reported as "name was not found" or "No answer in time".

The final review changed one thing in Python: after a match with MD5 or SHA-1, the command says "Matches the MD5
checksum" and no longer "Verified".

## 2. Files
All are in `src/downloader/`. `api/static.py`, `api/add.py`, `netif/stage.py`, `netif/landmarks.py` and `probe/cause.py` are new, and the others were changed.

| File | Why |
| --- | --- |
| `engine/storage.py` | Reads the file once for the SHA-256 and the checksum of the user; gives it its final name without an empty file |
| `engine/local.py`, `engine/local_linux.py` | A thread can lower its own priority; a rename that never replaces a file |
| `engine/pieces.py` | Progress inside a piece, and the whole piece map as one value |
| `engine/resume.py` | Gives the piece map of a stopped download in the same form; knows a file that has both names |
| `engine/actions.py` | Cancel deletes no empty file any more |
| `engine/downloader.py` | Always reads the file at the end; gives the piece map |
| `engine/whole.py` | Remembers which network delivered a file in one go |
| `engine/manager.py` | Passes the piece map on |
| `engine/command.py` | Says "Reading the file for its fingerprint" if nothing is compared, and does not call a file verified after MD5 or SHA-1 |
| `engine/states.py` | Only a comment: when `completed` can follow `downloading` |
| `store/migrations.py` | Migration 4: `sha256`, `checksum_result` and `completed_at` |
| `store/models.py`, `store/downloads.py` | Keep and load these three |
| `store/migrations.py`, `store/models.py`, `store/networks.py` | Migration 5: the seat of each network in a download, and the colour that a network had last |
| `engine/member.py`, `engine/downloader.py`, `engine/supervisor.py`, `engine/whole.py` | A network gets its seat when it joins, before its first piece |
| `api/output.py`, `api/routes.py`, `api/updates.py` | Send the new fields |
| `probe/checker.py`, `api/routes.py`, `api/updates.py`, `api/server.py` | Tell the open pages each answer of a link check |
| `store/networks.py`, `api/networks.py`, `api/output.py` | Say which colour a new download would give a network |
| `netif/stage.py`, `netif/session.py` | Remember how far a request got |
| `netif/landmarks.py`, `netif/source.py`, `netif/platform_linux.py` | Test a network without DNS |
| `netif/resolver.py` | Tells an unknown name from a DNS server that does not answer |
| `netif/reachability.py` | `splice networks` and the dashboard say the same causes |
| `probe/cause.py`, `probe/request.py`, `probe/models.py`, `probe/checker.py`, `probe/verdict.py` | Find the cause and say it |
| `api/static.py` | Finds and loads the built dashboard |
| `api/page.py`, `api/server.py` | Serve it. The short pages for strangers explain the login in steps and have a style |
| `api/add.py`, `cli.py` | The command `splice add` |
| `api/access.py` | The security policy allows the files of the page, and nothing else |

`Makefile` copies `web/dist` to `static/`, and builds a wheel and the binary with it. `.gitignore` leaves
this copy out. `web/vite.config.ts` passes the API calls of the development page to the server.

The lab (`scripts/lab/inside.sh`) can now cut a network (`cut`), silence its DNS (`mute-dns`) and undo both (`repair`).

Tests: `test_cause.py`, `test_fingerprint.py`, `test_piece_progress.py`, `test_static.py`, `test_dev_page.py`, `test_add_command.py`
and `test_kill_steps.py` (with its program `kill_steps.py`) are new. `Dashboard`, the page of the tests,
moved from `test_live.py` to `api_fakes.py`. Documents: `api.md`, `design.md`, `README.md` and the older
milestone files that named changed functions.

## 3. Functions

### `engine/storage.py`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `read_fingerprint` | New, replaces `verify_checksum` | Reads the file once, in steps, and refuses a wrong checksum | part, checksum or `None`, disk, function for progress → SHA-256 | `Download._complete` |
| `_in_thread_of` | New | Runs one step in a given thread, to its end | executor, function, number → result | `read_fingerprint` |
| `find_free_name` | New, replaces `reserve_name` | The next name that is free. Creates nothing | part, first number → path, number | `Download._publish` |
| `move_to_free_name` | New, replaces `move_to_reserved` | Renames the part file, and explains errors | part, path, disk → done, or name taken | `Download._publish` |
| `remove_second_name` | New | Removes the `.part` name if it is the same file as the finished one | two paths | `Download._finish_without_network` |
| `_compare` | New | Raises `ChecksumMismatchError` with both values | checksum, found digits | `read_fingerprint` |

`WEAK_CHECKSUMS` (new) holds the names of SHA-1 and MD5, as they are shown. `_verdict` uses it.

### `engine/local.py` and `engine/local_linux.py`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Disk.lower_priority` (protocol), `LinuxDisk.lower_priority` | New | Gives the calling thread the lowest priority | none | the thread of `read_fingerprint`, when it starts |
| `Disk.move_to_free_name` (protocol), `LinuxDisk.move_to_free_name` | New | Renames, but never replaces a file | two paths → done, or name taken | `storage.move_to_free_name` |
| `_rename_to_free_name` | New | `renameat2` with `RENAME_NOREPLACE` | two paths | `LinuxDisk.move_to_free_name` |
| `_link_to_free_name` | New | The second way: a hard link, then the old name is removed | two paths | `LinuxDisk.move_to_free_name` |

Removed: `remove_placeholder`.

### `engine/pieces.py` and `engine/resume.py`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `PieceProgress` (dataclass) | New | Piece, network and received bytes | - | `PieceBoard.fetching` |
| `PieceMap` (dataclass) | New | All pieces, their size and the progress, at one moment | - | `Download.piece_map`, `show_part` |
| `PieceBoard.fetching` | New | The running attempts that are still wanted | none → list of `PieceProgress` | `Download.piece_map` |
| `show_part`, `Existing.show` | Changed | Give a `PieceMap` instead of a list | `PartRecord`, networks by piece → `PieceMap` | `DownloadManager.piece_map`, `Existing.show`; `Download.piece_map` |
| `was_moved` | Changed | Also true if the file has both names | `PartRecord`, final path → yes/no | as before |

### `engine/downloader.py`, `engine/whole.py`, `engine/manager.py` and `engine/command.py`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Members` | Changed | Is made with the `NetworkStore` and the ID of the download | - | `Download`, `restore_members` |
| `Members.restore` | Changed, now async | Adds all networks of earlier runs, also those with a seat but no usage | list of `Usage` | `restore_members` |
| `Members.join` | New | Gives a seat to each member that has none | members | `Download._take_part`, `Supervisor._apply`, `WholeDownload.run` |
| `Members.keep_only` | New | Removes the members that take no part. One with a seat stays | members | `Download._take_part` |
| `Member` (dataclass) | Changed | New field `seat` | - | `Members` |
| `Download._take_part` | New | Says which networks may work on the file, and lets them join | members, connected members | `_in_pieces`, `_in_one_go` |
| `Supervisor._apply`, `WholeDownload.run` | Changed | A network that is connected later joins at once | as before | as before |
| `Progress` (dataclass) | Changed | New field `has_checksum` | - | `Download.progress`, `format_progress` |
| `NetworkProgress` (dataclass) | Changed | New fields `recognised` (false if only the interface name is known) and `seat` | - | `progress_of`, `_progress_fields` |
| `progress_of` | Changed | Fills both | as before | as before |
| `Download.piece_map` | Changed, was `pieces` | Also the piece size and the progress | none → `PieceMap` | `DownloadManager.piece_map` |
| `Download._in_one_go` | Changed | Records the complete file as one piece | report, link, members → path | `_run` |
| `Download._complete` | Changed | Always reads the file, then publishes it | part → path | `_in_pieces`, `_in_one_go`, `_finish_without_network` |
| `Download._finish_without_network` | Changed | Also removes the old name of a file that has both | none → path or `None` | `_run` |
| `Download._publish` | Changed | Records the SHA-256 with the final name, then moves the file there. If the name is taken, it tries the next one | part, SHA-256 → path | `_complete` |
| `WholeDownload.run` | Changed | Remembers the network that delivered the file, in `network` | none | `_in_one_go` |
| `DownloadManager.piece_map` | Changed, was `pieces` | Gives a `PieceMap` | ID → `PieceMap` | `Routes.show`, `LiveUpdates._show` |
| `format_progress` | Changed | Other words if there is no checksum | `Progress` → lines | `ProgressPrinter.show` |
| `_verdict` | Changed | "Verified" only for SHA-256 and SHA-512. For the others "Matches the MD5 checksum" or the same with SHA-1 | `DownloadResult` → text | `_summary` |

### `store/`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `ChecksumResult` (enum) | New | `matches`, `wrong`, `not_given` | - | `DownloadRecord`, `DownloadStore` |
| `DownloadRecord` (dataclass) | Changed | New fields `sha256`, `checksum_result`, `completed_at` | - | `_record` |
| `Seat` (dataclass) | New | `number` and `look` of a network in one download. `color` and `pattern` are made from `look` | - | `NetworkStore`, `Member` |
| `_seats` | New | Reads the seats of a download | connection, ID → seats by network | `NetworkStore.seats`, `_give_seat` |
| `_last_looks` | New | The last look of every network | connection → looks by network | `_give_seat`, `expected_seats` |
| `_next_seat` | New | The seat beside those that are taken | network, seats, last looks → `Seat` | `_give_seat`, `expected_seats` |
| `_keeps` | New | Says if a network keeps this look for the next download | seat, wanted look → yes or no | `_give_seat`, `expected_seats` |
| `choose_look` | New | The last look of the network if it is free. Otherwise the free colour that the fewest others had last, and then a pattern | wanted look, taken looks, looks of others → look | `_next_seat` |
| `_give_seat` | New | Finds the seat of a network, or makes the next one | connection, ID, network → `Seat` | `NetworkStore.join` |
| `NetworkStore.join` | New | Gives seats to several networks in one transaction, the longest known first | ID, networks → seats by network | `Members.join` |
| `NetworkStore.expected_seats` | New | What `join` would give in a new download now. Changes nothing | networks → seats by network | `NetworkWatch.views` |
| `NetworkStore.seats` | New | All seats of a download | ID → seats by network | `Members.restore` |
| `_now` | New | The time in UTC as text | none → text | `add`, `complete` |
| `DownloadStore.change_state` | Changed | Records `wrong` with that error, and clears the result with every other change | ID, state, error, code | as before |
| `DownloadStore.record_as_one_piece` | New | Gives a file that came in one go its size and one piece | ID, size, network | `Download._in_one_go` |
| `DownloadStore.set_final_path` | Changed | Also records the SHA-256 | ID, path, SHA-256 | `Download._publish` |
| `DownloadStore.complete` | Changed | Also records the result and the time | ID | `_publish`, `_finish_without_network` |
| `DownloadStore.set_part`, `DownloadStore.cancel` | Changed | Also forget the SHA-256 and the result | as before | as before |

### `api/`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `download_fields` | Changed | Three new fields. `sha256` only if completed | `DownloadView` → JSON | as before |
| `_progress_fields` | Changed | Also sends `recognised`, `number`, `color` and `pattern` for each network of a download | as before | as before |
| `NetworkView` (dataclass) | Changed | New field `seat`, `None` if not connected | - | `NetworkWatch.views` |
| `NetworkWatch.views` | Changed | Also asks for the expected seats | none → list of `NetworkView` | as before |
| `network_fields` | Changed | Also sends `color` and `pattern` | `NetworkView` → JSON | as before |
| `check_fields` | Changed, was `_check_fields` | One network of a link check | `NetworkCheck` → JSON | `link_fields`, `Routes.check_link` |
| `Routes` | Changed | Also gets `announce`, which tells every open page | - | `open_server` |
| `Routes.check_link` | Changed | With `watch`, its inner function `tell` announces each answer | request → reply | `POST /api/link-check` |
| `LiveUpdates.announce` | New | Sends a message without a number to the pages that have their snapshot | kind, content | `Routes.check_link` |
| `map_fields` | New | `piece_count`, `piece_size` and `fetching` | `PieceMap` → JSON | `Routes.show`, `LiveUpdates._show` |
| `Routes.show`, `LiveUpdates._show` | Changed | Use `map_fields` | as before | as before |
| `StaticFile`, `StaticFiles` (dataclasses) | New | One file with its type; the page and its files by name | - | `load_static`, `Pages` |
| `built_folder` | New | The folder `static` inside the package | none → folder | `open_server` |
| `load_static`, `_read` | New | Load the whole page into memory; one file | folder → `StaticFiles`; file → `StaticFile` | `open_server`; `load_static` |
| `open_server` | Changed | Loads the page in a worker thread. `dashboard` is another folder, for tests | as before | as before |
| `Pages` | Changed | Also gets the `StaticFiles` | access, live, files | `open_server` |
| `Pages.home` | Changed | The dashboard, or how to log in, or how to build it | request → page | `GET /` |
| `Pages.style` | New | The style of the short pages, without login | request → CSS | `GET /login.css` |
| `Pages.asset` | New | One script, style or font | request → file | `GET /assets/{name}` |
| `_file` | New | A reply with the right type | `StaticFile` → reply | `home`, `asset` |
| `running_port` | New, a part of `new_link` | The port of the server in another terminal, or an error that says how to start it | local → port | `new_link`, `_logged_in` |
| `new_link` | Changed | Uses `running_port` | as before | as before |
| `AddRequest` (dataclass) | New | What `splice add` was asked for. `None` means the settings of the server | - | `main`, `add_download` |
| `AddRequest.body` | New | The same as the JSON of the API. The folder becomes a full path | none → JSON | `add_download` |
| `_logged_in` | New | A login of its own, which ends after the request | local → HTTP session | `add_download` |
| `add_download` | New | Sends `POST /api/downloads` and explains a refusal | local, request → ID | `_add` |
| `_add`, `run_add` | New | Print the ID; give the exit code | local, request → exit code | `run_add`; `main` |

### `probe/checker.py`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `OnAnswer` (type) | New | A function that gets one `NetworkCheck` | - | `check_link` |
| `check_link` | Changed | `on_answer` gets each network when it is ready, from the inner function `check` | as before, `on_answer` → `LinkReport` | as before |

### `netif/` and `probe/`: the cause of no answer
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Stage` (enum), `Progress` (dataclass) | New | How far a request got: looking up, connecting, connected | - | `stage_tracing`, `Trace`, `check_internet` |
| `_note` | New | Records a stage, if the request asked for it | context, stage | `stage_tracing` |
| `stage_tracing` | New | Listens to the steps of aiohttp | none → `TraceConfig` | `open_session` |
| `_accepts` | New | Says if one address accepts a connection | binder, name, address → yes or no | `reaches_internet` |
| `reaches_internet` | New | Says if any landmark accepts a connection | platform, interface → yes, no or `None` | `find_cause`, `_compare_with_landmarks` |
| `SocketAddress` (type), `Platform.landmarks` | New | The addresses to test with | - | `reaches_internet` |
| `linux_platform` | Changed | Sets the landmarks | include virtual, landmarks → `Platform` | as before |
| `NameNotFoundError` | New | A DNS server answered that there is no such name | - | raised by `InterfaceResolver.resolve` |
| `_compare_with_landmarks` | New | Adds to the reason if the network itself works | platform, interface → text or `None` | `check_internet` |
| `request_check`, `check_internet` | Changed | Say which step was too slow | as before, and a `Progress` | as before |
| `Outcome` (enum) | Changed | New: `NOT_CONNECTED`, `NAME_NOT_FOUND`, `NO_INTERNET`. `TIMED_OUT` now means a slow server only | - | as before |
| `Trace` (dataclass) | Changed | New field `progress` | - | as before |
| `after_redirect` | New | Puts "The server redirected, but then" before a message | text → text | `failure`, `find_cause` |
| `out_of_time` | New | The reply for a timeout, from the stage | trace → `Reply` | `_request`, `check_network` |
| `_lookup_failed`, `_connection_failed` | New | The reply for these errors | trace, error → `Reply` | `_request` |
| `find_cause` | New | Tests the network if the reply leaves the cause open | platform, interface, reply → `Reply` | `check_network` |
| `check_network` | Changed | Finds the cause after the last try | as before | as before |
| `_no_answer` | New | One text if all networks have the same problem | outcomes → explanation, next step | `_no_file` |

### `cli.py`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Command.ADD`, `_add_add` | New | The command and its options | parsers | `build_parser` |
| `main` | Changed | Calls `run_add` | as before | as before |

**Tests**
- `test_fingerprint.py`: every algorithm and none, a wrong checksum, what a page sees meanwhile,
  another download beside it, pausing and continuing with and without range requests.
- `test_piece_progress.py`: a slow network fills its pane in small steps, a received piece that is not
  saved is not full, two networks that race, a pause.
- `test_static.py`: the types of the files, the security policy, strangers, addresses that try to leave the
  folder, a missing build, and finding the folder from anywhere.
- `test_kill_steps.py`: a real process is killed before and after every step of finishing, for both ways of
  renaming, and once more while it continues. Each case also runs with a user who takes the name after the
  kill. Another test fails if a new step is missing in the list.
- `test_dev_page.py`: the real Vite in front of a real server. Its page can read, change and listen. Other
  sites, addresses that look alike, outside names and strangers are refused, and the server itself still
  refuses the address of Vite.
- `test_add_command.py`: the server downloads what the command sends, its login stops working at once and the
  page stays logged in, refusals are explained, and a missing server.
- `test_live.py`: one network answers, and its message comes while the other one still waits. Without `watch`
  nothing is sent.
- `test_store.py` and `test_api.py`: the expected colours are exactly those that the next download gives.
- `test_get_command.py`: a match with MD5 or SHA-1 is named, and the word "Verified" is not there.
- New cases in `test_api.py`, `test_pieces.py`, `test_store.py`, `test_resume.py`, `test_storage.py` and
  `test_get_command.py`.

## 4. Flow
**The end of a download**
1. `_complete` changes the state to `verifying` and calls `read_fingerprint`.
2. This starts a thread, which calls `lower_priority` first. It reads 8 MB at a time. After each step
   `_show_verified` remembers the number of bytes, which the live updates send.
3. If there is a checksum, `_compare` checks it. If it is wrong, `_stopped` records `failed`, and
   `change_state` records `wrong` with it.
4. Otherwise `_publish` syncs the file. `find_free_name` chooses a name, and `set_final_path` records it
   together with the SHA-256. Then `move_to_free_name` renames the file. If somebody took the name
   meanwhile, this begins again with the next one.
5. `complete` records the result and the time.

**After a kill during these steps**
1. `_finish_without_network` calls `was_moved`: is the file with the recorded final name ours? The inode
   and the size must be right, and a `.part` file may only be there if it is the same file.
2. If so, only the last steps are left. `remove_second_name` removes the `.part` name if it is still there.
3. If not, the file still has its `.part` name. It is read again and gets the next free name.

**Progress inside a piece**
1. `fetch_piece` counts each chunk in `Attempt.received`, as before.
2. Four times a second `LiveUpdates._show` calls `DownloadManager.piece_map`. For a running download,
   `PieceBoard.show` and `PieceBoard.fetching` are called without an `await` between them, so they fit
   together.
3. `_download_changes` sends `fetching` if it is not the same as before.

**A network joins a download**
1. `Members.find` gives the member of the connected network, as before.
2. `Members.join` calls `NetworkStore.join`. In one transaction, `_give_seat` looks for the seat of this network.
   If there is none, it takes the next number, and `choose_look` chooses the colour.
3. Only then the network asks for pieces. If it is unplugged now, its member stays, as `disconnected`.
4. After a pause or a restart, `restore_members` loads the usage and `Members.restore` adds the seats.

**The answers of a link check**
1. The page makes up a `watch` and sends it with the link to `Routes.check_link`.
2. `check_link` in `probe/checker.py` asks every network in a task of its own. Each calls `on_answer` when it is ready.
3. `tell` gives the answer to `LiveUpdates.announce`, and every open page gets a `link_answer`.
4. The reply comes when all are ready, or after the time limit. It counts, also if a message was lost.

**The page**
1. `make build` runs Vite, copies its files into the package and then builds the wheel and the binary.
2. `open_server` calls `load_static` with `built_folder` in a worker thread, before anything else starts.
3. `Pages.home` sends the page to a logged-in browser. This asks for its files, and `Pages.asset` finds
   them by name.

**The development page**
1. The browser sends its login cookie to Vite too, because cookies do not belong to one port.
2. Vite compares `Host` and `Origin` with its own address. Only if they are exactly the same, it replaces
   them with the address of the server.
3. `Access.check` in the server checks the request as always.

**`splice add`**
1. `add_download` opens `_logged_in`. This calls `running_port`, and makes a cookie with `LoginStore.new_session`.
2. It sends `POST /api/downloads` with this cookie and the address of the server as `Origin`. So `Access.check`
   treats it like the page.
3. When the request is over, `LoginStore.log_out` makes the cookie invalid, also after an error.

**The cause of no answer**
1. `check_network` asks up to three times. During each try, `stage_tracing` records the stage in the `Trace`.
2. A timeout goes to `out_of_time`: looking up is a DNS problem, connecting is no connection, and connected is a slow server.
3. For the first two, `find_cause` calls `reaches_internet`. If no landmark answers, the network is dead, and the
   `Diagnoser` may add the reason.
4. `_no_file` calls `_no_answer` for the text above all networks.

## 5. Decisions
- **The network is tested with addresses made of numbers.** A dead network also gives no DNS answer, so only a test
  without DNS can tell the two apart. Splice connects to two companies, in case one is blocked, and sends nothing.
- **This test runs only after the last try,** and takes at most 3 seconds more. A working network never needs it.
- **A refusal by a landmark counts as no answer.** They never refuse, so it comes from a router on the way.
- **A later try that got further decides.** If DNS works again but the server is slow, the server is the problem now.
- **The server chooses the colours, not the page.** Only so every page shows the same, also after a restart.
- **An answer of a link check has no `seq` and is in no snapshot.** It happens once, and the reply has it anyway. So
  the numbered changes stay as simple as they were.
- **The page chooses `watch`.** So it knows its own check before the first answer comes, and needs no second request.
- **The expected colours use the same functions as `join`.** So the two cannot give different answers. They are a
  forecast: another download that starts first can change them.
- **One number, `look`, for colour and pattern.** So the database can make sure that no two networks of one
  download look the same.
- **A network that was asked for the link has joined,** even if the server refused it. Its row would otherwise
  appear and disappear.
- **Old records get no seat.** They have only an interface name, and nobody knows which network it was.
- **If a colour is taken, the network that joins later changes, and keeps the new one.** So the same two do not meet
  with the same colour again. A pattern is not kept if the network had a plain colour before.
- **`splice add` uses the normal API.** It may do this because it can read the database of the user, as
  `splice login` does. So the server has no second way in that could be left open.
- **The style of the login pages is public** (`/login.css`), because a stranger has no cookie for the other
  files. It is a fixed text and shows nothing. A style inside the HTML would need a weaker security policy.
- **The exception for development is in Vite, not in the server.** So no setting of the real app can be left
  open by mistake. The options of Vite for this (`changeOrigin`, `rewriteWsOrigin`) would rewrite the
  address of every site, and then any website could use Splice while `make dev` runs.
- **The page is kept in memory.** It has less than a megabyte. A name that was not loaded cannot be read,
  so there is no path to check. A new build needs a restart of the server.
- **Its files need the login too,** because there is no reason to make an exception. The pages for
  strangers need no files.
- **Our own list of file types.** The list of the system is different on each computer, and a browser
  refuses a script with the wrong type.
- **MD5 and SHA-1 never say "Verified".** Somebody can prepare two different files with the same code, so a match only
  shows that nothing was damaged by accident. The API still sends `matches` and the name of the algorithm in
  `checksum`. The page finds the right words with both, so it needs no new value.
- **One read for both checksums.** A second read for another algorithm would take twice as long.
- **A thread of its own with the lowest priority.** The shared threads write the pieces of other
  downloads, so a long read must not take one of them. Measured with three files being read at once,
  on two processor cores and with the files in memory: a download with 42 MB/s stayed at 41 MB/s. Only
  a download without any network limit became slower, from about 620 to 360 MB/s. A slow hard disk was
  not measured. There the read and other downloads share the disk.
- **The SHA-256 is recorded before the rename,** together with the final name. After a kill between the
  two, the file does not have to be read again.
- **A file in one go counts as one piece when it is complete.** Otherwise a pause during the new read
  would throw away a complete file, because such a download cannot be continued.
- **Only real bytes.** `fetching` has no estimates. A piece leaves it when all of it has arrived. Then
  it is in state 2 until it is safe on the disk, and only then in state 3.
- **The result is cleared by every new try,** so that an old `wrong` can never stand beside a new file.
- **Old downloads keep `null`.** Nobody knows their SHA-256 without reading files that may be changed.
- **No empty file that holds the name.** A kill between creating and recording it left it behind, and nobody
  could tell it from an empty file of the user. Now the name is only recorded, and the rename itself
  refuses to replace a file. The kernel checks and renames in one step.
- **A hard link is the second way,** for drives that do not know this rename, such as NFS. It never replaces
  a file either. It needs two steps, so a kill can leave one file with two names. The inode proves that.
- **If a drive can do neither, the download stops with an error** and the complete `.part` file is kept. A normal
  rename would be possible, but could replace a file of the user.
- **Splice deletes no empty files any more,** not with cancel and not with a restart.

### Known limits
- A network that blocks both landmarks looks dead if the DNS lookup or the connection also fails.
- Empty files that the old bug left are still there. Splice does not touch them, because they could belong to
  the user.
- On FAT and exFAT drives the inode can change when they are connected again. If Splice is killed between the
  rename and the last record, and the drive is removed before it continues, it does not recognise the file.
  The file is complete and has its right name, but the download cannot be continued.
- The safe rename was tested on the drives of one computer, and the hard link with a simulated error. Neither
  was tested on a real FAT, exFAT or network drive.
