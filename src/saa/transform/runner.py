"""Minimal dbt-style runner: SQL files -> Parquet tables, plus SQL data-quality tests.

* Models live in `sql/silver/` and `sql/gold/`, one SELECT per file. A numeric prefix sets the
  run order (`20_meps_purchase.sql` builds table `meps_purchase`).
* Each model is written to `<layer>/<name>.parquet` and registered as a view, so later models
  (and reruns of a single model with `--select`) can read it.
* Tests live in `sql/tests/`, one SELECT per file that returns the *violating* rows; a test
  passes when it returns nothing. Tests whose input tables don't exist are skipped.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb

from saa import config
from saa.ingest.convert import duck
from saa.transform.staging import register_sources

log = logging.getLogger(__name__)

SQL_DIR = config.REPO_ROOT / "sql"
LAYERS = ("silver", "gold")


@dataclass(frozen=True)
class Model:
    layer: str
    name: str
    path: Path

    @property
    def output(self) -> Path:
        base = config.SILVER_DIR if self.layer == "silver" else config.GOLD_DIR
        return base / f"{self.name}.parquet"


def model_name(path: Path) -> str:
    return re.sub(r"^\d+_", "", path.stem)


def discover(sql_dir: Path = SQL_DIR) -> list[Model]:
    return [
        Model(layer, model_name(p), p)
        for layer in LAYERS
        for p in sorted((sql_dir / layer).glob("*.sql"))
    ]


def read_sql(path: Path) -> str:
    """Model SQL without comments-only lines and trailing semicolon."""
    text = path.read_text(encoding="utf-8").strip()
    return text[:-1] if text.endswith(";") else text


def connect() -> duckdb.DuckDBPyConnection:
    con = duck()
    tmp = config.DATA_DIR / "_duck_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{tmp.as_posix()}'")
    con.execute("SET preserve_insertion_order = false")
    register_sources(con)
    return con


def _view(con: duckdb.DuckDBPyConnection, m: Model) -> None:
    path = m.output.as_posix()
    con.execute(f"CREATE OR REPLACE VIEW {m.name} AS SELECT * FROM read_parquet('{path}')")


def register_existing(con: duckdb.DuckDBPyConnection, models: list[Model]) -> None:
    for m in models:
        if m.output.exists():
            _view(con, m)


def materialize(con: duckdb.DuckDBPyConnection, m: Model) -> int:
    m.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = m.output.with_name(m.output.name + ".tmp")
    con.execute(
        f"COPY ({read_sql(m.path)}) TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
    )
    tmp.replace(m.output)
    _view(con, m)
    row = con.execute(f"SELECT count(*) FROM {m.name}").fetchone()
    return int(row[0]) if row else 0


def run(
    select: list[str] | None = None, *, sql_dir: Path = SQL_DIR, start: str | None = None
) -> dict[str, int]:
    """Build models in order. `select` limits to named models; `start` resumes from one."""
    models = discover(sql_dir)
    names = [m.name for m in models]
    for s in (select or []) + ([start] if start else []):
        if s not in names:
            raise KeyError(f"unknown model {s!r}; have {names}")
    con = connect()
    register_existing(con, models)
    out: dict[str, int] = {}
    started = start is None
    try:
        for m in models:
            started = started or m.name == start
            if not started or (select and m.name not in select):
                continue
            t0 = time.time()
            out[m.name] = materialize(con, m)
            log.info("%-6s %-28s %12s rows  %5.0fs", m.layer, m.name, f"{out[m.name]:,}",
                     time.time() - t0)  # fmt: skip
    finally:
        con.close()
    return out


@dataclass(frozen=True)
class TestResult:
    name: str
    status: str  # pass | fail | skip
    failures: int
    sample: list[tuple[object, ...]]


def run_tests(sql_dir: Path = SQL_DIR) -> list[TestResult]:
    con = connect()
    register_existing(con, discover(sql_dir))
    results: list[TestResult] = []
    try:
        for p in sorted((sql_dir / "tests").glob("*.sql")):
            try:
                rows = con.execute(read_sql(p)).fetchall()
            except duckdb.CatalogException as exc:
                log.warning("skip %s (%s)", p.stem, str(exc).splitlines()[0])
                results.append(TestResult(p.stem, "skip", 0, []))
                continue
            status = "pass" if not rows else "fail"
            results.append(TestResult(p.stem, status, len(rows), rows[:5]))
    finally:
        con.close()
    return results
