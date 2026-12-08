"""Survey-weighted drug-class profiles from MEPS (Track A). Output is class-level only.

Reads MEPS gold tables and the MEPS pooled-variance file, nothing from Track B. The result is
joined to CMS class aggregates only after aggregation (PLAN.md section 3).

Populations: "all" payers, and "medicare" (covered by Medicare, the primary population for any
comparison with Part D formulary data, PLAN.md section 9). Periods: "2019-2024" and "excl. 2020"
(decision D1).
"""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from lifelines import KaplanMeierFitter

from saa import config
from saa.classes import survey
from saa.features import frames
from saa.models import survival

POPULATIONS = ("all", "medicare")
PERIODS = ("2019-2024", "excl. 2020")
STRATA, PSU = "stra9624", "psu9624"


@dataclass(frozen=True)
class Metric:
    name: str
    source: str  # episodes | adherence | years
    label: str


METRICS: tuple[Metric, ...] = (
    Metric("persistence", "episodes", "Persistence: refilled after the start round (new starts)"),
    Metric("switched_within", "episodes", "Share of new starts that switched within class"),
    Metric("switched_across", "episodes", "Share that switched to another class, same condition"),
    Metric("discontinued", "episodes", "True discontinuation: stopped without a switch"),
    Metric("switch_share", "episodes", "Within-class switches as a share of non-persistence"),
    Metric("low_adherence", "adherence", "Low adherence (DSR < 0.8), continuing users"),
    Metric("dsr", "adherence", "Mean days-supplied ratio, continuing users"),
    Metric("oop_per_fill", "years", "OOP per fill ($, nominal)"),
    Metric("oop_per_30d", "years", "OOP per 30 days supplied ($, nominal)"),
    Metric("oop_share", "years", "Patient share of drug cost"),
    Metric("high_oop_share", "years", "Person-years paying >= 50% of cost"),
    Metric("brand_share", "years", "Person-years with any branded fill"),
    Metric("mail_order", "years", "Person-years with any mail-order fill"),
    Metric("payer_medicare", "years", "Share covered by Medicare"),
    Metric("payer_medicaid", "years", "Share covered by Medicaid"),
    Metric("payer_private", "years", "Share with any private insurance"),
    Metric("payer_uninsured", "years", "Share uninsured all year"),
)  # fmt: skip
WEIGHTS = {"episodes": "longwt", "adherence": "longwt", "years": "perwt"}


def _parquet(name: str, layer: str = "gold") -> str:
    base = config.GOLD_DIR if layer == "gold" else config.SILVER_DIR
    return f"read_parquet('{(base / f'{name}.parquet').as_posix()}')"


def load() -> dict[str, pd.DataFrame]:
    """The three MEPS person-level inputs, with derived 0/1 metric columns."""
    ep = frames.load_raw("L1")
    ep["persistence"] = 1 - ep["non_persistent"]
    for o in ("switched_within", "switched_across", "discontinued"):
        key = {"switched_within": "switched_within_class",
               "switched_across": "switched_across_class"}.get(o, o)  # fmt: skip
        ep[o] = (ep["outcome"] == key).astype(float)
    ep["switch_share"] = np.where(ep["non_persistent"] == 1,
                                  (ep["outcome"] == "switched_within_class").astype(float),
                                  np.nan)  # fmt: skip
    ep["medicare_flag"] = ep["medicare_baseline"]
    ep["is_2020"] = ep["index_data_year"] == 2020

    ad = frames.load_raw("L2")
    ad["medicare_flag"] = ad["medicare_baseline"]
    ad["is_2020"] = ad["panel_start_year"].isin([2019, 2020])  # windows that cover 2020

    pooled = config.BRONZE_DIR / "meps" / "pooled" / "HC-036.parquet"
    con = duckdb.connect()
    try:
        yr = con.execute(f"""
            SELECT y.*, po.STRA9624 AS stra9624, po.PSU9624 AS psu9624
            FROM {_parquet('person_drug_years')} y
            LEFT JOIN read_parquet('{pooled.as_posix()}') po
              ON po.DUPERSID = y.dupersid AND CAST(po.PANEL AS INTEGER) = y.panel
            WHERE y.is_chronic = 1""").df()  # fmt: skip
    finally:
        con.close()
    yr["oop_per_fill"] = yr["oop"] / yr["n_fills"]
    yr["brand_share"] = yr["any_branded"].astype(float)
    yr["mail_order"] = yr["any_mail_order"].astype(float)
    yr["payer_medicare"] = (yr["medicare"] == 1).astype(float)
    yr["payer_medicaid"] = (yr["medicaid"] == 1).astype(float)
    yr["payer_private"] = (yr["inscov"] == 1).astype(float)
    yr["payer_uninsured"] = (yr["inscov"] == 3).astype(float)
    yr["medicare_flag"] = yr["medicare"]
    yr["is_2020"] = yr["data_year"] == 2020
    return {"episodes": ep, "adherence": ad, "years": yr}


def profile_classes(data: dict[str, pd.DataFrame]) -> list[str]:
    """Classes reported on their own: >= MIN_PERSONS_PER_CLASS chronic users (decision D4)."""
    persons = data["years"].groupby("multum_l2_name")["dupersid"].nunique()
    return sorted(persons[persons >= config.MIN_PERSONS_PER_CLASS].index)


def _subset(df: pd.DataFrame, population: str, period: str) -> pd.DataFrame:
    keep = np.ones(len(df), dtype=bool)
    if population == "medicare":
        keep &= df["medicare_flag"].fillna(0).to_numpy() == 1
    if period == "excl. 2020":
        keep &= ~df["is_2020"].to_numpy()
    return df[keep]


def km_median(episodes: pd.DataFrame, by: str = "multum_l2_name") -> pd.DataFrame:
    """Weighted KM median months to last fill (survey point estimate; no design SE)."""
    sf = survival.survival_frame(episodes.assign(branded=episodes["index_branded"]))
    rows = []
    for grp, g in sf.groupby(by):
        km = KaplanMeierFitter().fit(g["t_mid"], g["stopped"], weights=g["longwt"].clip(lower=1e-9))
        med = float(km.median_survival_time_)
        rows.append({by: grp, "estimate": med if np.isfinite(med) else np.nan,
                     "n_unweighted": len(g), "n_persons": g["dupersid"].nunique()})  # fmt: skip
    out = pd.DataFrame(rows)
    out["se"], out["rse"] = np.nan, np.nan
    out["reliable"] = out["n_unweighted"] >= survey.MIN_N_RELIABLE
    return out


def profile(data: dict[str, pd.DataFrame], classes: list[str]) -> pd.DataFrame:
    """Long table: population x period x class x metric, with SE and the reliability flag."""
    import warnings

    parts = []
    for pop in POPULATIONS:
        for period in PERIODS:
            for m in METRICS:
                df = _subset(data[m.source], pop, period)
                df = df[df["multum_l2_name"].isin(classes)]
                est = survey.domain_means(df, m.name, WEIGHTS[m.source], STRATA, PSU,
                                          "multum_l2_name")  # fmt: skip
                parts.append(est.assign(population=pop, period=period, metric=m.name))
            ep = _subset(data["episodes"], pop, period)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                med = km_median(ep[ep["multum_l2_name"].isin(classes)])
            parts.append(med.assign(population=pop, period=period, metric="median_months_on_drug"))
    out = pd.concat(parts, ignore_index=True).rename(columns={"multum_l2_name": "drug_class"})
    return out[["population", "period", "drug_class", "metric", "estimate", "se", "rse",
                "n_unweighted", "n_persons", "reliable"]]  # fmt: skip


def switching_by_condition(data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Episode outcome shares by the condition linked to the index drug (all payers, all years)."""
    ep = data["episodes"].dropna(subset=["index_ccsr"])
    parts = [survey.domain_means(ep, m, "longwt", STRATA, PSU, "index_ccsr").assign(metric=m)
             for m in ("persistence", "switched_within", "switched_across", "discontinued",
                       "switch_share")]  # fmt: skip
    out = pd.concat(parts, ignore_index=True)
    names = pd.read_csv(config.REPO_ROOT / "src" / "saa" / "reference" / "ccsr_names.csv",
                        comment="#")  # fmt: skip
    out = out.merge(names.rename(columns={"ccsr": "index_ccsr", "name": "condition"}),
                    on="index_ccsr", how="left")  # fmt: skip
    return out.rename(columns={"index_ccsr": "ccsr"})


def wide(
    long: pd.DataFrame, population: str, period: str = "2019-2024", publish: bool = False
) -> pd.DataFrame:
    """Class x metric matrix.

    Analysis inputs need >= 100 unweighted observations (`publish=False`). Published tables also
    apply AHRQ's RSE <= 30% rule (`publish=True`), which blanks small proportions such as brand
    share in generic-only classes: valid as an analysis input, too imprecise to print on its own.
    """
    d = long.query("population == @population and period == @period")
    ok = d["reliable"] if publish else d["n_unweighted"] >= survey.MIN_N_RELIABLE
    d = d.assign(estimate=d["estimate"].where(ok))
    return d.pivot(index="drug_class", columns="metric", values="estimate")
