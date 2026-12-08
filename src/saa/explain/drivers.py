"""SHAP-based global and per-class drivers for the LightGBM models.

Uses LightGBM's built-in TreeSHAP (`pred_contrib=True`): exact SHAP values on the log-odds scale.
Only aggregates (mean |SHAP| per feature, per class) leave this module, never per-person values.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from saa import config
from saa.features.frames import SPECS
from saa.models.train import ModelRun, lgb_matrix

MAX_ROWS = 20_000


def shap_values(run: ModelRun, seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """SHAP contributions (rows x features) and the matching frame rows (a sample if large)."""
    spec = SPECS[run.label]
    df = run.frame
    if len(df) > MAX_ROWS:
        df = df.sample(MAX_ROWS, random_state=seed)
    x = lgb_matrix(df, spec, run.categories)
    raw = np.asarray(run.booster.predict(x, pred_contrib=True))
    contrib = raw[:, :-1]  # last column = expected value
    return pd.DataFrame(contrib, columns=x.columns, index=df.index), df


def _direction(feature: pd.Series, contrib: pd.Series) -> str:
    """Plain-language direction: which values push predicted risk up."""
    if isinstance(feature.dtype, pd.CategoricalDtype) or feature.dtype == object:
        means = contrib.groupby(feature.astype(str)).mean()
        return f"highest: {means.idxmax()}; lowest: {means.idxmin()}"
    ok = feature.notna()
    if ok.sum() < 3 or feature[ok].nunique() < 2:
        return ""
    rho = pd.Series(feature[ok].rank()).corr(pd.Series(contrib[ok].rank()))
    return "higher value -> higher risk" if rho > 0 else "higher value -> lower risk"


def global_importance(run: ModelRun) -> pd.DataFrame:
    """Mean |SHAP| per feature over the frame (all panels), with direction."""
    contrib, df = shap_values(run)
    x = lgb_matrix(df, SPECS[run.label], run.categories)
    out = pd.DataFrame({
        "label": run.label,
        "feature": contrib.columns,
        "mean_abs_shap": contrib.abs().mean().to_numpy(),
        "direction": [_direction(x[c], contrib[c]) for c in contrib.columns],
        "n_unweighted": len(contrib),
    })  # fmt: skip
    return out.sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)


def class_drivers(run: ModelRun, top: int = 3) -> pd.DataFrame:
    """Top features by mean |SHAP| within each reported drug class (excluding the class itself).

    Classes are those with >= MIN_PERSONS_PER_CLASS persons (others are pooled as "other").
    """
    contrib, df = shap_values(run)
    x = lgb_matrix(df, SPECS[run.label], run.categories)
    feats = [c for c in contrib.columns if c != "drug_class"]
    rows = []
    for cls, idx in df.groupby("drug_class").groups.items():
        if cls == "other":
            continue
        persons = df.loc[idx, "dupersid"].nunique()
        if persons < config.MIN_CELL_SIZE_FOR_EXPORT:
            continue
        imp = contrib.loc[idx, feats].abs().mean().sort_values(ascending=False)
        for rank, (feat, val) in enumerate(imp.head(top).items(), start=1):
            rows.append({"label": run.label, "drug_class": cls, "rank": rank, "feature": feat,
                         "mean_abs_shap": float(val),
                         "direction": _direction(x.loc[idx, feat], contrib.loc[idx, feat]),
                         "n_unweighted": int(persons)})  # fmt: skip
    return pd.DataFrame(rows)


def class_risk_shift(run: ModelRun) -> pd.DataFrame:
    """Mean SHAP of the drug_class feature per class: how the class itself moves log-odds."""
    contrib, df = shap_values(run)
    g = pd.DataFrame({"drug_class": df["drug_class"], "shap": contrib["drug_class"],
                      "dupersid": df["dupersid"]})  # fmt: skip
    out = g.groupby("drug_class").agg(class_shap=("shap", "mean"),
                                      n_unweighted=("dupersid", "nunique"))  # fmt: skip
    out = out[out["n_unweighted"] >= config.MIN_CELL_SIZE_FOR_EXPORT]
    return out.reset_index().assign(label=run.label).sort_values("class_shap")
