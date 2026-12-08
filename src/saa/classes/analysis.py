"""Phase 3b class-level analyses (PLAN.md section 6).

Everything that compares classes works on CLASS-LEVEL rows (one per drug class), so MEPS and CMS
meet only as aggregates. Associations across classes are ecological: they describe classes, not
individuals (PLAN.md section 9), and every chart says so.

Person-level pieces here (cost sensitivity, within-person, H1/H3) use MEPS only.
"""

from __future__ import annotations

import warnings
from itertools import combinations
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from scipy.cluster.hierarchy import fcluster, linkage
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, silhouette_score
from statsmodels.stats.multitest import multipletests

from saa.classes.survey import MIN_N_RELIABLE
from saa.models import crossclass

SEED = 20261208
N_BOOT = 2000
MIN_CLASSES = 8
FDR_Q = 0.10
Z90 = 1.6449


# ----------------------------------------------------------------------------- correlations
def _boot_spearman(x: np.ndarray, y: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """Spearman rho for each bootstrap resample (rows of idx), vectorized; NaN if degenerate."""
    rx, ry = stats.rankdata(x[idx], axis=1), stats.rankdata(y[idx], axis=1)
    rx, ry = rx - rx.mean(axis=1, keepdims=True), ry - ry.mean(axis=1, keepdims=True)
    den = np.sqrt((rx**2).sum(axis=1) * (ry**2).sum(axis=1))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, (rx * ry).sum(axis=1) / den, np.nan)


def correlations(m: pd.DataFrame, metrics: list[str], min_persons: pd.Series) -> pd.DataFrame:
    """Pairwise Spearman over classes, bootstrap 95% CI (resampling classes), BH-FDR at q=0.10.

    `min_persons` (per class) gives each row's n_unweighted: the smallest MEPS class behind it.
    """
    rng = np.random.default_rng(SEED)
    rows = []
    for a, b in combinations(metrics, 2):
        d = m[[a, b]].dropna()
        if len(d) < MIN_CLASSES:
            continue
        x, y = d[a].to_numpy(), d[b].to_numpy()
        r = stats.spearmanr(x, y)
        boots = _boot_spearman(x, y, rng.integers(0, len(d), (N_BOOT, len(d))))
        lo, hi = np.nanpercentile(boots, [2.5, 97.5])
        rows.append({"metric_a": a, "metric_b": b, "rho": float(r.statistic), "ci_lo": lo,
                     "ci_hi": hi, "p": float(r.pvalue), "n_classes": len(d),
                     "n_unweighted": int(min_persons.reindex(d.index).min())})  # fmt: skip
    out = pd.DataFrame(rows)
    out["q_bh"] = multipletests(out["p"], method="fdr_bh")[1]
    out["significant"] = out["q_bh"] < FDR_Q
    return out


def _resid(y: np.ndarray, x: np.ndarray) -> np.ndarray:
    xx = np.column_stack([np.ones(len(y)), x])
    beta, *_ = np.linalg.lstsq(xx, y, rcond=None)
    out: np.ndarray = y - xx @ beta
    return out


def partial_spearman(m: pd.DataFrame, a: str, b: str, controls: list[str]) -> dict[str, float]:
    """Rank-based partial correlation of a and b given controls, with a class bootstrap CI."""
    d = m[[a, b, *controls]].dropna()
    r = d.rank().to_numpy()

    def pr(ix: np.ndarray) -> float:
        rr = r[ix]
        ex, ey = _resid(rr[:, 0], rr[:, 2:]), _resid(rr[:, 1], rr[:, 2:])
        return float(np.corrcoef(ex, ey)[0, 1])

    est = pr(np.arange(len(d)))
    rng = np.random.default_rng(SEED)
    boots = [pr(rng.integers(0, len(d), len(d))) for _ in range(N_BOOT)]
    lo, hi = np.nanpercentile(boots, [2.5, 97.5])
    # t-test for a partial correlation with k controls
    k, n = len(controls), len(d)
    t = est * np.sqrt((n - 2 - k) / max(1e-12, 1 - est**2))
    p = float(2 * stats.t.sf(abs(t), n - 2 - k))
    return {"rho_partial": est, "ci_lo": float(lo), "ci_hi": float(hi), "p": p, "n_classes": n}


# ----------------------------------------------------------------------------- clustering
def cluster(
    m: pd.DataFrame, features: list[str], ks: range = range(2, 7), min_size: int = 3
) -> dict[str, Any]:
    """Ward and k-means on z-scored class metrics.

    k is the Ward solution with the best silhouette among those whose smallest cluster has at
    least `min_size` classes (a one-class "archetype" is an outlier, not a type).
    """
    d = m[features].dropna()
    z = (d - d.mean()) / d.std()
    link = linkage(z.to_numpy(), method="ward")
    sil = {k: silhouette_score(z, fcluster(link, k, "maxclust")) for k in ks if k < len(z)}
    sizes = {k: int(np.min(np.bincount(fcluster(link, k, "maxclust"))[1:])) for k in sil}
    allowed = [k for k in sil if sizes[k] >= min_size] or list(sil)
    k = max(allowed, key=lambda kk: sil[kk])
    ward = fcluster(link, k, "maxclust")
    km = KMeans(k, n_init=50, random_state=SEED).fit_predict(z)
    labels = pd.Series(ward, index=d.index, name="cluster")
    centroids = z.groupby(labels).mean()
    return {"k": k, "silhouette": sil, "min_size": sizes, "labels": labels,
            "centroids": centroids, "z": z,
            "ari_ward_kmeans": float(adjusted_rand_score(ward, km))}  # fmt: skip


def describe_centroid(row: pd.Series, names: dict[str, str], cut: float = 0.5) -> str:
    """Plain-language archetype descriptor from a centroid's z-scores."""
    ranked = row.sort_values(key=np.abs, ascending=False)
    parts = [f"{'high' if v > 0 else 'low'} {names.get(f, f)}"
             for f, v in ranked.items() if abs(v) >= cut]  # fmt: skip
    if not parts:  # a large, central cluster: name its two strongest (small) deviations
        parts = [f"slightly {'higher' if v > 0 else 'lower'} {names.get(f, f)}"
                 for f, v in ranked.head(2).items()]  # fmt: skip
    return ", ".join(parts[:4])


# ----------------------------------------------------------------------------- cost sensitivity
def cost_sensitivity(frame: pd.DataFrame, n_draws: int = 4000) -> pd.DataFrame:
    """Change in persistence (percentage points) for +$10 OOP per 30 days, by class (L1).

    Uses the class-specific slopes of log(1 + OOP/30d) from the hierarchical model (Phase 3). For
    each episode, +$10 moves the standardized driver by [log1p(oop+10) - log1p(oop)] / SD; the
    probability change is approximated at the class's non-persistence rate p as p(1-p) x slope x
    change. Uncertainty: slopes drawn from their (approximate normal) posterior; ranks per draw.
    """
    d, cols = crossclass.analysis_frame(frame, "L1")
    hier = crossclass.hierarchical(d, cols, ("log_oop_30d",))
    _, sd_log = d.attrs["scale"]["log_oop_30d"]
    oop = d["index_oop_per_30d"].clip(lower=0)
    d["dx"] = (np.log1p(oop + 10) - np.log1p(oop)) / sd_log
    g = d.groupby("drug_class").agg(p=("y", "mean"), dx=("dx", "mean"),
                                    persons=("dupersid", "nunique"))  # fmt: skip
    h = hier.set_index("drug_class").join(g)
    h["slope_sd"] = (h["ci90_hi"] - h["coef"]) / Z90
    rng = np.random.default_rng(SEED)
    draws = rng.normal(h["coef"].to_numpy()[:, None], h["slope_sd"].to_numpy()[:, None],
                       size=(len(h), n_draws))  # fmt: skip
    scale = (h["p"] * (1 - h["p"]) * h["dx"]).to_numpy()[:, None] * 100
    effect = -draws * scale  # persistence change, pp (negative = less persistent)
    ranks = effect.argsort(axis=0).argsort(axis=0) + 1  # rank 1 = largest persistence loss
    out = pd.DataFrame({
        "drug_class": h.index, "delta_persistence_pp": -(h["coef"].to_numpy()) * scale[:, 0],
        "ci90_lo": np.percentile(effect, 5, axis=1), "ci90_hi": np.percentile(effect, 95, axis=1),
        "rank_median": np.median(ranks, axis=1), "rank_lo": np.percentile(ranks, 5, axis=1),
        "rank_hi": np.percentile(ranks, 95, axis=1),
        "p_top5": (ranks <= 5).mean(axis=1), "non_persistence_rate": h["p"].to_numpy(),
        "n_unweighted": h["persons"].to_numpy(),
    })  # fmt: skip
    return out.sort_values("delta_persistence_pp").reset_index(drop=True)


# ----------------------------------------------------------------------------- within-person
def within_person(
    raw_l2: pd.DataFrame, classes: list[str], top_pairs: int = 12, n_boot: int = 50
) -> dict[str, pd.DataFrame]:
    """Is low adherence a person trait or drug-specific? (continuing users with >= 2 classes)

    1. GEE logistic with class fixed effects and an exchangeable working correlation within
       person: alpha = correlation of low adherence between two of the same person's drug
       classes, after class differences (0 = drug-specific, 1 = entirely a person trait).
       95% CI by person bootstrap. (A person random-intercept model via variational Bayes was
       tried first; with ~9,000 person effects it ran out of memory on a laptop.)
    2. Phi coefficients between classes for the most common class pairs (>= 100 persons).
    """
    d = raw_l2[raw_l2["multum_l2_name"].isin(classes)]
    pc = d.groupby(["dupersid", "multum_l2_name"])["low_adherence"].max().reset_index()
    multi = pc.groupby("dupersid")["multum_l2_name"].transform("size") >= 2
    pc = pc[multi].sort_values("dupersid").reset_index(drop=True)

    def alpha(frame: pd.DataFrame) -> float:
        x = sm.add_constant(pd.get_dummies(frame["multum_l2_name"], drop_first=True, dtype=float))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fit = sm.GEE(frame["low_adherence"].astype(float), x, groups=frame["dupersid"],
                         family=sm.families.Binomial(),
                         cov_struct=sm.cov_struct.Exchangeable()).fit()  # fmt: skip
        return float(fit.model.cov_struct.dep_params)

    est = alpha(pc)
    persons = pc["dupersid"].unique()
    by_person = {k: g for k, g in pc.groupby("dupersid")}
    rng = np.random.default_rng(SEED)
    boots = []
    for _ in range(n_boot):
        pick = rng.choice(persons, len(persons))
        parts = [by_person[p].assign(dupersid=f"{p}#{i}") for i, p in enumerate(pick)]
        boots.append(alpha(pd.concat(parts, ignore_index=True)))
    lo, hi = np.percentile(boots, [2.5, 97.5])
    summary = pd.DataFrame([{
        "persons": int(len(persons)), "person_class_rows": int(len(pc)),
        "within_person_correlation": est, "ci_lo": float(lo), "ci_hi": float(hi),
        "base_rate": float(pc["low_adherence"].mean()), "n_unweighted": int(len(persons)),
    }])  # fmt: skip

    wide = pc.pivot(index="dupersid", columns="multum_l2_name", values="low_adherence")
    counts = {(a, b): int(wide[[a, b]].dropna().shape[0])
              for a, b in combinations(wide.columns, 2)}  # fmt: skip
    pairs = []
    for (a, b), n in sorted(counts.items(), key=lambda kv: -kv[1])[:top_pairs]:
        if n < 100:
            continue
        x = wide[[a, b]].dropna()
        phi = float(np.corrcoef(x[a], x[b])[0, 1])
        se = 1 / np.sqrt(n - 3)
        lo, hi = np.tanh(np.arctanh(phi) - 1.96 * se), np.tanh(np.arctanh(phi) + 1.96 * se)
        p_b_given_a = float(x.loc[x[a] == 1, b].mean())
        p_b_given_not_a = float(x.loc[x[a] == 0, b].mean())
        pairs.append({"class_a": a, "class_b": b, "phi": phi, "ci_lo": float(lo),
                      "ci_hi": float(hi), "p_low_b_if_low_a": p_b_given_a,
                      "p_low_b_if_not_low_a": p_b_given_not_a,
                      "n_unweighted": n})  # fmt: skip
    return {"summary": summary, "pairs": pd.DataFrame(pairs)}


# ----------------------------------------------------------------------------- hypotheses
def _cluster_logit(y: pd.Series, x: pd.DataFrame, groups: pd.Series) -> Any:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return sm.Logit(y, sm.add_constant(x, has_constant="add")).fit(
            disp=0, maxiter=300, cov_type="cluster",
            cov_kwds={"groups": pd.factorize(groups)[0]})  # fmt: skip


def person_hypotheses(frame: pd.DataFrame, symptom: pd.DataFrame) -> pd.DataFrame:
    """H1 and H3 on L1 new starts: logistic with class fixed effects, person-clustered SEs."""
    d, cols = crossclass.analysis_frame(frame, "L1")
    cls = pd.get_dummies(d["drug_class"], prefix="cls", drop_first=True, dtype=float)
    x = pd.concat([d[cols].astype(float), cls], axis=1)
    h1 = _cluster_logit(d["y"], x, d["dupersid"])
    b, se, p = h1.params["log_oop_30d"], h1.bse["log_oop_30d"], h1.pvalues["log_oop_30d"]
    rows = [{"hypothesis": "H1", "test": "OR of non-persistence per +1 SD log OOP/30d, "
             "within class (class fixed effects)", "estimate": float(np.exp(b)),
             "ci_lo": float(np.exp(b - 1.96 * se)), "ci_hi": float(np.exp(b + 1.96 * se)),
             "p": float(p), "n_unweighted": int(d["dupersid"].nunique()),
             "verdict": "supported" if b > 0 and p < 0.05 else "not supported"}]  # fmt: skip

    grp = d["drug_class"].map(symptom.set_index("multum_l2_name")["group"])
    keep = grp.isin(["asymptomatic", "symptomatic"])
    d3, x3 = d[keep], x[keep].copy()
    x3 = x3.loc[:, x3.abs().sum() > 0]  # drop dummies of the excluded (unclassified) classes
    x3["asym_x_oop"] = (grp[keep] == "asymptomatic").astype(float) * d3["log_oop_30d"]
    h3 = _cluster_logit(d3["y"], x3, d3["dupersid"])
    b, se, p = h3.params["asym_x_oop"], h3.bse["asym_x_oop"], h3.pvalues["asym_x_oop"]
    n_asym = int(d3.loc[grp[keep] == "asymptomatic", "drug_class"].nunique())
    n_sym = int(d3.loc[grp[keep] == "symptomatic", "drug_class"].nunique())
    rows.append({"hypothesis": "H3", "test": f"Ratio of OOP odds ratios, asymptomatic ({n_asym} "
                 f"classes) vs symptomatic ({n_sym}) classes", "estimate": float(np.exp(b)),
                 "ci_lo": float(np.exp(b - 1.96 * se)), "ci_hi": float(np.exp(b + 1.96 * se)),
                 "p": float(p), "n_unweighted": int(d3["dupersid"].nunique()),
                 "verdict": "supported" if b > 0 and p < 0.05 else "not supported"})  # fmt: skip
    return pd.DataFrame(rows)


def min_persons(profile_long: pd.DataFrame, population: str) -> pd.Series:
    """Smallest unweighted count behind each class's published metrics (for the export gate)."""
    d = profile_long.query("population == @population and period == '2019-2024'")
    d = d[d["n_unweighted"] >= MIN_N_RELIABLE]  # analysis inputs need >= 100 (survey.py)
    return d.groupby("drug_class")["n_unweighted"].min()
