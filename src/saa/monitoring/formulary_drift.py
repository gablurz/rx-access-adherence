"""Quarter-over-quarter drift in Part D formulary design (CMS SPUF only, no MEPS).

For each SPUF release quarter, the enrollment-weighted distribution of each access feature over
formulary x drug rows is compared with the reference quarter (the first with CPSC enrollment,
2019Q4) and with the previous quarter. Features: lowest tier, PA / step therapy / quantity limit
on every version, estimated OOP per 30 days and drug cost per 30 days (binned at reference
deciles). Release quarters before 2019Q4 have no enrollment and are left out (PLAN.md section 11).
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from saa import config
from saa.monitoring.drift import N_BINS, band, psi_from_shares

REF_QUARTER = "2019Q4"
AFS_REF_QUARTER = "2024Q3"  # last release of contract year 2024, the Phase 5 AFS reference
CATEGORICAL = ("tier_min", "pa_all", "st_all", "ql_all")
NUMERIC = ("est_oop_30d", "drug_cost_per_30d")


def _src() -> str:
    return f"read_parquet('{(config.GOLD_DIR / 'plan_drug_access.parquet').as_posix()}')"


def distributions() -> pd.DataFrame:
    """Enrollment-weighted share per release quarter x feature x bin (one DuckDB pass each)."""
    con = duckdb.connect()
    try:
        out = []
        for c in CATEGORICAL:
            out.append(con.execute(f"""
                SELECT release_quarter, '{c}' AS feature, COALESCE(CAST({c} AS VARCHAR), 'missing')
                       AS bin, SUM(enrollment) AS w, COUNT(*) AS n
                FROM {_src()} WHERE enrollment > 0 AND release_quarter >= '{REF_QUARTER}'
                GROUP BY ALL""").df())  # fmt: skip
        for c in NUMERIC:
            qs = ", ".join(f"{q:.2f}" for q in np.linspace(0.1, 0.9, N_BINS - 1))
            edges = con.execute(f"""
                SELECT quantile_cont({c}, [{qs}]) FROM {_src()}
                WHERE release_quarter = '{REF_QUARTER}' AND enrollment > 0""").fetchone()
            cuts = sorted(set(edges[0])) if edges and edges[0] else []
            case = " ".join(f"WHEN {c} <= {e} THEN {i}" for i, e in enumerate(cuts))
            out.append(con.execute(f"""
                SELECT release_quarter, '{c}' AS feature,
                       CASE WHEN {c} IS NULL THEN 'missing'
                            ELSE CAST(CASE {case} ELSE {len(cuts)} END AS VARCHAR) END AS bin,
                       SUM(enrollment) AS w, COUNT(*) AS n
                FROM {_src()} WHERE enrollment > 0 AND release_quarter >= '{REF_QUARTER}'
                GROUP BY ALL""").df())  # fmt: skip
    finally:
        con.close()
    d = pd.concat(out, ignore_index=True)
    d["share"] = d["w"] / d.groupby(["release_quarter", "feature"])["w"].transform("sum")
    return d


def quarter_psi(dist: pd.DataFrame) -> pd.DataFrame:
    """PSI vs the reference quarter and vs the previous quarter, per feature."""
    rows = []
    for f, g in dist.groupby("feature"):
        by_q = {q: s.set_index("bin")["share"] for q, s in g.groupby("release_quarter")}
        quarters = sorted(by_q)
        for i, q in enumerate(quarters):
            rows.append({
                "feature": f, "release_quarter": q, "contract_year": _contract_year(q),
                "psi_vs_ref": psi_from_shares(by_q[REF_QUARTER], by_q[q]),
                "psi_vs_prev": psi_from_shares(by_q[quarters[i - 1]], by_q[q]) if i else np.nan,
                "psi_vs_afs_ref": psi_from_shares(by_q[AFS_REF_QUARTER], by_q[q]),
                "n_unweighted": int(g.loc[g["release_quarter"] == q, "n"].sum()),
            })  # fmt: skip
    out = pd.DataFrame(rows)
    out["band_vs_prev"] = out["psi_vs_prev"].map(lambda v: band(v) if pd.notna(v) else "")
    return out


def _contract_year(q: str) -> int:
    """Q4 releases already describe the next contract year (PLAN.md section 11)."""
    return int(q[:4]) + (1 if q.endswith("Q4") else 0)


def feature_means(dist: pd.DataFrame) -> pd.DataFrame:
    """Enrollment-weighted share of rows with PA / ST / QL, and share on tier >= 4, by quarter."""
    rows = []
    for q, g in dist.groupby("release_quarter"):
        row: dict[str, object] = {"release_quarter": q, "contract_year": _contract_year(q)}
        for f in ("pa_all", "st_all", "ql_all"):
            s = g[g["feature"] == f]
            row[f] = float(s.loc[s["bin"] == "1", "share"].sum())
        t = g[(g["feature"] == "tier_min") & (g["bin"] != "missing")]
        row["tier_4_plus"] = float(t.loc[t["bin"].astype(int) >= 4, "share"].sum())
        row["n_unweighted"] = int(g.loc[g["feature"] == "pa_all", "n"].sum())
        rows.append(row)
    return pd.DataFrame(rows)
