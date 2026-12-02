# Run from WSL2 or Git Bash (GNU make). On plain PowerShell, call the `uv run ...` lines directly.
.PHONY: help setup lint format test ingest transform features models report all clean-data

help:
	@echo "setup | lint | format | test | ingest | transform | features | models | report | all"

setup:
	uv sync
	uv run saa init-dirs

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

test:
	uv run pytest

# Targets below are wired up in Phases 1-7 (see docs/PLAN.md).
ingest:
	@echo "Phase 1: not implemented yet"

transform:
	@echo "Phase 2: not implemented yet"

features:
	@echo "Phase 3: not implemented yet"

models:
	@echo "Phase 3-5: not implemented yet"

report:
	@echo "Phase 7: not implemented yet"

all: setup ingest transform features models report

clean-data:
	rm -rf data/bronze/* data/silver/* data/gold/* data/saa.duckdb
