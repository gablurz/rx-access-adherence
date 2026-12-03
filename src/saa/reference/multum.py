"""Multum Lexicon therapeutic class names, taken from the value labels in MEPS PMED Stata files.

MEPS stores classes as numeric codes (TC1, TC1S1, TC1S1_1, ...). Multum category IDs are unique
across levels (e.g. 40 = cardiovascular agents, 42 = beta-adrenergic blocking agents), so one
code -> name table covers every level. Labels are read from file metadata only (no records).
"""

from __future__ import annotations

import logging
import re
import zipfile
from pathlib import Path

import pandas as pd
import pyreadstat

from saa import config
from saa.ingest.convert import extract_member
from saa.ingest.meps import catalog

log = logging.getLogger(__name__)

_TC_VAR = re.compile(r"^TC\d(S\d(_\d)?)?$", re.IGNORECASE)


def labels_from_dta(dta: Path) -> dict[int, str]:
    _, meta = pyreadstat.read_dta(str(dta), metadataonly=True)
    out: dict[int, str] = {}
    for var, label_set in meta.variable_to_label.items():
        if _TC_VAR.match(var):
            for code, name in meta.value_labels.get(label_set, {}).items():
                if int(code) > 0:
                    out[int(code)] = str(name).strip()
    return out


def clean_label(s: str) -> str:
    """Drop the leading code MEPS puts in some labels ("40 CARDIOVASCULAR AGENTS")."""
    return re.sub(r"^\s*-?\d+\s*[-:.]?\s*", "", s).strip().lower()


def build() -> Path:
    """Write silver/ref/multum_class.parquet (code, name, latest year seen)."""
    rows: dict[int, tuple[str, int]] = {}
    tmp = config.RAW_DIR / "meps" / "_extract"
    for mf in (m for m in catalog() if m.kind == "pmed"):
        zpath = config.RAW_DIR / "meps" / f"{mf.stem}dta.zip"
        if not zpath.exists():
            log.warning("missing %s; run `saa ingest meps` first", zpath)
            continue
        with zipfile.ZipFile(zpath) as zf:
            member = next(
                m for m in zf.namelist()
                if m.lower().endswith(".dta") and not Path(m).name.startswith("._")
                and not m.startswith("__MACOSX")
            )  # fmt: skip
            dta = extract_member(zf, member, tmp)
        try:
            for code, name in labels_from_dta(dta).items():
                rows[code] = (clean_label(name), int(mf.period))  # later years overwrite
        finally:
            dta.unlink()
    out = config.SILVER_DIR / "ref" / "multum_class.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(
        [
            {"multum_code": c, "multum_name": n, "label_year": y}
            for c, (n, y) in sorted(rows.items())
        ]
    )
    df.to_parquet(out, index=False)
    log.info("multum classes: %d codes -> %s", len(df), out)
    return out
