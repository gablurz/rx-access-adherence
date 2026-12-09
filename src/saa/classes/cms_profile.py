"""Drug-class market-access aggregates from CMS Part D (Track B). No MEPS data is read here.

For each ingredient and SPUF quarter (contract years 2019-2024, the MEPS window), among the
formularies that list the ingredient:
  pa / st / ql      share of formularies requiring prior auth / step therapy / quantity limit
  tier              mean lowest tier of the ingredient
  specialty         share of the formulary's plans putting it on the specialty tier
  est_oop_30d       estimated patient cost for a 30-day fill (copay or coinsurance x cost)
  coverage          share of all formularies (or enrollment) that list the ingredient
Enrollment-weighted (CPSC) is primary and unweighted is secondary (decision D6); 2019 Q1-Q3 have no
enrollment, so the weighted metrics start in 2019 Q4. Quarters are averaged with equal weight.

A class value is the mean over its ingredients weighted by their Part D claims in 2019-2024, so it
describes the restrictions patients in that class actually meet. Only ingredients whose class
comes from MEPS itself, a component, or ATC level 4 are used (coarser ATC fallbacks are too
imprecise for class comparisons, PLAN.md section 11).
"""

from __future__ import annotations

import duckdb
import pandas as pd

from saa import config

METRICS = ("pa", "st", "ql", "tier", "specialty", "est_oop_30d", "coverage")
CLASS_SOURCES = ("meps", "component", "atc4")
YEARS = (2019, 2024)


def _p(layer: str, name: str) -> str:
    base = config.GOLD_DIR if layer == "gold" else config.SILVER_DIR
    return f"read_parquet('{(base / f'{name}.parquet').as_posix()}')"


def ingredient_access(restriction: str = "any") -> pd.DataFrame:
    """Ingredient-level metrics (averaged over quarters), both weightings, plus claims.

    restriction="any" (primary in Phase 3b): a formulary restricts the drug if any listed version
    needs PA / ST / QL. "all": only if every version does (the Phase 5 definition).
    """
    if restriction not in ("any", "all"):
        raise ValueError(f"restriction must be 'any' or 'all', not {restriction!r}")
    r = restriction
    sources = ", ".join(f"'{s}'" for s in CLASS_SOURCES)
    sql = f"""
    WITH ic AS (
      SELECT ingredient_key, multum_l2_name, class_source, route_group
      FROM {_p('silver', 'ingredient_class')}),
    pda AS (
      SELECT p.release_quarter, p.ingredient_key, p.enrollment,
             CAST(p.pa_{r} AS DOUBLE) AS pa, CAST(p.st_{r} AS DOUBLE) AS st,
             CAST(p.ql_{r} AS DOUBLE) AS ql, CAST(p.tier_min AS DOUBLE) AS tier,
             p.share_specialty_tier AS specialty, p.est_oop_30d
      FROM {_p('gold', 'plan_drug_access')} p
      WHERE p.contract_year BETWEEN {YEARS[0]} AND {YEARS[1]}),
    tot AS (
      SELECT release_quarter, COUNT(*) AS n_form, SUM(enrollment) AS enr_total
      FROM {_p('gold', 'formulary_quarter')} GROUP BY release_quarter),
    iq AS (
      SELECT release_quarter, ingredient_key, COUNT(*) AS n_listings,
             SUM(enrollment) AS enr_listing,
             {", ".join(f"AVG({m}) AS {m}_u" for m in METRICS[:-1])},
             {", ".join(f"SUM(enrollment * {m}) / NULLIF(SUM(CASE WHEN {m} IS NOT NULL "
                        f"THEN enrollment END), 0) AS {m}_w" for m in METRICS[:-1])}
      FROM pda GROUP BY release_quarter, ingredient_key),
    iqc AS (
      SELECT iq.*, iq.n_listings * 1.0 / t.n_form AS coverage_u,
             iq.enr_listing / NULLIF(t.enr_total, 0) AS coverage_w
      FROM iq JOIN tot t USING (release_quarter)),
    ing AS (
      SELECT ingredient_key, COUNT(*) AS n_quarters, SUM(n_listings) AS n_listings,
             {", ".join(f"AVG({m}_u) AS {m}_u, AVG({m}_w) AS {m}_w" for m in METRICS)}
      FROM iqc GROUP BY ingredient_key),
    cl AS (
      SELECT ingredient_key, SUM(claims) AS claims
      FROM {_p('gold', 'prescriber_drug_volume')}
      WHERE ingredient_key IS NOT NULL AND data_year BETWEEN {YEARS[0]} AND {YEARS[1]}
      GROUP BY ingredient_key)
    SELECT ing.*, ic.multum_l2_name, ic.class_source, ic.route_group,
           COALESCE(cl.claims, 0) AS claims
    FROM ing JOIN ic USING (ingredient_key) LEFT JOIN cl USING (ingredient_key)
    WHERE ic.class_source IN ({sources})"""  # fmt: skip
    con = duckdb.connect()
    try:
        return con.execute(sql).df()
    finally:
        con.close()


def group_access(ing: pd.DataFrame, by: str = "multum_l2_name") -> pd.DataFrame:
    """Claims-weighted group means. Long format: group x metric x weighting."""
    d = ing[ing["claims"] > 0].dropna(subset=[by])
    rows = []
    for grp, g in d.groupby(by):
        for m in METRICS:
            for wt, col in (("enrollment", f"{m}_w"), ("unweighted", f"{m}_u")):
                ok = g[col].notna()
                if not ok.any():
                    continue
                w = g.loc[ok, "claims"]
                rows.append({by: grp, "metric": f"cms_{m}", "weighting": wt,
                             "estimate": float((g.loc[ok, col] * w).sum() / w.sum()),
                             "n_ingredients": int(ok.sum()),
                             "n_unweighted": int(g.loc[ok, "n_listings"].sum()),
                             "claims": float(w.sum())})  # fmt: skip
    return pd.DataFrame(rows)


def wide(long: pd.DataFrame, weighting: str = "enrollment", by: str = "drug_class") -> pd.DataFrame:
    d = long[long["weighting"] == weighting]
    return d.pivot(index=by, columns="metric", values="estimate")
