"""Command-line entry point (`uv run saa ...`). Commands are added phase by phase."""

from __future__ import annotations

import typer

from saa import __version__
from saa.config import layer_dirs

app = typer.Typer(help="rx-access-adherence pipeline", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


@app.command()
def init_dirs() -> None:
    """Create the local data/ medallion folders (they are gitignored)."""
    for d in layer_dirs():
        d.mkdir(parents=True, exist_ok=True)
        typer.echo(f"ok  {d}")


PIPELINE_STAGES: tuple[str, ...] = (
    "ingest",
    "transform",
    "features",
    "models",
    "report",
)


@app.command(name="all")
def run_all() -> None:
    """Run every pipeline stage in order. Stages are filled in phase by phase."""
    init_dirs()
    for stage in PIPELINE_STAGES:
        typer.echo(f"--  {stage}: not implemented yet (see docs/PLAN.md section 7)")


if __name__ == "__main__":
    app()
