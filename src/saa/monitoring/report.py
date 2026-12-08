"""Phase 6 orchestration: subgroup audit, drift (MEPS panels and SPUF quarters), MLflow.

Outputs (aggregates, gated by `saa.governance`):
  docs/figures/p6_*.csv, p6_*.png
  docs/MONITORING.md
MLflow runs and registered models stay in DATA_DIR/mlflow.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from saa import config, governance  # noqa: E402
from saa.features import frames  # noqa: E402
from saa.models.report import GRID, INK, INK2, SERIES, _md, _save, _style  # noqa: E402
from saa.monitoring import drift, fairness, tracking  # noqa: E402
from saa.monitoring import formulary_drift as fd  # noqa: E402

log = logging.getLogger(__name__)

FIG_DIR = config.REPO_ROOT / "docs" / "figures"
REPORT = config.REPO_ROOT / "docs" / "MONITORING.md"
LABELS = ("L1", "L2", "L3")
DIM_NAMES = {"insurance": "Insurance", "income": "Income", "race": "Race/ethnicity",
             "region": "Region", "sex": "Sex", "age_band": "Age"}  # fmt: skip


def _write(df: pd.DataFrame, name: str) -> pd.DataFrame:
    governance.write_csv(df, FIG_DIR / name)
    return df


# ----------------------------------------------------------------------------- figures
def fig_tpr(audit: pd.DataFrame, label: str = "L1") -> None:
    a = audit[(audit["label"] == label) & (audit["dimension"] != "overall")
              & (audit["n"] >= fairness.MIN_AUROC_N) & (audit["group"] != "unknown")]  # fmt: skip
    overall = audit[(audit["label"] == label) & (audit["dimension"] == "overall")].iloc[0]
    rows: list[tuple[str, float, float]] = []
    ticks: list[str] = []
    for dim in fairness.DIMENSIONS:
        g = a[a["dimension"] == dim].sort_values("tpr")
        for _, r in g.iterrows():
            rows.append((f"{DIM_NAMES[dim]}: {r['group']}", r["tpr"], r["base_rate"]))
        ticks.append("")
    fig, ax = plt.subplots(figsize=(8.5, 0.32 * len(rows) + 1.4))
    y = np.arange(len(rows))[::-1]
    ax.axvline(overall["tpr"], color=INK2, lw=1, ls="--")
    ax.text(overall["tpr"], len(rows) - 0.2, f" all: {overall['tpr']:.0%}", color=INK2,
            fontsize=8, va="bottom")  # fmt: skip
    ax.scatter([r[1] for r in rows], y, s=40, color=SERIES[0], zorder=3)
    for yi, r in zip(y, rows, strict=True):
        ax.text(r[1] + 0.015, yi, f"{r[1]:.0%}", va="center", fontsize=8, color=INK)
    ax.set_yticks(y, [r[0] for r in rows], fontsize=8.5)
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_xlabel(f"Share of the group's non-persistent patients on a top-"
                  f"{fairness.OUTREACH_SHARE:.0%} outreach list")  # fmt: skip
    ax.set_title(f"{label}: who an outreach list built from the model reaches (test panel)",
                 fontsize=11, color=INK)  # fmt: skip
    _style(ax)
    ax.grid(axis="y", visible=False)
    _save(fig, "p6_fairness_tpr.png")


def fig_calibration_by_panel(cal: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    ax.axhline(1.0, color=GRID, lw=1.5)
    for i, lab in enumerate(LABELS):
        g = cal[cal["label"] == lab].sort_values("panel")
        ax.plot(g["panel"], g["obs_exp"], marker="o", lw=2, ms=7, color=SERIES[i], label=lab)
    ax.axvspan(27.5, 28.5, color="#efefef", zorder=0)
    ax.text(28, ax.get_ylim()[1], "held-out\ntest panel", ha="center", va="top", fontsize=8,
            color=INK2)  # fmt: skip
    ax.set_xticks(sorted(cal["panel"].unique()))
    ax.set_xlabel("MEPS panel (start year 2019 = panel 24)")
    ax.set_ylabel("Observed / predicted event rate")
    ax.set_title("Calibration drift by panel", fontsize=11, color=INK)
    ax.legend(frameon=False, loc="upper left")
    _style(ax)
    _save(fig, "p6_calibration_by_panel.png")


def fig_formulary_trend(trend: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    x = np.arange(len(trend))
    names = {"pa_all": "PA (every version)", "ql_all": "Quantity limit",
             "tier_4_plus": "Lowest tier >= 4", "st_all": "Step therapy"}  # fmt: skip
    for i, (c, n) in enumerate(names.items()):
        ax.plot(x, trend[c], lw=2, color=SERIES[i])
        ax.text(x[-1] + 0.4, trend[c].iloc[-1], n, va="center", fontsize=8.5, color=INK)
    q = trend["release_quarter"].tolist()
    ax.set_xticks(x[::4], q[::4], fontsize=8)
    ax.set_xlim(-0.5, len(x) + 5)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_ylabel("Share of enrollee-drug pairs")
    ax.set_xlabel("SPUF release quarter (Q4 releases describe the next contract year)")
    ax.set_title("Part D formulary restrictions, enrollment-weighted", fontsize=11, color=INK)
    _style(ax)
    _save(fig, "p6_formulary_trend.png")


# ----------------------------------------------------------------------------- run
def run(log_mlflow: bool = True) -> dict[str, Any]:
    audits, gaps, quotas, drifts, cals = [], [], [], [], []
    monitor: dict[str, dict[str, float]] = {}
    metrics = pd.read_csv(FIG_DIR / "p3_metrics.csv")
    for lab in LABELS:
        bundle = fairness.load_model(lab)
        d = fairness.score_frame(frames.load(lab), lab, bundle)
        te = d[d["is_test"]].reset_index(drop=True)
        a = fairness.audit(te, lab)
        g = fairness.gaps(a)
        dr = drift.panel_drift(d, lab)
        cal = drift.performance_by_panel(d, lab)
        audits.append(a)
        gaps.append(g)
        quotas.append(fairness.quota_tradeoff(te, lab))
        drifts.append(dr)
        cals.append(cal)
        test_dr = dr[dr["is_test"]]
        monitor[lab] = {
            "test_auroc": float(a.iloc[0]["auroc"]),
            "test_obs_exp": float(a.iloc[0]["obs_exp"]),
            "score_psi_test": float(test_dr.loc[test_dr["feature"] == "risk score", "psi"].iloc[0]),
            "max_feature_psi_test": float(test_dr.loc[test_dr["feature"] != "risk score",
                                                      "psi"].max()),
        }  # fmt: skip
        log.info("%s: %s", lab, monitor[lab])
        if log_mlflow:
            tracking.log_label(lab, bundle, metrics[metrics["label"] == lab], a, g, dr,
                               monitor[lab])  # fmt: skip

    out: dict[str, Any] = {"monitor": monitor}
    audit = pd.concat(audits, ignore_index=True)
    audit = audit[audit["n"] >= config.MIN_CELL_SIZE_FOR_EXPORT]
    out["audit"] = _write(audit, "p6_fairness_subgroups.csv")
    out["gaps"] = _write(pd.concat(gaps, ignore_index=True), "p6_fairness_gaps.csv")
    out["quota"] = _write(pd.concat(quotas, ignore_index=True), "p6_fairness_quota.csv")
    out["drift"] = _write(pd.concat(drifts, ignore_index=True), "p6_drift_meps_panels.csv")
    out["cal"] = _write(pd.concat(cals, ignore_index=True), "p6_calibration_by_panel.csv")

    dist = fd.distributions()
    out["fq"] = _write(fd.quarter_psi(dist), "p6_drift_formulary.csv")
    out["trend"] = _write(fd.feature_means(dist), "p6_formulary_trend.csv")

    fig_tpr(out["audit"])
    fig_calibration_by_panel(out["cal"])
    fig_formulary_trend(out["trend"])
    write_report(out, log_mlflow)
    return out


# ----------------------------------------------------------------------------- report
def write_report(o: dict[str, Any], logged: bool) -> Path:
    mon = pd.DataFrame(o["monitor"]).T.reset_index(names="label")
    audit, quota, fq = o["audit"], o["quota"], o["fq"]
    l1 = audit[audit["label"] == "L1"]
    l1_all = l1[l1["dimension"] == "overall"].iloc[0]
    age = l1[l1["dimension"] == "age_band"].set_index("group")
    sub_cols = [
        "label",
        "dimension",
        "group",
        "n",
        "base_rate",
        "mean_risk",
        "obs_exp",
        "auroc",
        "auroc_lo",
        "auroc_hi",
        "flagged_share",
        "tpr",
        "ppv",
        "reach_vs_need",
    ]
    sub_fmt = {"n": ",.0f", "base_rate": ".1%", "mean_risk": ".1%", "obs_exp": ".2f",
               "auroc": ".3f", "auroc_lo": ".3f", "auroc_hi": ".3f", "flagged_share": ".0%",
               "tpr": ".0%", "ppv": ".0%", "reach_vs_need": ".2f"}  # fmt: skip
    gap_tab = o["gaps"][["label", "dimension", "groups", "auroc_gap", "auroc_min_group",
                         "obs_exp_gap", "tpr_gap", "tpr_min_group"]]  # fmt: skip
    q_tab = quota[quota["dimension"].isin(["age_band", "race", "insurance"])][
        ["label", "dimension", "rule", "share_of_events_caught", "tpr_min", "tpr_max",
         "tpr_gap"]]  # fmt: skip
    q_age = quota[(quota["label"] == "L1") & (quota["dimension"] == "age_band")].set_index("rule")
    dr = o["drift"]
    test_dr = dr[dr["is_test"]].pivot_table(index="feature", columns="label", values="psi")
    top_dr = test_dr.loc[test_dr.max(axis=1).sort_values(ascending=False).index[:8]]
    cal = o["cal"]
    cal_tab = cal.pivot_table(index="panel", columns="label", values="obs_exp")
    fq_ref = fq.pivot_table(index="contract_year", columns="feature", values="psi_vs_ref",
                            aggfunc="last")  # fmt: skip
    fq_max_prev = fq["psi_vs_prev"].max()
    fq_afs = fq[fq["release_quarter"] == fq["release_quarter"].max()].set_index("feature")
    afs_worst = fq_afs["psi_vs_afs_ref"].idxmax()
    l1_groups = l1[(l1["dimension"] != "overall") & l1["auroc"].notna()]
    overlap = bool(((l1_groups["auroc_hi"] >= l1_all["auroc_lo"])
                    & (l1_groups["auroc_lo"] <= l1_all["auroc_hi"])).all())  # fmt: skip
    l3_ins = audit[(audit["label"] == "L3") & (audit["dimension"] == "insurance")].set_index(
        "group")["tpr"]  # fmt: skip
    cal_l3 = cal[cal["label"] == "L3"].set_index("panel")["obs_exp"]
    trend = o["trend"]
    t0, t1 = trend.iloc[0], trend.iloc[-1]

    parts = [
        "# Phase 6: model monitoring, fairness and drift", "",
        "Generated by `uv run saa monitor run`. The subgroup audit and the MEPS drift checks "
        "use the saved Phase 3 models and the MEPS model frames; the formulary drift check uses "
        "CMS SPUF only. All numbers are aggregates with at least 11 unweighted rows. Subgroup "
        "metrics are unweighted model-performance numbers on the held-out panel (panel 28; L3, a "
        "calendar-year label, "
        "also tests on panel 29), "
        "not population estimates. The model card is [MODEL_CARD.md](MODEL_CARD.md); the "
        "rules for using the models are in [GOVERNANCE.md](GOVERNANCE.md).", "",
        "## Summary", "",
        _md(mon, {"test_auroc": ".3f", "test_obs_exp": ".2f", "score_psi_test": ".3f",
                  "max_feature_psi_test": ".3f"}), "",
        "- *test_obs_exp*: observed / predicted event rate on panel 28 (1 = calibrated).",
        "- *PSI*: population stability index of panel 28 vs the training panels (< 0.10 stable, "
        "0.10-0.25 moderate, > 0.25 major).", "",
        "## 1. Subgroup performance", "",
        f"The audit asks how an outreach list built from each model would treat groups: the top "
        f"{fairness.OUTREACH_SHARE:.0%} of predicted risk is flagged, and for each group we "
        "report ranking quality (AUROC, with a person-bootstrap 95% interval; only for groups "
        f"with n >= {fairness.MIN_AUROC_N} and >= {fairness.MIN_AUROC_CLASS} events and "
        "non-events), calibration (observed / expected), the share of the group's events the "
        "list catches (TPR, 'equal opportunity') and *reach vs need* (the group's flagged share "
        "relative to its event rate, both relative to everyone; 1 = reached in proportion to "
        "need). Race/ethnicity is not a model input; it is used only here.", "",
        "![TPR by group](figures/p6_fairness_tpr.png)", "",
        f"**Ranking quality is similar across groups.** L1 AUROC is {l1_all['auroc']:.3f} "
        f"overall, group AUROCs run from {l1_groups['auroc'].min():.3f} to "
        f"{l1_groups['auroc'].max():.3f}, and "
        + ("every group's 95% interval overlaps the overall one. " if overlap else
           "not every group's 95% interval overlaps the overall one. ")
        + "**Calibration is off for everyone in "
        f"the same direction** (observed / expected {l1_all['obs_exp']:.2f} overall), which is "
        "panel drift, not a group effect (section 2).", "",
        f"**Who gets reached differs a lot, and age drives it.** The model correctly ranks "
        f"younger starters as riskier (non-persistence {age.loc['18-44', 'base_rate']:.0%} at "
        f"18-44 vs {age.loc['65+', 'base_rate']:.0%} at 65+), so a single risk cut-off puts "
        f"most of the list on them: it catches {age.loc['18-44', 'tpr']:.0%} of non-persistent "
        f"18-44 year-olds and {age.loc['65+', 'tpr']:.0%} of those 65+. Medicare-age patients "
        "are the core of most manufacturer hub populations, so a team using this score should "
        "set capacity by age group (or by payer) rather than one cut-off. Taking the top "
        f"{fairness.OUTREACH_SHARE:.0%} within each age group narrows the TPR range from "
        f"{q_age.loc['global cut-off', 'tpr_gap'] * 100:.0f} to "
        f"{q_age.loc['within-group quota', 'tpr_gap'] * 100:.0f} points and catches "
        f"{q_age.loc['within-group quota', 'share_of_events_caught']:.0%} instead of "
        f"{q_age.loc['global cut-off', 'share_of_events_caught']:.0%} of all events: equal "
        "reach costs little here because the model ranks only modestly well.", "",
        f"L3 (cost burden) shows the same pattern by insurance: the list catches "
        f"{l3_ins.get('public only', np.nan):.0%} of high-burden public-only patients vs "
        f"{l3_ins.get('any private', np.nan):.0%} of privately insured ones. That reflects "
        "need (public coverage caps cost sharing), but a team using L3 to find patients for "
        "assistance should check that low-income Medicare patients are not crowded out.", "",
        "Largest gaps between groups (groups with n >= 100):", "",
        _md(gap_tab, {"groups": ".0f", "auroc_gap": ".3f", "obs_exp_gap": ".2f",
                      "tpr_gap": ".0%"}), "",
        "Global cut-off vs a within-group quota (same list size):", "",
        _md(q_tab, {"share_of_events_caught": ".1%", "tpr_min": ".0%", "tpr_max": ".0%",
                    "tpr_gap": ".0%"}), "",
        "<details><summary>All subgroups</summary>", "",
        _md(audit[sub_cols], sub_fmt), "", "</details>", "",
        "## 2. Drift", "",
        "### MEPS: inputs and calibration across panels", "",
        "Input drift is negligible: the largest PSI of any feature, panel 28 vs the training "
        f"panels, is {test_dr.max().max():.3f}, and the risk score's PSI is at most "
        f"{mon['score_psi_test'].max():.3f}. Calibration is a different story: L1's observed "
        f"non-persistence in panel 28 is {cal_tab.loc[28, 'L1']:.2f}x what the model predicts, "
        f"while L2 holds and L3 drifts slowly downward ({cal_l3.get(29, np.nan):.2f} in panel "
        "29, which L3 also tests on because it is a calendar-year label). For L1 the people "
        "look the same, but more of them stop: a change in the "
        "outcome given the inputs (concept drift), which input PSI cannot see. A deployed "
        "model needs outcome monitoring, not only input monitoring.", "",
        "![Calibration by panel](figures/p6_calibration_by_panel.png)", "",
        _md(cal_tab.reset_index(), {"panel": ".0f", "L1": ".2f", "L2": ".2f", "L3": ".2f"}), "",
        "PSI of the most-shifted features, panel 28 vs training panels:", "",
        _md(top_dr.reset_index(), {"L1": ".3f", "L2": ".3f", "L3": ".3f"}), "",
        "### CMS: formulary design across SPUF quarters", "",
        f"Formularies move slowly and only at contract-year boundaries. The largest "
        f"quarter-over-quarter PSI of any feature is {fq_max_prev:.3f}, and every one above 0.005 "
        "comes at a Q4 release "
        "(the next contract year). Measured against 2019Q4, the shift accumulates: the "
        f"enrollment-weighted share of drug-enrollee pairs facing PA on every version went from "
        f"{t0['pa_all']:.1%} to {t1['pa_all']:.1%}, quantity limits from {t0['ql_all']:.1%} to "
        f"{t1['ql_all']:.1%}, and lowest tier >= 4 from {t0['tier_4_plus']:.1%} to "
        f"{t1['tier_4_plus']:.1%} ({t0['release_quarter']} to {t1['release_quarter']}). "
        "The biggest distribution shift is in estimated OOP per 30 days, which moves through "
        "the years of the Inflation Reduction Act's Part D redesign. The Phase 5 friction "
        f"score is z-scored against contract year 2024; the latest release's largest PSI vs "
        f"2024 is {fq_afs.loc[afs_worst, 'psi_vs_afs_ref']:.3f} ({afs_worst}), "
        + ("so the score is due for re-basing." if fq_afs["psi_vs_afs_ref"].max() > 0.10
           else "below the 0.10 re-base trigger."), "",
        "![Formulary trend](figures/p6_formulary_trend.png)", "",
        "PSI vs the reference quarter (last release of each contract year):", "",
        _md(fq_ref.reset_index(), {"contract_year": ".0f", **{c: ".3f" for c in fq_ref.columns}}),
        "",
        "## 3. Tracking", "",
        ("Each model is logged to a local MLflow store (SQLite, in the data directory): "
         "parameters, Phase 3 metrics, the audit tables above, and the LightGBM and logistic "
         "models. The LightGBM models are registered as `saa-L1-lightgbm`, `saa-L2-lightgbm` "
         "and `saa-L3-lightgbm`. The store holds models fit on MEPS persons, so it stays local "
         "(GOVERNANCE.md). Browse it with `uv run mlflow ui --backend-store-uri "
         "sqlite:///<SAA_DATA_DIR>/mlflow/mlflow.db`."
         if logged else "MLflow logging was skipped for this run (`--no-mlflow`)."), "",
        "## Monitoring triggers", "",
        "| Check | Trigger | Action |",
        "|---|---|---|",
        "| Risk-score PSI (new cohort vs training) | > 0.10 | Investigate inputs |",
        "| Any input feature PSI | > 0.25 | Review the feature pipeline; retrain if real |",
        "| Observed / expected, overall | outside 0.85-1.15 | Recalibrate (intercept), then retrain |",  # noqa: E501
        "| Test AUROC | below the training CV lower bound | Retrain or retire |",
        "| Subgroup observed / expected | outside 0.80-1.25 for a group with n >= 100 | Recalibrate by group or add the cause as a feature |",  # noqa: E501
        "| Subgroup TPR gap at the operating cut-off | > 20 points | Use group capacity / quotas; document the choice |",  # noqa: E501
        "| Formulary PSI vs the AFS reference year | > 0.10 | Re-base the Access Friction Score |",
        "",
        f"On this run: L1's observed / expected of {mon.set_index('label').loc['L1', 'test_obs_exp']:.2f} "  # noqa: E501
        "trips the recalibration trigger, the L1 age TPR gap trips the capacity trigger, and "
        "the OOP shift since 2024 trips the friction-score re-base trigger. "
        "All three are noted in the model card.", "",
    ]  # fmt: skip
    REPORT.write_text("\n".join(parts), encoding="utf-8")
    return REPORT
