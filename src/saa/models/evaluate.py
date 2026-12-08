"""Discrimination, calibration and lift metrics for binary risk models."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

_EPS = 1e-6


@dataclass(frozen=True)
class Metrics:
    n: int
    events: int
    base_rate: float
    auroc: float
    auprc: float
    brier: float
    cal_intercept: float
    cal_slope: float
    lift_top10: float
    lift_top20: float

    def as_dict(self) -> dict[str, float | int]:
        return asdict(self)


def lift_at(y: np.ndarray, p: np.ndarray, frac: float) -> float:
    """Event rate among the top `frac` highest-risk rows, divided by the overall event rate."""
    k = max(1, int(round(len(p) * frac)))
    top = np.argsort(-p, kind="stable")[:k]
    return float(y[top].mean() / y.mean())


def calibration(y: np.ndarray, p: np.ndarray) -> tuple[float, float]:
    """Calibration intercept and slope: logistic regression of y on logit(p).

    A well-calibrated model has intercept ~0 and slope ~1; slope < 1 means over-confident risks.
    """
    lp = np.log(np.clip(p, _EPS, 1 - _EPS) / np.clip(1 - p, _EPS, 1))
    m = LogisticRegression(C=1e6, max_iter=1000).fit(lp.reshape(-1, 1), y)
    return float(m.intercept_[0]), float(m.coef_[0, 0])


def score(y: np.ndarray | pd.Series, p: np.ndarray | pd.Series) -> Metrics:
    y, p = np.asarray(y, dtype=int), np.asarray(p, dtype=float)
    ci, cs = calibration(y, p)
    return Metrics(
        n=len(y), events=int(y.sum()), base_rate=float(y.mean()),
        auroc=float(roc_auc_score(y, p)), auprc=float(average_precision_score(y, p)),
        brier=float(brier_score_loss(y, p)), cal_intercept=ci, cal_slope=cs,
        lift_top10=lift_at(y, p, 0.10), lift_top20=lift_at(y, p, 0.20),
    )  # fmt: skip


def reliability(
    y: np.ndarray | pd.Series, p: np.ndarray | pd.Series, bins: int = 10
) -> pd.DataFrame:
    """Observed vs predicted event rate by predicted-risk decile (an aggregate: safe to export)."""
    d = pd.DataFrame({"y": np.asarray(y, dtype=int), "p": np.asarray(p, dtype=float)})
    d["bin"] = pd.qcut(d["p"].rank(method="first"), bins, labels=False) + 1
    out = d.groupby("bin").agg(n_unweighted=("y", "size"), predicted=("p", "mean"),
                               observed=("y", "mean"))  # fmt: skip
    return out.reset_index()


def grouped_bootstrap_auroc(
    y: np.ndarray | pd.Series,
    p: np.ndarray | pd.Series,
    groups: np.ndarray | pd.Series,
    n_boot: int = 200,
    seed: int = 0,
) -> tuple[float, float]:
    """95% CI for AUROC, resampling persons (a person can contribute several rows)."""
    y, p, g = np.asarray(y, dtype=int), np.asarray(p, dtype=float), np.asarray(groups)
    uniq, inv = np.unique(g, return_inverse=True)
    rows_by_group = np.split(np.argsort(inv, kind="stable"), np.cumsum(np.bincount(inv))[:-1])
    rng = np.random.default_rng(seed)
    stats = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(uniq), len(uniq))
        idx = np.concatenate([rows_by_group[i] for i in pick])
        if 0 < y[idx].sum() < len(idx):
            stats.append(roc_auc_score(y[idx], p[idx]))
    lo, hi = np.percentile(stats, [2.5, 97.5])
    return float(lo), float(hi)
