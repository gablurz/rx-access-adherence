"""Phase 7: Power BI star-schema exports (powerbi/data, documented in docs/MODEL_SPEC.md).

Every table is an aggregate written through `saa.governance.write_csv` (n_unweighted >= 11, no
person IDs, no NPIs). CMS tables are rebuilt from the Phase 5 outputs in the data directory;
MEPS tables are copies of the gated Phase 3-6 aggregates in docs/figures. The two meet only at
drug class (PLAN.md section 3), and no table holds both MEPS and CMS measures.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from saa import config, governance
from saa.optimize import afs
from saa.optimize import early_warning as ew

log = logging.getLogger(__name__)

PBI_DIR = config.REPO_ROOT / "powerbi" / "data"
FIG_DIR = config.REPO_ROOT / "docs" / "figures"
PRIORITIZE_DIR = config.DATA_DIR / "prioritize"
MIN_N = config.MIN_CELL_SIZE_FOR_EXPORT

STATES = config.STATE_POSTAL

# Gated aggregates from earlier phases, copied as facts under Power BI names.
COPIES: dict[str, str] = {
    "fact_class_year.csv": "p5_afs_class_year.csv",
    "fact_formulary_trend.csv": "p6_formulary_trend.csv",
    "fact_early_warning_state.csv": "p5_early_warning_states.csv",
    "fact_frm_scenarios.csv": "p5_frm_scenarios.csv",
    "fact_frm_allocation.csv": "p5_frm_allocation_by_state.csv",
    "fact_prescriber_flags.csv": "p5_flagged_prescribers_by_specialty.csv",
    "fact_meps_class_profile.csv": "p3b_class_profile_meps.csv",
    "fact_meps_affordability.csv": "p4_affordability_by_group.csv",
    "fact_model_metrics.csv": "p3_metrics.csv",
    "fact_model_subgroups.csv": "p6_fairness_subgroups.csv",
}


def _write(df: pd.DataFrame, name: str) -> pd.DataFrame:
    governance.write_csv(df, PBI_DIR / name)
    log.info("%s: %d rows", name, len(df))
    return df


def _load_afs() -> tuple[pd.DataFrame, pd.DataFrame]:
    iy = pd.read_parquet(PRIORITIZE_DIR / "afs_ingredient_year.parquet")
    si = pd.read_parquet(PRIORITIZE_DIR / "afs_state_ingredient.parquet")
    return iy, si


def dim_ingredient(iy: pd.DataFrame) -> pd.DataFrame:
    """One row per ingredient with a 2024 formulary presence (attributes from REF_YEAR)."""
    ref = iy[iy["yr"] == afs.REF_YEAR]
    d = ref[["ingredient_key", "ingredient_name", "drug_class", "is_chronic", "specialty",
             "n_formularies", "claims", "benes"]].copy()  # fmt: skip
    d["drug_class"] = d["drug_class"].fillna("unclassified")
    d = d.rename(columns={"claims": "claims_2024", "benes": "patients_2024",
                          "specialty": "is_specialty"})  # fmt: skip
    d["n_unweighted"] = d["n_formularies"]
    return d[d["n_unweighted"] >= MIN_N].sort_values("ingredient_name").reset_index(drop=True)


def dim_class(ing: pd.DataFrame) -> pd.DataFrame:
    """Drug classes in the ingredient dimension, with the Phase 3b MEPS archetype if profiled."""
    g = ing.groupby("drug_class").agg(n_ingredients=("ingredient_key", "size"),
                                      claims_2024=("claims_2024", "sum"),
                                      specialty_ingredients=("is_specialty", "sum"),
                                      n_unweighted=("n_unweighted", "sum"))  # fmt: skip
    arche = pd.read_csv(FIG_DIR / "p3b_clusters.csv")[["drug_class", "cluster", "archetype"]]
    g = g.reset_index().merge(arche, on="drug_class", how="left")
    g["meps_profiled"] = g["archetype"].notna()
    # Gate on formulary listings, the unit dim_ingredient is gated on, so every class in
    # dim_ingredient has a dim_class row (a class with no 2024 claims is still a class).
    g = g[[c for c in g.columns if c != "n_unweighted"] + ["n_unweighted"]]
    return g[g["n_unweighted"] >= MIN_N].sort_values("drug_class").reset_index(drop=True)


def dim_state(si: pd.DataFrame) -> pd.DataFrame:
    """States from a fixed FIPS map (the county table lacks Connecticut: SVI uses CT's planning
    regions, CPSC its old counties). Enrollment = formulary listings' enrollment, 2024."""
    enr = (si[si["yr"] == afs.REF_YEAR].groupby("state_fips")["enr_listing"].max()
           .rename("partd_enrollment"))  # fmt: skip
    d = pd.DataFrame({"state_fips": list(STATES), "state": list(STATES.values())})
    d = d.merge(enr.reset_index(), on="state_fips", how="left")
    d["n_unweighted"] = d["partd_enrollment"].fillna(0).round().astype("int64")
    return d[d["n_unweighted"] >= MIN_N].sort_values("state").reset_index(drop=True)


def fact_ingredient_year(iy: pd.DataFrame, keys: set[str]) -> pd.DataFrame:
    d = iy[iy["ingredient_key"].isin(keys)][
        ["yr", "ingredient_key", "afs", "afs_eq", "barrier", "specialty_share", "n_formularies"]
    ].copy()
    d = d.rename(columns={"yr": "contract_year"})
    d["n_unweighted"] = d["n_formularies"]
    d = d[d["n_unweighted"] >= MIN_N]
    return d.sort_values(["contract_year", "ingredient_key"]).reset_index(drop=True)


def fact_state_ingredient(si: pd.DataFrame, keys: set[str]) -> pd.DataFrame:
    """State x ingredient: 2024 volume and barrier in 2024 and the latest contract year (wide)."""
    latest = int(si["yr"].max())
    chg = ew.friction_change(si, latest)
    vol = ew.state_drug_volume()
    enr = si.pivot_table(index=["state_fips", "ingredient_key"], columns="yr",
                         values="enr_listing")  # fmt: skip
    enr.columns = [f"enr_listing_{y}" for y in enr.columns]
    d = chg.merge(vol, on=["state_fips", "ingredient_key"], how="inner")
    d = d.merge(enr.reset_index(), on=["state_fips", "ingredient_key"], how="left")
    d = d[d["ingredient_key"].isin(keys)]
    d["newly_facing"] = d["patients"] * d["d_barrier"].clip(lower=0)
    d["no_longer_facing"] = d["patients"] * (-d["d_barrier"]).clip(lower=0)
    d = d.rename(columns={"barrier_ref": "barrier_2024", "barrier_latest": f"barrier_{latest}",
                          "afs_ref": "afs_2024", "afs_latest": f"afs_{latest}",
                          "claims": "claims_2024", "patients": "patients_2024",
                          "prescribers": "prescribers_2024"})  # fmt: skip
    d["n_unweighted"] = d["claims_2024"].round().astype("int64")
    d = d.drop(columns=["d_barrier", "d_afs"])
    return d[d["n_unweighted"] >= MIN_N].reset_index(drop=True)


def run() -> dict[str, pd.DataFrame]:
    iy, si = _load_afs()
    out: dict[str, pd.DataFrame] = {}
    out["dim_ingredient"] = _write(dim_ingredient(iy), "dim_ingredient.csv")
    keys = set(out["dim_ingredient"]["ingredient_key"])
    out["dim_class"] = _write(dim_class(out["dim_ingredient"]), "dim_class.csv")
    out["dim_state"] = _write(dim_state(si), "dim_state.csv")
    out["fact_ingredient_year"] = _write(fact_ingredient_year(iy, keys),
                                         "fact_ingredient_year.csv")  # fmt: skip
    out["fact_state_ingredient"] = _write(fact_state_ingredient(si, keys),
                                          "fact_state_ingredient.csv")  # fmt: skip
    for name, src in COPIES.items():
        df = pd.read_csv(FIG_DIR / src, dtype={"state_fips": str})
        if "state_fips" in df and "state" in df:
            df["state"] = df["state_fips"].map(STATES).fillna(df["state"])
        if "drug_class" in df:  # keep the star schema's class keys consistent (MODEL_SPEC.md)
            df = df[df["drug_class"].isin(out["dim_class"]["drug_class"])]
        out[name.removesuffix(".csv")] = _write(df, name)
    return out


def sizes() -> dict[str, float]:
    """MB per exported file (for the README / MODEL_SPEC)."""
    return {p.name: p.stat().st_size / 1e6 for p in sorted(Path(PBI_DIR).glob("*.csv"))}
