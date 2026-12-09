"""Person-level risk models: logistic regression baseline and LightGBM (PLAN.md section 6, Phase 3).

Validation design:
  * temporal holdout: train on MEPS panels <= 27, test on panel 28 (and 29 where present),
  * grouped 5-fold CV by person inside the training panels (out-of-fold metrics, LightGBM rounds),
  * prediction models are fit UNWEIGHTED (individual risk); a survey-weighted logistic fit is a
    sensitivity check, as is retraining without 2020 data (decision D1).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from saa import config
from saa.features.frames import SPECS, LabelSpec
from saa.models import evaluate

log = logging.getLogger(__name__)

N_FOLDS = 5
SEED = 20261208
LGB_PARAMS: dict[str, object] = {
    "objective": "binary",
    "learning_rate": 0.03,
    "num_leaves": 15,
    "min_child_samples": 50,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "cat_smooth": 20,
    "verbose": -1,
    "seed": SEED,
    # Same result on every run with the same data (with the sorted frames in features.frames).
    "deterministic": True,
    "force_row_wise": True,
}
MODEL_DIR = config.DATA_DIR / "models"


def make_logistic(spec: LabelSpec) -> Pipeline:
    """Standardized numeric + one-hot categorical features, L2-penalized logistic regression."""
    pre = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)),
                          ("scale", StandardScaler())]), list(spec.numeric)),
        ("cat", OneHotEncoder(handle_unknown="ignore", drop="first", sparse_output=False),
         list(spec.categorical)),
    ])  # fmt: skip
    return Pipeline([("pre", pre), ("lr", LogisticRegression(C=1.0, max_iter=3000))])


def lgb_matrix(df: pd.DataFrame, spec: LabelSpec, categories: dict[str, list[str]]) -> pd.DataFrame:
    """Feature matrix for LightGBM with fixed category levels (same codes in train and test)."""
    x = df[list(spec.numeric)].astype(float).copy()
    for c in spec.categorical:
        x[c] = pd.Categorical(df[c].astype(str), categories=categories[c])
    return x


def _categories(df: pd.DataFrame, spec: LabelSpec) -> dict[str, list[str]]:
    return {c: sorted(df[c].astype(str).unique()) for c in spec.categorical}


def fit_lgb(x: pd.DataFrame, y: np.ndarray, rounds: int) -> lgb.Booster:
    return lgb.train(LGB_PARAMS, lgb.Dataset(x, y), num_boost_round=rounds)


def lgb_rounds(x: pd.DataFrame, y: np.ndarray, folds: list[tuple[np.ndarray, np.ndarray]]) -> int:
    """Number of boosting rounds from grouped CV with early stopping."""
    res = lgb.cv(LGB_PARAMS, lgb.Dataset(x, y), num_boost_round=3000, folds=folds,
                 stratified=False, callbacks=[lgb.early_stopping(100, verbose=False)])  # fmt: skip
    curve = next(v for k, v in res.items() if k.endswith("-mean"))
    assert isinstance(curve, list)
    return len(curve)


@dataclass
class ModelRun:
    label: str
    metrics: pd.DataFrame
    reliability: pd.DataFrame
    coefficients: pd.DataFrame
    frame: pd.DataFrame
    booster: lgb.Booster
    logistic: Pipeline
    categories: dict[str, list[str]]
    rounds: int
    notes: list[str] = field(default_factory=list)


def _metric_row(
    model: str, split: str, y: np.ndarray, p: Any, **extra: object
) -> dict[str, object]:
    return {"model": model, "split": split, **evaluate.score(y, p).as_dict(), **extra}


def run(label: str, frame: pd.DataFrame, n_boot: int = 200, save: bool = True) -> ModelRun:
    """Train, cross-validate and test both models for one label."""
    spec = SPECS[label]
    df = frame.reset_index(drop=True)
    cats = _categories(df, spec)
    tr, te = df[~df["is_test"]].reset_index(drop=True), df[df["is_test"]].reset_index(drop=True)
    ytr, yte = tr[spec.target].to_numpy(), te[spec.target].to_numpy()
    folds = list(GroupKFold(n_splits=N_FOLDS).split(tr, ytr, groups=tr["dupersid"]))
    xtr, xte = lgb_matrix(tr, spec, cats), lgb_matrix(te, spec, cats)
    rounds = lgb_rounds(xtr, ytr, folds)
    log.info("%s: %d train / %d test rows, LightGBM rounds %d", label, len(tr), len(te), rounds)

    # Out-of-fold predictions on the training panels.
    oof_lr, oof_gb = np.zeros(len(tr)), np.zeros(len(tr))
    for fit_idx, val_idx in folds:
        lr = make_logistic(spec).fit(tr.iloc[fit_idx], ytr[fit_idx])
        oof_lr[val_idx] = lr.predict_proba(tr.iloc[val_idx])[:, 1]
        gb = fit_lgb(xtr.iloc[fit_idx], ytr[fit_idx], rounds)
        oof_gb[val_idx] = gb.predict(xtr.iloc[val_idx])

    logistic = make_logistic(spec).fit(tr, ytr)
    booster = fit_lgb(xtr, ytr, rounds)
    p_lr, p_gb = logistic.predict_proba(te)[:, 1], booster.predict(xte)

    rows = []
    for name, oof, p in (("logistic", oof_lr, p_lr), ("lightgbm", oof_gb, p_gb)):
        rows.append(_metric_row(name, "cv (panels <= 27)", ytr, oof))
        lo, hi = evaluate.grouped_bootstrap_auroc(yte, p, te["dupersid"], n_boot=n_boot, seed=SEED)
        rows.append(_metric_row(name, "test (panel 28+)", yte, p, auroc_lo=lo, auroc_hi=hi))

    # Sensitivity 1: survey-weighted logistic fit (population-average rather than individual risk).
    w = tr[spec.weight].fillna(0).to_numpy()
    lr_w = make_logistic(spec).fit(tr, ytr, lr__sample_weight=w / w.mean())
    rows.append(_metric_row("logistic, survey-weighted fit", "test (panel 28+)", yte,
                            lr_w.predict_proba(te)[:, 1]))  # fmt: skip
    # Sensitivity 2 (decision D1): retrain without rows touching 2020.
    keep = ~tr["touches_2020"].to_numpy()
    if keep.sum() < len(tr):
        gb_no20 = fit_lgb(xtr[keep], ytr[keep], rounds)
        rows.append(_metric_row("lightgbm, trained without 2020", "test (panel 28+)", yte,
                                gb_no20.predict(xte), n_train=int(keep.sum())))  # fmt: skip
    # Sensitivity 3: label quality. Test rows without imputed days supplied.
    if "days_imputed" in te:
        clean = (te["days_imputed"] == 0).to_numpy()
        rows.append(
            _metric_row("lightgbm", "test, no imputed days supply", yte[clean], p_gb[clean])
        )

    metrics = pd.DataFrame(rows)
    metrics.insert(0, "label", label)
    metrics["n_train"] = metrics.get("n_train", pd.Series(dtype=float)).fillna(len(tr))
    reliability = pd.concat([
        evaluate.reliability(yte, p_gb).assign(model="lightgbm"),
        evaluate.reliability(yte, p_lr).assign(model="logistic"),
    ]).assign(label=label)  # fmt: skip

    names = logistic.named_steps["pre"].get_feature_names_out()
    coef = logistic.named_steps["lr"].coef_[0]
    w_coef = lr_w.named_steps["lr"].coef_[0]
    coefficients = pd.DataFrame(
        {
            "label": label,
            "feature": names,
            "coef": coef,
            "odds_ratio": np.exp(coef),
            "coef_weighted_fit": w_coef,
        }
    )
    coefficients = coefficients.reindex(
        coefficients["coef"].abs().sort_values(ascending=False).index
    )

    frame_out = df.copy()
    frame_out["p_lightgbm"] = booster.predict(lgb_matrix(df, spec, cats))
    out = ModelRun(label, metrics, reliability, coefficients, frame_out, booster, logistic, cats,
                   rounds)  # fmt: skip
    if save:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump({"logistic": logistic, "booster": booster, "categories": cats,
                     "rounds": rounds}, MODEL_DIR / f"{label}.joblib")  # fmt: skip
    return out
