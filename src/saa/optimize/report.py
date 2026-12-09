"""Phase 5 runner: Access Friction Score, early warning and FRM deployment; figures and report.

CMS data only. Prescriber-level scores stay in the data directory; every export is an aggregate
that passes the governance gate (no NPI, no cell under 11).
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
from saa.models.report import INK, INK2, SERIES, _md, _style  # noqa: E402
from saa.optimize import afs  # noqa: E402
from saa.optimize import early_warning as ew  # noqa: E402
from saa.optimize import territory as tr  # noqa: E402

log = logging.getLogger(__name__)
FIG_DIR = config.REPO_ROOT / "docs" / "figures"
PBI_DIR = config.REPO_ROOT / "powerbi" / "data"
OUT_DIR = config.DATA_DIR / "prioritize"
REPORT = config.REPO_ROOT / "docs" / "PRIORITIZATION.md"
FOCUS_HEADCOUNT = 100
FLAG_TOP = 0.10


def _write(df: pd.DataFrame, name: str, where: Path = FIG_DIR) -> pd.DataFrame:
    governance.write_csv(df, where / name)
    return df


def _save(fig: Figure, name: str) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / name, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------- figures
def fig_class(cy: pd.DataFrame, latest: int) -> None:
    ref = cy[(cy["yr"] == afs.REF_YEAR) & (cy["n_ingredients"] >= 2) & (cy["claims"] >= 1e5)]
    top = ref.nlargest(20, "afs")["drug_class"]
    d = cy[cy["drug_class"].isin(top)].pivot(index="drug_class", columns="yr", values="afs")
    d = d.loc[top[::-1]]
    fig, ax = plt.subplots(figsize=(8, 6.4))
    y = np.arange(len(d))
    ax.hlines(y, d[afs.REF_YEAR], d[latest], color=INK2, lw=1)
    ax.scatter(d[afs.REF_YEAR], y, s=34, color=SERIES[0], label=str(afs.REF_YEAR), zorder=3)
    ax.scatter(d[latest], y, s=34, color=SERIES[1], label=str(latest), zorder=3)
    ax.set_yticks(y, d.index)
    ax.axvline(0, color=INK2, lw=0.8)
    ax.set_xlabel("Access Friction Score (claims-weighted; 0 = average formulary-drug pair in "
                  f"{afs.REF_YEAR}, units = SD)", fontsize=8, color=INK2)  # fmt: skip
    ax.set_title("Highest-friction drug classes in Part D", fontsize=10, color=INK)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    _style(ax)
    _save(fig, "p5_afs_by_class.png")


def fig_early_warning(top: pd.DataFrame, latest: int) -> None:
    d = top.head(15).iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 5.6))
    y = np.arange(len(d))
    ax.barh(y, d["newly_facing"] / 1e3, color=SERIES[0], height=0.6)
    ax.set_yticks(y, [f"{n}  ({a:.0%} -> {b:.0%})" for n, a, b in
                      zip(d["ingredient_name"], d["barrier_ref"], d["barrier_latest"],
                          strict=True)])  # fmt: skip
    ax.set_xlabel(f"Part D patients ({afs.REF_YEAR} volume) newly meeting PA or step therapy in "
                  f"{latest}, thousands", fontsize=8, color=INK2)  # fmt: skip
    ax.set_title(f"Early warning: where restrictions rise from {afs.REF_YEAR} to {latest}",
                 fontsize=10, color=INK)  # fmt: skip
    fig.text(0.01, -0.02, "In brackets: share of enrollees whose formulary restricts every "
             "version of the drug, before -> after.", fontsize=7, color=INK2)  # fmt: skip
    _style(ax)
    _save(fig, "p5_early_warning.png")


def fig_optimizer(sc: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    for (name, g), col in zip(sc.groupby("plan", sort=False), (SERIES[0], SERIES[1]),
                              strict=True):  # fmt: skip
        ax.plot(g["headcount"], g["barrier_patients_covered"] / 1e3, marker="o", lw=2,
                color=col, label=name)  # fmt: skip
    opt = sc[sc["plan"] == "friction-aware"]
    for _, r in opt.iterrows():
        ax.annotate(f"+{r['gain_vs_baseline_pct']:.0f}%", (r["headcount"],
                    r["barrier_patients_covered"] / 1e3), textcoords="offset points",
                    xytext=(0, 8), ha="center", fontsize=8, color=INK)  # fmt: skip
    ax.set_xlabel("FRM headcount", fontsize=8, color=INK2)
    ax.set_ylabel("Specialty patients facing PA/ST\nat covered prescribers (thousands)",
                  fontsize=8, color=INK2)  # fmt: skip
    ax.set_title("FRM deployment: friction-aware vs top-volume targeting", fontsize=10,
                 color=INK)  # fmt: skip
    ax.legend(frameon=False, fontsize=8)
    _style(ax)
    fig.text(0.01, -0.04, f"Same capacity ({tr.VISITS_PER_FRM} visits per FRM per quarter) and "
             "constraints; patients helped = these counts x the assumed uplift (5-20%).",
             fontsize=7, color=INK2)  # fmt: skip
    _save(fig, "p5_frm_optimizer.png")


# ----------------------------------------------------------------------------- run
def run() -> dict[str, Any]:
    res = afs.build()
    latest = int(res["latest_year"]["yr"].iloc[0])
    iy, w = res["ingredient_year"], res["weights"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    iy.to_parquet(OUT_DIR / "afs_ingredient_year.parquet")
    res["state_ingredient"].to_parquet(OUT_DIR / "afs_state_ingredient.parquet")

    out: dict[str, Any] = {"latest": latest}
    out["weights"] = _write(w.assign(n_unweighted=int(len(iy))), "p5_afs_weights.csv")
    cy = afs.class_year(iy)
    out["class_year"] = _write(cy, "p5_afs_class_year.csv")
    spec_top = iy[(iy["yr"] == latest) & iy["specialty"] & (iy["claims"] >= 11)]
    out["specialty_top"] = _write(
        spec_top.nlargest(25, "afs")[
            ["ingredient_name", "drug_class", "afs", "afs_eq", "barrier", "n_formularies", "claims"]
        ].assign(n_unweighted=lambda x: x["claims"].astype(int)),
        "p5_afs_specialty_top.csv",
    )

    # County and SVI.
    county = res["county"].dropna(subset=["fips", "svi_overall"])
    county = county[(county["partd_enrollment"] >= 11) & (county["svi_overall"] >= 0)].copy()
    county["n_unweighted"] = county["partd_enrollment"].round().astype(int)
    county = county.sort_values(["yr", "fips"])  # fixed order for reproducible exports
    _write(county[["yr", "fips", "state", "county_name", "partd_enrollment", "n_formularies",
                   "afs_all", "afs_specialty", "barrier_specialty", "svi_overall",
                   "whole_county_hpsa", "n_unweighted"]], "afs_county.csv", PBI_DIR)  # fmt: skip
    county["svi_decile"] = np.minimum((county["svi_overall"] * 10).astype(int) + 1, 10)
    svi = county.groupby(["yr", "svi_decile"]).apply(
        lambda g: pd.Series({"afs_all": np.average(g["afs_all"], weights=g["partd_enrollment"]),
                             "afs_specialty": np.average(g["afs_specialty"],
                                                         weights=g["partd_enrollment"]),
                             "barrier_specialty": np.average(g["barrier_specialty"],
                                                             weights=g["partd_enrollment"]),
                             "counties": len(g),
                             "n_unweighted": int(g["partd_enrollment"].sum())}),
        include_groups=False).reset_index()  # fmt: skip
    out["svi"] = _write(svi, "p5_afs_by_svi_decile.csv")
    ref_c = county[county["yr"] == latest]
    out["county_spread"] = {
        "sd_afs_all": float(ref_c["afs_all"].std()),
        "sd_afs_specialty": float(ref_c["afs_specialty"].std()),
        "p10_p90_barrier": (float(ref_c["barrier_specialty"].quantile(0.1)),
                            float(ref_c["barrier_specialty"].quantile(0.9))),
        "rho_svi": float(ref_c[["svi_overall", "afs_specialty"]].corr("spearman").iloc[0, 1]),
        "n_counties": len(ref_c)}  # fmt: skip

    # Early warning.
    chg = ew.friction_change(res["state_ingredient"], latest)
    vol = ew.state_drug_volume()
    ing = iy[iy["yr"] == afs.REF_YEAR][["ingredient_key", "ingredient_name", "drug_class",
                                         "specialty"]]  # fmt: skip
    nf = ew.newly_facing(chg, vol, ing)
    top_ing = ew.summarize(nf, "ingredient_name").head(30)
    names_cls = ing.drop_duplicates("ingredient_name")[["ingredient_name", "drug_class",
                                                        "specialty"]]  # fmt: skip
    top_ing = top_ing.merge(names_cls, on="ingredient_name", how="left")
    out["ew_ingredients"] = _write(top_ing, "p5_early_warning_ingredients.csv")
    spec_ing = ew.summarize(nf[nf["specialty"].fillna(False).astype(bool)],
                            "ingredient_name").head(20)  # fmt: skip
    out["ew_specialty"] = _write(spec_ing, "p5_early_warning_specialty.csv")
    cls = ew.summarize(nf.dropna(subset=["drug_class"]), "drug_class").head(25)
    out["ew_classes"] = _write(cls, "p5_early_warning_classes.csv")
    st = ew.summarize(nf, "state_fips")
    names = pd.Series(config.STATE_POSTAL)
    st.insert(1, "state", st["state_fips"].map(names))
    out["ew_states"] = _write(st, "p5_early_warning_states.csv")
    out["ew_totals"] = {"newly": float(nf["newly_facing"].sum()),
                        "no_longer": float(nf["no_longer_facing"].sum()),
                        "patients": float(nf["patients"].sum()),
                        "spec_newly": float(nf.loc[nf["specialty"].fillna(False).astype(bool),
                                                   "newly_facing"].sum())}  # fmt: skip

    # Prescriber scores (kept local) and flags by specialty (exported as counts).
    spec = set(ing.loc[ing["specialty"].fillna(False).astype(bool), "ingredient_key"])
    ps = ew.prescriber_scores(chg, spec)
    ps.to_parquet(OUT_DIR / "prescriber_scores.parquet")
    cut = ps["barrier_patients"].quantile(1 - FLAG_TOP)
    ps["flag"] = ps["barrier_patients"] >= cut
    flags = ps.groupby("specialty").agg(prescribers=("npi", "size"), flagged=("flag", "sum"),
                                        patients=("patients", "sum"),
                                        barrier_patients=("barrier_patients", "sum"))  # fmt: skip
    flags = flags.reset_index().sort_values("flagged", ascending=False)
    flags["n_unweighted"] = flags["prescribers"]
    flags = ew.suppress_small(flags.assign(n_unweighted=flags["flagged"]), "specialty",
                              "n_unweighted", "other specialties")  # fmt: skip
    out["flags"] = _write(flags.head(20), "p5_flagged_prescribers_by_specialty.csv")
    out["universe"] = {"prescribers": len(ps), "flag_cut": float(cut),
                       "patients": float(ps["patients"].sum()),
                       "barrier_patients": float(ps["barrier_patients"].sum())}  # fmt: skip

    # FRM deployment.
    opt = tr.run(ps)
    sc = opt["scenarios"]
    out["scenarios"] = _write(sc, "p5_frm_scenarios.csv")
    al = opt["allocation"]
    al = al[(al["headcount"] == FOCUS_HEADCOUNT) & (al["frms"] > 0)].copy()
    al.insert(3, "state", al["state_fips"].map(names))
    al["n_unweighted"] = al["prescribers_covered"]
    al = pd.concat([ew.suppress_small(g.drop(columns=["plan", "headcount"]), "state",
                                      "n_unweighted", "other states")
                    .assign(plan=p, headcount=FOCUS_HEADCOUNT)
                    for p, g in al.groupby("plan")], ignore_index=True)  # fmt: skip
    out["allocation"] = _write(al, "p5_frm_allocation_by_state.csv")

    fig_class(cy, latest)
    fig_early_warning(top_ing, latest)
    fig_optimizer(sc)
    write_report(out)
    return out


# ----------------------------------------------------------------------------- report
def write_report(o: dict[str, Any]) -> Path:
    latest = o["latest"]
    w = o["weights"]
    cy = o["class_year"]
    sc = o["scenarios"]
    u = o["universe"]
    ewt = o["ew_totals"]
    cs = o["county_spread"]
    f100 = sc[(sc["headcount"] == FOCUS_HEADCOUNT)].set_index("plan")
    opt, base = f100.loc["friction-aware"], f100.loc["top-volume baseline"]
    cls_tab = (cy[(cy["yr"] == latest) & (cy["n_ingredients"] >= 2) & (cy["claims"] >= 1e5)]
               .nlargest(15, "afs")[["drug_class", "afs", "afs_eq", "barrier",
                                     "specialty_claims_share", "n_ingredients"]])  # fmt: skip
    w_tab = w[["component", "pc1_loading", "weight_pca", "weight_equal", "mean", "sd"]]
    sc_tab = sc[
        [
            "plan",
            "headcount",
            "prescribers_covered",
            "specialty_patients_covered",
            "barrier_patients_covered",
            "barrier_share_covered",
            "helped_at_5pct",
            "helped_at_10pct",
            "helped_at_20pct",
            "gain_vs_baseline_pct",
        ]
    ].copy()
    sc_tab.loc[sc_tab["plan"] != "friction-aware", "gain_vs_baseline_pct"] = np.nan
    ew_tab = o["ew_ingredients"].head(15)[
        [
            "ingredient_name",
            "drug_class",
            "patients",
            "barrier_ref",
            "barrier_latest",
            "newly_facing",
        ]
    ]
    rsv = o["ew_ingredients"][o["ew_ingredients"]["ingredient_name"].str.contains("syncytial")]
    rsv_txt = (
        f"from {rsv['barrier_ref'].iloc[0]:.0%} to {rsv['barrier_latest'].iloc[0]:.0%}"
        if len(rsv)
        else "sharply"
    )
    ew_tab = ew_tab.assign(drug_class=ew_tab["drug_class"].fillna("(no Multum class)"))
    sp_tab = o["ew_specialty"].head(10)[
        ["ingredient_name", "patients", "barrier_ref", "barrier_latest", "newly_facing"]
    ]
    fl_tab = o["flags"].head(12)[
        ["specialty", "prescribers", "flagged", "patients", "barrier_patients"]
    ]
    al = o["allocation"]
    al_tab = (
        al.pivot_table(index="state", columns="plan", values="frms", aggfunc="sum", fill_value=0)
        .sort_values("friction-aware", ascending=False)
        .head(12)
    )
    svi = o["svi"][o["svi"]["yr"] == latest][
        ["svi_decile", "afs_all", "afs_specialty", "barrier_specialty", "counties"]
    ]
    fmt3 = {c: ".3f" for c in ("afs", "afs_eq", "afs_all", "afs_specialty")}
    parts = [
        "# Phase 5: Access Friction Score and prioritization", "",
        "Generated by `uv run saa prioritize run`. CMS data only (Part D formularies, plan "
        "enrollment, prescriber claims, county SVI); no MEPS data. Prescriber-level scores stay "
        "in the data directory; this page shows aggregates only and names no clinicians.", "",
        "> **Read with care.** The FRM model is a method demonstration on public data. Capacity, "
        "visit frequency and uplift are assumptions to replace with a real team's numbers; "
        "Part D covers Medicare only, and physician-administered (Part B) drugs are out of scope "
        "(decision D7).", "",
        "## 1. The score", "",
        "AFS for each formulary x drug x contract year combines six components, each z-scored "
        f"against {afs.REF_YEAR}: prior authorization, step therapy and quantity limits on "
        "**every** version of the drug (a restriction on one niche product, which the patient "
        "can avoid, does not count), the lowest tier, the estimated patient cost share, and "
        "pharmacy-network breadth. PCA weights come from the first principal component "
        f"({w['pc1_explained'].iloc[0]:.0%} of the variance); an equal-weight AFS is reported "
        "alongside. Components that do not load on the common friction factor (step therapy is "
        "rare; network breadth barely varies by drug) get no PCA weight but stay in the "
        "equal-weight version.", "",
        _md(w_tab, {"pc1_loading": ".3f", "weight_pca": ".3f", "weight_equal": ".3f",
                    "mean": ".3f", "sd": ".3f"}), "",
        f"### Highest-friction classes ({latest})", "",
        "Claims-weighted across each class's drugs; *barrier* = share of enrollees whose "
        "formulary requires PA or step therapy on every version.", "",
        "![AFS by class](figures/p5_afs_by_class.png)", "",
        _md(cls_tab, {**fmt3, "barrier": ".0%", "specialty_claims_share": ".0%"}), "",
        "### Does geography matter?", "",
        f"Barely. Across {cs['n_counties']:,} counties the enrollment-weighted specialty AFS has "
        f"an SD of {cs['sd_afs_specialty']:.3f} (vs about 1 across drugs), and 80% of counties "
        f"have a specialty barrier share between {cs['p10_p90_barrier'][0]:.0%} and "
        f"{cs['p10_p90_barrier'][1]:.0%}. National PDPs and large MA sponsors put the same "
        "formulary everywhere, so friction is a property of the drug and the plan, not the place. "
        f"Correlation with county SVI: Spearman {cs['rho_svi']:+.2f}. County values are in "
        "`powerbi/data/afs_county.csv` for mapping. By SVI decile (enrollment-weighted, so "
        "large urban counties count more than in the unweighted range above):", "",
        _md(svi, {"svi_decile": ".0f", "afs_all": ".3f", "afs_specialty": ".3f",
                   "barrier_specialty": ".1%", "counties": ",.0f"}), "",
        "## 2. Early warning", "",
        f"SPUF publishes contract-year {latest} formularies before prescribing data for that year "
        f"exist, so {afs.REF_YEAR} prescribing x the change in restrictions shows where patients "
        f"will newly meet PA or step therapy. In total {ewt['newly'] / 1e6:.1f} million "
        f"patient-drug pairs ({ewt['newly'] / ewt['patients']:.1%} of all) newly face a "
        f"restriction and {ewt['no_longer'] / 1e6:.1f} million no longer do. The increases "
        "concentrate in three places: drugs on the Beers list of potentially inappropriate "
        "medications for older adults (alprazolam, lorazepam, hydroxyzine, cyclobenzaprine, "
        "meclizine, oxybutynin, amitriptyline, paroxetine, dicyclomine), where plans are adding "
        "PA; the GLP-1 and GIP/GLP-1 agonists, which reach near-universal PA; and the RSV "
        f"vaccine, where the share of enrollees facing PA rises {rsv_txt}.", "",
        "![Early warning](figures/p5_early_warning.png)", "",
        _md(ew_tab, {"patients": ",.0f", "barrier_ref": ".0%", "barrier_latest": ".0%",
                     "newly_facing": ",.0f"}), "",
        f"Specialty drugs (specialty tier for most enrollees) are already heavily restricted, so "
        f"few patients newly meet a barrier ({ewt['spec_newly']:,.0f}). The largest increases:",
        "",
        _md(sp_tab, {"patients": ",.0f", "barrier_ref": ".0%", "barrier_latest": ".0%",
                     "newly_facing": ",.0f"}), "",
        "State totals are in `p5_early_warning_states.csv`.", "",
        "### Prescribers with high specialty volume x high friction", "",
        f"{u['prescribers']:,} prescribers wrote >= {ew.MIN_SPECIALTY_CLAIMS} specialty-drug "
        f"claims in {afs.REF_YEAR}. Each is scored by the number of their specialty patients "
        f"whose {latest} formulary restricts the drug; the top {FLAG_TOP:.0%} (>= "
        f"{u['flag_cut']:.0f} such patients) are flagged. By specialty:", "",
        _md(fl_tab, {"prescribers": ",.0f", "flagged": ",.0f", "patients": ",.0f",
                     "barrier_patients": ",.0f"}), "",
        "## 3. FRM deployment", "",
        "A mixed-integer program (PuLP + HiGHS) places FRMs in states and picks the prescribers "
        f"they cover. Each FRM has {tr.VISITS_PER_FRM} visits a quarter; a prescriber needs one "
        f"visit a quarter per started {tr.PATIENTS_PER_VISIT_TIER} specialty patients (1-"
        f"{tr.MAX_VISITS}). The friction-aware plan maximizes specialty patients facing PA/ST at "
        "covered prescribers; the baseline maximizes specialty patients covered, the usual "
        "top-volume targeting, under identical constraints. Patients *helped* = patients facing "
        "a barrier x an assumed uplift (5%, 10%, 20%), so the uplift scales the answer but does "
        "not change who is chosen. Patient counts are beneficiary-drug pairs.", "",
        "![FRM optimizer](figures/p5_frm_optimizer.png)", "",
        f"**At {FOCUS_HEADCOUNT} FRMs the friction-aware plan reaches "
        f"{opt['barrier_patients_covered']:,.0f} patients facing a barrier vs "
        f"{base['barrier_patients_covered']:,.0f} for top-volume targeting "
        f"({opt['gain_vs_baseline_pct']:+.0f}%)**, while covering "
        f"{1 - opt['specialty_patients_covered'] / base['specialty_patients_covered']:.0%} fewer "
        "specialty patients in total: it skips high-volume prescribers whose specialty drugs "
        "carry no PA or step therapy, where an FRM has little to do. At a 10% uplift that is "
        f"{opt['helped_at_10pct'] - base['helped_at_10pct']:,.0f} more patients helped (on "
        f"{afs.REF_YEAR} annual volume) with the same headcount.", "",
        _md(sc_tab, {"prescribers_covered": ",.0f", "specialty_patients_covered": ",.0f",
                     "barrier_patients_covered": ",.0f", "barrier_share_covered": ".0%",
                     "helped_at_5pct": ",.0f", "helped_at_10pct": ",.0f",
                     "helped_at_20pct": ",.0f", "gain_vs_baseline_pct": "+.1f"}), "",
        f"FRMs by state at {FOCUS_HEADCOUNT} (states with fewer than 11 covered prescribers are "
        "folded into 'other states'):", "",
        _md(al_tab.reset_index()), "",
        "## Limits", "",
        "- Part D prescriber data show prescribers with >= 11 claims per drug and suppress "
        "beneficiary counts under 11 (counted here as 5).",
        "- The score is about formulary design. It doesn't see denial rates, PA turnaround "
        "or specialty-pharmacy networks, which a hub sees directly.",
        "- Specialty patients are counted per drug, so a patient on two specialty drugs counts "
        "twice.",
        "- The uplift is an assumption. Phase 4 found that a 10-point rise in PA share goes "
        "with roughly 1-2% fewer claims, so the access gap an FRM can close per patient is real "
        "but modest.",
        "- Phases 3b and 4 use 'any version restricted' as their primary PA measure. Phase 5 found "
        "that this makes some generics look restricted when only a niche product is; both phases "
        "also report the every-version result (PLAN section 11).",
    ]  # fmt: skip
    REPORT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return REPORT
