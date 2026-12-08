"""Export gate for anything derived from MEPS that leaves the data directory (GOVERNANCE.md).

Rule: every exported table is an aggregate with an `n_unweighted` column, and every row describes
at least MIN_CELL_SIZE_FOR_EXPORT (11) unweighted MEPS persons or rows. Person identifiers never
appear. `check_frame` runs before a file is written; `check_exports` re-checks every CSV in the
export folders (also run by pytest).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from saa import config

EXPORT_DIRS = (config.REPO_ROOT / "docs" / "figures", config.REPO_ROOT / "powerbi" / "data")
FORBIDDEN_COLUMNS = frozenset({"dupersid", "duid", "pid", "linkidx", "rxrecidx", "evntidx",
                               "condidx", "varpsu", "psu9624"})  # fmt: skip
N_COLUMN = "n_unweighted"


class ExportError(ValueError):
    """An aggregate failed the small-cell or no-identifier rule."""


def problems(df: pd.DataFrame) -> list[str]:
    out = []
    bad_cols = FORBIDDEN_COLUMNS & {c.lower() for c in df.columns}
    if bad_cols:
        out.append(f"person-level identifier columns: {sorted(bad_cols)}")
    if N_COLUMN not in df.columns:
        out.append(f"missing {N_COLUMN} column")
    else:
        small = df[pd.to_numeric(df[N_COLUMN], errors="coerce").fillna(0)
                   < config.MIN_CELL_SIZE_FOR_EXPORT]  # fmt: skip
        if len(small):
            out.append(f"{len(small)} rows with {N_COLUMN} < {config.MIN_CELL_SIZE_FOR_EXPORT}")
    return out


def check_frame(df: pd.DataFrame, name: str) -> None:
    found = problems(df)
    if found:
        raise ExportError(f"{name}: " + "; ".join(found))


def write_csv(df: pd.DataFrame, path: Path) -> Path:
    """Gate, then write an aggregate table."""
    check_frame(df, path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, float_format="%.6g")
    return path


def check_exports(dirs: tuple[Path, ...] = EXPORT_DIRS) -> dict[str, list[str]]:
    """Problems per exported CSV (empty dict = all files pass)."""
    out: dict[str, list[str]] = {}
    for d in dirs:
        for f in sorted(d.rglob("*.csv")) if d.exists() else []:
            found = problems(pd.read_csv(f))
            if found:
                out[str(f)] = found
    return out
