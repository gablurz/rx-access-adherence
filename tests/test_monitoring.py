"""Phase 6: PSI, subgroup audit, quota trade-off and module separation."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from saa.monitoring import drift, fairness
from saa.monitoring import formulary_drift as fd

MON_DIR = Path(__file__).resolve().parents[1] / "src" / "saa" / "monitoring"


def test_psi_known_values() -> None:
    e = pd.Series({"a": 0.5, "b": 0.5})
    assert drift.psi_from_shares(e, e) == pytest.approx(0.0)
    a = pd.Series({"a": 0.7, "b": 0.3})
    expected = (0.7 - 0.5) * np.log(0.7 / 0.5) + (0.3 - 0.5) * np.log(0.3 / 0.5)
    assert drift.psi_from_shares(e, a) == pytest.approx(expected)
    # A bin absent from one side is floored, not dropped.
    assert drift.psi_from_shares(e, pd.Series({"a": 1.0})) > 0.25


def test_psi_numeric_and_missing_bin() -> None:
    rng = np.random.default_rng(0)
    ref = pd.Series(rng.normal(size=5000))
    assert drift.psi(ref, pd.Series(rng.normal(size=5000)), numeric=True) < drift.STABLE
    assert drift.psi(ref, pd.Series(rng.normal(1.0, 1, 5000)), numeric=True) > drift.MAJOR
    s = drift.shares(pd.Series([1.0, np.nan, 2.0, np.nan]), np.array([-np.inf, 1.5, np.inf]))
    assert s["missing"] == pytest.approx(0.5)
    assert drift.band(0.05) == "stable" and drift.band(0.2) == "moderate"


def _scored(n: int = 2000, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    g = rng.choice(["young", "old"], n)
    p = np.where(g == "young", rng.uniform(0.3, 0.8, n), rng.uniform(0.05, 0.5, n))
    return pd.DataFrame(
        {
            "y": rng.binomial(1, p),
            "p": p,
            "dupersid": np.arange(n) // 2,
            **{d: "x" for d in fairness.DIMENSIONS},
            "age_band": g,
        }
    )


def test_audit_overall_row_and_reach() -> None:
    d = _scored()
    a = fairness.audit(d, "L1")
    overall = a[a["dimension"] == "overall"].iloc[0]
    assert overall["flagged_share"] == pytest.approx(fairness.OUTREACH_SHARE, abs=0.01)
    assert overall["reach_vs_need"] == pytest.approx(1.0)
    age = a[a["dimension"] == "age_band"].set_index("group")
    assert age.loc["young", "tpr"] > age.loc["old", "tpr"]  # a global cut-off favors high risk
    assert (a["n_unweighted"] == a["n"]).all()
    g = fairness.gaps(a)
    assert g.loc[g["dimension"] == "age_band", "tpr_gap"].item() > 0.3


def test_quota_keeps_list_size_and_narrows_gap() -> None:
    q = fairness.quota_tradeoff(_scored(), "L1", ("age_band",)).set_index("rule")
    assert abs(q.loc["within-group quota", "flagged"] - q.loc["global cut-off", "flagged"]) <= 2
    assert q.loc["within-group quota", "tpr_gap"] < q.loc["global cut-off", "tpr_gap"]


def test_contract_year_from_release_quarter() -> None:
    assert fd._contract_year("2024Q3") == 2024
    assert fd._contract_year("2024Q4") == 2025


def test_meps_and_cms_monitoring_modules_stay_apart() -> None:
    """DUA: MEPS monitoring never reads CMS tables, and formulary drift never reads MEPS."""
    cms = re.compile(r"plan_drug_access|prescriber_drug_volume|cpsc|formulary_drift")
    meps = re.compile(r"meps_|person_drug_|dupersid|saa\.features|frames", re.IGNORECASE)
    for name in ("fairness.py", "drift.py"):
        text = (MON_DIR / name).read_text(encoding="utf-8")
        assert not cms.search(text.replace("`formulary_drift`", "")), name
    text = (MON_DIR / "formulary_drift.py").read_text(encoding="utf-8")
    assert not [ln for ln in text.splitlines() if meps.search(ln) and "no MEPS" not in ln]
