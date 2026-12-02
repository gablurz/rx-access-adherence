"""HTTP helpers: resumable downloads with checksums, and random access to remote zips.

`RemoteFile` lets `zipfile` read individual members of a multi-GB zip on a server via HTTP
range requests, so we never have to store the whole archive (CMS SPUF zips are ~2.5 GB each).
"""

from __future__ import annotations

import hashlib
import io
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "rx-access-adherence/0.1 (public-data research pipeline)"
CHUNK = 8 * 1024 * 1024
T = TypeVar("T")


def client(timeout: float = 120.0) -> httpx.Client:
    """Shared client settings: redirects on, generic user agent, long read timeout."""
    return httpx.Client(
        follow_redirects=True,
        timeout=httpx.Timeout(timeout, connect=30.0),
        headers={"User-Agent": USER_AGENT},
    )


def with_retries(fn: Callable[[], T], *, attempts: int = 5, what: str = "request") -> T:
    """Call `fn`, retrying transient HTTP/network errors with exponential backoff."""
    for i in range(attempts):
        try:
            return fn()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is not None and status < 500 and status != 429:
                raise
            if i == attempts - 1:
                raise
            wait = 2**i
            log.warning("%s failed (%s); retry %d/%d in %ss", what, exc, i + 1, attempts, wait)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def url_exists(url: str) -> bool:
    """True if the server answers 200 to a HEAD (or ranged GET) request."""
    with client(30) as c:
        try:
            r = c.head(url)
            if r.status_code == 405:
                r = c.get(url, headers={"Range": "bytes=0-0"})
            return r.status_code in (200, 206)
        except httpx.TransportError:
            return False


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def download(url: str, dest: Path, *, overwrite: bool = False) -> Path:
    """Download `url` to `dest`, resuming a partial `.part` file if one exists.

    The file is written to `<dest>.part` and renamed only when complete, so an
    interrupted run never leaves a truncated file that looks finished.
    """
    if dest.exists() and not overwrite:
        log.info("exists, skipping download: %s", dest.name)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    def _attempt() -> None:
        have = part.stat().st_size if part.exists() else 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        with client() as c, c.stream("GET", url, headers=headers) as r:
            if r.status_code == 416:  # already complete
                return
            r.raise_for_status()
            mode = "ab" if have and r.status_code == 206 else "wb"
            with part.open(mode) as f:
                for chunk in r.iter_bytes(CHUNK):
                    f.write(chunk)

    with_retries(_attempt, what=f"download {dest.name}")
    part.replace(dest)
    return dest


class RemoteFile(io.RawIOBase):
    """Read-only, seekable file object backed by HTTP range requests."""

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url
        self._c = client()

        def _head() -> httpx.Response:
            r = self._c.head(url)
            r.raise_for_status()
            return r

        head = with_retries(_head, attempts=8, what=f"HEAD {url}")
        self.size = int(head.headers["content-length"])
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self.size}[whence]
        self._pos = base + offset
        return self._pos

    def readinto(self, buffer: bytearray | memoryview) -> int:  # type: ignore[override]
        if self._pos >= self.size:
            return 0
        end = min(self._pos + len(buffer), self.size) - 1
        rng = f"bytes={self._pos}-{end}"

        def _get() -> bytes:
            # Stream the range and keep whatever arrives: CMS sometimes closes the connection
            # mid-response. A partial read is fine (the caller asks again from the new
            # position); only a read that returns nothing counts as a failure and is retried.
            got = bytearray()
            try:
                with self._c.stream("GET", self.url, headers={"Range": rng}) as r:
                    r.raise_for_status()
                    if r.status_code != 206:
                        raise httpx.TransportError("server ignored Range header")
                    for chunk in r.iter_bytes():  # yield as received; keeps partials
                        got += chunk
            except (httpx.RemoteProtocolError, httpx.ReadError, httpx.ReadTimeout):
                self._c.close()
                self._c = client()  # fresh connection for the next request
                if not got:
                    raise
                log.debug("range %s: kept %d partial bytes", rng, len(got))
            return bytes(got)

        data = with_retries(_get, attempts=8, what=f"range {rng}")
        n = len(data)
        buffer[:n] = data
        self._pos += n
        return n

    def close(self) -> None:
        self._c.close()
        super().close()


@contextmanager
def open_remote(url: str, buffer_size: int = CHUNK) -> Iterator[io.BufferedReader[RemoteFile]]:
    """Open a remote file for buffered random access (e.g. `zipfile.ZipFile(open_remote(u))`)."""
    raw = RemoteFile(url)
    buf = io.BufferedReader(raw, buffer_size)
    try:
        yield buf
    finally:
        buf.close()
