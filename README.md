# Splice

A multi-network download manager for Linux (final-year MCA project).

**Status:** foundation only. Nothing can be downloaded yet.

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
make check   # lint, type-check and test
make dev     # dashboard with live reload, on 127.0.0.1
make build   # web/dist and the dist/downloader binary
uv run downloader version
```

`make run` starts `downloader serve`, which for now reports that the server is not
built and exits with an error. The binary does not include the dashboard yet.
