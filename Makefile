# Optional convenience wrapper. The primary runner is the CLI: `uv run saa all`
# (works in PowerShell without make).
.PHONY: help setup lint format test ingest transform models report snowflake all clean-data

help:
	@echo "setup | lint | format | test | ingest | transform | models | report | snowflake | all"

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

ingest:
	uv run saa ingest all

transform:
	uv run saa transform all

models:
	uv run saa models run
	uv run saa classes run
	uv run saa causal run
	uv run saa prioritize run
	uv run saa monitor run

report:
	uv run saa powerbi export

snowflake:
	uv run saa platforms snowflake

all:
	uv run saa all

clean-data:
	@echo "Data lives in SAA_DATA_DIR (see .env); delete it by hand."
