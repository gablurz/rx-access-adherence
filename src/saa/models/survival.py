"""Time on therapy for chronic new starts (L1 episodes), at MEPS round resolution.

MEPS has no fill dates, only the ~5-month round of each purchase, so the time a person stops is
interval-censored:
  * stopped  = no purchase of the ingredient after its last-fill round, while still in scope
               (last fill round < last in-scope round). Stop time lies inside the last-fill round:
               [round start - start, round end - start + 1] months.
  * censored = a purchase in the last in-scope round; time = end of follow-up.

Three views (PLAN.md section 6):
  1. Kaplan-Meier "still filling" curves by class, insurance and OOP band, survey-weighted
     (2-year longitudinal weight), event time at the interval midpoint. Point estimates only:
     design-based intervals come with the class profiles in Phase 3b.
  2. Weibull AFT fit with proper interval censoring (lifelines): time ratios for the drivers.
  3. Discrete-time hazard (pooled logistic over person-rounds), person-clustered SEs.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from lifelines import KaplanMeierFitter, WeibullAFTFitter

from saa import config

OOP_BANDS = [(-np.inf, 0.005, "$0"), (0.005, 10, "$0-10"), (10, 40, "$10-40"),
             (40, np.inf, "$40+")]  # fmt: skip
GRID_MONTHS = (3, 6, 9, 12, 15, 18, 21)
MIN_AT_RISK = config.MIN_CELL_SIZE_FOR_EXPORT


def survival_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Add interval bounds (months since start) and the stop indicator to an L1 frame."""
    d = frame.copy()
    d["stopped"] = (d["last_round"] < d["last_inscope_round"]).astype(int)
    lo = (d["last_fill_round_start_month"] - d["start_month"]).clip(lower=0) + 0.5
    hi = d["last_fill_round_end_month"] - d["start_month"] + 1
    cens = d["followup_end_month"] - d["start_month"] + 1
    d["t_lower"] = np.where(d["stopped"] == 1, lo, cens).astype(float)
    d["t_upper"] = np.where(d["stopped"] == 1, np.maximum(hi, lo + 0.5), np.inf)
    d["t_mid"] = np.where(d["stopped"] == 1, (d["t_lower"] + d["t_upper"]) / 2, cens)
    oop = d["index_oop_per_30d"]
    d["oop_band"] = "missing"
    for lo_b, hi_b, name in OOP_BANDS:
        d.loc[(oop > lo_b) & (oop <= hi_b), "oop_band"] = name
    d["branded"] = d["branded"].astype(int)
    return d[d["t_mid"].notna() & (d["t_mid"] > 0)].reset_index(drop=True)


def km_curves(sf: pd.DataFrame, by: str, weight: str = "longwt") -> pd.DataFrame:
    """Weighted KM survival at fixed months per group; points with < 11 at risk are dropped."""
    rows = []
    for grp, g in sf.groupby(by):
        if grp in ("other", "missing") or g["dupersid"].nunique() < config.MIN_PERSONS_PER_CLASS:
            continue
        with warnings.catch_warnings():  # lifelines warns that weighted KM variances are naive
            warnings.simplefilter("ignore")
            km = KaplanMeierFitter().fit(
                g["t_mid"], g["stopped"], weights=g[weight].clip(lower=1e-9)
            )
        for m in GRID_MONTHS:
            at_risk = int((g["t_mid"] >= m).sum())
            if at_risk < MIN_AT_RISK:
                continue
            rows.append({"group_by": by, "group": grp, "month": m,
                         "still_filling": float(km.predict(m)), "n_at_risk_unweighted": at_risk,
                         "n_unweighted": int(len(g))})  # fmt: skip
    return pd.DataFrame(rows)


def weibull_aft(sf: pd.DataFrame, drivers: tuple[str, ...]) -> pd.DataFrame:
    """Interval-censored Weibull AFT; exp(coef) is a time ratio (> 1 = stays on therapy longer)."""
    cols = list(drivers)
    d = sf[[*cols, "t_lower", "t_upper", "stopped"]].dropna(subset=cols).copy()
    for c in cols:  # standardize continuous drivers so ratios are per 1 SD
        if d[c].nunique() > 2:
            d[c] = (d[c] - d[c].mean()) / d[c].std()
    aft = WeibullAFTFitter(penalizer=0.001)
    # lifelines reads finite [lower, upper] as interval-censored and upper = inf as right-censored.
    aft.fit_interval_censoring(d.drop(columns="stopped"), lower_bound_col="t_lower",
                               upper_bound_col="t_upper")  # fmt: skip
    s = aft.summary.loc["lambda_"].reset_index()
    s = s[s["covariate"] != "Intercept"]
    return pd.DataFrame({
        "driver": s["covariate"], "time_ratio": np.exp(s["coef"]),
        "ci_lo": np.exp(s["coef lower 95%"]), "ci_hi": np.exp(s["coef upper 95%"]), "p": s["p"],
        "n_unweighted": len(d),
    })  # fmt: skip


def person_rounds(sf: pd.DataFrame) -> pd.DataFrame:
    """Expand episodes to person-rounds after the start round for the discrete-time hazard."""
    last = np.where(sf["stopped"] == 1, sf["last_round"] + 1, sf["last_inscope_round"])
    reps = (last - sf["first_round"]).clip(lower=0).astype(int)
    pr = sf.loc[sf.index.repeat(reps)].copy()
    pr["period"] = pr.groupby(level=0).cumcount() + 1
    rnd = pr["first_round"] + pr["period"]
    pr["event"] = ((pr["stopped"] == 1) & (rnd == pr["last_round"] + 1)).astype(int)
    return pr.reset_index(drop=True)


def discrete_hazard(sf: pd.DataFrame, drivers: tuple[str, ...]) -> pd.DataFrame:
    """Pooled logistic hazard with period dummies; odds ratios with person-clustered 95% CIs."""
    pr = person_rounds(sf.dropna(subset=list(drivers)))
    x = pr[list(drivers)].astype(float)
    for c in drivers:
        if x[c].nunique() > 2:
            x[c] = (x[c] - x[c].mean()) / x[c].std()
    x = pd.concat([x, pd.get_dummies(pr["period"], prefix="period", drop_first=True, dtype=float)],
                  axis=1)  # fmt: skip
    fit = sm.GLM(pr["event"], sm.add_constant(x), family=sm.families.Binomial()).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(pr["dupersid"])[0]}
    )
    ci = fit.conf_int()
    keep = list(drivers)
    return pd.DataFrame({
        "driver": keep, "odds_ratio": np.exp(fit.params[keep]).to_numpy(),
        "ci_lo": np.exp(ci.loc[keep, 0]).to_numpy(), "ci_hi": np.exp(ci.loc[keep, 1]).to_numpy(),
        "p": fit.pvalues[keep].to_numpy(), "n_unweighted": int(sf["dupersid"].nunique()),
        "n_person_rounds": len(pr),
    })  # fmt: skip
