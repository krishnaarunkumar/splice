# Milestone 5: the local API

**Part 1 of 3 is built:** the download manager, error codes, recognising networks and the
new database layout. The server and its REST endpoints (part 2), and live updates and
stopping the server (part 3), are not built yet. This file will grow with them.

## 1. Summary
Splice can now run several downloads in one program: at most 3 at once, and the others
wait and start by themselves. It recognises the same phone, Wi-Fi or adapter again, even
if its interface name changed, and counts data usage, limits and pieces for that network.
Every saved piece remembers which network fetched it. Each error has a code, so that the
command line and the dashboard can each suggest their own next step. No package was
added.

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

New in `tests/`: `test_manager.py`, `test_identity.py`, `test_changing_networks.py`.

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
| `engine/downloader.py` | Members, piece map, error codes, progress of stopped downloads |
| `engine/resume.py`, `engine/storage.py` | Error codes instead of command names in the texts |
| `engine/command.py`, `engine/manage.py`, `engine/replace.py` | Only print and ask; the work moved to `actions.py` |
| `netif/models.py`, `netif/source_linux.py` | Each network has an identity |
| `netif/interface_type_linux.py` | Two helpers are shared, so they lost their underscore |
| `netif/watcher.py` | A failed `ip` command no longer ends the monitor |
| `probe/models.py`, `probe/checker.py` | A check keeps the whole network, not only its name |
| `probe/verdict.py` | The texts name no command, because the dashboard shows them too |
| `cli.py` | `MOST_CONNECTIONS` moved to `engine/models.py` |
| `README.md`, `docs/architecture.md`, `docs/changes/milestone-1.md`, `docs/changes/milestone-3.md`, `docs/changes/milestone-4.md` | Match the code |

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
| `NetworkStore.set_daily_limit` | New | Saves or removes a limit; nothing stops at it yet | number, bytes or `None` | only tests; for part 2 |
| `_record` (in `networks.py`) | New | Turns a row into a record | row → record | `remember`, `all` |
| `Settings` (dataclass), `default_folder` | New | Folder, connections and number of places; refuse wrong values | - | `SettingsStore.load`; `Settings` |
| `SettingsStore.load`, `SettingsStore.save` | New | Read and write them together | none → settings; settings | `open_manager`; `change_settings` |
| `DownloadRecord`, `Usage` (dataclasses) | Changed | An error code; a network number instead of a name and a type | - | as before |
| `DownloadStore.change_state` | Changed | Also saves the error code | ID, state, text, code | as before |
| `DownloadStore.save_progress`, `DownloadStore.completed_pieces` | Changed | Pieces with their network | piece number → network number | as before |
| `DownloadStore.used_on`, `DownloadStore.usage`, `DownloadStore.remove`, `DownloadStore.cancel`, `DownloadStore.complete` | Changed | Use the new tables | as before; `used_on` by network number | as before |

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
| `open_manager` | New | A manager that always pauses and saves at the end | platform, local, limits → `DownloadManager` | only tests; for part 2 |
| `DownloadView` (dataclass) | New | Record, progress and messages of one download | - | `_view` |
| `_Run`, `_Known` (dataclasses) | New | A running task; the lock and messages of a download | - | `DownloadManager` |
| `DownloadManager.view`, `views`, `_view` | New | One download or all, running or not | ID → view | everyone |
| `DownloadManager.pieces` | New | The piece map | ID → pieces | only tests; for part 2 |
| `DownloadManager.create` | New | Records a download and queues it | request → view | the same |
| `DownloadManager.pause`, `_pause_waiting` | New | Pause and wait until it is saved; one that is still queued | ID → view | the same |
| `DownloadManager.resume`, `retry`, `_continue` | New | Queue a stopped download again | ID, options, networks → view | the same |
| `DownloadManager.cancel` | New | Stops it and deletes its `.part` file | ID, `delete_replaced` → view, kept path | the same |
| `DownloadManager.replace_link` | New | A new link for a stopped download | ID, address → view | the same |
| `DownloadManager.remove`, `remove_finished` | New | Take one, or all finished ones, off the list | ID; none → number | the same |
| `DownloadManager.change_settings` | New | Saves them, and starts more if there is room now | settings | the same |
| `DownloadManager.start`, `stop` | New | Queue what was still queued; pause all that runs | none | `open_manager` |
| `DownloadManager._enqueue`, `_start_waiting`, `_when_ended` | New | The queue | ID, options; none; ID → callback | `create`, `_continue`, `start`; each other |
| `DownloadManager._run` | New | Runs one download; its failure ends no other | ID, options | `_start_waiting` |
| `DownloadManager._stop_ours` | New | Pauses it if this manager runs it | ID → yes/no | `pause`, `cancel` |
| `DownloadManager._download`, `_only_action`, `_remembered`, `_teller`, `_refuse_if_ours`, `_refuse_while_stopping` | New | Small helpers: the running download, one action at a time, messages, refusals | - | the methods above |

### The rest of `engine/`, and `probe/`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Members` | New | All networks of one download | function that remembers a network | `Download`, `restore_members` |
| `Members.find` | New | The member of a connected network: the old one or a new one | interface, members already taken → `Member` | `Download._run`, `Supervisor._apply`, `WholeDownload.run` |
| `Members.restore` | New | Adds a network of an earlier run | record, usage | `restore_members` |
| `Member` | Changed | Has a `NetworkRecord`; `id` and `name` are properties | - | `Members` |
| `ShownState` (enum), `ShownPiece` (dataclass) | New | What the piece map shows for one piece | - | `PieceBoard.show`, `show_saved` |
| `PieceBoard.show`, `_show` | New | The piece map of a running download | none → pieces | `Download.pieces` |
| `show_saved`, `show_part`, `Existing.show` | New | The piece map from what is recorded | count or `PartRecord`, networks by piece → pieces | `show_part`; `DownloadManager.pieces`, `Existing.show`; `Download.pieces` |
| `PieceBoard`, `Attempt` | Changed | Use network numbers; remember whose data was used | - | as before |
| `Checkpoint.add`, `Checkpoint._save_now`, `Checkpoint._new_usage` | Changed | Use members instead of names | member, size, piece | as before |
| `Supervisor._apply` | Changed | Finds the member of each new network | found networks, group | `_watch` |
| `WholeDownload.run`, `WholeDownload._find` | Changed | Look for the network itself, not only for its name | none; interface → interface | as before |
| `WholeDownload._next_network`, `_is_same_file`, `_list_interfaces` | New | After the checked networks, try one that was connected later | none → `NetworkCheck` or `None` | `run`; `_next_network`; both and `_find` |
| `_OtherNetworkError` | New | The interface has another Wi-Fi now | - | `_find`, `run` |
| `progress_of`, `restore_members`, `saved_progress` | New | Progress of one network; the networks of earlier runs; progress of a stopped download | member; store, record | `Download.progress`; `Download._restore`; `DownloadManager._view` |
| `NetworkProgress` | Changed | Also the number and label of the network | - | `progress_of` |
| `Download.pieces` | New | The piece map | none → pieces | `DownloadManager.pieces` |
| `_explain` | Changed | Was `_failure_text`; now also gives the code | error → text, code | `Download.run` |
| `Download._run` | Changed | Restores first, so that a running download never shows 0 | as before | as before |
| `ResumeRefusedError`, `accept_new_link`, `choose_matching` | Changed | Codes instead of commands | as before | as before |
| `network_names` | New | `wlan0`, or `wlan0 (Home)` if two networks had that name | progress → names | `format_progress`, `format_network_totals` |
| `exit_code_of` | Changed | Adds the hint | function, ID → code | as before |
| `_question` (in `manage.py`) | New | The question before a file is deleted | `OldFile` → text | `_user_agrees` |
| `_say`, `_replace` (in `replace.py`) | New | Print; the `replace-link` command with its messages | text; platform, local, ID, address | `run_replace_link` |
| `NetworkCheck` | Changed | Holds the `NetworkInterface`; name and type are properties | - | as before |

### Tests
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
