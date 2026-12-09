"""Model frames for the three person-level labels (PLAN.md section 5), built from gold MEPS tables.

Everything here is MEPS-only: no Track B table is read, so no person is ever linked to plan,
prescriber or county data (MEPS DUA, PLAN.md section 3). Frames stay in memory or in `data/`.

Labels:
  L1 `non_persistent`  chronic new-start episodes with follow-up (person_drug_episodes)
  L2 `low_adherence`   continuing users over a ~2-year panel window (person_drug_adherence)
  L3 `high_oop_share`  chronic person-drug-years with a positive total cost (person_drug_years)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from saa import config

# MEPS value labels used for readable categories (FYC/longitudinal codebooks).
SEX = {1: "male", 2: "female"}
RACE = {1: "hispanic", 2: "white", 3: "black", 4: "asian", 5: "other"}
REGION = {1: "northeast", 2: "midwest", 3: "south", 4: "west"}
POVCAT = {1: "poor", 2: "near poor", 3: "low income", 4: "middle income", 5: "high income"}
INSCOV = {1: "any private", 2: "public only", 3: "uninsured"}
HEALTH = {1: "excellent", 2: "very good", 3: "good", 4: "fair", 5: "poor"}

TEST_PANEL_MIN = 28  # temporal holdout: train on panels <= 27, test on panel 28 (PLAN.md section 6)
COVID_YEAR = 2020


@dataclass(frozen=True)
class LabelSpec:
    """What one person-level model predicts, on whom, and from which features."""

    name: str
    target: str
    description: str
    numeric: tuple[str, ...]
    categorical: tuple[str, ...]
    weight: str
    # Rows touching 2020 (decision D1 sensitivity): column + rule applied in `touches_2020`.
    year_cols: tuple[str, ...] = field(default_factory=tuple)
    # Standardized drivers used for the cross-class comparison (PLAN.md section 6).
    drivers: tuple[str, ...] = field(default_factory=tuple)
    controls: tuple[str, ...] = field(default_factory=tuple)


_PERSON_NUM = ("age", "n_conditions", "n_chronic_ingredients")
# Race/ethnicity is NOT a predictor: an outreach model should not score people by race. It is kept
# in the frame for subgroup (fairness) audits only.
_PERSON_CAT = ("sex", "region", "income", "insurance", "health")
_DRIVERS = ("log_oop_30d", "age_10y", "low_income", "public_only", "uninsured", "branded",
            "fair_poor_health", "n_chronic_ingredients")  # fmt: skip

SPECS: dict[str, LabelSpec] = {
    "L1": LabelSpec(
        name="L1",
        target="non_persistent",
        description="Non-persistence: no refill after the start round (chronic new starts)",
        numeric=(
            *_PERSON_NUM,
            "log_oop_30d",
            "oop_share",
            "log_cost_30d",
            "rounds_followed",
            "days_imputed",
        ),
        categorical=(
            *_PERSON_CAT,
            "drug_class",
            "route",
            "branded",
            "fill_90d",
            "payer_medicare",
            "payer_medicaid",
            "payer_private",
        ),
        weight="longwt",
        year_cols=("index_data_year",),
        drivers=_DRIVERS,
        controls=("rounds_followed",),
    ),  # fmt: skip
    "L2": LabelSpec(
        name="L2",
        target="low_adherence",
        description="Low adherence: days supplied < 80% of a ~2-year window (continuing users)",
        # No per-30-day cost features: they divide by days supplied, the numerator of the DSR, so
        # under-reported days would make a person look both costly and non-adherent. OOP share
        # (paid / total) does not depend on days supplied.
        numeric=(*_PERSON_NUM, "oop_share", "days_imputed"),
        categorical=(
            *_PERSON_CAT,
            "drug_class",
            "route",
            "branded",
            "mail_order",
            "payer_medicare",
            "payer_medicaid",
            "payer_private",
        ),
        weight="longwt",
        year_cols=("panel_start_year", "panel_end_year"),
        drivers=("oop_share", *_DRIVERS[1:]),
    ),  # fmt: skip
    "L3": LabelSpec(
        name="L3",
        target="high_oop_share",
        description="Cost burden: the person paid >= 50% of the drug's total cost in the year",
        numeric=("age", "n_conditions", "log_cost_30d", "n_fills"),
        categorical=(*_PERSON_CAT, "drug_class", "route", "branded", "mail_order"),
        weight="perwt",
        year_cols=("data_year",),
    ),  # fmt: skip
}


def _parquet(layer: Path, name: str) -> str:
    return f"read_parquet('{(layer / f'{name}.parquet').as_posix()}')"


def _query(sql: str) -> pd.DataFrame:
    """Run a query and sort the rows on every column. DuckDB returns join results in no fixed
    order, and row order feeds GroupKFold folds and LightGBM bagging, so without this sort the
    same data gave slightly different models on each rebuild (found by the Phase 9 clean-clone
    run)."""
    con = duckdb.connect()
    try:
        d = con.execute(sql).df()
    finally:
        con.close()
    return d.sort_values(list(d.columns), kind="mergesort", na_position="last").reset_index(
        drop=True
    )


def load_raw(label: str) -> pd.DataFrame:
    """Read the population for one label from gold/silver Parquet (MEPS tables only)."""
    g, s = config.GOLD_DIR, config.SILVER_DIR
    if label == "L1":
        # Baseline polypharmacy: chronic ingredients bought in round 1 (before any new start).
        return _query(f"""
            WITH base AS (
              SELECT m.panel, m.dupersid, COUNT(DISTINCT m.ingredient_key) AS n_chronic_ingredients
              FROM {_parquet(s, "meps_purchase")} m
              JOIN {_parquet(s, "ingredient_class")} c USING (ingredient_key)
              WHERE m.purchrd = 1 AND c.is_chronic = 1
              GROUP BY m.panel, m.dupersid)
            SELECT e.*, COALESCE(b.n_chronic_ingredients, 0) AS n_chronic_ingredients,
                   y.n_conditions, r.start_month AS last_fill_round_start_month
            FROM {_parquet(g, "person_drug_episodes")} e
            LEFT JOIN base b USING (panel, dupersid)
            LEFT JOIN {_parquet(s, "meps_person_round")} r
              ON r.panel = e.panel AND r.dupersid = e.dupersid AND r.round = e.last_round
            LEFT JOIN {_parquet(s, "meps_person_year")} y
              ON y.dupersid = e.dupersid AND y.data_year = e.index_data_year
            WHERE e.new_start = 1 AND e.is_chronic = 1 AND e.non_persistent IS NOT NULL""")
    if label == "L2":
        return _query(f"""
            SELECT a.*, y.n_conditions
            FROM {_parquet(g, "person_drug_adherence")} a
            LEFT JOIN {_parquet(s, "meps_person_year")} y
              ON y.dupersid = a.dupersid AND y.data_year = a.panel_start_year""")
    if label == "L3":
        return _query(f"""
            SELECT * FROM {_parquet(g, "person_drug_years")}
            WHERE is_chronic = 1 AND high_oop_share IS NOT NULL AND panel IS NOT NULL""")
    raise ValueError(f"unknown label {label!r}")


def _cat(s: pd.Series, labels: dict[int, str]) -> pd.Series:
    return s.map(labels).fillna("missing").astype(str)


def _flag(s: pd.Series) -> pd.Series:
    return s.fillna(0).astype(int).astype(str)


def prepare(raw: pd.DataFrame, label: str, min_class_persons: int | None = None) -> pd.DataFrame:
    """Derive model features from a raw label frame. Pure pandas, so it is unit-testable.

    Drug classes (Multum L2) with fewer than `min_class_persons` distinct persons are pooled into
    "other" (decision D4) so every reported class has a stable estimate.
    """
    spec = SPECS[label]
    df = raw.copy()
    min_n = config.MIN_PERSONS_PER_CLASS if min_class_persons is None else min_class_persons
    if label == "L1":
        df["age"] = df["age_baseline"]
        oop30, share = df["index_oop_per_30d"], df["index_oop_share"]
        cost30 = df["index_total_paid"] * 30.0 / df["index_days_supply"].where(lambda s: s > 0)
        df["branded"] = _flag(df["index_branded"])
        df["fill_90d"] = (df["index_days_supply"].fillna(0) >= 84).astype(int).astype(str)
        df["days_imputed"] = df["index_days_imputed"].fillna(0)
        for p in ("medicare", "medicaid", "private"):
            df[f"payer_{p}"] = _flag(df[f"index_{p}_paid"])
    elif label == "L2":
        df["age"] = df["age_baseline"]
        oop30, share, cost30 = df["oop_per_30d"], df["oop_share"], df["cost_per_30d"]
        df["branded"] = _flag(df["any_branded"])
        df["mail_order"] = _flag(df["any_mail_order"])
        df["days_imputed"] = df["any_days_imputed"].fillna(0)
        df["panel_end_year"] = df["panel_start_year"] + 1
        for p in ("medicare", "medicaid", "private"):
            df[f"payer_{p}"] = _flag(df[f"any_{p}_paid"])
    else:
        oop30, share = df["oop_per_30d"], df["oop_share"]
        cost30 = df["total_paid"] * 30.0 / df["days_supplied"].where(lambda s: s > 0)
        df["branded"] = _flag(df["any_branded"])
        df["mail_order"] = _flag(df["any_mail_order"])
        df = df.rename(columns={"region": "region_cur"})
        df["region_baseline"], df["povcat_baseline"] = df["region_cur"], df["povcat"]
        df["inscov_baseline"], df["health_baseline"] = df["inscov"], df["self_rated_health"]

    df["log_oop_30d"] = np.log1p(oop30.clip(lower=0))
    df["oop_share"] = share.clip(0, 1)
    df["log_cost_30d"] = np.log1p(cost30.clip(lower=0))
    df["sex"] = _cat(df["sex"], SEX)
    df["race"] = _cat(df["racethx"], RACE)
    df["region"] = _cat(df["region_baseline"], REGION)
    df["income"] = _cat(df["povcat_baseline"], POVCAT)
    df["insurance"] = _cat(df["inscov_baseline"], INSCOV)
    df["health"] = _cat(df["health_baseline"], HEALTH)
    df["route"] = df["route_group"].fillna("unknown").astype(str)
    if "n_chronic_ingredients" in df:
        df["n_chronic_ingredients"] = df["n_chronic_ingredients"].fillna(0)
    df["n_conditions"] = df["n_conditions"].fillna(0)

    # Interpretable drivers for the cross-class comparison.
    df["age_10y"] = df["age"] / 10.0
    df["low_income"] = df["povcat_baseline"].isin([1, 2]).astype(int)
    df["public_only"] = (df["inscov_baseline"] == 2).astype(int)
    df["uninsured"] = (df["inscov_baseline"] == 3).astype(int)
    df["fair_poor_health"] = df["health_baseline"].isin([4, 5]).astype(int)
    df["branded"] = df["branded"].astype(str)

    persons = df.groupby("multum_l2_name", dropna=False)["dupersid"].nunique()
    keep = set(persons[persons >= min_n].index.dropna())
    df["drug_class"] = df["multum_l2_name"].where(df["multum_l2_name"].isin(keep), "other")
    df["drug_class"] = df["drug_class"].fillna("other").astype(str)

    df["is_test"] = df["panel"] >= TEST_PANEL_MIN
    df["touches_2020"] = np.zeros(len(df), dtype=bool)
    for c in spec.year_cols:
        df["touches_2020"] |= df[c] == COVID_YEAR
    df[spec.target] = df[spec.target].astype(int)
    keep_cols = {
        "panel",
        "dupersid",
        "ingredient_key",
        "multum_l2_name",
        spec.target,
        spec.weight,
        "is_test",
        "touches_2020",
        *spec.numeric,
        *spec.categorical,
        *spec.drivers,
    }
    extra = [c for c in ("race", "varstr", "varpsu", "stra9624", "psu9624", "outcome",
                         "start_month",
                         "last_fill_round_start_month", "last_fill_round_end_month",
                         "followup_end_month", "first_round", "last_round",
                         "last_inscope_round", "index_oop_per_30d", "dsr", "index_data_year")
             if c in df]  # fmt: skip
    return df[[c for c in df.columns if c in keep_cols or c in extra]].reset_index(drop=True)


def load(label: str) -> pd.DataFrame:
    """Load and prepare the model frame for one label."""
    return prepare(load_raw(label), label)
