# Architecture

This is the **planned** design. Today `netif`, `probe`, `engine`, `store`, the command
line and a placeholder dashboard exist. The commands use these packages directly. The
server in `api` is being built: `engine/manager.py`, which runs several downloads for
it, exists already. `engine` also decides which network fetches which piece, and
writes the files; `scheduler` is still empty.

```mermaid
flowchart LR
    dashboard[React dashboard] <-->|127.0.0.1| api
    cli[splice command] --> api
    subgraph python [Python program, one event loop]
        api --> engine
        engine --> probe
        engine --> scheduler
        engine --> store
        probe --> netif
        scheduler --> netif
    end
    store -->|worker thread| disk[(SQLite and files)]
    netif --> networks[Wi-Fi, Ethernet, USB phones]
    networks -->|HTTP range requests| server[Web server]
```

| Package | Job |
| --- | --- |
| `netif` | Find and recognise the usable networks, and open sessions tied to one of them |
| `probe` | Check what a server and a network support before downloading |
| `engine` | Run downloads, hand out pieces and own all of their state |
| `scheduler` | Data limits and deadline mode (milestone 7) |
| `store` | Keep downloads, finished pieces, networks and data usage in SQLite, in one thread |
| `api` | Serve the dashboard and its API on 127.0.0.1 |
