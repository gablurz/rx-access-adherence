"""Population stability index (PSI) and MEPS feature / score drift across panels.

PSI = sum over bins of (a - e) * ln(a / e), where e and a are the reference and actual shares.
Usual reading: < 0.10 stable, 0.10-0.25 moderate shift (investigate), > 0.25 major shift (review
or retrain). Numeric features are binned at reference deciles; categorical features use their
levels; missing values get their own bin.

This module reads only MEPS model frames. Formulary drift (CMS) is in `formulary_drift`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from saa.features import frames

EPS = 1e-4
N_BINS = 10
STABLE, MAJOR = 0.10, 0.25


def psi_from_shares(e: pd.Series, a: pd.Series) -> float:
    """PSI between two share vectors indexed by bin (missing bins count as 0)."""
    idx = e.index.union(a.index)
    e = e.reindex(idx, fill_value=0).clip(lower=EPS)
    a = a.reindex(idx, fill_value=0).clip(lower=EPS)
    e, a = e / e.sum(), a / a.sum()
    return float(((a - e) * np.log(a / e)).sum())


def bin_edges(ref: pd.Series, n_bins: int = N_BINS) -> np.ndarray:
    q = np.unique(np.nanquantile(ref.astype(float), np.linspace(0, 1, n_bins + 1)))
    return np.concatenate([[-np.inf], q[1:-1], [np.inf]]) if len(q) > 2 else np.array(
        [-np.inf, np.inf])  # fmt: skip


def shares(s: pd.Series, edges: np.ndarray | None,
           weights: pd.Series | None = None) -> pd.Series:  # fmt: skip
    """Share of rows (or of weight) per bin; NaN is its own bin."""
    if edges is not None:
        b = pd.cut(s.astype(float), edges, labels=False, include_lowest=True)
        key = b.astype("Float64").astype(str)
    else:
        key = s.astype(str)
    key = key.where(s.notna(), "missing")
    w = pd.Series(1.0, index=s.index) if weights is None else weights.fillna(0)
    out = w.groupby(key).sum()
    return out / out.sum()


def psi(ref: pd.Series, act: pd.Series, numeric: bool) -> float:
    edges = bin_edges(ref) if numeric else None
    return psi_from_shares(shares(ref, edges), shares(act, edges))


def band(v: float) -> str:
    return "stable" if v < STABLE else ("moderate" if v <= MAJOR else "major")


def panel_drift(d: pd.DataFrame, label: str, score: str = "p") -> pd.DataFrame:
    """PSI of every model input and of the risk score: each panel vs the pooled training panels.

    `d` is a scored model frame (see `fairness.score_frame`), so the score is included.
    """
    spec = frames.SPECS[label]
    ref = d[~d["is_test"]]
    feats = [(c, True) for c in (*spec.numeric, score)] + [(c, False) for c in spec.categorical]
    rows = []
    for panel, g in d.groupby("panel"):
        for c, num in feats:
            rows.append({"label": label, "panel": int(panel), "is_test": bool(g["is_test"].iloc[0]),
                         "feature": "risk score" if c == score else c,
                         "psi": psi(ref[c], g[c], num), "n_unweighted": len(g)})  # fmt: skip
    out = pd.DataFrame(rows)
    out["band"] = out["psi"].map(band)
    return out


def performance_by_panel(d: pd.DataFrame, label: str) -> pd.DataFrame:
    """Observed vs predicted rate per panel (in-sample for training panels, held out for 28)."""
    g = d.groupby("panel").agg(n_unweighted=("y", "size"), observed=("y", "mean"),
                               predicted=("p", "mean"), is_test=("is_test", "first"))  # fmt: skip
    g["obs_exp"] = g["observed"] / g["predicted"]
    return g.reset_index().assign(label=label)
