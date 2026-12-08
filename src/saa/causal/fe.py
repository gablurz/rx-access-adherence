"""Linear regression with several high-dimensional fixed effects and cluster-robust SEs.

Fixed effects are absorbed by alternating projections (iterated group demeaning, as in reghdfe /
pyfixest), then OLS runs on the demeaned data. Standard errors are clustered (CR1). The
small-sample factor counts only the regressors, not the absorbed fixed effects, which is the
reghdfe convention when the fixed effects are nested in the clusters.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import sparse, stats


@dataclass
class FEResult:
    coef: pd.Series
    se: pd.Series
    n_obs: int
    n_clusters: int

    def table(self, level: float = 0.95) -> pd.DataFrame:
        z = stats.t.ppf(0.5 + level / 2, self.n_clusters - 1)
        t = self.coef / self.se
        return pd.DataFrame({"term": self.coef.index, "coef": self.coef.to_numpy(),
                             "se": self.se.to_numpy(),
                             "ci_lo": (self.coef - z * self.se).to_numpy(),
                             "ci_hi": (self.coef + z * self.se).to_numpy(),
                             "p": 2 * stats.t.sf(np.abs(t.to_numpy()), self.n_clusters - 1),
                             "n_obs": self.n_obs, "n_clusters": self.n_clusters})  # fmt: skip


def demean(
    values: np.ndarray, groups: list[np.ndarray], weights: np.ndarray | None = None,
    tol: float = 1e-10, max_iter: int = 2000,
) -> np.ndarray:  # fmt: skip
    """Residualize each column of `values` on all fixed effects (integer group codes)."""
    x = np.array(values, dtype=float, copy=True)
    n = len(x)
    w = np.ones(n) if weights is None else np.asarray(weights, dtype=float)
    # One sparse indicator matrix per FE: group means of every column in one product.
    mats = [sparse.csr_matrix((w, (g, np.arange(n))), shape=(g.max() + 1, n)) for g in groups]
    sums = [np.asarray(m.sum(axis=1)).ravel() for m in mats]
    for _ in range(max_iter):
        before = x.copy()
        for g, m, s in zip(groups, mats, sums, strict=True):
            x -= (m @ x / s[:, None])[g]
        if np.max(np.abs(x - before)) < tol * (1 + np.max(np.abs(x))):
            break
    return x


def feols(
    df: pd.DataFrame, y: str, xvars: list[str], fe: list[str], cluster: str,
    weights: str | None = None,
) -> FEResult:  # fmt: skip
    """OLS of y on xvars, absorbing the fixed effects `fe`, with SEs clustered on `cluster`."""
    d = df.dropna(subset=[y, *xvars]).reset_index(drop=True)
    w = None if weights is None else d[weights].to_numpy(dtype=float)
    groups = [pd.factorize(d[f])[0] for f in fe]
    m = demean(d[[y, *xvars]].to_numpy(dtype=float), groups, w)
    yy, xx = m[:, 0], m[:, 1:]
    keep = np.abs(xx).max(axis=0) > 1e-12  # drop regressors fully absorbed by the FEs
    xx, names = xx[:, keep], [v for v, k in zip(xvars, keep, strict=True) if k]
    sw = np.ones(len(d)) if w is None else w
    xw = xx * sw[:, None]
    bread = np.linalg.pinv(xx.T @ xw)
    beta = bread @ (xw.T @ yy)
    resid = yy - xx @ beta
    cl = pd.factorize(d[cluster])[0]
    scores = np.zeros((cl.max() + 1, xx.shape[1]))
    np.add.at(scores, cl, xw * resid[:, None])
    n, k, g = len(d), xx.shape[1], cl.max() + 1
    ssc = g / (g - 1) * (n - 1) / (n - k)
    vcov = ssc * bread @ (scores.T @ scores) @ bread
    return FEResult(pd.Series(beta, index=names), pd.Series(np.sqrt(np.diag(vcov)), index=names),
                    n, g)  # fmt: skip
