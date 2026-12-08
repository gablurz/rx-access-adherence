"""Data access and aggregation for the Streamlit app. Pure pandas, so it is unit-testable.

The app reads only the committed, gated tables in powerbi/data and docs/OVERVIEW.md, so it
runs from a clean clone without the data directory.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from saa import config

PBI_DIR = config.REPO_ROOT / "powerbi" / "data"
DOCS_DIR = config.REPO_ROOT / "docs"
TEXT_COLS = {"state_fips": str, "ingredient_key": str, "fips": str}
IMAGE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<path>[^)]+)\)\s*$")


def table(name: str, base: Path = PBI_DIR) -> pd.DataFrame:
    return pd.read_csv(base / f"{name}.csv", dtype=TEXT_COLS)


def overview_blocks(path: Path = DOCS_DIR / "OVERVIEW.md") -> list[tuple[str, str]]:
    """Split OVERVIEW.md into ("md", text) and ("image", path) blocks for rendering.

    Relative links to other docs are left as text; image paths are resolved against docs/.
    """
    blocks: list[tuple[str, str]] = []
    buf: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = IMAGE.match(line)
        if m:
            if buf:
                blocks.append(("md", "\n".join(buf)))
                buf = []
            blocks.append(("image", str((path.parent / m["path"]).resolve())))
        else:
            buf.append(line)
    if buf:
        blocks.append(("md", "\n".join(buf)))
    return blocks


def weighted(df: pd.DataFrame, value: str, weight: str) -> float:
    w = df[weight].fillna(0)
    return float((df[value] * w).sum() / w.sum()) if w.sum() > 0 else float("nan")


def state_early_warning(si: pd.DataFrame, classes: list[str] | None = None,
                        specialty_only: bool = False,
                        ingredients: pd.DataFrame | None = None) -> pd.DataFrame:  # fmt: skip
    """Per state: 2024 patients, newly / no longer facing, and enrollment-weighted barriers."""
    d = si
    if ingredients is not None and (classes or specialty_only):
        keep = ingredients
        if classes:
            keep = keep[keep["drug_class"].isin(classes)]
        if specialty_only:
            keep = keep[keep["is_specialty"].astype(str).str.lower() == "true"]
        d = d[d["ingredient_key"].isin(keep["ingredient_key"])]
    g = d.groupby("state_fips").agg(patients=("patients_2024", "sum"),
                                    newly_facing=("newly_facing", "sum"),
                                    no_longer_facing=("no_longer_facing", "sum"))  # fmt: skip
    for col in ("barrier_2024", "barrier_2026"):
        g[col] = d.groupby("state_fips").apply(
            lambda x, c=col: weighted(x, c, c.replace("barrier", "enr_listing")),
            include_groups=False,
        )
    g["newly_pct"] = g["newly_facing"] / g["patients"]
    return g.reset_index()


def ingredient_early_warning(si: pd.DataFrame, ing: pd.DataFrame) -> pd.DataFrame:
    g = si.groupby("ingredient_key").agg(
        patients=("patients_2024", "sum"),
        newly_facing=("newly_facing", "sum"),
        no_longer_facing=("no_longer_facing", "sum"),
    )
    for col in ("barrier_2024", "barrier_2026"):
        g[col] = si.groupby("ingredient_key").apply(
            lambda x, c=col: weighted(x, c, c.replace("barrier", "enr_listing")),
            include_groups=False,
        )
    g = g.reset_index().merge(ing[["ingredient_key", "ingredient_name", "drug_class",
                                   "is_specialty"]], on="ingredient_key")  # fmt: skip
    return g.sort_values("newly_facing", ascending=False).reset_index(drop=True)


def class_friction(cy: pd.DataFrame, year: int, min_claims: float = 1e5,
                   min_ingredients: int = 2) -> pd.DataFrame:  # fmt: skip
    d = cy[(cy["yr"] == year) & (cy["claims"] >= min_claims)
           & (cy["n_ingredients"] >= min_ingredients)]  # fmt: skip
    return d.sort_values("afs", ascending=False).reset_index(drop=True)


def frm_extra_helped(sc: pd.DataFrame, headcount: int, uplift: float) -> dict[str, float]:
    s = sc[sc["headcount"] == headcount].set_index("plan")
    opt, base = s.loc["friction-aware"], s.loc["top-volume baseline"]
    return {
        "barrier_opt": float(opt["barrier_patients_covered"]),
        "barrier_base": float(base["barrier_patients_covered"]),
        "gain_pct": float(opt["barrier_patients_covered"] / base["barrier_patients_covered"] - 1),
        "helped_opt": float(opt["barrier_patients_covered"] * uplift),
        "extra_helped": float(
            (opt["barrier_patients_covered"] - base["barrier_patients_covered"]) * uplift
        ),  # fmt: skip
        "specialty_patients_diff": float(
            opt["specialty_patients_covered"] / base["specialty_patients_covered"] - 1
        ),  # fmt: skip
    }
