"""Unit tests for Phase 3b class-level code. Rows below are made-up fixtures."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from saa.classes import analysis, survey

SRC = Path(__file__).resolve().parents[1] / "src" / "saa"


def _design(n_strata: int = 6, psu_per: int = 4, per_psu: int = 25, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for h in range(n_strata):
        for j in range(psu_per):
            u = rng.normal(0, 0.5)
            for k in range(per_psu):
                rows.append({"h": h, "j": j, "w": rng.uniform(500, 3000),
                             "dom": "a" if rng.uniform() < 0.6 else "b",
                             "y": float(rng.uniform() < 1 / (1 + np.exp(-u))),
                             "dupersid": f"{h}-{j}-{k}"})  # fmt: skip
    return pd.DataFrame(rows)


def test_domain_means_matches_samplics() -> None:
    samplics = pytest.importorskip("samplics.estimation")
    from samplics.utils.types import PopParam

    d = _design()
    ours = survey.domain_means(d, "y", "w", "h", "j", "dom").set_index("dom")
    est = samplics.TaylorEstimator(PopParam.mean)
    est.estimate(y=d["y"].to_numpy(), samp_weight=d["w"].to_numpy(), stratum=d["h"], psu=d["j"],
                 domain=d["dom"])  # fmt: skip
    for dom in ("a", "b"):
        assert ours.loc[dom, "estimate"] == pytest.approx(est.point_est[dom], rel=1e-9)
        assert ours.loc[dom, "se"] == pytest.approx(est.stderror[dom], rel=1e-9)


def test_domain_means_weighting_and_reliability() -> None:
    d = pd.DataFrame({"h": [1, 1, 1, 1], "j": [1, 1, 2, 2], "w": [1.0, 3.0, 1.0, 1.0],
                      "y": [0.0, 1.0, 1.0, np.nan], "g": ["x"] * 4,
                      "dupersid": list("ABCD")})  # fmt: skip
    r = survey.domain_means(d, "y", "w", "h", "j", "g").iloc[0]
    assert r["estimate"] == pytest.approx(4 / 5)  # NaN y is outside the domain
    assert r["n_unweighted"] == 3 and r["n_persons"] == 3
    assert not r["reliable"]  # fewer than 100 observations


def test_partial_spearman_removes_shared_driver() -> None:
    rng = np.random.default_rng(0)
    z = rng.normal(size=60)
    m = pd.DataFrame({"a": z + rng.normal(0, 0.3, 60), "b": z + rng.normal(0, 0.3, 60), "z": z})
    raw = m[["a", "b"]].corr(method="spearman").iloc[0, 1]
    part = analysis.partial_spearman(m, "a", "b", ["z"])
    assert raw > 0.8 and abs(part["rho_partial"]) < 0.3


def test_correlations_fdr_and_counts() -> None:
    rng = np.random.default_rng(3)
    x = rng.normal(size=20)
    m = pd.DataFrame({"x": x, "y": x + rng.normal(0, 0.2, 20), "noise": rng.normal(size=20)},
                     index=[f"c{i}" for i in range(20)])  # fmt: skip
    out = analysis.correlations(m, ["x", "y", "noise"], pd.Series(150, index=m.index))
    xy = out.query("metric_a == 'x' and metric_b == 'y'").iloc[0]
    assert xy["significant"] and xy["ci_lo"] > 0.5 and xy["n_unweighted"] == 150
    assert len(out) == 3


def test_cluster_recovers_two_groups() -> None:
    rng = np.random.default_rng(5)
    a = rng.normal(0, 0.2, (8, 3))
    b = rng.normal(3, 0.2, (8, 3))
    m = pd.DataFrame(np.vstack([a, b]), columns=["f1", "f2", "f3"],
                     index=[f"c{i}" for i in range(16)])  # fmt: skip
    res = analysis.cluster(m, ["f1", "f2", "f3"])
    assert res["k"] == 2 and res["ari_ward_kmeans"] == pytest.approx(1.0)
    assert res["labels"].iloc[:8].nunique() == 1


def test_describe_centroid() -> None:
    row = pd.Series({"persistence": -1.2, "cms_pa": 0.9, "oop_share": 0.1})
    assert analysis.describe_centroid(row, {"cms_pa": "PA"}) == "low persistence, high PA"


def test_track_b_module_reads_no_meps() -> None:
    """MEPS DUA: the CMS class module must not touch MEPS person data (PLAN.md section 3)."""
    code = (SRC / "classes" / "cms_profile.py").read_text(encoding="utf-8")
    code = "\n".join(line for line in code.splitlines() if not line.lstrip().startswith("#"))
    body = code.split('"""', 2)[2]  # skip the module docstring
    assert not re.search(r"meps_|person_drug_|dupersid|frames\.", body)
    meps = (SRC / "classes" / "meps_profile.py").read_text(encoding="utf-8")
    assert not re.search(r"plan_drug_access|formulary_|prescriber_|county_|cpsc", meps)


def test_symptom_seed_classes_are_unique() -> None:
    seed = pd.read_csv(SRC / "reference" / "class_symptom.csv", comment="#")
    assert seed["multum_l2_name"].is_unique
    assert set(seed["group"]) == {"asymptomatic", "symptomatic", "unclassified"}
