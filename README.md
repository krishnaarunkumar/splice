# Splice

A multi-network download manager for Linux (final-year MCA project).

**Status:** Splice can find your networks, check a link and download a file over all
of them at once, from the command line. It can pause and resume a download, also after a
kill or a restart. A local server offers the same to a dashboard, which is being built.

## Problem
A computer often has more than one way to reach the internet: Wi-Fi, a cable and
a phone on USB. A normal download uses only one of them, so the others sit idle.

## Planned features
- Download one file over every available connection at once, using HTTP range
  requests
- Any number of networks: Wi-Fi, Ethernet and USB-tethered phones
- A dashboard in the browser, served only on your own computer
- A Model Hub that can use your own access token, in the way each site allows
- Direct HTTP and HTTPS links only; no bypassing of logins, licences or site
  restrictions

## Architecture
A Python program holds the download engine and serves a React dashboard on
127.0.0.1. See [docs/architecture.md](docs/architecture.md).

## Setup
You need Linux, [uv](https://docs.astral.sh/uv/), Node.js 26 and make.

```sh
make setup   # install Python and web packages
make check   # lint, type-check and test, including the lab and the page
make lab-test   # only the tests on simulated networks
make dev     # dashboard with live reload, on 127.0.0.1
make build   # the dashboard, a Python wheel and the dist/splice binary
uv run splice version
```

`make run` starts `splice serve`, the server for the dashboard. Run `make build` first: it puts
the page into the package, where the server finds it. The dashboard is still being built. It shows a
running download as a window of glass, which fills with the real progress of every piece. At the end
the fingerprint of the file becomes a picture in the window. To start
one, paste its link on the page "Link checker", or use `splice add`.

`make dev` shows changes of the page at once. It needs a running server:
1. Start `uv run splice serve` and open its login link.
2. Run `make dev` in another terminal, and open `http://127.0.0.1:5173` in the same browser. Use
   this number and not `localhost`, because the login belongs to it.

If the server has another port: `SPLICE_PORT=8081 make dev`.

## Networks
```sh
uv run splice networks           # list the networks once
uv run splice networks --watch   # keep running and show every change
```

This needs Linux 5.7 or newer, and no root. To see whether a network reaches the
internet, Splice asks `connectivitycheck.gstatic.com` (Google) through it. Use
`--check-url` for another address that answers HTTP 204. If that gets no answer, Splice
opens a connection to `1.1.1.1` (Cloudflare) and `8.8.8.8` (Google) over the same network
and sends nothing. They need no DNS, so this shows if the network is dead or only its DNS.

"USB network" means that Splice cannot tell whether a USB device is a phone or an
Ethernet adapter. It can be used like any other network.

## Checking a link
```sh
uv run splice check 'https://example.com/file.iso'
```

Splice asks every network for the first byte of the file, without downloading it.
It prints one result code, what to do next and what each network saw. The exit
code is 0 if the file can be downloaded. Query strings are not printed.

If a network gets no answer (a timeout, a failed name lookup or a dropped connection),
it asks up to three times within 15 seconds, and Splice shows that it is trying again. A
real answer such as 403 or 404 is never asked for twice. `get`, `resume` and
`replace-link` do the same and print the reason for each network that did not work.
Once one network works, they wait at most 3 seconds for the others. During a download,
a late network keeps trying and joins when it gets an answer.

If there is still no answer, Splice says for each network what the problem is. For the first
two it also tests the network itself, as described under [Networks](#networks):

| Problem | What Splice says |
| --- | --- |
| Dead network | Nothing on the internet answers over this network |
| DNS | The internet works on this network, but the DNS lookup failed |
| Server down | The internet works on this network, but this server does not answer |
| Slow server | The server was reached, but is too slow to answer |
| Wrong name in the link | No server with this name was found |

| Result code | Meaning |
| --- | --- |
| `ready_multi` | At least two networks can download parts of the file |
| `single_network` | Only one network can be used; the reason is printed |
| `web_page` | The link gives a web page, not a file |
| `access_denied` | The server asks for a login or refuses access |
| `link_expired_or_missing` | The server has no file there |
| `unreachable` | No file came; the explanation says whether the server answered |
| `invalid_url` | Not a usable HTTP or HTTPS address |

If an https link redirects to http, `check` and `get` warn about it: that part is not
encrypted, so others on the way can see and change the file. Use a link that stays on
https, or give a checksum. Cookies that a server set over https are never sent to an
http address, and Splice sends no other private headers.

## Downloading
```sh
uv run splice get 'https://example.com/file.iso'
uv run splice get 'https://example.com/file.iso' --folder ~/Downloads \
    --networks wlan0,usb0 --connections 4 --checksum sha256:<hex>
```

Without `--networks`, Splice uses every network, also one that you connect during the
download. If the server cannot send parts of a file, Splice says so and uses one
network. It never replaces an existing file: the new one becomes `file (1).iso`.

The progress shows the speed, data used and pieces of each network. "Data used"
includes pieces that failed or were fetched twice, but not HTTP headers or
encryption. If `wlan0` changes to another Wi-Fi during a download, that is another
network: Splice checks the link again and shows both, as `wlan0 (Home)` and
`wlan0 (Cafe)`. At the end, Splice prints for each network the bytes and the share of the
file, the pieces, the average speed while it took part, and how many bytes were
duplicated or retried. After an error or Ctrl+C the unfinished `.part` file is kept
and its path is printed. The exit code is 0 if the complete file was saved.

At the end Splice reads the finished file once more and shows the progress. With
`--checksum` it compares the result and ends with "Verified". MD5 and SHA-1 only show that
the file was not damaged by accident, so with them it says "Matches the MD5 checksum". If
the checksum is wrong, the file keeps its `.part` name. Without one, Splice only records
the SHA-256 of the file for the dashboard, and ends with "Complete, checksum not
provided". This runs with the lowest priority beside other downloads.

Splice records its downloads, finished pieces and data usage in
`~/.local/state/splice/splice.db`. Only you can read this file, because links can hold
tokens. When a download is complete, the query string of its link is removed.

## Pausing and resuming
Ctrl+C pauses a download. After a kill, a crash or a restart it is paused too.

```sh
uv run splice list                 # every download, with its ID and state
uv run splice resume 3             # continue a paused download
uv run splice retry 3              # try a failed or cancelled one again
uv run splice resume 3 --restart   # start from zero; asks before deleting
uv run splice cancel 3             # give up; asks before deleting
uv run splice remove 3             # take it off the list; the file is kept
uv run splice remove --finished    # all completed and cancelled ones; asks first
uv run splice resume 3 --networks usb0   # use other networks from now on, or "all"
uv run splice replace-link 3 'https://example.com/new-link'   # the old one expired
```

`remove` forgets a download and its link, but never deletes a downloaded file. A
download that still has a `.part` file must be cancelled first. The data that each
network used each day stays counted, and an ID is never used again.

`replace-link` accepts a new link only if it gives a file with the same size and the
same strong ETag. If only the size is the same, it needs a checksum from `splice get`,
and that decides at the end. Otherwise the old link is kept.

Before it continues, Splice checks that the `.part` file is the same file with the
right size, and that the file on the server has the same size and ETag, or else the
same Last-Modified date. If only the size can be compared, it continues only when you
gave a checksum. If anything is different, it says what, deletes nothing and offers
`--restart`.

`--same-file` skips only the check of the inode number; see the known limits. Only
`cancel` and `--restart` delete a `.part` file. `--yes` answers the question for
scripts, but a file that may be another one is then kept.

If no network is connected, Splice waits until one is. A download from a server that
cannot send parts can only start again from zero.

## The server
```sh
uv run splice serve                # on http://127.0.0.1:8080, and open the browser
uv run splice serve --port 9000 --no-browser
uv run splice add 'https://example.com/file.iso'   # download it in the running server
uv run splice login                # a new login link, while the server runs
uv run splice logout               # log out every browser; downloads go on
```

Only programs on your own computer can reach the server, and only a browser that opened a
login link can use it. A link works once, for 10 minutes. After that the browser stays
logged in for 30 days. If you need another link, `splice login` prints one. Nothing has to
stop for that. `splice logout` makes every login and every unused link invalid. The addresses
of the server are described in [docs/api.md](docs/api.md).

`splice add` gives a download to the running server, and the dashboard shows it live. It has the
options `--folder`, `--networks` and `--checksum`. It ends as soon as the server has the link; the
download goes on. `splice get` downloads in its own terminal, and the page then knows no speed.

The server runs at most 3 downloads at once. The others wait and start by themselves.
Ctrl+C and SIGTERM pause all of them and save them first. After the next start you can resume them.

## Known limits
- **Very slow networks can waste data:** near the end, a fast network also fetches the
  unfinished pieces of a slower one. When a very slow network joined in a test, 3.5 MB of
  a 20 MB file were fetched twice. The file is right, but on a phone this costs mobile
  data. Until this is fixed, leave a very slow network out with `--networks`.
- **FAT and exFAT drives:** Splice recognises an unfinished file by its inode number.
  On these drives, common for USB sticks, the number can change when the drive is
  connected again. Splice then cannot tell whether it is the same file, although it may
  still be good. If you are sure, use `splice resume ID --same-file`.
- **Recognising networks:** Splice knows a phone by its USB serial number, a Wi-Fi by its
  name and an adapter by its MAC address. Two Wi-Fis with the same name count as one. The
  other limits are in [milestone 5](docs/changes/milestone-5.md).
- **No pause from another terminal:** press Ctrl+C where the download runs. The server cannot
  pause a download of a terminal either.
- **Other local servers:** browsers send the login cookie to every port of 127.0.0.1. Do not
  open a local server that you do not trust in the same browser.
- **Links of cancelled downloads** stay in the database, so that `retry` can work.
  `splice remove` deletes them.
- **A kill while the `.part` file is being created** can leave an empty `.part` file that
  Splice does not know. You can delete it. The download then gets a name such as
  `file (1).iso`.
- **Killing the built program:** `dist/splice` runs as two processes. If only one was
  killed, `resume` says that the download is still running. `pkill -KILL -x splice` ends
  every running Splice.
- **Data usage after a kill:** the last few seconds may be missing from the count.
- **Usage around midnight:** up to three seconds may be counted for the next day.

## Test lab
The lab simulates three networks with different speed, delay and packet loss. It
needs iproute2, nftables and util-linux, but no root, and it does not change your
real network.

```sh
scripts/lab/lab.sh shell    # a shell inside the lab
scripts/lab/lab.sh run uv run --offline splice networks --include-virtual \
    --check-url http://files.lab.test/generate_204
scripts/lab/cleanup.sh      # stop a lab that was left running
```

The lab tests also kill real downloads with `SIGKILL` at random moments, resume them and
compare the SHA-256. They print a seed. To repeat the same choices, run
`SPLICE_KILL_SEED=<seed> make lab-test`.
