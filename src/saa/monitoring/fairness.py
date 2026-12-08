"""Subgroup performance audit for the person-level models (MEPS only).

Each saved Phase 3 model scores its held-out test panel (panel 28). For every subgroup of
insurance, income, race/ethnicity, region, sex and age band we report how well the model ranks
risk (AUROC), whether its risks are right on average (observed / expected), and what an outreach
list built from it would do: the share of the group flagged when the top OUTREACH_SHARE of all
test rows are flagged, the share of the group's events that are caught (true-positive rate,
"equal opportunity"), and precision among the flagged.

Race/ethnicity is not a model input (PLAN.md section 11); it is used here only for the audit.
These are unweighted model-performance numbers on the test panel, not population estimates.
"""

from __future__ import annotations

from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from saa.features import frames
from saa.models import evaluate, train

OUTREACH_SHARE = 0.20  # an outreach list that reaches the top 20% of predicted risk
MIN_AUROC_N = 100  # AUROC needs n >= 100 and >= 20 events and non-events
MIN_AUROC_CLASS = 20
N_BOOT = 200
DIMENSIONS = ("insurance", "income", "race", "region", "sex", "age_band")


def age_band(age: pd.Series) -> pd.Series:
    bands = pd.cut(age, [-np.inf, 44, 64, np.inf], labels=["18-44", "45-64", "65+"])
    return bands.astype(str).where(age.notna(), "unknown")


def load_model(label: str) -> dict[str, Any]:
    bundle: dict[str, Any] = joblib.load(train.MODEL_DIR / f"{label}.joblib")
    return bundle


def score_frame(frame: pd.DataFrame, label: str, bundle: dict[str, Any]) -> pd.DataFrame:
    """Add the saved LightGBM model's risk (`p`) and the audit dimensions to a label frame."""
    spec = frames.SPECS[label]
    d = frame.reset_index(drop=True).copy()
    d["p"] = bundle["booster"].predict(train.lgb_matrix(d, spec, bundle["categories"]))
    d["y"] = d[spec.target].astype(int)
    d["age_band"] = age_band(d["age"])
    for c in DIMENSIONS:
        d[c] = d[c].astype(str).replace({"nan": "unknown", "None": "unknown",
                                         "missing": "unknown"})  # fmt: skip
    return d


def group_metrics(y: np.ndarray, p: np.ndarray, flag: np.ndarray, persons: np.ndarray,
                  seed: int = train.SEED) -> dict[str, float]:  # fmt: skip
    n, events = len(y), int(y.sum())
    row: dict[str, float] = {
        "n": n, "events": events, "base_rate": float(y.mean()), "mean_risk": float(p.mean()),
        "obs_exp": events / float(p.sum()), "flagged_share": float(flag.mean()),
        "tpr": float(flag[y == 1].mean()) if events else np.nan,
        "fpr": float(flag[y == 0].mean()) if events < n else np.nan,
        "ppv": float(y[flag].mean()) if flag.any() else np.nan,
    }  # fmt: skip
    row["auroc"] = row["auroc_lo"] = row["auroc_hi"] = np.nan
    if n >= MIN_AUROC_N and min(events, n - events) >= MIN_AUROC_CLASS:
        row["auroc"] = float(roc_auc_score(y, p))
        lo, hi = evaluate.grouped_bootstrap_auroc(y, p, pd.Series(persons), n_boot=N_BOOT,
                                                  seed=seed)  # fmt: skip
        row["auroc_lo"], row["auroc_hi"] = lo, hi
    return row


def audit(d: pd.DataFrame, label: str) -> pd.DataFrame:
    """Subgroup table for one label's scored test frame."""
    cut = float(np.quantile(d["p"], 1 - OUTREACH_SHARE))
    flag = (d["p"] >= cut).to_numpy()
    y, p, pid = d["y"].to_numpy(), d["p"].to_numpy(), d["dupersid"].to_numpy()
    rows = [{"dimension": "overall", "group": "all", **group_metrics(y, p, flag, pid)}]
    for dim in DIMENSIONS:
        for g, idx in d.groupby(dim).indices.items():
            rows.append({"dimension": dim, "group": g,
                         **group_metrics(y[idx], p[idx], flag[idx], pid[idx])})  # fmt: skip
    out = pd.DataFrame(rows)
    out.insert(0, "label", label)
    out["threshold"] = cut
    # Flagged share relative to the group's share of events: 1 = the list reaches the group in
    # proportion to its need; < 1 = under-reached.
    overall = out.iloc[0]
    out["reach_vs_need"] = (out["flagged_share"] / overall["flagged_share"]) / (
        out["base_rate"] / overall["base_rate"]
    )
    out["n_unweighted"] = out["n"]
    return out


def gaps(table: pd.DataFrame, min_n: int = MIN_AUROC_N) -> pd.DataFrame:
    """Largest between-group gap per label x dimension (groups with n >= min_n only)."""
    t = table[(table["dimension"] != "overall") & (table["n"] >= min_n)
              & (table["group"] != "unknown")]  # fmt: skip
    rows = []
    for (lab, dim), g in t.groupby(["label", "dimension"]):
        row: dict[str, object] = {"label": lab, "dimension": dim, "groups": len(g),
                                  "n_unweighted": int(g["n"].min())}  # fmt: skip
        for m in ("auroc", "obs_exp", "tpr", "reach_vs_need"):
            v = g.set_index("group")[m].dropna()
            row[f"{m}_min"], row[f"{m}_max"] = (v.min(), v.max()) if len(v) else (np.nan, np.nan)
            row[f"{m}_min_group"] = v.idxmin() if len(v) else ""
            row[f"{m}_gap"] = v.max() - v.min() if len(v) > 1 else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def quota_tradeoff(d: pd.DataFrame, label: str, dims: tuple[str, ...] = DIMENSIONS) -> pd.DataFrame:
    """What equal reach would cost: one global risk cut-off vs the top OUTREACH_SHARE within
    each group of a dimension (same list size). Reports events caught overall and the range of
    group true-positive rates under each rule."""
    y, p = d["y"].to_numpy(), d["p"].to_numpy()
    glob = p >= np.quantile(p, 1 - OUTREACH_SHARE)
    rows = []
    for dim in dims:
        within = np.zeros(len(d), dtype=bool)
        for _, idx in d.groupby(dim).indices.items():
            within[idx] = p[idx] >= np.quantile(p[idx], 1 - OUTREACH_SHARE)
        for rule, flag in (("global cut-off", glob), ("within-group quota", within)):
            tpr = {
                g: flag[idx][y[idx] == 1].mean()
                for g, idx in d.groupby(dim).indices.items()
                if len(idx) >= MIN_AUROC_N and g != "unknown" and y[idx].sum() > 0
            }
            rows.append({"label": label, "dimension": dim, "rule": rule,
                         "flagged": int(flag.sum()), "events_caught": int(y[flag].sum()),
                         "share_of_events_caught": float(y[flag].sum() / y.sum()),
                         "tpr_min": min(tpr.values()), "tpr_max": max(tpr.values()),
                         "tpr_gap": max(tpr.values()) - min(tpr.values()),
                         "n_unweighted": len(d)})  # fmt: skip
    return pd.DataFrame(rows)
