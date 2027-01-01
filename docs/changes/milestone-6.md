# Milestone 6: the dashboard

Parts 1 and 2 are built: what the API was missing for the design, and serving the built page. The
dashboard itself comes next.

## 1. Summary
Every finished file is now read once more before it gets its final name, also without a checksum.
This gives its SHA-256, from which the dashboard will draw the picture of the file. The result of the
checksum, the SHA-256 and the time of completion are kept in the database and sent by the API. Live
updates now also say how many bytes of each running piece have arrived, for every network that
fetches it. `make build` puts the built page into the Python package, and the server shows it to
logged-in browsers.

Between parts 2 and 3, an older bug was fixed: a kill in the last moment could leave an empty file with
the right name, and the download became `test (1).bin`. Splice no longer creates an empty file.

## 2. Files
All are in `src/downloader/`. `api/static.py` is new, and the others were changed.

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
| `engine/command.py` | Says "Reading the file for its fingerprint" if nothing is compared |
| `engine/states.py` | Only a comment: when `completed` can follow `downloading` |
| `store/migrations.py` | Migration 4: `sha256`, `checksum_result` and `completed_at` |
| `store/models.py`, `store/downloads.py` | Keep and load these three |
| `api/output.py`, `api/routes.py`, `api/updates.py` | Send the new fields |
| `api/static.py` | Finds and loads the built dashboard |
| `api/page.py`, `api/server.py` | Serve it |
| `api/access.py` | The security policy allows the files of the page, and nothing else |

`Makefile` copies `web/dist` to `static/`, and builds a wheel and the binary with it. `.gitignore` leaves
this copy out.

Tests: `test_fingerprint.py`, `test_piece_progress.py`, `test_static.py` and `test_kill_steps.py` (with its
program `kill_steps.py`) are new. `Dashboard`, the page of the tests,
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
| `Progress` (dataclass) | Changed | New field `has_checksum` | - | `Download.progress`, `format_progress` |
| `Download.piece_map` | Changed, was `pieces` | Also the piece size and the progress | none → `PieceMap` | `DownloadManager.piece_map` |
| `Download._in_one_go` | Changed | Records the complete file as one piece | report, link, members → path | `_run` |
| `Download._complete` | Changed | Always reads the file, then publishes it | part → path | `_in_pieces`, `_in_one_go`, `_finish_without_network` |
| `Download._finish_without_network` | Changed | Also removes the old name of a file that has both | none → path or `None` | `_run` |
| `Download._publish` | Changed | Records the SHA-256 with the final name, then moves the file there. If the name is taken, it tries the next one | part, SHA-256 → path | `_complete` |
| `WholeDownload.run` | Changed | Remembers the network that delivered the file, in `network` | none | `_in_one_go` |
| `DownloadManager.piece_map` | Changed, was `pieces` | Gives a `PieceMap` | ID → `PieceMap` | `Routes.show`, `LiveUpdates._show` |
| `format_progress` | Changed | Other words if there is no checksum | `Progress` → lines | `ProgressPrinter.show` |

### `store/`
| Name | New or changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `ChecksumResult` (enum) | New | `matches`, `wrong`, `not_given` | - | `DownloadRecord`, `DownloadStore` |
| `DownloadRecord` (dataclass) | Changed | New fields `sha256`, `checksum_result`, `completed_at` | - | `_record` |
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
| `map_fields` | New | `piece_count`, `piece_size` and `fetching` | `PieceMap` → JSON | `Routes.show`, `LiveUpdates._show` |
| `Routes.show`, `LiveUpdates._show` | Changed | Use `map_fields` | as before | as before |
| `StaticFile`, `StaticFiles` (dataclasses) | New | One file with its type; the page and its files by name | - | `load_static`, `Pages` |
| `built_folder` | New | The folder `static` inside the package | none → folder | `open_server` |
| `load_static`, `_read` | New | Load the whole page into memory; one file | folder → `StaticFiles`; file → `StaticFile` | `open_server`; `load_static` |
| `open_server` | Changed | Loads the page in a worker thread. `dashboard` is another folder, for tests | as before | as before |
| `Pages` | Changed | Also gets the `StaticFiles` | access, live, files | `open_server` |
| `Pages.home` | Changed | The dashboard, or how to log in, or how to build it | request → page | `GET /` |
| `Pages.asset` | New | One script, style or font | request → file | `GET /assets/{name}` |
| `_file` | New | A reply with the right type | `StaticFile` → reply | `home`, `asset` |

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
- New cases in `test_pieces.py`, `test_store.py`, `test_resume.py`, `test_storage.py` and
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

**The page**
1. `make build` runs Vite, copies its files into the package and then builds the wheel and the binary.
2. `open_server` calls `load_static` with `built_folder` in a worker thread, before anything else starts.
3. `Pages.home` sends the page to a logged-in browser. This asks for its files, and `Pages.asset` finds
   them by name.

## 5. Decisions
- **The page is kept in memory.** It has less than a megabyte. A name that was not loaded cannot be read,
  so there is no path to check. A new build needs a restart of the server.
- **Its files need the login too,** because there is no reason to make an exception. The pages for
  strangers need no files.
- **Our own list of file types.** The list of the system is different on each computer, and a browser
  refuses a script with the wrong type.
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
- Empty files that the old bug left are still there. Splice does not touch them, because they could belong to
  the user.
- On FAT and exFAT drives the inode can change when they are connected again. If Splice is killed between the
  rename and the last record, and the drive is removed before it continues, it does not recognise the file.
  The file is complete and has its right name, but the download cannot be continued.
- The safe rename was tested on the drives of one computer, and the hard link with a simulated error. Neither
  was tested on a real FAT, exFAT or network drive.
