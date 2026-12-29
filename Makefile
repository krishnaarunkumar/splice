.PHONY: setup dev test check build run

# Install exactly what the lock files say.
setup:
	uv sync --locked
	cd web && npm ci

dev:
	cd web && npm run dev

test:
	PYTHONASYNCIODEBUG=1 uv run pytest

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	PYTHONASYNCIODEBUG=1 uv run pytest
	cd web && npm run typecheck

build:
	cd web && npm run build
	uv run pyinstaller --onefile --noconfirm --name downloader \
		--specpath build --paths src src/downloader/__main__.py

run:
	uv run downloader serve
