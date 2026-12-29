# Splice

A final-year MCA project: an intelligent multi-network download manager for Linux.
It downloads one file over every available internet connection at the same time
(Wi-Fi, Ethernet, any number of USB-tethered phones) using HTTP range requests.
A Python program contains the download engine and serves a React dashboard on
localhost. The product and the command are named Splice (`splice`);
the Python package is `downloader`.

## Commands
- `make setup`: install from the lock files
- `make check`: all checks, including the lab tests
- `make lab-test`: tests on three simulated networks (`scripts/lab/`)
- `make test`, `make build`, `make dev`, `make run`

## Backend
- Python 3.14, managed with uv. Commit `pyproject.toml` and `uv.lock`.
- Prefer the standard library. Allowed extra packages: aiohttp, aiodns. Allowed
  development packages: pytest, pytest-asyncio, mypy, ruff, pyinstaller. Ask
  before adding any other.
  - Also approved: `uv_build` (build backend).
- Use asyncio for all network work, in one event loop. Start related tasks with
  `asyncio.TaskGroup`, so that none is forgotten. Never swallow
  `asyncio.CancelledError`.
- Never block the event loop. Run disk writes, SQLite and checksums in a worker
  thread.
- All engine state belongs to the event loop. Worker threads return results; they
  never change engine state themselves. Use `asyncio.Lock` when an update
  includes an `await`.
- Type hints on every function. mypy runs in strict mode. Use dataclasses and
  enums instead of loose dictionaries.

## Frontend
- React, TypeScript in strict mode, Vite, Tailwind CSS, Motion, lucide-react.
  - Also approved: `@vitejs/plugin-react`, `@tailwindcss/vite`, `@types/react`,
    `@types/react-dom`, `@fontsource-variable/space-grotesk`.
- Fonts must be bundled so the app works without internet.

## Product rules
- Support any number of networks. Never hard-code two or three.
- Linux is the target. Keep Linux-only code in files ending `_linux.py`, behind a
  `typing.Protocol`.
- The server listens only on 127.0.0.1. Never log tokens or full URLs with query
  strings. This includes aiohttp's own access log.
- Never fake data, speeds or test results. Show an honest empty or error state.
- Support direct HTTP and HTTPS links. The Model Hub may also use the user's own
  access token in the way each site officially allows. Never bypass logins,
  licence terms, copy protection or site restrictions.

## Code and tests
- Write clear code that students can explain. Comment why, not what. Keep
  functions small.
- Every feature needs tests. Run `make check` before saying it is done. It must
  run ruff check, ruff format --check, mypy, pytest with asyncio debug mode on,
  and the frontend type check. A forgotten task or an unclosed socket must fail
  the tests.

## Git
- Never run `git commit` or `git push`, and never change Git settings.
- When a part is finished and its checks pass, give one short commit message,
  under 60 characters, that says what changed. The person who ran and reviewed
  the work will commit it.
- Do not include attribution lines or session links in the message.

## Milestone documents
After each milestone with backend work, write
`docs/changes/milestone-<number or name>.md` from the actual code, in simple
English:
1. **Summary**: what was built, in three or four sentences.
2. **Files**: each file created or changed, and why.
3. **Functions**: a table for each file with the function or method, what it does,
   its inputs and outputs, and what calls it. Include new classes and protocols.
   Mark each one as new or changed. Group test functions in one short list.
4. **Flow**: how the main functions call each other, in order.
5. **Decisions**: important choices and the reason for each.

Leave out frontend code. Check every name against the code before finishing. If a
later change makes an older file wrong, update it.
