# Splice

A multi-network download manager for Linux (final-year MCA project).

**Status:** Splice can find your networks, check a link and download a file over all
of them at once, from the command line. It keeps a stopped download, but cannot resume
it yet, and the dashboard is not built.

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
make check   # lint, type-check and test, including the lab
make lab-test   # only the tests on simulated networks
make dev     # dashboard with live reload, on 127.0.0.1
make build   # web/dist and the dist/splice binary
uv run splice version
```

`make run` starts `splice serve`, which for now reports that the server is not
built and exits with an error. The binary does not include the dashboard yet.

## Networks
```sh
uv run splice networks           # list the networks once
uv run splice networks --watch   # keep running and show every change
```

This needs Linux 5.7 or newer, and no root. To see whether a network reaches the
internet, Splice asks `connectivitycheck.gstatic.com` (Google) through it. Use
`--check-url` for another address that answers HTTP 204.

"USB network" means that Splice cannot tell whether a USB device is a phone or an
Ethernet adapter. It can be used like any other network.

## Checking a link
```sh
uv run splice check 'https://example.com/file.iso'
```

Splice asks every network for the first byte of the file, without downloading it.
It prints one result code, what to do next and what each network saw. The exit
code is 0 if the file can be downloaded. Query strings are not printed.

| Result code | Meaning |
| --- | --- |
| `ready_multi` | At least two networks can download parts of the file |
| `single_network` | Only one network can be used; the reason is printed |
| `web_page` | The link gives a web page, not a file |
| `access_denied` | The server asks for a login or refuses access |
| `link_expired_or_missing` | The server has no file there |
| `unreachable` | No file came; the explanation says whether the server answered |
| `invalid_url` | Not a usable HTTP or HTTPS address |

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
encryption. At the end, Splice prints for each network the bytes and the share of the
file, the pieces, the average speed while it took part, and how many bytes were
duplicated or retried. After an error or Ctrl+C the unfinished `.part` file is kept
and its path is printed. The exit code is 0 if the complete file was saved.

Splice records its downloads, finished pieces and data usage in
`~/.local/state/splice/splice.db`. Only you can read this file, because links can hold
tokens. When a download is complete, the query string of its link is removed.

## Known limits
- **FAT and exFAT drives:** Splice recognises an unfinished file by its inode number.
  On these drives, common for USB sticks, the number can change when the drive is
  connected again. Splice then cannot tell whether it is the same file, although it may
  still be good.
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
