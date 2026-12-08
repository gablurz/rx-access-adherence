"""Unit tests for Phase 3 model code. Rows below are hand-written code fixtures, never analysed."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from saa import governance
from saa.features import frames
from saa.models import crossclass, evaluate, survival


# ----------------------------------------------------------------------------- evaluate
def test_lift_and_score() -> None:
    y = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0])
    p = np.linspace(0.9, 0.0, 10)  # perfectly ranked
    assert evaluate.lift_at(y, p, 0.2) == pytest.approx(5.0)
    m = evaluate.score(y, p)
    assert m.auroc == pytest.approx(1.0) and m.events == 2 and m.n == 10


def test_reliability_bins_and_bootstrap() -> None:
    rng = np.random.default_rng(0)
    p = rng.uniform(size=500)
    y = (rng.uniform(size=500) < p).astype(int)
    rel = evaluate.reliability(y, p, bins=5)
    assert list(rel["n_unweighted"]) == [100] * 5
    assert rel["observed"].is_monotonic_increasing
    lo, hi = evaluate.grouped_bootstrap_auroc(y, p, np.arange(500) // 2, n_boot=50)
    assert lo < evaluate.score(y, p).auroc < hi


# ----------------------------------------------------------------------------- frames
def _raw_l1() -> pd.DataFrame:
    n = 6
    return pd.DataFrame({
        "panel": [26, 26, 27, 27, 28, 28], "dupersid": list("ABCDEF"),
        "ingredient_key": ["1"] * n, "multum_l2_name": ["statins"] * 4 + ["rare", None],
        "non_persistent": [0, 1, 0, 1, 0, 1], "longwt": [1000.0] * n,
        "age_baseline": [40, 50, 60, 70, 80, 30], "sex": [1, 2, 1, 2, 1, 9],
        "racethx": [1, 2, 3, 4, 5, 2], "region_baseline": [1, 2, 3, 4, 1, 2],
        "povcat_baseline": [1, 2, 3, 4, 5, 1], "inscov_baseline": [1, 2, 3, 1, 2, 3],
        "health_baseline": [1, 2, 3, 4, 5, 1], "route_group": ["oral solid"] * n,
        "n_conditions": [1, 2, None, 4, 5, 6], "n_chronic_ingredients": [0, 1, 2, 3, 4, 5],
        "index_oop_per_30d": [0.0, 10.0, 40.0, 5.0, 0.0, 100.0],
        "index_oop_share": [0.0, 0.5, 1.0, 0.2, 0.0, 1.0],
        "index_total_paid": [30.0] * n, "index_days_supply": [30, 90, 30, 0, 30, 90],
        "index_branded": [0, 1, 0, 1, 0, 1], "index_days_imputed": [0, 0, 1, 0, 0, 0],
        "index_medicare_paid": [0] * n, "index_medicaid_paid": [1] * n,
        "index_private_paid": [0] * n, "rounds_followed": [3, 2, 3, 2, 3, 2],
        "index_data_year": [2021, 2020, 2022, 2023, 2023, 2024],
    })  # fmt: skip


def test_prepare_l1_features_and_class_pooling() -> None:
    df = frames.prepare(_raw_l1(), "L1", min_class_persons=3)
    assert list(df["drug_class"]) == ["statins"] * 4 + ["other", "other"]
    assert list(df["is_test"]) == [False] * 4 + [True, True]
    assert list(df["touches_2020"]) == [False, True, False, False, False, False]
    assert list(df["fill_90d"]) == ["0", "1", "0", "0", "0", "1"]
    assert df["log_cost_30d"].isna().sum() == 1  # zero days supplied -> no per-30-day cost
    assert df.loc[5, "sex"] == "missing" and df.loc[0, "insurance"] == "any private"
    assert df["low_income"].tolist() == [1, 1, 0, 0, 0, 1]
    spec = frames.SPECS["L1"]
    assert set(spec.numeric) | set(spec.categorical) <= set(df.columns)


def test_specs_exclude_race_and_l2_days_supply_artifacts() -> None:
    for spec in frames.SPECS.values():
        assert "race" not in spec.categorical, "race/ethnicity is for audits, not prediction"
    l2 = frames.SPECS["L2"]
    # Per-30-day costs divide by days supplied, the DSR numerator: mechanical link to the label.
    assert not {"log_oop_30d", "log_cost_30d"} & {*l2.numeric, *l2.drivers}


# ----------------------------------------------------------------------------- survival
def test_person_rounds_expansion() -> None:
    sf = pd.DataFrame({"dupersid": ["A", "B"], "first_round": [2, 2], "last_round": [3, 5],
                       "last_inscope_round": [5, 5], "stopped": [1, 0]})  # fmt: skip
    pr = survival.person_rounds(sf)
    a, b = pr[pr["dupersid"] == "A"], pr[pr["dupersid"] == "B"]
    assert a["period"].tolist() == [1, 2] and a["event"].tolist() == [0, 1]  # rounds 3, 4
    assert b["period"].tolist() == [1, 2, 3] and b["event"].sum() == 0  # censored at round 5


# ----------------------------------------------------------------------------- cross-class
def test_classify_rule() -> None:
    hier = pd.DataFrame({
        "driver": ["x"] * 5 + ["z"] * 5,
        "coef": [0.3, 0.3, 0.3, 0.3, 0.01] + [0.4, -0.4, 0.0, 0.1, -0.1],
        "ci90_lo": [0.1, 0.1, 0.1, 0.1, -0.1] + [0.1, -0.6, -0.2, -0.1, -0.3],
        "ci90_hi": [0.5, 0.5, 0.5, 0.5, 0.1] + [0.6, -0.2, 0.2, 0.3, 0.1],
        "pooled_coef": [0.25] * 5 + [0.0] * 5, "pooled_ci90_lo": 0.0, "pooled_ci90_hi": 0.0,
        "slope_sd": [0.02] * 5 + [0.3] * 5, "n_unweighted": 100,
    })  # fmt: skip
    tests = pd.DataFrame({"driver": ["x", "z"], "q_bh": [0.9, 0.01]})
    v = crossclass.classify(hier, tests).set_index("driver")["verdict"]
    assert v["x"] == "universal"  # 4 of 5 classes = 80%
    assert v["z"] == "class-specific"


# ----------------------------------------------------------------------------- governance
def test_export_gate_rules() -> None:
    ok = pd.DataFrame({"drug_class": ["a"], "rate": [0.3], "n_unweighted": [11]})
    assert governance.problems(ok) == []
    assert governance.problems(ok.assign(n_unweighted=10))
    assert governance.problems(ok.drop(columns="n_unweighted"))
    assert governance.problems(ok.assign(DUPERSID="x"))
    with pytest.raises(governance.ExportError):
        governance.check_frame(ok.assign(n_unweighted=3), "t")


def test_committed_exports_pass_gate() -> None:
    """Every CSV in docs/figures and powerbi/data passes the small-cell rule (GOVERNANCE.md)."""
    assert governance.check_exports() == {}
