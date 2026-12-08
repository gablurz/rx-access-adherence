"""Monitoring triggers (MONITORING.md, MODEL_CARD.md) and which of them fire on a run."""

from __future__ import annotations

import pandas as pd

SCORE_PSI = 0.10
FEATURE_PSI = 0.25
OBS_EXP = (0.90, 1.10)  # overall observed / expected
SUBGROUP_OBS_EXP = (0.80, 1.25)  # groups with n >= SUBGROUP_MIN_N
SUBGROUP_MIN_N = 100
TPR_GAP = 0.20
AFS_PSI = 0.10

TABLE = [
    "| Check | Trigger | Action |",
    "|---|---|---|",
    f"| Risk-score PSI (new cohort vs training) | > {SCORE_PSI:.2f} | Investigate inputs |",
    f"| Any input feature PSI | > {FEATURE_PSI:.2f} | Review the feature pipeline; retrain if "
    "real |",
    f"| Observed / expected, overall | outside {OBS_EXP[0]:.2f}-{OBS_EXP[1]:.2f} | Recalibrate "
    "(intercept), then retrain |",
    "| Test AUROC | below the training CV lower bound | Retrain or retire |",
    f"| Subgroup observed / expected | outside {SUBGROUP_OBS_EXP[0]:.2f}-"
    f"{SUBGROUP_OBS_EXP[1]:.2f} for a group with n >= {SUBGROUP_MIN_N} | Recalibrate by group "
    "or add the cause as a feature |",
    f"| Subgroup TPR gap at the operating cut-off | > {TPR_GAP * 100:.0f} points | Use group "
    "capacity / quotas; document the choice |",
    f"| Formulary PSI vs the AFS reference year | > {AFS_PSI:.2f} | Re-base the Access Friction "
    "Score |",
]


def outside(v: float, band: tuple[float, float]) -> bool:
    return not band[0] <= v <= band[1]


def fired(monitor: pd.DataFrame, audit: pd.DataFrame, gaps: pd.DataFrame,
          afs_psi: pd.Series) -> list[str]:  # fmt: skip
    """Plain-language list of the triggers that fire. `monitor` is indexed by label."""
    out: list[str] = []
    for lab, r in monitor.iterrows():
        if r["score_psi_test"] > SCORE_PSI:
            out.append(f"{lab}: risk-score PSI {r['score_psi_test']:.2f}")
        if r["max_feature_psi_test"] > FEATURE_PSI:
            out.append(f"{lab}: a feature PSI of {r['max_feature_psi_test']:.2f}")
        if outside(r["test_obs_exp"], OBS_EXP):
            out.append(f"{lab}: observed / expected {r['test_obs_exp']:.2f} (recalibrate)")
    sub = audit[(audit["dimension"] != "overall") & (audit["n"] >= SUBGROUP_MIN_N)
                & (audit["group"] != "unknown")]  # fmt: skip
    for _, r in sub.iterrows():
        if outside(r["obs_exp"], SUBGROUP_OBS_EXP):
            out.append(
                f"{r['label']}: observed / expected {r['obs_exp']:.2f} for "
                f"{r['dimension'].replace('_', ' ')} = {r['group']} (n = {r['n']:,})"
            )
    for _, g in gaps.iterrows():
        if g["tpr_gap"] > TPR_GAP:
            out.append(
                f"{g['label']}: TPR gap of {g['tpr_gap'] * 100:.0f} points by "
                f"{g['dimension'].replace('_', ' ')} (lowest: {g['tpr_min_group']})"
            )
    for f, v in afs_psi.items():
        if v > AFS_PSI:
            out.append(f"Formulary: {f} PSI {v:.2f} vs contract year 2024 (re-base the AFS)")
    return out
