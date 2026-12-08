"""Publish pipeline outputs to Unity Catalog as Delta tables (last task of the Databricks job).

Published:
  <catalog>.<schema>.gold_<name>   CMS gold tables (formulary access, prescriber volume, county)
  <catalog>.<schema>.mart_<name>   the gated Power BI star schema in powerbi/data (aggregates)
Never published: MEPS person-level gold tables (person_drug_*) and anything under silver/bronze.
They stay on the job cluster's local disk, which is discarded when the run ends (AHRQ MEPS data
use agreement; docs/GOVERNANCE.md).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

GOLD_CMS = ("formulary_quarter", "plan_drug_access", "prescriber_drug_volume",
            "county_access_context")  # fmt: skip
MEPS_PERSON = ("person_drug_episodes", "person_drug_years", "person_drug_adherence")
TEXT_COLS = ("state_fips", "ingredient_key", "fips", "release_quarter", "formulary_id")


def targets(data_dir: Path, repo: Path) -> list[tuple[str, Path]]:
    """(table suffix, source file) pairs. Raises if a person-level table would be published."""
    out = [(f"gold_{n}", data_dir / "gold" / f"{n}.parquet") for n in GOLD_CMS]
    out += [(f"mart_{p.stem}", p) for p in sorted((repo / "powerbi" / "data").glob("*.csv"))]
    leaked = [s for s, p in out if any(m in p.stem for m in MEPS_PERSON)]
    if leaked:
        raise RuntimeError(f"refusing to publish person-level tables: {leaked}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--schema", required=True)
    a = ap.parse_args()

    import pandas as pd
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {a.catalog}.{a.schema}")
    data_dir = Path(os.environ["SAA_DATA_DIR"])
    repo = Path(os.environ.get("SAA_REPO_COPY", "/local_disk0/saa-repo"))
    for suffix, path in targets(data_dir, repo):
        if path.suffix == ".parquet":  # large (prescriber rows): let Spark read it directly
            df = spark.read.parquet(f"file:{path.as_posix()}")
        else:
            df = spark.createDataFrame(pd.read_csv(path, dtype={c: str for c in TEXT_COLS}))
        name = f"{a.catalog}.{a.schema}.{suffix}"
        (df.write.format("delta").mode("overwrite")
         .option("overwriteSchema", "true").saveAsTable(name))  # fmt: skip
        spark.sql(f"COMMENT ON TABLE {name} IS 'rx-access-adherence: {path.name}'")
        print(f"{name:60s} {spark.table(name).count():>10,d} rows")


if __name__ == "__main__":
    main()
