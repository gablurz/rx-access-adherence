"""Raw → bronze conversion helpers (DuckDB for delimited text, pyreadstat for Stata)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pyreadstat


def duck() -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB connection with the progress bar off (keeps logs readable)."""
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    return con


def _sql_path(p: Path) -> str:
    return p.resolve().as_posix().replace("'", "''")


def to_utf8(path: Path, source_encoding: str = "cp1252") -> Path:
    """Re-encode a text file to UTF-8 next to the original (undecodable bytes are replaced)."""
    out = path.with_name(path.stem + ".utf8" + path.suffix)
    with (
        path.open("r", encoding=source_encoding, errors="replace", newline="") as src,
        out.open("w", encoding="utf-8", newline="") as dst,
    ):
        while block := src.read(8 * 1024 * 1024):
            dst.write(block)
    return out


def _copy_csv(files: list[Path], tmp: Path, delim: str, null_padding: bool) -> int:
    file_list = ", ".join(f"'{_sql_path(f)}'" for f in files)
    con = duck()
    try:
        con.execute(
            f"""
            COPY (
              SELECT * FROM read_csv([{file_list}], delim='{delim}', header=true,
                                     all_varchar=true, quote='"',
                                     union_by_name=true, ignore_errors=false,
                                     null_padding={str(null_padding).lower()})
            ) TO '{_sql_path(tmp)}' (FORMAT parquet, COMPRESSION zstd)
            """
        )
        n = con.execute(f"SELECT count(*) FROM read_parquet('{_sql_path(tmp)}')").fetchone()
    finally:
        con.close()
    return int(n[0]) if n else 0


def delimited_to_parquet(
    src: Path | list[Path], dest: Path, *, delim: str = ",", null_padding: bool = False
) -> int:
    """Convert CSV/pipe files to one Parquet file. All columns are kept as VARCHAR.

    Bronze keeps values exactly as published (leading zeros in NDCs, FIPS and formulary IDs
    survive); typing happens in silver. Files are read as UTF-8; if that fails (some CMS
    files are Windows-1252), they are transcoded to UTF-8 first. `null_padding` tolerates
    ragged rows (HRSA files have rows with missing trailing fields).
    """
    files = src if isinstance(src, list) else [src]
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        rows = _copy_csv(files, tmp, delim, null_padding)
    except duckdb.InvalidInputException:
        converted = [to_utf8(f) for f in files]
        try:
            rows = _copy_csv(converted, tmp, delim, null_padding)
        finally:
            for c in converted:
                c.unlink(missing_ok=True)
    tmp.replace(dest)
    return rows


def stata_to_parquet(dta: Path, dest: Path, *, chunksize: int = 100_000) -> tuple[int, list[str]]:
    """Convert a Stata file to Parquet in chunks. Returns (rows, column names)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    writer: pq.ParquetWriter | None = None
    rows = 0
    cols: list[str] = []
    try:
        for df, _meta in pyreadstat.read_file_in_chunks(
            pyreadstat.read_dta, str(dta), chunksize=chunksize, apply_value_formats=False
        ):
            df.columns = [c.upper() for c in df.columns]
            cols = list(df.columns)
            table = pa.Table.from_pandas(df, preserve_index=False)
            if writer is None:
                writer = pq.ParquetWriter(tmp, table.schema, compression="zstd")
            else:
                table = table.cast(writer.schema)
            writer.write_table(table)
            rows += len(df)
    finally:
        if writer is not None:
            writer.close()
    tmp.replace(dest)
    return rows, cols


def extract_member(zf: zipfile.ZipFile, member: str, dest_dir: Path) -> Path:
    """Extract one member to `dest_dir` (flattening any folder prefix) and return its path."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / Path(member).name
    with zf.open(member) as src, out.open("wb") as dst:
        while block := src.read(8 * 1024 * 1024):
            dst.write(block)
    return out
