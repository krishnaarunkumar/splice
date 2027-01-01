# Milestone 1: network detection and test lab

## 1. Summary
`splice networks` lists every usable network with its type, address, gateway and
internet status, and `--watch` follows changes. Each network can have its own
HTTP session, whose connections and DNS lookups use only that network, without
root. If a visible network fails, the program looks for the cause and prints the
fix. A test lab simulates three networks in private namespaces, so all of this is
tested without touching the real network.

## 2. Files
New in `src/downloader/netif/`:

| File | Why |
| --- | --- |
| `models.py` | The data that describes a network |
| `source.py` | Protocols: what the program needs from the operating system |
| `commands_linux.py` | Runs system tools without blocking the event loop |
| `routes_linux.py` | Reads the default routes |
| `interface_type_linux.py` | Finds the network type from `/sys/class/net` |
| `source_linux.py` | Lists the usable networks |
| `binding_linux.py` | Ties sockets to one interface; checks the kernel version |
| `dns_linux.py` | Finds the DNS servers of one interface |
| `diagnose_linux.py` | Explains why a network carries no traffic |
| `platform_linux.py` | Puts the Linux parts together |
| `resolver.py` | DNS lookups through one interface |
| `session.py` | One HTTP session per interface |
| `reachability.py` | Checks whether a network reaches the internet |
| `watcher.py` | Notices networks that appear, change or disappear |
| `table.py` | Shows networks as text |
| `command.py` | The `networks` command |

New in `scripts/lab/`:

| File | Why |
| --- | --- |
| `lab.sh` | Starts the lab: `run <command>` or `shell` |
| `inside.sh` | Builds the networks inside the private namespaces |
| `cleanup.sh` | Stops a lab that was left running |
| `file_server.py` | File server with range requests |
| `dns_server.py` | DNS server that knows one name |

New in `tests/`: `fakes.py`, `test_system_output.py`, `test_interface_type.py`,
`test_session.py`, `test_networks_command.py`, `test_lab_scripts.py`,
`test_lab.py`.

Changed:

| File | Why |
| --- | --- |
| `src/downloader/cli.py` | The `networks` command and its options |
| `pyproject.toml` | `lab` test marker; type checks cover `scripts/` |
| `Makefile` | `lab-test`, which `check` now includes |
| `.github/workflows/ci.yml` | Allows rootless namespaces on GitHub's machine |
| `README.md`, `CLAUDE.md`, `docs/architecture.md`, `docs/changes/milestone-foundation.md` | Match the code |

`scripts/.gitkeep` was removed, because the folder is no longer empty.

## 3. Functions
Everything is new, except where the table for `cli.py` says "Changed".

### `src/downloader/cli.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Command` (enum) | Changed | Now has `NETWORKS` | - | `build_parser`, `main` |
| `build_parser` | Changed | Adds `networks` with `--watch`, `--check-url`, `--include-virtual` | none → parser | `main` |
| `main` | Changed | Runs `run_networks` for `networks` | arguments → exit code | the `splice` command |

### `models.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `NetworkType` (enum) | New | Wi-Fi, Ethernet, USB tether, USB network, Virtual | - | `detect_type` and others |
| `Reachability` (enum) | New | Checking, online, login page, offline | - | `InternetStatus` |
| `NetworkInterface` (dataclass) | New | Name, IP, gateway and type | - | whole package |
| `InternetStatus` (dataclass) | New | A `Reachability` and a reason | - | `check_internet` |
| `NetworkReport` (dataclass) | New | An interface with its status | - | `NetworkMonitor`, `format_table` |

### `source.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `SystemCommandError` | New | A system tool failed | - | raised by `run_command`, `run_json_command` |
| `UnsupportedKernelError` | New | The kernel is too old | - | raised by `parse_kernel_version`, `check_support` |
| `NetworkSource` (protocol) | New | `list_interfaces` | none → interfaces | `NetworkMonitor`, `show_networks` |
| `DnsServerSource` (protocol) | New | `servers_for` | interface → addresses | `check_internet` |
| `SocketBinder` (protocol) | New | `check_support`, `socket_factory` | name → factory | `open_session`, `run_networks` |
| `Diagnoser` (protocol) | New | `explain` | interface → text or `None` | `check_internet` |
| `Platform` (dataclass) | New | Holds one of each protocol; also `landmarks` since milestone 6 | - | `linux_platform` |

### `commands_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `_environment` | New | Environment that is safe for system tools | none → dictionary | `run_command` |
| `run_command` | New | Runs a tool, for at most 2 seconds | command → text | `run_json_command`, `_from_nmcli` |
| `run_json_command` | New | Runs a tool that prints JSON | command → list | `read_default_routes`, `list_interfaces`, `_from_resolvectl` |

### `routes_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `DefaultRoute` (dataclass) | New | Interface, gateway, preferred IP, metric | - | `parse_default_routes` |
| `parse_default_routes` | New | Reads routes, best first | JSON → routes | `read_default_routes` |
| `_parse_hop` | New | Reads one route; skips dead links | JSON → route or `None` | `parse_default_routes` |
| `read_default_routes` | New | Asks `ip` for the routes | none → routes | `list_interfaces`, `LinuxDiagnoser.explain` |

### `interface_type_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `detect_type` | New | Finds the type of an interface | folder, name → `NetworkType` | `LinuxNetworkSource._combine` |
| `_detect_usb_type` | New | Decides by USB driver, if that is enough | folders → `NetworkType` | `detect_type` |
| `_weigh_usb_signs` | New | Weighs the other USB details | folders → `NetworkType` | `_detect_usb_type` |
| `_has_phone_interface` | New | Looks for ADB, MTP or PTP | folder → yes/no | `_weigh_usb_signs` |
| `_is_phone_interface` | New | Checks one USB interface | folder → yes/no | `_has_phone_interface` |
| `_has_made_up_mac` | New | Is the MAC address not from a factory? | folder → yes/no | `_weigh_usb_signs` |
| `link_name` (until milestone 5 `_link_name`) | New | Name that a link points to | path → text | `detect_type`, `_detect_usb_type` |
| `read_text` (until milestone 5 `_read`) | New | Reads a file, or gives "" if it is gone | path → text | the three checks above |

### `source_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `parse_addresses` | New | Reads IPv4 addresses per interface | JSON → dictionary | `list_interfaces` |
| `choose_ip` | New | Prefers the IP named by the route | addresses, route → IP | `_combine` |
| `LinuxNetworkSource` | New | Implements `NetworkSource` | - | `linux_platform` |
| `LinuxNetworkSource.__init__` | New | Stores the options | include virtual, folder → none | `linux_platform` |
| `LinuxNetworkSource.list_interfaces` | New | Lists the usable networks | none → interfaces | `NetworkMonitor.run`, `show_networks` |
| `LinuxNetworkSource._combine` | New | Joins addresses, routes and types in a worker thread | addresses, routes → interfaces | `list_interfaces` |

### `binding_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `parse_kernel_version` | New | Reads a version such as 5.7 | text → two numbers | `check_support` |
| `LinuxSocketBinder` | New | Implements `SocketBinder` | - | `linux_platform` |
| `LinuxSocketBinder.__init__` | New | Stores the kernel version | version or `None` → none | `linux_platform` |
| `LinuxSocketBinder.check_support` | New | Stops on kernels before 5.7 | none → none or error | `open_session`, `run_networks` |
| `LinuxSocketBinder.socket_factory` | New | Gives aiohttp a function that makes bound, non-blocking IPv4 sockets | name → factory | `open_session` |

### `dns_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `usable_servers` | New | Drops loopback and IPv6 servers | addresses → addresses | the functions below |
| `parse_resolvectl` | New | Reads one interface's servers | JSON, name → addresses | `_from_resolvectl` |
| `parse_nmcli` | New | Reads nmcli's answer | text → addresses | `_from_nmcli` |
| `_from_resolvectl` | New | Asks systemd-resolved | name → addresses | `servers_for` |
| `_from_nmcli` | New | Asks NetworkManager | name → addresses | `servers_for` |
| `LinuxDnsServers` | New | Implements `DnsServerSource` | - | `linux_platform` |
| `LinuxDnsServers.servers_for` | New | Tries both, then the gateway | interface → addresses | `check_internet` |

### `diagnose_linux.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `effective_rp_filter` | New | Reads the filter value Linux really uses | folder, name → number | `explain` |
| `strict_filter_message` | New | Writes the reason and the fix | name → text | `explain` |
| `LinuxDiagnoser` | New | Implements `Diagnoser` | - | `linux_platform` |
| `LinuxDiagnoser.__init__` | New | Stores the settings folder | folder → none | `linux_platform` |
| `LinuxDiagnoser.explain` | New | Checks the route, then the filter | interface → text or `None` | `check_internet` |

### `platform_linux.py`, `resolver.py`, `session.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `linux_platform` | New | Builds the Linux `Platform` | include virtual → `Platform` | `cli.main` |
| `DnsLookupError` | New | No address was found | - | raised by `resolve` |
| `InterfaceResolver` | New | aiohttp resolver for one interface | - | `open_session` |
| `InterfaceResolver.__init__` | New | Creates the aiodns resolver with `local_dev` | name, servers → none | `open_session` |
| `InterfaceResolver.resolve` | New | Looks up IPv4 addresses | host, port → addresses | aiohttp |
| `InterfaceResolver.close` | New | Closes the resolver | none → none | `open_session` |
| `open_session` | New | Opens a session with its own connector, pool and resolver; closes all of them | name, servers, binder → session | `check_internet` |

### `reachability.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `_offline` | New | Makes an offline status | reason → `InternetStatus` | the functions below |
| `classify_status` | New | Explains the HTTP status | number → `InternetStatus` | `request_check` |
| `request_check` | New | Sends one check request | session, address → `InternetStatus` | `check_internet` |
| `check_internet` | New | Checks one network; adds a diagnosis on failure, and since milestone 6 a comparison with landmarks | platform, interface, address → `InternetStatus` | `show_networks`, `_keep_checking` |

### `watcher.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `NetworkChanges` (dataclass) | New | Added and removed interfaces | - | `find_changes` |
| `find_changes` | New | Compares two lists | known, found → `NetworkChanges` | `_apply` |
| `NetworkMonitor` | New | Keeps the current view of the networks | - | `watch_networks` |
| `NetworkMonitor.__init__` | New | Stores settings and empty state | platform, address, intervals → none | `watch_networks` |
| `NetworkMonitor.reports` | New | Gives the current view | none → reports | `_print_updates` |
| `NetworkMonitor.run` | New | Looks every second | none → never returns | `watch_networks` |
| `NetworkMonitor._apply` | New | Starts and stops checks | interfaces, group → changed? | `run` |
| `NetworkMonitor._keep_checking` | New | Checks one network every 30 seconds | interface → never returns | `_apply` |

### `table.py`, `command.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `_cells` | New | One table row | report → texts | `format_table` |
| `format_table` | New | The table, or a plain message if empty | reports → text | `show_networks`, `_print_updates` |
| `show_networks` | New | Checks all networks once and prints them | platform, address → none | `run_networks` |
| `_print_updates` | New | Prints after every change | monitor → never returns | `watch_networks` |
| `watch_networks` | New | Runs the monitor and the printer | platform, address → never returns | `run_networks` |
| `run_networks` | New | Starts the event loop; prints errors | platform, address, watch → exit code | `cli.main` |
| `flatten_errors` | New | Unpacks grouped errors | group → errors | `run_networks` |

### `scripts/lab/file_server.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `PathOnlyLogger` | New | Access log without query strings | - | `serve` |
| `PathOnlyLogger.log` | New | Prints one request | request, response, time → none | aiohttp |
| `send_file` | New | Sends a file or a range of it | request → response | aiohttp |
| `answer_check` | New | Answers 204, like the check address | request → response | aiohttp |
| `create_app` | New | Builds the web app | folder → app | `serve`, tests |
| `serve` | New | Runs until stopped | host, port, folder → none | `main` |
| `main` | New | Reads the options | none → none | `inside.sh` |

### `scripts/lab/dns_server.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `read_question` | New | Reads a DNS question | bytes → name, type, question | `build_answer`, `datagram_received` |
| `build_answer` | New | Writes the DNS answer | bytes, name, IP → bytes | `datagram_received`, tests |
| `DnsServer` | New | The network protocol class | - | `serve` |
| `DnsServer.__init__` | New | Stores the name and its address | name, IP → none | `serve` |
| `DnsServer.connection_made` | New | Keeps the transport | transport → none | asyncio |
| `DnsServer.datagram_received` | New | Logs and answers a question | bytes, sender → none | asyncio |
| `serve` | New | Runs until stopped | host, port, name, IP → none | `main` |
| `main` | New | Reads the options | none → none | `inside.sh` |

### Tests
- `fakes.py`: `FakeNetworks`, `NoDnsServers`, `FixedDiagnoser` and
  `fake_platform` replace the operating system.
- `test_system_output.py`: output of `ip`, `resolvectl` and `nmcli`; DNS fallback;
  command errors.
- `test_interface_type.py`: phones, adapters and unclear devices on fake `/sys`
  folders.
- `test_session.py`: ranges, proxies, certificates, binding, old kernels, DNS
  errors.
- `test_networks_command.py`: changes, watching, table, command errors, filter
  values.
- `test_lab_scripts.py`: blocked namespaces, log privacy, DNS answers.
- `test_lab.py`: 11 tests on three simulated networks.

## 4. Flow
`splice networks`:
1. `main` calls `linux_platform`, then `run_networks`, which calls
   `check_support`.
2. `show_networks` calls `list_interfaces`. It reads addresses and routes with
   `run_json_command`, and `_combine` adds the type from `detect_type`.
3. For each network at the same time, `check_internet` calls `servers_for`, then
   `open_session`, then `request_check`. If that fails, it calls `explain`.
4. `format_table` turns the results into text.

`splice networks --watch`:
1. `watch_networks` starts `NetworkMonitor.run` and `_print_updates`.
2. `run` calls `list_interfaces` every second. `_apply` uses `find_changes`,
   starts `_keep_checking` for new networks and cancels it for removed ones.
3. Every change sets the `updated` event, which wakes `_print_updates`.

`make lab-test`: `lab.sh` opens private namespaces and starts `inside.sh`. That
builds the three networks, starts the servers, drops all rights and runs pytest.

## 5. Decisions
- **DNS per interface.** Each session asks only its own network's servers, from
  `resolvectl`, then `nmcli`, then the gateway. Loopback servers such as
  127.0.0.53 are dropped. If no server is known, the lookup fails with a clear
  reason. A public DNS server is never used silently.
- **DNS limits.** IPv4 servers only, no `.local` names, no encrypted DNS, and
  names that exist only inside a company network or VPN may fail.
- **Bind exactly once.** Linux refuses to change the interface of a bound socket
  without root, so the factory binds before connecting and never again.
- **`cdc_ncm` and `cdc_ether` do not decide the type.** Phones and adapters both
  use them. Vendor IDs and other USB interfaces decide, and unclear cases are
  shown as "USB network". The vendor lists are short, so some phones will be.
- **Look every second instead of listening to kernel events.** It is easier to
  explain, cannot miss an event and is well inside the three-second goal.
- **Plain HTTP for the internet check.** A Wi-Fi login page can answer plain HTTP,
  so it can be recognised. The check contacts Google's
  `connectivitycheck.gstatic.com`; `--check-url` changes it.
- **Diagnose, never repair.** The program prints the `sysctl` command and leaves
  the decision to the user.
- **The lab needs no root.** User namespaces give it a private network that
  disappears with its process. Tests run in it without any rights, which proves
  that binding works for a normal user.
- **Not tested:** a real phone, and the lab under real `sudo` (it was tried only
  in a simulated root account).
