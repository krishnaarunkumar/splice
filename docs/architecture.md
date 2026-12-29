# Architecture

This is the **planned** design. Today `netif`, `probe`, the command line and a
placeholder dashboard exist. For now, the `networks` and `check` commands use
`netif` and `probe` directly.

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
| `netif` | Find the usable networks and open sessions tied to one of them |
| `probe` | Check what a server and a network support before downloading |
| `engine` | Run downloads and own all of their state |
| `scheduler` | Decide which network fetches which byte range |
| `store` | Keep download records on disk |
| `api` | Serve the dashboard and its API on 127.0.0.1 |
