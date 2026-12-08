"""Design-based (survey-weighted) domain means for MEPS, by Taylor linearization.

Implements the standard ratio-mean linearization used by SUDAAN / R `survey` / samplics, for a
stratified cluster design with replacement at the PSU stage:

    mean_d = sum(w * y * I_d) / sum(w * I_d)
    z_i    = w_i * I_d,i * (y_i - mean_d) / sum(w * I_d)
    var    = sum_h n_h / (n_h - 1) * sum_j (z_hj - zbar_h)^2

where z_hj are PSU totals and n_h counts every PSU in stratum h in the WHOLE sample (domain
estimation: PSUs with no domain members contribute zeros). Pooled MEPS years use the pooled
variance strata/PSUs (`stra9624`, `psu9624`, HC-036). A test cross-checks samplics, which is
archived upstream, so the computation lives here.

AHRQ reliability rule (GOVERNANCE.md): an estimate is published only if it rests on >= 100
unweighted observations and its relative standard error is <= 30%.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

MIN_N_RELIABLE = 100
MAX_RSE = 0.30


def domain_means(
    df: pd.DataFrame,
    y: str,
    weight: str,
    strata: str,
    psu: str,
    by: str | list[str],
    persons: str | None = "dupersid",
) -> pd.DataFrame:
    """Weighted mean of `y` and its linearized SE for each domain defined by `by`.

    Rows with missing `y`, weight or domain are outside every domain (but their PSUs still count
    toward n_h). Returns one row per domain with estimate, se, rse, n_unweighted, n_persons and
    a `reliable` flag.
    """
    by = [by] if isinstance(by, str) else list(by)
    d = df[[y, weight, strata, psu, *by, *([persons] if persons else [])]].copy()
    d["_h"] = d[strata].astype(str)
    d["_j"] = d["_h"] + "|" + d[psu].astype(str)
    n_h = d.groupby("_h")["_j"].nunique()

    ok = d[y].notna() & d[weight].notna() & (d[weight] > 0) & d[by].notna().all(axis=1)
    s = d[ok].copy()
    s["_dom"] = s[by[0]].astype(str)
    for c in by[1:]:
        s["_dom"] = s["_dom"] + "||" + s[c].astype(str)
    s["_wy"] = s[weight] * s[y].astype(float)
    tot = s.groupby("_dom").agg(W=(weight, "sum"), WY=("_wy", "sum"), n=(y, "size"))
    tot["est"] = tot["WY"] / tot["W"]
    s = s.join(tot[["est", "W"]], on="_dom")
    s["_z"] = s[weight] * (s[y].astype(float) - s["est"]) / s["W"]

    psu_tot = s.groupby(["_dom", "_h", "_j"])["_z"].sum().rename("z").reset_index()
    # PSUs of stratum h with no domain members have z = 0, so over all n_h PSUs:
    #   sum_j (z_hj - zbar_h)^2 = sum_j z_hj^2 - (sum_j z_hj)^2 / n_h
    psu_tot["z2"] = psu_tot["z"] ** 2
    st = psu_tot.groupby(["_dom", "_h"]).agg(s1=("z", "sum"), s2=("z2", "sum")).reset_index()
    nh = n_h.reindex(st["_h"]).to_numpy().astype(float)
    ss = st["s2"].to_numpy() - st["s1"].to_numpy() ** 2 / nh
    st["v"] = np.where(nh > 1, nh / np.maximum(nh - 1, 1), 0.0) * ss
    tot["se"] = np.sqrt(st.groupby("_dom")["v"].sum().clip(lower=0))
    out = s.drop_duplicates("_dom").set_index("_dom")[by].join(tot[["est", "se", "n"]])
    if persons:
        out = out.join(s.groupby("_dom")[persons].nunique().rename("n_persons"))
    out = out.rename(columns={"est": "estimate", "n": "n_unweighted"}).reset_index(drop=True)
    out["rse"] = out["se"] / out["estimate"].abs().replace(0, np.nan)
    out["reliable"] = (out["n_unweighted"] >= MIN_N_RELIABLE) & (out["rse"].fillna(0) <= MAX_RSE)
    return out
