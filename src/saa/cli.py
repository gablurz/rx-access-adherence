"""Command-line entry point (`uv run saa ...`). Commands are added phase by phase."""

from __future__ import annotations

import logging
from typing import Annotated

import typer

from saa import __version__, config
from saa.config import layer_dirs

app = typer.Typer(help="rx-access-adherence pipeline", no_args_is_help=True)
ingest_app = typer.Typer(help="Phase 1: download public data and convert it to bronze Parquet.")
app.add_typer(ingest_app, name="ingest")


@app.callback()
def _main(verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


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


# --------------------------------------------------------------------------- ingest
@ingest_app.command("meps")
def ingest_meps(force: bool = False) -> None:
    """MEPS FYC, Prescribed Medicines, Conditions, condition links, panels, pooled variance."""
    from saa.ingest import meps

    meps.ingest(force=force)


@ingest_app.command("spuf")
def ingest_spuf(
    quarter: Annotated[list[str] | None, typer.Option(help="e.g. 2024Q1; repeatable")] = None,
    no_network: Annotated[bool, typer.Option(help="Skip pharmacy networks (slow)")] = False,
    force: bool = False,
) -> None:
    """Part D formulary SPUF, every quarter (or the ones given)."""
    from saa.ingest import cms

    comps = set(cms.SPUF_COMPONENTS.values())
    if no_network:
        comps.discard("pharmacy_networks")
    cms.ingest_spuf(quarters=set(quarter) if quarter else None, components=comps, force=force)


@ingest_app.command("prescribers")
def ingest_prescribers(keep_raw: bool = False, force: bool = False) -> None:
    """Part D Prescribers (provider × drug, geography × drug, provider), 2019-2024."""
    from saa.ingest import cms

    cms.ingest_prescribers(prune_raw=not keep_raw, force=force)
    cms.ingest_spending(force=force)


@ingest_app.command("enrollment")
def ingest_enrollment(force: bool = False) -> None:
    """CMS monthly plan enrollment (CPSC), mid-month of every SPUF quarter."""
    from saa.ingest import cms, enrollment

    quarters = [cms.quarter_from_period(r.period) for r in cms.releases(cms.load_catalog(),
                                                                       cms.SPUF_TITLE)]  # fmt: skip
    missing = enrollment.ingest(quarters, force=force)
    if missing:
        typer.echo(f"no CPSC file for: {', '.join(missing)} (unweighted metrics only)")


@ingest_app.command("area")
def ingest_area(force: bool = False) -> None:
    """CDC/ATSDR SVI (county) and HRSA primary-care HPSA."""
    from saa.ingest import area

    area.ingest(force=force)


@ingest_app.command("check")
def ingest_check() -> None:
    """Check MEPS variables across years -> docs/meps_variable_check.md."""
    from saa.ingest import meps_checks

    typer.echo(meps_checks.write_report())


@ingest_app.command("docs")
def ingest_docs() -> None:
    """Regenerate docs/DATA_SOURCES.md from the download manifest."""
    from saa.ingest import manifest

    typer.echo(manifest.write_data_sources())


@ingest_app.command("all")
def ingest_all(no_network: bool = False) -> None:
    """Every Phase 1 source, then the variable check and DATA_SOURCES doc."""
    ingest_meps()
    ingest_area()
    ingest_prescribers()
    ingest_enrollment()
    ingest_spuf(no_network=no_network)
    ingest_check()
    ingest_docs()


# --------------------------------------------------------------------------- pipeline
PIPELINE_STAGES: tuple[str, ...] = ("transform", "features", "models", "report")


@app.command(name="all")
def run_all() -> None:
    """Run every pipeline stage in order. Stages are filled in phase by phase."""
    init_dirs()
    typer.echo(f"data dir: {config.DATA_DIR}")
    ingest_all()
    for stage in PIPELINE_STAGES:
        typer.echo(f"--  {stage}: not implemented yet (see docs/PLAN.md section 7)")


if __name__ == "__main__":
    app()
