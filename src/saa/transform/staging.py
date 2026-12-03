"""Source views over bronze (and silver/ref) for the SQL models.

This is the only DuckDB-specific layer: it reads Parquet globs, parses periods out of file
names, and renames MEPS year-suffixed variables (RXSF23X, PERWT23F, ...) to stable names so
the SQL models in `sql/silver` and `sql/gold` stay portable (ANSI SQL plus TRY_CAST and
PERCENTILE_CONT, which Snowflake and Databricks also support).

Each view is named `src_<thing>`; reference tables are `ref_<table>`.
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb

from saa import config
from saa.ingest.meps import catalog

log = logging.getLogger(__name__)


def _p(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


# MEPS PMED: stable name -> bronze name ({yy} = 2-digit data year).
PMED_COLS = {
    "dupersid": "DUPERSID", "panel": "PANEL", "purchrd": "PURCHRD", "rxrecidx": "RXRECIDX",
    "linkidx": "LINKIDX", "rxndc": "RXNDC", "rxdrgnam": "RXDRGNAM", "rxname": "RXNAME",
    "rxform": "RXFORM", "rxquanty": "RXQUANTY", "rxdaysup": "RXDAYSUP", "rxbegmm": "RXBEGMM",
    "rxbegyrx": "RXBEGYRX", "tc1": "TC1", "tc1s1": "TC1S1", "tc1s1_1": "TC1S1_1",
    "phartp1": "PHARTP1", "impflag": "IMPFLAG", "rx_oop": "RXSF{yy}X", "rx_total": "RXXP{yy}X",
    "rx_medicare": "RXMR{yy}X", "rx_medicaid": "RXMD{yy}X", "rx_private": "RXPV{yy}X",
    "perwt": "PERWT{yy}F", "varstr": "VARSTR", "varpsu": "VARPSU",
}  # fmt: skip

FYC_COLS = {
    "dupersid": "DUPERSID", "panel": "PANEL", "perwt": "PERWT{yy}F", "varstr": "VARSTR",
    "varpsu": "VARPSU", "age": "AGE{yy}X", "sex": "SEX", "racethx": "RACETHX",
    "region": "REGION{yy}", "povcat": "POVCAT{yy}", "faminc": "FAMINC{yy}",
    "inscov": "INSCOV{yy}", "mcare": "MCARE{yy}", "mcaid": "MCAID{yy}", "unins": "UNINS{yy}",
    "rthlth": "RTHLTH31", "mnhlth": "MNHLTH31", "inscope": "INSCOPE", "rxexp": "RXEXP{yy}",
    "rxslf": "RXSLF{yy}",
}  # fmt: skip

LONG_COLS = {
    "dupersid": "DUPERSID", "panel": "PANEL", "longwt": "LONGWT", "varstr": "VARSTR",
    "varpsu": "VARPSU", "all5rds": "ALL5RDS", "died": "DIED", "inst": "INST", "sex": "SEX",
    "racethx": "RACETHX", "age1": "AGE1X", "region1": "REGION1", "povcat_y1": "POVCATY1",
    "inscov_y1": "INSCOVY1", "mcare_y1": "MCAREY1", "mcaid_y1": "MCAIDY1",
    "rthlth1": "RTHLTH1",
    **{f"{k}{r}": f"{v}{r}" for r in range(1, 6) for k, v in
       (("inscop", "INSCOP"), ("begrfm", "BEGRFM"), ("begrfy", "BEGRFY"),
        ("endrfm", "ENDRFM"), ("endrfy", "ENDRFY"))},
}  # fmt: skip


def _meps_union(kind: str, cols: dict[str, str]) -> str | None:
    parts = []
    for mf in (m for m in catalog() if m.kind == kind):
        path = mf.bronze_path
        if not path.exists():
            continue
        sel = ", ".join(f"{v.replace('{yy}', mf.yy)} AS {k}" for k, v in cols.items())
        period = f"'{mf.period}'" if kind == "long" else mf.period
        label = "panel_file" if kind == "long" else "data_year"
        parts.append(f"SELECT {period} AS {label}, {sel} FROM read_parquet('{_p(path)}')")
    return "\nUNION ALL\n".join(parts) if parts else None


def _meps_stack(kind: str, cols: list[str]) -> str | None:
    """Files whose variable names don't change by year (conditions, condition links)."""
    parts = [
        f"SELECT {mf.period} AS data_year, {', '.join(cols)} FROM read_parquet('{_p(p)}')"
        for mf in catalog()
        if mf.kind == kind
        for p in sorted(mf.bronze_path.parent.glob(f"{mf.puf}*.parquet"))
    ]
    return "\nUNION ALL\n".join(parts) if parts else None


def _glob(rel: str, period_regex: str, period_name: str) -> str:
    g = _p(config.BRONZE_DIR / rel)
    return (
        f"SELECT regexp_extract(filename, '{period_regex}', 1) AS {period_name}, * "
        f"EXCLUDE (filename) FROM read_parquet('{g}', filename=true, union_by_name=true)"
    )


def _snake(con: duckdb.DuckDBPyConnection, sql: str) -> str:
    """Wrap a query so columns with spaces/caps (CPSC, HRSA) become snake_case."""
    cols = [r[0] for r in con.execute(f"DESCRIBE {sql}").fetchall()]
    sel = ", ".join(
        f'"{c}" AS {"".join(ch if ch.isalnum() else "_" for ch in c.lower()).strip("_")}'
        for c in cols
    )
    return f"SELECT {sel} FROM ({sql})"


def source_sql(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """name -> SELECT for every source view whose files exist."""
    q = r"(\d{4}Q\d)"
    out: dict[str, str | None] = {
        "src_pmed": _meps_union("pmed", PMED_COLS),
        "src_fyc": _meps_union("fyc", FYC_COLS),
        "src_long": _meps_union("long", LONG_COLS),
        "src_cond": _meps_stack("cond", ["DUPERSID AS dupersid", "CONDIDX AS condidx",
                                         "ICD10CDX AS icd10", "CCSR1X AS ccsr1",
                                         "CCSR2X AS ccsr2", "CCSR3X AS ccsr3"]),
        "src_clnk": _meps_stack("clnk", ["DUPERSID AS dupersid", "CONDIDX AS condidx",
                                         "EVNTIDX AS evntidx", "EVENTYPE AS eventype"]),
    }  # fmt: skip
    pooled = config.BRONZE_DIR / "meps" / "pooled" / "HC-036.parquet"
    if pooled.exists():
        out["src_pooled"] = (
            "SELECT DUPERSID AS dupersid, PANEL AS panel, STRA9624 AS stra9624, "
            f"PSU9624 AS psu9624 FROM read_parquet('{_p(pooled)}')"
        )
    spuf = {
        "src_formulary": "basic_drugs_formulary",
        "src_plan_info": "plan_information",
        "src_bene_cost": "beneficiary_cost",
        "src_geo_locator": "geographic_locator",
        "src_network_plan": "pharmacy_network_plan",
        "src_excluded": "excluded_drugs",
    }
    for view, comp in spuf.items():
        if any((config.BRONZE_DIR / "cms" / "spuf" / comp).glob("*.parquet")):
            out[view] = _glob(f"cms/spuf/{comp}/*.parquet", q, "release_quarter")
    yr = r"(\d{4})\.parquet$"
    for view, rel in {
        "src_prescriber_drug": "cms/prescriber_provider_drug/*.parquet",
        "src_prescriber": "cms/prescriber_provider/*.parquet",
        "src_geo_drug": "cms/prescriber_geo_drug/*.parquet",
    }.items():
        if any((config.BRONZE_DIR / Path(rel).parent).glob("*.parquet")):
            out[view] = _glob(rel, yr, "data_year")
    mon = r"(\d{4}-\d{2})\.parquet$"
    for view, rel in {
        "src_cpsc_enrollment": "cms/cpsc/enrollment/*.parquet",
        "src_cpsc_contract": "cms/cpsc/contract_info/*.parquet",
    }.items():
        if any((config.BRONZE_DIR / Path(rel).parent).glob("*.parquet")):
            out[view] = _snake(con, _glob(rel, mon, "month"))
    svi = config.BRONZE_DIR / "area" / "svi_county" / "2022.parquet"
    if svi.exists():
        out["src_svi"] = f"SELECT * FROM read_parquet('{_p(svi)}')"
    hpsa = sorted((config.BRONZE_DIR / "area" / "hpsa_primary_care").glob("*.parquet"))
    if hpsa:
        out["src_hpsa"] = _snake(con, f"SELECT * FROM read_parquet('{_p(hpsa[-1])}')")
    for f in sorted((config.SILVER_DIR / "ref").glob("*.parquet")):
        out[f"ref_{f.stem}"] = f"SELECT * FROM read_parquet('{_p(f)}')"
    seeds = Path(__file__).resolve().parents[1] / "reference"
    for f in sorted(seeds.glob("*.csv")):
        out[f"seed_{f.stem}"] = (
            f"SELECT * FROM read_csv('{_p(f)}', header=true, all_varchar=true, comment='#')"
        )
    return {k: v for k, v in out.items() if v}


def register_sources(con: duckdb.DuckDBPyConnection) -> list[str]:
    views = source_sql(con)
    for name, sql in views.items():
        con.execute(f"CREATE OR REPLACE VIEW {name} AS {sql}")
    log.info("registered %d source views", len(views))
    return sorted(views)
