from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pytest

from saa import config
from saa.transform import runner

SQL = Path(__file__).resolve().parents[1] / "sql"


def test_discover_orders_and_names() -> None:
    models = runner.discover(SQL)
    names = [m.name for m in models]
    assert names.index("meps_purchase") < names.index("ingredient_class")
    assert names.index("plan_quarter") < names.index("plan_county")
    assert names.index("ingredient_class") < names.index("person_drug_episodes")
    assert names.index("formulary_quarter") < names.index("plan_drug_access")
    assert len(names) == len(set(names)), "model names must be unique"
    assert {m.layer for m in models} == {"silver", "gold"}


def test_runner_materializes_and_tests(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sql = data_dir.parent / "sql"
    (sql / "silver").mkdir(parents=True)
    (sql / "gold").mkdir()
    (sql / "tests").mkdir()
    (sql / "silver" / "10_a.sql").write_text("SELECT 1 AS x UNION ALL SELECT 2 AS x;")
    (sql / "gold" / "10_b.sql").write_text("SELECT SUM(x) AS total FROM a")
    (sql / "tests" / "b_positive.sql").write_text("SELECT * FROM b WHERE total <> 3")
    (sql / "tests" / "b_fails.sql").write_text("SELECT * FROM b WHERE total = 3")
    (sql / "tests" / "skipped.sql").write_text("SELECT * FROM no_such_table")
    monkeypatch.setattr(runner, "register_sources", lambda con: [])

    assert runner.run(sql_dir=sql) == {"a": 2, "b": 1}
    assert (config.GOLD_DIR / "b.parquet").exists()
    # Rebuilding one model reads its upstream from the existing Parquet.
    assert runner.run(["b"], sql_dir=sql) == {"b": 1}
    status = {r.name: r.status for r in runner.run_tests(sql)}
    assert status == {"b_fails": "fail", "b_positive": "pass", "skipped": "skip"}


# Relations that hold MEPS persons vs. relations from Track B (plans, prescribers, counties).
_MEPS = re.compile(r"\b(src_pmed|src_fyc|src_long|src_cond|src_clnk|src_pooled|meps_\w+|"
                   r"person_drug_\w+)\b")  # fmt: skip
_TRACK_B = re.compile(
    r"\b(src_formulary|src_plan_info|src_bene_cost|src_geo_locator|src_network_plan|"
    r"src_excluded|src_prescriber\w*|src_geo_drug|src_cpsc_\w+|src_svi|src_hpsa|"
    r"formulary_\w+|plan_\w+|prescriber\w*|cpsc_\w+|county_\w+|ssa_fips|"
    r"ingredient_cost_30d)\b"
)


def _code(path: Path) -> str:
    return "\n".join(line.split("--")[0] for line in path.read_text().splitlines())


@pytest.mark.parametrize("path", sorted(SQL.glob("*/*.sql")), ids=lambda p: p.name)
def test_no_person_level_linkage(path: Path) -> None:
    """MEPS DUA (PLAN.md section 3): no model reads MEPS persons and Track B data together.

    Only the drug dictionary (ingredient_class, built from drug codes) is shared by both.
    """
    code = _code(path)
    if _MEPS.search(code):
        assert not _TRACK_B.search(code), f"{path.name} mixes MEPS with {_TRACK_B.findall(code)}"


# ------------------------------------------------------------------ episode rules (fixtures)
# Hand-written rows used only to unit-test the SQL logic; never used in any analysis.
def _episodes(rows: list[tuple[object, ...]], last_inscope: int = 5) -> dict[str, tuple]:
    con = duckdb.connect()
    con.execute("""CREATE TABLE meps_purchase (data_year INT, dupersid VARCHAR, panel INT,
        purchrd INT, linkidx VARCHAR, ingredient_key VARCHAR, begin_year INT, begin_month INT,
        days_supply INT, oop DOUBLE, total_paid DOUBLE, days_imputed INT, is_branded BOOLEAN,
        medicare_paid DOUBLE, medicaid_paid DOUBLE, private_paid DOUBLE)""")
    con.executemany(
        "INSERT INTO meps_purchase VALUES (?, 'P1', 26, ?, ?, ?, NULL, NULL, 30, 10, 40, 0,"
        " false, 0, 0, 40)", rows,
    )  # fmt: skip
    con.execute(f"""CREATE TABLE meps_person_panel AS SELECT 26 AS panel, 'P1' AS dupersid,
        2021 AS panel_start_year, 1 AS inscope_round1, {last_inscope} AS last_inscope_round,
        0 AS died, 0 AS institutionalized, 40 AS age_baseline, 1 AS sex, 1 AS racethx,
        1 AS region_baseline, 3 AS povcat_baseline, 1 AS inscov_baseline,
        0 AS medicare_baseline, 0 AS medicaid_baseline, 2 AS health_baseline,
        1000.0 AS longwt, 1 AS varstr, 1 AS varpsu, 1 AS stra9624, 1 AS psu9624""")
    con.execute("""CREATE TABLE ingredient_class AS SELECT * FROM (VALUES
        ('A', 'a', 40, 'cv', 42, 'acei', NULL, NULL, NULL, 'oral solid', 1, 1, 1),
        ('B', 'b', 40, 'cv', 42, 'acei', NULL, NULL, NULL, 'oral solid', 1, 1, 1),
        ('C', 'c', 40, 'cv', 47, 'bb', NULL, NULL, NULL, 'oral solid', 1, 1, 1),
        ('D', 'd', 358, 'met', 19, 'lipid', NULL, NULL, NULL, 'oral solid', 1, 1, 1))
        t(ingredient_key, ingredient_name, multum_l1, multum_l1_name, multum_l2,
          multum_l2_name, multum_l3, multum_l3_name, atc4, route_group, is_chronic,
          chronic_clinical, chronic_empirical)""")
    con.execute("""CREATE TABLE meps_purchase_condition AS SELECT * FROM (VALUES
        (2021, 'P1', 'L-C', 'HYP'), (2022, 'P1', 'L-D2', 'HYP'))
        t(data_year, dupersid, linkidx, ccsr1)""")
    con.execute("""CREATE TABLE meps_person_round AS SELECT 26 AS panel, 'P1' AS dupersid,
        r AS round, 24252 + 5 * r AS start_month, 24256 + 5 * r AS end_month, 1 AS in_scope
        FROM range(1, 6) t(r)""")
    sql = runner.read_sql(SQL / "gold" / "10_person_drug_episodes.sql")
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    out = {}
    for row in cur.fetchall():
        rec = dict(zip(cols, row, strict=True))
        out[rec["ingredient_key"]] = (rec["new_start"], rec["non_persistent"], rec["outcome"])
    return out


def test_episode_outcomes() -> None:
    rows = [
        (2021, 2, "L-A", "A"),  # new in round 2, never again; B (same L2) starts round 3
        (2022, 3, "L-B", "B"),  # B continues in round 4
        (2022, 4, "L-B4", "B"),
        (2021, 2, "L-C", "C"),  # C new in round 2, stops; D (other class, same condition) starts
        (2022, 4, "L-D2", "D"),
        (2021, 1, "L-D1", "D"),  # ...but D was already bought in round 1 -> not a new drug
    ]
    eps = _episodes(rows)
    assert eps["A"] == (1, 1, "switched_within_class")
    assert eps["B"] == (1, 0, "persistent")
    assert eps["D"] == (0, 0, "persistent")  # round-1 user: prevalent, not a new start
    # D's first purchase (round 1) precedes C's start, so it is not a switch target.
    assert eps["C"] == (1, 1, "discontinued")


def test_episode_cross_class_switch_and_censoring() -> None:
    rows = [(2021, 2, "L-C", "C"), (2022, 4, "L-D2", "D")]
    assert _episodes(rows)["C"] == (1, 1, "switched_across_class")
    # Person leaves scope after round 2: no follow-up, so the label is missing, not "stopped".
    assert _episodes(rows, last_inscope=2)["C"] == (1, None, None)
