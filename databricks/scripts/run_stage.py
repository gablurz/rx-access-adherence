"""Run one `saa` CLI stage inside a Databricks job task.

    run_stage.py --setup <bundle_root> init-dirs   # first task: copy the bundle to local disk
    run_stage.py transform all                     # later tasks: any `saa` CLI arguments

The bundle's workspace files are copied once to SAA_REPO_COPY on the job cluster's local disk,
so the pipeline can write docs/ and powerbi/data/ as it does on a laptop, and `saa.config`
resolves REPO_ROOT to that copy. Tasks share the job cluster, so later tasks reuse the copy.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

COPY = Path(os.environ.get("SAA_REPO_COPY", "/local_disk0/saa-repo"))
SKIP = shutil.ignore_patterns("__pycache__", ".databricks", "data", ".venv")


def setup(bundle_root: Path) -> None:
    if not (bundle_root / "src" / "saa").is_dir():
        raise SystemExit(f"{bundle_root} does not look like the synced bundle root")
    if COPY.exists():
        shutil.rmtree(COPY)
    shutil.copytree(bundle_root, COPY, ignore=SKIP)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--setup"]:
        setup(Path(argv[1]))
        argv = argv[2:]
    if not (COPY / "src" / "saa").is_dir():
        raise SystemExit(f"no repo copy at {COPY}; the setup task must run first")
    sys.path.insert(0, str(COPY / "src"))
    from saa.cli import app  # noqa: PLC0415  (import after sys.path is set)

    print(f"saa {' '.join(argv)}  (repo {COPY}, data {os.environ.get('SAA_DATA_DIR')})")
    app(argv, standalone_mode=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
