# Milestone: foundation

> Since milestone 5, `serve` starts a real server. The text below describes the first step,
> when it only printed an error. `test_serve_says_it_is_not_built` is gone.

This describes the project as it was at this milestone. Later changes to these
files are in [milestone 1](milestone-1.md): `netif` is no longer empty,
`cli.py` has a `networks` command, aiohttp and aiodns are in use, and
`scripts/.gitkeep` is gone.

## 1. Summary
The project skeleton was built: a `downloader` package with six empty
subpackages and a command line with `serve` and `version`. `make check` runs
linting, formatting, type checks and tests. The tests fail on a task left
running, a lost task exception or an unclosed socket. No download feature exists
yet.

## 2. Files
All files are new, except `README.md`, which was rewritten.

| File | Why |
| --- | --- |
| `pyproject.toml`, `uv.lock` | Packages, the `splice` command, tool settings |
| `src/downloader/__init__.py` | Holds `__version__` |
| `src/downloader/__main__.py` | Entry for `python -m downloader` and the binary |
| `src/downloader/cli.py` | The command line |
| `src/downloader/py.typed` | Tells type checkers the package has type hints |
| `src/downloader/{netif,probe,engine,scheduler,store,api}/__init__.py` | Empty subpackages with a one-line purpose |
| `tests/conftest.py` | Loads the leak checks and pytest's `pytester` |
| `tests/leak_guard.py` | The leak checks |
| `tests/test_cli.py`, `tests/test_leak_guard.py` | Tests |
| `Makefile`, `.github/workflows/ci.yml` | Run checks and builds |
| `CLAUDE.md`, `.claude/settings.json`, `.gitignore` | Project rules and settings |
| `README.md`, `docs/architecture.md`, this file | Documentation |
| `scripts/.gitkeep` | Keeps the empty folder in Git |

## 3. Functions

### `src/downloader/cli.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `Command` (enum) | New | The command names | - | `build_parser`, `main` |
| `build_parser` | New | Builds the argparse parser | none → `ArgumentParser` | `main` |
| `main` | New | Runs one command | arguments or `None` → exit code | `__main__.py`, the `splice` command, tests |

### `tests/leak_guard.py`
| Name | New/changed | What it does | Input → output | Called by |
| --- | --- | --- | --- | --- |
| `_Records` (class) | New | Log handler that keeps error messages | - | `no_asyncio_errors` |
| `_Records.__init__` | New | Starts an empty list at error level | none → none | `no_asyncio_errors` |
| `_Records.emit` | New | Saves one message | `LogRecord` → none | `logging` |
| `no_asyncio_errors` | New | Fails a test if asyncio logged an error | none → fixture | pytest, every test |
| `no_leftover_tasks` | New | Cancels leftover tasks and fails the test | `no_asyncio_errors` → fixture | pytest, every test |

### Tests
- `test_cli.py`: `test_version_prints_the_version`,
  `test_version_matches_pyproject`, `test_serve_says_it_is_not_built`,
  `test_command_is_required`, `test_command_is_named_splice`
- `test_leak_guard.py`: `test_leak_fails_the_run` (forgotten task, lost
  exception, unclosed socket)

## 4. Flow
1. `splice version` calls `main`.
2. `main` calls `build_parser`, then parses the arguments.
3. `main` matches the `Command` and prints `__version__`, or for `serve` prints
   an error and returns 1.

For each test, `no_asyncio_errors` starts first and finishes last.
`no_leftover_tasks` checks for running tasks, then `no_asyncio_errors` collects
garbage and checks the log.

## 5. Decisions
- **`serve` fails on purpose.** A pretend server would break the "never fake" rule.
- **Version is a constant.** Package metadata is not in the PyInstaller binary by
  default. A test keeps it equal to `pyproject.toml`.
- **Every warning is an error.** Python reports an unclosed socket only as a
  warning.
- **The leak checks are tested.** `test_leak_fails_the_run` runs pytest on code
  with a planted leak, using the real settings, and expects failure.
- **Limit of the task check.** It finds tasks still running when a test ends, and
  lost exceptions. A forgotten task that finishes successfully first is not found;
  ruff rule `RUF006` covers some of those cases.
- **aiohttp and aiodns are declared but not used yet.**
- **The command is `splice`, the package is `downloader`.** Users type the product
  name; the package name says what the code does.
