"""Phase 4 runner: affordability (MEPS, DML) and access (Part D panel) estimates and report.

The two analyses never share data: affordability reads only MEPS frames, the access panel only CMS
tables. Every exported table goes through the governance gate.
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
from matplotlib.figure import Figure  # noqa: E402

from saa import config, governance  # noqa: E402
from saa.causal import access_panel as ap  # noqa: E402
from saa.causal import affordability as af  # noqa: E402
from saa.models.report import INK, INK2, SERIES, _md, _style  # noqa: E402

log = logging.getLogger(__name__)
FIG_DIR = config.REPO_ROOT / "docs" / "figures"
REPORT = config.REPO_ROOT / "docs" / "CAUSAL_RESULTS.md"
OVB_GRID = (0.01, 0.02, 0.05, 0.10)


def _write(df: pd.DataFrame, name: str) -> pd.DataFrame:
    governance.write_csv(df, FIG_DIR / name)
    return df


def _save(fig: Figure, name: str) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / name, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------- figures
def fig_copay_cap(g: pd.DataFrame) -> None:
    c = g[g["dimension"] == "drug_class"].sort_values("cap_retained_per_1000")
    fig, ax = plt.subplots(figsize=(8, 0.32 * len(c) + 1.4))
    y = np.arange(len(c))
    sig = c["cap_retained_lo"] > 0
    ax.hlines(y, c["cap_retained_lo"], c["cap_retained_hi"], color=SERIES[0], lw=2)
    ax.scatter(c["cap_retained_per_1000"], y, s=36, zorder=3,
               color=[SERIES[0] if s else "white" for s in sig], edgecolor=SERIES[0])  # fmt: skip
    ax.axvline(0, color=INK2, lw=0.8)
    labels = [f"{n}  ({s:.0%} pay > ${af.CAP:.0f})" for n, s in
              zip(c["group"], c["share_above_cap"], strict=True)]  # fmt: skip
    ax.set_yticks(y, labels)
    ax.set_xlabel(f"Additional persistent patients per 1,000 new starts if OOP were capped at "
                  f"${af.CAP:.0f} per 30 days (95% interval)", fontsize=8, color=INK2)  # fmt: skip
    ax.set_title("Where would copay support keep patients on therapy? (MEPS new starts, DML)",
                 fontsize=10, color=INK)  # fmt: skip
    _style(ax)
    fig.text(0.01, -0.02, "Filled dot: interval excludes 0. Estimate = class effect of OOP x how "
             "far the cap lowers OOP; it assumes no unmeasured confounding.", fontsize=7,
             color=INK2)  # fmt: skip
    _save(fig, "p4_copay_cap_by_class.png")


def fig_sensitivity(s: pd.DataFrame) -> None:
    d = s[~s["variant"].str.startswith("negative-control")].iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 0.42 * len(d) + 1.2))
    y = np.arange(len(d))
    ax.hlines(y, d["pp_ci_lo"], d["pp_ci_hi"], color=SERIES[0], lw=2)
    ax.scatter(d["pp_per_10"], y, s=34, color=SERIES[0], zorder=3)
    ax.axvline(0, color=INK2, lw=0.8)
    ax.set_yticks(y, d["variant"])
    ax.set_xlabel("Persistence points lost per +$10 OOP per 30 days (95% interval)", fontsize=8,
                  color=INK2)  # fmt: skip
    ax.set_title("Effect of OOP cost on persistence: primary estimate and checks", fontsize=10,
                 color=INK)  # fmt: skip
    _style(ax)
    _save(fig, "p4_affordability_sensitivity.png")


def _pct(v: pd.Series) -> pd.Series:
    return (np.exp(v) - 1) * 100


def fig_event_study(es: pd.DataFrame) -> None:
    panels = [("gain", "all events", "PA added (all events)"),
              ("gain", "excluding GLP-1 agonists", "PA added (excluding GLP-1 agonists)"),
              ("loss", "all events", "PA removed")]  # fmt: skip
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4), sharey=True)
    for ax, (direction, sample, title) in zip(axes, panels, strict=True):
        d = es[(es["direction"] == direction) & (es["sample"] == sample)
               & (es["outcome"] == "log_claims")].sort_values("rel")  # fmt: skip
        ax.fill_between(d["rel"], _pct(d["ci_lo"]), _pct(d["ci_hi"]), color=SERIES[0], alpha=0.18,
                        lw=0)  # fmt: skip
        ax.plot(d["rel"], _pct(d["coef"]), color=SERIES[0], lw=2, marker="o", ms=5)
        ax.axhline(0, color=INK2, lw=0.8)
        ax.axvline(-0.5, color=INK2, lw=0.8, ls="--")
        n = int(d["n_event_ingredients"].max()) if len(d) else 0
        ax.set_title(f"{title}\n{n} ingredients", fontsize=9, color=INK)
        ax.set_xlabel("Years since the PA change", fontsize=8, color=INK2)
        _style(ax)
    axes[0].set_ylabel("Part D claims vs. clean controls (%)", fontsize=8, color=INK2)
    fig.suptitle("Event study: Part D claims around a >= 15-point change in prior-auth share",
                 fontsize=10, color=INK, y=1.04)  # fmt: skip
    fig.text(0.01, -0.06, "Year -1 = 0 by construction. Stacked design, ingredient x state and "
             "state x year effects, 95% CIs clustered by ingredient. Part D prescriber data, "
             "2019-2024.", fontsize=7, color=INK2)  # fmt: skip
    fig.tight_layout()
    _save(fig, "p4_pa_event_study.png")


# ----------------------------------------------------------------------------- runs
def run_affordability() -> dict[str, Any]:
    d = af.load()
    r = af.residualize(d)
    base = af.final_stage(r)
    groups = af.group_effects(d, r)
    eq = af.equality_test(groups)
    sens = af.sensitivity(d, r)
    bench = af.benchmarks(d, r, base["theta"])
    forest, info, cate = af.causal_forest(d)
    blp = af.blp_test(r, cate)
    scale = af.per_10(d) * 100
    grid = []
    for k in OVB_GRID:
        b = af.ovb_bound(r, base["theta"], k, k)
        grid.append({"confounder_strength": f"cy2 = cd2 = {k:.0%}", "bias_pp": b * scale,
                     "pp_ci_lo_adj": (base["ci_lo"] - b) * scale,
                     "pp_ci_hi_adj": (base["ci_hi"] + b) * scale,
                     "n_unweighted": base["n_unweighted"]})  # fmt: skip
    for _, row in bench.iterrows():
        b = row["bias_bound_1x"]
        grid.append({"confounder_strength": f"as strong as {row['benchmark']}",
                     "bias_pp": b * scale, "pp_ci_lo_adj": (base["ci_lo"] - b) * scale,
                     "pp_ci_hi_adj": (base["ci_hi"] + b) * scale,
                     "n_unweighted": base["n_unweighted"]})  # fmt: skip
    rv = {"rv_estimate": af.robustness_value(r, base["theta"]),
          "rv_ci": af.robustness_value(r, base["theta"], base["se"])}  # fmt: skip
    forest = forest.merge(groups.loc[groups["dimension"] == "drug_class", ["group", "theta"]]
                          .rename(columns={"group": "drug_class", "theta": "dml_theta"}),
                          on="drug_class", how="left")  # fmt: skip
    forest = forest[forest["n_unweighted"] >= 200]
    summary = pd.DataFrame([{**base, **af.to_pp(base, af.per_10(d)), **rv, **blp, **info,
                             "class_equality_chi2": eq["chi2"], "class_equality_df": eq["df"],
                             "class_equality_p": eq["p"],
                             "median_oop_30d": float(d["oop_30d"].median()),
                             "share_above_cap": float((d["oop_30d"] > af.CAP).mean()),
                             }])  # fmt: skip
    return {"summary": _write(summary, "p4_affordability_summary.csv"),
            "groups": _write(groups, "p4_affordability_by_group.csv"),
            "sensitivity": _write(sens, "p4_affordability_sensitivity.csv"),
            "ovb": _write(pd.DataFrame(grid), "p4_affordability_ovb.csv"),
            "benchmarks": _write(bench, "p4_affordability_ovb_benchmarks.csv"),
            "forest": _write(forest, "p4_affordability_forest_by_class.csv")}  # fmt: skip


def run_access() -> dict[str, pd.DataFrame]:
    panel = ap.build_panel()
    tw = ap.twfe(panel)
    rows, evs = [], []
    for direction in ("gain", "loss"):
        ev, clean = ap.events(panel, direction)
        samples = {"all events": ev}
        if direction == "gain":
            samples["excluding GLP-1 agonists"] = ev[~ev["glp1"]]
        for sample, e in samples.items():
            for y in ("log_claims", "log_prescribers"):
                rows.append(ap.event_study(panel, e, clean, y).assign(direction=direction,
                                                                      sample=sample))  # fmt: skip
        # Public CMS data; the gate's count column = the ingredient's claims in the panel.
        claims = panel.groupby("ingredient_key")["claims"].sum()
        n_states = panel.groupby("ingredient_key")["state_fips"].nunique()
        evs.append(ev.assign(direction=direction, n_clean_controls=len(clean),
                             n_states=ev["ingredient_key"].map(n_states),
                             n_unweighted=ev["ingredient_key"].map(claims).astype(int),
                             ))  # fmt: skip
    es = pd.concat(rows, ignore_index=True)
    events = pd.concat(evs, ignore_index=True)
    # Sensitivity: events defined on the Phase 5 restriction (PA on every listed version).
    rows_all, n_ev_all = [], {}
    for direction in ("gain", "loss"):
        ev, clean = ap.events(panel, direction, col="pa_share_all")
        n_ev_all[direction] = (len(ev), len(clean))
        samples = {"all events": ev}
        if direction == "gain":
            samples["excluding GLP-1 agonists"] = ev[~ev["glp1"]]
        for sample, e in samples.items():
            if len(e):
                rows_all.append(ap.event_study(panel, e, clean, "log_claims").assign(
                    direction=direction, sample=sample, n_events=len(e),
                    n_clean_controls=len(clean)))  # fmt: skip
    es_all = pd.concat(rows_all, ignore_index=True)
    es_all["n_unweighted"] = es_all["n_obs"]
    events["drug_class"] = events["drug_class"].replace("unclassified", np.nan)
    info = pd.DataFrame([{"n_obs": len(panel), "n_ingredients": panel["ingredient_key"].nunique(),
                          "n_states": panel["state_fips"].nunique(),
                          "n_cells": panel["cell"].nunique(),
                          "mean_pa_share": float(panel["pa_share"].mean()),
                          "sd_within_pa_share": float((panel["pa_share"] - panel.groupby("cell")
                                                       ["pa_share"].transform("mean")).std()),
                          "n_unweighted": len(panel)}])  # fmt: skip
    return {"twfe": _write(tw, "p4_access_twfe.csv"),
            "event_study": _write(es, "p4_access_event_study.csv"),
            "events": _write(events, "p4_access_events.csv"),
            "event_study_pa_all": _write(es_all, "p4_access_event_study_pa_all.csv"),
            "panel_info": _write(info, "p4_access_panel_info.csv")}  # fmt: skip


def run() -> dict[str, Any]:
    aff = run_affordability()
    acc = run_access()
    fig_copay_cap(aff["groups"])
    fig_sensitivity(aff["sensitivity"])
    fig_event_study(acc["event_study"])
    write_report(aff, acc)
    return {**aff, **acc}


# ----------------------------------------------------------------------------- report
def _pp(r: pd.Series) -> str:
    return f"{r['pp_per_10']:+.1f} points ({r['pp_ci_lo']:+.1f} to {r['pp_ci_hi']:+.1f})"


def _pa_all_section(prim: pd.DataFrame, alln: pd.DataFrame, es_all: pd.DataFrame) -> list[str]:
    """Phase 4 access results under the Phase 5 restriction definition (PA on every version)."""

    def pct(r: pd.Series, c: str) -> str:
        return f"{r[f'pct_per_10pp_{c}']:+.1f}%"

    def es_at(direction: str, sample: str, rel: int) -> str:
        r = es_all[(es_all["direction"] == direction) & (es_all["sample"] == sample)
                   & (es_all["rel"] == rel)]  # fmt: skip
        if r.empty:
            return "n/a"
        lo, hi = (np.exp(r[["ci_lo", "ci_hi"]].iloc[0]) - 1) * 100
        return f"{(np.exp(r['coef'].iloc[0]) - 1) * 100:+.1f}% ({lo:+.1f}% to {hi:+.1f}%)"

    def n_ev(direction: str) -> int:
        r = es_all[es_all["direction"] == direction]
        return int(r["n_events"].iloc[0]) if len(r) else 0

    c, a = prim.loc["log_claims"], alln.loc["log_claims"]
    pr, ap_ = prim.loc["log_prescribers"], alln.loc["log_prescribers"]
    return [
        "### Sensitivity: PA only when every version is restricted",
        "",
        "Phase 5 counts a drug as restricted on a formulary only when **every** listed version "
        "needs PA (or ST, or a quantity limit), because the 'any version' flag used above marks "
        "common generics as restricted when only a niche product is. Same panel and fixed "
        "effects, with all three shares (and the events) redefined that way:",
        "",
        "| | primary (any version) | every version |",
        "|---|---|---|",
        f"| % claims per +10 pts PA | {pct(c, 'coef')} ({pct(c, 'ci_lo')} to {pct(c, 'ci_hi')}) "
        f"| {pct(a, 'coef')} ({pct(a, 'ci_lo')} to {pct(a, 'ci_hi')}) |",
        f"| % prescribers per +10 pts PA | {pct(pr, 'coef')} | {pct(ap_, 'coef')} |",
        f"| PA-gain events (>= 15 pts) | see above | {n_ev('gain')} |",
        f"| claims 2 years before PA added | see above | {es_at('gain', 'all events', -2)} |",
        f"| claims in the year PA added | see above | {es_at('gain', 'all events', 0)} |",
        "",
        "Full event-study rows: `p4_access_event_study_pa_all.csv`.",
    ]


def write_report(aff: dict[str, pd.DataFrame], acc: dict[str, pd.DataFrame]) -> Path:
    s = aff["summary"].iloc[0]
    sens = aff["sensitivity"].set_index("variant")
    g = aff["groups"]
    cls = g[g["dimension"] == "drug_class"].sort_values("cap_retained_per_1000", ascending=False)
    other = g[g["dimension"] != "drug_class"]
    tw = acc["twfe"]
    prim = tw[(tw["variant"] == "primary") & (tw["term"] == "pa_share")].set_index("outcome")
    alln = tw[(tw["variant"] == ap.ALL_VERSIONS) & (tw["term"] == "pa_share")].set_index("outcome")
    es_all = acc["event_study_pa_all"]
    info = acc["panel_info"].iloc[0]
    es = acc["event_study"]
    events = acc["events"]
    n_gain = int((events["direction"] == "gain").sum())
    n_loss = int((events["direction"] == "loss").sum())

    sens_tab = aff["sensitivity"][["variant", "pp_per_10", "pp_ci_lo", "pp_ci_hi", "p",
                                   "n_unweighted"]].rename(columns={
        "pp_per_10": "points per +$10", "pp_ci_lo": "ci_lo", "pp_ci_hi": "ci_hi",
        "n_unweighted": "persons"})  # fmt: skip
    cls_tab = cls[["group", "median_oop_30d", "share_above_cap", "pp_per_10", "pp_ci_lo",
                   "pp_ci_hi", "cap_retained_per_1000", "cap_retained_lo", "cap_retained_hi",
                   "q_bh", "n_unweighted"]].rename(columns={
        "group": "class", "median_oop_30d": "median OOP/30d ($)",
        "share_above_cap": f"share > ${af.CAP:.0f}", "pp_per_10": "points per +$10",
        "pp_ci_lo": "ci_lo", "pp_ci_hi": "ci_hi", "cap_retained_per_1000": "kept per 1,000",
        "cap_retained_lo": "kept lo", "cap_retained_hi": "kept hi",
        "n_unweighted": "persons"})  # fmt: skip
    oth_tab = other[["dimension", "group", "pp_per_10", "pp_ci_lo", "pp_ci_hi",
                     "cap_retained_per_1000", "n_unweighted"]].rename(columns={
        "pp_per_10": "points per +$10", "pp_ci_lo": "ci_lo", "pp_ci_hi": "ci_hi",
        "cap_retained_per_1000": "kept per 1,000", "n_unweighted": "persons"})  # fmt: skip
    ovb_tab = aff["ovb"].drop(columns="n_unweighted").rename(columns={
        "bias_pp": "max bias (points)", "pp_ci_lo_adj": "adjusted ci_lo",
        "pp_ci_hi_adj": "adjusted ci_hi"})  # fmt: skip
    bench_tab = aff["benchmarks"].drop(columns="n_unweighted")
    tw_tab = tw[tw["outcome"] == "log_claims"][["variant", "term", "pct_per_10pp_coef",
                                                "pct_per_10pp_ci_lo", "pct_per_10pp_ci_hi", "p",
                                                "n_ingredients"]].rename(columns={
        "pct_per_10pp_coef": "% claims per +10 pts", "pct_per_10pp_ci_lo": "ci_lo",
        "pct_per_10pp_ci_hi": "ci_hi", "n_ingredients": "ingredients"})  # fmt: skip
    tw_tab["term"] = tw_tab["term"].map({"pa_share": "PA share", "st_share": "ST share"})
    es_tab = es[es["outcome"] == "log_claims"].copy()
    es_tab["pct"] = (np.exp(es_tab["coef"]) - 1) * 100
    es_tab["lo"] = (np.exp(es_tab["ci_lo"]) - 1) * 100
    es_tab["hi"] = (np.exp(es_tab["ci_hi"]) - 1) * 100
    es_tab = es_tab[es_tab["rel"] != -1][["direction", "sample", "rel", "pct", "lo", "hi",
                                          "n_event_ingredients"]].rename(columns={
        "rel": "year", "pct": "% claims", "lo": "ci_lo", "hi": "ci_hi",
        "n_event_ingredients": "ingredients"})  # fmt: skip
    pre = es[(es["outcome"] == "log_claims") & (es["rel"] < -1)]
    pre_note = "; ".join(f"{d} / {smp}: {int((x['p'] < 0.05).sum())} of {len(x)}"
                         for (d, smp), x in pre.groupby(["direction", "sample"]))  # fmt: skip
    ev_tab = events[
        ["direction", "ingredient_name", "drug_class", "event_year", "pa_before", "pa_after"]
    ].sort_values(["direction", "event_year", "ingredient_name"])
    h1 = sens.loc[[v for v in sens.index if v.startswith("Phase 3 H1")][0]]
    shuf = sens.loc[[v for v in sens.index if v.startswith("placebo")][0]]
    nc = sens.loc[[v for v in sens.index if v.startswith("negative-control")][0]]
    top = cls[cls["cap_retained_lo"] > 0]
    n_fdr = int((cls["q_bh"] < 0.10).sum())
    het_real = s["class_equality_p"] < 0.05 or s["blp_het"] - 1.96 * s["blp_het_se"] > 0
    het_note = ("At least one test finds real differences between patients." if het_real else
                "Neither test finds differences beyond noise, so the class table below is best "
                "read through its scenario column (driven by how much patients pay), not its "
                "slopes.")  # fmt: skip
    pick = tw[(tw["outcome"] == "log_claims") & (tw["term"] == "pa_share")].set_index("variant")
    glp, wtd = pick.loc["excluding GLP-1 agonists"], pick.loc["claims-weighted (2019 claims)"]
    chr_ = pick.loc["chronic ingredients only"]
    esc = es[es["outcome"] == "log_claims"]

    def _at(direction: str, sample: str, rel: int) -> float:
        r = esc[(esc["direction"] == direction) & (esc["sample"] == sample) & (esc["rel"] == rel)]
        return float((np.exp(r["coef"].iloc[0]) - 1) * 100)

    def lead(direction: str, sample: str) -> float:
        return _at(direction, sample, -2)

    def at0(direction: str, sample: str) -> float:
        return _at(direction, sample, 0)

    parts = [
        "# Phase 4: causal levers", "",
        "Generated by `uv run saa causal run`. Two separate analyses, which never share data:",
        "",
        "- **Affordability** (MEPS chronic new starts, person level): does a higher out-of-pocket "
        "(OOP) cost at the first fill cause more patients to stop?",
        "- **Access** (Part D formularies and prescriber claims, drug x state x year): when plans "
        "add prior authorization (PA) to a drug, are fewer claims written?",
        "",
        "> **Read with care.** These are estimates under assumptions, not experiments. The "
        "affordability estimate is causal only if, once the controls are held fixed, nothing "
        "unmeasured drives both OOP cost and persistence; the sensitivity section bounds how "
        "strong such a factor would need to be. The access estimate is causal only if, without "
        "the PA change, a drug's claims would have followed the same path as drugs whose PA did "
        "not change (checked with the event-study leads). Scope: pharmacy-benefit drugs only "
        "(decision D7).", "",
        "## 1. Affordability: OOP cost and persistence", "",
        "**Design.** Partially linear double machine learning: outcome = no refill after the start "
        "round (L1); treatment = log(1 + OOP per 30 days) at the first fill; LightGBM nuisance "
        "models, 5-fold cross-fitting grouped by person, person-clustered SEs. Controls: age, "
        "sex, income, insurance, health, conditions, baseline polypharmacy, region, year, drug "
        "class, route, brand, **drug cost per 30 days**, 90-day fill, payer flags, follow-up "
        "rounds and imputed days supply. Holding the drug's price fixed, the OOP variation left "
        "comes mostly from benefit design (copay vs coinsurance, deductible phase, payer), which "
        "is what copay support changes. Results are expressed as persistence points lost per "
        "+$10 OOP per 30 days, averaged over patients' observed OOP "
        f"(median ${s['median_oop_30d']:.2f}; {s['share_above_cap']:.0%} pay more than "
        f"${af.CAP:.0f}).", "",
        f"**Average effect: {s['pp_per_10']:+.1f} persistence points per +$10** "
        f"(95% CI {s['pp_ci_lo']:+.1f} to {s['pp_ci_hi']:+.1f}; "
        f"{int(s['n_unweighted']):,} persons, "
        f"{int(s['n_episodes']):,} new starts). The causal forest agrees on the average "
        f"(theta {s['forest_ate']:.4f} vs {s['theta']:.4f} per log unit).", "",
        "Compared with Phase 3: with only the Phase 3 H1 controls, the same estimator gives "
        f"{_pp(h1)}, consistent with H1. Holding drug price, fill length, payer, year and region "
        f"fixed removes {1 - s['pp_per_10'] / h1['pp_per_10']:.0%} of that association. Cost "
        "still points the same way, but the average effect of benefit-design OOP among new "
        "starts is small and not statistically distinguishable from zero.", "",
        "![Sensitivity](figures/p4_affordability_sensitivity.png)", "",
        _md(sens_tab, {"points per +$10": "+.2f", "ci_lo": "+.2f", "ci_hi": "+.2f", "p": ".3f",
                       "persons": ","}), "",
        f"Placebos behave: shuffling OOP within class gives {_pp(shuf)}, and the negative-"
        "control outcome (number of chronic drugs bought in round 1, before the new start, which "
        f"OOP cannot cause) moves by {nc['pp_per_10']:+.3f} drugs per +$10 "
        f"({nc['pp_ci_lo']:+.3f} to {nc['pp_ci_hi']:+.3f}).", "",
        "### Who would gain from copay support?", "",
        f"Effects by drug class, with a scenario: OOP capped at ${af.CAP:.0f} per 30 days (a "
        "typical copay-card design). *Kept per 1,000* = additional new starts still on the drug "
        "after the first refill window, per 1,000 starts in the class: the class effect times how "
        "far the cap would lower each patient's OOP. A cap only helps where patients pay more "
        f"than ${af.CAP:.0f}, so the answer depends as much on the class's OOP as on its "
        f"sensitivity. Equality of class effects: chi-square {s['class_equality_chi2']:.1f} on "
        f"{int(s['class_equality_df'])} df, p = {s['class_equality_p']:.2f}. Causal-forest "
        f"calibration (out-of-fold effects): heterogeneity slope {s['blp_het']:.2f} "
        f"(SE {s['blp_het_se']:.2f}; 1 = the forest's spread of effects is real, 0 = noise). "
        f"{het_note} q_bh = Benjamini-Hochberg across classes for 'no effect'.", "",
        "![Copay cap](figures/p4_copay_cap_by_class.png)", "",
        _md(cls_tab, {"median OOP/30d ($)": ".2f", f"share > ${af.CAP:.0f}": ".0%",
                      "points per +$10": "+.1f", "ci_lo": "+.1f", "ci_hi": "+.1f",
                      "kept per 1,000": "+.1f", "kept lo": "+.1f", "kept hi": "+.1f",
                      "q_bh": ".2f", "persons": ","}), "",
        "Classes whose 'kept' interval excludes 0: "
        + (", ".join(f"**{r['group']}** ({r['cap_retained_per_1000']:+.0f} per 1,000)"
                     for _, r in top.iterrows()) or "none") + ". "
        "These are hypotheses for a targeted copay-support pilot, not a ranking to act on alone: "
        f"the per-class intervals are wide, and {n_fdr} of {len(cls)} class slopes pass BH-FDR "
        "at q < 0.10. The case for anticoagulants rests as much on how many patients pay more "
        "than the cap as on a large slope.", "",
        "By insurance, income and age:", "",
        _md(oth_tab, {"points per +$10": "+.1f", "ci_lo": "+.1f", "ci_hi": "+.1f",
                      "kept per 1,000": "+.1f", "persons": ","}), "",
        "### How strong would an unmeasured confounder need to be?", "",
        "Omitted-variable bounds for the partially linear model (Chernozhukov, Cinelli, Newey, "
        "Sharma & Syrgkanis 2022). A hidden confounder that explains a share cy2 of the outcome's "
        "unexplained variation and cd2 of the treatment's can move the estimate by at most the "
        "'max bias' below. Benchmarks: refit without a group of observed controls and measure "
        "how much that group explains. Robustness value (equal strength needed to move the point "
        f"estimate to 0): {s['rv_estimate']:.1%}; the 95% CI already includes 0.", "",
        _md(ovb_tab, {"max bias (points)": ".2f", "adjusted ci_lo": "+.2f",
                      "adjusted ci_hi": "+.2f"}), "",
        _md(bench_tab, {"cy2": ".4f", "cd2": ".3f", "theta_without": ".4f",
                        "bias_bound_1x": ".4f"}), "",
        "Reading: dropping any of these groups strongly changes how well OOP is predicted (cd2 up "
        f"to {bench_tab['cd2'].max():.0%}) but leaves the outcome model about as good as before "
        "(cy2 near 0; negative estimates are set to 0), so the implied bias at their strength is "
        "near zero. That is reassuring only for confounders like the observed ones: an "
        "unmeasured factor that predicts stopping well (household financial stress, a real "
        "deductible reset, a side effect) is not bounded by these benchmarks. If such a factor "
        "explained 5% of both residual variances, the effect could be as large as "
        f"{aff['ovb'].iloc[2]['pp_ci_hi_adj']:+.1f} points per +$10.", "",
        "## 2. Access: prior authorization and prescribing", "",
        f"**Panel.** {int(info['n_cells']):,} ingredient x state cells "
        f"({int(info['n_ingredients']):,} "
        f"ingredients, {int(info['n_states'])} states and DC) observed every year 2019-2024; "
        f"{int(info['n_obs']):,} rows. Exposure: share of the state's Part D enrollees, among "
        "those whose formulary lists the drug, who face PA (mean "
        f"{info['mean_pa_share']:.0%}; SD within cell over time {info['sd_within_pa_share']:.3f}, "
        "so most drugs' PA status barely moves). Outcome: Part D claims (prescribers with >= 11 "
        "claims for the drug, the file's publication threshold). Two-way fixed effects: "
        "ingredient x state, state x year and drug class x year, plus QL share, mean tier, "
        "formulary coverage and national cost per 30 days; SEs clustered by ingredient.", "",
        "**Primary estimate: +10 points of PA share = "
        f"{prim.loc['log_claims', 'pct_per_10pp_coef']:+.1f}% "
        f"claims** (95% CI {prim.loc['log_claims', 'pct_per_10pp_ci_lo']:+.1f}% to "
        f"{prim.loc['log_claims', 'pct_per_10pp_ci_hi']:+.1f}%), "
        f"{prim.loc['log_prescribers', 'pct_per_10pp_coef']:+.1f}% prescribers and "
        f"{prim.loc['log_claims_per_prescriber', 'pct_per_10pp_coef']:+.1f}% claims per "
        "prescriber. All outcomes are in `p4_access_twfe.csv`.", "",
        _md(tw_tab, {"% claims per +10 pts": "+.2f", "ci_lo": "+.2f", "ci_hi": "+.2f",
                     "p": ".3f", "ingredients": ","}), "",
        "Reading: PA goes with modestly fewer claims "
        f"({prim.loc['log_claims', 'pct_per_10pp_coef']:+.1f}% "
        "per +10 points), more through fewer prescribers than fewer claims per prescriber. "
        f"Excluding the GLP-1 agonists the estimate is {glp.loc['pct_per_10pp_coef']:+.1f}% "
        f"({glp.loc['pct_per_10pp_ci_lo']:+.1f}% to {glp.loc['pct_per_10pp_ci_hi']:+.1f}%): plans "
        "added PA to semaglutide, dulaglutide, liraglutide, exenatide and tirzepatide in 2024 "
        "*because* demand was surging (off-label weight-loss use), which pulls the pooled "
        "estimate toward zero. Weighted by claim volume the estimate is "
        f"{wtd.loc['pct_per_10pp_coef']:+.1f}%, so any effect sits in lower-volume drugs. "
        f"Chronic ingredients alone ({int(chr_.loc['n_ingredients'])}) are too few for a precise "
        "estimate.", "",
        "### Event study", "",
        f"{n_gain} ingredients with a single national PA jump of >= 15 points and {n_loss} with a "
        f"single drop, each compared with {int(events['n_clean_controls'].iloc[0])} ingredients "
        "whose PA share never moved more than 5 points. Stacked by event year so earlier and "
        f"later events never serve as each other's controls. Leads with p < 0.05: {pre_note}.",
        "",
        "![Event study](figures/p4_pa_event_study.png)", "",
        _md(es_tab, {"% claims": "+.1f", "ci_lo": "+.1f", "ci_hi": "+.1f"}), "",
        "Reading: when PA is added, claims were already rising relative to the controls "
        "beforehand "
        f"(two years before: {lead('gain', 'all events'):+.1f}% for all events, "
        f"{lead('gain', 'excluding GLP-1 agonists'):+.1f}% excluding GLP-1s). That is the "
        "reverse-causality pattern: plans restrict drugs whose use is growing. In the year of "
        f"the change claims sit {at0('gain', 'all events'):+.1f}% (all) and "
        f"{at0('gain', 'excluding GLP-1 agonists'):+.1f}% (excluding GLP-1s) from the controls, "
        "with wide intervals. Removing PA shows no break either "
        f"({at0('loss', 'all events'):+.1f}% in year 0). With "
        f"{n_loss}-{n_gain} events the design can rule out large effects (tens of percent) but "
        "not the 1-2% the fixed-effects design suggests. Rising use before PA is added biases the "
        "fixed-effects estimate toward zero, so if that is the main bias, PA lowers claims at "
        "least as much as estimated.", "",
        *_pa_all_section(prim, alln, es_all), "",
        "<details><summary>Event ingredients</summary>", "",
        _md(ev_tab, {"pa_before": ".2f", "pa_after": ".2f", "event_year": "d"}), "",
        "</details>", "",
        "## Limits", "",
        "- MEPS persistence is round-level and household-reported; OOP per 30 days uses reported "
        "or imputed days supply (the 'imputed days excluded' check above).",
        "- Copay-cap scenarios extrapolate the log-OOP slope; where few patients pay under the "
        "cap today, the estimate leans on the model's functional form.",
        "- Part D claims only show prescribers above 11 claims per drug, and there is no new-start "
        "flag, so 'fewer claims' mixes fewer new patients, more denials and shorter therapy.",
        "- PA counts include Part B-vs-D determination PAs for some drugs.",
        "- Restriction changes are not random: plans respond to price, generic entry and demand. "
        "Class x year effects and cost controls absorb part of this; the GLP-1 case shows what "
        "remains.",
    ]  # fmt: skip
    REPORT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return REPORT
