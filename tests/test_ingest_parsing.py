from __future__ import annotations

import struct
import zipfile
import zlib
from pathlib import Path

import duckdb
import inflate64
import pytest

from saa.ingest import cms, enrollment, manifest, meps, meps_checks
from saa.ingest.convert import delimited_to_parquet, extract_member


@pytest.mark.parametrize(
    ("member", "expected"),
    [
        ("basic drugs formulary file  PPUF_2026Q3.zip", ("basic_drugs_formulary", "2026Q3")),
        (
            "to send/basic drugs formulary file  PPUF_2019Q1.zip",
            ("basic_drugs_formulary", "2019Q1"),
        ),
        ("pharmacy networks file  PPUF_2026Q3 part 4.zip", ("pharmacy_networks", "2026Q3")),
        ("pricing file PPUF_2019Q1.zip", ("pricing", "2019Q1")),
        ("plan information  PPUF_2026Q3.zip", ("plan_information", "2026Q3")),
        ("sample files PPUF_2026Q3.zip", None),
        ("to send/readme.txt", None),
        ("to send/", None),
    ],
)
def test_spuf_component(member: str, expected: tuple[str, str] | None) -> None:
    assert cms.spuf_component(member) == expected


@pytest.mark.parametrize(
    ("period", "quarter"),
    [("2019-03-31", "2019Q1"), ("2026-06-01", "2026Q2"), ("2026-09-01", "2026Q3")],
)
def test_quarter_from_period(period: str, quarter: str) -> None:
    assert cms.quarter_from_period(period) == quarter


def test_releases_from_catalog() -> None:
    cat = {
        "dataset": [
            {"title": f"{cms.SPUF_TITLE} : 2020-06-30",
             "distribution": [{"downloadURL": "https://x/b.zip"}]},
            {"title": f"{cms.SPUF_TITLE} : 2020-03-31",
             "distribution": [{"format": "API"}, {"downloadURL": "https://x/a.zip"}]},
            {"title": "Something else : 2020-03-31",
             "distribution": [{"downloadURL": "https://x/c.zip"}]},
        ]
    }  # fmt: skip
    rels = cms.releases(cat, cms.SPUF_TITLE)
    assert [r.url for r in rels] == ["https://x/a.zip", "https://x/b.zip"]


def test_enrollment_month_and_url() -> None:
    assert enrollment.month_for_quarter("2024Q3") == (2024, 8)
    assert enrollment.url_for(2025, 2).endswith("monthly-enrollment-cpsc-february-2025.zip")


def test_meps_catalog() -> None:
    files = meps.catalog()
    assert len(files) == 6 * 4 + 5 + 1
    pmed23 = next(f for f in files if f.kind == "pmed" and f.period == "2023")
    assert pmed23.puf == "HC-248A"
    assert pmed23.url.endswith("/pufs/h248a/h248adta.zip")
    clnk19 = next(f for f in files if f.kind == "clnk" and f.period == "2019")
    assert clnk19.url.endswith("/pufs/h213i/h213if1dta.zip")
    assert next(f for f in files if f.kind == "pooled").url.endswith("/h036/h36u24dta.zip")


def test_meps_expected_vars_substitute_year() -> None:
    mf = meps.MepsFile("HC-248A", "pmed", "2023", "h248a", "h248a", "23")
    exp = meps_checks.expected(mf)
    assert "RXSF23X" in exp and "PERWT23F" in exp
    assert not any("{yy}" in v for v in exp)


def test_csv_keeps_leading_zeros_and_handles_cp1252(tmp_path: Path) -> None:
    src = tmp_path / "f.txt"
    # 0xE9 is "é" in Windows-1252 and invalid as UTF-8.
    src.write_bytes(b"NDC|NAME\n00002143380|caf\xe9\n")
    out = tmp_path / "f.parquet"
    assert delimited_to_parquet(src, out, delim="|") == 1
    q = f"select NDC, NAME from read_parquet('{out.as_posix()}')"
    ndc, name = duckdb.connect().execute(q).fetchall()[0]
    assert ndc == "00002143380"
    assert name == "café"


def test_csv_null_padding(tmp_path: Path) -> None:
    src = tmp_path / "ragged.csv"
    src.write_text("a,b,c\n1,2,3\n4,5\n")
    out = tmp_path / "r.parquet"
    assert delimited_to_parquet(src, out, null_padding=True) == 2


def test_manifest_roundtrip(data_dir: Path) -> None:
    out = data_dir / "bronze" / "x" / "2024.parquet"
    out.parent.mkdir(parents=True)
    out.write_bytes(b"")
    manifest.append(manifest.Record("cms", "x", "2024", "https://e/x.csv", manifest.rel(out),
                                    rows=10))  # fmt: skip
    assert manifest.already_done("cms", "x", "2024")
    assert not manifest.already_done("cms", "x", "2023")
    doc = manifest.write_data_sources()
    text = doc.read_text(encoding="utf-8")
    assert "| cms | x | 2024 | 1 | 10 |" in text


def _deflate64_zip(name: str, data: bytes) -> bytes:
    """Hand-build a one-member zip whose member uses Deflate64 (method 9)."""
    d = inflate64.Deflater()
    comp = d.deflate(data) + d.flush()
    crc, fn = zlib.crc32(data), name.encode()
    sig_local, sig_central, sig_end = b"PK\x03\x04", b"PK\x01\x02", b"PK\x05\x06"
    local = struct.pack(
        "<4s5H3L2H", sig_local, 21, 0, 9, 0, 0, crc, len(comp), len(data), len(fn), 0
    )
    central = struct.pack(
        "<4s6H3L5H2L", sig_central, 21, 21, 0, 9, 0, 0, crc, len(comp), len(data), len(fn),
        0, 0, 0, 0, 0, 0,
    )  # fmt: skip
    body = local + fn + comp
    central += fn
    eocd = struct.pack("<4s4H2LH", sig_end, 0, 0, 1, 1, len(central), len(body), 0)
    return body + central + eocd


def test_extract_member_deflate64(tmp_path: Path) -> None:
    payload = b"CONTRACT_ID|PLAN_ID\n" + b"H0028|007\n" * 50_000
    zpath = tmp_path / "d64.zip"
    zpath.write_bytes(_deflate64_zip("net.txt", payload))
    with zipfile.ZipFile(zpath) as zf:
        assert zf.getinfo("net.txt").compress_type == 9
        out = extract_member(zf, "net.txt", tmp_path / "out")
    assert out.read_bytes() == payload


def test_extract_member_regular(tmp_path: Path) -> None:
    zpath = tmp_path / "r.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("dir/a.txt", "hello")
    with zipfile.ZipFile(zpath) as zf:
        out = extract_member(zf, "dir/a.txt", tmp_path / "out")
    assert out.name == "a.txt" and out.read_text() == "hello"


def test_network_summary_retries_duckdb_internal_error(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "net.txt"
    src.write_text(
        "CONTRACT_ID|PLAN_ID|SEGMENT_ID|PHARMACY_NUMBER|PHARMACY_ZIPCODE|PHARMACY_RETAIL\n"
        "H1|001|0|P1|10001|Y\nH1|001|0|P2|10001|N\nH2|002|0|P1|10001|Y\n"
    )
    real, calls = cms._summarize_network, []

    def flaky(txts: list[Path], quarter: str, *, threads: int | None = None) -> object:
        calls.append(threads)
        if len(calls) == 1:
            raise duckdb.InternalException("optional pointer not set")
        return real(txts, quarter, threads=threads)

    monkeypatch.setattr(cms, "_summarize_network", flaky)
    out = cms.summarize_network([src], "2023Q4")
    assert calls == [None, 4]
    assert out["pharmacy_network_plan"][1] == 2
    assert out["pharmacy_supply_zip"][1] == 1
