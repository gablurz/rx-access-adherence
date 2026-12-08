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
transform_app = typer.Typer(help="Phase 2: drug reference, silver and gold tables, DQ tests.")
app.add_typer(transform_app, name="transform")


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


# --------------------------------------------------------------------------- transform
@transform_app.command("reference")
def transform_reference(
    offline: Annotated[bool, typer.Option(help="Use only cached RxNav answers")] = False,
) -> None:
    """Drug reference tables (NDC/RxCUI/name -> ingredient -> ATC) via cached RxNav calls."""
    from saa.reference import build

    for name, n in build.build(offline=offline).items():
        typer.echo(f"ok  ref/{name}: {n:,} rows")


@transform_app.command("multum")
def transform_multum() -> None:
    """Multum class code -> name table, from MEPS Stata value labels."""
    from saa.reference import multum

    typer.echo(multum.build())


@transform_app.command("run")
def transform_run(
    select: Annotated[list[str] | None, typer.Option(help="Model name; repeatable")] = None,
    start: Annotated[str | None, typer.Option(help="Resume from this model")] = None,
) -> None:
    """Build silver and gold tables from sql/silver and sql/gold."""
    from saa.transform import runner

    for name, n in runner.run(select, start=start).items():
        typer.echo(f"ok  {name}: {n:,} rows")


@transform_app.command("test")
def transform_test() -> None:
    """Run the SQL data-quality tests in sql/tests (fails if any test fails)."""
    from saa.transform import runner

    results = runner.run_tests()
    for r in results:
        extra = f"  ({r.failures} rows, e.g. {r.sample[0]})" if r.failures else ""
        typer.echo(f"{r.status:4s}  {r.name}{extra}")
    if any(r.status == "fail" for r in results):
        raise typer.Exit(1)


@transform_app.command("report")
def transform_report() -> None:
    """Write docs/MAPPING_COVERAGE.md (aggregate coverage, chronic-flag review, table sizes)."""
    from saa.transform import coverage

    typer.echo(coverage.write_report())


@transform_app.command("all")
def transform_all(offline: bool = False) -> None:
    """Reference tables, Multum labels, all models, then the data-quality tests."""
    transform_reference(offline=offline)
    transform_multum()
    transform_run()
    transform_test()
    transform_report()


# --------------------------------------------------------------------------- pipeline
models_app = typer.Typer(help="Phase 3: person-level models, survival, cross-class comparison.")
app.add_typer(models_app, name="models")


@models_app.command("run")
def models_run(
    label: Annotated[list[str] | None, typer.Option("--label", "-l", help="L1, L2, L3")] = None,
    n_boot: int = 200,
) -> None:
    """Train and evaluate the models; write gated aggregates and docs/MODEL_RESULTS.md."""
    from saa.models import report

    res = report.run(label or report.LABELS, n_boot=n_boot)
    cols = ["label", "model", "split", "n", "auroc", "auprc", "cal_slope", "lift_top10"]
    typer.echo(res["metrics"][cols].round(3).to_string(index=False))
    typer.echo(f"wrote {report.REPORT}")


@models_app.command("check-exports")
def models_check_exports() -> None:
    """Re-check every exported CSV against the small-cell / no-identifier rule."""
    from saa import governance

    bad = governance.check_exports()
    for f, probs in bad.items():
        typer.echo(f"FAIL {f}: {'; '.join(probs)}")
    if bad:
        raise typer.Exit(1)
    typer.echo("all exports pass")


classes_app = typer.Typer(help="Phase 3b: drug-class profiles, correlations, archetypes.")
app.add_typer(classes_app, name="classes")


@classes_app.command("run")
def classes_run() -> None:
    """Build class profiles and class-level analyses; write docs/CLASS_PROFILES.md."""
    from saa.classes import report

    res = report.run()
    cols = ["hypothesis", "variant", "estimate", "ci_lo", "ci_hi", "verdict"]
    typer.echo(res["hyp"][cols].round(3).to_string(index=False))
    typer.echo(f"wrote {report.REPORT}")


causal_app = typer.Typer(help="Phase 4: causal estimates (affordability DML, PA access panel).")
app.add_typer(causal_app, name="causal")


@causal_app.command("run")
def causal_run() -> None:
    """Estimate OOP and PA effects with sensitivity checks; write docs/CAUSAL_RESULTS.md."""
    from saa.causal import report

    res = report.run()
    s = res["summary"].iloc[0]
    typer.echo(f"OOP: {s['pp_per_10']:+.2f} persistence points per +$10 "
               f"({s['pp_ci_lo']:+.2f} to {s['pp_ci_hi']:+.2f})")  # fmt: skip
    tw = res["twfe"].query("variant == 'primary' and term == 'pa_share'")
    typer.echo(tw[["outcome", "pct_per_10pp_coef", "pct_per_10pp_ci_lo",
                   "pct_per_10pp_ci_hi"]].round(2).to_string(index=False))  # fmt: skip
    typer.echo(f"wrote {report.REPORT}")


prioritize_app = typer.Typer(help="Phase 5: Access Friction Score, early warning, FRM deployment.")
app.add_typer(prioritize_app, name="prioritize")


@prioritize_app.command("run")
def prioritize_run() -> None:
    """Score friction, flag rising restrictions, optimize FRM coverage; write PRIORITIZATION.md."""
    from saa.optimize import report

    res = report.run()
    sc = res["scenarios"]
    typer.echo(sc[["plan", "headcount", "barrier_patients_covered", "gain_vs_baseline_pct"]]
               .round(1).to_string(index=False))  # fmt: skip
    typer.echo(f"wrote {report.REPORT}")


monitor_app = typer.Typer(help="Phase 6: subgroup audit, drift, MLflow tracking.")
app.add_typer(monitor_app, name="monitor")


@monitor_app.command("run")
def monitor_run(
    mlflow: bool = typer.Option(
        True, "--mlflow/--no-mlflow", help="Log to the local MLflow store."
    ),
) -> None:
    """Audit subgroups, check drift, log models to MLflow; write MONITORING.md."""
    from saa.monitoring import report

    res = report.run(log_mlflow=mlflow)
    typer.echo(pd_round(res["monitor"]))
    typer.echo(f"wrote {report.REPORT}")


def pd_round(d: dict[str, dict[str, float]]) -> str:
    lines = [f"{k}: " + ", ".join(f"{m}={v:.3f}" for m, v in row.items()) for k, row in d.items()]
    return chr(10).join(lines)


powerbi_app = typer.Typer(help="Phase 7: Power BI star-schema exports (docs/MODEL_SPEC.md).")
app.add_typer(powerbi_app, name="powerbi")


@powerbi_app.command("export")
def powerbi_export() -> None:
    """Write the gated Power BI tables to powerbi/data."""
    from saa.powerbi import export

    out = export.run()
    for name, df in out.items():
        typer.echo(f"{name:28s} {len(df):>8,d} rows")


platforms_app = typer.Typer(help="Phase 8: Databricks / Snowflake deployment artifacts.")
app.add_typer(platforms_app, name="platforms")


@platforms_app.command("snowflake")
def platforms_snowflake() -> None:
    """Generate snowflake/02-04 DDL + load scripts and transpiled gold models."""
    from saa.platforms import snowflake

    for p in snowflake.write():
        typer.echo(f"wrote {p.relative_to(config.REPO_ROOT).as_posix()}")


PIPELINE_STAGES: tuple[str, ...] = ("report",)


@app.command(name="all")
def run_all() -> None:
    """Run every pipeline stage in order. Stages are filled in phase by phase."""
    init_dirs()
    typer.echo(f"data dir: {config.DATA_DIR}")
    ingest_all()
    transform_all()
    models_run(label=None)
    classes_run()
    causal_run()
    prioritize_run()
    monitor_run()
    powerbi_export()
    for stage in PIPELINE_STAGES:
        typer.echo(f"--  {stage}: not implemented yet (see docs/PLAN.md section 7)")


if __name__ == "__main__":
    app()
