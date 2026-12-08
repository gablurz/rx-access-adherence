"""Project paths and analysis constants shared across pipeline stages."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read_dotenv(path: Path) -> dict[str, str]:
    """Minimal KEY=VALUE reader for the gitignored `.env` (no extra dependency)."""
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


_DOTENV = _read_dotenv(REPO_ROOT / ".env")

# Data can live outside the repo (e.g. off a OneDrive-synced folder): set SAA_DATA_DIR in the
# environment or in `.env`. Defaults to ./data.
DATA_DIR = Path(os.environ.get("SAA_DATA_DIR") or _DOTENV.get("SAA_DATA_DIR") or REPO_ROOT / "data")

RAW_DIR = DATA_DIR / "raw"
BRONZE_DIR = DATA_DIR / "bronze"
SILVER_DIR = DATA_DIR / "silver"
GOLD_DIR = DATA_DIR / "gold"
DUCKDB_PATH = DATA_DIR / "saa.duckdb"

# MEPS data years in scope (see docs/PLAN.md section 2).
MEPS_YEARS: tuple[int, ...] = (2019, 2020, 2021, 2022, 2023, 2024)

# Minimum unweighted persons for a drug class to be reported on its own (PLAN.md section 4).
MIN_PERSONS_PER_CLASS = 200
# Minimum unweighted events (e.g. non-persistent episodes) for a class-specific model.
MIN_EVENTS_PER_CLASS_MODEL = 50
# Small-cell rule for anything written outside data/ (PLAN.md section 8, GOVERNANCE.md).
MIN_CELL_SIZE_FOR_EXPORT = 11

PDC_THRESHOLD = 0.8


def layer_dirs() -> list[Path]:
    """Return the medallion layer directories in pipeline order."""
    return [RAW_DIR, BRONZE_DIR, SILVER_DIR, GOLD_DIR]


# State FIPS -> postal code (50 states + DC).
STATE_POSTAL: dict[str, str] = {
    "01": "AL",
    "02": "AK",
    "04": "AZ",
    "05": "AR",
    "06": "CA",
    "08": "CO",
    "09": "CT",
    "10": "DE",
    "11": "DC",
    "12": "FL",
    "13": "GA",
    "15": "HI",
    "16": "ID",
    "17": "IL",
    "18": "IN",
    "19": "IA",
    "20": "KS",
    "21": "KY",
    "22": "LA",
    "23": "ME",
    "24": "MD",
    "25": "MA",
    "26": "MI",
    "27": "MN",
    "28": "MS",
    "29": "MO",
    "30": "MT",
    "31": "NE",
    "32": "NV",
    "33": "NH",
    "34": "NJ",
    "35": "NM",
    "36": "NY",
    "37": "NC",
    "38": "ND",
    "39": "OH",
    "40": "OK",
    "41": "OR",
    "42": "PA",
    "44": "RI",
    "45": "SC",
    "46": "SD",
    "47": "TN",
    "48": "TX",
    "49": "UT",
    "50": "VT",
    "51": "VA",
    "53": "WA",
    "54": "WV",
    "55": "WI",
    "56": "WY",
}
