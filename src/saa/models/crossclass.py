"""Do the drivers of non-persistence / low adherence differ by drug class? (PLAN.md section 6)

Three complementary views on the same standardized drivers:
  1. pooled logistic with class x driver interactions: likelihood-ratio test per driver (BH-FDR),
  2. separate (unpooled) logistic models for classes with >= 200 persons and >= 50 events,
  3. hierarchical logistic, random intercepts + random slopes by class (statsmodels
     BinomialBayesMixedGLM, variational Bayes; the fast fallback named in the plan).

Classification of each driver (pre-specified in PLAN.md):
  * universal       - class-specific slopes (hierarchical) share the pooled sign and their 90%
                      interval excludes 0 in >= 80% of classes,
  * class-specific  - the interaction test is significant (BH q < 0.10) and the random-slope SD is
                      material (>= 0.10 log-odds per unit), i.e. the effect really varies by class,
  * mixed/weak      - neither.
"""

from __future__ import annotations

import logging
import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM
from statsmodels.stats.multitest import multipletests
from statsmodels.tools.sm_exceptions import ConvergenceWarning, PerfectSeparationWarning

from saa import config
from saa.features.frames import SPECS

log = logging.getLogger(__name__)
Z90 = 1.6449
MATERIAL_SD = 0.10
UNIVERSAL_SHARE = 0.80


def analysis_frame(frame: pd.DataFrame, label: str) -> tuple[pd.DataFrame, list[str]]:
    """Reported classes only; continuous drivers z-scored; binary drivers 0/1."""
    spec = SPECS[label]
    cols = [*spec.drivers, *spec.controls]
    d = frame[frame["drug_class"] != "other"].copy()
    d["branded"] = d["branded"].astype(int)
    d = d.dropna(subset=cols).reset_index(drop=True)
    scale: dict[str, tuple[float, float]] = {}
    for c in cols:
        if d[c].nunique() > 2:
            scale[c] = (float(d[c].mean()), float(d[c].std()))
            d[c] = (d[c] - scale[c][0]) / scale[c][1]
    d.attrs["scale"] = scale  # raw mean / SD of each standardized driver
    d["y"] = d[spec.target].astype(int)
    return d, cols


def _logit(y: pd.Series, x: pd.DataFrame) -> sm.discrete.discrete_model.BinaryResultsWrapper:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", (ConvergenceWarning, PerfectSeparationWarning,
                                         RuntimeWarning))  # fmt: skip
        return sm.Logit(y, sm.add_constant(x, has_constant="add")).fit(disp=0, maxiter=200)


def interaction_tests(d: pd.DataFrame, cols: list[str], drivers: tuple[str, ...]) -> pd.DataFrame:
    """LRT: does adding class x driver interactions improve the pooled model?"""
    cls = pd.get_dummies(d["drug_class"], prefix="cls", drop_first=True, dtype=float)
    base_x = pd.concat([d[cols].astype(float), cls], axis=1)
    base = _logit(d["y"], base_x)
    rows = []
    for drv in drivers:
        # Only classes where the driver varies (else the interaction duplicates the class dummy).
        varies = d.groupby("drug_class")[drv].nunique() > 1
        keep = [c for c in cls.columns if varies.get(c.removeprefix("cls_"), False)]
        inter = cls[keep].mul(d[drv].astype(float), axis=0).add_suffix(f":{drv}")
        full = _logit(d["y"], pd.concat([base_x, inter], axis=1))
        lr = 2 * (full.llf - base.llf)
        rows.append({"driver": drv, "lr_stat": lr, "df": inter.shape[1],
                     "p": float(stats.chi2.sf(lr, inter.shape[1]))})  # fmt: skip
    out = pd.DataFrame(rows)
    out["q_bh"] = multipletests(out["p"], method="fdr_bh")[1]
    return out


def per_class_models(d: pd.DataFrame, cols: list[str], drivers: tuple[str, ...]) -> pd.DataFrame:
    """Unpooled logistic per class meeting the person / event thresholds (decision D4)."""
    rows = []
    for cls, g in d.groupby("drug_class"):
        persons, events = g["dupersid"].nunique(), int(g["y"].sum())
        if persons < config.MIN_PERSONS_PER_CLASS or events < config.MIN_EVENTS_PER_CLASS_MODEL:
            continue
        use = [c for c in cols if g[c].nunique() > 1 and (g[c].nunique() > 2 or g[c].sum() >= 5)]
        try:
            fit = _logit(g["y"], g[use].astype(float))
        except (np.linalg.LinAlgError, ValueError) as e:
            log.warning("per-class model failed for %s: %s", cls, e)
            continue
        for drv in drivers:
            if drv not in use:
                continue
            b, se = float(fit.params[drv]), float(fit.bse[drv])
            rows.append({"drug_class": cls, "driver": drv, "coef": b, "ci90_lo": b - Z90 * se,
                         "ci90_hi": b + Z90 * se, "n_unweighted": int(persons),
                         "events": events})  # fmt: skip
    return pd.DataFrame(rows)


def hierarchical(d: pd.DataFrame, cols: list[str], drivers: tuple[str, ...]) -> pd.DataFrame:
    """Random intercept + random slope per driver by class; class-specific slopes with 90% CI."""
    formula = "y ~ " + " + ".join(cols)
    vc = {"cls": "0 + C(drug_class)"}
    vc.update({f"slope_{drv}": f"0 + C(drug_class):{drv}" for drv in drivers})
    model = BinomialBayesMixedGLM.from_formula(formula, vc, d)
    res = model.fit_vb()
    fe = pd.Series(res.fe_mean, index=model.exog_names)
    fe_sd = pd.Series(res.fe_sd, index=model.exog_names)
    vcp = pd.Series(res.vcp_mean, index=model.vcp_names)
    vcp_sd = pd.Series(res.vcp_sd, index=model.vcp_names)
    persons = d.groupby("drug_class")["dupersid"].nunique()
    events = d.groupby("drug_class")["y"].sum()
    rows = []
    for drv in drivers:
        re = res.random_effects(f"slope_{drv}")
        for name, r in re.iterrows():
            cls = str(name).split("[", 1)[1].split("]", 1)[0]
            b = fe[drv] + r.iloc[0]
            sd = float(np.hypot(fe_sd[drv], r.iloc[1]))
            rows.append({"drug_class": cls, "driver": drv, "coef": b, "ci90_lo": b - Z90 * sd,
                         "ci90_hi": b + Z90 * sd, "pooled_coef": fe[drv],
                         "pooled_ci90_lo": fe[drv] - Z90 * fe_sd[drv],
                         "pooled_ci90_hi": fe[drv] + Z90 * fe_sd[drv],
                         "slope_sd": float(np.exp(vcp[f"slope_{drv}"])),
                         "slope_sd_ci90_lo": float(np.exp(vcp[f"slope_{drv}"]
                                                          - Z90 * vcp_sd[f"slope_{drv}"])),
                         "n_unweighted": int(persons.get(cls, 0)),
                         "events": int(events.get(cls, 0))})  # fmt: skip
    return pd.DataFrame(rows)


def classify(hier: pd.DataFrame, tests: pd.DataFrame) -> pd.DataFrame:
    """Apply the pre-specified universal / class-specific rule to each driver."""
    rows = []
    for drv, g in hier.groupby("driver", sort=False):
        sign = np.sign(g["pooled_coef"].iloc[0])
        same = ((np.sign(g["coef"]) == sign) & ((g["ci90_lo"] > 0) | (g["ci90_hi"] < 0))).mean()
        t = tests.set_index("driver").loc[drv]
        sd = g["slope_sd"].iloc[0]
        if same >= UNIVERSAL_SHARE:
            verdict = "universal"
        elif t["q_bh"] < 0.10 and sd >= MATERIAL_SD:
            verdict = "class-specific"
        else:
            verdict = "mixed / weak"
        rows.append(
            {
                "driver": drv,
                "pooled_coef": g["pooled_coef"].iloc[0],
                "pooled_ci90_lo": g["pooled_ci90_lo"].iloc[0],
                "pooled_ci90_hi": g["pooled_ci90_hi"].iloc[0],
                "share_classes_same_sign_ci_excl_0": float(same),
                "slope_sd": sd,
                "interaction_q_bh": float(t["q_bh"]),
                "verdict": verdict,
                "n_classes": int(len(g)),
                "n_unweighted": int(g["n_unweighted"].sum()),
            }
        )
    return pd.DataFrame(rows)


def run(frame: pd.DataFrame, label: str) -> dict[str, pd.DataFrame]:
    spec = SPECS[label]
    d, cols = analysis_frame(frame, label)
    tests = interaction_tests(d, cols, spec.drivers)
    per_class = per_class_models(d, cols, spec.drivers)
    hier = hierarchical(d, cols, spec.drivers)
    verdicts = classify(hier, tests)
    for t in (tests, per_class, hier, verdicts):
        t.insert(0, "label", label)
    return {"interaction_tests": tests, "per_class": per_class, "hierarchical": hier,
            "verdicts": verdicts}  # fmt: skip
