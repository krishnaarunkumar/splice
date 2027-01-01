# Milestone 4: pause, resume and verification

> Milestone 5 moved the functions that do not print from `command.py`, `manage.py` and
> `replace.py` to `engine/actions.py`. Data usage and pieces now belong to a numbered
> network, not to an interface name. The tables below give the names of today.

## 1. Summary
Splice now records every download in a SQLite database and keeps the unfinished
`.part` file. A download can be paused, resumed, cancelled, retried and removed, also
after the program was killed. Before it continues, Splice checks the file on the disk
and the file on the server, and an expired link can be replaced by a new one. At the
end it compares the checksum and says "Verified" only if a SHA-256 or SHA-512 was given and is right.
For MD5 and SHA-1 it says "Matches the MD5 checksum" (since milestone 6).
The link check now asks again when a network gives no answer, and shows the reason for
each network that failed. No package was added.

## 2. Files
New in `src/downloader/store/`:

| File | Why |
| --- | --- |
| `database.py` | One SQLite connection that lives in one worker thread |
| `migrations.py` | The tables, as numbered steps, and transactions |
| `models.py` | What is stored about a download, its file and its data usage |
| `downloads.py` | Reads and writes downloads, pieces and usage |
| `settings.py` | Reads and writes settings; nothing uses it yet |
| `locks.py` | One process per download; corrects records after a kill |
| `locks_linux.py` | Locks with `flock` |

New in `src/downloader/engine/`:

| File | Why |
| --- | --- |
| `states.py` | The states of a download and the allowed changes |
| `checkpoint.py` | Write, sync, then record |
| `resume.py` | Decides if a download may be continued, or a new link accepted |
| `replace.py` | The `replace-link` command |
| `manage.py` | The `list`, `cancel`, `remove`, `resume` and `retry` commands |
| `local.py` | What the engine needs from the disk, as a protocol |
| `local_linux.py` | `fdatasync` and syncing a folder on Linux |

Also new: `src/downloader/netif/cookies.py`, a cookie store that never sends https
cookies to an http address.

New in `tests/`: `test_states.py`, `test_store.py`, `test_checkpoint.py`,
`test_resume.py`, `test_manage.py`, `test_replace_link.py`, `test_encryption.py`,
`test_link_retry.py`, `test_kill.py`, `lab_tools.py`.

Changed:

| File | Why |
| --- | --- |
| `src/downloader/cli.py` | The new commands and options |
| `engine/downloader.py` | Restores earlier work, changes the state, keeps the file |
| `engine/command.py` | Opens the database, shows verification and the next step |
| `engine/storage.py` | Reopens, syncs and moves the file; deletes it only for `cancel` and `--restart` |
| `engine/pieces.py` | Starts with finished pieces; "written" and "done" are now different |
| `engine/network.py`, `engine/whole.py` | Give written data to the checkpoint |
| `engine/supervisor.py` | Reports waiting for a network, retries and http redirects |
| `engine/address.py` | Reports an http redirect of a renewed address |
| `engine/member.py`, `engine/stats.py`, `engine/models.py` | Restore usage; count saved bytes; new limits |
| `netif/session.py` | The cookie store and a limit for connecting |
| `probe/checker.py`, `probe/models.py`, `probe/request.py` | Retries, time limits, and noticing https → http |
| `probe/verdict.py`, `probe/command.py`, `probe/headers.py` | The warnings and the reason for each network |
| `scripts/lab/file_server.py` | Logs when each request started, for the kill tests |
| `tests/test_lab.py`, `tests/conftest.py` | Shared fixtures moved to `lab_tools.py`; new lab tests |
| `tests/engine_fakes.py`, `tests/link_fakes.py`, `tests/test_download.py`, `tests/test_get_command.py`, `tests/test_link_check.py`, `tests/test_pieces.py`, `tests/test_storage.py`, `tests/test_stress.py` | Use the database and test the new behaviour |
| `README.md`, `docs/architecture.md`, `docs/changes/milestone-2.md`, `docs/changes/milestone-3.md` | Match the code |

## 3. Functions
Methods are written as `Class.method`. An `__init__` that only stores its arguments is
not listed.

### `store/database.py`, `store/migrations.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `default_state_folder` | New | `~/.local/state/splice`, or below `XDG_STATE_HOME` | none → path | `cli.main` |
| `_use_wal` | New | Switches to the write-ahead log; waits if another process does it too | connection | `_connect` |
| `_connect` | New | Opens a file that only the user can read, and migrates it | path → connection | `Database.open` |
| `Database` | New | The connection and its one thread | - | `open_database` |
| `Database.open` | New | Connects, inside the thread | path | `open_database` |
| `Database.run` | New | Runs a function with the connection, in the thread | function → its result | `DownloadStore`, `SettingsStore` |
| `Database.close` | New | Closes the connection and the thread | none | `open_database` |
| `Database._in_thread` | New | Waits to the end and explains database errors | function → its result | `open`, `run`, `close` |
| `open_database` | New | A database that is always closed again | path → `Database` | `open_store` |
| `StoreError` | New | The database cannot be used | text | all of `store` |
| `transaction` | New | Saves everything inside together or not at all | connection | `migrate`, `DownloadStore`, `SettingsStore` |
| `migrate` | New | Runs the missing steps; refuses a newer database | connection, steps | `_connect` |

### `store/models.py`, `store/downloads.py`, `store/settings.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `PartRecord` (dataclass) | New | Path, inode, version and piece size of a `.part` file | - | `_open_part`, `_part` |
| `DownloadRecord` (dataclass) | New | One recorded download | - | `_record` |
| `Usage` (dataclass) | New | What one network used on one day | - | `Checkpoint._new_usage`, `DownloadStore.usage` |
| `_path`, `_networks_text` | New | Convert a path and a list of networks | stored value ↔ value | `_request`, `_part`, `_record`; `add`, `set_networks` |
| `_request`, `_part`, `_record` | New | Build the objects from a database row | row → object | `_find`, `list_all` |
| `_without_query` | New | Removes the query string, which can hold a token | address → address | `complete` |
| `_find` | New | Reads one download or raises a clear error | connection, ID → `DownloadRecord` | most methods of `DownloadStore` |
| `_forget_pieces` | New | Deletes the piece records, keeps the used data | connection, ID | `set_part`, `cancel` |
| `DownloadStore` | New | All stored facts about downloads | database | `open_store` |
| `DownloadStore.add` | New | Records a new download as queued | request → `DownloadRecord` | `get_file` |
| `DownloadStore.get`, `DownloadStore.list_all` | New | Read one or all downloads | ID → record; none → records | the commands, `pause_interrupted` |
| `DownloadStore.change_state` | New | Changes the state, if that is allowed | ID, state, error | `Download`, `continue_file`, `pause_if_interrupted` |
| `DownloadStore.set_part` | New | Remembers a new `.part` file | ID, `PartRecord` | `_open_part` |
| `DownloadStore.set_part_inode` | New | The user confirmed that it is the same file | ID, inode | `_reopen` |
| `DownloadStore.replace_link` | New | Saves an accepted new link | ID, address, version | `actions.replace_link` |
| `DownloadStore.set_networks` | New | Saves other chosen networks | ID, names or `None` | `_change_networks` |
| `DownloadStore.cancel` | New | Forgets the file and pieces, keeps link and usage | ID | `_cancel` |
| `DownloadStore.remove` | New | Deletes the download; adds its usage to `removed_usage` | ID | `_remove` |
| `DownloadStore.used_on` | New | All bytes of each network on one day, also of removed downloads | day → bytes by network | only tests; for the data limits of milestone 7 |
| `DownloadStore.set_final_path` | New | Records the final name before the rename | ID, path, SHA-256 | `_publish` |
| `DownloadStore.complete` | New | Marks it as completed, removes the query string | ID | `_publish`, `_finish_without_network` |
| `DownloadStore.save_progress` | New | Records pieces and usage in one transaction | ID, piece numbers, usage | `Checkpoint._save_now` |
| `DownloadStore.completed_pieces` | New | The recorded pieces and their networks | ID → network by piece number | `_restore` |
| `DownloadStore.saved_bytes` | New | Saved bytes of every download | none → bytes by ID | `_show_list`, `find_old_file` |
| `DownloadStore.usage` | New | Usage of each network, all days together | ID → usage | `_restore` |
| `SettingsStore`, `SettingsStore.get`, `SettingsStore.set` | New | Settings as names and texts | name → text; name, text | only tests, for now |

### `store/locks.py`, `store/locks_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `DownloadLock` (protocol) | New | A held lock, with `release` | - | `hold` |
| `DownloadLocks` (protocol) | New | `try_lock` for one download | ID → lock or `None` | `hold`, `LocalSystem` |
| `hold` | New | Holds a lock during a block | locks, ID → yes/no | `hold_or_refuse`, `pause_if_interrupted` |
| `pause_interrupted` | New | Finds downloads that say "running" but have no program | store, locks → IDs | `open_store` |
| `pause_if_interrupted` | New | Marks one of them as paused | store, locks, ID → yes/no | `pause_interrupted` |
| `FileLocks`, `FileLocks.try_lock` | New | One lock file for each download | ID → `FileLock` or `None` | `linux_system`; `hold` |
| `FileLock`, `FileLock.release` | New | Closing the file frees the lock | none | `try_lock`; `hold` |

### `engine/states.py`, `engine/checkpoint.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `DownloadState` (enum) | New | The nine states | - | `store` and `engine` |
| `InvalidStateChangeError` | New | A change that is not allowed | old, new | `check_change` |
| `can_change` | New | Is the change allowed? | old, new → yes/no | `check_change`, `_stopped`, `check_can_cancel` |
| `check_change` | New | Raises if it is not | old, new | `change_state`, `DownloadStore.cancel` |
| `local_today` | New | The user's calendar day | none → date | `_new_usage` |
| `_Written`, `_Counted` (dataclasses) | New | Written but not synced; already recorded | - | `Checkpoint` |
| `Checkpoint` | New | Records pieces and usage in a safe order | store, ID, part, disk, members, limits, function for saved pieces | `Download._checkpoint` |
| `Checkpoint.add` | New | Takes a piece that was written | member, size, piece | `NetworkDownload._store`, `WholeDownload.run` |
| `Checkpoint.running` | New | Saves during a block and once at its end | none | `_in_pieces`, `_in_one_go` |
| `Checkpoint._save_regularly` | New | Saves after new pieces, or every 3 seconds | none | `running` |
| `Checkpoint._save` | New | Lets a started save finish | none | `running`, `_save_regularly` |
| `Checkpoint._save_now` | New | Sync, then one transaction, then tells the board | none | `_save` |
| `Checkpoint._sync` | New | `fdatasync` in a thread; never repeated after an error | group | `_save_now` |
| `Checkpoint._new_usage` | New | Only what is new since the last save | totals, group → usage | `_save_now` |
| `_total` | New | The counts of a network now | member → `_Counted` | `Checkpoint` |

### `engine/resume.py`, `engine/replace.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `ResumeOptions` (dataclass) | New | `--same-file`, `--restart` and what the user agreed to | - | `run_continue`, `get_file` |
| `ResumeRefusedError` | New | Says why it cannot continue, and offers `--restart` | ID, reason | `Existing.open`, `choose_matching` |
| `Existing` (dataclass) | New | What an earlier run left behind | - | `_restore` |
| `Existing.done_bytes`, `Existing.is_whole` (properties) | New | Bytes of the recorded pieces; is that everything? | none → number; yes/no | `Download` |
| `Existing.open` | New | Opens the `.part` file if size and inode are right | same file → `PartFile` | `_reopen` |
| `Match` (enum) | New | Same ETag, same date, same size only, different | - | `compare` |
| `compare` | New | Compares two versions | saved, found → `Match` | `choose_matching`, `accept_new_link` |
| `choose_matching` | New | The networks that still offer the same file | existing, checks, checksum → checks, warning | `_still_the_same` |
| `accept_new_link` | New | The rule for a new link | saved, checks, checksum → version, warning | `actions.replace_link` |
| `was_moved` | New | Did a kill come just after the rename? | `PartRecord`, final path → yes/no | `_finish_without_network`, `refuse_if_moved` |
| `_part_to_continue` | New | Refuses downloads without anything to continue | record → `PartRecord` | `actions.replace_link` |
| `replace_link` | New | Checks the new link and saves it if it fits | platform, store, ID, address | `replace._replace` |
| `run_replace_link` | New | The `replace-link` command | the same → exit code | `cli.main` |

### `engine/local.py`, `engine/local_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Disk` (protocol) | New | `sync_data` and `sync_folder` | - | `Download`, `Checkpoint` |
| `LocalSystem` (dataclass) | New | State folder, locks and disk | - | the commands |
| `LinuxDisk.sync_data` | New | `os.fdatasync` | descriptor | `sync_part` |
| `LinuxDisk.sync_folder` | New | Makes file names in a folder safe | path | `storage.sync_folder` |
| `linux_system` | New | Builds the Linux `LocalSystem` | state folder → `LocalSystem` | `cli.main` |

### `engine/storage.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `PartFile` | Changed | Now has the inode | - | the storage functions |
| `_explain` | Changed | Also explains a file that is too large for the drive | `OSError` → `StorageError` | the storage functions |
| `create_part_file` | Changed | Gives the inode; uses `_check_space` | folder, name, size → `PartFile` | `_open_part`, in a thread |
| `PartProblem` (enum) | New | Missing, wrong size, other inode | - | `reopen_part_file` |
| `reopen_part_file` | New | Opens an earlier file if it is as we left it | path, name, size, inode → `PartFile` or `PartProblem` | `Existing.open` |
| `_check_space` | New | Stops early if the disk is too full | folder, bytes | `create_part_file`, `reopen_part_file` |
| `PartCheck` (enum) | New | Same, missing, replaced | - | `look_at_part` |
| `look_at_part` | New | Is it still our file? | path, inode → `PartCheck` | `delete_part`, `find_old_file` |
| `delete_part` | New | **The only place that deletes a `.part` file** | path, inode, agreed → `PartCheck` | `_cancel`, `_delete_old_part` |
| `remove_placeholder` | New, removed in milestone 6 | Removed our empty file after a kill during the rename | path | `_publish`, `_delete_old_part`, `_cancel` |
| `set_size` | New | Gives the file its size; replaces `cut_to` | part, size | `_in_pieces`, `WholeDownload._receive` |
| `sync_part`, `sync_folder` | New | Make data and names safe, explain errors | part or folder, disk | `Checkpoint._sync`, `_publish`; `open_part_file` |
| `reserve_name`, `move_to_reserved` | New, replaced in milestone 6 by `find_free_name` and `move_to_free_name` | Took a free final name with an empty file, then renamed | part → path; part, path | `_publish` |
| `open_part_file` | Changed | Creates or reopens, records, closes; never deletes | function, disk, function that records → `PartFile` | `_open_part`, `_reopen` |
| `verify_checksum` | Changed, `read_fingerprint` since milestone 6 | Reports how much it has read; the error shows both values | part, checksum, function for progress | `_complete` |

Removed: `cut_to`, `publish`, `delete_unfinished_part` and `_abandon`.

### `engine/downloader.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `DownloadResult`, `Progress` | Changed | Verified, earlier bytes, http redirect; bytes read by the checksum | - | `Download` |
| `only_networks`, `has_ranges` | Changed | Renamed from `_only` and `_has_ranges`, so `replace.py` can use them | as before | `_run`, `actions.replace_link`; `only_networks` also by `_in_pieces` |
| `is_downloadable` | New | Did the link check find a file? | report → yes/no | the same two |
| `retry_text`, `failed_networks_text` | New | The lines about networks without an answer | `Retry` or report → text | the same two |
| `_explain` | New | An error text that is sure to hold no address, and its code | error → text, code | `Download.run` |
| `Download` | Changed | Now also gets the record, the store, the disk and the options | - | `command._download` |
| `Download.progress` | Changed | Also the bytes read by the checksum | none → `Progress` | `ProgressPrinter`, `_show_until_done` |
| `Download.run` | Changed | Records paused or failed, whatever happens | none → `DownloadResult` | `_show_until_done` |
| `Download.pause` | New | Stops `run`; finished pieces are saved | none | only tests; for the dashboard |
| `Download._stopped` | New | Records the state at the end, even when cancelled | state, error | `run` |
| `Download._run_with_one_reason` | New | One clear error out of a group | none → `DownloadResult` | `run` |
| `Download._run` | Changed | Restore, wait for a network, check the link, compare, download | none → `DownloadResult` | `_run_with_one_reason` |
| `Download._warn_of_downgrade` | New | Warns once about https → http | none | `_run`, `Supervisor`, `WholeDownload` |
| `Download._result` | New | Builds the result | path → `DownloadResult` | `_run` |
| `Download._restore` | New | Loads usage and pieces of earlier runs | none | `_run` |
| `Download._finish_without_network` | New | If all bytes are there, only the last steps are left | none → path or `None` | `_run` |
| `Download._still_the_same` | New | Compares with the server, shows warnings | existing, checks → checks | `_run` |
| `Download._wait_for_network` | New | Waits without a limit if none is connected | none | `_check_link` (milestone 5) |
| `Download._set_waiting` | New | Records and shows waiting | yes/no | `_wait_for_network`, `_in_pieces`, `Supervisor` |
| `Download._report_missing` | Changed | A name from an earlier run may come back | names | `_run` |
| `Download._in_pieces` | Changed | Uses the old piece size and pieces, runs the checkpoint | report, address, checks → path | `_run` |
| `Download._in_one_go` | Changed | Records the file and runs the checkpoint | report, address → path | `_run` |
| `Download._open_part`, `Download._reopen` | New | Create or reopen the file, and record it | name, version, piece size; existing → `PartFile` | `_in_pieces`; `_open_part` also by `_in_one_go`, `_reopen` also by `_finish_without_network` |
| `Download._delete_old_part` | New | For `--restart`, only after the link works | none | `_in_pieces`, `_in_one_go` |
| `Download._checkpoint` | New | Builds the `Checkpoint` | part, function → `Checkpoint` | `_in_pieces`, `_in_one_go` |
| `Download._complete` | Changed | Checksum with progress, then `_publish` | part → path | `_in_pieces`, `_in_one_go`, `_finish_without_network` |
| `Download._show_verified` | New | Remembers how much was read | bytes | `read_fingerprint` |
| `Download._publish` | New | Sync, record the name, rename, sync the folder, record completed | part → path | `_complete` |

### `engine/command.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `format_progress` | Changed | Shows the checksum progress | `Progress` → lines | `show` |
| `ProgressPrinter._erase` | Changed | Starts at the first column, so `^C` leaves nothing behind | none | `tell`, `show` |
| `_verdict` | New | "Verified", "Matches the MD5 checksum" (or SHA-1), or "Complete, checksum not provided" | result → text | `_summary` |
| `_summary` | Changed | Also the bytes that were already there | result, seconds → text | `_show_until_done` |
| `open_store` (in `actions.py`) | New | Opens the database, corrects killed downloads | local → `DownloadStore` | every command with a database |
| `hold_or_refuse` (in `actions.py`) | New | The lock, or a clear error | local, ID | the commands that change a download |
| `get_file` | Changed | Records the download, then runs it | platform, local, request | `run_get` |
| `continue_file` | New | Checks the state, then runs an old download | platform, local, ID, options, retry, networks | `run_continue` |
| `_change_networks` (in `actions.py`) | New | Refuses a wrong name before anything changes | platform, store, ID, names | `queue_again` |
| `check_can_continue` (in `actions.py`) | New | `resume` or `retry`: names the right one | ID, state, retry | `queue_again`, `_before_restart` |
| `_download` | New | Runs a `Download`; says what is kept and what to do next | platform, local, store, record, options | `get_file`, `continue_file` |
| `_next_step` | New | The next command for the user | record, error → text or `None` | `_download` |
| `_show_until_done` | New | Runs the download and the display together | download, printer | `_download` |
| `run_async` | New | `asyncio.run`, and SIGTERM pauses like Ctrl+C | coroutine → its result | all commands with a database |
| `exit_code_of` | New | Explains errors and gives the exit code | function → code | the same |
| `run_get` | Changed | Uses the two functions above | platform, local, request → exit code | `cli.main` |

### `engine/manage.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `ask_user` | New | Asks; only a clear yes counts | question → yes/no | `run_cancel`, `run_continue`, `run_remove_finished` |
| `_place`, `_amount`, `format_list`, `_show_list`, `run_list` | New | The `list` command | local → exit code | each other; `run_list` by `cli.main` |
| `OldFile` (dataclass, in `actions.py`), `_question` | New | The file that would be deleted, and the question | - | `_user_agrees` |
| `find_old_file` (in `actions.py`) | New | Looks at that file | store, record → `OldFile` or `None` | `_before_cancel`, `_before_restart` |
| `_user_agrees` | New | Asks, unless there is no file or `--yes` was given | file, yes, ask → yes/no | `run_cancel`, `run_continue` |
| `_before_cancel`, `check_can_cancel` (in `actions.py`) | New | Check before asking | local, ID → `OldFile` or `None`; record | `run_cancel`; `_before_cancel`, `actions.cancel` |
| `refuse_if_moved` (in `actions.py`) | New | Never deletes a file that is already complete | record | `check_can_cancel`, `_before_restart` |
| `_cancel`, `run_cancel` | New | Delete the file, then the record of it | local, ID → exit code | `cli.main` |
| `_before_restart` | New | The same check for `--restart` | local, ID, retry → `OldFile` or `None` | `run_continue` |
| `run_continue` | New | The `resume` and `retry` commands | platform, local, ID, options → exit code | `cli.main` |
| `actions.remove` | New | Refuses if there is still a `.part` file, else forgets the download | store, ID → record | `_remove` |
| `_about_the_file` | New | Says that the downloaded file is kept | record, exists → text | `_remove` |
| `_remove`, `_remove_one`, `run_remove` | New | `remove ID`: takes a download off the list | local, ID → exit code | `cli.main`; `_remove` also by `_remove_all` |
| `_finished`, `_count_question`, `_remove_all`, `run_remove_finished` | New | `remove --finished`: lists, asks, removes only those it asked about | local, yes, ask → exit code | `cli.main` |

### Other files in `engine/`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `RemoteFileChangedError` | Changed | Another text | difference | as before |
| `Limits` | Changed | `usage_seconds` and `link_check` are new | - | as before |
| `Member.restore` | New | Adds what earlier runs recorded | usage | `_restore` |
| `NetworkStats.add_saved`, `NetworkStats.add_speed` | New | Replace `add_piece`: count when recorded, speed when received | size; size, seconds | `_save_now`; `_store` |
| `PieceState`, `PieceBoard` | Changed | A new state "written"; can start with finished pieces | - | `_in_pieces` |
| `PieceBoard.written` | New | Written, but not safe yet | attempt | `_store` |
| `PieceBoard.finish` | Changed | Now called only when the piece is recorded | piece | `Checkpoint._save_now`, as its function for saved pieces |
| `PieceJob` | Changed | Now has the checkpoint | - | `_in_pieces` |
| `NetworkDownload._store` | Changed | Writes, then gives the piece to the checkpoint | attempt, data | `_try_piece` |
| `AddressBook`, `AddressBook.renew` | Changed | Report an http redirect | session, failed address | `_recover` |
| `Supervisor` | Changed | Two more functions to call: waiting, http redirect | - | `_in_pieces` |
| `Supervisor._watch`, `Supervisor._stop_if_hopeless` | Changed | Without any network there is no time limit | group; none | `run`; `_watch` |
| `Supervisor._report_waiting` | New | Tells the download that it has to wait | none | `_watch` |
| `Supervisor._serve`, `Supervisor._show_retry` | Changed, new | Ask again, and show that in the progress | interface, member, reply; member, `Retry` | `_apply`; `check_network` |
| `Supervisor._may_join`, `Supervisor._download` | Changed | Report an http redirect | as before | `_serve` |
| `WholeDownload`, `WholeDownload.run`, `WholeDownload._renew`, `WholeDownload._receive` | Changed | Use the checkpoint, report an http redirect, use `set_size` | as before | as before |

### `probe/`, `netif/` and `cli.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `CheckLimits` (dataclass) | New | Times and tries of a link check | - | `Limits`, `check_link` |
| `Retry` (dataclass), `Retry.note` | New | A network will ask again, and why | - | `check_network` |
| `Reply`, `NetworkCheck`, `Trace` | Changed | Remember http redirects, tries, and networks left behind | - | as before |
| `LinkReport.downgraded` (property) | New | Did any network leave https? | none → yes/no | `judge`, `_run`, `actions.replace_link` |
| `_ignore` | New | The default if nobody wants to know about retries | `Retry` | `check_network` |
| `_ask_once` | New | One try, with a new session | platform, interface, trace, limits → `Reply` | `check_network` |
| `check_network` | Changed | Up to three tries within one time limit | platform, interface, address, limits, function → `NetworkCheck` | `check_link`, `Supervisor._serve` |
| `_stop_waiting_after`, `_left_behind` | New | Go on without slow networks | seconds, tasks; interface → `NetworkCheck` | `check_link` |
| `check_link` | Changed | Takes limits and a function for retries | platform, address → `LinkReport` | `run_check`, `_run`, `actions.replace_link` |
| `is_downgrade` | New | From https to http? | two addresses → yes/no | `_follow` |
| `_DroppedError`, `_ask_only_once` | New | Stop the hidden repeat of aiohttp | request, handler → response | `_follow` |
| `_follow`, `failure` | Changed | Remember an http redirect | as before | `_request`; also `checker.py` |
| `request_link`, `_request` | Changed, new | Split: `_request` explains errors, `request_link` adds the http redirect | session, trace → `Reply` | as before; `request_link` |
| `downgrade_warning` | New | The warning about http | has checksum → text | `format_report`, `_warn_of_downgrade`, `actions.replace_link` |
| `tries_text`, `failed_networks` | New | "(tried 3 times)"; the reason for each network | check; report → text | `_network_lines`, `failed_networks_text` |
| `judge`, `_judge` | Changed, new | `_judge` decides, `judge` adds the advice about http | address, checks → `LinkReport` | `check_link`; `judge` |
| `_network_lines`, `format_report`, `run_check` | Changed | Show tries and the http warning | as before | as before |
| `_show_retry` (in `probe/command.py`) | New | Prints a retry | `Retry` | `check_network` |
| `EncryptedCookieJar.update_cookies_from_headers` | New | Marks every cookie from https as `Secure` | headers, address | aiohttp |
| `open_session` | Changed | The new cookie store; `connect_seconds` | name, servers, binder → session | as before |
| `Command` | Changed | `LIST`, `RESUME`, `RETRY`, `CANCEL`, `REMOVE`, `REPLACE_LINK` | - | `build_parser`, `main` |
| `_new_networks` | New | Reads `--networks`; "all" means every network | text → names | the parser |
| `_add_manage`, `_add_continue`, `_add_remove`, `_add_yes` | New | Add the new commands and options | subparsers or parser | `build_parser`; `_add_manage` |
| `build_parser`, `main` | Changed | Know the new commands | as before | as before |

### Tests
- `test_states.py`: every possible change between two states.
- `test_store.py`: migrations, one thread, several processes, a killed process, usage by
  day, removing without losing usage, IDs that are never used again.
- `test_checkpoint.py`: the order of write, sync and record; errors in each step.
- `test_resume.py`: a missing, swapped or resized file, a changed remote file, many
  pauses, a kill just before and just after the rename, waiting for a network.
- `test_manage.py`: `list`, `cancel`, `retry`, `remove` and their questions.
- `test_replace_link.py`: which new links are accepted, and `--networks` on `resume`.
- `test_encryption.py`: https → http with a real TLS server; what reaches the http side.
- `test_link_retry.py`: a network that fails once and then works, real answers, time
  limits, a late network that joins, the reasons in each command.
- `test_kill.py` (lab): `SIGKILL` for real processes. Three downloads are killed up to six
  times each at random moments, and five more during their last steps. After each kill
  every recorded piece must be in the file. At the end the SHA-256 must be right, and the
  log of the server must show no second request for a recorded piece. Then `remove` must
  keep the file and the usage.
- `test_lab.py`: `test_pause_kill_and_resume_real_processes` and
  `test_silent_network_is_asked_again` are new.
- Changed: `test_download.py`, `test_get_command.py`, `test_link_check.py`,
  `test_pieces.py`, `test_storage.py`, `test_stress.py`.

## 4. Flow
**A new download**
1. `main` calls `run_get`. `get_file` opens the database with `open_store`, which first
   lets `pause_interrupted` correct killed downloads. It records the download, takes its
   lock and starts `Download.run`.
2. `_run` calls `check_link`. `check_network` asks again if there is no answer. Once a
   network works, `_stop_waiting_after` gives the others 3 more seconds.
3. `_open_part` creates the `.part` file, syncs the folder and records the file.
4. A worker calls `_store`, which writes the piece and calls `Checkpoint.add`.
5. `Checkpoint._save_now` takes all waiting pieces, calls `_sync`, then `save_progress`.
   Only then does `PieceBoard.finish` count them as done.
6. After the last piece, `_complete` calls `read_fingerprint` (until milestone 6:
   `verify_checksum`), and `_publish` syncs the file, records the final name, renames the
   file, syncs the folder and records `completed`.

**Resume**
1. `run_continue` calls `continue_file`, which checks the state and starts the same
   `Download.run`. With `--restart`, the user is asked first.
2. `_restore` loads usage and pieces. `_finish_without_network` opens the file, which
   checks size and inode. If all bytes are there, it goes on with `_complete`.
3. After the link check, `_still_the_same` compares the server with the saved version.
4. `_in_pieces` gives the finished pieces to `PieceBoard`, so only the others are
   fetched.

**Replace a link:** `run_replace_link` → `_replace` → `replace_link` → `check_link` →
`accept_new_link` → `DownloadStore.replace_link`. The file and the state do not change.

**Remove:** `run_remove` → `_remove` → `actions.remove` → `DownloadStore.remove`, which
moves the usage and deletes the rest in one transaction.

## 5. Decisions
- **The order is write, `fdatasync`, commit.** If the power fails before the commit, the
  piece is not recorded and is fetched again. After the commit, data and record are both
  on the disk. The other order could record a piece that never reached the disk, and the
  final file would be wrong.
- **Pieces are synced in groups.** Pieces that arrive during a sync form the next group.
  A slow disk gives larger groups, and the workers do not wait.
- **A failed `fdatasync` is not repeated.** Linux may already have dropped the data and
  would report success the second time. The download fails and records nothing.
- **One connection in one thread.** The event loop is never blocked, and calls run in
  order. WAL lets another `splice` read at the same time, and `synchronous=FULL` makes a
  commit safe against power loss.
- **A lock file for each download, not a process ID.** The kernel frees the lock when a
  process dies. So a download that says "running" but is not locked was killed.
- **The database alone is not trusted.** Size and inode of the file and the version on
  the server are compared. If only the size can be compared, a checksum is needed.
- **A new link** needs the same size and the same strong ETag. With only the same size it
  needs a checksum, and the user is told that the checksum decides at the end.
- **The `.part` file is deleted only by `cancel` and `--restart`,** after a question.
  `--yes` never deletes a file with another inode.
- **`remove` keeps the usage.** It is added to `removed_usage`, which holds no link and no
  file name, because daily data limits need it. `secure_delete` overwrites the link in the
  database file. `AUTOINCREMENT` makes sure that no ID is used twice.
- **Usage is saved as differences,** every 3 seconds and with each piece. After a database
  error it is not saved again, because we cannot know if the last commit worked.
- **Only silence is asked again** (milestone 6 gives each cause its own outcome)**:** timeouts, DNS failures and dropped connections. A 403,
  404 or 503 is an answer. All tries of a network share 15 seconds, and connecting may
  take 5 of them. aiohttp repeats a dropped GET without telling us, so that is turned off
  for the link check.
- **https → http is allowed but not silent.** Many download sites do it. Splice warns and
  recommends a checksum. Cookies from https are marked `Secure`, so they stay on https.
- **The kill tests were tested too.** With a copy that recorded pieces before writing
  them, they reported a piece that was not on the disk. With a copy that ignored the
  records, the database refused to record a piece twice; with that protection also off,
  the tests reported a piece that was fetched again.

### Known limits
- **Duplicate downloads with a very slow network.** To avoid waiting for the slowest
  network at the end, a fast network fetches its unfinished pieces too. If a very slow
  network joins, this can waste a lot of data. In one lab run, 3.5 MB of a 20 MB file were
  fetched twice, and the slow network did not finish a single piece. The file is right,
  but on a phone this costs mobile data. To be fixed before milestone 7.
- **A kill in the moment between creating the `.part` file and recording it** leaves an
  empty `.part` file. Splice does not know it, so `cancel` does not delete it, and the next
  try uses the name `file (1).iso`. No data is lost.
- **The built program (`dist/splice`) runs as two processes.** `SIGKILL` to only the first
  one leaves the download running without a terminal. The lock then makes `resume` say
  that it is running, so nothing is damaged. `pkill -KILL -x splice` ends both, and
  `resume` works again. Ctrl+C and SIGTERM work normally.
- **FAT and exFAT drives** can give a file another inode number. Splice then asks for
  `--same-file` or `--restart`.
- **One terminal cannot pause a download that runs in another one.**
- **A download in one go,** from a server that cannot send parts, cannot be continued.
  Since milestone 6 it can be paused and continued once all of its bytes are there.
- **After a kill,** up to 3 seconds of data usage are missing. Around midnight, up to 3
  seconds may count for the next day.
- **A checksum can only be given with `get`,** not later.

### Not tested
- A real power cut or a restart of the computer. The order of the writes is tested with a
  disk that reports each step, and a kill with real processes. `SIGKILL` does not lose
  data that Linux still holds in memory, so it cannot replace a power cut.
- FAT and exFAT drives, real phones, and files above 4 GB.
- The built program in the automatic tests. It was killed, paused and resumed by hand in
  the lab.
- A kill during `cancel`, `remove`, `replace-link` or `--restart`.
