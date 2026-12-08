"""Access Friction Score (AFS) for every Part D formulary x drug (PLAN.md section 6, Phase 5).

CMS data only (Track B); no MEPS data is read.

Components, per formulary x ingredient x contract year (averaged over the year's SPUF quarters):
  pa, st, ql     prior authorization / step therapy / quantity limit on every listed version
                 of the drug (share of quarters). "Every version" (pa_all), not "any version":
                 a restriction on one niche product (e.g. a branded sprinkle capsule) is one
                 the patient can avoid, and it made generic drugs look restricted
  tier           lowest tier the drug sits on
  cost_share     estimated beneficiary cost per 30 days / drug cost per 30 days
  thin_network   minus log(pharmacies in the plans' networks): fewer pharmacies, more friction

Each component is z-scored against contract year REF_YEAR (so later years are comparable), and
AFS = sum of weights x z. Weights: the first principal component of the REF_YEAR z-scores
(sign set so friction is positive, rescaled to sum to 1), with an equal-weight AFS alongside.

Roll-ups: a geography's AFS for a drug is the enrollment-weighted mean over the formularies its
Part D enrollees hold (CPSC enrollment by plan and county); a class or "all drugs" value is the
claims-weighted mean over ingredients (Part D prescriber claims, REF_YEAR). `barrier` = share of
enrollees whose formulary requires PA or step therapy for the drug.
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
from sklearn.decomposition import PCA

from saa import config

COMPONENTS = ("pa", "st", "ql", "tier", "cost_share", "thin_network")
REF_YEAR = 2024
SPECIALTY_SHARE = 0.5  # specialty drug: on the specialty tier for >= half of enrollees
CLASS_SOURCES = ("meps", "component", "atc4")


def _p(layer: str, name: str) -> str:
    base = config.GOLD_DIR if layer == "gold" else config.SILVER_DIR
    return f"read_parquet('{(base / f'{name}.parquet').as_posix()}')"


def _con() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    (config.DATA_DIR / "tmp").mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory='{(config.DATA_DIR / 'tmp').as_posix()}'")
    return con


def components_sql(years: tuple[int, int]) -> str:
    """Formulary x ingredient x contract year components (one row per combination)."""
    return f"""
      SELECT contract_year AS yr, formulary_id, ingredient_key,
             AVG(pa_all) AS pa, AVG(st_all) AS st, AVG(ql_all) AS ql,
             AVG(GREATEST(pa_all, st_all)) AS barrier,
             AVG(tier_min) AS tier,
             AVG(LEAST(GREATEST(est_oop_30d / NULLIF(drug_cost_per_30d, 0), 0), 1)) AS cost_share,
             -AVG(LN(1 + avg_network_pharmacies)) AS thin_network,
             SUM(enrollment * share_specialty_tier) AS spec_num, SUM(enrollment) AS enr
      FROM {_p('gold', 'plan_drug_access')}
      WHERE contract_year BETWEEN {years[0]} AND {years[1]}
      GROUP BY ALL"""  # fmt: skip


def fit_weights(ref: pd.DataFrame) -> pd.DataFrame:
    """Reference means/SDs and PCA / equal weights from the REF_YEAR rows."""
    x = ref[list(COMPONENTS)].astype(float)
    x = x.fillna(x.mean())
    mu, sd = x.mean(), x.std()
    z = (x - mu) / sd
    pca = PCA(n_components=len(COMPONENTS), random_state=0).fit(z.to_numpy())
    load = pd.Series(pca.components_[0], index=list(COMPONENTS))
    if load.sum() < 0:
        load = -load
    w = load.clip(lower=0)  # a component that loads against friction gets no weight
    return pd.DataFrame({"component": list(COMPONENTS), "mean": mu.to_numpy(),
                         "sd": sd.to_numpy(), "pc1_loading": load.to_numpy(),
                         "weight_pca": (w / w.sum()).to_numpy(),
                         "weight_equal": 1 / len(COMPONENTS),
                         "pc1_explained": float(pca.explained_variance_ratio_[0])})  # fmt: skip


def _afs_expr(w: pd.DataFrame, col: str) -> str:
    terms = [f"{r[col]:.10f} * (COALESCE({r['component']}, {r['mean']:.10f}) - {r['mean']:.10f})"
             f" / {r['sd']:.10f}" for _, r in w.iterrows()]  # fmt: skip
    return " + ".join(terms)


def _weights_sql(geo: str, years: tuple[int, int]) -> str:
    """Formulary x geography x contract year enrollment (CPSC; geo = state_fips or fips)."""
    g = "LEFT(e.fips, 2)" if geo == "state_fips" else "e.fips"
    return f"""
      SELECT rq.yr, pq.formulary_id, {g} AS {geo}, SUM(COALESCE(e.enrollment, 0)) / COUNT(DISTINCT
             e.release_quarter) AS enr
      FROM {_p('silver', 'cpsc_enrollment')} e
      JOIN (SELECT release_quarter, contract_id, plan_id, ANY_VALUE(formulary_id) AS formulary_id
            FROM {_p('silver', 'plan_quarter')} GROUP BY ALL) pq
        USING (release_quarter, contract_id, plan_id)
      JOIN (SELECT DISTINCT release_quarter, contract_year AS yr
            FROM {_p('gold', 'plan_drug_access')}) rq USING (release_quarter)
      WHERE rq.yr BETWEEN {years[0]} AND {years[1]}
      GROUP BY ALL"""  # fmt: skip


def build(years: tuple[int, int] | None = None) -> dict[str, pd.DataFrame]:
    """Compute weights and all roll-ups. Large intermediate tables stay inside DuckDB."""
    con = _con()
    try:
        latest = int(con.execute(f"""SELECT MAX(contract_year) FROM {_p('gold', 'plan_drug_access')}
                                     """).fetchone()[0])  # type: ignore[index]  # fmt: skip
        yrs = years or (2019, latest)
        con.execute(f"CREATE TEMP TABLE comp AS {components_sql(yrs)}")
        ref = con.execute(f"SELECT {', '.join(COMPONENTS)} FROM comp WHERE yr = {REF_YEAR}").df()
        w = fit_weights(ref)
        con.execute(f"""CREATE TEMP TABLE fa AS
            SELECT *, {_afs_expr(w, 'weight_pca')} AS afs, {_afs_expr(w, 'weight_equal')} AS afs_eq
            FROM comp""")  # fmt: skip
        con.execute(f"""CREATE TEMP TABLE ing AS
            SELECT i.ingredient_key, i.ingredient_name,
                   CASE WHEN i.class_source IN ({", ".join(f"'{c}'" for c in CLASS_SOURCES)})
                        THEN i.multum_l2_name END AS drug_class,
                   i.is_chronic, COALESCE(c.claims, 0) AS claims, COALESCE(c.benes, 0) AS benes
            FROM {_p("silver", "ingredient_class")} i
            LEFT JOIN (SELECT ingredient_key, SUM(claims) AS claims,
                              SUM(COALESCE(benes_upper, 5)) AS benes
                       FROM {_p("gold", "prescriber_drug_volume")}
                       WHERE data_year = {REF_YEAR} GROUP BY ALL) c USING (ingredient_key)""")
        # National ingredient x year (enrollment-weighted over listing formularies).
        con.execute("""CREATE TEMP TABLE nat AS
            SELECT yr, ingredient_key, SUM(enr * afs) / SUM(enr) AS afs,
                   SUM(enr * afs_eq) / SUM(enr) AS afs_eq, SUM(enr * barrier) / SUM(enr) AS barrier,
                   SUM(spec_num) / SUM(enr) AS specialty_share, COUNT(*) AS n_formularies
            FROM fa WHERE enr > 0 GROUP BY ALL""")  # fmt: skip
        spec = con.execute(f"""SELECT ingredient_key FROM nat WHERE yr = {REF_YEAR}
                               AND specialty_share >= {SPECIALTY_SHARE}""").df()  # fmt: skip
        con.register("spec", spec)
        ingredient_year = con.execute("""
            SELECT n.*, i.ingredient_name, i.drug_class, i.is_chronic, i.claims, i.benes,
                   n.ingredient_key IN (SELECT ingredient_key FROM spec) AS specialty
            FROM nat n JOIN ing i USING (ingredient_key)""").df()  # fmt: skip
        # State x ingredient for the reference and latest years (early warning, optimizer).
        con.execute(f"CREATE TEMP TABLE ws AS {_weights_sql('state_fips', (REF_YEAR, yrs[1]))}")
        state_ingredient = con.execute(f"""
            SELECT fa.yr, ws.state_fips, fa.ingredient_key,
                   SUM(ws.enr * fa.afs) / SUM(ws.enr) AS afs,
                   SUM(ws.enr * fa.barrier) / SUM(ws.enr) AS barrier, SUM(ws.enr) AS enr_listing
            FROM fa JOIN ws USING (yr, formulary_id)
            WHERE fa.yr IN ({REF_YEAR}, {yrs[1]}) AND ws.enr > 0
              AND CAST(ws.state_fips AS INTEGER) <= 56
            GROUP BY ALL""").df()  # fmt: skip
        # County: enrollment-weighted formulary summaries (all drugs; specialty drugs).
        con.execute(f"CREATE TEMP TABLE wc AS {_weights_sql('fips', (REF_YEAR, yrs[1]))}")
        county = con.execute(f"""
            WITH fsum AS (
              SELECT fa.yr, fa.formulary_id,
                     SUM(i.claims * fa.afs) / NULLIF(SUM(i.claims), 0) AS afs_all,
                     SUM(CASE WHEN s.ingredient_key IS NOT NULL THEN i.claims * fa.afs END)
                       / NULLIF(SUM(CASE WHEN s.ingredient_key IS NOT NULL THEN i.claims END), 0)
                       AS afs_specialty,
                     SUM(CASE WHEN s.ingredient_key IS NOT NULL THEN i.claims * fa.barrier END)
                       / NULLIF(SUM(CASE WHEN s.ingredient_key IS NOT NULL THEN i.claims END), 0)
                       AS barrier_specialty
              FROM fa JOIN ing i USING (ingredient_key)
              LEFT JOIN spec s USING (ingredient_key)
              WHERE fa.yr IN ({REF_YEAR}, {yrs[1]})
              GROUP BY ALL)
            SELECT wc.yr, wc.fips, SUM(wc.enr) AS partd_enrollment, COUNT(*) AS n_formularies,
                   SUM(wc.enr * f.afs_all) / SUM(wc.enr) AS afs_all,
                   SUM(wc.enr * f.afs_specialty) / SUM(wc.enr) AS afs_specialty,
                   SUM(wc.enr * f.barrier_specialty) / SUM(wc.enr) AS barrier_specialty
            FROM wc JOIN fsum f USING (yr, formulary_id)
            WHERE wc.enr > 0 GROUP BY ALL""").df()  # fmt: skip
        svi = con.execute(f"""
            SELECT fips, ANY_VALUE(state) AS state, ANY_VALUE(county_name) AS county_name,
                   ANY_VALUE(svi_overall) AS svi_overall, ANY_VALUE(pct_age65) AS pct_age65,
                   MAX(whole_county_hpsa) AS whole_county_hpsa
            FROM {_p('gold', 'county_access_context')} GROUP BY ALL""").df()  # fmt: skip
    finally:
        con.close()
    county = county.merge(svi, on="fips", how="left")
    return {"weights": w, "ingredient_year": ingredient_year, "state_ingredient": state_ingredient,
            "county": county, "latest_year": pd.DataFrame({"yr": [yrs[1]]})}  # fmt: skip


def class_year(ingredient_year: pd.DataFrame, min_ingredients: int = 1) -> pd.DataFrame:
    """Claims-weighted class AFS by year (REF_YEAR claims as fixed weights)."""
    d = ingredient_year.dropna(subset=["drug_class"])
    d = d[d["claims"] > 0]
    rows = []
    for (cls, yr), g in d.groupby(["drug_class", "yr"]):
        w = g["claims"]
        rows.append({"drug_class": cls, "yr": int(yr),
                     "afs": float(np.average(g["afs"], weights=w)),
                     "afs_eq": float(np.average(g["afs_eq"], weights=w)),
                     "barrier": float(np.average(g["barrier"], weights=w)),
                     "specialty_claims_share": float(w[g["specialty"]].sum() / w.sum()),
                     "n_ingredients": len(g), "claims": float(w.sum()),
                     "n_unweighted": int(w.sum())})  # fmt: skip
    out = pd.DataFrame(rows)
    return out[out["n_ingredients"] >= min_ingredients].reset_index(drop=True)
