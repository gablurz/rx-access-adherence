"""Unit tests for Phase 4 estimators. All data here are simulated."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm

from saa.causal import access_panel as ap
from saa.causal import affordability as af
from saa.causal.fe import demean, feols

SRC = Path(__file__).resolve().parents[1] / "src" / "saa"


def _fe_panel(seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(40):
        a = rng.normal()
        for t in range(6):
            x = rng.normal() + 0.5 * a + 0.2 * t
            rows.append({"unit": i, "year": t, "cl": i // 4, "x": x, "z": rng.normal(),
                         "y": 1.5 * x - 0.7 * rng.normal() + a + 0.3 * t})  # fmt: skip
    return pd.DataFrame(rows)


def test_feols_matches_dummy_ols() -> None:
    d = _fe_panel()
    ours = feols(d, "y", ["x", "z"], ["unit", "year"], "cl")
    dummies = pd.get_dummies(d[["unit", "year"]].astype(str), drop_first=True, dtype=float)
    ref = sm.OLS(d["y"], sm.add_constant(pd.concat([d[["x", "z"]], dummies], axis=1))).fit()
    assert ours.coef["x"] == pytest.approx(ref.params["x"], rel=1e-8)
    assert ours.coef["z"] == pytest.approx(ref.params["z"], rel=1e-8)
    assert ours.n_clusters == 10 and (ours.se > 0).all()


def test_demean_removes_group_means() -> None:
    d = _fe_panel(1)
    g = [pd.factorize(d["unit"])[0], pd.factorize(d["year"])[0]]
    m = demean(d[["y"]].to_numpy(), g)
    assert np.abs(pd.Series(m[:, 0]).groupby(d["unit"]).mean()).max() < 1e-8
    assert np.abs(pd.Series(m[:, 0]).groupby(d["year"]).mean()).max() < 1e-8


def test_dml_recovers_effect_under_confounding() -> None:
    rng = np.random.default_rng(3)
    n = 6000
    x1, x2 = rng.normal(size=n), rng.normal(size=n)
    t = 0.8 * x1 + np.sin(x2) + rng.normal(size=n)
    p = 1 / (1 + np.exp(-(-0.5 + 0.25 * t + 0.6 * x1 - 0.4 * x2)))
    d = pd.DataFrame({"x1": x1, "x2": x2, "t": t, "y": (rng.uniform(size=n) < p).astype(int),
                      "dupersid": np.arange(n) // 2})  # fmt: skip
    naive = np.polyfit(d["t"], d["y"], 1)[0]
    res = af.final_stage(af.residualize(d, y="y", t="t", controls=["x1", "x2"]))
    # Average marginal effect of t on P(y=1), from the simulation.
    ame = float(np.mean(0.25 * p * (1 - p)))
    assert abs(res["theta"] - ame) < 3 * res["se"]
    assert abs(naive - ame) > abs(res["theta"] - ame)


def test_ovb_bound_and_robustness_value_agree() -> None:
    rng = np.random.default_rng(4)
    r = af.Residuals(rng.normal(size=500), rng.normal(size=500), np.zeros(500),
                     np.arange(500))  # fmt: skip
    theta = 0.2
    assert af.ovb_bound(r, theta, 0.0, 0.3) == 0.0
    rv = af.robustness_value(r, theta)
    assert af.ovb_bound(r, theta, rv, rv) == pytest.approx(theta, rel=1e-6)


def test_events_find_single_jumps_and_clean_controls() -> None:
    rows = []
    for ing, path in {"a": [0, 0, 0, 0.5, 0.5, 0.5], "b": [0.2] * 6,
                      "c": [0, 0.3, 0, 0.3, 0, 0.3]}.items():  # fmt: skip
        for k, pa in enumerate(path):
            rows.append({"ingredient_key": ing, "yr": 2019 + k, "pa_share": pa,
                         "enr_listing": 100.0, "ingredient_name": ing, "drug_class": "x",
                         "glp1": False})  # fmt: skip
    ev, clean = ap.events(pd.DataFrame(rows), "gain")
    assert ev["ingredient_key"].tolist() == ["a"] and ev["event_year"].iloc[0] == 2022
    assert clean == ["b"]


def test_phase4_modules_respect_dua() -> None:
    """MEPS DUA: the access panel reads no MEPS data and the affordability model no CMS data."""
    acc = (SRC / "causal" / "access_panel.py").read_text(encoding="utf-8")
    body = acc.split('"""', 2)[2]
    assert not re.search(r"meps_|person_drug_|dupersid|frames", body)
    aff = (SRC / "causal" / "affordability.py").read_text(encoding="utf-8")
    assert not re.search(r"plan_drug_access|formulary_|prescriber_|county_|cpsc", aff)
