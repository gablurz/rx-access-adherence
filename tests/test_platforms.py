"""Phase 8: offline checks for the Databricks bundle and the Snowflake scripts.

Neither platform is reachable from CI, so these tests check what can be checked locally: the
bundle's structure and task order, that every task calls a real `saa` command, that nothing
person-level is published, that the Snowflake SQL parses, and that the semantic views give the
same numbers as the committed marts when run in DuckDB.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import duckdb
import pandas as pd
import pytest
import sqlglot
import typer
import yaml

from saa import cli, config
from saa.platforms import snowflake
from saa.transform.runner import discover, read_sql

ROOT = config.REPO_ROOT
DBX = ROOT / "databricks"
SF = ROOT / "snowflake"
PERSON = ("person_drug_episodes", "person_drug_years", "person_drug_adherence")


def _job() -> dict:
    res = yaml.safe_load((DBX / "resources" / "saa_pipeline.job.yml").read_text("utf-8"))
    return res["resources"]["jobs"]["saa_pipeline"]


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_bundle_structure() -> None:
    b = yaml.safe_load((DBX / "databricks.yml").read_text("utf-8"))
    assert b["bundle"]["name"] == "rx-access-adherence"
    assert {"dev", "prod"} <= set(b["targets"])
    assert b["targets"]["prod"]["mode"] == "production"
    assert "run_as" in b["targets"]["prod"]
    text = "".join(p.read_text("utf-8") for p in DBX.rglob("*.yml"))
    used = set(re.findall(r"\$\{var\.(\w+)\}", text))
    assert used <= set(b["variables"]), f"undeclared variables: {used - set(b['variables'])}"
    assert (DBX / "requirements.txt").exists()


def _cli_command(args: list[str]) -> bool:
    """True if args name an existing `saa` command (group + subcommand, or top-level)."""
    group = typer.main.get_command(cli.app)
    cmd = group
    for a in args:
        if a.startswith("-"):
            break
        sub = cmd.commands.get(a) if hasattr(cmd, "commands") else None  # type: ignore[attr-defined]
        if sub is None:
            return False
        cmd = sub
    return cmd is not group and not hasattr(cmd, "commands")


def test_job_tasks_follow_pipeline_order() -> None:
    job = _job()
    tasks = job["tasks"]
    keys = [t["task_key"] for t in tasks]
    assert keys == ["setup", "ingest", "transform", "models", "classes", "causal", "prioritize",
                    "monitor", "powerbi", "publish"]  # fmt: skip
    for prev, t in zip(tasks, tasks[1:], strict=False):
        assert t["depends_on"] == [{"task_key": prev["task_key"]}]
    clusters = {c["job_cluster_key"] for c in job["job_clusters"]}
    for t in tasks:
        assert t["job_cluster_key"] in clusters
        py = (DBX / "resources" / t["spark_python_task"]["python_file"]).resolve()
        assert py.exists(), py
        if py.name == "run_stage.py":
            args = [a for a in t["spark_python_task"]["parameters"] if "{{" not in a]
            args = args[1:] if args[0] == "--setup" else args
            assert _cli_command(args), f"{t['task_key']}: `saa {' '.join(args)}` is not a command"
    env = job["job_clusters"][0]["new_cluster"]["spark_env_vars"]
    assert env["SAA_DATA_DIR"].startswith("/local_disk0/"), "person-level data must stay local"
    monitor = next(t for t in tasks if t["task_key"] == "monitor")
    assert "--no-mlflow" in monitor["spark_python_task"]["parameters"]


def test_publish_never_includes_person_tables(tmp_path: Path) -> None:
    pub = _load(DBX / "scripts" / "publish_delta.py")
    assert set(pub.GOLD_CMS) == set(snowflake.GOLD_CMS)
    names = [s for s, _ in pub.targets(tmp_path, ROOT)]
    assert not [n for n in names if any(p in n for p in PERSON)]
    assert {f"mart_{p.stem}" for p in (ROOT / "powerbi" / "data").glob("*.csv")} <= set(names)
    (tmp_path / "powerbi" / "data").mkdir(parents=True)
    (tmp_path / "powerbi" / "data" / "person_drug_years.csv").write_text("a\n1\n")
    with pytest.raises(RuntimeError):
        pub.targets(tmp_path, tmp_path)


@pytest.mark.parametrize("dialect", ["snowflake", "databricks"])
def test_gold_models_transpile(dialect: str) -> None:
    gold = [m for m in discover() if m.layer == "gold"]
    assert gold
    for m in gold:
        sqlglot.transpile(read_sql(m.path), read="duckdb", write=dialect,
                          unsupported_level=sqlglot.ErrorLevel.RAISE)  # fmt: skip


def test_snowflake_sql_parses_and_has_no_person_tables() -> None:
    files = sorted(SF.rglob("*.sql"))
    expected = {"01_setup.sql", "02_gold_tables.sql", "03_mart_tables.sql", "04_load.sql",
                "05_views.sql", "06_governance.sql"}  # fmt: skip
    assert {f.name for f in files} >= expected
    for f in files:
        text = f.read_text("utf-8")
        stmts = [s for s in sqlglot.parse(text, read="snowflake") if s is not None]
        assert stmts, f
        body = "\n".join(ln for ln in text.splitlines() if not ln.startswith("--"))
        assert not [p for p in PERSON if p.upper() in body.upper()], f
    for f in ("02_gold_tables.sql", "03_mart_tables.sql", "05_views.sql"):
        kinds = {type(s).__name__ for s in sqlglot.parse((SF / f).read_text("utf-8"),
                                                          read="snowflake") if s}  # fmt: skip
        assert "Command" not in kinds, f"{f} has statements sqlglot could not parse"


def test_mart_ddl_matches_committed_csvs() -> None:
    assert (SF / "03_mart_tables.sql").read_text("utf-8") == snowflake.mart_ddl()
    csvs = {p.stem for p in snowflake.PBI_DIR.glob("*.csv")}
    assert set(snowflake.PRIMARY_KEYS) <= csvs
    for name, pk in snowflake.PRIMARY_KEYS.items():
        d = pd.read_csv(snowflake.PBI_DIR / f"{name}.csv", dtype=str)
        assert not d.duplicated(list(pk)).any(), f"{name}: {pk} is not unique"
    for child, col, parent in snowflake.FOREIGN_KEYS:
        c = pd.read_csv(snowflake.PBI_DIR / f"{child}.csv", dtype=str)[col]
        p = pd.read_csv(snowflake.PBI_DIR / f"{parent}.csv", dtype=str)[col]
        assert c.isin(p).all(), f"{child}.{col} has keys missing from {parent}"


@pytest.mark.skipif(not (config.GOLD_DIR / "formulary_quarter.parquet").exists(),
                    reason="gold Parquet not built")  # fmt: skip
def test_generated_files_are_current() -> None:
    assert (SF / "02_gold_tables.sql").read_text("utf-8") == snowflake.gold_ddl()
    assert (SF / "04_load.sql").read_text("utf-8") == snowflake.load_script()
    for name, text in snowflake.transpiled_models().items():
        assert (SF / "transpiled" / name).read_text("utf-8") == text


def test_semantic_views_match_marts() -> None:
    """Run 05_views.sql in DuckDB over the committed CSVs; compare with pandas."""
    con = duckdb.connect()
    con.execute("CREATE SCHEMA mart")
    for p in snowflake.PBI_DIR.glob("*.csv"):
        d = pd.read_csv(p, dtype={c: str for c in snowflake.TEXT_COLS})
        con.register("tmp", d)
        con.execute(f"CREATE TABLE mart.{p.stem} AS SELECT * FROM tmp")
        con.unregister("tmp")
    for stmt in sqlglot.parse((SF / "05_views.sql").read_text("utf-8"), read="snowflake"):
        if isinstance(stmt, sqlglot.exp.Create):
            stmt.set("properties", None)  # COMMENT = ... is Snowflake-only
            con.execute(stmt.sql(dialect="duckdb"))

    frm = con.execute("SELECT * FROM mart.v_frm_gain ORDER BY 1").df().rename(columns=str.upper)
    sc = pd.read_csv(snowflake.PBI_DIR / "fact_frm_scenarios.csv")
    fa = sc[sc["plan"] == "friction-aware"].set_index("headcount")["gain_vs_baseline_pct"]
    assert len(frm) == len(fa)
    for _, r in frm.iterrows():
        assert r["GAIN_VS_TOP_VOLUME"] * 100 == pytest.approx(fa[r["HEADCOUNT"]], rel=1e-3)

    st = con.execute("SELECT * FROM mart.v_state_barrier").df().rename(columns=str.upper)
    st = st.set_index("STATE_FIPS")
    si = pd.read_csv(snowflake.PBI_DIR / "fact_state_ingredient.csv", dtype={"state_fips": str})
    g = si.groupby("state_fips")
    want = (g.apply(lambda x: (x.barrier_2026 * x.enr_listing_2026).sum()
                    / x.enr_listing_2026.sum()))  # fmt: skip
    assert st["BARRIER_SHARE_2026"].sort_index().to_numpy() == pytest.approx(
        want.sort_index().to_numpy(), rel=1e-9)  # fmt: skip
    assert len(con.execute("SELECT * FROM mart.v_class_afs").df()) > 0
