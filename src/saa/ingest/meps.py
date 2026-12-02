"""AHRQ MEPS Household Component public-use files: download, convert to bronze, check variables.

Data use: MEPS files are covered by AHRQ's data use agreement (quoted in docs/GOVERNANCE.md).
This module only downloads and converts files. It never links MEPS to any external data.
"""

from __future__ import annotations

import logging
import zipfile
from dataclasses import dataclass
from pathlib import Path

from saa import config
from saa.ingest import http, manifest
from saa.ingest.convert import extract_member, stata_to_parquet

log = logging.getLogger(__name__)

BASE = "https://meps.ahrq.gov/mepsweb/data_files/pufs"


@dataclass(frozen=True)
class MepsFile:
    puf: str  # AHRQ file number, e.g. "HC-248A"
    kind: str  # fyc | pmed | cond | clnk | long | pooled
    period: str  # data year ("2023") or panel ("P27")
    folder: str  # URL folder under /pufs/
    stem: str  # zip stem; the Stata zip is f"{stem}dta.zip"
    yy: str = ""  # 2-digit year used in variable names (RXSF23X), blank if n/a

    @property
    def url(self) -> str:
        return f"{BASE}/{self.folder}/{self.stem}dta.zip"

    @property
    def bronze_path(self) -> Path:
        return config.BRONZE_DIR / "meps" / self.kind / f"{self.puf}.parquet"


# Verified 2026-12-02 against meps.ahrq.gov detail pages / HTTP 200 checks (docs/PLAN.md §2).
_YEARLY = {
    # year: (FYC, PMED, COND, appendix folder/stem for condition-event links)
    2019: ("HC-216", "HC-213A", "HC-214", ("h213i", "h213if1")),
    2020: ("HC-224", "HC-220A", "HC-222", ("h220i", "h220if1")),
    2021: ("HC-233", "HC-229A", "HC-231", ("h229i", "h229if1")),
    2022: ("HC-243", "HC-239A", "HC-241", ("h239i", "h239i")),
    2023: ("HC-251", "HC-248A", "HC-249", ("h248i", "h248i")),
    2024: ("HC-256", "HC-254A", "HC-255", ("h254i", "h254i")),
}
_PANELS = {24: "HC-225", 25: "HC-234", 26: "HC-244", 27: "HC-252", 28: "HC-257"}


def _folder(puf: str) -> str:
    return "h" + puf.split("-")[1].lower()


def catalog(years: tuple[int, ...] = config.MEPS_YEARS) -> list[MepsFile]:
    files: list[MepsFile] = []
    for y in years:
        fyc, pmed, cond, (afold, astem) = _YEARLY[y]
        yy = f"{y % 100:02d}"
        for puf, kind in ((fyc, "fyc"), (pmed, "pmed"), (cond, "cond")):
            f = _folder(puf)
            files.append(MepsFile(puf, kind, str(y), f, f, yy))
        clnk_puf = "HC-" + astem[1:].upper()
        files.append(MepsFile(clnk_puf, "clnk", str(y), afold, astem, yy))
    for panel, puf in _PANELS.items():
        files.append(MepsFile(puf, "long", f"P{panel}", _folder(puf), _folder(puf)))
    # Pooled linkage file for common variance strata across years (1996-2024 edition).
    files.append(MepsFile("HC-036", "pooled", "1996-2024", "h036", "h36u24"))
    return files


def ingest_file(mf: MepsFile, *, force: bool = False) -> Path:
    """Download one MEPS Stata zip, convert every .dta inside to Parquet, record in manifest."""
    if (done := outputs_for(mf)) and not force:
        log.info("bronze exists: %s", done[0].name)
        return done[0]
    zpath = http.download(mf.url, config.RAW_DIR / "meps" / f"{mf.stem}dta.zip")
    digest = http.sha256_file(zpath)
    with zipfile.ZipFile(zpath) as zf:
        # Skip macOS resource-fork entries (__MACOSX/._name.dta) that some MEPS zips contain.
        members = [
            m
            for m in zf.namelist()
            if m.lower().endswith(".dta")
            and not m.startswith("__MACOSX")
            and not Path(m).name.startswith("._")
        ]
        if not members:
            raise RuntimeError(f"no .dta in {zpath.name}: {zf.namelist()}")
        tmp_dir = config.RAW_DIR / "meps" / "_extract"
        outputs: list[Path] = []
        for m in members:
            dta = extract_member(zf, m, tmp_dir)
            # Appendix zips (2022+) can hold more than one table; keep each, suffix by name.
            dest = mf.bronze_path
            if len(members) > 1:
                dest = dest.with_name(f"{mf.puf}__{Path(m).stem.lower()}.parquet")
            rows, _ = stata_to_parquet(dta, dest)
            dta.unlink()
            outputs.append(dest)
            manifest.append(
                manifest.Record(
                    source="meps",
                    dataset=mf.puf,
                    period=mf.period,
                    url=mf.url,
                    output=manifest.rel(dest),
                    bytes=zpath.stat().st_size,
                    sha256=digest,
                    rows=rows,
                    note=f"{mf.kind}; member {Path(m).name}",
                )
            )
            log.info("MEPS %s %s -> %s (%d rows)", mf.puf, m, dest.name, rows)
    return outputs[0]


def outputs_for(mf: MepsFile) -> list[Path]:
    """Bronze Parquet files produced for `mf` (one, or one per table for multi-table zips)."""
    return sorted(mf.bronze_path.parent.glob(f"{mf.puf}*.parquet"))


def ingest(years: tuple[int, ...] = config.MEPS_YEARS, *, force: bool = False) -> None:
    for mf in catalog(years):
        ingest_file(mf, force=force)
