"""Early warning: where will patients newly meet access barriers? (PLAN.md section 6, Phase 5)

CMS data only. SPUF publishes next year's formularies ahead of time, so friction for the latest
contract year is known while prescribing data still describe REF_YEAR. For each state x drug:

  patients            Part D beneficiaries in REF_YEAR (prescriber file; a suppressed count of
                      1-10 counts as 5)
  barrier             share of the state's enrollees whose formulary requires PA or step therapy
  newly_facing        patients x max(barrier_latest - barrier_ref, 0)

Prescriber scores (kept in the data directory, never exported by NPI):
  barrier_patients    sum over the prescriber's specialty drugs of patients x barrier_latest
  rising_patients     the same with the increase in barrier since REF_YEAR
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from saa import config
from saa.optimize.afs import REF_YEAR

SUPPRESSED_BENES = 5.0
MIN_SPECIALTY_CLAIMS = 50  # prescriber universe for prioritization
MIN_CELL = 11


def _p(name: str) -> str:
    return f"read_parquet('{(config.GOLD_DIR / f'{name}.parquet').as_posix()}')"


def state_drug_volume() -> pd.DataFrame:
    """REF_YEAR claims and patients by state x ingredient."""
    con = duckdb.connect()
    try:
        return con.execute(f"""
            SELECT state_fips, ingredient_key, SUM(claims) AS claims,
                   SUM(COALESCE(benes_upper, {SUPPRESSED_BENES})) AS patients,
                   COUNT(DISTINCT npi) AS prescribers
            FROM {_p('prescriber_drug_volume')}
            WHERE data_year = {REF_YEAR} AND ingredient_key IS NOT NULL
              AND TRY_CAST(state_fips AS INTEGER) <= 56
            GROUP BY ALL""").df()  # fmt: skip
    finally:
        con.close()


def friction_change(state_ingredient: pd.DataFrame, latest: int) -> pd.DataFrame:
    """State x ingredient barrier and AFS in REF_YEAR and the latest year, side by side."""
    s = state_ingredient.pivot_table(index=["state_fips", "ingredient_key"], columns="yr",
                                     values=["barrier", "afs"])  # fmt: skip
    s.columns = [f"{m}_{'ref' if y == REF_YEAR else 'latest'}" for m, y in s.columns]
    s = s.reset_index()
    s["d_barrier"] = s["barrier_latest"] - s["barrier_ref"]
    s["d_afs"] = s["afs_latest"] - s["afs_ref"]
    s.attrs["latest"] = latest
    return s


def newly_facing(change: pd.DataFrame, volume: pd.DataFrame,
                 ingredient: pd.DataFrame) -> pd.DataFrame:  # fmt: skip
    """Patients who would meet PA/ST in the latest year that they did not meet in REF_YEAR."""
    d = change.merge(volume, on=["state_fips", "ingredient_key"], how="inner")
    d = d.merge(ingredient, on="ingredient_key", how="left")
    d["newly_facing"] = d["patients"] * d["d_barrier"].clip(lower=0)
    d["no_longer_facing"] = d["patients"] * (-d["d_barrier"]).clip(lower=0)
    return d


def summarize(d: pd.DataFrame, by: str) -> pd.DataFrame:
    g = d.groupby(by, dropna=False).agg(
        patients=("patients", "sum"), newly_facing=("newly_facing", "sum"),
        no_longer_facing=("no_longer_facing", "sum"), claims=("claims", "sum"),
        prescribers=("prescribers", "sum"))  # fmt: skip
    g["barrier_ref"] = d.assign(x=d["barrier_ref"] * d["patients"]).groupby(by, dropna=False)[
        "x"].sum() / g["patients"]  # fmt: skip
    g["barrier_latest"] = d.assign(x=d["barrier_latest"] * d["patients"]).groupby(
        by, dropna=False)["x"].sum() / g["patients"]  # fmt: skip
    g["net_change"] = g["newly_facing"] - g["no_longer_facing"]
    g["n_unweighted"] = g["claims"].round().astype(int)
    return g.reset_index().sort_values("newly_facing", ascending=False)


def prescriber_scores(change: pd.DataFrame, specialty: set[str]) -> pd.DataFrame:
    """Prescriber-level specialty volume x friction. Stays in the data directory."""
    con = duckdb.connect()
    try:
        con.register("chg", change[["state_fips", "ingredient_key", "barrier_latest",
                                    "d_barrier", "afs_latest"]])  # fmt: skip
        con.register("spec", pd.DataFrame({"ingredient_key": sorted(specialty)}))
        d = con.execute(f"""
            WITH v AS (
              SELECT npi, ANY_VALUE(specialty) AS specialty, ANY_VALUE(state_fips) AS state_fips,
                     ANY_VALUE(ruca) AS ruca, ingredient_key, SUM(claims) AS claims,
                     SUM(COALESCE(benes_upper, {SUPPRESSED_BENES})) AS patients
              FROM {_p('prescriber_drug_volume')}
              WHERE data_year = {REF_YEAR}
                AND ingredient_key IN (SELECT ingredient_key FROM spec)
              GROUP BY npi, ingredient_key)
            SELECT v.npi, ANY_VALUE(v.specialty) AS specialty,
                   ANY_VALUE(v.state_fips) AS state_fips, ANY_VALUE(v.ruca) AS ruca,
                   SUM(v.claims) AS claims, SUM(v.patients) AS patients,
                   COUNT(*) AS n_drugs,
                   SUM(v.patients * COALESCE(c.barrier_latest, 0)) AS barrier_patients,
                   SUM(v.patients * GREATEST(COALESCE(c.d_barrier, 0), 0)) AS rising_patients,
                   SUM(v.patients * c.afs_latest) / NULLIF(SUM(CASE WHEN c.afs_latest IS NOT NULL
                       THEN v.patients END), 0) AS afs
            FROM v LEFT JOIN chg c USING (state_fips, ingredient_key)
            GROUP BY v.npi""").df()  # fmt: skip
    finally:
        con.close()
    states = pd.to_numeric(d["state_fips"], errors="coerce")
    d = d[(d["claims"] >= MIN_SPECIALTY_CLAIMS) & (states <= 56)].reset_index(drop=True)
    d["barrier_share"] = d["barrier_patients"] / d["patients"]
    return d


def suppress_small(df: pd.DataFrame, key: str, count: str, other: str = "other") -> pd.DataFrame:
    """Fold rows whose count is below MIN_CELL into one 'other' row (export gate)."""
    small = df[count] < MIN_CELL
    if not small.any():
        return df
    num = df.select_dtypes(include=[np.number]).columns
    folded = df.loc[small, num].sum().to_frame().T
    folded[key] = other
    return pd.concat([df[~small], folded], ignore_index=True)
