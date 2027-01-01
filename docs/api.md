# The local API

Start it with `splice serve`. It listens only on `http://127.0.0.1:8080`, or on the port that
you chose with `--port`.

In the tables, `?` marks a field that may be left out. An unknown field is an error.

## Every request
- `Host` must be `127.0.0.1` or `localhost`, with the port of the server.
- Requests that change something need an `Origin` that matches `Host`, such as
  `http://127.0.0.1:8080`. Browsers add it by themselves.
  The page of `make dev` has another port. Vite changes its `Host` and `Origin` to those of the server,
  and no others. The server itself has no exception for it.
- Everything except `/`, `/login` and `/login.css` needs the login cookie.
- All headers together, with the cookies, may have at most 64 KB.
- A body must be JSON, with `Content-Type: application/json`, and at most 64 KB.

## Errors
Every error has the same format. `action` is the next step for the user, or `null`.

```json
{"error": {"code": "not_logged_in", "message": "This browser is not logged in.",
           "action": "Run `splice login` in a terminal and open the link."}}
```

| Status | Code | Meaning |
| --- | --- | --- |
| 400 | `invalid_input` | A value is wrong; the message names it |
| 401 | `not_logged_in` | The cookie is missing, wrong, too old or logged out |
| 403 | `wrong_host`, `wrong_origin` | The request does not come from the page of the server |
| 404 | `unknown_address`, `not_found` | There is nothing at this address; there is no such download or network |
| 405 | `wrong_method` | The address exists, but not with this method |
| 413 | `too_large` | The body is larger than 64 KB |
| 409 | many | The download is not in the right state, or a terminal runs it. `message` says which, `action` what to do |
| 415 | `not_json` | The body is not JSON |
| 431 | `too_many_cookies` | The headers are larger than 64 KB, because of cookies that other local programs saved for this address |
| 500 | `database`, `system`, `unexpected` | Something failed in Splice or on this computer |
| 503 | `stopping` | Splice is stopping |

`/` is the dashboard, and `/assets/...` are its scripts, styles and fonts. The page may load only
these, and nothing may be written into the HTML itself: no scripts, no styles and no other sites.
Without `make build`, `/` says that the dashboard is missing.

The two pages for people, `/` and `/login`, answer 401 and 431 with a short HTML page instead. A
login link that was answered with 431 is not used up. It works after clearing the cookies.

## Logging in
`GET /login?token=...`

`splice serve` and `splice login` print this link. It works once, for 10 minutes, and a newer
link replaces it. The reply sets the cookie `splice_session` and redirects to `/`. Scripts
cannot read the cookie. It is valid for 30 days, also after a restart of the server.

## Logging out this browser
`POST /api/logout`, without a body

| Reply | When |
| --- | --- |
| 204, no body | This browser is logged out, and its cookie is deleted |
| 401 `not_logged_in` | It was not logged in |

- Every tab of this browser is logged out. Other browsers stay logged in.
- The cookie stops working on the server too, so a copy of it is useless.
- The live connections of this browser are closed.
- Downloads go on. None is stopped or paused.

## Logging out every browser
```sh
splice logout
```

This makes a new session secret, so every cookie stops working at once. It works with and
without a running server. An unused login link stops working too, because somebody else may
have seen it. `splice login` prints a new one.

A running server closes all live connections within about a second. Downloads go on. None is
stopped or paused.

## Networks
| Request | Body | Reply |
| --- | --- | --- |
| `GET /api/networks` | - | `{"networks": [...]}`: the connected ones first, then those that were used before |
| `PUT /api/networks/{id}/limit` | `{"daily_bytes": 2000000000}`, or `null` for no limit | 200, the network |
| `POST /api/link-check` | `{"url": "https://...", "watch"?}` | 200, the result of the check |

```json
{"id": 1, "label": "Home", "recognised": true, "name": "wlan0", "type": "Wi-Fi",
 "connected": true, "ip": "192.168.1.5", "reachability": "online", "reason": null,
 "limit": {"daily_bytes": null, "used_today": 52428800, "enforced": false}}
```

- `id` belongs to the phone, Wi-Fi or adapter. `name` is its interface, which can change.
- `recognised` is `false` if only the interface name is known.
- `reachability` is `checking`, `online`, `login page` or `offline`, and `null` if it is not connected.
- `color` and `pattern` say how a new download would show this network now. They mean the same as in a
  [download](#downloads), and are `null` if it is not connected. They can change when a download starts.
- `enforced` is `false`: a limit is saved and shown, but nothing stops at it before milestone 7.

The link check answers 200 also if the link does not work. Then `result` says why:

```json
{"result": "ready_multi", "explanation": "...", "next_step": "...", "reason": null,
 "warnings": [], "url": "https://host/a.iso?...",
 "file": {"name": "a.iso", "size": 900, "content_type": "...", "last_modified": "..."},
 "networks": [{"name": "wlan0", "label": "Home", "type": "Wi-Fi", "outcome": "ranges work",
               "message": "...", "usable": true, "ranges": true, "status": 206, "tries": 1,
               "retry_after": null, "final_url": null, "downgraded": false, "size": 900}]}
```

`watch` is a text of at most 64 characters that the page makes up. With it, the answer of each network is also
sent over the [live connection](#live-updates) as soon as it comes. The reply still has all of them.

Without an answer, `outcome` says what the problem is: `no internet`, `DNS lookup failed`, `name not found`,
`no connection to the server`, `timed out` (connected, but the server is too slow) or `connection failed`.

The result codes are explained in the [README](../README.md#checking-a-link).

## Downloads
| Request | Body | Reply |
| --- | --- | --- |
| `GET /api/downloads` | - | `{"downloads": [...]}`: all that are not in the history |
| `GET /api/downloads/{id}` | - | One download, with everything about its [pieces](#pieces) |
| `POST /api/downloads` | `{"url", "folder"?, "networks"?, "connections"?, "checksum"?}` | 201 at once. The link is checked later |
| `POST /api/downloads/{id}/pause` | - | 200 when the progress is saved |
| `POST /api/downloads/{id}/resume` | `{"networks"?, "same_file"?, "restart"?, "delete_replaced"?}` | 200 |
| `POST /api/downloads/{id}/retry` | the same | 200, for a failed or cancelled one |
| `POST /api/downloads/{id}/cancel` | `{"delete_replaced"?}` | `{"download": {...}, "kept_file": null}` |
| `PUT /api/downloads/{id}/link` | `{"url"}` | 200, only while it is stopped |
| `DELETE /api/downloads/{id}` | - | 204. It leaves the list, and downloaded files are kept |

- `networks` is a list of interface names, or `null` for all. `connections` is 1 to 16 for each network.
- `checksum` is `sha256:<hex>`, or another algorithm that `splice get --checksum` knows.
- `folder` is a full path that exists. The server chooses the file name.
- **`cancel` and `restart` delete the unfinished file. The page must ask the user first.**
- `same_file` says that the unfinished file is the same one, although Splice is not sure.
- `delete_replaced` also deletes an unfinished file that may be another one. Otherwise it is
  kept, and `kept_file` is its path.
- At most 3 downloads run at once. The others are `queued` and start by themselves.

```json
{"id": 3, "state": "downloading", "in_terminal": false, "name": "a.iso",
 "folder": "/home/me/Downloads", "path": "/home/me/Downloads/a.iso.part",
 "url": "https://host/a.iso?...", "created_at": "2026-12-31T18:59:45+00:00",
 "completed_at": null, "chosen_networks": null, "connections": 2, "checksum": null,
 "checksum_result": null, "sha256": null,
 "done_bytes": 900, "total_bytes": null, "speed": 1200, "verified_bytes": null,
 "networks": [{"id": 1, "label": "Home", "recognised": true, "number": 1, "color": 0, "pattern": 0,
               "name": "wlan0", "type": "Wi-Fi", "status": "downloading", "note": null, "speed": 1200, "average_speed": 1100,
               "bytes_used": 950, "saved_bytes": 900, "extra_bytes": 50, "pieces": 1}],
 "messages": [], "error": null}
```

- `state` is `queued`, `checking`, `downloading`, `paused`, `waiting_for_network`, `verifying`,
  `completed`, `failed` or `cancelled`.
- `total_bytes` is `null` if the size is unknown, never 0. Speeds are bytes per second.
- At the end every file is read once more, in the state `verifying`. `verified_bytes` is how much
  of `done_bytes` was read, or `null` if this is not running. If `checksum` is `null`, nothing is
  compared: the file is read only for its fingerprint, so do not call it "verifying".
- `sha256` is the fingerprint of the finished file, also if another checksum or none was given. It is
  `null` until the state is `completed`, and always after a wrong checksum.
- `checksum_result` is `matches`, `wrong` or `not_given`, and `null` while the file was not read to
  its end. A new try sets it back to `null`.
  It is also `matches` for MD5 and SHA-1. They prove less, so look at `checksum` before you say "verified".
- `completed_at` is `null` if the download is not `completed`. Downloads that were completed before
  these fields existed have `null` in all three.
- The query of a link can hold a token, so it is always shown as `?...`.
- `in_terminal` is `true` if `splice get` runs it. Only that terminal can pause it, and `speed` is `null`.
- `networks` of a download also holds networks of earlier runs, connected or not. `recognised` means the
  same as in the list of networks.
- `number`, `color` and `pattern` say how this download shows a network. It gets them when it joins, and they
  never change for this download. `number` counts from 1. `color` is 0 to 5, and `pattern` is 0 for plain glass. They
  are `null` if it never joined: such old records have only an interface name.
- `error` has `code`, `message` and `action`, like every error. `status` of a network is `null`
  while the download does not run.

### Pieces
`pieces` is a list of runs, `[first, count, state, network]`. `[812, 2, 3, 5]` means: pieces 812
and 813 are done, and network 5 fetched them.

| State | Meaning |
| --- | --- |
| 0 | Waiting. The network is `null` |
| 1 | Being fetched |
| 2 | Being saved |
| 3 | Done and safe on the disk. Network 0 means that nobody recorded which one it was |

`piece_count` is 0 if the file is not downloaded in pieces, or not yet. A file that came in one go
counts as one piece once all of it is there. `piece_size` is the size of every piece in bytes. Only
the last one can be smaller. It is `null` while `piece_count` is 0.

`fetching` shows how far the pieces in state 1 are, as `[piece, network, bytes received]`:

```json
{"piece_size": 4194304, "fetching": [[814, 5, 1310720], [815, 1, 65536], [815, 5, 2097152]]}
```

- These are bytes that really arrived. They are not on the disk yet, so `done_bytes` leaves them out.
- At the end two networks can race for the same piece, here 815. Then both are in the list, and
  `pieces` names the one that began first. Only one of them will deliver it: use the larger number, and
  never add them up.
- An attempt that fails begins again at 0, so the number of a piece can also go down.
- Terminals do not share this, so `fetching` is empty if `in_terminal` is `true`.

**How full a pane is.** A pane can stand for one piece or for several. Add up, for its pieces: the whole
size in state 2 or 3, the larger number from `fetching` in state 1, and 0 in state 0. Divide this by the
size of all its pieces. **Show it as full only if all its pieces are in state 3.** Until then show at most
95%, because a power cut would still lose what is not in state 3.

## History and settings
| Request | Body | Reply |
| --- | --- | --- |
| `GET /api/history?before=ID&limit=50` | - | `{"downloads": [...]}`: completed and cancelled, newest first, at most 200 |
| `DELETE /api/history` | - | `{"removed": 12}`. The files are kept |
| `GET /api/settings` | - | `{"folder": "...", "connections": 2, "max_running": 3}` |
| `PATCH /api/settings` | one or more of these | 200, all settings |

For the next page of the history, use the last ID as `before`. The folder and the connections
are for new downloads. `max_running` is 1 to 20, and a lower number stops nothing.

## Live updates
`GET /api/live` opens a WebSocket. It needs the cookie and always an `Origin`. The page sends
nothing. The server looks four times a second and is silent while nothing changes.

The first message is a snapshot of everything. Each download in it looks like the reply of
`GET /api/downloads/{id}`, with all its pieces:

```json
{"type": "snapshot", "seq": 41, "networks": [...], "downloads": [...]}
```

After that, only what changed:

```json
{"type": "changes", "seq": 42,
 "downloads": [{"id": 3, "done_bytes": 1800, "pieces": [[812, 2, 3, 5]]}], "gone": [2]}
```

What a page does with them:
1. **`snapshot`: forget everything and begin with this.** It can also come later, if the page
   was too slow and missed changes.
2. **`changes`: replace the fields that are there.** `seq` is one higher than before. A part
   that did not change is left out. `networks`, also inside a download, is always the whole list.
3. An unknown `id` is a new download, with all its fields.
4. `pieces` holds only the changed runs. If `piece_count` is there too, forget the old map first.
   `fetching` is always the whole list, like `networks`. It is left out if nothing arrived.
5. **`gone` comes last.** These left the list, because they were completed, cancelled or removed.
   If one is also in `downloads`, that is its last state, such as `completed`.

One message is not a part of this. It has no `seq`, is sent once to every page, and is in no snapshot:

```json
{"type": "link_answer", "watch": "...", "network": {"name": "wlan0", "usable": true, "...": "..."}}
```

`network` looks like one in the reply of the link check. A page ignores every `watch` that is not its own. If
the live connection is broken, the message is lost, and the reply brings the answer.

Downloads of a terminal are read every 2 seconds, and the networks every second.

| Close code | Meaning | What the page does |
| --- | --- | --- |
| 1001 | Splice stopped. The downloads are paused and saved | Connect again later |
| 1009 | The page sent more than 1 KB | - |
| 4401, `logged out` | A logout, or the 30 days are over | Show how to log in. Do not connect again |
| 1006, no goodbye | The connection broke, or the browser took nothing for 10 seconds | Connect again |

After connecting again, the page gets a new snapshot, so it never has to ask what it missed.

## When the server stops
Ctrl+C and SIGTERM do the same. New work is refused with 503 `stopping`. Every running download
is paused and saved. The pages see this, and then their connections are closed. After the next
start, downloads that were running are paused, and queued ones go on.
