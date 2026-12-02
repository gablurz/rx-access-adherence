"""Area-level context: CDC/ATSDR Social Vulnerability Index (county) and HRSA shortage areas.

Track B only. These files are never joined to MEPS persons (MEPS public files carry only
Census region; see PLAN.md section 3).
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

from saa import config
from saa.ingest import http, manifest
from saa.ingest.convert import delimited_to_parquet

log = logging.getLogger(__name__)

SOURCES = {
    # name: (url, period)
    "svi_county": (
        "https://svi.cdc.gov/Documents/Data/2022/csv/states_counties/SVI_2022_US_county.csv",
        "2022",
    ),
    # HRSA refreshes daily; the period records the download date.
    "hpsa_primary_care": (
        "https://data.hrsa.gov/DataDownload/DD_Files/BCD_HPSA_FCT_DET_PC.csv",
        date.today().isoformat(),
    ),
}


def ingest(*, force: bool = False) -> None:
    for name, (url, period) in SOURCES.items():
        if not force and manifest.already_done("area", name, period):
            continue
        raw = config.RAW_DIR / "area" / Path(url).name
        http.download(url, raw, overwrite=True)
        dest = config.BRONZE_DIR / "area" / name / f"{period}.parquet"
        rows = delimited_to_parquet(raw, dest, null_padding=True)
        manifest.append(
            manifest.Record("area", name, period, url, manifest.rel(dest),
                            raw.stat().st_size, http.sha256_file(raw), rows)
        )  # fmt: skip
        log.info("%s %s (%d rows)", name, period, rows)
