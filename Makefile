.PHONY: setup dev test lab-test check build run

# Install exactly what the lock files say.
setup:
	uv sync --locked
	cd web && npm ci

dev:
	cd web && npm run dev

test:
	PYTHONASYNCIODEBUG=1 uv run pytest

# Three simulated networks in private namespaces. Your real network is not touched.
lab-test:
	PYTHONASYNCIODEBUG=1 scripts/lab/lab.sh run .venv/bin/pytest -m lab \
		-p no:cacheprovider

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	PYTHONASYNCIODEBUG=1 uv run pytest
	$(MAKE) lab-test
	cd web && npm run typecheck
	cd web && npm test

# The page goes into the package first, because the wheel and the binary include it.
build:
	cd web && npm run build
	rm -rf src/downloader/static
	cp -r web/dist src/downloader/static
	uv build --wheel
	uv run pyinstaller --onefile --noconfirm --name splice \
		--specpath build --paths src --collect-data downloader src/downloader/__main__.py

run:
	uv run splice serve
