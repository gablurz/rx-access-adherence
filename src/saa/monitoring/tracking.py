"""Local MLflow tracking and model registry for the person-level models.

Everything lives under DATA_DIR/mlflow (gitignored): a SQLite tracking store and an artifact
folder. The models were fit on MEPS persons, so neither the registry nor its artifacts are ever
pushed to a shared server or committed (GOVERNANCE.md). View with:

    uv run mlflow ui --backend-store-uri sqlite:///<SAA_DATA_DIR>/mlflow/mlflow.db
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from saa import config
from saa.features import frames
from saa.models import train

MLFLOW_DIR = config.DATA_DIR / "mlflow"
EXPERIMENT = "saa-person-models"
REGISTERED = "saa-{label}-lightgbm"


def tracking_uri() -> str:
    return f"sqlite:///{(MLFLOW_DIR / 'mlflow.db').as_posix()}"


def _mlflow() -> Any:
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    MLFLOW_DIR.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(tracking_uri())
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        mlflow.create_experiment(EXPERIMENT,
                                 artifact_location=(MLFLOW_DIR / "artifacts").as_uri())  # fmt: skip
    mlflow.set_experiment(EXPERIMENT)
    return mlflow


def _metric_name(s: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "_-./ " else "_" for ch in s).replace(" ", "_")


def log_label(label: str, bundle: dict[str, Any], metrics: pd.DataFrame,
              audit: pd.DataFrame, gaps: pd.DataFrame, drift: pd.DataFrame,
              monitor: dict[str, float]) -> str:  # fmt: skip
    """One MLflow run per label: parameters, Phase 3 metrics, Phase 6 audit, model, registry."""
    mlflow = _mlflow()
    spec = frames.SPECS[label]
    with mlflow.start_run(run_name=f"{label} lightgbm") as run:
        mlflow.set_tags({
            "label": label, "target": spec.target, "description": spec.description,
            "data": "AHRQ MEPS panels 24-27 (train), 28 (test); public use, DUA applies",
            "governance": "local only; trained on MEPS persons; do not push or share",
            "intended_use": "prioritize outreach; never to deny or restrict support",
        })  # fmt: skip
        mlflow.log_params({**{f"lgb_{k}": v for k, v in train.LGB_PARAMS.items()},
                           "rounds": bundle["rounds"], "cv_folds": train.N_FOLDS,
                           "numeric_features": ",".join(spec.numeric),
                           "categorical_features": ",".join(spec.categorical),
                           "race_is_input": False})  # fmt: skip
        for _, r in metrics.iterrows():
            prefix = _metric_name(f"{r['model']}.{r['split']}")
            for m in ("auroc", "auprc", "brier", "cal_intercept", "cal_slope", "lift_top10"):
                if pd.notna(r.get(m)):
                    mlflow.log_metric(f"{prefix}.{m}", float(r[m]))
        for _, g in gaps.iterrows():
            for m in ("auroc_gap", "obs_exp_gap", "tpr_gap"):
                if pd.notna(g[m]):
                    mlflow.log_metric(f"fairness.{g['dimension']}.{m}", float(g[m]))
        for k, v in monitor.items():
            mlflow.log_metric(f"monitor.{k}", float(v))
        with tempfile.TemporaryDirectory() as tmp:
            for name, df in (
                ("subgroup_audit", audit),
                ("fairness_gaps", gaps),
                ("panel_drift", drift),
                ("metrics", metrics),
            ):
                path = Path(tmp) / f"{name}.csv"
                df.to_csv(path, index=False)
                mlflow.log_artifact(str(path), artifact_path="phase6")
        mlflow.lightgbm.log_model(bundle["booster"], name="lightgbm",
                                  registered_model_name=REGISTERED.format(label=label))  # fmt: skip
        # skops serialization (MLflow 3 default); numpy.dtype comes from the one-hot encoder.
        mlflow.sklearn.log_model(bundle["logistic"], name="logistic",
                                 skops_trusted_types=["numpy.dtype"])  # fmt: skip
        return str(run.info.run_id)
