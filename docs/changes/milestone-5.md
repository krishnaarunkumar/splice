# Milestone 5: the local API

All three parts are built: the download manager, error codes, recognising networks and the new
database layout (part 1), the server with its login, security checks and REST endpoints
(part 2), and live updates and clean stopping (part 3).

## 1. Summary
Splice can now run several downloads in one program: at most 3 at once, and the others
wait and start by themselves. It recognises the same phone, Wi-Fi or adapter again, even
if its interface name changed, and counts data usage, limits and pieces for that network.
Every saved piece remembers which network fetched it. Each error has a code, so that the
command line and the dashboard can each suggest their own next step.

`splice serve` starts a server on 127.0.0.1 that offers all of this as JSON. Only a browser
that opened a one-time login link can use it. `splice login` prints a new link while the
server runs. A browser can log out, and `splice logout` logs out all of them, without touching
the downloads. Open pages get live updates over a WebSocket: first everything, then only what
changed. Ctrl+C and SIGTERM pause and save every download before the server ends. No package
was added.

## 2. Files
New in `src/downloader/`:

| File | Why |
| --- | --- |
| `engine/manager.py` | Runs several downloads for the dashboard, with a queue |
| `engine/actions.py` | What the commands and the manager both do, without printing |
| `engine/hints.py` | The next step for each error code, as a command |
| `netif/identity_linux.py` | Recognises phones and adapters |
| `netif/wifi_linux.py` | Reads the name of the connected Wi-Fi |
| `store/networks.py` | Remembers networks and their daily limits |
| `store/logins.py` | Signs and checks login cookies, logs browsers out, and makes one-time links |
| `api/server.py` | Starts and stops the parts of the server in the right order |
| `api/access.py` | Checks Host, Origin, cookie and body of every request |
| `api/errors.py` | One format for every error |
| `api/input.py` | Checks what the browser sends |
| `api/output.py` | Turns engine data into JSON |
| `api/networks.py` | The connected and the remembered networks |
| `api/routes.py` | The REST endpoints |
| `api/page.py` | Login, logout and a short start page (since milestone 6: the dashboard) |
| `api/live.py` | Closes live connections after a logout |
| `api/updates.py` | Live updates: snapshots, changes and slow browsers |
| `api/command.py` | `splice serve`, `splice login` and `splice logout` |
| `api/browser_linux.py` | Opens the page in the browser |

New in `tests/`: `test_manager.py`, `test_identity.py`, `test_changing_networks.py`,
`test_api.py`, `test_api_access.py`, `test_logout.py`, `test_serve_command.py`,
`test_live.py`, `test_serve_stop.py` and the helper `api_fakes.py`.

Changed:

| File | Why |
| --- | --- |
| `store/migrations.py` | Migration 3: networks, limits, network of each piece, error codes |
| `store/models.py`, `store/downloads.py` | Usage and pieces belong to a numbered network |
| `store/settings.py` | The settings with their types and limits |
| `engine/models.py` | `ErrorCode`, and a code for each `DownloadError` |
| `engine/member.py` | `Members` finds the right member for a connected network |
| `engine/pieces.py` | The piece map |
| `engine/checkpoint.py`, `engine/network.py` | Record the network of each piece |
| `engine/supervisor.py` | Another Wi-Fi on the same interface is another network |
| `engine/whole.py` | The same, for downloads in one go |
| `engine/downloader.py` | Members, piece map, error codes, progress of stopped downloads; no failure if the last network leaves just before the link check |
| `engine/resume.py` | Error codes instead of command names in the texts |
| `engine/storage.py` | The same, and a second check of the file name |
| `engine/states.py` | `FINISHED_STATES`, used by the store and the engine |
| `store/locks.py` | `SERVER_LOCK`, and a public `pause_if_interrupted` |
| `engine/command.py`, `engine/manage.py`, `engine/replace.py` | Only print and ask; the work moved to `actions.py` |
| `netif/models.py`, `netif/source_linux.py` | Each network has an identity |
| `netif/interface_type_linux.py` | Two helpers are shared, so they lost their underscore |
| `netif/watcher.py` | A failed `ip` command no longer ends the monitor |
| `probe/models.py`, `probe/checker.py` | A check keeps the whole network, not only its name |
| `probe/verdict.py` | The texts name no command, because the dashboard shows them too |
| `cli.py` | `serve` with its options, `login` and `logout`; `MOST_CONNECTIONS` moved to `engine/models.py` |
| `README.md`, `docs/architecture.md`, `docs/changes/milestone-1.md`, `docs/changes/milestone-2.md`, `docs/changes/milestone-3.md`, `docs/changes/milestone-4.md` | Match the code |

## 3. Functions
Methods are written as `Class.method`. An `__init__` that only stores its arguments is
not listed.

### `netif/models.py`, `netif/identity_linux.py`, `netif/wifi_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `NetworkIdentity` (dataclass) | New | Which phone, Wi-Fi or adapter it is: key, label, recognised or not | - | the functions below |
| `NetworkIdentity.by_name` | New | The identity if only the interface name is known | name → identity, not recognised | `NetworkInterface.identity` |
| `NetworkInterface.identity` (property) | New | What was recognised, or else the name | none → identity | `NetworkStore.remember`, `WholeDownload` |
| `is_dummy_serial` | New | Is it 0123456789ABCDEF, 000000 or similar? | serial number → yes/no | `_usb_identity` |
| `_hashed` | New | Hides a serial number or MAC address | kind, texts → key | `_usb_identity`, `_adapter_identity` |
| `wifi_identity` | New | The identity of a Wi-Fi | name → identity | `LinuxNetworkSource.list_interfaces` |
| `device_identity` | New | The identity of a phone or an adapter | folder, name, type → identity or `None` | `LinuxNetworkSource._combine` |
| `_usb_identity`, `_adapter_identity` | New | The two cases of it | folder → identity or `None` | `device_identity` |
| `parse_iw`, `parse_nmcli` | New | Find the Wi-Fi name in the output | text → name or `None` | `read_ssid` |
| `_text` | New | Turns the bytes of a name into text | bytes → text | the two above |
| `read_ssid` | New | Asks `iw`, and `nmcli` if `iw` is missing | interface name → name or `None` | `WifiNames.read` |
| `WifiNames.read` | New | The Wi-Fi of each interface; keeps the last one during a short interruption | names → Wi-Fi by interface | `LinuxNetworkSource.list_interfaces` |
| `LinuxNetworkSource.list_interfaces`, `LinuxNetworkSource._combine` | Changed | Add the identity | as before | as before |
| `NetworkMonitor.run` | Changed | Keeps the old view if `ip` fails later | none | `watch_networks` |

### `store/`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `NetworkRecord` (dataclass) | New | A network with its number, identity, last name, type and limit | - | `NetworkStore` |
| `UNKNOWN_NETWORK` | New | 0, for pieces saved before this change | - | `completed_pieces` |
| `NetworkStore.remember` | New | Gives a network its number, or finds it | interface → record | `Members.find` |
| `NetworkStore.all` | New | Every network | none → records by number | `restore_members` |
| `NetworkStore.set_daily_limit` | New | Saves or removes a limit; nothing stops at it yet | number, bytes or `None` | `Routes.set_limit` |
| `_record` (in `networks.py`) | New | Turns a row into a record | row → record | `remember`, `all` |
| `Settings` (dataclass), `default_folder` | New | Folder, connections and number of places; refuse wrong values | - | `SettingsStore.load`; `Settings` |
| `SettingsStore.load`, `SettingsStore.save` | New | Read and write them together | none → settings; settings | `open_manager`, `Routes`; `DownloadManager.change_settings` |
| `DownloadRecord`, `Usage` (dataclasses) | Changed | An error code; a network number instead of a name and a type | - | as before |
| `DownloadStore.change_state` | Changed | Also saves the error code | ID, state, text, code | as before |
| `DownloadStore.save_progress`, `DownloadStore.completed_pieces` | Changed | Pieces with their network | piece number → network number | as before |
| `DownloadStore.used_on`, `DownloadStore.usage`, `DownloadStore.remove`, `DownloadStore.cancel`, `DownloadStore.complete` | Changed | Use the new tables | as before; `used_on` by network number | as before |

| `DownloadStore.list_active`, `DownloadStore.list_finished` | New | Unfinished downloads; a page of the finished ones | none; before, limit → records | `DownloadManager.active`; `DownloadManager.history` |
| `LoginStore.new_session` | New | A signed cookie with the ID of the browser and an end | ID or `None` → cookie | `Access.log_in` |
| `LoginStore.browser_of` | New | Checks signature, end and logout of a cookie | cookie → ID or `None` | `Access.browser_of`, `LiveConnections._logged_out` |
| `LoginStore.log_out` | New | Remembers that one browser logged out, until its cookie would have ended | ID | `Pages.logout` |
| `LoginStore.log_out_all` | New | Forgets the secret and the unused link | none | `log_out_all` in `server.py` |
| `_sign`, `_value`, `_now` | New | A signature; one saved value; the time in seconds | secret, text → signature; connection, name → text; none → number | `LoginStore` |
| `LoginStore.new_token` | New | A login token; only its hash is saved | none → token | `login_link` |
| `LoginStore.use_token` | New | True once for the newest token within 10 minutes | token → yes/no | `Pages.login` |
| `same_text`, `_hash` (in `logins.py`) | New | Compares secrets in constant time; the hash of a token | two texts → yes/no; token → text | `browser_of`, `use_token`; `new_token`, `use_token` |
| `pause_if_interrupted` (in `locks.py`) | Changed | Was `_pause`. Corrects one download whose program was killed | store, locks, ID → yes/no | `pause_interrupted`, `DownloadManager._without_us` |

### `engine/models.py`, `engine/hints.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `ErrorCode` (enum) | New | What went wrong, for programs | - | every `DownloadError` |
| `DownloadError.__init__` | New | Takes a code, or keeps that of the class | text, code | wherever an error is raised |
| `with_hint` | New | The error and the command that helps | error, ID → text | `exit_code_of` |

### `engine/actions.py`
The caller holds the lock of the download, except for the first two.

| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `open_store`, `hold_or_refuse` | Moved from `command.py` | Open the database; take the lock or refuse | local; local, ID | the commands, `open_manager`, `DownloadManager` |
| `check_can_continue`, `_change_networks` | Moved from `command.py` | Refuse a wrong state or a wrong network name | ID, state, retry; platform, store, ID, names | `queue_again`; the first also by `_before_restart` |
| `queue_again` | New, from `continue_file` | Makes a stopped download "queued" | platform, store, ID, retry, networks → record | `continue_file`, `DownloadManager._continue` |
| `OldFile` (dataclass), `find_old_file` | Moved from `manage.py` | The file that would be deleted | store, record → `OldFile` or `None` | `_before_cancel`, `_before_restart` |
| `check_can_cancel`, `refuse_if_moved` | Moved from `manage.py` | Refuse if it is finished | record | `_before_cancel`, `cancel`; `_before_restart`, `_continue` |
| `cancel` | New, from `_cancel` | Deletes the `.part` file, then forgets it | store, ID, `delete_replaced` → kept path or `None` | `manage._cancel`, `DownloadManager.cancel` |
| `remove` | New, from `_remove` | Takes a download off the list | store, ID → old record | `manage._remove`, `DownloadManager.remove` |
| `_part_to_continue`, `replace_link` | Moved from `replace.py` | Check a new link and save it if it fits | platform, store, ID, address, limits, function for messages | `replace._replace`, `DownloadManager.replace_link` |

### `engine/manager.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `open_manager` | New | A manager that always pauses and saves at the end | platform, local, store, limits → `DownloadManager` | `open_server` |
| `DownloadView` (dataclass) | New | Record, progress and messages of one download, and whether a terminal runs it | - | `_view` |
| `_Run`, `_Known` (dataclasses) | New | A running task; the lock and messages of a download | - | `DownloadManager` |
| `DownloadManager.view`, `_view` | New | One download, running or not | ID; record → view | `Routes.show` and the actions below; `view`, `active`, `history` |
| `DownloadManager.active`, `history` | New | All unfinished ones, without asking again about known ones; a page of the finished ones | known views; before, limit → views | `Routes.list_downloads`, `LiveUpdates._read`; `Routes.show_history` |
| `DownloadManager.take_ended` | New | Which ones stopped running since the last call | none → IDs | `LiveUpdates._look` |
| `DownloadManager._without_us` | New | The true state of one that says it runs, but not here | record → record | `_view`, `_only_action` |
| `DownloadManager.piece_map` (until milestone 6: `pieces`) | New | The piece map | ID → `PieceMap` | `Routes.show` |
| `DownloadManager.create` | New | Records a download and queues it | request → view | `Routes.create` |
| `DownloadManager.pause`, `_pause_waiting` | New | Pause and wait until it is saved; one that is still queued | ID → view | `Routes.pause`; `pause` |
| `DownloadManager.resume`, `retry`, `_continue` | New | Queue a stopped download again | ID, options, networks → view | `Routes.resume`, `Routes.retry`; both |
| `DownloadManager.cancel` | New | Stops it and deletes its `.part` file | ID, `delete_replaced` → view, kept path | `Routes.cancel` |
| `DownloadManager.replace_link` | New | A new link for a stopped download | ID, address → view | `Routes.replace_link` |
| `DownloadManager.remove`, `remove_finished` | New | Take one, or all finished ones, off the list | ID; none → number | `Routes.remove`; `Routes.clear_history` |
| `DownloadManager.change_settings` | New | Saves them, and starts more if there is room now | settings | `Routes.change_settings` |
| `DownloadManager.start`, `stop` | New | Queue what was still queued; pause all that runs | none | `open_manager` |
| `DownloadManager._enqueue`, `_start_waiting`, `_when_ended` | New | The queue | ID, options; none; ID → callback | `create`, `_continue`, `start`; each other |
| `DownloadManager._run` | New | Runs one download; its failure ends no other | ID, options | `_start_waiting` |
| `DownloadManager._stop_ours` | New | Pauses it if this manager runs it | ID → yes/no | `pause`, `cancel` |
| `DownloadManager._download`, `_only_action`, `_remembered`, `_teller`, `_refuse_if_ours`, `_refuse_while_stopping` | New | Small helpers: the running download, one action at a time, messages, refusals | - | the methods above |

### The rest of `engine/`, and `probe/`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Members` | New | All networks of one download | `NetworkStore`, ID of the download | `Download`, `restore_members` |
| `Members.find` | New | The member of a connected network: the old one or a new one | interface, members already taken → `Member` | `Download._run`, `Supervisor._apply`, `WholeDownload.run` |
| `Members.restore` | New | Adds the networks of earlier runs (see milestone 6) | list of `Usage` | `restore_members` |
| `Member` | Changed | Has a `NetworkRecord`; `id` and `name` are properties | - | `Members` |
| `ShownState` (enum), `ShownPiece` (dataclass) | New | What the piece map shows for one piece | - | `PieceBoard.show`, `show_saved` |
| `PieceBoard.show`, `_show` | New | The piece map of a running download | none → pieces | `Download.piece_map` |
| `show_saved`, `show_part`, `Existing.show` | New | The piece map from what is recorded | count or `PartRecord`, networks by piece → pieces | `show_part`; `DownloadManager.piece_map`, `Existing.show`; `Download.piece_map` |
| `PieceBoard`, `Attempt` | Changed | Use network numbers; remember whose data was used | - | as before |
| `Checkpoint.add`, `Checkpoint._save_now`, `Checkpoint._new_usage` | Changed | Use members instead of names | member, size, piece | as before |
| `Supervisor._apply` | Changed | Finds the member of each new network | found networks, group | `_watch` |
| `WholeDownload.run`, `WholeDownload._find` | Changed | Look for the network itself, not only for its name | none; interface → interface | as before |
| `WholeDownload._next_network`, `_is_same_file`, `_list_interfaces` | New | After the checked networks, try one that was connected later | none → `NetworkCheck` or `None` | `run`; `_next_network`; both and `_find` |
| `_OtherNetworkError` | New | The interface has another Wi-Fi now | - | `_find`, `run` |
| `progress_of`, `restore_members`, `saved_progress` | New | Progress of one network; the networks of earlier runs; progress of a stopped download | member; store, record | `Download.progress`; `Download._restore`; `DownloadManager._view` |
| `NetworkProgress` | Changed | Also the number and label of the network | - | `progress_of` |
| `Download.piece_map` (until milestone 6: `pieces`) | New | The piece map | none → `PieceMap` | `DownloadManager.piece_map` |
| `_explain` | Changed | Was `_failure_text`; now also gives the code | error → text, code | `Download.run` |
| `Download._run` | Changed | Restores first, so that a running download never shows 0 | as before | as before |
| `Download._check_link` | New | Waits for a network and checks the link; waits again if the last network left in between | none → `LinkReport` | `_run` |
| `ResumeRefusedError`, `accept_new_link`, `choose_matching` | Changed | Codes instead of commands | as before | as before |
| `network_names` | New | `wlan0`, or `wlan0 (Home)` if two networks had that name | progress → names | `format_progress`, `format_network_totals` |
| `exit_code_of` | Changed | Adds the hint | function, ID → code | as before |
| `_question` (in `manage.py`) | New | The question before a file is deleted | `OldFile` → text | `_user_agrees` |
| `_say`, `_replace` (in `replace.py`) | New | Print; the `replace-link` command with its messages | text; platform, local, ID, address | `run_replace_link` |
| `NetworkCheck` | Changed | Holds the `NetworkInterface`; name and type are properties | - | as before |

| `create_part_file` | Changed | Refuses a name that would leave the folder | folder, name, size → `PartFile` | as before |

### `api/server.py`, `api/command.py`, `api/browser_linux.py`, `cli.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `open_server` | New | The whole server, for as long as the block runs | platform, local, port, check address, limits → `Server` | `_serve` |
| `Server` (dataclass) | New | Its port, address, store, manager, live connections and live updates | - | `open_server` |
| `ServerError` | New | The server cannot start, or is not there | text | `open_server`, `_listen`, `new_link` |
| `_listen` | New | Takes the port on 127.0.0.1, or explains why it cannot | port → socket | `open_server` |
| `_build_app` | New | Middlewares, headers and routes together | access, routes, pages, updates → application | `open_server` |
| `_answering` | New | Answers requests, without an access log | application, socket | `open_server` |
| `_watching` | New | Watches the networks and the logins, and waits for the first look at the networks | `NetworkWatch`, `LiveConnections` | `open_server` |
| `_in_background` | New | Runs tasks for as long as the block runs | coroutines | `_watching`, `open_server` |
| `login_link` | New | A link that works once | store, port → link | `_welcome`, `new_link` |
| `new_link` | New | The same, for a server in another terminal | local → link | `run_login` |
| `run_serve`, `_serve` | New | `splice serve` | platform, local, port, browser → exit code | `main`; `run_serve` |
| `_welcome` | New | Prints the address, and the link if somebody can see it | server, browser | `_serve` |
| `run_login` | New | `splice login` | local → exit code | `main` |
| `run_logout`, `log_out_all` | New | `splice logout` | local → exit code; local | `main`; `run_logout` |
| `has_screen`, `open_browser` | New | Is there a desktop? Open the link there | none → yes/no; link | `_welcome` |
| `_port`, `_add_serve` | New | The options of these commands | text → number; parser | `_add_serve`; `build_parser` |
| `Command`, `build_parser`, `main` | Changed | Know `serve`, `login` and `logout` | as before | as before |

### `api/access.py`, `api/page.py`, `api/live.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `only_allowed` | New | A middleware that checks before any handler runs | access, public routes → middleware | `_build_app` |
| `Access` (dataclass) | New | The port and the `LoginStore` | - | `open_server` |
| `Access.check` | New | Host, Origin, size of the headers, cookie, body, in this order | request, is it public | `only_allowed` |
| `Access._check_host`, `_check_origin`, `_check_body` | New | The single checks; an error if one fails | request → host; request, host; request | `Access.check` |
| `Access.browser_of`, `Access.log_in` | New | Read and set the cookie | request → ID or `None`; response, ID | `Access.check`, `Pages`; `Pages.login` |
| `has_too_many_cookies` | New | Are the headers larger than 64 KB? | request → yes/no | `Access.check`, `Pages.home`, `Pages.login` |
| `add_headers` | New | Safety headers on every reply | response | aiohttp |
| `Pages.home`, `Pages.login`, `Pages.table` | New | The start page, the login link, and their addresses | request → page; none → routes | aiohttp; `_build_app` |
| `Pages.logout` | New | Logs out this browser and deletes its cookie | request → response | aiohttp |
| `_page` | New | A short HTML page | text, status → response | `Pages`, `_too_many_cookies` |
| `_too_many_cookies` | New | The page that says to clear the cookies | none → response | `Pages.home`, `Pages.login` |
| `LiveConnections.joined` | New | A logout closes this connection while the block runs | connection, cookie | `LiveUpdates.handle` |
| `LiveConnections.run` | New | Looks every second, and at once after a logout | none | `_watching` |
| `LiveConnections.look_now` | New | Do not wait for the next second | none | `Pages.logout`, `joined` |
| `LiveConnections._logged_out`, `_close` (in `live.py`) | New | Which ones to close; close one with the code 4401 | none → connections; connection | `run` |

### `api/updates.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `LiveUpdates` | New | Knows the open pages and what they have seen | manager, networks, live connections | `open_server` |
| `LiveUpdates.handle` | New | One WebSocket, from opening to closing | request → connection | aiohttp |
| `LiveUpdates.run` | New | Looks four times a second while a page is open | none | `_in_background` |
| `LiveUpdates.finish` | New | Shows the last state and closes every page | none | `open_server` |
| `LiveUpdates._joined` | New | Adds a page while the block runs | none → `_Page` | `handle` |
| `LiveUpdates._look` | New | Compares, and puts the text into every queue | none | `run` |
| `LiveUpdates._read`, `LiveUpdates._show` | New | The state now; one download, from memory if it is the same | none → `_State`; view, old → `_Shown` | `_look`; `_read`, `_just_ended` |
| `LiveUpdates._just_ended` | New | The last state of those that went into the history | old, new → downloads | `_look` |
| `_Page` with `put`, `end` | New | The queue of one page. If it is full, a new snapshot follows | text; none | `_look`, `run`, `_joined` |
| `_State`, `_Shown` (dataclasses) | New | Everything, and one download, at one moment | - | `LiveUpdates` |
| `_changes`, `_download_changes` | New | What is different | old, new → JSON | `_look`; `_changes`, `_snapshot` |
| `_snapshot`, `_message` | New | Everything as JSON; a message as text | state → JSON; type, number, JSON → text | `_look` |
| `_send` | New | Empties the queue into the connection, and cuts off a browser that takes nothing | page, request, connection | `handle` |

### `api/errors.py`, `api/input.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `errors_as_json` | New | The outermost middleware: turns every error into JSON | request, handler → response | aiohttp |
| `RequestErrorCode` (enum), `RequestError` | New | What is wrong with a request itself | - | `access.py`, `invalid` |
| `invalid` | New | The error for a bad value | text → `RequestError` | `input.py`, `routes.py` |
| `error_fields` | New | Code, message and next step | code, text, action → JSON | `_reply`, `download_fields` |
| `_reply`, `_of_aiohttp`, `_unexpected` | New | The reply for our own, aiohttp's and unknown errors | error → response | `errors_as_json` |
| `read_fields` | New | Reads a JSON object and refuses unknown names | request, names → `Fields` | `Routes` |
| `Fields` with `flag`, `number`, `text`, `url`, `any_url`, `connections`, `networks`, `checksum`, `folder`, `is_null` | New | One checked value each, or an error that names it | field name → value | `Routes` |
| `query_number` | New | A checked number from the address | request, name, most → number or `None` | `Routes.show_history` |
| `_no_constant`, `_is_name` | New | Refuses `NaN`; checks an interface name | text; value → yes/no | `read_fields`; `Fields.networks` |

### `api/networks.py`, `api/output.py`, `api/routes.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `NetworkWatch` with `run`, `wait_for_first_look` | New | Keeps the connected networks up to date | none | `_watching` |
| `NetworkWatch.views`, `NetworkWatch._number_of` | New | Every known network with its state, limit and usage today; its number | none → `NetworkView` list; interface → number | `Routes`; `views` |
| `NetworkView` (dataclass) | New | One network for the dashboard | - | `views` |
| `network_fields`, `download_fields`, `link_fields`, `settings_fields` | New | The JSON of each thing | view, report or settings → JSON | `Routes` |
| `piece_runs` | New | The piece map in few numbers | pieces → runs of first, count, state, network | `Routes.show`, `_download_changes`, `changed_runs` |
| `changed_runs` | New | Only the pieces that look different now | old, new → runs | `_download_changes` |
| `_progress_fields`, `_check_fields`, `_name`, `_path` | New | Parts of that JSON | - | `download_fields`, `link_fields` |
| `Routes.table` | New | Which address calls which method | none → routes | `_build_app` |
| `Routes.list_networks`, `Routes.set_limit`, `Routes.check_link` | New | Networks, their limits, and the link check | request → response | aiohttp |
| `Routes.list_downloads`, `Routes.show`, `Routes.create`, `Routes.pause`, `Routes.resume`, `Routes.retry`, `Routes.cancel`, `Routes.replace_link`, `Routes.remove` | New | One action each | request → response | aiohttp |
| `Routes.show_history`, `Routes.clear_history`, `Routes.show_settings`, `Routes.change_settings` | New | History and settings | request → response | aiohttp |
| `Routes._how_to_continue`, `_resume_options`, `_id`, `_reply` (in `routes.py`) | New | Small helpers | - | `Routes` |

### Tests
- `test_api.py`: every endpoint with real downloads, bad and too large input, file names
  that try to leave the folder, limits that follow a phone, pages of the history, downloads
  of a terminal, a second server and a busy port.
- `test_api_access.py`: login links used twice, by two browsers at once, too old or
  replaced; many and too many cookies of other programs; missing and wrong cookies; Host and Origin; the headers; only 127.0.0.1.
- `test_logout.py`: one browser with several tabs, every browser, a copied cookie, a changed
  cookie, no server, a restart, and a running download that goes on.
- `test_live.py`: changes lead to the same picture as the REST reply, reconnecting, a download
  that ends between two looks, one of a terminal, 10,000 pieces, a full queue, a browser that
  reads nothing, wrong Origin, no cookie, and the last messages when the server stops.
- `test_serve_stop.py` (lab): a real `splice serve` gets SIGTERM and SIGINT during a download.
  It ends with exit code 0, the recorded pieces are on the disk, and after a restart no piece
  is fetched twice.
- `test_serve_command.py`: no login link in a log, when a browser opens, error texts.
- `test_manager.py`: the fourth download waits and starts by itself, places as a setting,
  pause, resume, cancel, restart, new link, remove, downloads of a terminal, an unknown
  size, stopping, and the piece map after a restart.
- `test_identity.py`: a phone on another port, dummy serial numbers, adapters, Wi-Fi names.
- `test_changing_networks.py`: another Wi-Fi during a download (in pieces and in one go),
  a phone that moves to another port, two networks that look the same.
- `test_store.py`: the migration with old data, limits, settings, unknown pieces.
- `test_pieces.py`: the piece map. `test_networks_command.py`: a failed `ip` command.
- Changed because of the new data types or texts: `engine_fakes.py`, `test_checkpoint.py`,
  `test_encryption.py`, `test_fetch.py`, `test_get_command.py`, `test_kill.py`,
  `test_manage.py`, `test_resume.py`, `test_system_output.py`.

## 4. Flow
**A new download:** `create` → `DownloadStore.add` → `_enqueue` → `_start_waiting`. If fewer
than 3 run, it starts a task with `_run`, which takes the lock and calls `Download.run`.
When the task ends, `_when_ended` frees its place and calls `_start_waiting` again.

**Pause:** `pause` → `_stop_ours` cancels the task and waits for it. `Download.run` saves the
last pieces and records "paused" before it ends.

**Stopping:** `open_manager` calls `stop`, which cancels every task and waits. Queued
downloads stay queued, and `start` continues with them next time.

**Starting the server:** `run_serve` → `_serve` → `open_server`. It takes the server lock, then
the port, then opens the database (`open_store`), watches the networks (`_watching`), starts
the manager (`open_manager`) and answers requests (`_answering`).

**Stopping the server:** Ctrl+C or SIGTERM cancels `_serve`. `open_server` calls
`DownloadManager.stop`, which pauses and saves. `LiveUpdates.finish` shows this to the pages and
closes them. Then no request is answered any more, and the database is closed.

**Live updates:** `LiveUpdates.handle` → `_joined` adds the page and wakes `run`. `_look` calls
`_read` (`DownloadManager.active`, `DownloadManager.piece_map`, `NetworkWatch.views`), compares it
with the state before (`_changes`) and puts one text into the queue of each page. `_send` of
each page takes it from there.

**One request:** `errors_as_json` → `only_allowed` → `Access.check` → a method of `Routes` →
`read_fields` → `DownloadManager` → `download_fields`. An error at any point goes back to
`errors_as_json`.

**Login:** `_welcome` or `new_link` → `login_link` → `LoginStore.new_token`. The browser opens the
link: `Pages.login` → `LoginStore.use_token` → `Access.log_in` sets the cookie and sends the
browser to `/`.

**Logout of one browser:** `Pages.logout` → `LoginStore.log_out` → `LiveConnections.look_now`.
`run` then finds the connections whose cookie no longer counts and closes them.

**Logout of every browser:** `run_logout` → `log_out_all` → `LoginStore.log_out_all` in the database.
The server asks the database at each request, so it refuses old cookies at once. `run` finds
the open connections at its next look.

**Another Wi-Fi on wlan0:**
1. Each second, `Supervisor._watch` calls `list_interfaces`, which also reads the Wi-Fi name.
2. `find_changes` compares whole networks. Another identity means one removed, one added.
3. `_apply` stops the workers of the old network. Their pieces go back to the queue.
4. `Members.find` asks `NetworkStore.remember` for the number of the new Wi-Fi and gives it
   a new member. `_serve` checks the link there before it downloads anything.
5. `Checkpoint` counts usage and pieces for the member that received them.

## 5. Decisions
- **A phone is its USB maker ID and serial number.** The interface name contains the USB
  port, and the MAC address is made up. The product ID changes with the USB mode.
- **A Wi-Fi is its name,** not the address of a router, because one Wi-Fi can have several.
- **Serial numbers and MAC addresses are saved as a hash.** This keeps them out of sight. It
  is not strong protection: someone with the file could try all MAC addresses.
- **No piece or byte is given to a guess.** Usage from before this change stays under its
  interface name, and older pieces have the network 0, "unknown".
- **A short interruption is not another network.** While a Wi-Fi has no name for a moment,
  the last one counts. No data can flow then.
- **Members are found by network number.** If two connected networks look the same, each has
  its own member, so both work, but usage and limits count them together.
- **The queue is in memory, the state in the database.** The manager starts only what it
  queued itself or found queued at its start. Otherwise it could take a download away from
  a terminal that is just starting it.
- **A lower number of places stops nothing.** It counts for the next start.
- **Error texts name no command.** The command line adds one in `hints.py`; the dashboard will
  have its own texts. Codes are stored, so they are never renamed.

- **`splice login` uses the database,** which only the user can read. So the server needs no
  second way in. The link is saved as a hash, and a new one replaces the old one.
- **The secret stays the same** after a restart, so nobody has to log in again. A browser stays
  logged in for 30 days. The end is part of the signed cookie, so the server checks it too.
- **Each browser has its own ID in the cookie,** signed with the secret. With one shared cookie,
  one browser could not be logged out alone. A second login keeps the ID, so that a logout
  also reaches the pages that were opened before it.
- **A logout is remembered on the server.** Deleting the cookie alone would not stop a copy of it.
- **The cookie is checked in the database at each request,** because `splice logout` is another
  program. This is one short read.
- **A logout calls no method of the `DownloadManager`,** so it cannot pause a download.
- **Headers may have 64 KB, not the 8 KB of aiohttp.** All programs on 127.0.0.1 share their
  cookies, so those of others could make every page fail. Above 64 KB, the reply is 431 and says
  to clear the cookies. aiohttp itself accepts 1 MB, more than browsers keep for one address, so
  that this check can answer. It comes before the login token, so a refused link still works.
- **One task looks, and a queue for each page.** It never waits for a page, so a slow browser
  delays nothing. If its 8 places are full, it gets a new snapshot instead of old changes.
- **Four looks a second,** because a comparison finds every change, whoever made it. The engine
  does not have to report anything, except which downloads stopped running (`take_ended`): a
  small one can begin and end between two looks.
- **Nothing is read while no page is open.** What does not run here is read again every 2 seconds.
- **A WebSocket always needs an Origin.** It begins as a GET, but other sites could read it.
- **The downloads are paused before the pages are closed,** so that the user sees it.
- **Host, Origin and cookie are all checked.** Any website can send requests to 127.0.0.1. The
  Host check stops outside names that point to this computer. The Origin check stops other
  sites and other local servers. The cookie stops other users of this computer.
- **The login link is printed only on a screen.** If the output goes to a file, it could be a log.
- **The port is taken before the database is opened.** A failed start then changes nothing.
- **An unexpected error shows its type and place, not its text,** because that could hold a link.
- **Networks that are not connected are listed too,** with `connected: false`, so that a limit can
  be set before a phone is plugged in.
- **A download that a killed terminal left behind** is corrected when the dashboard looks at it.
- **Unknown fields are refused.** A mistyped name would otherwise be ignored silently.

### Known limits of the server
- **A valid login link was refused in one normal Brave window, twice. Cause not proven.** A link
  with its end cut off was opened first, and then the full link was refused as used or too old.
  The first time, the same link then worked in a private window. A clean Brave profile did not
  show the problem. Workaround: use a private window or another browser.
- **A broken request can put a login token on the terminal.** If a login link arrives with a space
  in it or is longer than 8 KB, aiohttp prints its first 100 bytes as an error. Browsers do not
  send such requests, and downloads are not affected. Not fixed.
- For a file with 10,000 pieces, each look takes about 6 ms while a page is open.
- Browsers send a cookie to every port of 127.0.0.1. Another local server that the user opens
  could read it and then use Splice.
- To open the browser, the link is given to another program. For a moment, other users of this
  computer can see it in the list of processes. `--no-browser` avoids this.
- Until it is logged out, the dashboard can be used by everyone who can use the browser.
- While the server runs, it asks the check address of `splice networks` through every network
  every 30 seconds. On a phone this uses a little mobile data.
- The development server of the dashboard (`make dev`) has another Origin, so it was refused.
  Since milestone 6, its Vite passes the API calls on.

### Known limits of recognising networks
- Two different Wi-Fis with the same name, such as two "AndroidAP" hotspots, count as one. A
  renamed Wi-Fi is a new network.
- One phone by USB and as a hotspot counts as two networks, although it uses one data plan.
- The phone is recognised, not the SIM card. Another SIM keeps the same limit.
- Well-known dummy serial numbers are not recognised. Other phones that share a serial number
  and a maker count as one.
- A phone without a usable serial number is known only by its interface name. On another
  port it is a new network, and another phone on the same port is taken for it.
- For Ethernet, the adapter is recognised, not the router or line behind it.
- A change of Wi-Fi is noticed within about a second. Data in that second may count for the
  old one.
- The Wi-Fi name needs `iw` or `nmcli`. Without both, Wi-Fi is known only as `wlan0`.
- `--networks wlan0` still means the interface, whatever Wi-Fi it is connected to.

### Other known limits
- A download in one go starts from zero on another Wi-Fi, and only if the file is the same.
- If Splice ends while a download with `restart` or `same_file` is still queued, that choice
  is forgotten. The download then says again why it cannot continue. Nothing is deleted.
- If `splice get` starts in the same moment as the manager, the manager may take the download
  first. The terminal then says that it is running elsewhere.

### For milestone 7
- **Let the user join two networks that use the same data plan,** such as one phone by USB and
  as a hotspot, so that they share one limit. Not built.
- Limits are saved, but nothing stops at them yet.

### Not tested
- Real changes of Wi-Fi, and moving a real phone to another port. Tests use simulated
  networks. Only the identity of one Wi-Fi and one Motorola phone was read for real.
