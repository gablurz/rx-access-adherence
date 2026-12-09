"""Does adding prior authorization change how much a drug is prescribed? (PLAN.md section 6)

Track B only: CMS Part D formularies, plan enrollment and prescriber claims. No MEPS data is read.

Panel: ingredient x state x year, 2019-2024.
  exposure  pa_share / st_share: of the Part D enrollees in the state whose formulary lists the
            ingredient, the share whose formulary requires prior auth / step therapy. Formulary
            weights are CPSC enrollment in the state (decision D6); contract year 2019 predates the
            first CPSC file, so its plans borrow their February 2020 enrollment.
  outcomes  log claims, log prescribers, log claims per prescriber (Part D prescriber file).
            Only prescriber-drug rows with >= 11 claims are published, so these count claims from
            prescribers above that line. State enrollment is absorbed by state x year effects, so
            log claims is equivalent to log claims per enrollee.

Two designs:
  1. Two-way fixed effects: ingredient x state, state x year and class x year effects, so the
     estimate comes from within-drug changes in restriction over time, beyond the drug class's
     national trend. SEs clustered by ingredient (restrictions change mostly at that level).
  2. Stacked event study around ingredients whose national PA share rises (or falls) by >= 15
     points in one year, against "clean" ingredients whose PA share never moves > 5 points.
     Leads show whether claims were already changing before the PA change (reverse causality:
     plans add PA to drugs whose use is surging).
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from saa import config
from saa.causal.fe import feols

YEARS = (2019, 2024)
EVENT_JUMP = 0.15
CLEAN_MAX = 0.05
WINDOW = (-3, 3)
GLP1 = ("semaglutide", "liraglutide", "dulaglutide", "exenatide", "tirzepatide", "lixisenatide",
        "albiglutide")  # fmt: skip
OUTCOMES = {"log_claims": "claims", "log_prescribers": "prescribers",
            "log_claims_per_prescriber": "claims per prescriber"}  # fmt: skip


def _p(layer: str, name: str) -> str:
    base = config.GOLD_DIR if layer == "gold" else config.SILVER_DIR
    return f"read_parquet('{(base / f'{name}.parquet').as_posix()}')"


def build_panel() -> pd.DataFrame:
    """Ingredient x state x year exposures and outcomes (one DuckDB query)."""
    y0, y1 = YEARS
    sql = f"""
    WITH rq AS (
      SELECT DISTINCT release_quarter, contract_year AS yr FROM {_p('gold', 'plan_drug_access')}),
    fy AS (  -- formulary x ingredient x contract year
      SELECT contract_year AS yr, formulary_id, ingredient_key,
             AVG(pa_any) AS pa, AVG(st_any) AS st, AVG(ql_any) AS ql, AVG(tier_min) AS tier,
             AVG(pa_all) AS pa_a, AVG(st_all) AS st_a, AVG(ql_all) AS ql_a
      FROM {_p('gold', 'plan_drug_access')}
      WHERE contract_year BETWEEN {y0} AND {y1}
      GROUP BY ALL),
    pq AS (
      SELECT release_quarter, contract_id, plan_id, ANY_VALUE(formulary_id) AS formulary_id
      FROM {_p('silver', 'plan_quarter')} GROUP BY ALL),
    cpsc AS (SELECT * FROM {_p('silver', 'cpsc_enrollment')}),
    first_rq AS (SELECT MIN(release_quarter) AS rq0 FROM cpsc),
    enr_src AS (  -- release quarters before the first CPSC file borrow its enrollment by plan
      SELECT r.release_quarter, COALESCE(
               (SELECT MAX(release_quarter) FROM cpsc c
                WHERE c.release_quarter = r.release_quarter),
               (SELECT rq0 FROM first_rq)) AS cpsc_rq
      FROM rq r),
    fsq AS (  -- formulary x state x release quarter enrollment
      SELECT s.release_quarter, pq.formulary_id, LEFT(e.fips, 2) AS state_fips,
             SUM(COALESCE(e.enrollment, 0)) AS enr
      FROM enr_src s
      JOIN cpsc e ON e.release_quarter = s.cpsc_rq
      JOIN pq ON pq.release_quarter = s.release_quarter AND pq.contract_id = e.contract_id
             AND pq.plan_id = e.plan_id
      GROUP BY ALL),
    fs AS (
      SELECT rq.yr, formulary_id, state_fips, AVG(enr) AS enr
      FROM fsq JOIN rq USING (release_quarter)
      WHERE rq.yr BETWEEN {y0} AND {y1} GROUP BY ALL),
    st_tot AS (SELECT yr, state_fips, SUM(enr) AS enr_total FROM fs GROUP BY ALL),
    expo AS (
      SELECT fy.yr, fy.ingredient_key, fs.state_fips,
             SUM(fs.enr) AS enr_listing,
             SUM(fs.enr * fy.pa) / NULLIF(SUM(fs.enr), 0) AS pa_share,
             SUM(fs.enr * fy.st) / NULLIF(SUM(fs.enr), 0) AS st_share,
             SUM(fs.enr * fy.ql) / NULLIF(SUM(fs.enr), 0) AS ql_share,
             SUM(fs.enr * fy.tier) / NULLIF(SUM(fs.enr), 0) AS mean_tier,
             SUM(fs.enr * fy.pa_a) / NULLIF(SUM(fs.enr), 0) AS pa_share_all,
             SUM(fs.enr * fy.st_a) / NULLIF(SUM(fs.enr), 0) AS st_share_all,
             SUM(fs.enr * fy.ql_a) / NULLIF(SUM(fs.enr), 0) AS ql_share_all
      FROM fy JOIN fs USING (yr, formulary_id)
      GROUP BY ALL),
    rx AS (
      SELECT data_year AS yr, ingredient_key, state_fips,
             SUM(claims) AS claims, COUNT(DISTINCT npi) AS prescribers
      FROM {_p('gold', 'prescriber_drug_volume')}
      WHERE data_year BETWEEN {y0} AND {y1} AND ingredient_key IS NOT NULL
      GROUP BY ALL),
    ic AS (
      SELECT ingredient_key,  -- coarse ATC fallbacks are too imprecise for class labels
             ANY_VALUE(CASE WHEN class_source IN ('meps', 'component', 'atc4')
                            THEN multum_l2_name END) AS drug_class,
             ANY_VALUE(is_chronic) AS is_chronic, ANY_VALUE(route_group) AS route_group
      FROM {_p('silver', 'ingredient_class')} GROUP BY ALL),
    nm AS (
      SELECT ingredient_key, ANY_VALUE(ingredient_name) AS ingredient_name
      FROM {_p('gold', 'plan_drug_access')} GROUP BY ALL)
    SELECT expo.*, st_tot.enr_total, expo.enr_listing / st_tot.enr_total AS coverage,
           rx.claims, rx.prescribers, c.cost_per_30d, ic.drug_class, ic.is_chronic,
           ic.route_group, nm.ingredient_name
    FROM expo
    JOIN st_tot USING (yr, state_fips)
    JOIN rx USING (yr, ingredient_key, state_fips)
    LEFT JOIN {_p('silver', 'ingredient_cost_30d')} c
      ON c.ingredient_key = expo.ingredient_key AND c.data_year = expo.yr
    LEFT JOIN ic USING (ingredient_key)
    LEFT JOIN nm USING (ingredient_key)
    WHERE CAST(expo.state_fips AS INTEGER) <= 56"""  # fmt: skip
    con = duckdb.connect()
    try:
        con.execute(f"SET temp_directory='{(config.DATA_DIR / 'tmp').as_posix()}'")
        d = con.execute(sql).df()
    finally:
        con.close()
    return _finish(d)


def _finish(d: pd.DataFrame) -> pd.DataFrame:
    """Balanced panel of ingredient-states observed in every year, plus derived columns."""
    n_years = YEARS[1] - YEARS[0] + 1
    d = d[(d["claims"] > 0) & d["pa_share"].notna()].copy()
    d["cell"] = d["ingredient_key"] + "|" + d["state_fips"]
    d = d[d.groupby("cell")["yr"].transform("nunique") == n_years].reset_index(drop=True)
    d["log_claims"] = np.log(d["claims"])
    d["log_prescribers"] = np.log(d["prescribers"])
    d["log_claims_per_prescriber"] = d["log_claims"] - d["log_prescribers"]
    d["log_cost_30d"] = np.log1p(d["cost_per_30d"])
    d["drug_class"] = d["drug_class"].fillna("unclassified")
    d["class_year"] = d["drug_class"] + "|" + d["yr"].astype(str)
    d["state_year"] = d["state_fips"] + "|" + d["yr"].astype(str)
    name = d["ingredient_name"].fillna("").str.lower()
    d["glp1"] = name.str.contains("|".join(GLP1))
    return d


# ----------------------------------------------------------------------------- TWFE
ALL_VERSIONS = "PA / ST / QL on every version (pa_all)"
CONTROLS = ["ql_share", "mean_tier", "coverage", "log_cost_30d"]


def twfe(panel: pd.DataFrame) -> pd.DataFrame:
    """Main TWFE estimates and the pre-specified variants, for every outcome."""
    base = panel.dropna(subset=CONTROLS)
    variants = {
        "primary": base,
        "chronic ingredients only": base[base["is_chronic"] == 1],
        "excluding GLP-1 agonists": base[~base["glp1"]],
        "excluding 2020 (D1)": base[base["yr"] != 2020],
        "no class x year effects": base,
        "claims-weighted (2019 claims)": base,
        # Phase 5 definition: restricted only when every listed version of the drug is, so a
        # niche product under PA doesn't mark a common generic as restricted.
        ALL_VERSIONS: base.assign(
            pa_share=base["pa_share_all"],
            st_share=base["st_share_all"],
            ql_share=base["ql_share_all"],
        ),
    }
    w2019 = base[base["yr"] == YEARS[0]].set_index("cell")["claims"]
    rows = []
    for name, d in variants.items():
        fe = ["cell", "state_year"] + ([] if name == "no class x year effects" else ["class_year"])
        wcol = None
        if name.startswith("claims-weighted"):
            d = d.assign(w=d["cell"].map(w2019))
            wcol = "w"
        for y in OUTCOMES:
            r = feols(d, y, ["pa_share", "st_share", *CONTROLS], fe, "ingredient_key", wcol)
            t = r.table()
            t = t[t["term"].isin(["pa_share", "st_share"])].assign(outcome=y, variant=name)
            t["n_ingredients"] = d["ingredient_key"].nunique()
            rows.append(t)
    out = pd.concat(rows, ignore_index=True)
    # Effect of +10 percentage points of enrollees facing the restriction, in % change.
    for c in ("coef", "ci_lo", "ci_hi"):
        out[f"pct_per_10pp_{c}"] = (np.exp(out[c] * 0.10) - 1) * 100
    out["n_unweighted"] = out["n_obs"]
    return out


# ----------------------------------------------------------------------------- event study
def national_pa(panel: pd.DataFrame, col: str = "pa_share") -> pd.DataFrame:
    """Ingredient x year PA share across all states (enrollment-weighted)."""
    p = panel.assign(wpa=panel[col] * panel["enr_listing"])
    g = p.groupby(["ingredient_key", "yr"])[["wpa", "enr_listing"]].sum()
    return (g["wpa"] / g["enr_listing"]).rename("pa_nat").unstack("yr")


def events(panel: pd.DataFrame, direction: str = "gain",
           col: str = "pa_share") -> tuple[pd.DataFrame, list[str]]:  # fmt: skip
    """Ingredients with one clear national PA jump, and clean never-changing controls."""
    nat = national_pa(panel, col)
    diff = nat.diff(axis=1).iloc[:, 1:]
    big = diff.abs() >= EVENT_JUMP
    sign = 1 if direction == "gain" else -1
    one = big.sum(axis=1) == 1
    hit = (diff * sign >= EVENT_JUMP) & big
    ev = hit[one & hit.any(axis=1)].idxmax(axis=1).rename("event_year").reset_index()
    ev["pa_before"] = [nat.loc[i, y - 1] for i, y in zip(ev["ingredient_key"], ev["event_year"],
                                                          strict=True)]  # fmt: skip
    ev["pa_after"] = [nat.loc[i, y] for i, y in zip(ev["ingredient_key"], ev["event_year"],
                                                     strict=True)]  # fmt: skip
    clean = diff.index[diff.abs().max(axis=1) < CLEAN_MAX].tolist()
    names = panel.drop_duplicates("ingredient_key").set_index("ingredient_key")
    ev = ev.join(names[["ingredient_name", "drug_class", "glp1"]], on="ingredient_key")
    return ev, clean


def event_study(panel: pd.DataFrame, ev: pd.DataFrame, clean: list[str],
                outcome: str = "log_claims") -> pd.DataFrame:  # fmt: skip
    """Stacked event study: one stack per event year, clean controls in every stack."""
    lo, hi = WINDOW
    stacks = []
    for g, e in ev.groupby("event_year"):
        ids = set(e["ingredient_key"]) | set(clean)
        s = panel[panel["ingredient_key"].isin(ids) & panel["yr"].between(g + lo, g + hi)].copy()
        s["treated"] = s["ingredient_key"].isin(set(e["ingredient_key"]))
        s["rel"] = s["yr"] - g
        s["stack"] = str(g)
        stacks.append(s)
    d = pd.concat(stacks, ignore_index=True)
    rels = [r for r in range(lo, hi + 1) if r != -1]
    for r in rels:
        d[f"rel_{r}"] = (d["treated"] & (d["rel"] == r)).astype(float)
    d["cell_stack"] = d["cell"] + "|" + d["stack"]
    d["state_year_stack"] = d["state_year"] + "|" + d["stack"]
    xs = [f"rel_{r}" for r in rels if d[f"rel_{r}"].sum() > 0]
    res = feols(d, outcome, xs, ["cell_stack", "state_year_stack"], "ingredient_key").table()
    res["rel"] = res["term"].str.removeprefix("rel_").astype(int)
    counts = d[d["treated"]].groupby("rel")["ingredient_key"].nunique()
    res["n_event_ingredients"] = res["rel"].map(counts).fillna(0).astype(int)
    ref = pd.DataFrame([{"term": "rel_-1", "coef": 0.0, "se": 0.0, "ci_lo": 0.0, "ci_hi": 0.0,
                         "p": np.nan, "n_obs": res["n_obs"].iloc[0],
                         "n_clusters": res["n_clusters"].iloc[0], "rel": -1,
                         "n_event_ingredients": int(counts.get(-1, 0))}])  # fmt: skip
    res = pd.concat([res, ref], ignore_index=True).sort_values("rel").reset_index(drop=True)
    pre = res[res["rel"] < -1]
    res["pretrend_joint_note"] = (f"{(pre['p'] < 0.05).sum()} of {len(pre)} lead coefficients "
                                  "have p < 0.05")  # fmt: skip
    res["outcome"] = outcome
    res["n_unweighted"] = res["n_obs"]
    return res
