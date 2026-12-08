"""Phase 5: AFS weights, early-warning arithmetic, export gate and the FRM optimizer."""

from __future__ import annotations

import itertools
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from saa.optimize import afs, early_warning, territory

OPT_DIR = Path(__file__).resolve().parents[1] / "src" / "saa" / "optimize"


def test_fit_weights_sign_and_normalization() -> None:
    rng = np.random.default_rng(0)
    f = rng.normal(size=2000)  # one common friction factor
    df = pd.DataFrame(
        {
            c: f * load + rng.normal(scale=0.5, size=f.size)
            for c, load in zip(afs.COMPONENTS, (1.0, 0.8, 0.9, 1.0, 0.6, -0.4), strict=True)
        }
    )
    w = afs.fit_weights(df).set_index("component")
    assert w["weight_pca"].sum() == pytest.approx(1.0)
    assert (w["weight_pca"] >= 0).all()
    assert w.loc["thin_network", "weight_pca"] == 0  # loads against the factor -> clipped
    assert w.loc["pa", "pc1_loading"] > 0  # sign aligned with friction
    assert w["weight_equal"].iloc[0] == pytest.approx(1 / len(afs.COMPONENTS))


def test_friction_change_and_newly_facing() -> None:
    si = pd.DataFrame(
        {
            "state_fips": ["01"] * 4,
            "ingredient_key": ["a", "a", "b", "b"],
            "yr": [afs.REF_YEAR, 2026] * 2,
            "barrier": [0.2, 0.5, 0.6, 0.4],
            "afs": [0.0, 1.0, 1.0, 0.5],
        }
    )
    chg = early_warning.friction_change(si, 2026).set_index("ingredient_key")
    assert chg.loc["a", "d_barrier"] == pytest.approx(0.3)
    assert chg.loc["b", "d_afs"] == pytest.approx(-0.5)
    vol = pd.DataFrame(
        {
            "state_fips": ["01", "01"],
            "ingredient_key": ["a", "b"],
            "patients": [100.0, 200.0],
            "claims": [300.0, 400.0],
            "prescribers": [5, 6],
        }
    )
    ing = pd.DataFrame({"ingredient_key": ["a", "b"], "ingredient_name": ["A", "B"]})
    nf = early_warning.newly_facing(chg.reset_index(), vol, ing).set_index("ingredient_key")
    assert nf.loc["a", "newly_facing"] == pytest.approx(30.0)
    assert nf.loc["a", "no_longer_facing"] == 0
    assert nf.loc["b", "no_longer_facing"] == pytest.approx(40.0)
    s = early_warning.summarize(nf.reset_index(), "ingredient_name").set_index("ingredient_name")
    assert s.loc["B", "net_change"] == pytest.approx(-40.0)
    assert s.loc["A", "barrier_latest"] == pytest.approx(0.5)


def test_suppress_small_folds_cells_below_11() -> None:
    df = pd.DataFrame({"state": ["CA", "VT", "WY"], "n": [50, 3, 4], "frms": [5, 1, 1]})
    out = early_warning.suppress_small(df, "state", "n", "other states")
    assert set(out["state"]) == {"CA", "other states"}
    assert out.loc[out["state"] == "other states", "frms"].item() == 2
    assert out["frms"].sum() == df["frms"].sum()


def _brute_force(d: pd.DataFrame, value: str, headcount: int, cap: int) -> float:
    best = 0.0
    for r in range(len(d) + 1):
        for pick in itertools.combinations(d.index, r):
            s = d.loc[list(pick)]
            need = sum(math.ceil(v / cap) for v in s.groupby("state_fips")["visits"].sum())
            if need <= headcount:
                best = max(best, float(s[value].sum()))
    return best


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_mip_matches_brute_force_and_beats_greedy(
    monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    monkeypatch.setattr(territory, "VISITS_PER_FRM", 4)
    rng = np.random.default_rng(seed)
    d = pd.DataFrame(
        {
            "state_fips": rng.choice(["01", "02", "04"], 10),
            "patients": rng.integers(20, 300, 10).astype(float),
        }
    )
    d["barrier_patients"] = d["patients"] * rng.uniform(0, 1, 10)
    d["visits"] = territory.visits(d["patients"])
    for h in (1, 2, 3):
        plan = territory.solve(d, "barrier_patients", h)
        exact = _brute_force(d, "barrier_patients", h, 4)
        assert plan.objective == pytest.approx(exact, rel=1e-6)
        assert plan.frms.sum() <= h
        assert territory.greedy(d, "barrier_patients", h) <= plan.objective + 1e-6


def test_greedy_exact_with_unit_visits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(territory, "VISITS_PER_FRM", 2)
    rng = np.random.default_rng(3)
    d = pd.DataFrame(
        {"state_fips": rng.choice(["01", "02"], 9), "barrier_patients": rng.uniform(1, 50, 9)}
    )
    d["visits"] = 1
    for h in (1, 2, 4):
        assert territory.greedy(d, "barrier_patients", h) == pytest.approx(
            territory.solve(d, "barrier_patients", h).objective, rel=1e-6
        )


def test_optimize_modules_never_touch_meps() -> None:
    """DUA: Phase 5 is CMS-only, so MEPS is never linked to prescriber data."""
    pat = re.compile(r"meps_|person_drug_|dupersid|saa\.features|frames", re.IGNORECASE)
    for f in OPT_DIR.glob("*.py"):
        hits = [
            ln
            for ln in f.read_text(encoding="utf-8").splitlines()
            if pat.search(ln) and "no MEPS" not in ln
        ]
        assert not hits, (f.name, hits)
