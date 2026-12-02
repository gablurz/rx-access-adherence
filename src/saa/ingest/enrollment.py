"""CMS Monthly Enrollment by Contract/Plan/State/County (CPSC).

Used to (a) weight formulary metrics by plan enrollment (PLAN.md decision D6) and (b) supply
the SSA-to-FIPS county crosswalk needed to place SPUF plans (SSA county codes) on a FIPS map.

One month per formulary quarter: the middle month (Feb, May, Aug, Nov). The cms.gov URL
pattern below works from Feb 2020 onward. 2019 months are not published at a stable URL;
2019 formulary quarters therefore use the unweighted metric only (documented in PLAN.md).
CMS shows enrollment of 10 or fewer as "*" (suppressed); bronze keeps it as published.
"""

from __future__ import annotations

import calendar
import logging
import tempfile
import zipfile
from pathlib import Path

from saa import config
from saa.ingest import http, manifest
from saa.ingest.convert import delimited_to_parquet, extract_member

log = logging.getLogger(__name__)

URL = "https://www.cms.gov/files/zip/monthly-enrollment-cpsc-{month}-{year}.zip"
MID_MONTH = {1: 2, 2: 5, 3: 8, 4: 11}


def month_for_quarter(quarter: str) -> tuple[int, int]:
    """'2024Q3' -> (2024, 8)."""
    return int(quarter[:4]), MID_MONTH[int(quarter[-1])]


def url_for(year: int, month: int) -> str:
    return URL.format(month=calendar.month_name[month].lower(), year=year)


def ingest_month(year: int, month: int, *, force: bool = False) -> bool:
    period = f"{year}-{month:02d}"
    if not force and manifest.already_done("cms_cpsc", "enrollment", period):
        return True
    url = url_for(year, month)
    if not http.url_exists(url):
        log.warning("CPSC %s not available at %s", period, url)
        return False
    zpath = http.download(url, config.RAW_DIR / "cms" / "cpsc" / Path(url).name)
    digest = http.sha256_file(zpath)
    with zipfile.ZipFile(zpath) as zf, tempfile.TemporaryDirectory(dir=config.RAW_DIR) as tmp:
        for member in zf.namelist():
            name = Path(member).name.lower()
            if not name.endswith(".csv"):
                continue
            table = "contract_info" if "contract" in name else "enrollment"
            csv = extract_member(zf, member, Path(tmp))
            dest = config.BRONZE_DIR / "cms" / "cpsc" / table / f"{period}.parquet"
            rows = delimited_to_parquet(csv, dest)
            manifest.append(
                manifest.Record("cms_cpsc", table, period, url, manifest.rel(dest),
                                zpath.stat().st_size, digest, rows, note=Path(member).name)
            )  # fmt: skip
            log.info("CPSC %s %s (%d rows)", period, table, rows)
    zpath.unlink()  # ~37 MB each; the Parquet keeps everything
    return True


def ingest(quarters: list[str], *, force: bool = False) -> list[str]:
    """Ingest the mid-quarter month for each quarter. Returns quarters with no file."""
    missing: list[str] = []
    for q in quarters:
        y, m = month_for_quarter(q)
        if not ingest_month(y, m, force=force):
            missing.append(q)
    return missing
