from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from saa.ingest import http

from .conftest import RangeHandler


def test_download_and_resume(http_dir: tuple[str, Path], tmp_path: Path) -> None:
    base, www = http_dir
    payload = bytes(range(256)) * 4000  # ~1 MB
    (www / "f.bin").write_bytes(payload)
    dest = tmp_path / "out" / "f.bin"
    # Simulate an interrupted earlier run: first 100 kB already on disk.
    dest.parent.mkdir()
    dest.with_name("f.bin.part").write_bytes(payload[:100_000])

    http.download(f"{base}/f.bin", dest)

    assert dest.read_bytes() == payload
    assert not dest.with_name("f.bin.part").exists()
    assert http.sha256_file(dest) == http.sha256_file(www / "f.bin")


def test_download_skips_existing(http_dir: tuple[str, Path], tmp_path: Path) -> None:
    base, www = http_dir
    (www / "f.txt").write_text("new")
    dest = tmp_path / "f.txt"
    dest.write_text("old")
    http.download(f"{base}/f.txt", dest)
    assert dest.read_text() == "old"


def test_remote_zip_member(http_dir: tuple[str, Path]) -> None:
    """zipfile can read one member of a server-side zip through HTTP range requests."""
    base, www = http_dir
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.txt", "x" * 2_000_000)
        z.writestr("small.txt", "hello")
    (www / "a.zip").write_bytes(buf.getvalue())

    with http.open_remote(f"{base}/a.zip", buffer_size=4096) as fh, zipfile.ZipFile(fh) as z:
        assert sorted(z.namelist()) == ["big.txt", "small.txt"]
        assert z.read("small.txt") == b"hello"


def test_url_exists(http_dir: tuple[str, Path]) -> None:
    base, www = http_dir
    (www / "here.txt").write_text("x")
    assert http.url_exists(f"{base}/here.txt")
    assert not http.url_exists(f"{base}/missing.txt")


def test_remote_zip_survives_truncated_responses(
    http_dir: tuple[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Server closes each ranged response after 64 kB; reads still complete correctly."""
    base, www = http_dir
    payload = bytes(range(256)) * 8000  # ~2 MB, stored uncompressed
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("big.bin", payload)
    (www / "t.zip").write_bytes(buf.getvalue())
    monkeypatch.setattr(RangeHandler, "truncate_at", 64 * 1024)

    with http.open_remote(f"{base}/t.zip", buffer_size=1024 * 1024) as fh, zipfile.ZipFile(fh) as z:
        assert z.read("big.bin") == payload
