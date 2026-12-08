# Platforms: Databricks and Snowflake (Phase 8)

The project runs on a laptop with DuckDB (decision D9: `uv run saa all`). Phase 8 shows how the
same pipeline moves to the two platforms a patient-services data team is most likely to use,
without forking the logic:

- **Databricks:** an Asset Bundle that runs the `saa` CLI stages as one job and publishes the
  shareable outputs to Unity Catalog as Delta tables.
- **Snowflake:** DDL, a load script and semantic views for the CMS gold tables and the gated
  Power BI star schema, generated from the real pipeline outputs.

**Status: validated offline, not deployed.** No Databricks workspace or Snowflake account was
used. `tests/test_platforms.py` checks everything that can be checked without one (below). The
first live run will likely need small fixes (cluster node type, library versions on the runtime,
grants your account allows).

## What goes where

| Data | Laptop | Databricks | Snowflake |
|---|---|---|---|
| MEPS person-level gold (`person_drug_*`) | `DATA_DIR/gold` | job cluster local disk only; discarded after the run | never loaded |
| MEPS aggregates (class profiles, model metrics, subgroups) | `powerbi/data` (gated) | `mart_*` Delta tables | `MART` schema |
| CMS gold (formulary, plan access, prescriber volume, county) | `DATA_DIR/gold` | `gold_*` Delta tables | `GOLD` schema (engineers only) |
| Power BI star schema | `powerbi/data` (gated) | `mart_*` Delta tables | `MART` schema + views (analysts, BI) |
| MLflow registry (models fit on MEPS persons) | `DATA_DIR/mlflow` | not used (`--no-mlflow`) | n/a |

The MEPS rule (GOVERNANCE.md) decides the layout: person-level MEPS rows stay where the analysis
runs and are never written to shared storage. Both platforms get the same gated aggregates that
are already committed to this repo. Prescriber rows (public by NPI in the CMS file) are loaded
for engineers only, never into the analyst-facing mart.

## Databricks Asset Bundle (`databricks/`)

| File | Role |
|---|---|
| `databricks.yml` | Bundle: syncs `src/`, `sql/`, `docs/`, `powerbi/` from the repo root; targets `dev` (development mode) and `prod` (shared root path, runs as a service principal); variables for catalog, schema, runtime, node type |
| `resources/saa_pipeline.job.yml` | One job on a single-node job cluster (DBR 15.4 LTS, Python 3.11). Tasks in pipeline order: setup → ingest → transform → models → classes → causal → prioritize → monitor → powerbi → publish. Monthly schedule, paused by default |
| `scripts/run_stage.py` | Every task but the last: copies the synced bundle to local disk once, then calls `saa.cli.app(args)`. The job and `uv run saa all` run the same code |
| `scripts/publish_delta.py` | Last task: writes CMS gold and the `powerbi/data` marts as Delta tables. Refuses any person-level table name |
| `requirements.txt` | `uv export` of the locked dependencies, installed on the job cluster |

Why a single-node cluster and local disk: DuckDB is a single-process engine and needs a real
file system for its database file, and MEPS person-level files must not land in shared storage.
The data directory is about 16 GB after a full local run, which fits one node's local disk. Spark is used only to write
Delta tables at the end. Rewriting the SQL models as Spark SQL or DLT would be the next step at
larger scale: every gold model already transpiles to the Databricks dialect (tested).

```powershell
cd databricks
databricks bundle validate -t dev
databricks bundle deploy -t dev
databricks bundle run saa_pipeline -t dev
```

## Snowflake (`snowflake/`)

| File | Written by | Contents |
|---|---|---|
| `01_setup.sql` | hand | warehouse `SAA_WH` (XS, 60 s auto-suspend), database `SAA`, managed-access schemas `GOLD` and `MART`, file formats, internal stages, roles `SAA_ENGINEER` ⊃ `SAA_ANALYST` ⊃ `SAA_BI_READER` |
| `02_gold_tables.sql` | `saa platforms snowflake` | CMS gold tables, column types read from the gold Parquet schemas |
| `03_mart_tables.sql` | `saa platforms snowflake` | the 16 `powerbi/data` tables, with primary and foreign keys (informational in Snowflake, read by BI tools) |
| `04_load.sql` | `saa platforms snowflake` | `PUT` + `COPY INTO ... MATCH_BY_COLUMN_NAME` for each table (SnowSQL, variables `SAA_DATA_DIR`, `REPO_ROOT`) |
| `05_views.sql` | hand | `V_STATE_BARRIER`, `V_CLASS_AFS`, `V_FRM_GAIN`: the weighted DAX measures of MODEL_SPEC.md in SQL (enrollment- or claims-weighted, D6) |
| `06_governance.sql` | hand | grants (BI reads MART only; GOLD for engineers), future grants, tags for source and small-cell gate |
| `transpiled/*.sql` | `saa platforms snowflake` | the four CMS gold models rewritten from DuckDB to Snowflake SQL by sqlglot, for rebuilding gold in the warehouse once silver is staged |

```powershell
uv run saa platforms snowflake
snowsql -f snowflake/01_setup.sql
snowsql -f snowflake/02_gold_tables.sql
snowsql -f snowflake/03_mart_tables.sql
snowsql -f snowflake/04_load.sql -o variable_substitution=true -D SAA_DATA_DIR=C:/Users/me/saa-data -D REPO_ROOT=C:/path/to/rx-access-adherence
snowsql -f snowflake/05_views.sql
snowsql -f snowflake/06_governance.sql
```

## Offline validation (`tests/test_platforms.py`)

- The bundle YAML parses; dev and prod targets exist; prod runs as a service principal; every
  `${var.*}` is declared.
- Job tasks run in pipeline order, each depends on the one before, each script file exists, and
  each task's arguments name a real `saa` CLI command (checked against the Typer app).
- Data stays on `/local_disk0`; the monitor task skips MLflow.
- `publish_delta.targets` lists every mart and CMS gold table and raises on a person-level name.
- Every gold SQL model transpiles from DuckDB to Snowflake and to Databricks SQL with
  `unsupported_level=RAISE`.
- Every Snowflake script parses with sqlglot; table, view and load scripts parse fully (setup and
  grant statements fall back to sqlglot's generic command parser). No script names a
  person-level table.
- The generated files match a fresh generation (DDL cannot drift from the outputs).
- Primary keys are unique and foreign keys resolve in the committed CSVs. This check found two
  drug classes missing from `dim_class` (one had no 2024 claims and was gated out on claims);
  `dim_class` is now gated on formulary listings, like `dim_ingredient`.
- `05_views.sql` is transpiled to DuckDB and run over the committed CSVs: the FRM gain matches
  `fact_frm_scenarios` and the state barrier share matches a direct pandas computation.
