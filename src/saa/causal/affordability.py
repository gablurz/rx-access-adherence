"""Effect of out-of-pocket cost on persistence: double machine learning (PLAN.md section 6).

MEPS only (L1 chronic new starts); no Track B data is read.

  outcome    non_persistent (no refill after the start round)
  treatment  log(1 + OOP per 30 days) at the index fill
  controls   age, sex, income, insurance, health, conditions, baseline polypharmacy, region, year,
             drug class, route, brand, drug cost per 30 days, 90-day fill, payer flags, follow-up
             rounds, imputed days supply

Partially linear model Y = theta(X) * T + g(X, W) + e, fit by cross-fitting (5 folds grouped by
person) with LightGBM nuisance models. Holding drug cost fixed, the remaining variation in OOP comes
mostly from benefit design (copay vs coinsurance, deductible phase, payer), which is the variation
copay support changes. The estimate is causal only if no unmeasured factor drives both OOP and
persistence once these controls are held fixed: the sensitivity section bounds how strong such a
factor would have to be.

Heterogeneity: group effects by class, insurance, income and age (residual-on-residual within the
group, person-clustered SEs) and a causal forest (EconML CausalForestDML) for individual effects.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import GroupKFold
from statsmodels.stats.multitest import multipletests

from saa.features import frames

SEED = 42
N_FOLDS = 5
Y, T = "non_persistent", "log_oop_30d"
NUMERIC = ["age", "n_conditions", "n_chronic_ingredients", "log_cost_30d", "rounds_followed",
           "days_imputed", "index_data_year"]  # fmt: skip
CATEGORICAL = ["sex", "region", "income", "insurance", "health", "drug_class", "route", "branded",
               "fill_90d", "payer_medicare", "payer_medicaid", "payer_private"]  # fmt: skip
CAP = 10.0  # copay-support scenario: OOP capped at $10 per 30 days
AGE_BANDS = [(0, 45, "<45"), (45, 65, "45-64"), (65, 200, "65+")]
# Observed covariate groups used to benchmark the omitted-variable bounds.
BENCHMARKS = {
    "income, insurance and payer": ["income", "insurance", "payer_medicare", "payer_medicaid",
                                     "payer_private"],
    "health, conditions and polypharmacy": ["health", "n_conditions", "n_chronic_ingredients"],
    "drug cost and brand": ["log_cost_30d", "branded"],
}  # fmt: skip


def load() -> pd.DataFrame:
    d = frames.load("L1")
    d = d.dropna(subset=[Y, T, "log_cost_30d"]).reset_index(drop=True)
    d["oop_30d"] = np.expm1(d[T])
    d["age_band"] = pd.cut(d["age"], [b[0] for b in AGE_BANDS] + [200], right=False,
                           labels=[b[2] for b in AGE_BANDS]).astype(str)  # fmt: skip
    return d


def _matrix(d: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    x = d[cols].copy()
    for c in cols:
        if c in CATEGORICAL:
            x[c] = x[c].astype("category")
    return x


def _lgb(kind: str) -> Any:
    params: dict[str, Any] = {
        "n_estimators": 300,
        "learning_rate": 0.03,
        "num_leaves": 15,
        "min_child_samples": 40,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.8,
        "reg_lambda": 1.0,
        "random_state": SEED,
        "verbose": -1,
        "deterministic": True,
        "force_row_wise": True,
    }
    return lgb.LGBMClassifier(**params) if kind == "clf" else lgb.LGBMRegressor(**params)


@dataclass
class Residuals:
    y_res: np.ndarray
    t_res: np.ndarray
    t_hat: np.ndarray
    groups: np.ndarray


def residualize(d: pd.DataFrame, y: str = Y, t: str = T, controls: list[str] | None = None,
                binary_y: bool = True) -> Residuals:  # fmt: skip
    """Cross-fitted residuals of outcome and treatment on the controls (folds grouped by person)."""
    cols = controls if controls is not None else NUMERIC + CATEGORICAL
    x = _matrix(d, cols)
    yv, tv = d[y].to_numpy(dtype=float), d[t].to_numpy(dtype=float)
    groups = pd.factorize(d["dupersid"])[0]
    y_hat, t_hat = np.zeros(len(d)), np.zeros(len(d))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for tr, te in GroupKFold(N_FOLDS).split(x, groups=groups):
            if binary_y:
                my = _lgb("clf").fit(x.iloc[tr], yv[tr].astype(int))
                y_hat[te] = my.predict_proba(x.iloc[te])[:, 1]
            else:
                y_hat[te] = _lgb("reg").fit(x.iloc[tr], yv[tr]).predict(x.iloc[te])
            t_hat[te] = _lgb("reg").fit(x.iloc[tr], tv[tr]).predict(x.iloc[te])
    return Residuals(yv - y_hat, tv - t_hat, t_hat, groups)


def final_stage(r: Residuals, mask: np.ndarray | None = None,
                weights: np.ndarray | None = None) -> dict[str, float]:  # fmt: skip
    """theta = sum(w t_res y_res) / sum(w t_res^2), person-clustered sandwich SE."""
    m = np.ones(len(r.y_res), dtype=bool) if mask is None else mask
    w = np.ones(m.sum()) if weights is None else weights[m]
    yr, tr, g = r.y_res[m], r.t_res[m], r.groups[m]
    denom = np.sum(w * tr * tr)
    theta = float(np.sum(w * tr * yr) / denom)
    eps = yr - theta * tr
    score = pd.Series(w * tr * eps).groupby(g).sum().to_numpy()
    n_cl = len(score)
    se = float(np.sqrt(np.sum(score**2) * n_cl / (n_cl - 1)) / denom)
    return {"theta": theta, "se": se, "ci_lo": theta - 1.96 * se, "ci_hi": theta + 1.96 * se,
            "p": float(2 * stats.norm.sf(abs(theta / se))), "n_episodes": int(m.sum()),
            "n_unweighted": int(len(np.unique(g)))}  # fmt: skip


def per_10(d: pd.DataFrame, mask: np.ndarray | None = None) -> float:
    """Mean change in log(1 + OOP/30d) when OOP rises by $10: converts theta to 'per +$10'."""
    oop = d["oop_30d"].to_numpy() if mask is None else d.loc[mask, "oop_30d"].to_numpy()
    return float(np.mean(np.log1p(oop + 10) - np.log1p(oop)))


def to_pp(res: dict[str, float], scale: float) -> dict[str, float]:
    """Persistence points lost per +$10 OOP/30d (positive = lower persistence)."""
    return {"pp_per_10": res["theta"] * scale * 100, "pp_ci_lo": res["ci_lo"] * scale * 100,
            "pp_ci_hi": res["ci_hi"] * scale * 100}  # fmt: skip


# ----------------------------------------------------------------------------- heterogeneity
def group_effects(d: pd.DataFrame, r: Residuals) -> pd.DataFrame:
    """theta within each class / insurance / income / age group, with the copay-cap scenario."""
    capped = np.log1p(np.minimum(d["oop_30d"], CAP)) - d[T]  # <= 0: change in T under the cap
    rows = []
    for dim in ("drug_class", "insurance", "income", "age_band"):
        for level, idx in d.groupby(dim).groups.items():
            mask = d.index.isin(idx)
            if str(level) in ("other", "missing") or d.loc[mask, "dupersid"].nunique() < 200:
                continue
            res = final_stage(r, mask)
            dt = float(capped[mask].mean())
            gain = [-res[k] * dt * 1000 for k in ("theta", "ci_lo", "ci_hi")]
            rows.append({"dimension": dim, "group": str(level), **res,
                         **to_pp(res, per_10(d, mask)),
                         "median_oop_30d": float(d.loc[mask, "oop_30d"].median()),
                         "share_above_cap": float((d.loc[mask, "oop_30d"] > CAP).mean()),
                         "cap_retained_per_1000": gain[0],
                         "cap_retained_lo": min(gain[1], gain[2]),
                         "cap_retained_hi": max(gain[1], gain[2])})  # fmt: skip
    out = pd.DataFrame(rows)
    out["q_bh"] = np.nan
    for _, g in out.groupby("dimension"):
        out.loc[g.index, "q_bh"] = multipletests(g["p"], method="fdr_bh")[1]
    return out


def equality_test(groups: pd.DataFrame, dimension: str = "drug_class") -> dict[str, float]:
    """Wald test that theta is the same in every group (groups treated as independent)."""
    g = groups[groups["dimension"] == dimension]
    w = 1 / g["se"] ** 2
    pooled = float((w * g["theta"]).sum() / w.sum())
    chi2 = float((w * (g["theta"] - pooled) ** 2).sum())
    return {"chi2": chi2, "df": len(g) - 1, "p": float(stats.chi2.sf(chi2, len(g) - 1)),
            "pooled_theta": pooled}  # fmt: skip


def _forest_inputs(d: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    xcols = ["age", "low_income", "public_only", "uninsured", "fair_poor_health",
             "n_chronic_ingredients", "log_cost_30d"]  # fmt: skip
    x = pd.concat([d[xcols].astype(float), d["branded"].astype(int).rename("branded"),
                   pd.get_dummies(d["drug_class"], prefix="cls", dtype=float)], axis=1)  # fmt: skip
    wcols = [c for c in NUMERIC + CATEGORICAL if c not in xcols + ["drug_class", "branded"]]
    w = pd.get_dummies(d[wcols], columns=[c for c in wcols if c in CATEGORICAL], dtype=float)
    return x, w


def _forest(n_estimators: int) -> Any:
    from econml.dml import CausalForestDML

    # sklearn nuisances and n_jobs=1: the forest's parallel tree builder crashed intermittently
    # on Windows (access violation in econml's Cython tree code).
    hgb = {"max_iter": 300, "learning_rate": 0.05, "max_leaf_nodes": 15,
           "min_samples_leaf": 40, "random_state": SEED}  # fmt: skip
    return CausalForestDML(model_y=HistGradientBoostingRegressor(**hgb),
                           model_t=HistGradientBoostingRegressor(**hgb), cv=N_FOLDS,
                           n_estimators=n_estimators, min_samples_leaf=20, max_samples=0.45,
                           n_jobs=1, discrete_outcome=False, random_state=SEED)  # fmt: skip


def causal_forest(d: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, float], np.ndarray]:
    """EconML causal forest: individual effects summarized by class, and out-of-fold effects
    (2 folds grouped by person) for the calibration test."""
    x, w = _forest_inputs(d)
    yv, tv = d[Y].to_numpy(float), d[T].to_numpy(float)
    groups = pd.factorize(d["dupersid"])[0]
    oof = np.zeros(len(d))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        cf = _forest(1000).fit(yv, tv, X=x, W=w, groups=groups)
        cate = cf.effect(x)
        for tr, te in GroupKFold(2).split(x, groups=groups):
            f = _forest(500).fit(yv[tr], tv[tr], X=x.iloc[tr], W=w.iloc[tr], groups=groups[tr])
            oof[te] = f.effect(x.iloc[te])
    out = d[["drug_class"]].assign(cate=cate)
    summ = out.groupby("drug_class").agg(forest_theta=("cate", "mean"),
                                         forest_sd=("cate", "std"),
                                         n_episodes=("cate", "size"))  # fmt: skip
    summ["n_unweighted"] = d.groupby("drug_class")["dupersid"].nunique()
    imp = pd.Series(cf.feature_importances_, index=x.columns)
    imp_cls = float(imp[imp.index.str.startswith("cls_")].sum())
    top = imp.drop(imp.index[imp.index.str.startswith("cls_")]).sort_values(ascending=False)
    info = {"forest_ate": float(cate.mean()), "cate_sd": float(cate.std()),
            "share_cate_positive": float((cate > 0).mean()),
            "importance_drug_class": imp_cls, **{f"importance_{k}": float(v)
                                                 for k, v in top.items()}}  # fmt: skip
    return summ.reset_index(), info, oof


def blp_test(r: Residuals, cate: np.ndarray) -> dict[str, float]:
    """Best-linear-predictor check (Chernozhukov et al.): do out-of-fold forest effects predict
    real differences? Regress y_res on t_res and t_res x (cate - mean). Slope near 1 = real
    heterogeneity, near 0 = noise."""
    c = cate - cate.mean()
    x = np.column_stack([r.t_res, r.t_res * c])
    beta, *_ = np.linalg.lstsq(x, r.y_res, rcond=None)
    e = r.y_res - x @ beta
    bread = np.linalg.inv(x.T @ x)
    sc = pd.DataFrame(x * e[:, None]).groupby(r.groups).sum().to_numpy()
    se = np.sqrt(np.diag(bread @ (sc.T @ sc) @ bread))
    return {"blp_mean": float(beta[0]), "blp_het": float(beta[1]), "blp_het_se": float(se[1]),
            "blp_het_p": float(2 * stats.norm.sf(abs(beta[1] / se[1])))}  # fmt: skip


# ----------------------------------------------------------------------------- sensitivity
def ovb_bound(r: Residuals, theta: float, cy2: float, cd2: float) -> float:
    """Max |bias| from an omitted confounder explaining share cy2 of the outcome residual and
    cd2 of the treatment residual (Chernozhukov, Cinelli, Newey, Sharma & Syrgkanis 2022, PLR)."""
    s2 = np.var(r.y_res - theta * r.t_res) / np.var(r.t_res)
    return float(np.sqrt(s2 * cy2 * cd2 / (1 - cd2)))


def robustness_value(r: Residuals, theta: float, se: float = 0.0) -> float:
    """Equal strength (cy2 = cd2 = rv) an omitted confounder needs to move the estimate (se=0) or
    the 95% CI bound (se>0) to zero."""
    s = np.sqrt(np.var(r.y_res - theta * r.t_res) / np.var(r.t_res))
    target = max(abs(theta) - 1.96 * se, 0.0)
    a = (target / s) ** 2
    return float((-a + np.sqrt(a * a + 4 * a)) / 2)


def benchmarks(d: pd.DataFrame, full: Residuals, theta: float) -> pd.DataFrame:
    """How strong are observed covariate groups? Refit without each, compare residual variances."""
    all_cols = NUMERIC + CATEGORICAL
    s2_y = np.var(full.y_res - theta * full.t_res)
    s2_t = np.var(full.t_res)
    rows = []
    for name, cols in BENCHMARKS.items():
        short = residualize(d, controls=[c for c in all_cols if c not in cols])
        th_s = final_stage(short)["theta"]
        cd2 = max(float(1 - s2_t / np.var(short.t_res)), 0.0)
        cy2 = max(float(1 - s2_y / np.var(short.y_res - th_s * short.t_res)), 0.0)
        rows.append({"benchmark": name, "cy2": cy2, "cd2": cd2, "theta_without": th_s,
                     "bias_bound_1x": ovb_bound(full, theta, cy2, cd2) if cd2 < 1 else np.nan,
                     "n_unweighted": int(d["dupersid"].nunique())})  # fmt: skip
    return pd.DataFrame(rows)


def low_variance_mask(d: pd.DataFrame, r: Residuals, drop: float) -> np.ndarray:
    """Positivity trim: drop episodes whose OOP is most predictable from the controls (lowest
    cross-fitted predicted residual variance), where there is little independent variation."""
    x = _matrix(d, NUMERIC + CATEGORICAL)
    v = np.zeros(len(d))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for tr, te in GroupKFold(N_FOLDS).split(x, groups=r.groups):
            v[te] = _lgb("reg").fit(x.iloc[tr], r.t_res[tr] ** 2).predict(x.iloc[te])
    return np.asarray(v > np.quantile(v, drop))


def sensitivity(d: pd.DataFrame, r: Residuals) -> pd.DataFrame:
    """The pre-specified checks: 2020, trimming, weights, imputation, placebos."""
    base = final_stage(r)
    rows = [{"variant": "primary", **base, **to_pp(base, per_10(d))}]

    def add(name: str, res: dict[str, float], mask: np.ndarray | None = None) -> None:
        rows.append({"variant": name, **res, **to_pp(res, per_10(d, mask))})

    for name, mask in (
        ("excluding 2020 (D1)", ~d["touches_2020"].to_numpy()),
        ("imputed days supply excluded", d["days_imputed"].to_numpy() == 0),
    ):
        sub = d[mask].reset_index(drop=True)
        add(name, final_stage(residualize(sub)), mask)
    for drop in (0.05, 0.10):
        m = low_variance_mask(d, r, drop)
        add(f"positivity trim: drop {drop:.0%} least variable OOP", final_stage(r, m), m)
    # Bridge to Phase 3 (H1): the same estimator with only that model's controls.
    h1 = [
        "age",
        "income",
        "insurance",
        "branded",
        "health",
        "n_chronic_ingredients",
        "rounds_followed",
        "drug_class",
    ]
    add(
        "Phase 3 H1 control set (no drug cost, fill length, payer, year, region)",
        final_stage(residualize(d, controls=h1)),
    )
    add("survey-weighted final stage (longwt)", final_stage(r, weights=d["longwt"].to_numpy()))
    # Placebo 1: OOP shuffled within class keeps its class distribution but breaks any link.
    rng = np.random.default_rng(SEED)
    shuf = d.copy()
    shuf[T] = shuf.groupby("drug_class")[T].transform(lambda s: rng.permutation(s.to_numpy()))
    add("placebo: OOP shuffled within class (expect 0)", final_stage(residualize(shuf)))
    # Placebo 2: a pre-start outcome OOP cannot cause (round-1 chronic drug count), dropped from
    # the controls. Reported per +$10 in units of that count, not persistence points.
    nc = residualize(d, y="n_chronic_ingredients",
                     controls=[c for c in NUMERIC + CATEGORICAL if c != "n_chronic_ingredients"],
                     binary_y=False)  # fmt: skip
    res = final_stage(nc)
    rows.append(
        {
            "variant": "negative-control outcome: baseline chronic drug count (expect 0)",
            **res,
            "pp_per_10": res["theta"] * per_10(d),
            "pp_ci_lo": res["ci_lo"] * per_10(d),
            "pp_ci_hi": res["ci_hi"] * per_10(d),
        }
    )
    return pd.DataFrame(rows)
