.DEFAULT_GOAL := help

HOST ?= 127.0.0.1
PORT ?= 8501
STREAMLIT_ARGS ?=
CLI_ARGS ?= --help
PYTEST_ARGS ?=

.PHONY: help sync run cli test lint typecheck format format-check check

help:
	@printf '%s\n' \
	  'Usage: make <target> [VARIABLE=value]' \
	  '' \
	  '  sync          Install dependencies from uv.lock' \
	  '  run           Start Streamlit (HOST=127.0.0.1 PORT=8501, STREAMLIT_ARGS=...)' \
	  '  cli           Show CLI help or run a subcommand (CLI_ARGS=...)' \
	  '  test          Run pytest (PYTEST_ARGS=...)' \
	  '  lint          Run Ruff lint checks' \
	  '  typecheck     Run ty type checks' \
	  '  format        Format Python files with Ruff' \
	  '  format-check  Check formatting without editing files' \
	  '  check         Run lint, format-check, typecheck, and test' \
	  '' \
	  'Examples:' \
	  '  make run PORT=8502' \
	  '  make cli CLI_ARGS="single --help"' \
	  '  make test PYTEST_ARGS="_tests/test_cli.py -q"'

sync:
	uv sync --locked

run:
	uv run --locked streamlit run main.py --server.address "$(HOST)" --server.port "$(PORT)" $(STREAMLIT_ARGS)

cli:
	uv run --locked python _cli/cli.py $(CLI_ARGS)

test:
	uv run --locked pytest $(PYTEST_ARGS)

lint:
	uv run --locked ruff check .

typecheck:
	uv run --locked ty check

format:
	uv run --locked ruff format .

format-check:
	uv run --locked ruff format --check .

check: lint format-check typecheck test
