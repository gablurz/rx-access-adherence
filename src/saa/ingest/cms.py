"""CMS Part D public files: formulary SPUF (quarterly), Part D Prescribers, Part D Spending by Drug.

Download URLs are resolved at run time from the data.cms.gov DCAT catalog (`data.json`), so
new releases are picked up without code changes.

SPUF zips are about 2.5 GB each, mostly the pharmacy-network file. We read members straight out
of the remote zip with HTTP range requests, convert the formulary/cost/plan tables to Parquet,
and reduce the pharmacy network to per-plan and per-ZIP summaries. The raw network is never
stored.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from saa import config
from saa.ingest import http, manifest
from saa.ingest.convert import delimited_to_parquet, duck, extract_member, to_utf8

log = logging.getLogger(__name__)

CATALOG_URL = "https://data.cms.gov/data.json"

SPUF_TITLE = "Quarterly Prescription Drug Plan Formulary, Pharmacy Network, and Pricing Information"
PRESCRIBER_TITLES = {
    "prescriber_provider_drug": "Medicare Part D Prescribers - by Provider and Drug",
    "prescriber_geo_drug": "Medicare Part D Prescribers - by Geography and Drug",
    "prescriber_provider": "Medicare Part D Prescribers - by Provider",
}
SPENDING_TITLE = "Medicare Part D Spending by Drug"
PRESCRIBER_YEARS = (2019, 2020, 2021, 2022, 2023, 2024)

# SPUF member name (lower-case, before "PPUF") -> bronze table name.
SPUF_COMPONENTS = {
    "plan information": "plan_information",
    "basic drugs formulary file": "basic_drugs_formulary",
    "beneficiary cost file": "beneficiary_cost",
    "excluded drugs formulary file": "excluded_drugs",
    "geographic locator file": "geographic_locator",
    "indication based coverage formulary file": "indication_based_coverage",
    "insulin beneficiary cost file": "insulin_beneficiary_cost",
    "partial gap coverage file": "partial_gap_coverage",
    "pricing file": "pricing",
    "pharmacy networks file": "pharmacy_networks",
}
_QTAG = re.compile(r"PPUF_(\d{4})Q([1-4])", re.I)


# --------------------------------------------------------------------------- catalog
@dataclass(frozen=True)
class Release:
    title: str
    period: str  # catalog period string, e.g. "2024-12-01"
    url: str
    modified: str


def load_catalog(refresh: bool = False) -> dict[str, Any]:
    """Fetch data.cms.gov's catalog once per day (cached in raw/cms/)."""
    path = config.RAW_DIR / "cms" / f"catalog_{date.today():%Y%m%d}.json"
    if refresh or not path.exists():
        http.download(CATALOG_URL, path, overwrite=True)
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def releases(catalog: dict[str, Any], title: str) -> list[Release]:
    """All releases of a dataset title, oldest first. Each period is its own catalog entry."""
    out: list[Release] = []
    for ds in catalog.get("dataset", []):
        base, _, period = str(ds.get("title", "")).partition(" : ")
        if base != title:
            continue
        urls = [d["downloadURL"] for d in ds.get("distribution", []) if d.get("downloadURL")]
        if urls:
            out.append(Release(base, period, urls[0], str(ds.get("modified", ""))))
    return sorted(out, key=lambda r: r.period)


def quarter_from_period(period: str) -> str:
    """'2026-09-01' -> '2026Q3' (catalog date of a SPUF release)."""
    y, m = int(period[:4]), int(period[5:7])
    return f"{y}Q{(m - 1) // 3 + 1}"


# --------------------------------------------------------------------------- SPUF
def spuf_component(member: str) -> tuple[str, str] | None:
    """Map a SPUF zip member to (component, quarter tag); None for docs/samples/folders."""
    name = Path(member).name
    m = _QTAG.search(name)
    if not m or not name.lower().endswith(".zip"):
        return None
    label = re.sub(r"\s+", " ", name[: m.start()]).strip().lower()
    comp = SPUF_COMPONENTS.get(label)
    return (comp, f"{m.group(1)}Q{m.group(2)}") if comp else None


def _spuf_out(component: str, quarter: str) -> Path:
    return config.BRONZE_DIR / "cms" / "spuf" / component / f"{quarter}.parquet"


def _extract_txt(outer: zipfile.ZipFile, member: str, work: Path) -> list[Path]:
    """Copy one inner zip out of the (remote) outer zip, then extract its .txt files."""
    inner_zip = extract_member(outer, member, work)
    with zipfile.ZipFile(inner_zip) as iz:
        txts = [extract_member(iz, n, work) for n in iz.namelist() if n.lower().endswith(".txt")]
    inner_zip.unlink()
    return txts


_NETWORK_COLS = [
    "CONTRACT_ID", "PLAN_ID", "SEGMENT_ID", "PHARMACY_NUMBER", "PHARMACY_ZIPCODE",
    "PREFERRED_STATUS_RETAIL", "PREFERRED_STATUS_MAIL", "PHARMACY_RETAIL", "PHARMACY_MAIL",
    "IN_AREA_FLAG",
]  # fmt: skip


def summarize_network(txts: list[Path], quarter: str) -> dict[str, tuple[Path, int]]:
    """Reduce the pharmacy-network file to per-plan and per-ZIP summaries."""
    try:
        return _summarize_network_retrying(txts, quarter)
    except duckdb.InvalidInputException:
        log.warning("network %s: not valid UTF-8, transcoding", quarter)
        return _summarize_network_retrying([to_utf8(t) for t in txts], quarter)


def _summarize_network_retrying(txts: list[Path], quarter: str) -> dict[str, tuple[Path, int]]:
    """DuckDB 2.0.1 occasionally hits an internal assertion on these ~24 GB aggregations; the
    same input succeeds on a rerun, so retry once on a fresh connection with fewer threads."""
    try:
        return _summarize_network(txts, quarter)
    except duckdb.InternalException as exc:
        log.warning("network %s: DuckDB internal error (%s); retrying", quarter, exc)
        return _summarize_network(txts, quarter, threads=4)


def _summarize_network(
    txts: list[Path], quarter: str, *, threads: int | None = None
) -> dict[str, tuple[Path, int]]:
    files = ", ".join(f"'{t.resolve().as_posix()}'" for t in txts)
    con = duck()
    con.execute(f"SET temp_directory='{(txts[0].parent / 'duck').as_posix()}'")
    con.execute("SET preserve_insertion_order = false")
    if threads:
        con.execute(f"SET threads = {threads}")
    con.execute(
        f"""CREATE VIEW net AS SELECT * FROM read_csv([{files}], delim='|', header=true,
            all_varchar=true, union_by_name=true)"""
    )
    have = {r[0].upper() for r in con.execute("DESCRIBE net").fetchall()}
    sel = ", ".join(c if c in have else f"NULL AS {c}" for c in _NETWORK_COLS)
    con.execute(f"CREATE VIEW n AS SELECT {sel} FROM net")
    out: dict[str, tuple[Path, int]] = {}
    queries = {
        "pharmacy_network_plan": """
            SELECT CONTRACT_ID, PLAN_ID, SEGMENT_ID,
              count(DISTINCT PHARMACY_NUMBER) AS n_pharmacies,
              count(DISTINCT CASE WHEN PHARMACY_RETAIL='Y' THEN PHARMACY_NUMBER END) AS n_retail,
              count(DISTINCT CASE WHEN PHARMACY_MAIL='Y' THEN PHARMACY_NUMBER END) AS n_mail,
              count(DISTINCT CASE WHEN PREFERRED_STATUS_RETAIL='Y' THEN PHARMACY_NUMBER END)
                AS n_preferred_retail,
              count(DISTINCT CASE WHEN PREFERRED_STATUS_MAIL='Y' THEN PHARMACY_NUMBER END)
                AS n_preferred_mail,
              count(DISTINCT CASE WHEN IN_AREA_FLAG='1' THEN PHARMACY_NUMBER END) AS n_in_area,
              count(DISTINCT PHARMACY_ZIPCODE) AS n_zipcodes
            FROM n GROUP BY ALL""",
        "pharmacy_supply_zip": """
            SELECT PHARMACY_ZIPCODE,
              count(DISTINCT PHARMACY_NUMBER) AS n_pharmacies,
              count(DISTINCT CASE WHEN PHARMACY_RETAIL='Y' THEN PHARMACY_NUMBER END) AS n_retail,
              count(DISTINCT CONTRACT_ID || '-' || PLAN_ID || '-' || SEGMENT_ID) AS n_plan_networks
            FROM n GROUP BY ALL""",
    }
    for name, q in queries.items():
        dest = _spuf_out(name, quarter)
        dest.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"COPY ({q}) TO '{dest.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
        rows = con.execute(f"SELECT count(*) FROM '{dest.as_posix()}'").fetchone()
        out[name] = (dest, int(rows[0]) if rows else 0)
    con.close()
    return out


def ingest_spuf_release(rel: Release, *, components: set[str], force: bool = False) -> None:
    q_cat = quarter_from_period(rel.period)
    todo = {c for c in components if force or not manifest.already_done("cms_spuf", c, q_cat)}
    if not todo:
        log.info("SPUF %s: all components done", q_cat)
        return
    log.info("SPUF %s: %s", q_cat, sorted(todo))
    with http.open_remote(rel.url) as fh, zipfile.ZipFile(fh) as outer:
        groups: dict[str, list[str]] = {}
        quarter = q_cat
        for m in outer.namelist():
            parsed = spuf_component(m)
            if parsed and parsed[0] in todo:
                groups.setdefault(parsed[0], []).append(m)
                quarter = parsed[1]
        if quarter != q_cat:
            log.warning("catalog period %s but files tagged %s; using %s", q_cat, quarter, quarter)
        for comp, members in sorted(groups.items()):
            with tempfile.TemporaryDirectory(dir=config.RAW_DIR) as tmp:
                work = Path(tmp)
                txts = [t for m in sorted(members) for t in _extract_txt(outer, m, work)]
                if comp == "pharmacy_networks":
                    results = summarize_network(txts, quarter)
                else:
                    dest = _spuf_out(comp, quarter)
                    rows = delimited_to_parquet(txts, dest, delim="|")
                    results = {comp: (dest, rows)}
            for name, (dest, rows) in results.items():
                manifest.append(
                    manifest.Record(
                        source="cms_spuf",
                        dataset=name,
                        period=quarter,
                        url=rel.url,
                        output=manifest.rel(dest),
                        rows=rows,
                        note=f"members: {'; '.join(Path(m).name for m in members)}",
                    )
                )
            # Network summaries are recorded under their own names; mark the source too.
            if comp == "pharmacy_networks":
                manifest.append(
                    manifest.Record("cms_spuf", comp, quarter, rel.url,
                                    manifest.rel(results["pharmacy_network_plan"][0]),
                                    note="summarized; raw network not stored")
                )  # fmt: skip
            log.info("SPUF %s %s done", quarter, comp)


def ingest_spuf(
    *,
    quarters: set[str] | None = None,
    components: set[str] | None = None,
    force: bool = False,
) -> None:
    cat = load_catalog()
    comps = components or set(SPUF_COMPONENTS.values())
    for rel in releases(cat, SPUF_TITLE):
        if quarters and quarter_from_period(rel.period) not in quarters:
            continue
        ingest_spuf_release(rel, components=comps, force=force)


# --------------------------------------------------------------------------- CSV datasets
def _csv_to_bronze(url: str, dataset: str, period: str, *, prune_raw: bool, force: bool) -> None:
    if not force and manifest.already_done("cms", dataset, period):
        log.info("%s %s: done", dataset, period)
        return
    raw = config.RAW_DIR / "cms" / dataset / Path(url).name
    http.download(url, raw)
    size, digest = raw.stat().st_size, http.sha256_file(raw)
    dest = config.BRONZE_DIR / "cms" / dataset / f"{period}.parquet"
    rows = delimited_to_parquet(raw, dest)
    manifest.append(
        manifest.Record("cms", dataset, period, url, manifest.rel(dest), size, digest, rows)
    )
    log.info("%s %s -> %s (%d rows)", dataset, period, dest.name, rows)
    if prune_raw:
        raw.unlink()


def ingest_prescribers(
    years: tuple[int, ...] = PRESCRIBER_YEARS,
    *,
    datasets: tuple[str, ...] = tuple(PRESCRIBER_TITLES),
    prune_raw: bool = True,
    force: bool = False,
) -> None:
    cat = load_catalog()
    for ds in datasets:
        by_year = {int(r.period[:4]): r for r in releases(cat, PRESCRIBER_TITLES[ds])}
        for y in years:
            if y not in by_year:
                log.warning("%s: no release for %d in catalog", ds, y)
                continue
            _csv_to_bronze(by_year[y].url, ds, str(y), prune_raw=prune_raw, force=force)


def ingest_spending(*, force: bool = False) -> None:
    rels = releases(load_catalog(), SPENDING_TITLE)
    if not rels:
        raise RuntimeError(f"{SPENDING_TITLE!r} not found in catalog")
    latest = rels[-1]
    _csv_to_bronze(latest.url, "spending_by_drug", latest.period[:4], prune_raw=False, force=force)


def clear_tmp() -> None:
    """Remove leftovers from interrupted SPUF runs."""
    for p in config.RAW_DIR.glob("tmp*"):
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
