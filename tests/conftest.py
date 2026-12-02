from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from saa import config


class RangeHandler(SimpleHTTPRequestHandler):
    """Static file handler with single-range support (enough for resume + remote zip).

    Set `truncate_at` to make ranged responses stop early, like a server dropping the
    connection mid-response.
    """

    truncate_at: int | None = None

    def log_message(self, *args: object) -> None:  # silence test output
        pass

    def send_head(self):  # type: ignore[no-untyped-def]
        rng = self.headers.get("Range")
        path = Path(self.translate_path(self.path))
        if not rng or not path.is_file():
            return super().send_head()
        size = path.stat().st_size
        m = re.match(r"bytes=(\d+)-(\d*)", rng)
        assert m
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else size - 1
        if start >= size:
            self.send_response(416)
            self.end_headers()
            return None
        f = path.open("rb")
        f.seek(start)
        self._remaining = end - start + 1
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(self._remaining))
        self.end_headers()
        return f

    def copyfile(self, source, outputfile):  # type: ignore[no-untyped-def]
        remaining = getattr(self, "_remaining", None)
        if remaining is None:
            return super().copyfile(source, outputfile)
        if self.truncate_at is not None and remaining > self.truncate_at:
            outputfile.write(source.read(self.truncate_at))
            self.close_connection = True
            return None
        outputfile.write(source.read(remaining))
        return None


@pytest.fixture
def http_dir(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    """Serve tmp_path/www over HTTP on a random port; yields (base_url, directory)."""
    www = tmp_path / "www"
    www.mkdir()
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(RangeHandler, directory=str(www)))
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", www
    finally:
        server.shutdown()


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point every config path at a throwaway data dir."""
    d = tmp_path / "data"
    monkeypatch.setattr(config, "DATA_DIR", d)
    monkeypatch.setattr(config, "RAW_DIR", d / "raw")
    monkeypatch.setattr(config, "BRONZE_DIR", d / "bronze")
    monkeypatch.setattr(config, "SILVER_DIR", d / "silver")
    monkeypatch.setattr(config, "GOLD_DIR", d / "gold")
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    (tmp_path / "docs").mkdir()
    return d
