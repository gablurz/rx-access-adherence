"""Phase 3 orchestration: train, explain, survival, cross-class; write gated aggregates + report.

Outputs (all aggregates, small-cell-checked by `saa.governance`):
  docs/figures/p3_*.csv   tables behind every number and chart
  docs/figures/p3_*.png   charts
  docs/MODEL_RESULTS.md   the metrics table and per-class driver tables
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from saa import config, governance  # noqa: E402
from saa.explain import drivers  # noqa: E402
from saa.features import frames  # noqa: E402
from saa.models import crossclass, survival, train  # noqa: E402

log = logging.getLogger(__name__)

FIG_DIR = config.REPO_ROOT / "docs" / "figures"
REPORT = config.REPO_ROOT / "docs" / "MODEL_RESULTS.md"
LABELS = ("L1", "L2", "L3")
CROSS_CLASS_LABELS = ("L1", "L2")

# Reference categorical palette (fixed order) and inks; see the dataviz palette reference.
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600")
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
DRIVER_NAMES = {
    "log_oop_30d": "OOP per 30 days (log, per SD)", "oop_share": "OOP share of cost (per SD)",
    "age_10y": "Age (per SD)",
    "low_income": "Low income (< 200% FPL)", "public_only": "Public insurance only",
    "uninsured": "Uninsured", "branded": "Branded product",
    "fair_poor_health": "Fair/poor self-rated health",
    "n_chronic_ingredients": "Other chronic drugs (per SD)", "rounds_followed": "Rounds followed",
}  # fmt: skip


# ----------------------------------------------------------------------------- helpers
def _style(ax: Axes) -> None:
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=8)
    ax.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def _save(fig: Figure, name: str) -> Path:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    path = FIG_DIR / name
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def _md(df: pd.DataFrame, fmt: dict[str, str] | None = None) -> str:
    fmt = fmt or {}
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            if pd.isna(v):
                cells.append("")
            elif c in fmt:
                cells.append(format(v, fmt[c]))
            elif isinstance(v, float):
                cells.append(f"{v:.3f}")
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _write(df: pd.DataFrame, name: str) -> pd.DataFrame:
    governance.write_csv(df, FIG_DIR / name)
    return df


# ----------------------------------------------------------------------------- figures
def fig_calibration(rel: pd.DataFrame) -> None:
    labels = list(dict.fromkeys(rel["label"]))
    fig, axes = plt.subplots(1, len(labels), figsize=(3.6 * len(labels), 3.4), squeeze=False)
    for ax, lab in zip(axes[0], labels, strict=True):
        hi = rel.query("label == @lab")[["predicted", "observed"]].to_numpy().max() * 1.05
        ax.plot([0, hi], [0, hi], color=INK2, linewidth=1, linestyle="--")
        for i, m in enumerate(("lightgbm", "logistic")):
            g = rel.query("label == @lab and model == @m")
            ax.plot(g["predicted"], g["observed"], color=SERIES[i], linewidth=2, marker="o",
                    markersize=4, label=m)  # fmt: skip
        ax.set_title(f"{lab}: {frames.SPECS[lab].target}", fontsize=9, color=INK)
        ax.set_xlabel("Predicted risk (decile mean)", fontsize=8, color=INK2)
        ax.set_ylabel("Observed rate", fontsize=8, color=INK2)
        _style(ax)
    axes[0][0].legend(frameon=False, fontsize=8)
    fig.suptitle("Calibration on the held-out panel 28", fontsize=10, color=INK)
    _save(fig, "p3_calibration.png")


def fig_shap(glob: pd.DataFrame, top: int = 10) -> None:
    labels = list(dict.fromkeys(glob["label"]))
    fig, axes = plt.subplots(1, len(labels), figsize=(4.8 * len(labels), 3.8), squeeze=False)
    for ax, lab in zip(axes[0], labels, strict=True):
        g = glob.query("label == @lab").head(top).iloc[::-1]
        ax.barh(g["feature"], g["mean_abs_shap"], color=SERIES[0], height=0.6)
        ax.set_title(f"{lab}: {frames.SPECS[lab].target}", fontsize=9, color=INK)
        ax.set_xlabel("Mean |SHAP| (log-odds)", fontsize=8, color=INK2)
        _style(ax)
        ax.grid(axis="y", visible=False)
    fig.suptitle("What the LightGBM models rely on (top features)", fontsize=10, color=INK)
    fig.tight_layout()
    _save(fig, "p3_shap_global.png")


def fig_km(km: pd.DataFrame) -> None:
    panels = [
        ("insurance", "By insurance at baseline"),
        ("oop_band", "By OOP per 30 days at start"),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6))
    for ax, (by, title) in zip(axes, panels, strict=True):
        g = km.query("group_by == @by")
        groups = list(dict.fromkeys(g["group"]))
        if by == "oop_band":
            groups = [b[2] for b in survival.OOP_BANDS if b[2] in groups]
        for i, grp in enumerate(groups[: len(SERIES)]):
            s = g.query("group == @grp")
            ax.plot([0, *s["month"]], [1.0, *s["still_filling"]], color=SERIES[i], linewidth=2,
                    marker="o", markersize=4, label=grp)  # fmt: skip
        ax.set_ylim(0, 1.02)
        ax.set_title(title, fontsize=9, color=INK)
        ax.set_xlabel("Months since start (KM read at 3-month points)", fontsize=8, color=INK2)
        ax.set_ylabel("Share still filling (weighted)", fontsize=8, color=INK2)
        ax.legend(frameon=False, fontsize=7, loc="lower left")
        _style(ax)
    fig.suptitle("Chronic new starts: time to last fill (MEPS, survey-weighted KM)", fontsize=10,
                 color=INK)  # fmt: skip
    _save(fig, "p3_km_l1.png")


COST_DRIVER = {"L1": "log_oop_30d", "L2": "oop_share"}


def fig_class_slopes(hier: pd.DataFrame) -> None:
    labels = list(dict.fromkeys(hier["label"]))
    fig, axes = plt.subplots(len(labels), 1, figsize=(7, 5.2 * len(labels)), squeeze=False)
    for ax, lab in zip(axes[:, 0], labels, strict=True):
        driver = COST_DRIVER[lab]
        g = hier.query("label == @lab and driver == @driver").sort_values("coef")
        y = range(len(g))
        ax.hlines(y, g["ci90_lo"], g["ci90_hi"], color=SERIES[0], linewidth=2)
        ax.plot(g["coef"], y, "o", color=SERIES[0], markersize=5)
        ax.axvline(0, color=INK2, linewidth=1)
        ax.axvline(g["pooled_coef"].iloc[0], color=SERIES[1], linewidth=1.5, linestyle="--",
                   label="pooled")  # fmt: skip
        ax.set_yticks(list(y), g["drug_class"], fontsize=7)
        ax.set_title(f"{lab}: {frames.SPECS[lab].target}", fontsize=9, color=INK)
        ax.set_xlabel(f"Log-odds per SD of {DRIVER_NAMES[driver].split(' (')[0]} (90% interval)",
                      fontsize=8, color=INK2)  # fmt: skip
        ax.legend(frameon=False, fontsize=7)
        _style(ax)
    fig.suptitle("Cost sensitivity by drug class (hierarchical model)", fontsize=10, color=INK)
    fig.tight_layout()
    _save(fig, "p3_class_oop_slopes.png")


# ----------------------------------------------------------------------------- run
def run(labels: Iterable[str] = LABELS, n_boot: int = 200) -> dict[str, pd.DataFrame]:
    labels = tuple(labels)
    out: dict[str, list[pd.DataFrame]] = {k: [] for k in (
        "metrics", "reliability", "shap_global", "shap_class", "class_shift",
        "interaction_tests", "per_class", "hierarchical", "verdicts", "populations")}  # fmt: skip
    km = weib = haz = None
    for lab in labels:
        spec = frames.SPECS[lab]
        frame = frames.load(lab)
        log.info("%s: %d rows", lab, len(frame))
        r = train.run(lab, frame, n_boot=n_boot)
        out["metrics"].append(r.metrics)
        out["reliability"].append(r.reliability)
        out["shap_global"].append(drivers.global_importance(r))
        out["shap_class"].append(drivers.class_drivers(r))
        out["class_shift"].append(drivers.class_risk_shift(r))
        out["populations"].append(pd.DataFrame([{
            "label": lab, "target": spec.target, "description": spec.description,
            "n_unweighted": len(frame), "persons": frame["dupersid"].nunique(),
            "event_rate": frame[spec.target].mean(), "train_rows": int((~frame["is_test"]).sum()),
            "test_rows": int(frame["is_test"].sum()), "classes_reported":
            int(frame.loc[frame["drug_class"] != "other", "drug_class"].nunique())}]))  # fmt: skip
        if lab in CROSS_CLASS_LABELS:
            cc = crossclass.run(frame, lab)
            for k, v in cc.items():
                out[k].append(v)
        if lab == "L1":
            sf = survival.survival_frame(frame)
            km = pd.concat([survival.km_curves(sf, by)
                            for by in ("insurance", "oop_band", "drug_class")])  # fmt: skip
            weib = survival.weibull_aft(sf, spec.drivers)
            haz = survival.discrete_hazard(sf, spec.drivers)

    res = {k: pd.concat(v, ignore_index=True) for k, v in out.items() if v}
    res["metrics"]["n_unweighted"] = res["metrics"]["n"]
    tests = res.get("interaction_tests")
    if tests is not None:
        n = {lab: res["verdicts"].query("label == @lab")["n_unweighted"].max() for lab in
             tests["label"].unique()}  # fmt: skip
        tests["n_unweighted"] = tests["label"].map(n)
    names = {"metrics": "p3_metrics.csv", "reliability": "p3_reliability.csv",
             "shap_global": "p3_shap_global.csv", "shap_class": "p3_shap_class_drivers.csv",
             "class_shift": "p3_class_risk_shift.csv", "populations": "p3_populations.csv",
             "interaction_tests": "p3_crossclass_interaction_tests.csv",
             "per_class": "p3_crossclass_per_class.csv",
             "hierarchical": "p3_crossclass_hierarchical.csv",
             "verdicts": "p3_crossclass_verdicts.csv"}  # fmt: skip
    for k, name in names.items():
        if k in res:
            _write(res[k], name)
    if km is not None and weib is not None and haz is not None:
        res["km"], res["weibull"], res["hazard"] = km, weib, haz
        _write(km, "p3_km_l1.csv")
        _write(weib, "p3_weibull_l1.csv")
        _write(haz, "p3_discrete_hazard_l1.csv")
        fig_km(km)
    fig_calibration(res["reliability"])
    fig_shap(res["shap_global"])
    if "hierarchical" in res:
        fig_class_slopes(res["hierarchical"])
    write_report(res)
    return res


# ----------------------------------------------------------------------------- markdown
def _star(r: pd.Series) -> str:
    sig = r["ci90_lo"] > 0 or r["ci90_hi"] < 0
    return f"{r['coef']:+.2f}{'*' if sig else ''}"


def write_report(res: dict[str, pd.DataFrame]) -> Path:
    pop, met = res["populations"], res["metrics"]
    parts = [
        "# Phase 3 model results",
        "",
        "Generated by `uv run saa models run` from MEPS panels 24–28 (2019–2024). Every number is "
        "an aggregate; the CSV behind each table is in [`figures/`](figures) and passed the "
        "small-cell gate (≥ 11 unweighted persons per cell). Labels are defined in "
        "[PLAN.md §5](PLAN.md); the L2 population was revised in Phase 3 (see PLAN.md §11).",
        "",
        "## Populations",
        "",
        _md(pop[["label", "description", "n_unweighted", "persons", "event_rate", "train_rows",
                 "test_rows", "classes_reported"]].rename(columns={"n_unweighted": "rows"}),
            {"event_rate": ".1%", "rows": ",", "persons": ",", "train_rows": ",",
             "test_rows": ","}),
        "",
        "## Metrics",
        "",
        "Train = panels ≤ 27 with grouped 5-fold CV by person (out-of-fold); test = panel 28 "
        "(L3 also panel 29), never seen in training. AUROC 95% CI resamples persons. Lift = event "
        "rate in the top 10% / 20% of predicted risk ÷ overall rate. Calibration slope 1 and "
        "intercept 0 are ideal.",
        "",
    ]  # fmt: skip
    m = met.copy()

    def _ci(r: pd.Series) -> str:
        ci = f" ({r['auroc_lo']:.3f}–{r['auroc_hi']:.3f})" if pd.notna(r.get("auroc_lo")) else ""
        return f"{r['auroc']:.3f}{ci}"

    m["auroc (95% CI)"] = m.apply(_ci, axis=1)
    main = m[m["model"].isin(["logistic", "lightgbm"]) & ~m["split"].str.contains("imputed")]
    cols = [
        "label",
        "model",
        "split",
        "n",
        "base_rate",
        "auroc (95% CI)",
        "auprc",
        "brier",
        "cal_intercept",
        "cal_slope",
        "lift_top10",
        "lift_top20",
    ]
    parts += [_md(main[cols], {"n": ",", "base_rate": ".1%"}), "",
              "**Sensitivity checks (test panel):** survey-weighted logistic fit (population-"
              "average risk), LightGBM retrained without 2020 data (decision D1), and test rows "
              "with no imputed days supply.", "",
              _md(m[~m.index.isin(main.index)][["label", "model", "split", "n", "auroc",
                                                 "auprc", "brier", "cal_slope", "lift_top10"]],
                  {"n": ","}), "",
              "![Calibration](figures/p3_calibration.png)", ""]  # fmt: skip

    g = res["shap_global"]
    parts += ["## Global drivers (SHAP)", "",
              "Mean |SHAP| of the LightGBM model on the log-odds scale, over all panels "
              "(up to 20,000 rows). Race/ethnicity is not a model input; it is kept for subgroup "
              "audits in Phase 6.", "",
              "![SHAP](figures/p3_shap_global.png)", ""]  # fmt: skip
    for lab in g["label"].unique():
        parts += [f"**{lab}**", "",
                  _md(g.query("label == @lab").head(8)[["feature", "mean_abs_shap", "direction"]]),
                  ""]  # fmt: skip

    if "verdicts" in res:
        v = res["verdicts"].copy()
        v["driver"] = v["driver"].map(DRIVER_NAMES).fillna(v["driver"])
        parts += ["## Cross-class comparison", "",
                  "Standardized drivers in three models (PLAN.md §6): pooled logistic with class × "
                  "driver interactions (likelihood-ratio test, BH-FDR), unpooled per-class "
                  "logistic for classes with ≥ 200 persons and ≥ 50 events, and a hierarchical "
                  "logistic with random intercepts and slopes by class (variational Bayes). "
                  "**Universal** = the class-specific slope has the pooled sign with a 90% "
                  "interval excluding 0 in ≥ 80% of classes. **Class-specific** = interaction "
                  "q < 0.10 and random-slope SD ≥ 0.10. Coefficients are log-odds (per SD for "
                  "continuous drivers).", "",
                  _md(v[["label", "driver", "pooled_coef", "pooled_ci90_lo", "pooled_ci90_hi",
                         "share_classes_same_sign_ci_excl_0", "slope_sd", "interaction_q_bh",
                         "verdict", "n_classes"]].rename(columns={
                      "share_classes_same_sign_ci_excl_0": "share of classes"}),
                      {"share of classes": ".0%"}), "",
                  "![Class OOP slopes](figures/p3_class_oop_slopes.png)", ""]  # fmt: skip
        h = res["hierarchical"]
        key0 = ["age_10y", "low_income", "branded", "fair_poor_health"]
        shap_top = res["shap_class"].sort_values("rank").groupby(["label", "drug_class"])[
            "feature"].agg(lambda s: ", ".join(s))  # fmt: skip
        for lab in h["label"].unique():
            key = [COST_DRIVER[lab], *key0]
            hh = h.query("label == @lab and driver in @key").copy()
            hh["cell"] = hh.apply(_star, axis=1)
            t = hh.pivot(index="drug_class", columns="driver", values="cell")[key]
            t = t.rename(columns=DRIVER_NAMES)
            n = hh.groupby("drug_class")[["n_unweighted", "events"]].first()
            t = n.join(t)
            t["SHAP top 3"] = [shap_top.get((lab, c), "") for c in t.index]
            t = t.reset_index().rename(columns={"drug_class": "class", "n_unweighted": "persons"})
            parts += [f"### Per-class drivers: {lab} ({frames.SPECS[lab].target})", "",
                      "Class-specific log-odds from the hierarchical model; * = 90% interval "
                      "excludes 0. Shrinkage pulls small classes toward the pooled value.", "",
                      _md(t, {"persons": ",", "events": ","}), ""]  # fmt: skip

    if "km" in res:
        km = res["km"].query("month in (6, 12, 18)")
        piv = km.pivot_table(index=["group_by", "group"], columns="month", values="still_filling")
        piv.columns = [f"{c} mo" for c in piv.columns]
        n = km.groupby(["group_by", "group"])["n_unweighted"].first()
        piv = piv.join(n).reset_index()
        parts += ["## Time on therapy (L1 new starts)", "",
                  "*Stopped* = no purchase after the last-fill round while still in scope; the "
                  "stop time is known only to the ~5-month round, so it is interval-censored. "
                  "Kaplan–Meier curves use the 2-year longitudinal weight with the event at the "
                  "interval midpoint (point estimates; design-based intervals come in Phase 3b). "
                  "This is a broader event than L1 (a person who refilled once and then stopped "
                  "counts here), so its rates are higher.", "",
                  "![KM](figures/p3_km_l1.png)", "",
                  _md(piv, {"6 mo": ".1%", "12 mo": ".1%", "18 mo": ".1%",
                            "n_unweighted": ","}), "",
                  "**Weibull AFT (interval-censored).** Time ratio > 1 = stays on therapy longer.",
                  "", _md(res["weibull"].assign(driver=lambda d: d["driver"].map(DRIVER_NAMES))
                          [["driver", "time_ratio", "ci_lo", "ci_hi", "p"]]), "",
                  "**Discrete-time hazard (pooled logistic over person-rounds, person-clustered "
                  "SEs).** Odds ratio > 1 = more likely to make the last fill in a given round.",
                  "", _md(res["hazard"].assign(driver=lambda d: d["driver"].map(DRIVER_NAMES))
                          [["driver", "odds_ratio", "ci_lo", "ci_hi", "p"]]), ""]  # fmt: skip
    REPORT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return REPORT
