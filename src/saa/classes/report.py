"""Phase 3b orchestration: class profiles, correlations, clusters, hypotheses -> docs.

Outputs (aggregates, gated by `saa.governance`):
  docs/figures/p3b_*.csv / .png
  docs/CLASS_PROFILES.md
"""

from __future__ import annotations

import logging
import warnings
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from saa import config, governance  # noqa: E402
from saa.classes import analysis as an  # noqa: E402
from saa.classes import cms_profile as cp  # noqa: E402
from saa.classes import meps_profile as mp  # noqa: E402
from saa.classes import survey  # noqa: E402
from saa.features import frames  # noqa: E402
from saa.models.report import INK, INK2, SERIES, _md, _style  # noqa: E402

log = logging.getLogger(__name__)
FIG_DIR = config.REPO_ROOT / "docs" / "figures"
REPORT = config.REPO_ROOT / "docs" / "CLASS_PROFILES.md"
SEEDS = config.REPO_ROOT / "src" / "saa" / "reference"
DIVERGING = LinearSegmentedColormap.from_list(
    "bluegrayred", ["#1757ac", "#84b9f3", "#efefef", "#f4a3a3", "#c0282a"]
)
ECOLOGICAL = ("Class-level association across drug classes (ecological): it describes classes, "
              "not individual patients.")  # fmt: skip

# Metrics in the correlation matrix (MEPS Medicare subset x CMS Part D, PLAN.md section 9).
CORR_METRICS = ["persistence", "discontinued", "low_adherence", "oop_per_30d", "oop_share",
                "brand_share", "payer_medicaid", "cost_sensitivity", "cms_pa", "cms_st", "cms_ql",
                "cms_tier", "cms_specialty", "cms_est_oop_30d"]  # fmt: skip
CLUSTER_FEATURES = ["persistence", "low_adherence", "log_oop_per_30d", "oop_share", "brand_share",
                    "cms_pa", "cms_st", "cms_tier", "cms_specialty"]  # fmt: skip
NAMES = {
    "persistence": "persistence", "discontinued": "true discontinuation",
    "low_adherence": "low adherence", "oop_per_30d": "OOP/30d", "log_oop_per_30d": "OOP/30d",
    "oop_share": "OOP share", "brand_share": "brand use", "payer_medicaid": "Medicaid share",
    "cost_sensitivity": "cost sensitivity", "cms_pa": "PA", "cms_st": "step therapy",
    "cms_ql": "quantity limits", "cms_tier": "tier", "cms_specialty": "specialty tier",
    "cms_est_oop_30d": "Part D est. OOP", "cms_pa_st": "PA or ST",
    "persistence_incl_switch": "persistence counting switches", "cms_coverage": "coverage",
    "switch_share": "switches among non-persistent", "median_months_on_drug": "median months",
    "payer_medicare": "Medicare share",
}  # fmt: skip
OUTCOMES = [("persistence", "persistent", SERIES[0]), ("switched_within", "switched within class",
            SERIES[2]), ("switched_across", "switched class, same condition", SERIES[3]),
            ("discontinued", "discontinued", SERIES[1])]  # fmt: skip


def _write(df: pd.DataFrame, name: str) -> pd.DataFrame:
    governance.write_csv(df, FIG_DIR / name)
    return df


def _save(fig: Figure, name: str) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / name, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------- figures
def fig_corr(corr: pd.DataFrame, metrics: list[str]) -> None:
    ms = [m for m in metrics if m in set(corr["metric_a"]) | set(corr["metric_b"])]
    mat = pd.DataFrame(np.nan, index=ms, columns=ms)
    sig = pd.DataFrame(False, index=ms, columns=ms)
    for _, r in corr.iterrows():
        for a, b in ((r["metric_a"], r["metric_b"]), (r["metric_b"], r["metric_a"])):
            mat.loc[a, b], sig.loc[a, b] = r["rho"], r["significant"]
    fig, ax = plt.subplots(figsize=(8.5, 7.5))
    im = ax.imshow(mat.to_numpy(dtype=float), cmap=DIVERGING, vmin=-1, vmax=1)
    for i in range(len(ms)):
        for j in range(len(ms)):
            v = mat.iloc[i, j]
            if pd.notna(v):
                ax.text(j, i, f"{v:.2f}{'*' if sig.iloc[i, j] else ''}", ha="center",
                        va="center", fontsize=6.5, color=INK)  # fmt: skip
    labels = [NAMES.get(m, m) for m in ms]
    ax.set_xticks(range(len(ms)), labels, rotation=45, ha="right", fontsize=8, color=INK2)
    ax.set_yticks(range(len(ms)), labels, fontsize=8, color=INK2)
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.04)
    cb.set_label("Spearman rho", fontsize=8, color=INK2)
    ax.set_title("Drug-class metrics: Spearman correlations (* = BH q < 0.10)\n"
                 "MEPS Medicare-covered users x Part D formularies",
                 fontsize=10, color=INK)  # fmt: skip
    fig.text(0.01, -0.06, ECOLOGICAL, fontsize=7, color=INK2)
    _save(fig, "p3b_corr_heatmap.png")


def fig_outcomes(out: pd.DataFrame) -> None:
    d = out.dropna(subset=[o[0] for o in OUTCOMES]).sort_values("persistence")
    fig, ax = plt.subplots(figsize=(8, 0.32 * len(d) + 1.4))
    left = np.zeros(len(d))
    for col, label, color in OUTCOMES:
        ax.barh(d.index, d[col], left=left, color=color, height=0.7, label=label,
                edgecolor="white", linewidth=1)  # fmt: skip
        left += d[col].to_numpy()
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.tick_params(labelsize=7, colors=INK2)
    ax.legend(ncol=4, fontsize=7, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0))
    ax.set_title("What happens after a new chronic start (survey-weighted, all payers)",
                 fontsize=10, color=INK, pad=22)  # fmt: skip
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    _save(fig, "p3b_outcomes_by_class.png")


def fig_cost(cs: pd.DataFrame) -> None:
    d = cs.sort_values("delta_persistence_pp", ascending=False).reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(7, 0.3 * len(d) + 1.2))
    y = np.arange(len(d))
    ax.hlines(y, d["ci90_lo"], d["ci90_hi"], color=SERIES[0], linewidth=2)
    ax.plot(d["delta_persistence_pp"], y, "o", color=SERIES[0], markersize=5)
    ax.axvline(0, color=INK2, linewidth=1)
    ax.set_yticks(y, d["drug_class"], fontsize=7)
    ax.set_xlabel("Change in persistence (percentage points) for +$10 OOP per 30 days, 90% "
                  "interval", fontsize=8, color=INK2)  # fmt: skip
    ax.set_title("Cost sensitivity of persistence by class (hierarchical model, MEPS new starts)",
                 fontsize=9, color=INK)  # fmt: skip
    _style(ax)
    _save(fig, "p3b_cost_sensitivity.png")


def fig_clusters(cl: dict[str, Any], descriptors: dict[int, str]) -> None:
    z: pd.DataFrame = cl["z"]
    labels: pd.Series = cl["labels"]
    order = labels.sort_values(kind="stable").index
    zz = z.loc[order]
    fig, ax = plt.subplots(figsize=(7.5, 0.3 * len(zz) + 1.8))
    im = ax.imshow(zz.to_numpy(), cmap=DIVERGING, vmin=-2.5, vmax=2.5, aspect="auto")
    ax.set_xticks(range(zz.shape[1]), [NAMES.get(c, c) for c in zz.columns], rotation=40,
                  ha="right", fontsize=7, color=INK2)  # fmt: skip
    ax.set_yticks(range(len(zz)), [f"{labels[i]}  {i}" for i in zz.index], fontsize=7, color=INK2)
    prev = None
    for i, c in enumerate(labels.loc[order]):
        if prev is not None and c != prev:
            ax.axhline(i - 0.5, color="white", linewidth=3)
        prev = c
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.04)
    cb.set_label("z-score across classes", fontsize=8, color=INK2)
    ax.set_title("Drug-class archetypes (Ward clusters; row label = cluster number)", fontsize=9,
                 color=INK)  # fmt: skip
    text = "  ".join(f"[{k}] {v}." for k, v in descriptors.items())
    fig.text(0.01, -0.02, text + "\n" + ECOLOGICAL, fontsize=6.5, color=INK2, wrap=True)
    _save(fig, "p3b_cluster_heatmap.png")


ALL_VERSIONS = "medicare, PA/ST on every version"


# ----------------------------------------------------------------------------- pieces
def _with_derived(m: pd.DataFrame) -> pd.DataFrame:
    m = m.copy()
    if "oop_per_30d" in m:
        m["log_oop_per_30d"] = np.log(m["oop_per_30d"].where(m["oop_per_30d"] > 0))
    if {"cms_pa", "cms_st"} <= set(m.columns):
        m["cms_pa_st"] = m["cms_pa"] + m["cms_st"]
    if {"persistence", "switched_within"} <= set(m.columns):
        m["persistence_incl_switch"] = m["persistence"] + m["switched_within"].fillna(0)
    return m


def h2_rows(m: pd.DataFrame, variant: str) -> list[dict[str, object]]:
    rows = []
    for x in ("cms_pa_st", "cms_pa", "cms_st"):
        r = an.partial_spearman(m, x, "persistence", ["oop_per_30d", "brand_share"])
        rows.append({"hypothesis": "H2", "variant": variant,
                     "test": f"partial Spearman: {NAMES[x]} vs persistence, "
                     "given OOP/30d and brand use",
                     "estimate": r["rho_partial"], "ci_lo": r["ci_lo"], "ci_hi": r["ci_hi"],
                     "p": r["p"], "n_classes": r["n_classes"]})  # fmt: skip
    return rows


def h4(data: dict[str, pd.DataFrame], ing: pd.DataFrame, suffix: str = "") -> pd.DataFrame:
    """Injectables vs oral solids: more restricted (Part D) but not proportionally less persistent
    (MEPS)? Margin: persistence difference not below -5 points (95% lower bound)."""
    route = cp.wide(cp.group_access(ing, "route_group"), by="route_group")
    route["cms_pa_st"] = route["cms_pa"] + route["cms_st"]
    rows = []
    for pop in ("all", "medicare"):
        ep = mp._subset(data["episodes"], pop, "2019-2024")
        est = survey.domain_means(ep, "persistence", "longwt", mp.STRATA, mp.PSU, "route_group")
        est = est.set_index("route_group")
        inj, ora = est.loc["injectable"], est.loc["oral solid"]
        diff = inj["estimate"] - ora["estimate"]
        se = float(np.hypot(inj["se"], ora["se"]))
        dpa = route.loc["injectable", "cms_pa_st"] - route.loc["oral solid", "cms_pa_st"]
        ok = dpa > 0 and diff - 1.96 * se > -0.05
        rows.append({"hypothesis": "H4", "variant": f"MEPS {pop} payers{suffix}",
                     "test": "injectable minus oral solid: persistence (MEPS); PA or ST share "
                             f"(Part D) differs by {dpa:+.3f}",
                     "estimate": diff, "ci_lo": diff - 1.96 * se, "ci_hi": diff + 1.96 * se,
                     "p": float(2 * (1 - __import__("scipy").stats.norm.cdf(abs(diff / se)))),
                     "n_classes": np.nan, "n_unweighted": int(inj["n_unweighted"]),
                     "verdict": "supported" if ok else "not supported"})  # fmt: skip
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- run
def run() -> dict[str, pd.DataFrame]:
    warnings.filterwarnings("ignore", category=FutureWarning)
    data = mp.load()
    classes = mp.profile_classes(data)
    log.info("profiling %d classes", len(classes))
    prof = mp.profile(data, classes)
    ing = cp.ingredient_access()
    cms_long = cp.group_access(ing).rename(columns={"multum_l2_name": "drug_class"})
    cms_long = cms_long[cms_long["drug_class"].isin(classes)]
    # Sensitivity: restriction only when every listed version is restricted (Phase 5 definition).
    ing_all = cp.ingredient_access("all")
    cms_all = cp.group_access(ing_all).rename(columns={"multum_l2_name": "drug_class"})
    cms_all = cms_all[cms_all["drug_class"].isin(classes)]
    cond = mp.switching_by_condition(data)

    l1 = frames.load("L1")
    cost = an.cost_sensitivity(l1)
    symptom = pd.read_csv(SEEDS / "class_symptom.csv", comment="#")
    hyp_person = an.person_hypotheses(l1, symptom)

    cms_w, cms_u = cp.wide(cms_long, "enrollment"), cp.wide(cms_long, "unweighted")
    # cost_sensitivity > 0 = persistence points lost per +$10 OOP/30d (more cost-sensitive)
    cs = -cost.set_index("drug_class")["delta_persistence_pp"].rename("cost_sensitivity")
    mats = {
        "medicare": _with_derived(mp.wide(prof, "medicare").join(cms_w).join(cs)),
        "all": _with_derived(mp.wide(prof, "all").join(cms_w).join(cs)),
        "medicare, CMS unweighted": _with_derived(mp.wide(prof, "medicare").join(cms_u).join(cs)),
        "medicare, excl. 2020": _with_derived(
            mp.wide(prof, "medicare", "excl. 2020").join(cms_w).join(cs)
        ),  # fmt: skip
        ALL_VERSIONS: _with_derived(
            mp.wide(prof, "medicare").join(cp.wide(cms_all, "enrollment")).join(cs)
        ),
    }
    # Bronchodilators carry most any-version PA (nebulizer Part B-vs-D determinations, not
    # clinical restrictions), so H2 is also run without them under both definitions.
    mats["medicare, excl. bronchodilators"] = mats["medicare"].drop(
        index="bronchodilators", errors="ignore")  # fmt: skip
    mats[ALL_VERSIONS + ", excl. bronchodilators"] = mats[ALL_VERSIONS].drop(
        index="bronchodilators", errors="ignore")  # fmt: skip
    mins = {"medicare": an.min_persons(prof, "medicare"), "all": an.min_persons(prof, "all")}
    corr = an.correlations(mats["medicare"], CORR_METRICS, mins["medicare"])
    corr_all = an.correlations(mats["all"], CORR_METRICS, mins["all"])

    h2 = []
    for variant, m in mats.items():
        h2 += h2_rows(m, variant)
    h2 = pd.DataFrame(h2)
    h2["verdict"] = np.where((h2["estimate"] < 0) & (h2["ci_hi"] < 0), "supported",
                             "not supported")  # fmt: skip
    h2["n_unweighted"] = int(mins["medicare"].min())
    hyp = pd.concat([hyp_person.assign(variant="MEPS all payers, 2019-2024", n_classes=np.nan),
                     h2, h4(data, ing), h4(data, ing_all, ", PA/ST on every version")],
                    ignore_index=True)  # fmt: skip

    # Clusters on all-payer MEPS metrics (more classes) + Part D access; rerun with switches
    # counted as persistence ("true discontinuation" view).
    cl = an.cluster(mats["all"], CLUSTER_FEATURES)
    feats2 = ["persistence_incl_switch" if f == "persistence" else f for f in CLUSTER_FEATURES]
    cl2 = an.cluster(mats["all"].dropna(subset=CLUSTER_FEATURES), feats2)
    common = cl["labels"].index.intersection(cl2["labels"].index)
    from sklearn.metrics import adjusted_rand_score

    ari_switch = float(adjusted_rand_score(cl["labels"][common], cl2["labels"][common]))
    desc = {int(k): an.describe_centroid(r, NAMES) for k, r in cl["centroids"].iterrows()}
    members = cl["labels"].rename("cluster").reset_index()
    members["archetype"] = members["cluster"].map(desc)
    members["n_unweighted"] = members["drug_class"].map(mins["all"])

    raw2 = frames.load_raw("L2")
    l2_classes = sorted(set(frames.prepare(raw2, "L2")["drug_class"]) - {"other"})
    wp = an.within_person(raw2, l2_classes)

    # D1: do class rankings survive dropping 2020?
    d1 = []
    for met in ("persistence", "low_adherence", "oop_per_30d", "brand_share"):
        a = mp.wide(prof, "all")[met]
        b = mp.wide(prof, "all", "excl. 2020")[met]
        both = pd.concat([a, b], axis=1).dropna()
        from scipy import stats

        d1.append({"metric": met, "spearman_with_vs_without_2020":
                   float(stats.spearmanr(both.iloc[:, 0], both.iloc[:, 1]).statistic),
                   "max_abs_change": float((both.iloc[:, 0] - both.iloc[:, 1]).abs().max()),
                   "n_classes": len(both),
                   "n_unweighted": int(mins["all"].reindex(both.index).min())})  # fmt: skip
    d1 = pd.DataFrame(d1)

    # ---- exports (gated)
    pub = prof.copy()
    pub["estimate"] = pub["estimate"].where(pub["reliable"])
    pub["se"] = pub["se"].where(pub["reliable"])
    pub = pub[pub["n_unweighted"] >= config.MIN_CELL_SIZE_FOR_EXPORT]
    pub = pub.sort_values(["population", "period", "drug_class", "metric"], kind="mergesort")
    _write(pub, "p3b_class_profile_meps.csv")
    _write(pd.concat([cms_long.assign(restriction="any version"),
                      cms_all.assign(restriction="every version")], ignore_index=True),
           "p3b_class_access_cms.csv")  # fmt: skip
    condp = cond[cond["n_unweighted"] >= survey.MIN_N_RELIABLE].copy()
    condp["estimate"] = condp["estimate"].where(condp["reliable"])
    _write(condp, "p3b_outcomes_by_condition.csv")
    _write(corr.assign(population="medicare"), "p3b_correlations_medicare.csv")
    _write(corr_all.assign(population="all"), "p3b_correlations_all.csv")
    _write(cost, "p3b_cost_sensitivity.csv")
    _write(hyp, "p3b_hypotheses.csv")
    _write(members, "p3b_clusters.csv")
    _write(wp["summary"], "p3b_within_person_summary.csv")
    if len(wp["pairs"]):
        _write(wp["pairs"], "p3b_within_person_pairs.csv")
    _write(d1, "p3b_sensitivity_2020.csv")

    outcomes = mp.wide(prof, "all", publish=True)
    fig_corr(corr, CORR_METRICS)
    fig_outcomes(outcomes)
    fig_cost(cost)
    fig_clusters(cl, desc)

    res = {"profile": prof, "cms": cms_long, "cms_all": cms_all, "condition": condp, "corr": corr,
           "corr_all": corr_all, "cost": cost, "hyp": hyp, "members": members, "wp_summary":
           wp["summary"], "wp_pairs": wp["pairs"], "d1": d1}  # fmt: skip
    write_report(res, cl, ari_switch, outcomes, mats)
    return res


# ----------------------------------------------------------------------------- markdown
def _fmt_table(w: pd.DataFrame, cols: list[str], pct: set[str]) -> str:
    t = w[[c for c in cols if c in w.columns]].copy()
    for c in t.columns:
        t[c] = t[c].map(lambda v, c=c: "" if pd.isna(v) else (f"{v:.0%}" if c in pct else
                                                                 f"{v:,.0f}" if c == "persons"
                                                                 else f"{v:,.2f}"))  # fmt: skip
    t = t.rename(columns={c: NAMES.get(c, c) for c in t.columns})
    return _md(t.reset_index().rename(columns={"drug_class": "class"}))


def _h2_definition_note(hyp: pd.DataFrame, m_all: pd.DataFrame) -> list[str]:
    """How H2 (PA vs persistence) depends on the restriction definition."""

    def row(variant: str) -> pd.Series:
        h = hyp[(hyp["hypothesis"] == "H2") & (hyp["variant"] == variant)]
        return h[h["test"].str.contains("partial Spearman: PA vs")].iloc[0]

    def fmt(r: pd.Series) -> str:
        p = "p < 0.01" if r["p"] < 0.01 else f"p = {r['p']:.2f}"
        return f"{r['estimate']:+.2f} ({r['ci_lo']:+.2f} to {r['ci_hi']:+.2f}, {p})"

    # Classes in the H2 test (Medicare persistence and Part D PA both present).
    pa_all = m_all.dropna(subset=["persistence", "cms_pa"])["cms_pa"]
    return [
        "### H2 depends on how PA is counted",
        "",
        "The primary H2 counts a formulary as restricting a drug when **any** listed version needs "
        f"PA: {fmt(row('medicare'))}. Without bronchodilators, whose any-version PA is mostly "
        "nebulizer Part B-vs-D determinations, it is "
        f"{fmt(row('medicare, excl. bronchodilators'))}. Counting PA only when **every** version "
        f"needs it (the Phase 5 definition), it is {fmt(row(ALL_VERSIONS))}: same direction, "
        "not significant. Under that definition Part D almost never restricts these chronic "
        f"classes (at most {pa_all.max():.1%} of enrollees in any of the {len(pa_all)} classes "
        "tested), "
        "so there is little variation left to test.",
        "",
        "**Reading:** classes where some versions carry PA have lower persistence, beyond what "
        "cost and brand use explain. This data cannot show that PA a patient cannot avoid lowers "
        "persistence. The Phase 4 panel, which uses within-drug changes over time, is the "
        "better evidence on PA's effect, and it gives a similar estimate under both definitions "
        "(CAUSAL_RESULTS.md).",
    ]


def write_report(res: dict[str, pd.DataFrame], cl: dict[str, Any], ari_switch: float,
                 outcomes: pd.DataFrame, mats: dict[str, pd.DataFrame]) -> Path:  # fmt: skip
    prof, cms = res["profile"], res["cms"]
    pct = {"persistence", "discontinued", "switched_within", "switched_across", "switch_share",
           "low_adherence", "oop_share", "brand_share", "payer_medicare", "payer_medicaid",
           "payer_private", "payer_uninsured", "cms_pa", "cms_st", "cms_ql", "cms_specialty",
           "high_oop_share"}  # fmt: skip
    wa = mp.wide(prof, "all", publish=True)
    wm = mp.wide(prof, "medicare", publish=True)
    persons = prof.query("population == 'all' and period == '2019-2024' and metric == "
                         "'oop_share'").set_index("drug_class")["n_persons"]  # fmt: skip
    wa.insert(0, "persons", persons)
    cmsw = cp.wide(cms, "enrollment")
    parts = [
        "# Phase 3b: drug-class profiles, correlations and archetypes", "",
        "Generated by `uv run saa classes run`. MEPS estimates are survey-weighted (Taylor "
        "linearization, pooled variance strata) and published only when they rest on ≥ 100 "
        "unweighted observations with RSE ≤ 30% (AHRQ rule); blanks are suppressed cells. Part D "
        "metrics are claims-weighted over the class's ingredients, enrollment-weighted across "
        "formularies (decision D6). The CSV behind every table and chart is in "
        "[`figures/`](figures).", "",
        f"> **Read with care.** {ECOLOGICAL} MEPS covers all ages and payers; the Medicare "
        "subset is used whenever MEPS is compared with Part D. PA counts in SPUF include "
        "Part B-vs-D determination PAs (for example nebulizer solutions), which are not clinical "
        "restrictions.", "",
        f"## Class profiles ({len(wa)} classes with ≥ 200 chronic users)", "",
        "**MEPS, all payers, 2019–2024.** Persistence, switching and discontinuation are among "
        "chronic new starts (L1). Low adherence is among continuing users (L2). Cost, brand and "
        "payer measures are per person-year of use.", "",
        _fmt_table(wa, ["persons", "persistence", "discontinued", "switch_share",
                        "median_months_on_drug", "low_adherence", "oop_per_30d", "oop_share",
                        "brand_share", "payer_medicare", "payer_medicaid"], pct), "",
        "**MEPS, Medicare-covered users.**", "",
        _fmt_table(wm, ["persistence", "discontinued", "low_adherence", "oop_per_30d",
                        "oop_share", "brand_share", "payer_medicaid"], pct), "",
        "**Part D formulary access (contract years 2019–2024).** PA / ST / QL = share of "
        "formularies listing the drug that restrict it; tier = mean lowest tier; specialty = "
        "share of plans placing it on the specialty tier; coverage = share of enrollment whose "
        "formulary lists it.", "",
        _fmt_table(cmsw.loc[cmsw.index.isin(wa.index)],
                   ["cms_coverage", "cms_pa", "cms_st", "cms_ql", "cms_tier", "cms_specialty",
                    "cms_est_oop_30d"], pct | {"cms_coverage"}), "",
    ]  # fmt: skip

    cond = res["condition"]
    cw = cond.pivot_table(index=["ccsr", "condition"], columns="metric", values="estimate",
                          dropna=False)  # fmt: skip
    n = cond.groupby(["ccsr", "condition"], dropna=False)["n_unweighted"].max()
    cw = cw.join(n.rename("episodes")).sort_values("episodes", ascending=False)
    cw = cw.reset_index()
    cw["condition"] = cw["condition"].fillna("")
    parts += [
        "## Switching (L1b)", "",
        "![Outcomes by class](figures/p3b_outcomes_by_class.png)", "",
        "Outcome shares by the condition linked to the index drug (CCSR category; names only "
        "where AHRQ's CCSR guide confirms them). `switch_share` = within-class switches as a "
        "share of non-persistence: the part of apparent drop-off that is really a clinical "
        "switch and should not trigger discontinuation outreach.", "",
        _md(cw[["ccsr", "condition", "episodes", "persistence", "switched_within",
                "switched_across", "discontinued", "switch_share"]].head(15),
            {"episodes": ",.0f", "persistence": ".0%", "switched_within": ".0%",
             "switched_across": ".0%", "discontinued": ".0%", "switch_share": ".0%"}), "",
    ]  # fmt: skip

    corr = res["corr"]
    sig = corr[corr["significant"]].sort_values("rho")
    sig = sig.assign(metric_a=sig["metric_a"].map(NAMES), metric_b=sig["metric_b"].map(NAMES))
    parts += [
        "## Correlations across classes", "",
        f"Spearman correlations over classes (MEPS Medicare subset × Part D), bootstrap 95% CIs "
        f"resampling classes, Benjamini–Hochberg FDR at q = {an.FDR_Q}. {len(sig)} of "
        f"{len(corr)} pairs pass. All-payer results are in `p3b_correlations_all.csv`.", "",
        "![Correlation heatmap](figures/p3b_corr_heatmap.png)", "",
        _md(sig[["metric_a", "metric_b", "rho", "ci_lo", "ci_hi", "q_bh", "n_classes"]]), "",
    ]  # fmt: skip

    cost = res["cost"]
    parts += [
        "## Cost sensitivity by class", "",
        "Change in persistence among new starts for +$10 out-of-pocket per 30 days, from the "
        "class-specific slopes of the hierarchical model (shrunk toward the pooled slope). Rank 1 "
        "= largest persistence loss; the rank interval shows how uncertain the ordering is. "
        "Because the model uses log(1 + OOP), the same +$10 is a bigger relative change where "
        "typical OOP is low (generic classes) than where it is already high (branded classes), "
        "so per-dollar sensitivity is lower in expensive classes partly by construction. In the "
        "correlation matrix, *cost sensitivity* = persistence points lost per +$10.", "",
        "![Cost sensitivity](figures/p3b_cost_sensitivity.png)", "",
        _md(cost[["drug_class", "delta_persistence_pp", "ci90_lo", "ci90_hi", "rank_median",
                  "rank_lo", "rank_hi", "p_top5", "n_unweighted"]].rename(
            columns={"drug_class": "class", "delta_persistence_pp": "Δ persistence (pp)",
                     "n_unweighted": "persons"}),
            {"rank_median": ".0f", "rank_lo": ".0f", "rank_hi": ".0f", "p_top5": ".0%",
             "persons": ","}), "",
    ]  # fmt: skip

    mem = res["members"]
    arch = mem.groupby(["cluster", "archetype"])["drug_class"].agg(lambda s: ", ".join(s))
    sil = ", ".join(f"k={k}: {v:.2f}" for k, v in cl["silhouette"].items())
    parts += [
        "## Archetypes", "",
        f"Ward clustering of z-scored class metrics (MEPS all payers + Part D) for "
        f"{len(cl['labels'])} classes with every metric available; k = {cl['k']} has the best "
        f"silhouette among solutions whose smallest cluster has ≥ 3 classes ({sil}). "
        f"Agreement with k-means: adjusted Rand "
        f"{cl['ari_ward_kmeans']:.2f}. Re-clustering with within-class switches counted as "
        f"persistence (true discontinuation view): adjusted Rand {ari_switch:.2f} versus the "
        "original clusters. Descriptors are generated from centroid z-scores (|z| ≥ 0.5).", "",
        "![Clusters](figures/p3b_cluster_heatmap.png)", "",
        _md(arch.reset_index().rename(columns={"drug_class": "classes"})), "",
    ]  # fmt: skip

    s = res["wp_summary"].iloc[0]
    parts += [
        "## Within-person: is low adherence a person trait?", "",
        f"{int(s['persons']):,} continuing users with ≥ 2 reported classes "
        f"({int(s['person_class_rows']):,} person-class rows; {s['base_rate']:.0%} low). GEE "
        "logistic with class fixed effects and an exchangeable within-person correlation: "
        f"**{s['within_person_correlation']:.2f}** (95% CI {s['ci_lo']:.2f}–{s['ci_hi']:.2f}, "
        "person bootstrap). 0 would mean low adherence is drug-specific; 1, that it is purely a "
        "person trait. Two explanations fit and MEPS cannot separate them: a real person-level "
        "behaviour, and a household reporting habit (a household that under-reports purchases "
        "does so for every drug). The pairs below show the same pattern class by class.", "",
    ]  # fmt: skip
    if len(res["wp_pairs"]):
        parts += [_md(res["wp_pairs"].rename(columns={"n_unweighted": "persons"}),
                      {"p_low_b_if_low_a": ".0%", "p_low_b_if_not_low_a": ".0%",
                       "persons": ","}), ""]  # fmt: skip

    hyp = res["hyp"]
    parts += [
        "## Pre-specified hypotheses", "",
        "H1/H3: person-level logistic on L1 new starts with class fixed effects and "
        "person-clustered SEs (odds ratios). H2: class-level partial Spearman, MEPS Medicare "
        "subset × Part D, with D6 (unweighted) and D1 (excl. 2020) variants, and with PA / ST "
        "counted only when every listed version is restricted (the Phase 5 definition; the "
        "primary counts a restriction on any version). H4: injectables vs "
        "oral solids; supported if Part D restricts injectables more and their MEPS persistence "
        "is not lower by more than 5 points (95% lower bound). H3's class grouping is in "
        "`src/saa/reference/class_symptom.csv`.", "",
        _md(hyp[["hypothesis", "variant", "test", "estimate", "ci_lo", "ci_hi", "p",
                 "n_classes", "verdict"]], {"n_classes": ".0f"}), "",
        *_h2_definition_note(hyp, mats[ALL_VERSIONS]), "",
    ]  # fmt: skip
    d1 = res["d1"]
    parts += [
        "## Sensitivity: excluding 2020 (decision D1)", "",
        "Rank agreement of class estimates with and without 2020 data (all payers).", "",
        _md(d1.drop(columns="n_unweighted")), "",
    ]  # fmt: skip
    REPORT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return REPORT
