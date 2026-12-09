"""Field reimbursement manager (FRM) deployment: which prescribers to cover? (PLAN.md section 6)

A method demonstration on public Part D data. Every number below is an assumption to replace with
a real team's figures; outputs leave the data directory only as aggregates, never by NPI.

Decision: how many FRMs to place in each state (integer n_s, total <= headcount) and which
prescribers they cover (binary x_i; a prescriber can only be covered by FRMs in their state).

  value_i  = patients facing PA/ST next year (barrier_patients) x uplift
             uplift = share of those patients whose access an FRM resolves or speeds up (swept)
  visits_i = visits per quarter the prescriber needs: 1 per started 100 specialty patients, 1-3
  capacity = VISITS_PER_FRM per FRM per quarter

  max  sum value_i x_i
  s.t. sum_{i in s} visits_i x_i <= VISITS_PER_FRM n_s   for every state s
       sum_s n_s <= headcount;   x binary, n integer >= 0

The baseline is the usual top-volume plan: the same model and constraints, but maximizing
specialty patients covered (ignoring friction). Both plans are scored on patients helped. The
uplift multiplies every value equally, so it changes how many patients are helped, not which
prescribers are chosen.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd
import pulp

log = logging.getLogger(__name__)

VISITS_PER_FRM = 240  # about 4 visits a day over 60 field days a quarter
PATIENTS_PER_VISIT_TIER = 100
MAX_VISITS = 3
UPLIFTS = (0.05, 0.10, 0.20)
HEADCOUNTS = (25, 50, 100, 200)


@dataclass
class Plan:
    selected: pd.Series  # bool by prescriber row
    frms: pd.Series  # FRMs per state
    objective: float
    status: str


def visits(patients: pd.Series) -> pd.Series:
    return np.ceil(patients / PATIENTS_PER_VISIT_TIER).clip(1, MAX_VISITS).astype(int)


# The hardest case (25 FRMs, friction-aware) takes about 50 s on a laptop. The old 120 s limit
# was hit in the Phase 9 clean-clone run and returned a plan worse than the greedy check.
TIME_LIMIT_S = 900


def solve(d: pd.DataFrame, value: str, headcount: int, time_limit: int = TIME_LIMIT_S) -> Plan:
    """PuLP / HiGHS solve of the deployment model, maximizing the column `value`."""
    prob = pulp.LpProblem("frm_deployment", pulp.LpMaximize)
    idx = d.index.tolist()
    # Variables are created through the problem (PuLP 4 dropped LpVariable.dicts; PuLP 3.3 has
    # add_variable too, so this runs on both).
    x = {i: prob.add_variable(f"x_{i}", cat="Binary") for i in idx}
    states = sorted(d["state_fips"].unique())
    n = {
        s: prob.add_variable(f"n_{s}", lowBound=0, upBound=headcount, cat="Integer") for s in states
    }
    v = d[value].to_dict()
    w = d["visits"].to_dict()
    prob += pulp.lpSum(v[i] * x[i] for i in idx)
    for s, g in d.groupby("state_fips"):
        prob += pulp.lpSum(w[i] * x[i] for i in g.index) <= VISITS_PER_FRM * n[s]
    prob += pulp.lpSum(n.values()) <= headcount
    # PuLP 4 bundles no solver; HiGHS comes with the `optimize` extra (highspy).
    stats = prob.solve(pulp.HiGHS(msg=False, timeLimit=time_limit, gapRel=1e-4))
    sel = pd.Series({i: (x[i].value() or 0) > 0.5 for i in idx})
    frms = pd.Series({s: int(round(n[s].value() or 0)) for s in states})
    status = _status(stats)
    if status != "Optimal":
        log.warning("FRM MIP (%s, %d FRMs) stopped with status %s", value, headcount, status)
    return Plan(sel, frms, float(pulp.value(prob.objective) or 0.0), status)


def _status(stats: object) -> str:
    """Solver status text. PuLP 4 (Python 3.12+) returns a result object with `status_str`;
    PuLP 3 (what the lockfile resolves on Python 3.11) returns an int code for `LpStatus`."""
    if hasattr(stats, "status_str"):
        return str(stats.status_str)
    return str(pulp.LpStatus[stats])  # type: ignore[attr-defined,unused-ignore]


def greedy(d: pd.DataFrame, value: str, headcount: int) -> float:
    """A feasible heuristic plan (so a lower bound for the MIP): within each state, take
    prescribers in order of value per visit while the visits fit k FRMs; then give FRMs to the
    states with the largest marginal gains. Exact when every prescriber needs one visit."""
    gains: list[float] = []
    for _, g in d.groupby("state_fips"):
        g = g.assign(r=g[value] / g["visits"]).sort_values("r", ascending=False)
        cum_v = g["visits"].cumsum().to_numpy()
        cum_val = np.concatenate([[0.0], g[value].cumsum().to_numpy()])
        prev = 0.0
        for k in range(1, headcount + 1):
            m = int(np.searchsorted(cum_v, VISITS_PER_FRM * k, side="right"))
            total = float(cum_val[m])
            if total <= prev:
                break
            gains.append(total - prev)
            prev = total
            if m >= len(g):
                break
    return float(sum(sorted(gains, reverse=True)[:headcount]))


def evaluate(d: pd.DataFrame, plan: Plan, headcount: int, name: str) -> dict[str, object]:
    s = d[plan.selected.reindex(d.index).fillna(False).astype(bool)]
    row: dict[str, object] = {
        "plan": name, "headcount": headcount, "status": plan.status,
        "frms_used": int(plan.frms.sum()), "states_with_frms": int((plan.frms > 0).sum()),
        "prescribers_covered": len(s), "visits_used": int(s["visits"].sum()),
        "specialty_patients_covered": float(s["patients"].sum()),
        "barrier_patients_covered": float(s["barrier_patients"].sum()),
        "rising_patients_covered": float(s["rising_patients"].sum()),
        "barrier_share_covered": float(s["barrier_patients"].sum() / s["patients"].sum()),
    }  # fmt: skip
    for u in UPLIFTS:
        row[f"helped_at_{int(u * 100)}pct"] = float(s["barrier_patients"].sum() * u)
    row["n_unweighted"] = len(s)
    return row


def run(d: pd.DataFrame, headcounts: tuple[int, ...] = HEADCOUNTS) -> dict[str, pd.DataFrame]:
    """Friction-aware plan vs top-volume baseline at each headcount."""
    # A fixed row order, so tied optima resolve the same way on every run.
    d = d.sort_values(list(d.columns), kind="mergesort").reset_index(drop=True)
    d["visits"] = visits(d["patients"])
    rows, alloc = [], []
    for h in headcounts:
        opt = solve(d, "barrier_patients", h)
        base = solve(d, "patients", h)
        r_opt = evaluate(d, opt, h, "friction-aware")
        r_opt["greedy_check"] = greedy(d, "barrier_patients", h)
        rows += [r_opt, evaluate(d, base, h, "top-volume baseline")]
        for name, p in (("friction-aware", opt), ("top-volume baseline", base)):
            sel = p.selected.reindex(d.index).fillna(False).astype(bool)
            cov = d[sel].groupby("state_fips").size()
            alloc.append(pd.DataFrame({"plan": name, "headcount": h, "state_fips": p.frms.index,
                                       "frms": p.frms.to_numpy(),
                                       "prescribers_covered": cov.reindex(p.frms.index)
                                       .fillna(0).astype(int).to_numpy()}))  # fmt: skip
    res = pd.DataFrame(rows)
    piv = res.pivot(index="headcount", columns="plan", values="barrier_patients_covered")
    res["gain_vs_baseline_pct"] = res["headcount"].map(
        (piv["friction-aware"] / piv["top-volume baseline"] - 1) * 100)  # fmt: skip
    return {"scenarios": res, "allocation": pd.concat(alloc, ignore_index=True)}
