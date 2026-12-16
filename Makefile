.PHONY: help
help:
	@echo "Available targets:"
	@echo "  python-sync    - Sync Python dependencies with uv"
	@echo "  python-lock    - Update Python lock file"
	@echo "  python-fmt     - Format Python code with ruff"
	@echo "  python-lint    - Lint Python code with ruff"
	@echo "  python-test    - Run synthetic Python tests"
	@echo "  python-run     - Run Python CLI (usage: make python-run ARGS='prompt \"hello\"')"
	@echo "  python-server  - Start Python GraphQL proxy server on port 4001"
	@echo "  ts-install     - Install TypeScript dependencies"
	@echo "  ts-dev         - Start TypeScript development server"
	@echo "  ts-typecheck   - Run TypeScript type checking"
	@echo "  ts-test        - Run synthetic TypeScript tests"

.PHONY: python-sync
python-sync:
	cd python && uv sync

.PHONY: python-lock
python-lock:
	cd python && uv lock

.PHONY: python-fmt
python-fmt:
	ruff format python

.PHONY: python-lint
python-lint:
	ruff check python

.PHONY: python-run
python-run:
	cd python && uv run claude-agent-api $(ARGS)

.PHONY: python-server
python-server:
	cd python && uv run claude-agent-server

.PHONY: ts-install
ts-install:
	cd typescript && bun install

.PHONY: ts-dev
ts-dev:
	cd typescript && bun run dev

.PHONY: ts-typecheck
ts-typecheck:
	cd typescript && bun run type-check

.PHONY: python-test
python-test:
	cd python && uv run python -m unittest discover -s tests

.PHONY: ts-test
ts-test:
	cd typescript && bun run test
